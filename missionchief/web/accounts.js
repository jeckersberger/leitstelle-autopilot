// The row of accounts at the top. Every account has its own bot with its own address, so choosing one opens its page.
"use strict";
{
  const STATUS = {paused: "Pause", login: "Anmeldung nötig", starting: "startet", restarting: "meldet sich neu an", stopped: "beendet", stale: "keine Rückmeldung"};
  const START_SECONDS = 60;
  let info = null, busy = 0;

  const others = () => info ? info.accounts.filter(a => a.n !== info.current) : [];
  const runs = a => a.status !== "stopped" && a.status !== "stale";
  const label = a => a.n === busy ? "wird geöffnet …" : STATUS[a.status] || (a.red ? `${a.red} ${a.red === 1 ? "Einsatz wartet" : "Einsätze warten"}` : "alles versorgt");

  // only leave this page when the other one really answers, else the window would show an error page
  async function answers(port) {
    try { await fetch(`http://127.0.0.1:${port}/`, {mode: "no-cors", cache: "no-store", signal: AbortSignal.timeout(2000)}); return true; } catch { return false; }
  }
  async function open(n, port, seconds) {
    busy = n; render();
    for (const end = Date.now() + seconds * 1000; Date.now() < end; await new Promise(r => setTimeout(r, 700)))
      if (await answers(port)) { location.href = `http://127.0.0.1:${port}/`; return true; }
    busy = 0; render(); return false;
  }
  async function start(body) {
    try {
      const made = await post("/api/accounts", body);
      if (!await open(made.n, made.port, START_SECONDS)) problem(`Account ${made.n} ist nicht gestartet.`);
    } catch (e) { problem(e.message); }
  }
  async function choose(a) {
    if (busy || a.n === info.current) return;
    if (!runs(a)) return start({action: "start", n: a.n});
    if (!await open(a.n, a.port, 6)) problem(`Account ${a.n} antwortet gerade nicht.`);
  }

  function render() {
    const box = $("accounts"); if (!info) return;
    box.hidden = false; box.replaceChildren();
    if (info.accounts.length > 1) for (const a of info.accounts) {
      const b = el("button", "account " + (runs(a) ? a.red ? "is-red" : `is-${a.status}` : "is-off"));
      b.append(el("i"), el("strong", null, `Account ${a.n}`), el("span", null, a.account || "noch nicht angemeldet"), el("em", null, label(a)));
      if (a.n === info.current) b.setAttribute("aria-current", "true"); else if (!runs(a)) b.title = "Klicken, um diesen Bot zu starten";
      b.onclick = () => choose(a); box.append(b);
    }
    if (info.accounts.length < info.max) {
      const add = el("button", "link", "Account hinzufügen"); add.disabled = !!busy; add.onclick = () => { add.disabled = true; start({action: "add"}); };
      box.append(add);
    }
    const alive = !$("stopBot").hidden;
    $("stopAll").hidden = !alive || !others().some(runs); $("accountRemove").hidden = !alive || info.current === 1;
  }

  // after this bot has ended: show another one that runs; false if there is none
  window.leaveAccount = () => { const next = others().find(runs); if (next) open(next.n, next.port, 6); return !!next; };
  // the login page: an added account nobody has logged in to yet is given up again, else another one is shown
  let unused = false;
  window.canLeave = login => { unused = !!info && info.current !== 1 && !login.account; return unused || others().some(runs); };
  window.leaveLogin = () => unused ? dropAccount() : leaveAccount();
  async function dropAccount() {
    try { await post("/api/stop", {remove: true}); stopping = true; if (!leaveAccount()) closeWindow(); } catch (e) { problem(e.message); }
  }
  function twice(button, question, action) {
    const text = button.textContent; let armed = 0;
    button.onclick = () => {
      if (Date.now() - armed < 5000) return action();
      armed = Date.now(); button.textContent = question; setTimeout(() => button.textContent = text, 5000);
    };
  }
  twice($("accountRemove"), "Zugangsdaten und Verlauf löschen?", dropAccount);
  twice($("stopAll"), "Wirklich alle beenden?", async () => {
    try { await post("/api/stop", {all: true}); stopping = true; closeWindow(); } catch (e) { problem(e.message); }
  });

  window.loadAccounts = async () => { try { info = await get("/api/accounts"); } catch {} render(); };
  if (!BASE) { loadAccounts(); setInterval(loadAccounts, 5000); }
}
