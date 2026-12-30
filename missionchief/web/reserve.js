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
