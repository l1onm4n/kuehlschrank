"use strict";

const element = id => document.getElementById(id);
const [meldung, ueberblick, formular, foto, barcode, produkt, ablauf, einlagern, suche, leer, vorlage,
  uhrzeit, datum, aktualisiert, kategorie, person, filter, ort, ohne, bekannte, vorschlag, entnehmen, aendern,
  aufschreiben, nimmt] =
  ["meldung", "ueberblick", "formular", "foto", "barcode", "produkt", "ablauf", "einlagern", "suche", "leer", "eintrag",
    "uhrzeit", "datum", "aktualisiert", "kategorie", "person", "filter", "ort", "ohne", "bekannte", "vorschlag",
    "entnehmen", "aendern", "aufschreiben", "nimmt"].map(element);

const relativ = new Intl.RelativeTimeFormat("de", { numeric: "auto" });
const uhrformat = new Intl.DateTimeFormat("de", { hour: "2-digit", minute: "2-digit" });
const datumsformat = new Intl.DateTimeFormat("de", { dateStyle: "full" });
const standformat = new Intl.DateTimeFormat("de", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
const BALD_TAGE = 3;
const modus = document.querySelector(".modus");
const reiter = [...document.querySelectorAll(".reiter a")];
let bestand = [];
let einkauf = [];
let verlauf = [];
let ohneBarcode = [];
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

// Öffnet einen Dialog und liefert den Wert des gedrückten Knopfs. "" heißt abgebrochen.
function fragen(dialog) {
  dialog.returnValue = "";
  dialog.showModal();
  return new Promise(fertig => dialog.addEventListener("close", () => fertig(dialog.returnValue), { once: true }));
}

const stueck = (anzahl, name) => anzahl > 1 ? `${anzahl} × ${name}` : name;

// Alle Exemplare gehören zum selben Produkt und liegen am selben Ort.
async function entnehmenFragen(exemplare) {
  const { name, ort } = exemplare[0];
  const form = entnehmen.querySelector("form");
  const felder = form.elements;
  // Zuerst weg soll, was niemandem gehört, davon das, was am frühesten abläuft: Danach ist der Bestand schon sortiert.
  const sortiert = [...exemplare].sort((a, b) => !!a.reserviert - !!b.reserviert);
  const gewaehlt = () => sortiert.slice(0, Number(felder.anzahl.value));
  form.oninput = () => {
    const besitzer = [...new Set(gewaehlt().map(p => p.reserviert).filter(Boolean))].join(" und ");
    entnehmen.querySelector(".reserviert").textContent = besitzer && `Reserviert für ${besitzer}. Frag lieber vorher nach.`;
  };
  entnehmen.querySelector("h2").textContent = `${name} entnehmen?`;
  entnehmen.querySelector(".da").textContent = `${ort}: ${sortiert.length} da`;
  felder.anzahl.max = sortiert.length;
  felder.anzahl.value = 1;
  felder.person.value = person.defaultValue;
  form.oninput();
  const wahl = await fragen(entnehmen);
  if (!wahl) return;
  const wer = felder.person.value.trim();
  const ids = gewaehlt().map(p => p.id);
  try {
    const { einkaufsliste, rest } = await api("POST", "entnehmen", { ids, person: wer, einkaufen: wahl === "einkaufen" });
    nameMerken(wer);
    melden(`Entnommen: ${stueck(ids.length, name)}. ${ort}: ${rest ? `noch ${rest}` : "nichts mehr"} da.`
      + (einkaufsliste ? " Steht auf der Einkaufsliste." : ""));
  } finally {
    await laden();
  }
}

async function aendernFragen(p) {
  const felder = aendern.querySelector("form").elements;
  for (const feld of ["name", "kategorie", "ablauf", "ort", "reserviert", "mindestbestand"]) felder[feld].value = p[feld];
  felder.anzahl.max = felder.anzahl.value = p.ids.length;
  aendern.querySelector(".stueck").hidden = p.ids.length === 1;
  if (!await fragen(aendern)) return;
  const { anzahl, mindestbestand, ...daten } = Object.fromEntries(new FormData(aendern.querySelector("form")));
  try {
    await api("PUT", "bestand", { ...daten, mindestbestand: Number(mindestbestand), ids: p.ids.slice(0, Number(anzahl)) });
    melden(`Geändert: ${daten.name.trim()}`);
  } finally {
    await laden();
  }
}

function eintragBauen(p) {
  const li = vorlage.content.cloneNode(true).firstElementChild;
  li.querySelector("h3").textContent = stueck(p.ids.length, p.name);
  li.querySelector(".wann").textContent = relativ.format(p.tage, "day");
  const time = li.querySelector("time");
  time.dateTime = p.ablauf;
  time.textContent = p.ablauf.split("-").reverse().join(".");
  const hatBarcode = !p.barcode.startsWith("ohne:");
  li.querySelector("span").textContent = hatBarcode ? p.barcode : "";
  li.querySelector(".herkunft").textContent =
    [p.kategorie, !aktiverReiter().dataset.ort && p.ort, p.person && `von ${p.person}`].filter(Boolean).join(" · ");
  li.querySelector(".reserviert").textContent = p.reserviert && `Finger weg, gehört ${p.reserviert}`;
  const link = li.querySelector("a");
  link.hidden = !hatBarcode;
  link.href = `produkt.html?barcode=${p.barcode}`;
  link.setAttribute("aria-label", `Inhaltsstoffe von ${p.name}`);
  const aktionen = {
    entnehmen: () => entnehmenFragen(bestand.filter(({ id }) => p.ids.includes(id))),
    aendern: () => aendernFragen(p),
  };
  for (const [klasse, aktion] of Object.entries(aktionen)) {
    const knopf = li.querySelector("." + klasse);
    knopf.setAttribute("aria-label", `${p.name} ${knopf.textContent.toLowerCase()}`);
    knopf.addEventListener("click", mitFehlermeldung(aktion));
  }
  return li;
}

// Gleiche Exemplare stehen in einer Zeile: „3 × Joghurt“.
function gruppieren(produkte) {
  const gruppen = new Map();
  for (const p of produkte) {
    const schluessel = JSON.stringify([p.barcode, p.ablauf, p.ort, p.person, p.reserviert]);
    if (!gruppen.has(schluessel)) gruppen.set(schluessel, { ...p, ids: [] });
    gruppen.get(schluessel).ids.push(p.id);
  }
  return [...gruppen.values()];
}

const aktiverReiter = () => reiter.find(link => link.hash === location.hash) ?? reiter[0];

function zeileBauen(...inhalt) {
  const li = document.createElement("li");
  li.append(...inhalt);
  return li;
}

function einkaufBauen({ id, barcode, name, person }) {
  const text = document.createElement("span");
  const herkunft = document.createElement("small");
  herkunft.textContent = person ? `von ${person}` : barcode ? "Mindestbestand unterschritten" : "";
  text.append(name, herkunft);
  const knopf = document.createElement("button");
  knopf.type = "button";
  knopf.textContent = "Erledigt";
  knopf.setAttribute("aria-label", `${name} erledigt`);
  knopf.addEventListener("click", mitFehlermeldung(async () => {
    try {
      await api("DELETE", "einkauf/" + id);
      melden(`Erledigt: ${name}`);
    } finally {
      await laden();
    }
  }));
  return zeileBauen(text, knopf);
}

function verlaufBauen({ zeit, art, name, anzahl, person, ort }) {
  const text = document.createElement("span");
  const wann = document.createElement("small");
  text.append(`${person} hat ${stueck(anzahl, name)} ${art}`, wann);
  wann.textContent = `${standformat.format(new Date(zeit))} · ${ort}`;
  return zeileBauen(text);
}

function anzeigen() {
  const aktiv = aktiverReiter();
  for (const link of reiter) {
    if (link === aktiv) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
    const zahl = link.dataset.ansicht === "einkauf" ? einkauf.length
      : bestand.filter(p => !link.dataset.ort || p.ort === link.dataset.ort).length;
    if (link.firstElementChild) link.firstElementChild.textContent = zahl;
  }
  // Per Scan entnehmen geht nur im Lager.
  modus.hidden = aktiv.dataset.ort !== "Lager";
  if (modus.hidden && nimmt.checked) {
    modus.querySelector("input").checked = true;
    formularLeeren();
  }
  for (const ansicht of ["vorrat", "einkauf", "verlauf"]) element("ansicht-" + ansicht).hidden = ansicht !== aktiv.dataset.ansicht;

  const heute = Date.parse(new Date().toLocaleDateString("sv")); // "sv" ergibt JJJJ-MM-TT in Ortszeit
  const alle = bestand.map(p => ({ ...p, tage: Math.round((Date.parse(p.ablauf) - heute) / 864e5) }));
  const hier = alle.filter(p => !aktiv.dataset.ort || p.ort === aktiv.dataset.ort);
  const begriff = suche.value.trim().toLowerCase();
  const treffer = hier.filter(p => (p.name.toLowerCase().includes(begriff) || p.barcode.includes(begriff))
    && (filter.value === "alle" || p.kategorie === filter.value));

  const faecher = {
    abgelaufen: treffer.filter(p => p.tage < 0),
    bald: treffer.filter(p => p.tage >= 0 && p.tage <= BALD_TAGE),
    frisch: treffer.filter(p => p.tage > BALD_TAGE),
  };
  for (const [fach, produkte] of Object.entries(faecher)) {
    const abschnitt = document.querySelector("section." + fach);
    abschnitt.hidden = !produkte.length;
    abschnitt.querySelector("ul").replaceChildren(...gruppieren(produkte).map(eintragBauen));
  }

  const abgelaufen = alle.filter(p => p.tage < 0).length;
  ueberblick.textContent = `${alle.length} ${alle.length === 1 ? "Produkt" : "Produkte"}`
    + (abgelaufen ? `, davon ${abgelaufen} abgelaufen` : "");
  leer.hidden = treffer.length > 0;
  const gesucht = suche.value.trim() && ` für „${suche.value.trim()}“`;
  const auswahl = filter.value === "alle" ? "" : ` in „${filter.selectedOptions[0].text}“`;
  leer.textContent = hier.length ? `Nichts gefunden${gesucht}${auswahl}.`
    : alle.length ? "Hier liegt gerade nichts."
    : "Noch nichts eingelagert. Scanne den Barcode deines ersten Produkts.";

  const entnommen = verlauf.filter(v => v.art === "entnommen" && (!aktiv.dataset.ort || v.ort === aktiv.dataset.ort)).slice(0, 10);
  element("entnommen").hidden = !entnommen.length;
  element("entnommen").querySelector("ul").replaceChildren(...entnommen.map(verlaufBauen));

  element("einkauf").replaceChildren(...einkauf.map(einkaufBauen));
  element("einkauf-leer").hidden = einkauf.length > 0;
  element("verlauf").replaceChildren(...verlauf.map(verlaufBauen));
  element("verlauf-leer").hidden = verlauf.length > 0;
}

async function laden() {
  [bestand, einkauf, verlauf, ohneBarcode] =
    await Promise.all(["bestand", "einkauf", "verlauf", "ohne-barcode"].map(pfad => api("GET", pfad)));
  bekannte.replaceChildren(...ohneBarcode.map(({ name }) => new Option(name)));
  aktualisiert.textContent = standformat.format(new Date());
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

// Trägt ein, was über das Produkt bekannt ist. Was schon ausgefüllt ist, bleibt.
function gewohntesEintragen(gefunden) {
  kategorie.value ||= gefunden.kategorie;
  if (ort.selectedIndex === 0) {
    ort.value = gefunden.ort || (kategorie.value === "Tiefgekühltes" ? "Gefrierfach" : ort.value);
  }
  vorschlag.hidden = !gefunden.tage;
  if (!gefunden.tage) return;
  // Nur ein Vorschlag zum Antippen: Es zählt das Datum auf der Packung.
  const tag = new Date();
  tag.setDate(tag.getDate() + gefunden.tage);
  vorschlag.value = tag.toLocaleDateString("sv");
  vorschlag.textContent = `Wie sonst: ${tag.toLocaleDateString("de", { day: "2-digit", month: "2-digit", year: "numeric" })}`;
}

function formularLeeren(mitBarcode = true) {
  formular.reset();
  letzterBarcode = "";
  vorschlag.hidden = true;
  formular.classList.toggle("ohne", !mitBarcode);
  barcode.disabled = !mitBarcode;
  ohne.textContent = mitBarcode ? "Ohne Barcode eintragen" : "Doch mit Barcode";
  if (mitBarcode) produkt.removeAttribute("list");
  else produkt.setAttribute("list", "bekannte");
}

// Am Rechner gleich bereit für den USB-Scanner; am Handy würde das nur die Tastatur öffnen.
function bereitZumScannen() {
  (matchMedia("(pointer: fine)").matches ? barcode : foto).focus();
}

async function gescanntesEntnehmen(code) {
  barcode.value = "";
  await laden();
  const exemplare = bestand.filter(p => p.barcode === code && p.ort === "Lager");
  if (!exemplare.length) throw new Error(`Vom Barcode ${code} liegt nichts im Lager.`);
  try {
    await entnehmenFragen(exemplare);
  } finally {
    bereitZumScannen();
  }
}

async function barcodeUebernehmen() {
  barcode.value = barcode.value.replace(/\D/g, "");
  const code = barcode.value;
  if (!barcode.validity.valid || code === letzterBarcode) return;
  if (nimmt.checked) return gescanntesEntnehmen(code);
  letzterBarcode = code;
  produkt.value = kategorie.value = "";
  ort.selectedIndex = 0;
  vorschlag.hidden = true;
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
  gewohntesEintragen(gefunden);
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
  formularLeeren();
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

modus.addEventListener("change", () => formularLeeren());
ohne.addEventListener("click", () => {
  const mitBarcode = formular.classList.contains("ohne");
  formularLeeren(mitBarcode);
  (mitBarcode ? barcode : produkt).focus();
});
produkt.addEventListener("change", () => {
  const name = produkt.value.trim().toLowerCase();
  const gefunden = barcode.disabled && ohneBarcode.find(p => p.name.toLowerCase() === name);
  if (gefunden) gewohntesEintragen(gefunden);
});
vorschlag.addEventListener("click", () => {
  ablauf.value = vorschlag.value;
  ablauf.focus();
});

formular.addEventListener("submit", mitFehlermeldung(async ereignis => {
  ereignis.preventDefault();
  const daten = Object.fromEntries(new FormData(formular));
  daten.anzahl = Number(daten.anzahl);
  einlagern.disabled = true; // verhindert doppelte Einträge bei Doppelklick
  try {
    await api("POST", "bestand", daten);
  } finally {
    einlagern.disabled = false;
  }
  nameMerken(daten.person.trim());
  formularLeeren();
  bereitZumScannen();
  melden(`Eingelagert: ${stueck(daten.anzahl, daten.name.trim())}`);
  await laden();
}));

// Der Filter bietet dieselben Kategorien an wie das Formular, „Ohne Kategorie“ steht zuletzt.
const [ohneKategorie, ...gruppen] = kategorie.options;
const kopieren = optionen => optionen.map(({ text, value }) => new Option(text, value));
filter.append(...kopieren([...gruppen, ohneKategorie]));
aendern.querySelector("[name=kategorie]").append(...kopieren([...kategorie.options]));
aendern.querySelector("[name=ort]").append(...kopieren([...ort.options]));

aufschreiben.addEventListener("submit", mitFehlermeldung(async ereignis => {
  ereignis.preventDefault();
  const { name } = Object.fromEntries(new FormData(aufschreiben));
  await api("POST", "einkauf", { name, person: person.defaultValue });
  aufschreiben.reset();
  await laden();
}));
addEventListener("hashchange", anzeigen);

suche.addEventListener("input", anzeigen);
filter.addEventListener("change", anzeigen);
document.addEventListener("visibilitychange", mitFehlermeldung(async () => {
  if (!document.hidden) await laden();
}));
uhrStellen();
setInterval(uhrStellen, 1000);
mitFehlermeldung(laden)();
