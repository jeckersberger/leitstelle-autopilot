// Where the bot builds: the core, the zone around it and the strip that follows once the zone is full. Everything
// is computed by the bot (area_map.py) for the width set with the slider; dragging only previews it. The strip the
// bot added last is marked with its date. Drag moves the map; buttons, double click, + and - zoom, the wheel after a click.
(() => {
  const SVG = "http://www.w3.org/2000/svg", TILE = 256, HEIGHT = 440, KIND = {0: "Feuerwache", 2: "Rettungswache", 6: "Polizeiwache"};
  const $id = id => document.getElementById(id), box = $id("map"), slider = $id("belt");
  let area = null, wanted = null, dragging = false, drawnTiles = "", timer = 0, view = null, shown = null, active = false;

  const world = (lat, lng, z) => { const s = Math.sin(lat * Math.PI / 180), n = TILE * 2 ** z;
    return [(lng + 180) / 360 * n, (0.5 - Math.log((1 + s) / (1 - s)) / (4 * Math.PI)) * n]; };
  const shape = (name, attrs = {}, children = []) => { const e = document.createElementNS(SVG, name);
    for (const k in attrs) e.setAttribute(k, attrs[k]); e.append(...children); return e; };
  const title = text => { const t = shape("title"); t.textContent = text; return t; };
  const place = (x, y, z) => { const n = TILE * 2 ** z; return [Math.atan(Math.sinh(Math.PI * (1 - 2 * y / n))) * 180 / Math.PI, x / n * 360 - 180]; };
  const day = ts => new Date(ts * 1000).toLocaleDateString("de-DE", {day: "2-digit", month: "2-digit"});
  const count = (n, one, many) => `${n} ${n === 1 ? one : many}`;

  function draw() {
    if (!area || !box.clientWidth) return;
    const width = box.clientWidth, main = area.core, lats = main.map(b => b[0]), lngs = main.map(b => b[1]);
    const next = area.reach_km + (area.can_grow ? area.belt_km : 0), bounds = [Math.max(...lats), Math.min(...lngs), Math.min(...lats), Math.max(...lngs)];
    let mid = [(bounds[0] + bounds[2]) / 2, (bounds[1] + bounds[3]) / 2], perKm = z => TILE * 2 ** z / (40075 * Math.cos((bounds[0] + bounds[2]) / 2 * Math.PI / 180));
    let z = 13;
    for (; z > 5; z--) {
      const [x1, y1] = world(bounds[0], bounds[1], z), [x2, y2] = world(bounds[2], bounds[3], z), edge = 2 * next * perKm(z);
      if (x2 - x1 + edge <= width + 40 && y2 - y1 + edge <= HEIGHT) break;
    }
    if (view) { z = view.z; mid = [view.lat, view.lng]; }
    shown = {z, lat: mid[0], lng: mid[1]}; $id("mapReset").hidden = !view;
    const [cx, cy] = world(...mid, z), left = cx - width / 2, top = cy - HEIGHT / 2, at = (lat, lng) => { const [x, y] = world(lat, lng, z); return [x - left, y - top]; };

    const key = [z, Math.round(left), Math.round(top), width].join();
    if (key !== drawnTiles) {
      drawnTiles = key; const tiles = [];
      for (let x = Math.floor(left / TILE) - 1; x * TILE < left + width + TILE; x++) for (let y = Math.max(0, Math.floor(top / TILE) - 1); y * TILE < top + HEIGHT + TILE; y++) {
        const img = new Image(TILE, TILE); img.alt = ""; img.src = `https://tile.openstreetmap.org/${z}/${x}/${y}.png`; img.onerror = () => img.remove();
        img.style.left = Math.round(x * TILE - left) + "px"; img.style.top = Math.round(y * TILE - top) + "px"; tiles.push(img);
      }
      box.querySelector(".tiles").replaceChildren(...tiles);
    }

    const points = main.map(b => at(b[0], b[1])), highest = points.reduce((a, b) => b[1] < a[1] ? b : a);
    const coreKm = Math.min(2, area.reach_km / 2); let lastLabel = Infinity;
    const all = {x: -width, y: -HEIGHT, width: 3 * width, height: 3 * HEIGHT, fill: "#fff"};
    const discs = (km, less = 0) => points.map(([x, y]) => shape("circle", {cx: x, cy: y, r: Math.max(0, km * perKm(z) - less)}));
    const svg = shape("svg", {width, height: HEIGHT, role: "img", "aria-label": $id("mapText").textContent});
    // only the outer edge of the overlapping discs: their inside is cut away with a mask
    const edge = (km, name) => { const mask = shape("mask", {id: name, maskUnits: "userSpaceOnUse", ...all}, [shape("rect", all), shape("g", {fill: "#000"}, discs(km, 1))]);
      return [mask, shape("g", {class: name, mask: `url(#${name})`}, discs(km))]; };
    if (area.can_grow) svg.append(...edge(next, "edge-next"));
    const old = area.grown ? area.reach_km - area.belt_km : area.reach_km;
    svg.append(shape("g", {class: "zone"}, discs(old)));
    if (area.grown) svg.append(shape("mask", {id: "newest", maskUnits: "userSpaceOnUse", ...all}, [shape("rect", all), shape("g", {fill: "#000"}, discs(old))]),
      shape("g", {mask: "url(#newest)"}, [shape("g", {class: "zone new"}, discs(area.reach_km))]), ...edge(old, "edge-old"));
    svg.append(...edge(area.reach_km, area.grown ? "edge-new" : "edge-zone"), shape("g", {class: "core"}, discs(coreKm)), ...edge(coreKm, "edge-core"));
    for (const [lat, lng, , name] of area.buildings) { const [x, y] = at(lat, lng); svg.append(shape("circle", {cx: x, cy: y, r: 3.5, class: "own"}, [title(name)])); }
    for (const s of area.open || []) { const [x, y] = at(s.lat, s.lng); svg.append(shape("circle", {cx: x, cy: y, r: 6, class: "open"}, [title(`Geplant: ${KIND[s.type] || "Wache"} ${s.name}`)])); }
    // from the inside out; where two edges are too close, the outer label moves up
    const label = (km, text, name) => { lastLabel = Math.min(lastLabel - 20, highest[1] - km * perKm(z) + 17);
      const t = shape("text", {x: highest[0], y: lastLabel, class: name}); t.textContent = text; svg.append(t); };
    label(coreKm, "Kern", "t-core"); label(old, "Randzone", "t-zone");
    if (area.grown) label(area.reach_km, `neu seit ${day(area.grown)}`, "t-new");
    if (area.can_grow) label(next, "kommt danach", "t-next");
    const layer = box.querySelector(".layer"); layer.style.transform = ""; layer.querySelector("svg")?.remove(); layer.append(svg);
  }

  // x, y: point of the map that stays where it is
  function zoom(step, x = box.clientWidth / 2, y = HEIGHT / 2) {
    if (!shown) return;
    const z = Math.min(17, Math.max(5, shown.z + step)), dx = x - box.clientWidth / 2, dy = y - HEIGHT / 2, [cx, cy] = world(shown.lat, shown.lng, shown.z), f = 2 ** (z - shown.z);
    const [lat, lng] = place((cx + dx) * f - dx, (cy + dy) * f - dy, z); view = {z, lat, lng}; draw();
  }
  function move(dx, dy) { const [cx, cy] = world(shown.lat, shown.lng, shown.z), [lat, lng] = place(cx - dx, cy - dy, shown.z); view = {z: shown.z, lat, lng}; draw(); }
  const spot = e => { const r = box.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; };
  const fingers = new Map(); let from = null, spread = 0;
  const gap = () => { const [a, b] = [...fingers.values()]; return Math.hypot(a[0] - b[0], a[1] - b[1]); };
  box.onpointerdown = e => { if (e.target.closest("a,button") || e.button) return; active = true; box.setPointerCapture(e.pointerId); fingers.set(e.pointerId, spot(e));
    from = fingers.size === 1 ? spot(e) : null; if (fingers.size === 2) spread = gap(); };
  box.onpointermove = e => { if (!fingers.has(e.pointerId)) return; fingers.set(e.pointerId, spot(e));
    if (fingers.size === 2) { const now = gap(), [a, b] = [...fingers.values()]; if (now > spread * 1.5 || now < spread / 1.5) { zoom(now > spread ? 1 : -1, (a[0] + b[0]) / 2, (a[1] + b[1]) / 2); spread = now; } }
    else if (from) { const [x, y] = spot(e); box.querySelector(".layer").style.transform = `translate(${x - from[0]}px,${y - from[1]}px)`; } };
  box.onpointerup = box.onpointercancel = e => { if (!fingers.delete(e.pointerId) || !from) return; const [x, y] = spot(e), dx = x - from[0], dy = y - from[1]; from = null; if (Math.hypot(dx, dy) > 3) move(dx, dy); else box.querySelector(".layer").style.transform = ""; };
  box.onpointerleave = () => active = false;
  box.addEventListener("wheel", e => { if (!active && !e.ctrlKey) return; e.preventDefault(); if (Date.now() - spread < 120) return; spread = Date.now(); zoom(e.deltaY < 0 ? 1 : -1, ...spot(e)); }, {passive: false});
  box.ondblclick = e => { if (!e.target.closest("button")) zoom(1, ...spot(e)); };
  box.onkeydown = e => { if (e.target !== box) return; const go = {ArrowLeft: [80, 0], ArrowRight: [-80, 0], ArrowUp: [0, 80], ArrowDown: [0, -80]}[e.key];
    if (go) move(...go); else if (e.key === "+") zoom(1); else if (e.key === "-") zoom(-1); else return; e.preventDefault(); };
  $id("mapIn").onclick = () => zoom(1); $id("mapOut").onclick = () => zoom(-1); $id("mapReset").onclick = () => { view = null; draw(); };

  function describe() {
    const has = !!area; box.hidden = $id("mapLegend").hidden = $id("zoneBox").hidden = !has; $id("zoneNew").hidden = !area?.grown;
    if (!has) { $id("mapText").textContent = "Der Bot liest deine Gebäude nach dem Start ein, dann erscheint hier die Karte."; return; }
    const missing = area.open?.length, all = area.built + (missing || 0), share = all ? Math.floor(area.built / all * 100) : 100;
    $id("mapText").textContent = missing == null ? "Der Bot lädt gerade die echten Wachen für dieses Gebiet …"
      : missing ? `In der Randzone ${missing === 1 ? "fehlt" : "fehlen"} noch ${count(missing, "Wache", "Wachen")}. Die baut der Bot zuerst.`
      : area.can_grow ? "Alle echten Wachen auf der Karte sind gebaut. Der Bot erweitert die Randzone in der nächsten Ausbaurunde." : "Alles gebaut. Weiter außen baut der Bot nicht, die Anfahrten wären zu lang.";
    $id("zoneFill").style.width = share + "%"; $id("zoneFill").parentElement.hidden = missing == null;
    $id("zoneCount").textContent = missing == null ? "" : `${area.built} von ${all} Feuer-, Rettungs- und Polizeiwachen gebaut (${share} %)`;
    if (area.grown) $id("zoneNew").textContent = `Neuer Streifen freigegeben am ${day(area.grown)} um ${clock(area.grown)} Uhr: Der Bot baut jetzt bis ${area.reach_km} statt ${area.reach_km - area.belt_km} km um den Kern.`;
    $id("beltNote").textContent = (area.strips > 1 ? `Die Randzone reicht inzwischen ${area.reach_km} km weit. ` : "") + (area.can_grow ? `Sind alle echten Wachen darin gebaut, kommt von selbst ein Streifen von ${area.belt_km} km dazu.` : "");
  }

  async function load(km) {
    wanted = km;
    try { const fresh = await get(`/api/area?belt=${km}`); if (wanted !== km) return; area = fresh; } catch { return; }
    describe(); draw();
    if (area && area.open == null) { clearTimeout(timer); timer = setTimeout(() => { if (!dragging) load(wanted); }, 5000); }
  }
  const show = km => { $id("beltText").textContent = `${km} km`; slider.setAttribute("aria-valuetext", `${km} Kilometer`); };

  // called with every state of the bot
  window.showBelt = km => { if (dragging || !km || Number(slider.value) === km && wanted === km) return; slider.value = km; show(km); load(km); };
  window.loadArea = () => { if (!dragging && wanted) load(wanted); };
  slider.oninput = () => { dragging = true; const km = Number(slider.value); show(km); clearTimeout(timer); timer = setTimeout(() => load(km), 120); };
  slider.onchange = async () => { try { await post("/api/control", {belt_km: Number(slider.value)}); problem(""); } catch (e) { problem(e.message); } dragging = false; };
  new ResizeObserver(draw).observe(box.parentElement);
  describe();
})();
