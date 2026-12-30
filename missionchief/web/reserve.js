// "Reserve": credits the bot never touches, a setting of each account
(() => {
  const input = document.getElementById("reserve");
  let busy = false, saved = null;
  const show = () => { input.value = saved == null ? "" : fmt(saved); };

  // called with every state of the bot
  window.showReserve = credits => {
    input.disabled = credits == null;
    if (busy) return;
    saved = credits;
    if (document.activeElement !== input) show();
  };

  input.onfocus = () => input.select();
  input.onkeydown = e => {
    if (e.key === "Enter") input.blur();
    if (e.key === "Escape") { show(); input.blur(); }
  };
  input.onchange = async () => {
    const text = input.value.replace(/\s/g, "");
    // "1.000.000" or "1000000"; anything else ("1,5", "1 Mio") would be saved as a wrong amount
    if (!/^(\d+|\d{1,3}(\.\d{3})+)$/.test(text)) {
      show();
      return problem("Bitte die Reserve als ganze Zahl eingeben, zum Beispiel 50.000.");
    }
    const credits = Number(text.replace(/\./g, ""));
    busy = true;
    try { await post("/api/control", {credit_reserve: credits}); saved = credits; problem(""); }
    catch (e) { problem(e.message); }
    busy = false;
    show();
  };
})();

// "Gewinn": percent of the day's income the bot leaves alone
(() => {
  const slider = document.getElementById("profit"), note = document.getElementById("profitNote");
  let dragging = false, state = {};
  const show = () => {
    const keep = Number(slider.value), day = state.today;
    document.getElementById("profitText").textContent = `${keep} %`;
    slider.setAttribute("aria-valuetext", `${keep} Prozent`);
    if (slider.disabled) note.textContent = "";
    else if (state.saving) note.textContent = "Gilt erst ab 50 Wachen. Bis dahin darf der Bot auch Erspartes ausgeben, nur die Reserve bleibt.";
    else if (!day) note.textContent = "Zählt für den ganzen Tag, deine eigenen Käufe eingerechnet.";
    else {
      const allowed = Math.floor(day.earned * (100 - keep) / 100);
      note.textContent = `Heute eingenommen: ${fmt(day.earned)} Credits, davon sollen ${fmt(day.earned - allowed)} bleiben. ` + (day.spent < allowed
        ? `Ausgeben darf der Bot heute noch höchstens ${fmt(allowed - day.spent)}.` : "Heute gibt der Bot nichts mehr aus, bis wieder genug hereinkommt.");
    }
  };

  // called with every state of the bot
  window.showProfit = s => {
    state = s;
    slider.disabled = s.keep_profit == null;
    if (!dragging && !slider.disabled) slider.value = s.keep_profit;
    show();
  };

  slider.oninput = () => { dragging = true; show(); };
  slider.onchange = async () => {
    try { await post("/api/control", {keep_profit: Number(slider.value)}); problem(""); }
    catch (e) { problem(e.message); }
    dragging = false;
  };
})();
