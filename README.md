# Kühlschrank

Barcode scannen, Ablaufdatum erfassen, Bestand im Browser abfragen, mit Einkaufsliste und Verlauf. Läuft auf deinem Server im Heimnetz. Internet brauchen nur Produktnamen und Inhaltsstoffe.

## Auf dem Server starten

Lade die App auf den Server und starte sie dort auf einem der beiden Wege.

    git clone https://github.com/l1onm4n/kuehlschrank.git
    cd kuehlschrank

**Mit Docker** (startet nach einem Neustart des Servers von selbst wieder):

    docker compose up -d

**Ohne Docker** (braucht nur Python 3, keine Zusatzpakete):

    python3 app.py

Danach ist die Website im Heimnetz unter `http://<IP-des-Servers>:8080` erreichbar. Falls nicht, blockiert meist die Firewall des Servers Port 8080.

Anderer Port: `python3 app.py 9000`, bei Docker in `compose.yaml` die erste Zahl ändern (`"9000:8080"`).

## Bedienen

- **Einlagern:** „Barcode scannen“ antippen, Barcode fotografieren, Angaben prüfen, Datum eintragen. Mehrere gleiche Packungen trägst du über „Anzahl“ auf einmal ein, bis zu 500 Stück. Name, Kategorie und Ort merkt sich die App pro Produkt.
- **Ohne Barcode:** Für Obst, Reste oder Selbstgekochtes „Ohne Barcode eintragen“ antippen. Bekannte Namen schlägt das Feld vor.
- **USB-Scanner oder Tippen:** Nummer ins Feld unter „Barcode scannen“ eingeben.
- **Datum vorschlagen:** Hast du ein Produkt schon einmal eingelagert, bietet „Wie sonst“ die übliche Haltbarkeit an. Es zählt aber das Datum auf der Packung.
- **Dein Name:** Beim ersten Mal trägst du ihn bei „Eingelagert von“ ein. Der Browser merkt ihn sich und schickt ihn danach automatisch mit. Es ist keine Anmeldung: Jeder kann auch einen anderen Namen eintragen.
- **Reiter:** Kühlschrank, Gefrierfach, Vorratsschrank und Lager (für große Bestände) zeigen nur, was dort liegt, „Alles“ den gesamten Bestand. Die Listen sind nach Ablaufdatum sortiert. „Bald essen“ heißt: läuft in höchstens 3 Tagen ab.
- **Entnehmen per Scan (nur Lager):** Den Reiter „Lager“ öffnen, oben auf „Entnehmen“ umschalten und den Barcode scannen. Die App zeigt, wie viele Stück im Lager liegen, und fragt nach Anzahl und Name. Danach ist sie gleich bereit für den nächsten Scan.
- **Entnehmen aus der Liste:** Der Knopf am Produkt öffnet dieselbe Abfrage, an jedem Ort und auch für Produkte ohne Barcode. Auf Wunsch kommt das Produkt gleich auf die Einkaufsliste.
- **Was zuerst weggeht:** Beim Scannen bucht die App zuerst ab, was am frühesten abläuft. Reserviertes kommt zuletzt dran.
- **Ändern:** korrigiert einen Eintrag oder verschiebt ihn an einen anderen Ort. Name, Kategorie und Mindestbestand gelten für alle Exemplare des Produkts.
- **Mindestbestand:** Ist weniger da, kommt das Produkt von selbst auf die Einkaufsliste. Du stellst ihn unter „Ändern“ ein.
- **Reservieren:** Steht bei „Reserviert für“ ein Name, erscheint „Finger weg, gehört …“ und beim Entnehmen ein Hinweis. Gesperrt ist das Produkt nicht.
- **Einkaufsliste:** Wieder eingelagerte Produkte verschwinden von selbst, sobald der Mindestbestand erreicht ist. Von Hand Aufgeschriebenes hakst du mit „Erledigt“ ab.
- **Zuletzt entnommen:** steht unter jedem Bestand: die letzten 10 Entnahmen an diesem Ort mit Name, Menge und Uhrzeit.
- **Verlauf:** zeigt die letzten 200 Vorgänge: wer wann was eingelagert oder entnommen hat. Nach einem Jahr werden sie gelöscht.
- **Inhaltsstoffe:** Der Link beim Produkt öffnet eine Seite mit den Zutaten.
- **Dunkle Darstellung:** richtet sich nach dem Gerät, unten auf der Seite kannst du sie fest einstellen.

## Produktnamen, Kategorien und Inhaltsstoffe

Kennt die App einen Barcode noch nicht, fragt der Server bei [Open Food Facts](https://world.openfoodfacts.org) nach Name und Kategorie. Dorthin gehen nur die Barcode-Nummer und deine Internetadresse. Beides sind Vorschläge, die du ändern kannst. Gespeichert wird, was beim Einlagern im Feld steht. Ohne Internet oder Treffer trägst du beides selbst ein.

Die vielen Kategorien von Open Food Facts fasst die App zu 11 Gruppen zusammen (`KATEGORIEN` in `app.py`). Sie ist für einen vegetarischen Haushalt gedacht: Für Fleisch und Fisch gibt es keine Gruppe, solche Produkte landen unter „Sonstiges“. Für Produkte ohne Kategorie fragt der Server bei jedem Start noch einmal nach, alle 10 Sekunden eines.

Die Inhaltsstoffe werden bei jedem Öffnen der Produktseite frisch abgefragt und nicht gespeichert. Freiwillige tragen sie ein, sie können also fehlen, unvollständig oder veraltet sein. **Bei Allergien zählt nur die Packung.**

## Daten

Alles liegt in `daten/kuehlschrank.db` (SQLite). Datenbanken aus älteren Versionen erweitert die App beim Start von selbst. Zum Sichern den Server kurz stoppen und diese Datei kopieren.

## Sicherheit

Es gibt keine Anmeldung: Jeder im Heimnetz kann Einträge sehen und ändern. Gib den Port deshalb nicht im Router frei.

## Veröffentlichen (nur als Übung)

`static/impressum.html` und `static/datenschutz.html` enthalten alle üblichen Pflichtangaben, die persönlichen Angaben sind Platzhalter in `<mark>`. Vor einer echten Veröffentlichung im Internet fehlen noch:

- echte Angaben statt der Platzhalter, am besten rechtlich geprüft
- eine Anmeldung, sonst kann jeder Einträge ändern und löschen
- HTTPS, zum Beispiel über einen Reverse Proxy

## Tests

    python3 -m unittest

## Fremde Bestandteile

- Barcode-Erkennung: [zxing-wasm](https://github.com/Sec-ant/zxing-wasm) 3.1.9, MIT und Apache 2.0 (`static/zxing-LIZENZ.txt`)
- Schrift: [Sofia Sans](https://github.com/lettersoup/Sofia-Sans), SIL Open Font License 1.1 (`static/schrift-LIZENZ.txt`)
