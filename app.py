"""Kühlschrank-Server für das Heimnetz. Start: python app.py [Port]"""
import json
import re
import sqlite3
import sys
import threading
import time
from contextlib import closing, contextmanager
from datetime import date
from http.client import HTTPException
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from statistics import median
from urllib.request import Request, urlopen
from uuid import uuid4

ORDNER = Path(__file__).resolve().parent
OPEN_FOOD_FACTS = "https://world.openfoodfacts.org/api/v2/product/"
SCHEMA = """
CREATE TABLE IF NOT EXISTS produkte (barcode TEXT PRIMARY KEY, name TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS bestand (
    id INTEGER PRIMARY KEY,
    barcode TEXT NOT NULL REFERENCES produkte,
    ablauf TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS einkauf (
    id INTEGER PRIMARY KEY,
    barcode TEXT UNIQUE REFERENCES produkte,
    name TEXT NOT NULL,
    person TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS verlauf (
    id INTEGER PRIMARY KEY,
    zeit TEXT NOT NULL,
    art TEXT NOT NULL,
    barcode TEXT NOT NULL REFERENCES produkte,
    anzahl INTEGER NOT NULL,
    person TEXT NOT NULL,
    ort TEXT NOT NULL,
    ablauf TEXT NOT NULL
);
"""
# Datenbanken aus älteren Versionen haben diese Spalten noch nicht.
NEUE_SPALTEN = (
    ("produkte", "kategorie", "TEXT"),
    ("produkte", "mindestbestand", "INTEGER NOT NULL DEFAULT 0"),
    ("bestand", "person", "TEXT NOT NULL DEFAULT ''"),
    ("bestand", "ort", "TEXT NOT NULL DEFAULT 'Kühlschrank'"),
    ("bestand", "reserviert", "TEXT NOT NULL DEFAULT ''"),
)
ORTE = ("Kühlschrank", "Gefrierfach", "Vorratsschrank", "Lager")
# Oberbegriffe bei Open Food Facts je Kategorie. Die erste passende zählt: Tiefkühlpizza ist Tiefgekühltes.
# Der Haushalt isst vegetarisch: Für Fleisch und Fisch gibt es keine Kategorie, sie wären „Sonstiges“.
KATEGORIEN = {
    "Tiefgekühltes": ("en:frozen-foods",),
    "Pflanzliche Alternativen": ("en:meat-alternatives", "en:dairy-substitutes"),
    "Fertiggerichte": ("en:meals", "en:pizzas-pies-and-quiches", "en:sandwiches"),
    "Milchprodukte & Eier": ("en:dairies", "en:eggs-and-their-products"),
    "Getränke": ("en:beverages", "en:beverages-and-beverages-preparations"),
    "Brot & Gebäck": ("en:breads", "en:viennoiseries"),
    "Süßes & Snacks": ("en:snacks", "en:desserts", "en:biscuits-and-crackers", "en:nuts-and-their-products"),
    "Aufstriche & Soßen": ("en:spreads", "en:condiments", "en:fats", "en:bee-products"),
    "Nudeln & Getreide": ("en:pastas-and-dumplings", "en:cereals-and-their-products"),
    "Obst & Gemüse": ("en:plant-based-foods", "en:sauerkrauts"),
    "Sonstiges": (),
}


def open_food_facts(barcode):
    """Holt Textangaben und Kategorien zum Produkt. {} heißt: dort unbekannt. None heißt: nicht erreichbar."""
    anfrage = Request(f"{OPEN_FOOD_FACTS}{barcode}.json"
                      "?fields=product_name,product_name_de,brands,ingredients_text,ingredients_text_de,"
                      "categories_tags",
                      headers={"User-Agent": "Kuehlschrank-Heimnetz/1.0"})
    try:
        with urlopen(anfrage, timeout=5) as antwort:
            produkt = json.load(antwort)["product"]
        tags = produkt.get("categories_tags")
        return {**{feld: " ".join(wert.split()) for feld, wert in produkt.items() if isinstance(wert, str)},
                "categories_tags": [tag for tag in tags if isinstance(tag, str)] if isinstance(tags, list) else []}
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


def kategorie_bestimmen(produkt):
    tags = produkt.get("categories_tags")
    if not tags:
        return ""
    return next((name for name, begriffe in KATEGORIEN.items() if any(b in tags for b in begriffe)), "Sonstiges")


def inhaltsstoffe(produkt):
    # Open Food Facts markiert Allergene mit Unterstrichen: _Milch_
    return (produkt.get("ingredients_text_de") or produkt.get("ingredients_text", "")).replace("_", "")


def text_pruefen(daten, feld, laenge, meldung, leer=False):
    wert = daten.get(feld)
    if not isinstance(wert, str) or not (leer or wert.strip()) or len(wert.strip()) > laenge:
        raise ValueError(meldung)
    return wert.strip()


def zahl_pruefen(wert, kleinste, groesste, meldung):
    if type(wert) is not int or not kleinste <= wert <= groesste:
        raise ValueError(meldung)
    return wert


def ids_pruefen(daten):
    ids = daten.get("ids")
    if not isinstance(ids, list) or not 1 <= len(ids) <= 5000:
        raise ValueError("Es fehlt, welche Einträge gemeint sind. Lade die Seite neu.")
    return list({zahl_pruefen(id, 1, 2 ** 63 - 1, "Diesen Eintrag gibt es nicht.") for id in ids})


def person_pruefen(daten, feld):
    return text_pruefen(daten, "person", 50, f"Bei „{feld}“ fehlt ein Name mit 1 bis 50 Zeichen. "
                                             "Siehst du das Feld nicht, lade die Seite neu.")


def angaben_pruefen(daten):
    """Gibt (name, kategorie, ablauf, ort, reserviert) zurück oder wirft ValueError mit einer Meldung für die Website."""
    name = text_pruefen(daten, "name", 100, "Der Produktname muss 1 bis 100 Zeichen lang sein.")
    try:
        ablauf = date.fromisoformat(daten.get("ablauf")).isoformat()
    except (TypeError, ValueError):
        raise ValueError("Das Ablaufdatum ist ungültig.") from None
    kategorie, ort = daten.get("kategorie"), daten.get("ort")
    if kategorie not in ("", *KATEGORIEN):
        raise ValueError("Diese Kategorie gibt es nicht. Lade die Seite neu.")
    if ort not in ORTE:
        raise ValueError("Diesen Ort gibt es nicht. Lade die Seite neu.")
    reserviert = text_pruefen(daten, "reserviert", 50, "„Reserviert für“ darf höchstens 50 Zeichen lang sein.", leer=True)
    return name, kategorie, ablauf, ort, reserviert


@contextmanager
def datenbank(pfad):
    """Eine Verbindung für eine Transaktion: Bei einem Fehler bleibt alles, wie es war."""
    with closing(sqlite3.connect(pfad)) as db, db:
        db.row_factory = sqlite3.Row
        yield db


def protokollieren(db, art, barcode, anzahl, person, ort, ablauf):
    db.execute("INSERT INTO verlauf (zeit, art, barcode, anzahl, person, ort, ablauf) "
               "VALUES (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'), ?, ?, ?, ?, ?, ?)",
               (art, barcode, anzahl, person, ort, ablauf))
    db.execute("DELETE FROM verlauf WHERE zeit < date('now', '-1 year')")  # so steht es in der Datenschutzerklärung


def gewohnheit(db, barcode):
    """Wo das Produkt zuletzt lag und wie viele Tage es dort bisher hielt."""
    zeilen = db.execute("SELECT ort, julianday(ablauf) - julianday(date(zeit)) AS tage FROM verlauf "
                        "WHERE barcode = ? AND art = 'eingelagert' ORDER BY id DESC LIMIT 5", (barcode,)).fetchall()
    tage = [zeile["tage"] for zeile in zeilen if zeile["ort"] == zeilen[0]["ort"] and zeile["tage"] > 0]
    return {"ort": zeilen[0]["ort"] if zeilen else "", "tage": round(median(tage)) if tage else None}


def nachbestellen(db, barcode):
    """Setzt das Produkt auf die Einkaufsliste, wenn weniger als der Mindestbestand da ist."""
    db.execute("INSERT OR IGNORE INTO einkauf (barcode, name, person) SELECT barcode, name, '' FROM produkte "
               "WHERE barcode = ? AND mindestbestand > (SELECT COUNT(*) FROM bestand WHERE barcode = produkte.barcode)",
               (barcode,))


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

    def abfragen(self, sql):
        with datenbank(self.server.db) as db:
            zeilen = [dict(zeile) for zeile in db.execute(sql)]
        self.antworten(200, zeilen)

    def eigene_angaben(self, barcode):
        with datenbank(self.server.db) as db:
            zeile = db.execute("SELECT name, COALESCE(kategorie, '') AS kategorie FROM produkte WHERE barcode = ?",
                               (barcode,)).fetchone()
            return {**(dict(zeile) if zeile else {"name": "", "kategorie": ""}), **gewohnheit(db, barcode)}

    def do_GET(self):
        if self.path == "/api/bestand":
            self.abfragen("SELECT id, barcode, name, ablauf, COALESCE(kategorie, '') AS kategorie, person, ort, reserviert, "
                          "mindestbestand FROM bestand JOIN produkte USING (barcode) ORDER BY ablauf, name, id")
        elif self.path == "/api/einkauf":
            self.abfragen("SELECT id, barcode, COALESCE(produkte.name, einkauf.name) AS name, person "
                          "FROM einkauf LEFT JOIN produkte USING (barcode) ORDER BY id")
        elif self.path == "/api/verlauf":
            self.abfragen("SELECT zeit, art, name, anzahl, person, ort FROM verlauf JOIN produkte USING (barcode) "
                          "ORDER BY id DESC LIMIT 200")
        elif self.path == "/api/ohne-barcode":
            with datenbank(self.server.db) as db:
                produkte = [{**dict(zeile), **gewohnheit(db, zeile["barcode"])} for zeile in db.execute(
                    "SELECT barcode, name, COALESCE(kategorie, '') AS kategorie FROM produkte "
                    "WHERE barcode LIKE 'ohne:%' ORDER BY name COLLATE NOCASE").fetchall()]
            self.antworten(200, produkte)
        elif treffer := re.fullmatch("/api/produkte/([0-9]{8,14})", self.path):
            angaben = self.eigene_angaben(treffer[1])
            if not angaben["name"]:
                produkt = open_food_facts(treffer[1]) or {}
                angaben.update(name=produktname(produkt), kategorie=kategorie_bestimmen(produkt))
            self.antworten(200, angaben)
        elif treffer := re.fullmatch("/api/inhaltsstoffe/([0-9]{8,14})", self.path):
            produkt = open_food_facts(treffer[1])
            if produkt is None:
                return self.antworten(502, {"fehler": "Open Food Facts antwortet gerade nicht. Prüfe, ob der Server "
                                                      "Internet hat, oder versuche es später noch einmal."})
            self.antworten(200, {"name": self.eigene_angaben(treffer[1])["name"] or produktname(produkt),
                                 "inhaltsstoffe": inhaltsstoffe(produkt)})
        else:
            super().do_GET()

    def do_POST(self):
        self.ausfuehren({"/api/bestand": self.einlagern, "/api/entnehmen": self.entnehmen, "/api/einkauf": self.aufschreiben})

    def do_PUT(self):
        self.ausfuehren({"/api/bestand": self.aendern})

    def ausfuehren(self, aktionen):
        if self.path not in aktionen:
            return self.antworten(404, {"fehler": "Diese Adresse gibt es nicht."})
        try:
            laenge = int(self.headers.get("Content-Length", 0))
            if not 0 < laenge <= 100_000:
                raise ValueError("Die Anfrage ist leer oder zu groß.")
            inhalt = self.rfile.read(laenge)  # vor jeder Ablehnung lesen, sonst bricht Windows die Verbindung ab
            # Nur JSON annehmen: So können fremde Websites im Browser hier nichts eintragen.
            if self.headers.get_content_type() != "application/json":
                raise ValueError("Die Anfrage muss JSON enthalten.")
            daten = json.loads(inhalt)
            if not isinstance(daten, dict):
                raise ValueError("Die Anfrage ist unvollständig.")
            antwort = aktionen[self.path](daten)
        except ValueError as fehler:
            return self.antworten(400, {"fehler": str(fehler)})
        self.antworten(*antwort)

    def einlagern(self, daten):
        barcode = daten.get("barcode", "")
        if not isinstance(barcode, str) or not re.fullmatch("([0-9]{8,14})?", barcode):
            raise ValueError("Der Barcode muss aus 8 bis 14 Ziffern bestehen.")
        name, kategorie, ablauf, ort, reserviert = angaben_pruefen(daten)
        person = person_pruefen(daten, "Eingelagert von")
        anzahl = zahl_pruefen(daten.get("anzahl"), 1, 500, "Die Anzahl muss zwischen 1 und 500 liegen.")
        with datenbank(self.server.db) as db:
            if not barcode:
                bekannt = db.execute("SELECT barcode FROM produkte WHERE barcode LIKE 'ohne:%' AND name = ? COLLATE NOCASE",
                                     (name,)).fetchone()
                barcode = bekannt["barcode"] if bekannt else f"ohne:{uuid4().hex}"
            # Ohne Kategorie bleibt die bisherige stehen.
            db.execute("INSERT INTO produkte (barcode, name, kategorie) VALUES (?, ?, ?) ON CONFLICT (barcode) DO UPDATE "
                       "SET name = excluded.name, kategorie = COALESCE(excluded.kategorie, kategorie)",
                       (barcode, name, kategorie or None))
            db.executemany("INSERT INTO bestand (barcode, ablauf, person, ort, reserviert) VALUES (?, ?, ?, ?, ?)",
                           [(barcode, ablauf, person, ort, reserviert)] * anzahl)
            protokollieren(db, "eingelagert", barcode, anzahl, person, ort, ablauf)
            db.execute("DELETE FROM einkauf WHERE barcode = ?", (barcode,))
            nachbestellen(db, barcode)
        return 201, {}

    def aendern(self, daten):
        """Ablauf, Ort und Reservierung gelten für die Exemplare in ids, der Rest für das ganze Produkt."""
        name, kategorie, ablauf, ort, reserviert = angaben_pruefen(daten)
        mindestbestand = zahl_pruefen(daten.get("mindestbestand"), 0, 500, "Der Mindestbestand muss zwischen 0 und 500 liegen.")
        ids = ids_pruefen(daten)
        auswahl = f"id IN ({', '.join('?' * len(ids))})"
        with datenbank(self.server.db) as db:
            bisher = db.execute(f"SELECT barcode, ablauf FROM bestand WHERE {auswahl}", ids).fetchone()
            if not bisher:
                return 404, {"fehler": "Dieser Eintrag ist nicht mehr vorhanden."}
            barcode = bisher["barcode"]
            db.execute(f"UPDATE bestand SET ablauf = ?, ort = ?, reserviert = ? WHERE barcode = ? AND {auswahl}",
                       (ablauf, ort, reserviert, barcode, *ids))
            db.execute("UPDATE produkte SET name = ?, kategorie = ?, mindestbestand = ? WHERE barcode = ?",
                       (name, kategorie or None, mindestbestand, barcode))
            # Sonst schlägt die App beim nächsten Mal das falsche Datum wieder vor.
            db.execute("UPDATE verlauf SET ablauf = ? WHERE barcode = ? AND ablauf = ?", (ablauf, barcode, bisher["ablauf"]))
            db.execute("DELETE FROM einkauf WHERE barcode = ? AND person = ''", (barcode,))
            nachbestellen(db, barcode)
        return 200, {}

    def entnehmen(self, daten):
        """Alle Exemplare in ids gehören zu einem Produkt an einem Ort. Fehlt eines davon, bleiben alle liegen."""
        ids = ids_pruefen(daten)
        person = person_pruefen(daten, "Entnommen von")
        auswahl = f"id IN ({', '.join('?' * len(ids))})"
        with datenbank(self.server.db) as db:
            stapel = db.execute("SELECT barcode, ort, MIN(ablauf) AS ablauf FROM bestand "
                                f"WHERE {auswahl} GROUP BY barcode, ort", ids).fetchall()
            if db.execute(f"DELETE FROM bestand WHERE {auswahl}", ids).rowcount != len(ids) or len(stapel) != 1:
                raise ValueError("Der Bestand hat sich gerade geändert, es wurde nichts entnommen. Versuche es noch einmal.")
            barcode, ort, ablauf = stapel[0]
            protokollieren(db, "entnommen", barcode, len(ids), person, ort, ablauf)
            if daten.get("einkaufen") is True:
                db.execute("INSERT OR IGNORE INTO einkauf (barcode, name, person) SELECT barcode, name, ? FROM produkte "
                           "WHERE barcode = ?", (person, barcode))
            nachbestellen(db, barcode)
            gelistet = db.execute("SELECT 1 FROM einkauf WHERE barcode = ?", (barcode,)).fetchone()
            rest = db.execute("SELECT COUNT(*) FROM bestand WHERE barcode = ? AND ort = ?", (barcode, ort)).fetchone()[0]
        return 200, {"einkaufsliste": bool(gelistet), "rest": rest}

    def aufschreiben(self, daten):
        name = text_pruefen(daten, "name", 100, "Der Produktname muss 1 bis 100 Zeichen lang sein.")
        person = text_pruefen(daten, "person", 50, "Der Name darf höchstens 50 Zeichen lang sein.", leer=True)
        with datenbank(self.server.db) as db:
            db.execute("INSERT INTO einkauf (name, person) VALUES (?, ?)", (name, person))
        return 201, {}

    def do_DELETE(self):
        treffer = re.fullmatch("/api/einkauf/([0-9]{1,18})", self.path)
        with datenbank(self.server.db) as db:
            geloescht = treffer and db.execute("DELETE FROM einkauf WHERE id = ?", treffer.groups()).rowcount
        if geloescht:
            self.send_response(204)
            self.end_headers()
        else:
            self.antworten(404, {"fehler": "Dieser Eintrag ist nicht mehr vorhanden."})


def kategorien_nachtragen(db, pause=10):
    """Sucht Kategorien für Produkte ohne Kategorie, zum Beispiel aus älteren Versionen der App."""
    with datenbank(db) as verbindung:
        barcodes = verbindung.execute("SELECT barcode FROM produkte "
                                      "WHERE kategorie IS NULL AND barcode NOT LIKE 'ohne:%'").fetchall()
    for (barcode,) in barcodes:
        if kategorie := kategorie_bestimmen(open_food_facts(barcode) or {}):
            with datenbank(db) as verbindung:
                verbindung.execute("UPDATE produkte SET kategorie = ? WHERE barcode = ? AND kategorie IS NULL",
                                   (kategorie, barcode))
        time.sleep(pause)  # Open Food Facts sperrt bei zu vielen Anfragen pro Minute


def server_erstellen(db, port, adresse=""):
    db.parent.mkdir(parents=True, exist_ok=True)
    with datenbank(db) as verbindung:
        verbindung.executescript(SCHEMA)
        for tabelle, spalte, typ in NEUE_SPALTEN:
            if spalte not in [zeile["name"] for zeile in verbindung.execute(f"PRAGMA table_info({tabelle})")]:
                verbindung.execute(f"ALTER TABLE {tabelle} ADD COLUMN {spalte} {typ}")
        # Kategorien, die es nicht mehr gibt, bestimmt kategorien_nachtragen neu.
        verbindung.execute(f"UPDATE produkte SET kategorie = NULL WHERE kategorie NOT IN ({', '.join('?' * len(KATEGORIEN))})",
                           tuple(KATEGORIEN))
    server = ThreadingHTTPServer((adresse, port), Handler)
    server.db = db
    return server


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8080
    server = server_erstellen(ORDNER / "daten" / "kuehlschrank.db", port)
    print(f"Kühlschrank läuft: http://localhost:{port}", flush=True)
    threading.Thread(target=kategorien_nachtragen, args=(server.db,), daemon=True).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
