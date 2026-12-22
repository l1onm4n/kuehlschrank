"""Tests: python -m unittest"""
import contextlib
import io
import json
import re
import sqlite3
import tempfile
import threading
import unittest
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import app

MILCH = {"barcode": "4008400404127", "name": "Milch", "ablauf": "2026-12-24", "kategorie": "", "person": "Mia"}


class FalschesOpenFoodFacts(BaseHTTPRequestHandler):
    """Antwortet wie Open Food Facts, damit die Tests ohne Internet laufen."""
    antworten = {}

    def do_GET(self):
        inhalt = self.antworten.get(self.path.split("/")[-1].split(".")[0])
        self.send_response(200 if inhalt is not None else 404)
        self.end_headers()
        self.wfile.write(inhalt if isinstance(inhalt, bytes) else json.dumps({"product": inhalt}).encode())

    def log_message(self, *args):
        pass


class ServerTest(unittest.TestCase):
    def setUp(self):
        quelle = ThreadingHTTPServer(("127.0.0.1", 0), FalschesOpenFoodFacts)
        threading.Thread(target=quelle.serve_forever, args=(0.01,), daemon=True).start()
        self.addCleanup(quelle.server_close)
        self.addCleanup(quelle.shutdown)
        self.addCleanup(setattr, app, "OPEN_FOOD_FACTS", app.OPEN_FOOD_FACTS)
        app.OPEN_FOOD_FACTS = f"http://127.0.0.1:{quelle.server_port}/"
        FalschesOpenFoodFacts.antworten = {}
        ordner = tempfile.TemporaryDirectory()
        self.addCleanup(ordner.cleanup)
        self.db = Path(ordner.name) / "daten" / "test.db"
        self.starten()

    def starten(self):
        self.server = app.server_erstellen(self.db, 0, "127.0.0.1")
        threading.Thread(target=self.server.serve_forever, args=(0.01,), daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def anfrage(self, methode, pfad, daten=None, typ="application/json"):
        verbindung = HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        self.addCleanup(verbindung.close)
        verbindung.request(methode, pfad, None if daten is None else json.dumps(daten), {"Content-Type": typ})
        antwort = verbindung.getresponse()
        inhalt = antwort.read()
        ist_json = antwort.headers.get("Content-Type", "").startswith("application/json")
        return antwort.status, json.loads(inhalt) if ist_json else inhalt

    def bestand(self):
        return self.anfrage("GET", "/api/bestand")[1]

    def test_eingelagertes_steht_nach_ablauf_sortiert_im_bestand(self):
        self.assertEqual(self.anfrage("POST", "/api/bestand", MILCH)[0], 201)
        self.anfrage("POST", "/api/bestand", {**MILCH, "barcode": "96385074", "name": "Käse", "ablauf": "2026-12-23"})
        self.assertEqual([(p["name"], p["barcode"], p["ablauf"]) for p in self.bestand()],
                         [("Käse", "96385074", "2026-12-23"), ("Milch", "4008400404127", "2026-12-24")])

    def test_daten_ueberleben_neustart(self):
        self.anfrage("POST", "/api/bestand", MILCH)
        self.starten()
        self.assertEqual(len(self.bestand()), 1)

    def test_entnehmen_entfernt_nur_ein_exemplar(self):
        self.anfrage("POST", "/api/bestand", MILCH)
        self.anfrage("POST", "/api/bestand", MILCH)
        erste, zweite = self.bestand()
        self.assertEqual(self.anfrage("DELETE", f"/api/bestand/{erste['id']}")[0], 204)
        self.assertEqual(self.bestand(), [zweite])
        self.assertEqual(self.anfrage("DELETE", f"/api/bestand/{erste['id']}")[0], 404)

    def test_name_bleibt_nach_entnahme_bekannt(self):
        self.assertEqual(self.anfrage("GET", "/api/produkte/4008400404127"), (200, {"name": "", "kategorie": ""}))
        self.anfrage("POST", "/api/bestand", MILCH)
        self.anfrage("DELETE", f"/api/bestand/{self.bestand()[0]['id']}")
        self.assertEqual(self.anfrage("GET", "/api/produkte/4008400404127"), (200, {"name": "Milch", "kategorie": ""}))

    def test_unbekannter_name_kommt_von_open_food_facts(self):
        for angaben, erwartet in (
            ({"product_name": "marsepein", "product_name_de": "Marzipan", "brands": "Ritter Sport"}, "Ritter Sport Marzipan"),
            ({"product_name": "Coca-Cola", "brands": "COCA-COLA SERVICES SA/NV"}, "Coca-Cola"),
            ({"product_name": " Gouda \n jung ", "product_name_de": "", "brands": None}, "Gouda jung"),
            ({"product_name": "Nutella", "brands": "Ferrero, Nutella"}, "Ferrero Nutella"),
            ({"product_name": "x" * 150}, "x" * 100),
            ({"product_name": "", "brands": "Ferrero"}, ""),
        ):
            with self.subTest(angaben=angaben):
                FalschesOpenFoodFacts.antworten = {"4008400404127": angaben}
                self.assertEqual(self.anfrage("GET", "/api/produkte/4008400404127"), (200, {"name": erwartet, "kategorie": ""}))

    def test_eigener_name_hat_vorrang(self):
        FalschesOpenFoodFacts.antworten = {"4008400404127": {"product_name": "Vollmilch"}}
        self.anfrage("POST", "/api/bestand", MILCH)
        self.assertEqual(self.anfrage("GET", "/api/produkte/4008400404127"), (200, {"name": "Milch", "kategorie": ""}))

    def test_stoerung_bei_open_food_facts_ergibt_leeren_namen(self):
        for kaputt in (b"<html>Wartung</html>", b"[]", b'{"product": null}', b'{"product": {"product_name": 5}}', b"\xff"):
            with self.subTest(kaputt=kaputt):
                FalschesOpenFoodFacts.antworten = {"4008400404127": kaputt}
                self.assertEqual(self.anfrage("GET", "/api/produkte/4008400404127"), (200, {"name": "", "kategorie": ""}))
        app.OPEN_FOOD_FACTS = "http://127.0.0.1:1/"  # nicht erreichbar, wie ohne Internet
        self.assertEqual(self.anfrage("GET", "/api/produkte/4008400404127"), (200, {"name": "", "kategorie": ""}))

    def test_neuer_name_gilt_fuer_alle_exemplare(self):
        self.anfrage("POST", "/api/bestand", MILCH)
        self.anfrage("POST", "/api/bestand", {**MILCH, "name": "H-Milch"})
        self.assertEqual([p["name"] for p in self.bestand()], ["H-Milch", "H-Milch"])

    def test_kategorie_kommt_von_open_food_facts(self):
        for tags, erwartet in (
            (["en:beverages", "en:sodas", "en:colas"], "Getränke"),
            (["en:beverages", "en:dairies", "en:dairy-drinks"], "Milchprodukte & Eier"),
            (["en:meals", "en:pizzas", "en:frozen-foods"], "Tiefgekühltes"),
            (["en:beverages", "en:dairy-substitutes"], "Pflanzliche Alternativen"),
            (["en:pet-food"], "Sonstiges"),
            ([], ""), (None, ""), ("en:beverages", ""), ([5, None, {}], ""),
        ):
            with self.subTest(tags=tags):
                FalschesOpenFoodFacts.antworten = {"4008400404127": {"product_name": "Test", "categories_tags": tags}}
                self.assertEqual(self.anfrage("GET", "/api/produkte/4008400404127"),
                                 (200, {"name": "Test", "kategorie": erwartet}))

    def test_eigene_kategorie_hat_vorrang_und_bleibt_erhalten(self):
        FalschesOpenFoodFacts.antworten = {"4008400404127": {"categories_tags": ["en:beverages"]}}
        self.anfrage("POST", "/api/bestand", {**MILCH, "kategorie": "Milchprodukte & Eier"})
        self.assertEqual(self.anfrage("GET", "/api/produkte/4008400404127"),
                         (200, {"name": "Milch", "kategorie": "Milchprodukte & Eier"}))
        self.anfrage("POST", "/api/bestand", MILCH)  # ohne Angabe, zum Beispiel vor der Antwort abgeschickt
        self.assertEqual([p["kategorie"] for p in self.bestand()], ["Milchprodukte & Eier"] * 2)

    def test_formular_und_server_kennen_dieselben_kategorien(self):
        auswahl = re.search('<select id="kategorie".*?</select>', self.anfrage("GET", "/")[1].decode(), re.S)[0]
        self.assertCountEqual([k.replace("&amp;", "&") for k in re.findall("<option>(.*?)<", auswahl)], app.KATEGORIEN)

    def test_jeder_eintrag_behaelt_seine_person(self):
        self.anfrage("POST", "/api/bestand", MILCH)
        self.anfrage("POST", "/api/bestand", {**MILCH, "person": " Ben "})
        self.assertEqual([p["person"] for p in self.bestand()], ["Mia", "Ben"])

    def test_alte_datenbank_wird_erweitert_und_nachgetragen(self):
        self.db = self.db.with_name("alt.db")
        with contextlib.closing(sqlite3.connect(self.db)) as db, db:
            db.executescript("""
                CREATE TABLE produkte (barcode TEXT PRIMARY KEY, name TEXT NOT NULL);
                CREATE TABLE bestand (id INTEGER PRIMARY KEY, barcode TEXT NOT NULL REFERENCES produkte, ablauf TEXT NOT NULL);
                INSERT INTO produkte VALUES ('5000112548068', 'Cola'), ('96385074', 'Käse');
                INSERT INTO bestand (barcode, ablauf) VALUES ('5000112548068', '2026-12-29'), ('96385074', '2026-12-30');
            """)
        self.starten()
        self.assertEqual([(p["name"], p["kategorie"], p["person"]) for p in self.bestand()],
                         [("Cola", "", ""), ("Käse", "", "")])
        FalschesOpenFoodFacts.antworten = {"5000112548068": {"categories_tags": ["en:beverages"]}}
        app.kategorien_nachtragen(self.db, pause=0)
        self.starten()  # ein weiterer Start ändert nichts mehr
        self.assertEqual([p["kategorie"] for p in self.bestand()], ["Getränke", ""])

    def test_ungueltige_eingaben_werden_abgelehnt(self):
        for daten in ({**MILCH, "barcode": "abc"}, {**MILCH, "barcode": 4008400404127}, {**MILCH, "name": "  "},
                      {**MILCH, "name": "x" * 101}, {**MILCH, "ablauf": "2026-02-30"}, {**MILCH, "ablauf": None},
                      {**MILCH, "kategorie": "Möbel"}, {**MILCH, "kategorie": None}, {**MILCH, "kategorie": []},
                      {**MILCH, "person": " "}, {**MILCH, "person": "x" * 51}, {**MILCH, "person": None},
                      {"name": "Milch"}, [], "Milch"):
            with self.subTest(daten=daten):
                status, antwort = self.anfrage("POST", "/api/bestand", daten)
                self.assertEqual(status, 400)
                self.assertIn("fehler", antwort)
        self.assertEqual(self.anfrage("POST", "/api/bestand", {**MILCH, "name": "x" * 20_000})[0], 400)
        self.assertEqual(self.bestand(), [])

    def test_fremde_websites_koennen_nicht_schreiben(self):
        # Browser senden text/plain ohne Rückfrage an fremde Server, application/json nicht.
        self.assertEqual(self.anfrage("POST", "/api/bestand", MILCH, typ="text/plain")[0], 400)
        self.assertEqual(self.bestand(), [])

    def test_website_ja_datenbank_nein(self):
        status, seite = self.anfrage("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn("<title>Kühlschrank</title>", seite.decode())
        for pfad in ("/app.py", "/../app.py", "/daten/kuehlschrank.db"):
            self.assertEqual(self.anfrage("GET", pfad)[0], 404)

    def test_inhaltsstoffe_kommen_von_open_food_facts(self):
        for angaben, erwartet in (
            ({"product_name": "Marzipan", "ingredients_text": "Suiker", "ingredients_text_de": "Zucker, Mandeln"},
             {"name": "Marzipan", "inhaltsstoffe": "Zucker, Mandeln"}),
            ({"product_name": "Marzipan", "ingredients_text": "Suiker, _amandelen_", "ingredients_text_de": ""},
             {"name": "Marzipan", "inhaltsstoffe": "Suiker, amandelen"}),
            ({"product_name": "Marzipan"}, {"name": "Marzipan", "inhaltsstoffe": ""}),
            (None, {"name": "", "inhaltsstoffe": ""}),  # Produkt dort unbekannt
        ):
            with self.subTest(angaben=angaben):
                FalschesOpenFoodFacts.antworten = {} if angaben is None else {"4008400404127": angaben}
                self.assertEqual(self.anfrage("GET", "/api/inhaltsstoffe/4008400404127"), (200, erwartet))

    def test_inhaltsstoffe_zeigen_den_eigenen_namen(self):
        FalschesOpenFoodFacts.antworten = {"4008400404127": {"product_name": "Vollmilch", "ingredients_text": "Milch"}}
        self.anfrage("POST", "/api/bestand", {**MILCH, "name": "Meine Milch"})
        self.assertEqual(self.anfrage("GET", "/api/inhaltsstoffe/4008400404127"),
                         (200, {"name": "Meine Milch", "inhaltsstoffe": "Milch"}))

    def test_stoerung_bei_inhaltsstoffen_wird_gemeldet(self):
        # Eine Störung darf nicht wie "keine Zutaten bekannt" aussehen.
        FalschesOpenFoodFacts.antworten = {"4008400404127": b"<html>Wartung</html>"}
        status, antwort = self.anfrage("GET", "/api/inhaltsstoffe/4008400404127")
        self.assertEqual(status, 502)
        self.assertIn("fehler", antwort)

    def test_impressum_und_datenschutz_sind_von_jeder_seite_erreichbar(self):
        for pfad in ("/", "/produkt.html?barcode=4008400404127", "/impressum.html", "/datenschutz.html"):
            with self.subTest(pfad=pfad):
                status, seite = self.anfrage("GET", pfad)
                self.assertEqual(status, 200)
                self.assertIn(b'href="impressum.html"', seite)
                self.assertIn(b'href="datenschutz.html"', seite)

    def test_protokoll_enthaelt_keine_ip_adresse(self):
        # Die Datenschutzerklärung sagt das zu.
        with contextlib.redirect_stderr(io.StringIO()) as protokoll:
            self.anfrage("GET", "/")
            self.anfrage("GET", "/gibt-es-nicht")
        self.assertIn("GET /gibt-es-nicht", protokoll.getvalue())
        self.assertNotIn("127.0.0.1", protokoll.getvalue())


if __name__ == "__main__":
    unittest.main()
