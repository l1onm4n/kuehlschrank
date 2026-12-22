"use strict";

const element = id => document.getElementById(id);
const [meldung, ueberblick, formular, foto, barcode, produkt, ablauf, einlagern, suche, leer, vorlage,
  uhrzeit, datum, aktualisiert, kategorie, person, filter] =
  ["meldung", "ueberblick", "formular", "foto", "barcode", "produkt", "ablauf", "einlagern", "suche", "leer", "eintrag",
    "uhrzeit", "datum", "aktualisiert", "kategorie", "person", "filter"].map(element);

const relativ = new Intl.RelativeTimeFormat("de", { numeric: "auto" });
const uhrformat = new Intl.DateTimeFormat("de", { hour: "2-digit", minute: "2-digit" });
const datumsformat = new Intl.DateTimeFormat("de", { dateStyle: "full" });
const standformat = new Intl.DateTimeFormat("de", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
const BALD_TAGE = 3;
let bestand = [];
let letzterBarcode = "";
let meldungsUhr;

// Ohne diese Angabe lädt die Bibliothek ihre WASM-Datei aus dem Internet.
ZXingWASM.prepareZXingModule({ overrides: { locateFile: datei => datei } });

function melden(text, fehler = false) {
  clearTimeout(meldungsUhr);
  meldung.textContent = text;
  meldung.classList.toggle("fehler", fehler);
  meldungsUhr = setTimeout(() => { meldung.textContent = ""; }, fehler ? 12000 : 5000);
}

// Der Browser merkt sich den Namen. Sperrt er den Speicher, fragt das Formular eben jedes Mal.
function nameMerken(name) {
  person.defaultValue = name;
  try { localStorage.setItem("person", name); } catch {}
}
try { person.defaultValue = localStorage.getItem("person") ?? ""; } catch {}

const mitFehlermeldung = aktion => async ereignis => {
  try {
    await aktion(ereignis);
  } catch (fehler) {
    melden(fehler.message, true);
  }
};

async function api(methode, pfad, daten) {
  let antwort;
  try {
    antwort = await fetch("api/" + pfad, {
      method: methode,
      headers: { "Content-Type": "application/json" },
      body: daten && JSON.stringify(daten),
    });
  } catch {
    throw new Error("Der Kühlschrank-Server antwortet nicht. Prüfe, ob du im Heimnetz bist und der Server läuft.");
  }
  if (antwort.status === 204) return null;
  const inhalt = await antwort.json();
  if (!antwort.ok) throw new Error(inhalt.fehler);
  return inhalt;
}

function eintragBauen({ id, barcode, name, ablauf, kategorie, person, tage }) {
  const li = vorlage.content.cloneNode(true).firstElementChild;
  li.querySelector("h3").textContent = name;
  li.querySelector(".wann").textContent = relativ.format(tage, "day");
  const time = li.querySelector("time");
  time.dateTime = ablauf;
  time.textContent = ablauf.split("-").reverse().join(".");
  li.querySelector("span").textContent = barcode;
  li.querySelector(".herkunft").textContent = [kategorie, person && `von ${person}`].filter(Boolean).join(" · ");
  const link = li.querySelector("a");
  link.href = `produkt.html?barcode=${barcode}`;
  link.setAttribute("aria-label", `Inhaltsstoffe von ${name}`);
  const knopf = li.querySelector("button");
  knopf.setAttribute("aria-label", `${name} entnehmen`);
  knopf.addEventListener("click", mitFehlermeldung(async () => {
    if (!confirm(`${name} entnehmen?`)) return;
    try {
      await api("DELETE", "bestand/" + id);
      melden(`Entnommen: ${name}`);
    } finally {
      await laden();
    }
  }));
  return li;
}

function anzeigen() {
  const heute = Date.parse(new Date().toLocaleDateString("sv")); // "sv" ergibt JJJJ-MM-TT in Ortszeit
  const alle = bestand.map(p => ({ ...p, tage: Math.round((Date.parse(p.ablauf) - heute) / 864e5) }));
  const begriff = suche.value.trim().toLowerCase();
  const treffer = alle.filter(p => (p.name.toLowerCase().includes(begriff) || p.barcode.includes(begriff))
    && (filter.value === "alle" || p.kategorie === filter.value));

  const faecher = {
    abgelaufen: treffer.filter(p => p.tage < 0),
    bald: treffer.filter(p => p.tage >= 0 && p.tage <= BALD_TAGE),
    frisch: treffer.filter(p => p.tage > BALD_TAGE),
  };
  for (const [fach, produkte] of Object.entries(faecher)) {
    const abschnitt = document.querySelector("section." + fach);
    abschnitt.hidden = !produkte.length;
    abschnitt.querySelector("ul").replaceChildren(...produkte.map(eintragBauen));
  }

  const abgelaufen = alle.filter(p => p.tage < 0).length;
  ueberblick.textContent = `${alle.length} ${alle.length === 1 ? "Produkt" : "Produkte"}`
    + (abgelaufen ? `, davon ${abgelaufen} abgelaufen` : "");
  leer.hidden = treffer.length > 0;
  const auswahl = filter.value === "alle" ? "" : ` in „${filter.selectedOptions[0].text}“`;
  leer.textContent = alle.length ? `Nichts gefunden für „${suche.value.trim()}“${auswahl}.`
    : "Noch nichts eingelagert. Scanne den Barcode deines ersten Produkts.";
}

// Zur Wahl stehen nur Kategorien, die gerade im Kühlschrank vorkommen.
function filterFuellen() {
  const bisher = filter.value;
  const vorhanden = [...kategorie.options].filter(option => bestand.some(p => p.kategorie === option.value));
  filter.replaceChildren(filter.options[0], ...vorhanden.map(({ text, value }) => new Option(text, value)));
  filter.value = bisher;
  if (filter.selectedIndex < 0) filter.value = "alle";
}

async function laden() {
  bestand = await api("GET", "bestand");
  aktualisiert.textContent = standformat.format(new Date());
  filterFuellen();
  anzeigen();
}

function uhrStellen() {
  const jetzt = new Date();
  uhrzeit.textContent = uhrformat.format(jetzt);
  const heute = datumsformat.format(jetzt).replace(", ", "\n");
  if (datum.textContent === heute) return;
  if (datum.textContent) anzeigen(); // Nach Mitternacht stimmen „heute“ und „morgen“ in der Liste sonst nicht mehr.
  datum.textContent = heute;
}

async function barcodeUebernehmen() {
  barcode.value = barcode.value.replace(/\D/g, "");
  const code = barcode.value;
  if (!barcode.validity.valid || code === letzterBarcode) return;
  letzterBarcode = code;
  produkt.value = kategorie.value = "";
  produkt.placeholder = "Name wird gesucht …";
  produkt.focus();
  let gefunden;
  try {
    gefunden = await api("GET", "produkte/" + code);
  } finally {
    if (code === barcode.value) produkt.placeholder = "";
  }
  // Wer inzwischen selbst tippt oder weiterscannt, wird nicht überschrieben.
  if (code !== barcode.value) return;
  kategorie.value ||= gefunden.kategorie;
  if (produkt.value || !gefunden.name) return;
  produkt.value = gefunden.name;
  ablauf.focus();
}

// Liest das Foto in zwei Größen und mehreren Drehungen. Klein liest Unschärfe besser, groß kleine Barcodes.
// Der Barcode gilt erst, wenn zwei Versuche übereinstimmen: Ein einzelner Treffer kann trotz gültiger Prüfziffer falsch sein.
async function barcodeLesen(datei) {
  const bild = await createImageBitmap(datei);
  const leinwand = document.createElement("canvas");
  const stift = leinwand.getContext("2d", { willReadFrequently: true });
  const gesehen = new Map();
  for (const seite of [1200, 2000]) {
    leinwand.width = leinwand.height = seite;
    const faktor = seite / Math.max(bild.width, bild.height);
    for (const grad of [0, 15, -15, 30, -30, 45]) {
      stift.resetTransform();
      stift.fillRect(0, 0, seite, seite);
      stift.translate(seite / 2, seite / 2);
      stift.rotate(grad * Math.PI / 180);
      stift.scale(faktor, faktor);
      stift.drawImage(bild, -bild.width / 2, -bild.height / 2);
      const pixel = stift.getImageData(0, 0, seite, seite);
      const versuch = `${seite}/${grad}`;
      for (const binarizer of ["LocalAverage", "GlobalHistogram"]) {
        const [treffer] = await ZXingWASM.readBarcodes(pixel,
          { formats: ["EAN13", "EAN8"], tryHarder: true, maxNumberOfSymbols: 1, binarizer });
        if (!treffer?.isValid) continue;
        if ((gesehen.get(treffer.text) ?? versuch) !== versuch) return treffer.text;
        gesehen.set(treffer.text, versuch);
      }
    }
  }
  return null;
}

foto.addEventListener("change", mitFehlermeldung(async () => {
  const [datei] = foto.files;
  foto.value = "";
  if (!datei) return;
  melden("Barcode wird gelesen …");
  const code = await barcodeLesen(datei).catch(() => null);
  if (!code) throw new Error("Kein Barcode erkannt. Fotografiere ihn schärfer und näher oder tippe die Nummer ein.");
  melden("");
  barcode.value = code;
  await barcodeUebernehmen();
}));

barcode.addEventListener("change", mitFehlermeldung(barcodeUebernehmen));
// USB-Scanner tippen die Nummer und drücken Enter. Das soll das Formular noch nicht absenden.
barcode.addEventListener("keydown", ereignis => {
  if (ereignis.key !== "Enter") return;
  ereignis.preventDefault();
  mitFehlermeldung(barcodeUebernehmen)();
});

formular.addEventListener("submit", mitFehlermeldung(async ereignis => {
  ereignis.preventDefault();
  const daten = Object.fromEntries(new FormData(formular));
  einlagern.disabled = true; // verhindert doppelte Einträge bei Doppelklick
  try {
    await api("POST", "bestand", daten);
  } finally {
    einlagern.disabled = false;
  }
  nameMerken(daten.person.trim());
  formular.reset();
  letzterBarcode = "";
  // Am Rechner gleich bereit für den USB-Scanner; am Handy würde das nur die Tastatur öffnen.
  (matchMedia("(pointer: fine)").matches ? barcode : foto).focus();
  melden(`Eingelagert: ${daten.name}`);
  await laden();
}));

suche.addEventListener("input", anzeigen);
filter.addEventListener("change", anzeigen);
document.addEventListener("visibilitychange", mitFehlermeldung(async () => {
  if (!document.hidden) await laden();
}));
uhrStellen();
setInterval(uhrStellen, 1000);
mitFehlermeldung(laden)();
