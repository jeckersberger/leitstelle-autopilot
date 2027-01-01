// The filter "Fehler" of the log: which errors are still there; copy them or report them on GitHub.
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
    const box = el("div", "acts"); box.append(copyButton(copyLabel, item.text), reportLink("Auf GitHub melden", item.text, item.url));
    if (item.known) { const a = el("a", "link", "Schon gemeldet?"); a.href = item.known; a.target = "_blank"; a.rel = "noopener"; box.append(a); }
    return box;
  }

  window.errorList = () => report.errors;
  const STATUS = {open: () => "Offen", unsure: () => "Noch nicht sicher: seit dem Update nicht mehr aufgetreten", fixed: e => `Behoben, geprüft mit Version ${e.fixed_in}`};
  window.errorActions = e => {
    const box = el("div"); box.append(el("div", "status " + e.status, STATUS[e.status](e)), el("div", "status", `${e.code} · ${e.cause}`));
    if (e.status !== "fixed") box.append(actions("Kopieren", e));
    return box;
  };
  function renderCount() {
    const count = s => report.errors.filter(e => e.status === s).length, open = count("open"), unsure = count("unsure");
    $("fErrors").textContent = fmt(open); $("fErrors").className = open ? "down" : "";
    $("fErrorNote").textContent = open ? "Details im Protokoll unter Fehler" : unsure ? `${fmt(unsure)} noch nicht sicher behoben` : "Alles läuft rund";
  }
  window.errorHead = () => {
    const box = el("div", "errhead");
    box.append(el("p", null, "Fehler der letzten 7 Tage. Der Bot prüft selbst, ob sie behoben sind. Jeder Bericht enthält die Fehlerstelle und die letzten Protokollzeilen. Zugangsdaten, E-Mail-Adressen und dein Windows-Name werden entfernt, Namen von Wachen und Einsätzen können vorkommen. Unter „Schon gemeldet?“ siehst du, ob jemand den gleichen Fehler schon gemeldet hat. Auf GitHub ist die Meldung öffentlich, du schickst sie dort selbst ab."));
    if (report.errors.filter(e => e.status !== "fixed").length > 1) box.append(actions("Alle offenen kopieren", report));
    return box;
  };
  window.loadErrors = async () => { try { report = await get("/api/errors"); renderCount(); renderFeed(); } catch {} };
  loadErrors();
}
