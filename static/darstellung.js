"use strict";

// Wird im <head> geladen, damit die Seite nicht erst hell aufblitzt. Ohne eigene Wahl gilt die Einstellung des Geräts.
{
  let wahl = "";
  try { wahl = localStorage.getItem("darstellung") ?? ""; } catch {}
  const stil = document.documentElement.style;
  stil.colorScheme = wahl;
  addEventListener("DOMContentLoaded", () => {
    const auswahl = document.getElementById("darstellung");
    if (!auswahl) return;
    auswahl.value = wahl;
    auswahl.addEventListener("change", () => {
      stil.colorScheme = auswahl.value;
      try { localStorage.setItem("darstellung", auswahl.value); } catch {}
    });
  });
}
