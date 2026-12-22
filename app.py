"""Kühlschrank-Server für das Heimnetz. Start: python app.py [Port]"""
import json
import re
import sqlite3
import sys
from contextlib import closing
from datetime import date
from http.client import HTTPException
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.request import Request, urlopen

ORDNER = Path(__file__).resolve().parent
OPEN_FOOD_FACTS = "https://world.openfoodfacts.org/api/v2/product/"
SCHEMA = """
CREATE TABLE IF NOT EXISTS produkte (barcode TEXT PRIMARY KEY, name TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS bestand (
    id INTEGER PRIMARY KEY,
    barcode TEXT NOT NULL REFERENCES produkte,
    ablauf TEXT NOT NULL
);
"""


def open_food_facts(barcode):
    """Holt die Textangaben zum Produkt. {} heißt: dort unbekannt. None heißt: nicht erreichbar."""
    anfrage = Request(f"{OPEN_FOOD_FACTS}{barcode}.json"
                      "?fields=product_name,product_name_de,brands,ingredients_text,ingredients_text_de",
                      headers={"User-Agent": "Kuehlschrank-Heimnetz/1.0"})
    try:
        with urlopen(anfrage, timeout=5) as antwort:
            produkt = json.load(antwort)["product"]
        return {feld: " ".join(wert.split()) for feld, wert in produkt.items() if isinstance(wert, str)}
    except (OSError, HTTPException, ValueError, LookupError, TypeError, AttributeError) as fehler:
        if getattr(fehler, "code", None) == 404:
            return {}
        print(f"Open Food Facts: keine Antwort für {barcode} ({fehler})", file=sys.stderr)
        return None


def produktname(produkt):
    name = produkt.get("product_name_de") or produkt.get("product_name", "")
    marke = produkt.get("brands", "").split(",")[0].strip()
    if name and marke and marke.split()[0].lower() not in name.lower():
        name = f"{marke} {name}"
    return name[:100]


def inhaltsstoffe(produkt):
    # Open Food Facts markiert Allergene mit Unterstrichen: _Milch_
    return (produkt.get("ingredients_text_de") or produkt.get("ingredients_text", "")).replace("_", "")


def eintrag_pruefen(daten):
    """Gibt (barcode, name, ablauf) zurück oder wirft ValueError mit einer Meldung für die Website."""
    if not isinstance(daten, dict):
        raise ValueError("Die Anfrage ist unvollständig.")
    barcode, name, ablauf = (daten.get(feld) for feld in ("barcode", "name", "ablauf"))
    if not isinstance(barcode, str) or not re.fullmatch("[0-9]{8,14}", barcode):
        raise ValueError("Der Barcode muss aus 8 bis 14 Ziffern bestehen.")
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 100:
        raise ValueError("Der Produktname muss 1 bis 100 Zeichen lang sein.")
    try:
        ablauf = date.fromisoformat(ablauf).isoformat()
    except (TypeError, ValueError):
        raise ValueError("Das Ablaufdatum ist ungültig.") from None
    return barcode, name.strip(), ablauf


class Handler(SimpleHTTPRequestHandler):
    # Windows liest Dateitypen aus der Registry, dort sind sie oft falsch.
    extensions_map = {**SimpleHTTPRequestHandler.extensions_map,
                      ".js": "text/javascript", ".wasm": "application/wasm", ".woff2": "font/woff2"}

    def __init__(self, *args):
        super().__init__(*args, directory=str(ORDNER / "static"))

    def end_headers(self):
        self.send_header("Cache-Control", "no-cache")
        super().end_headers()

    def address_string(self):
        return "-"  # keine IP-Adressen im Protokoll, so steht es in der Datenschutzerklärung

    def antworten(self, status, daten):
        inhalt = json.dumps(daten).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(inhalt)))
        self.end_headers()
        self.wfile.write(inhalt)

    def sql(self, *befehle):
        """Führt alle Befehle in einer Transaktion aus und gibt den letzten Cursor-Inhalt und die Trefferzahl zurück."""
        with closing(sqlite3.connect(self.server.db)) as db, db:
            for befehl, werte in befehle:
                cursor = db.execute(befehl, werte)
            return cursor.fetchall(), cursor.rowcount

    def eigener_name(self, barcode):
        zeilen, _ = self.sql(("SELECT name FROM produkte WHERE barcode = ?", (barcode,)))
        return zeilen[0][0] if zeilen else ""

    def do_GET(self):
        if self.path == "/api/bestand":
            zeilen, _ = self.sql(("SELECT id, barcode, name, ablauf FROM bestand JOIN produkte USING (barcode) "
                                  "ORDER BY ablauf, name", ()))
            self.antworten(200, [dict(zip(("id", "barcode", "name", "ablauf"), zeile)) for zeile in zeilen])
        elif treffer := re.fullmatch("/api/produkte/([0-9]{8,14})", self.path):
            name = self.eigener_name(treffer[1]) or produktname(open_food_facts(treffer[1]) or {})
            self.antworten(200, {"name": name})
        elif treffer := re.fullmatch("/api/inhaltsstoffe/([0-9]{8,14})", self.path):
            produkt = open_food_facts(treffer[1])
            if produkt is None:
                return self.antworten(502, {"fehler": "Open Food Facts antwortet gerade nicht. Prüfe, ob der Server "
                                                      "Internet hat, oder versuche es später noch einmal."})
            self.antworten(200, {"name": self.eigener_name(treffer[1]) or produktname(produkt),
                                 "inhaltsstoffe": inhaltsstoffe(produkt)})
        else:
            super().do_GET()

    def do_POST(self):
        if self.path != "/api/bestand":
            return self.antworten(404, {"fehler": "Diese Adresse gibt es nicht."})
        try:
            # Nur JSON annehmen: So können fremde Websites im Browser hier nichts eintragen.
            if self.headers.get_content_type() != "application/json":
                raise ValueError("Die Anfrage muss JSON enthalten.")
            laenge = int(self.headers.get("Content-Length", 0))
            if not 0 < laenge <= 10_000:
                raise ValueError("Die Anfrage ist leer oder zu groß.")
            barcode, name, ablauf = eintrag_pruefen(json.loads(self.rfile.read(laenge)))
        except ValueError as fehler:
            return self.antworten(400, {"fehler": str(fehler)})
        self.sql(("INSERT INTO produkte VALUES (?, ?) ON CONFLICT (barcode) DO UPDATE SET name = excluded.name",
                  (barcode, name)),
                 ("INSERT INTO bestand (barcode, ablauf) VALUES (?, ?)", (barcode, ablauf)))
        self.antworten(201, {})

    def do_DELETE(self):
        treffer = re.fullmatch("/api/bestand/([0-9]{1,18})", self.path)
        if treffer and self.sql(("DELETE FROM bestand WHERE id = ?", treffer.groups()))[1]:
            self.send_response(204)
            self.end_headers()
        else:
            self.antworten(404, {"fehler": "Dieser Eintrag ist nicht mehr vorhanden."})


def server_erstellen(db, port, adresse=""):
    db.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(db)) as verbindung:
        verbindung.executescript(SCHEMA)
    server = ThreadingHTTPServer((adresse, port), Handler)
    server.db = db
    return server


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8080
    server = server_erstellen(ORDNER / "daten" / "kuehlschrank.db", port)
    print(f"Kühlschrank läuft: http://localhost:{port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
