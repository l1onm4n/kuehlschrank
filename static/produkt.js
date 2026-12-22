"use strict";

const element = id => document.getElementById(id);

async function laden() {
  const barcode = new URLSearchParams(location.search).get("barcode") ?? "";
  if (!/^[0-9]{8,14}$/.test(barcode)) throw new Error("In der Adresse fehlt ein gültiger Barcode. Öffne das Produkt über die Liste.");
  element("barcode").textContent = `Barcode ${barcode}`;
  const quelle = element("quelle");
  quelle.firstElementChild.href = `https://world.openfoodfacts.org/product/${barcode}`;
  quelle.hidden = false;

  const antwort = await fetch(`api/inhaltsstoffe/${barcode}`).catch(() => {
    throw new Error("Der Kühlschrank-Server antwortet nicht. Prüfe, ob du im Heimnetz bist und der Server läuft.");
  });
  const { name, inhaltsstoffe, fehler } = await antwort.json();
  if (!antwort.ok) throw new Error(fehler);
  if (name) {
    element("name").textContent = name;
    document.title = `${name} – Kühlschrank`;
  }
  element("inhaltsstoffe").textContent = inhaltsstoffe
    || "Zu diesem Produkt sind bei Open Food Facts keine Inhaltsstoffe eingetragen. Schau auf der Packung nach.";
}

laden().catch(fehler => { element("inhaltsstoffe").textContent = fehler.message; });
