"use strict";
const TOKEN = new URLSearchParams(location.hash.slice(1)).get("t") || sessionStorage.getItem("t") || "";
sessionStorage.setItem("t", TOKEN);
history.replaceState(null, "", location.pathname);

const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

let state = { mode: null, devices: [], scenes: [] };
let room = localStorage.getItem("room") || "*";
let openId = null;           // device whose sheet is open
const pending = new Map();   // id -> {patch, until}: optimistic values that polls must not undo yet

async function api(path, body) {
  const res = await fetch("/api/" + path, {
    method: body === undefined ? "GET" : "POST",
    headers: { "X-Token": TOKEN, "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || res.statusText);
  return data;
}

let toastTimer;
function toast(msg, info) {
  const t = $("#toast");
  t.textContent = msg; t.className = "toast" + (info ? " info" : ""); t.hidden = false;
  clearTimeout(toastTimer); toastTimer = setTimeout(() => (t.hidden = true), 3500);
}

// ---------------------------------------------------------------- icons
const P = {
  bulb: '<path d="M9 18h6M10 21h4M12 3a6 6 0 0 0-3.5 10.9c.6.5 1 1.2 1 2.1h5c0-.9.4-1.6 1-2.1A6 6 0 0 0 12 3z"/>',
  plug: '<path d="M9 3v5M15 3v5M6 8h12v3a6 6 0 0 1-12 0zM12 17v4"/>',
  switch: '<rect x="6" y="3" width="12" height="18" rx="3"/><path d="M12 7v5"/>',
  ac: '<path d="M12 2v20M4.5 6.5l15 11M19.5 6.5l-15 11M9 4l3 2 3-2M9 20l3-2 3 2"/>',
  heat: '<path d="M12 21a6 6 0 0 0 6-6c0-4-3-6-4-10-2 2-3 4-3 6-1-1-2-2-2-3-2 2-3 4-3 7a6 6 0 0 0 6 6z"/>',
  cover: '<path d="M4 3h16M5 3v18M19 3v18M5 8h14M5 12h14M5 16h14"/>',
  sensor: '<path d="M14 14.8V5a2 2 0 0 0-4 0v9.8a4 4 0 1 0 4 0z"/><path d="M12 11v6"/>',
  other: '<circle cx="12" cy="12" r="8"/><path d="M12 8v4l2 2"/>',
  scene: '<path d="M12 3l2.4 5.6L20 9.3l-4.3 3.9L17 19l-5-3-5 3 1.3-5.8L4 9.3l5.6-.7z"/>',
  dots: '<circle cx="12" cy="5" r="1.6"/><circle cx="12" cy="12" r="1.6"/><circle cx="12" cy="19" r="1.6"/>',
};
const svg = (name) => `<svg viewBox="0 0 24 24">${P[name]}</svg>`;
function iconFor(d) {
  if (d.kind === "light") return "bulb";
  if (d.kind === "plug") return "plug";
  if (d.kind === "climate") return ["wk", "qn", "rs", "wkf"].includes(d.category) ? "heat" : "ac";
  return P[d.kind] ? d.kind : "other";
}

const MODES = { cold: "Холод", cool: "Холод", hot: "Тепло", heat: "Тепло", auto: "Авто", wind: "Вентилятор", fan: "Вентилятор",
  dehumidification: "Осушення", wet: "Осушення", dry: "Осушення", eco: "Еко", comfortable: "Комфорт", manual: "Ручний", smart: "Розумний", sleep: "Сон" };
const FANS = { auto: "Авто", low: "Низька", mid: "Середня", middle: "Середня", high: "Висока", strong: "Максимум", mute: "Тихо" };
const t = (map, k) => map[k] || k;

// ---------------------------------------------------------------- state
function merged(d) {
  const p = pending.get(d.id);
  if (!p) return d;
  if (Date.now() > p.until) { pending.delete(d.id); return d; }
  return { ...d, ...p.patch };
}
const dev = (id) => { const d = state.devices.find((x) => x.id === id); return d && merged(d); };

function optimistic(id, patch) {
  const old = pending.get(id);
  pending.set(id, { patch: { ...(old && Date.now() < old.until ? old.patch : {}), ...patch }, until: Date.now() + 5000 });
}

async function command(id, action, value, patch) {
  if (patch) optimistic(id, patch);
  render();
  try {
    await api("command", { id, action, value });
  } catch (e) {
    pending.delete(id);
    toast(e.message);
    await load();
  }
}

let loading = false;
async function load() {
  if (loading) return;
  loading = true;
  try {
    state = await api("state");
    render();
  } catch (e) {
    if (String(e.message) === "forbidden") toast("Перезапустіть програму");
  } finally { loading = false; }
}

// ---------------------------------------------------------------- render
function stateText(d) {
  if (!d.online) return "Не в мережі";
  switch (d.kind) {
    case "light": return d.on ? (d.brightness != null ? `${d.brightness}%` : "Увімкнено") : "Вимкнено";
    case "climate": {
      if (!d.on) return d.current != null ? `Вимкнено · ${fmtT(d.current)}` : "Вимкнено";
      const m = d.mode ? t(MODES, d.mode) + " · " : "";
      return `${m}${d.target != null ? fmtT(d.target) : "Увімкнено"}`;
    }
    case "cover": return d.position != null ? `Відкрито на ${d.position}%` : "Штори";
    case "sensor": return [d.temperature != null && fmtT(d.temperature), d.humidity != null && `${d.humidity}%`].filter(Boolean).join(" · ") || "Датчик";
    default: {
      let s = d.on ? "Увімкнено" : "Вимкнено";
      const ch = d.channels || [];
      if (ch.length > 1) s = `${ch.filter((c) => c.on).length} з ${ch.length} увімкнено`;
      if (d.on && d.power_w) s += ` · ${d.power_w} Вт`;
      if (!ch.length) s = d.temperature != null ? fmtT(d.temperature) : "Пристрій";
      return s;
    }
  }
}
const fmtT = (v) => `${Number(v).toLocaleString("uk-UA", { maximumFractionDigits: 1 })}°`;

function lightColor(d) {
  if (!d.on) return null;
  if (d.mode === "colour" && d.color) return `hsl(${d.color.h} ${Math.max(35, d.color.s)}% 62%)`;
  if (d.temp != null) { // warm (0) .. cool (100)
    const k = d.temp / 100;
    return `rgb(${255 - 40 * k | 0} ${200 + 40 * k | 0} ${110 + 145 * k | 0})`;
  }
  return null;
}

function tileHTML(d) {
  const on = d.kind !== "sensor" && d.kind !== "cover" && d.on;
  const cls = ["tile", on && "on", d.kind === "climate" && iconFor(d) === "ac" && "cool", !d.online && "offline"].filter(Boolean).join(" ");
  const glow = d.kind === "light" ? lightColor(d) : null;
  const bar = d.kind === "light" && d.on && d.brightness != null ? `<span class="bar" style="width:${d.brightness}%"></span>` : "";
  return `<div class="${cls}" data-id="${esc(d.id)}" style="${glow ? `--glow:${glow}` : ""}" tabindex="0">
    <span class="ic">${svg(iconFor(d))}</span>
    <button class="more" data-more title="Більше">${svg("dots")}</button>
    <div><div class="name" title="${esc(d.name)}">${esc(d.name)}</div><div class="state">${esc(stateText(d))}</div></div>${bar}
  </div>`;
}

function render() {
  $("#login").hidden = state.mode !== "signed_out";
  $("#home").hidden = state.mode === "signed_out" || !state.mode;
  $("#menuBtn").hidden = state.mode === "signed_out";
  const badge = $("#badge");
  badge.hidden = state.mode !== "demo";
  badge.textContent = "Демо";
  document.querySelector('[data-act="logout"]').textContent = state.mode === "demo" ? "Вийти з демо" : "Вийти з акаунта Smart Life";
  if (state.mode === "signed_out") {
    $("#loginMsg").textContent = state.error || $("#loginMsg").textContent;
    return;
  }
  if (!state.devices) return;

  const devices = state.devices.map(merged);
  const rooms = [...new Set(devices.map((d) => d.room))];
  if (room !== "*" && !rooms.includes(room)) room = "*";

  $("#scenes").innerHTML = (state.scenes || []).map((s) =>
    `<button class="scene" data-scene="${esc(s.id)}" data-home="${esc(s.home_id)}">${svg("scene")}${esc(s.name)}</button>`).join("");

  $("#rooms").innerHTML = [["*", "Усі"], ...rooms.map((r) => [r, r])].map(([k, label]) =>
    `<button data-room="${esc(k)}" class="${k === room ? "active" : ""}">${esc(label)}</button>`).join("");

  const shown = room === "*" ? rooms : [room];
  let html = state.error ? `<div class="banner">${esc(state.error)}</div>` : "";
  for (const r of shown) {
    const list = devices.filter((d) => d.room === r);
    const onCount = list.filter((d) => d.on && d.kind !== "sensor").length;
    html += `<div class="room-title">${esc(r)}<span class="muted">${onCount ? `увімкнено ${onCount}` : ""}</span></div>
      <div class="tiles">${list.map(tileHTML).join("")}</div>`;
  }
  if (!devices.length) html += `<div class="empty">У цьому акаунті ще немає пристроїв.</div>`;
  if (!dragging) $("#grid").innerHTML = html;
  if (openId) renderSheet();
}

// ---------------------------------------------------------------- sheet
function sw(on, attrs) { return `<button class="switch ${on ? "on" : ""}" ${attrs}></button>`; }

function renderSheet() {
  const d = dev(openId);
  if (!d) return closeSheet();
  $("#sheetTitle").textContent = d.name;
  $("#sheetSub").textContent = `${d.room} · ${stateText(d)}`;
  const body = $("#sheetBody");
  if (body.contains(document.activeElement) && document.activeElement.type === "range") return; // don't fight the slider
  let h = "";
  if (!d.online) h += `<div class="banner">Хмара Smart Life каже, що пристрій не в мережі. Команди все одно надсилаються: якщо він працює, статус оновиться.</div>`;

  if (d.kind === "light") {
    h += `<div class="row"><b>Живлення</b>${sw(d.on, 'data-power')}</div>`;
    const caps = d.caps || [];
    if (caps.includes("brightness")) h += `<div class="label">Яскравість · ${d.brightness != null ? d.brightness + "%" : "невідомо"}</div>
      <input type="range" class="r-bright" min="1" max="100" value="${d.brightness ?? 50}" data-range="brightness">`;
    if (caps.includes("temp")) h += `<div class="label">Відтінок білого</div>
      <input type="range" class="r-temp" min="0" max="100" value="${d.temp ?? 50}" data-range="temp">`;
    if (caps.includes("color")) {
      const col = d.color || { h: 30, s: 100 };
      h += `<div class="label">Колір</div><div class="swatches">${[[0, 100], [30, 100], [55, 100], [120, 90], [190, 100], [230, 100], [280, 90], [320, 80]]
        .map(([hh, ss]) => `<button style="background:hsl(${hh} ${ss}% 55%)" data-color="${hh},${ss}"></button>`).join("")}</div>
        <div class="label">Тон</div><input type="range" class="r-hue" min="0" max="359" value="${col.h}" data-range="hue">
        <div class="label">Насиченість</div><input type="range" class="r-sat" style="--hue-c:hsl(${col.h} 100% 50%)" min="0" max="100" value="${col.s}" data-range="sat">`;
    }
  } else if (d.kind === "climate") {
    h += `<div class="row"><b>Живлення</b>${sw(d.on, 'data-power')}</div>`;
    if (d.target != null) h += `<div class="thermo"><button data-step="-1">−</button><div class="big">${fmtT(d.target)}</div><button data-step="1">+</button></div>`;
    if (d.current != null) h += `<div class="muted" style="text-align:center">У кімнаті ${fmtT(d.current)}</div>`;
    if (d.modes?.length) h += `<div class="label">Режим</div><div class="chips">${d.modes.map((m) =>
      `<button data-mode="${esc(m)}" class="${m === d.mode ? "active" : ""}">${esc(t(MODES, m))}</button>`).join("")}</div>`;
    if (d.fans?.length) h += `<div class="label">Вентилятор</div><div class="chips">${d.fans.map((f) =>
      `<button data-fan="${esc(f)}" class="${f === d.fan ? "active" : ""}">${esc(t(FANS, f))}</button>`).join("")}</div>`;
  } else if (d.kind === "cover") {
    h += `<div class="chips">${(d.actions || []).map((a) => `<button data-cover="${a}">${{ open: "Відкрити", stop: "Стоп", close: "Закрити" }[a]}</button>`).join("")}</div>`;
    if (d.position != null) h += `<div class="label">Положення · ${d.position}%</div>
      <input type="range" class="r-pos" min="0" max="100" value="${d.position}" data-range="position">`;
  } else if (d.channels?.length) {
    if (d.channels.length > 1) h += `<div class="row"><b>Усі</b>${sw(d.on, 'data-power')}</div>`;
    h += d.channels.map((c) => `<div class="row"><span>${esc(d.channels.length === 1 ? "Живлення" : c.label)}</span>${sw(c.on, `data-channel="${esc(c.code)}"`)}</div>`).join("");
    if (d.power_w != null) h += `<div class="row"><span class="muted">Споживання зараз</span><b>${d.power_w} Вт</b></div>`;
  }
  const stats = [d.temperature != null && ["Температура", fmtT(d.temperature)], d.humidity != null && ["Вологість", `${d.humidity}%`],
    d.battery != null && ["Батарея", `${d.battery}%`]].filter(Boolean);
  if (stats.length) h += `<div class="stat" style="margin-top:14px">${stats.map(([k, v]) => `<div><span class="muted small">${k}</span><b>${v}</b></div>`).join("")}</div>`;
  if (!h) h = `<p class="muted">Цей тип пристрою поки що лише показується. Керувати ним можна в Smart Life.</p>`;
  body.innerHTML = h;
}

function openSheet(id) { openId = id; $("#sheet").hidden = false; renderSheet(); }
function closeSheet() { openId = null; $("#sheet").hidden = true; }

// ---------------------------------------------------------------- actions
function toggle(id) {
  const d = dev(id);
  if (!d) return;
  if (d.kind === "cover" || d.kind === "sensor" || (!d.channels?.length && !["light", "climate"].includes(d.kind))) return openSheet(id);
  const on = !d.on;
  const patch = { on };
  if (d.channels) patch.channels = d.channels.map((c) => ({ ...c, on }));
  command(id, "power", on, patch);
}

// drag across a light tile to dim it
let dragging = null;
$("#grid").addEventListener("pointerdown", (e) => {
  const tile = e.target.closest(".tile");
  if (!tile || e.target.closest("[data-more]")) return;
  const d = dev(tile.dataset.id);
  dragging = { tile, id: tile.dataset.id, x: e.clientX, moved: false, dimmable: d && d.kind === "light" && (d.caps || []).includes("brightness") };
});
window.addEventListener("pointermove", (e) => {
  if (!dragging || !dragging.dimmable) return;
  if (!dragging.moved && Math.abs(e.clientX - dragging.x) < 8) return;
  dragging.moved = true;
  const r = dragging.tile.getBoundingClientRect();
  const pct = Math.max(1, Math.min(100, Math.round(((e.clientX - r.left) / r.width) * 100)));
  dragging.pct = pct;
  dragging.tile.classList.add("on", "dragging");
  let bar = dragging.tile.querySelector(".bar");
  if (!bar) { bar = document.createElement("span"); bar.className = "bar"; dragging.tile.appendChild(bar); }
  bar.style.width = pct + "%";
  dragging.tile.querySelector(".state").textContent = pct + "%";
});
window.addEventListener("pointerup", () => {
  const g = dragging; dragging = null;
  if (!g) return;
  if (g.moved && g.pct) command(g.id, "brightness", g.pct, { on: true, brightness: g.pct });
  else if (!g.moved) toggle(g.id);
});

$("#grid").addEventListener("click", (e) => {
  const more = e.target.closest("[data-more]");
  if (more) { e.stopPropagation(); openSheet(more.closest(".tile").dataset.id); }
});
$("#grid").addEventListener("contextmenu", (e) => {
  const tile = e.target.closest(".tile");
  if (tile) { e.preventDefault(); openSheet(tile.dataset.id); }
});
$("#grid").addEventListener("keydown", (e) => {
  const tile = e.target.closest(".tile");
  if (tile && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); toggle(tile.dataset.id); }
});

$("#rooms").addEventListener("click", (e) => {
  const b = e.target.closest("[data-room]");
  if (!b) return;
  room = b.dataset.room; localStorage.setItem("room", room); render();
});

$("#scenes").addEventListener("click", async (e) => {
  const b = e.target.closest("[data-scene]");
  if (!b) return;
  b.classList.add("ran");
  try { await api("scene", { home_id: b.dataset.home, id: b.dataset.scene }); toast(`Сцена «${b.textContent.trim()}» запущена`, true); setTimeout(load, 1500); }
  catch (err) { toast(err.message); }
  setTimeout(() => b.classList.remove("ran"), 1200);
});

$("#sheetBody").addEventListener("click", (e) => {
  const d = dev(openId); if (!d) return;
  const b = e.target.closest("button"); if (!b) return;
  if (b.hasAttribute("data-power")) {
    const on = !d.on, patch = { on };
    if (d.channels) patch.channels = d.channels.map((c) => ({ ...c, on }));
    command(d.id, "power", on, patch);
  } else if (b.dataset.channel) {
    const ch = d.channels.map((c) => (c.code === b.dataset.channel ? { ...c, on: !c.on } : c));
    command(d.id, "channel", { code: b.dataset.channel, on: !d.channels.find((c) => c.code === b.dataset.channel).on }, { channels: ch, on: ch.some((c) => c.on) });
  } else if (b.dataset.step) {
    const v = Math.min(d.max, Math.max(d.min, +(d.target + (+b.dataset.step) * (d.step || 1)).toFixed(1)));
    command(d.id, "target", v, { target: v });
  } else if (b.dataset.mode) command(d.id, "mode", b.dataset.mode, { mode: b.dataset.mode });
  else if (b.dataset.fan) command(d.id, "fan", b.dataset.fan, { fan: b.dataset.fan });
  else if (b.dataset.cover) command(d.id, "cover", b.dataset.cover);
  else if (b.dataset.color) {
    const [h, s] = b.dataset.color.split(",").map(Number);
    command(d.id, "color", { h, s }, { on: true, mode: "colour", color: { h, s } });
  }
});

$("#sheetBody").addEventListener("input", (e) => {
  const r = e.target.dataset.range; if (!r) return;
  const v = +e.target.value;
  if (r === "brightness") e.target.previousElementSibling.textContent = `Яскравість · ${v}%`;
  if (r === "position") e.target.previousElementSibling.textContent = `Положення · ${v}%`;
  if (r === "hue") { const s = $('[data-range="sat"]'); if (s) s.style.setProperty("--hue-c", `hsl(${v} 100% 50%)`); }
});
$("#sheetBody").addEventListener("change", (e) => {
  const d = dev(openId); const r = e.target.dataset.range; if (!d || !r) return;
  const v = +e.target.value;
  e.target.blur();
  if (r === "brightness") command(d.id, "brightness", v, { on: true, brightness: v });
  else if (r === "temp") command(d.id, "temp", v, { on: true, temp: v, mode: "white" });
  else if (r === "position") command(d.id, "position", v, { position: v });
  else if (r === "hue" || r === "sat") {
    const h = +$('[data-range="hue"]').value, s = +$('[data-range="sat"]').value;
    command(d.id, "color", { h, s }, { on: true, mode: "colour", color: { h, s } });
  }
});

$("#sheetClose").onclick = closeSheet;
$("#sheet").addEventListener("click", (e) => { if (e.target.id === "sheet") closeSheet(); });
document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeSheet(); });

$("#refresh").onclick = async () => {
  const b = $("#refresh"); b.classList.add("spin");
  try { await api("refresh", {}); await load(); } catch (e) { toast(e.message); }
  b.classList.remove("spin");
};
$("#menuBtn").onclick = (e) => { e.stopPropagation(); $("#menu").hidden = !$("#menu").hidden; };
document.addEventListener("click", () => ($("#menu").hidden = true));
document.querySelector('[data-act="diagnose"]').onclick = async () => {
  try { const r = await api("diagnose", {}); toast(`Збережено: ${r.path}`, true); } catch (e) { toast(e.message); }
};
document.querySelector('[data-act="logout"]').onclick = async () => {
  if (state.mode === "live" && !confirm("Вийти з акаунта Smart Life на цьому комп'ютері?")) return;
  await api("logout", {}); closeSheet(); await load();
};

// ---------------------------------------------------------------- login
let pollTimer;
$("#loginForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const msg = $("#loginMsg");
  msg.textContent = "Отримую QR-код…";
  try {
    const { qr_png } = await api("login/start", { user_code: $("#userCode").value });
    $("#qr").innerHTML = `<img src="${qr_png}" alt="QR-код для входу">`; $("#qr").hidden = false;
    msg.textContent = "Відскануйте код у Smart Life і підтвердьте вхід.";
    clearInterval(pollTimer);
    pollTimer = setInterval(async () => {
      try {
        const r = await api("login/poll");
        if (r.done) { clearInterval(pollTimer); $("#qr").hidden = true; msg.textContent = ""; await load(); }
      } catch (err) { /* keep waiting */ }
    }, 2000);
  } catch (err) { msg.textContent = err.message; }
});
$("#demoBtn").onclick = async () => { await api("demo", {}); await load(); };

load();
setInterval(() => { if (!document.hidden && !dragging) load(); }, 3000);
