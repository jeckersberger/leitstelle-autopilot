// The filter "Fehler" of the log: copy errors or report them on GitHub.
"use strict";
{
  let report = {errors: [], text: "", url: null};

  // the clipboard API is missing or refused in some windows, then the old way
  async function copy(text) {
    try { await navigator.clipboard.writeText(text); return true; } catch {}
    const area = document.createElement("textarea"); area.value = text; area.style.cssText = "position:fixed;opacity:0";
    document.body.append(area); area.select();
    try { return document.execCommand("copy"); } catch { return false; } finally { area.remove(); }
  }
  function copyButton(label, text) {
    const b = el("button", "link", label);
    b.onclick = async () => { b.textContent = await copy(text) ? "Kopiert" : "Kopieren nicht möglich"; setTimeout(() => b.textContent = label, 2000); };
    return b;
  }
  // GitHub opens with the text filled in; it is copied too, because a very long one does not fit into the address
  function reportLink(label, text, url) {
    const a = el("a", "link", label); a.href = url; a.target = "_blank"; a.rel = "noopener"; a.onclick = () => { copy(text); };
    return a;
  }
  function actions(copyLabel, item) {
    const box = el("div", "acts"); box.append(copyButton(copyLabel, item.text), reportLink("Auf GitHub melden", item.text, item.url)); return box;
  }

  window.errorList = () => report.errors;
  window.errorActions = e => actions("Kopieren", e);
  window.errorHead = () => {
    const box = el("div", "errhead");
    box.append(el("p", null, "Fehler der letzten 24 Stunden. E-Mail-Adressen und dein Windows-Name werden entfernt. Auf GitHub ist die Meldung öffentlich, du schickst sie dort selbst ab."));
    if (report.errors.length > 1) box.append(actions("Alle kopieren", report));
    return box;
  };
  window.loadErrors = async () => { try { report = await get("/api/errors"); renderFeed(); } catch {} };
  loadErrors();
}
