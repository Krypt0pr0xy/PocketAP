// PocketAP Chat: the Reticulum/LXMF chat on its own port, for everyone in the PocketAP network.
// Plain ES module, uses the API of pocketapd (login, /api/mesh/*) and the colours of the web GUI.
import { PALETTES } from "./themes.js";
import { svg } from "./icons.js";

const $ = s => document.querySelector(s);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fmtTime = t => {
  const d = new Date(t * 1000), today = new Date().toDateString() === d.toDateString();
  return d.toLocaleString("de-CH", today ? { hour: "2-digit", minute: "2-digit" } : { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
};
const short = h => h ? `${h.slice(0, 6)}…${h.slice(-4)}` : "";
const S = { me: null, conv: [], peers: [], peer: null, msgs: [], name: "", status: null, mode: "login", tick: 0, sending: false };

async function api(method, path, body) {
  const opt = { method, headers: { "X-PocketAP": "1" }, credentials: "same-origin" };
  if (body !== undefined) { opt.headers["Content-Type"] = "application/json"; opt.body = JSON.stringify(body); }
  const r = await fetch(path, opt);
  let j = {};
  try { j = await r.json(); } catch (_) { }
  if (r.status === 401 && S.me?.role) { S.me.role = null; draw(); }
  if (!r.ok) throw new Error(j.error || `HTTP ${r.status}`);
  return j;
}

function toast(msg) {
  document.querySelector(".toast")?.remove();
  const t = document.createElement("div");
  t.className = "toast"; t.textContent = msg; document.body.append(t);
  setTimeout(() => t.remove(), 3500);
}

function applyTheme(style, mode) {
  const dark = mode === "LIGHT" ? false : mode === "SYSTEM" ? matchMedia("(prefers-color-scheme: dark)").matches : true;
  const p = (PALETTES[style] || PALETTES.STANDARD)[dark ? "DARK" : "LIGHT"];
  const set = (k, v) => document.documentElement.style.setProperty(k, v);
  set("--accent", p.accent); set("--onAccent", p.onAccent); set("--accentDim", p.accentDim); set("--onAccentDim", p.onAccentDim);
  set("--bg", p.bg); set("--s1", p.surface1); set("--s2", p.surface2); set("--s3", p.surface3);
  set("--text", p.text); set("--dim", p.textDim); set("--outline", p.outline); set("--outlineV", p.outlineVariant);
  set("--good", p.good); set("--warn", p.warn); set("--bad", p.bad);
  set("--rS", `${p.radiusS}px`); set("--rM", `${p.radiusM}px`); set("--rL", `${p.radiusL}px`);
  document.documentElement.style.colorScheme = dark ? "dark" : "light";
  document.querySelector('meta[name="theme-color"]')?.setAttribute("content", p.bg);
}

// ------------------------------------------------------------------ login / new account
function loginView() {
  const su = S.mode === "signup";
  return `<div class="login"><div class="logo"><img src="icon.svg" alt=""><h1>PocketAP Chat</h1>
    <div class="dim">Nachrichten über Reticulum – auch ohne Internet, von Gerät zu Gerät.</div></div>
    <form class="card" id="auth">
      ${S.me?.signup ? `<div class="seg"><button type="button" class="chip ${su ? "" : "on"}" data-mode="login">Anmelden</button>
        <button type="button" class="chip ${su ? "on" : ""}" data-mode="signup">Neues Konto</button></div>` : ""}
      <label class="field"><span>Benutzername</span><input class="in" name="user" autocomplete="username" maxlength="24" required
        ${su ? 'pattern="[a-z0-9_-]+" title="Kleinbuchstaben, Ziffern, _ und -"' : ""} autocapitalize="none"></label>
      ${su ? `<label class="field"><span>Anzeigename (sehen die anderen)</span><input class="in" name="display" maxlength="40" placeholder="z. B. Max Mustermann"></label>` : ""}
      <label class="field"><span>Passwort${su ? " (mindestens 8 Zeichen)" : ""}</span><input class="in" name="password" type="password"
        autocomplete="${su ? "new-password" : "current-password"}" ${su ? 'minlength="8"' : ""} required></label>
      <div id="authErr" class="badtxt small"></div>
      <button class="btn wide" type="submit">${su ? "Konto anlegen" : "Anmelden"}</button></form>
    <div class="dim small" style="text-align:center">${S.me?.signup ? "Ein Konto gilt nur für den Chat." : "Konten legt der Admin von PocketAP an."}</div></div>`;
}

// ------------------------------------------------------------------ main view
function shell() {
  return `<div class="chatwrap ${S.peer !== null ? "open" : ""}">
    <aside class="chatside">
      <header class="chathead"><img class="mlogo" src="icon.svg" alt=""><div class="grow"><b>${esc(S.me.display || S.me.user)}</b>
        <div class="dim small mono" id="myAddr"></div></div>
        <button class="icon" data-act="announce" title="Für andere sichtbar machen (Announce)">${svg("radar")}</button>
        <button class="icon" data-act="logout" title="Abmelden">${svg("logout")}</button></header>
      <div class="chatlists">
        <div class="row" style="gap:8px"><button class="btn grow" data-act="new">${svg("plus", "sm")} Neue Unterhaltung</button>
          <button class="btn outline" data-act="copy" title="Meine Adresse kopieren">${svg("copy", "sm")}</button></div>
        <div id="state" class="small"></div>
        <h3 class="sect">Unterhaltungen</h3><div class="list" id="convs"></div>
        <h3 class="sect">In der Nähe gehört</h3><div class="list" id="peers"></div>
      </div>
    </aside>
    <section class="chatmain" id="main">${S.peer === null ? "" : chatPane()}</section>
  </div>`;
}

function chatPane() {
  const head = S.peer ? `<b>${esc(S.name || nameOf(S.peer) || "Unterhaltung")}</b><div class="dim small mono">${esc(S.peer)}</div>` :
    `<b>Neue Unterhaltung</b><div class="dim small">LXMF-Adresse eingeben oder links jemanden antippen</div>`;
  return `<header class="chathead"><button class="icon back" data-act="close" title="Zurück">${svg("back")}</button><div class="grow">${head}</div></header>
    ${S.peer ? "" : `<div class="newto"><input class="in mono" id="to" maxlength="34" placeholder="32 Hex-Zeichen, z. B. 8ea0de68fe26c4db73e32267e9a4d1d1" autocomplete="off"></div>`}
    <div class="bubbles chatmsgs" id="msgs"></div>
    <form class="composer" id="compose"><textarea class="in" id="text" placeholder="Nachricht" rows="1"></textarea>
      <button class="btn" type="submit" title="Senden (Enter)">${svg("send", "ficon")}</button></form>`;
}

const nameOf = h => (S.conv.find(c => c.peer === h)?.name) || (S.peers.find(p => p.hash === h)?.name) || "";

function fillLists() {
  const m = S.status;
  const st = $("#state");
  if (!st) return;
  st.innerHTML = !m ? "" : m.running === false ? `<span class="warn">${esc(m.error || "Reticulum startet …")}</span>` :
    `<span class="dim">${m.peers} Teilnehmer gehört · ${(m.interfaces || []).filter(i => i.online).length} Verbindungen aktiv</span>`;
  $("#myAddr").textContent = m?.address ? short(m.address) : "";
  $("#myAddr").title = m?.address || "";
  $("#convs").innerHTML = S.conv.length ? S.conv.map(c => `<button class="item click ${c.peer === S.peer ? "sel" : ""}" data-peer="${esc(c.peer)}">
      <span class="avatar">${esc((c.name || "?").slice(0, 1).toUpperCase())}</span>
      <span class="grow"><span class="name">${esc(c.name || short(c.peer))}</span><span class="dim small one">${esc(c.last)}</span></span>
      <span class="dim small">${fmtTime(c.time)}${c.unread && c.peer !== S.peer ? `<br><span class="badge">${c.unread}</span>` : ""}</span></button>`).join("")
    : `<div class="dim small">Noch keine Nachrichten.</div>`;
  const known = new Set(S.conv.map(c => c.peer));
  const peers = S.peers.filter(p => !known.has(p.hash) && p.hash !== m?.address).slice(0, 40);
  $("#peers").innerHTML = peers.length ? peers.map(p => `<button class="item click" data-peer="${esc(p.hash)}">
      <span class="avatar dimav">${esc((p.name || "?").slice(0, 1).toUpperCase())}</span>
      <span class="grow"><span class="name">${esc(p.name || "Unbenannt")}${p.local ? ` <span class="chip on tiny">hier</span>` : ""}</span><span class="dim small mono">${esc(short(p.hash))}</span></span>
      <span class="dim small">${fmtTime(p.heard)}</span></button>`).join("") : `<div class="dim small">Noch niemand gehört. „Sichtbar machen“ oben hilft den anderen, dich zu finden.</div>`;
  const unread = S.conv.reduce((n, c) => n + (c.peer === S.peer ? 0 : c.unread), 0);
  document.title = unread ? `(${unread}) PocketAP Chat` : "PocketAP Chat";
}

function fillMsgs() {
  const box = $("#msgs");
  if (!box) return;
  const atEnd = box.scrollHeight - box.scrollTop - box.clientHeight < 40;
  box.innerHTML = S.msgs.length ? S.msgs.map(m => `<div class="bubble ${m.dir}">${esc(m.content)}<div class="meta">${fmtTime(m.time)}${m.dir === "out" ? " · " + ({ sending: "wird gesendet …", delivered: "✓ zugestellt", failed: "✗ nicht zugestellt", propagated: "beim Knoten abgelegt" }[m.state] || m.state) : ""}</div></div>`).join("")
    : `<div class="dim small empty">${S.peer ? "Noch keine Nachrichten – schreib die erste." : ""}</div>`;
  if (atEnd || S.scrollDown) { box.scrollTop = box.scrollHeight; S.scrollDown = false; }
}

function draw() {
  const app = $("#app");
  if (!S.me) return;
  if (!S.me.role) { app.innerHTML = loginView(); return; }
  app.innerHTML = shell();
  fillLists(); fillMsgs();
  if (S.peer === null) return;
  (S.peer ? $("#text") : $("#to"))?.focus();
}

async function openPeer(peer) {
  S.peer = peer; S.msgs = []; S.name = nameOf(peer); S.scrollDown = true;
  history.replaceState(null, "", peer ? "#" + peer : "#new");
  draw();
  if (peer) await loadMsgs();
}

async function loadMsgs() {
  if (!S.peer) return;
  const r = await api("GET", `/api/mesh/messages?peer=${S.peer}`);
  if (r.name) S.name = r.name;
  const changed = JSON.stringify(r.messages) !== JSON.stringify(S.msgs);
  S.msgs = r.messages;
  if (changed) fillMsgs();
}

async function refresh() {
  if (!S.me?.role) return;
  try {
    S.tick++;
    await loadMsgs();   // first: marks the open chat as read
    const jobs = [api("GET", "/api/mesh/conversations").then(x => S.conv = x.conversations)];
    if (S.tick % 4 === 1) jobs.push(api("GET", "/api/mesh/peers").then(x => S.peers = x.peers), api("GET", "/api/mesh/status").then(x => S.status = x));
    await Promise.all(jobs);
    fillLists();
  } catch (e) {
    S.status = { running: false, error: e.message }; fillLists();
  }
}

async function send() {
  const ta = $("#text"), text = ta.value.trim();
  if (!text || S.sending) return;
  let to = S.peer;
  if (!to) {
    to = ($("#to")?.value || "").trim().toLowerCase().replace(/[<>\s]/g, "");
    if (!/^[0-9a-f]{32}$/.test(to)) { toast("Adresse: 32 Zeichen 0–9 und a–f"); $("#to")?.focus(); return; }
  }
  S.sending = true;
  try {
    await api("POST", "/api/mesh/send", { to, content: text });
    ta.value = ""; ta.style.height = "";
    if (!S.peer) await openPeer(to); else { S.scrollDown = true; await loadMsgs(); }
    refresh();
  } catch (e) { toast(e.message); }
  S.sending = false;
}

// ------------------------------------------------------------------ events
document.addEventListener("click", async ev => {
  const t = ev.target.closest("[data-act], [data-peer], [data-mode]");
  if (!t) return;
  if (t.dataset.mode) { S.mode = t.dataset.mode; draw(); return; }
  if (t.dataset.peer) { openPeer(t.dataset.peer); return; }
  switch (t.dataset.act) {
    case "new": openPeer(""); break;
    case "close": S.peer = null; history.replaceState(null, "", "#"); draw(); break;
    case "copy":
      try { await navigator.clipboard.writeText(S.status?.address || ""); toast("Adresse kopiert – gib sie anderen, damit sie dir schreiben können"); }
      catch (_) { toast(S.status?.address || ""); }
      break;
    case "announce":
      try { await api("POST", "/api/mesh/announce", {}); toast("Announce gesendet – andere sehen dich jetzt"); } catch (e) { toast(e.message); }
      break;
    case "logout": await api("POST", "/api/logout", {}).catch(() => { }); S.me.role = null; S.peer = null; draw(); break;
  }
});

document.addEventListener("submit", async ev => {
  ev.preventDefault();
  if (ev.target.id === "compose") { send(); return; }
  if (ev.target.id !== "auth") return;
  const f = new FormData(ev.target), su = S.mode === "signup";
  try {
    await api("POST", su ? "/api/chat/signup" : "/api/login", su ?
      { name: f.get("user").trim().toLowerCase(), password: f.get("password"), display: (f.get("display") || "").trim() } :
      { user: f.get("user").trim(), password: f.get("password") });
    S.me = await api("GET", "/api/me");
    S.tick = 0;
    const h = location.hash.slice(1);
    S.peer = /^[0-9a-f]{32}$/.test(h) ? h : null;
    draw(); refresh();
    if (su) toast("Konto angelegt – deine Adresse wird gerade erstellt");
  } catch (e) { $("#authErr").textContent = e.message; }
});

document.addEventListener("keydown", ev => {
  if (ev.target.id === "text" && ev.key === "Enter" && !ev.shiftKey && !ev.isComposing) { ev.preventDefault(); send(); }
  if (ev.target.id === "to" && ev.key === "Enter") { ev.preventDefault(); $("#text")?.focus(); }
  if (ev.key === "Escape" && S.peer !== null) { S.peer = null; draw(); }
});
document.addEventListener("input", ev => {
  if (ev.target.id === "text") { ev.target.style.height = "auto"; ev.target.style.height = Math.min(ev.target.scrollHeight, 160) + "px"; }
});

(async () => {
  try {
    S.me = await api("GET", "/api/me");
    applyTheme(S.me.theme, S.me.themeMode);
  } catch (e) { $("#app").innerHTML = `<div class="boot">${esc(e.message)}</div>`; return; }
  const h = location.hash.slice(1);
  if (/^[0-9a-f]{32}$/.test(h)) S.peer = h;
  draw();
  if (S.me.role) refresh();
  setInterval(() => { if (!document.hidden) refresh(); }, 2500);
})();
