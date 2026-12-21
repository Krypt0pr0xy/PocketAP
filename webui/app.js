// PocketAP web GUI: the same screens as the app, for the Linux edition (Pi, BeagleBone) and the
// Android app. Plain JavaScript, no build step. Talks to /api/* (see linux/pocketapd/web.py).
import { PALETTES } from "./themes.js";

// ------------------------------------------------------------------ icons (Material, Apache-2.0)
const I = {
  home: "M10 20v-6h4v6h5v-8h3L12 3 2 12h3v8z",
  folder: "M10 4H4c-1.1 0-2 .9-2 2v12c0 1.1.9 2 2 2h16c1.1 0 2-.9 2-2V8c0-1.1-.9-2-2-2h-8l-2-2z",
  shield: "M12 1 3 5v6c0 5.55 3.84 10.74 9 12 5.16-1.26 9-6.45 9-12V5l-9-4zm0 10.99h7c-.53 4.12-3.28 7.79-7 8.94V12H5V6.3l7-3.11v8.8z",
  devices: "M4 6h18V4H4c-1.1 0-2 .9-2 2v11H0v3h14v-3H4V6zm19 2h-6c-.55 0-1 .45-1 1v10c0 .55.45 1 1 1h6c.55 0 1-.45 1-1V9c0-.55-.45-1-1-1zm-1 9h-4v-7h4v7z",
  hub: "M8.4 18.2c.38.5.6 1.12.6 1.8 0 1.66-1.34 3-3 3s-3-1.34-3-3 1.34-3 3-3c.44 0 .85.09 1.23.26l1.41-1.77c-.92-1.03-1.29-2.39-1.09-3.69l-2.03-.68C4.98 11.95 4.06 12.5 3 12.5c-1.66 0-3-1.34-3-3s1.34-3 3-3 3 1.34 3 3v.15l2.03.68c.64-1.21 1.82-2.09 3.22-2.29V5.91C9.96 5.57 9 4.4 9 3c0-1.66 1.34-3 3-3s3 1.34 3 3c0 1.4-.96 2.57-2.25 2.91v2.13c1.4.2 2.58 1.08 3.22 2.29l2.03-.68V9.5c0-1.66 1.34-3 3-3s3 1.34 3 3-1.34 3-3 3c-1.06 0-1.98-.55-2.52-1.37l-2.03.68c.2 1.29-.16 2.65-1.09 3.69l1.41 1.77c.38-.17.79-.26 1.23-.26 1.66 0 3 1.34 3 3s-1.34 3-3 3-3-1.34-3-3c0-.68.22-1.3.6-1.8l-1.41-1.77c-1.35.75-3.01.76-4.37 0L8.4 18.2z",
  list: "M3 13h2v-2H3v2zm0 4h2v-2H3v2zm0-8h2V7H3v2zm4 4h14v-2H7v2zm0 4h14v-2H7v2zM7 7v2h14V7H7z",
  gear: "M19.14 12.94c.04-.3.06-.61.06-.94 0-.32-.02-.64-.07-.94l2.03-1.58a.49.49 0 0 0 .12-.61l-1.92-3.32a.488.488 0 0 0-.59-.22l-2.39.96c-.5-.38-1.03-.7-1.62-.94l-.36-2.54a.484.484 0 0 0-.48-.41h-3.84c-.24 0-.43.17-.47.41l-.36 2.54c-.59.24-1.13.57-1.62.94l-2.39-.96c-.22-.08-.47 0-.59.22L2.74 8.87c-.12.21-.08.47.12.61l2.03 1.58c-.05.3-.09.63-.09.94s.02.64.07.94l-2.03 1.58a.49.49 0 0 0-.12.61l1.92 3.32c.12.22.37.29.59.22l2.39-.96c.5.38 1.03.7 1.62.94l.36 2.54c.05.24.24.41.48.41h3.84c.24 0 .44-.17.47-.41l.36-2.54c.59-.24 1.13-.56 1.62-.94l2.39.96c.22.08.47 0 .59-.22l1.92-3.32c.12-.22.07-.47-.12-.61l-2.01-1.58zM12 15.6c-1.98 0-3.6-1.62-3.6-3.6s1.62-3.6 3.6-3.6 3.6 1.62 3.6 3.6-1.62 3.6-3.6 3.6z",
  power: "M13 3h-2v10h2V3zm4.83 2.17-1.42 1.42C17.99 7.86 19 9.81 19 12c0 3.87-3.13 7-7 7s-7-3.13-7-7c0-2.19 1.01-4.14 2.58-5.42L6.17 5.17C4.23 6.82 3 9.26 3 12c0 4.97 4.03 9 9 9s9-4.03 9-9c0-2.74-1.23-5.18-3.17-6.83z",
  copy: "M16 1H4c-1.1 0-2 .9-2 2v14h2V3h12V1zm3 4H8c-1.1 0-2 .9-2 2v14c0 1.1.9 2 2 2h11c1.1 0 2-.9 2-2V7c0-1.1-.9-2-2-2zm0 16H8V7h11v14z",
  del: "M6 19c0 1.1.9 2 2 2h8c1.1 0 2-.9 2-2V7H6v12zM19 4h-3.5l-1-1h-5l-1 1H5v2h14V4z",
  down: "M19 9h-4V3H9v6H5l7 7 7-7zM5 18v2h14v-2H5z",
  file: "M14 2H6c-1.1 0-1.99.9-1.99 2L4 20c0 1.1.89 2 1.99 2H18c1.1 0 2-.9 2-2V8l-6-6zm2 16H8v-2h8v2zm0-4H8v-2h8v2zm-3-5V3.5L18.5 9H13z",
  back: "M20 11H7.83l5.59-5.59L12 4l-8 8 8 8 1.41-1.41L7.83 13H20v-2z",
  send: "M2.01 21 23 12 2.01 3 2 10l15 2-15 2z",
  logout: "M17 7l-1.41 1.41L18.17 11H8v2h10.17l-2.58 2.58L17 17l5-5zM4 5h8V3H4c-1.1 0-2 .9-2 2v14c0 1.1.9 2 2 2h8v-2H4V5z",
};
const svg = (n, cls = "") => `<svg viewBox="0 0 24 24" class="${cls}"><path d="${I[n]}"/></svg>`;

// ------------------------------------------------------------------ state, helpers
const S = {
  info: null, me: null, status: null, settings: null, tab: "overview", files: null, path: "",
  ifaces: null, scan: null, logs: null, logTab: "conns", conv: null, peers: null, chat: null, chatPeer: null,
  dialog: null, update: null, users: null, meshSt: null, roleDraft: {},
};
const isAdmin = () => S.me?.role === "admin";
const $app = () => document.getElementById("app");
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fmtSize = b => b < 1024 ? `${b} B` : b < 1 << 20 ? `${(b / 1024).toFixed(0)} KB` : b < 1 << 30 ? `${(b / 1048576).toFixed(1)} MB` : `${(b / 1073741824).toFixed(2)} GB`;
const fmtTime = t => new Date(t * 1000).toLocaleString("de-CH", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
const urlHost = ip => ip.includes(":") ? `[${ip.replace("%", "%25")}]` : ip;

async function api(method, path, body, raw) {
  const opt = { method, headers: { "X-PocketAP": "1" }, credentials: "same-origin" };
  if (body !== undefined && !raw) { opt.headers["Content-Type"] = "application/json"; opt.body = JSON.stringify(body); }
  if (raw) opt.body = body;
  const r = await fetch(path, opt);
  let j = {};
  try { j = await r.json(); } catch (_) { }
  if (r.status === 401 && S.me?.role) { S.me.role = null; render(); }
  if (!r.ok) throw new Error(j.error || `HTTP ${r.status}`);
  return j;
}

function toast(msg) {
  document.querySelector(".toast")?.remove();
  const t = document.createElement("div");
  t.className = "toast"; t.textContent = msg;
  document.body.appendChild(t);
  setTimeout(() => t.remove(), 2600);
}

async function copy(text) {
  try { await navigator.clipboard.writeText(text); }
  catch (_) {
    const ta = document.createElement("textarea"); ta.value = text; document.body.appendChild(ta); ta.select();
    document.execCommand("copy"); ta.remove();
  }
  toast("Kopiert");
}

function qrSvg(text) {
  if (!window.qrcode) return "";
  qrcode.stringToBytes = qrcode.stringToBytesFuncs["UTF-8"];
  const q = qrcode(0, "M"); q.addData(text); q.make();
  return q.createSvgTag({ cellSize: 4, margin: 0, scalable: true });
}

// ------------------------------------------------------------------ theme
const STYLES = [["STANDARD", "Standard"], ["KONTRAST", "Kontrast"], ["FEUILLETON", "Feuilleton"], ["MAGAZIN", "Magazin"], ["TERMINAL", "Terminal"]];
const MODES = [["SYSTEM", "System"], ["LIGHT", "Hell"], ["DARK", "Dunkel"]];
const theme = {
  style: localStorage.getItem("pa.style") || "STANDARD",
  mode: localStorage.getItem("pa.mode") || "DARK",
};
function hexA(hex, a) { const n = parseInt(hex.slice(1), 16); return `rgba(${n >> 16},${(n >> 8) & 255},${n & 255},${a})`; }
function mix(a, b, t) {
  const pa = parseInt(a.slice(1), 16), pb = parseInt(b.slice(1), 16);
  const c = i => Math.round(((pa >> i) & 255) * (1 - t) + ((pb >> i) & 255) * t);
  return `rgb(${c(16)},${c(8)},${c(0)})`;
}
function applyTheme() {
  const dark = theme.mode === "SYSTEM" ? matchMedia("(prefers-color-scheme: dark)").matches : theme.mode === "DARK";
  const p = (PALETTES[theme.style] || PALETTES.STANDARD)[dark ? "DARK" : "LIGHT"];
  const r = document.documentElement.style;
  const set = (k, v) => r.setProperty(k, v);
  set("--accent", p.accent); set("--onAccent", p.onAccent); set("--accentDim", p.accentDim); set("--onAccentDim", p.onAccentDim);
  set("--bg", p.bg); set("--s1", p.surface1); set("--s2", p.surface2); set("--s3", p.surface3);
  set("--text", p.text); set("--dim", p.textDim); set("--outline", p.outline); set("--outlineV", p.outlineVariant);
  set("--good", p.good); set("--warn", p.warn); set("--bad", p.bad);
  set("--rS", `${p.radiusS}px`); set("--rM", `${p.radiusM}px`); set("--rL", `${p.radiusL}px`);
  set("--selected", mix(p.surface1, p.accent, dark ? .16 : .14));
  const fam = f => f === "serif" ? "Georgia, 'Times New Roman', serif" : f === "monospace" ? "ui-monospace, Menlo, Consolas, monospace" : "system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif";
  set("--head", fam(p.headlineFont || p.font)); set("--body", fam(p.font));
  document.querySelector('meta[name="color-scheme"]').content = dark ? "dark" : "light";
  document.documentElement.style.colorScheme = dark ? "dark" : "light";
}
function setTheme(style, mode) {
  if (style) theme.style = style;
  if (mode) theme.mode = mode;
  localStorage.setItem("pa.style", theme.style); localStorage.setItem("pa.mode", theme.mode);
  applyTheme();
  if (S.me?.role === "admin") api("POST", "/api/settings", { theme: theme.style, themeMode: theme.mode }).catch(() => { });
  render();
}
matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => theme.mode === "SYSTEM" && applyTheme());

// ------------------------------------------------------------------ building blocks
const card = (title, body) => `<section class="card">${title ? `<h2>${esc(title)}</h2>` : ""}${body}</section>`;
const copyRow = (label, value) => `<div class="row copy"><div class="grow"><div class="dim">${esc(label)}</div><div class="v">${esc(value)}</div></div>
  <button class="icon" data-copy="${esc(value)}" title="Kopieren">${svg("copy")}</button></div>`;
// rows for settings the platform does not have (e.g. NAT on Android, proxy on Linux) are left out
const has = key => !S.settings || key in S.settings;
const sw = (key, label, sub, checked, disabled) => !has(key) ? "" : `<label class="row"><div class="grow"><div>${esc(label)}</div>${sub ? `<div class="dim">${esc(sub)}</div>` : ""}</div>
  <span class="switch"><input type="checkbox" data-set="${key}" ${checked ? "checked" : ""} ${disabled ? "disabled" : ""}><span></span></span></label>`;
const field = (key, label, value, type = "text", attrs = "") => !has(key) ? "" : `<label class="field"><span>${esc(label)}</span>
  <input class="in" data-set="${key}" type="${type}" value="${esc(value)}" ${attrs}></label>`;
const chips = (items, current, attr) => `<div class="chips">${items.map(([v, l]) => `<button class="chip ${v === current ? "on" : ""}" ${attr}="${esc(v)}">${esc(l)}</button>`).join("")}</div>`;
const feat = f => S.info?.features?.[f];

// ------------------------------------------------------------------ screens
function overview() {
  const st = S.status, s = S.settings;
  if (!st || !s) return card("", `<div class="dim">Lade …</div>`);
  const [txt, cls] = { STOPPED: ["Gestoppt", "dim"], STARTING: ["Startet …", "warn"], RUNNING: ["Aktiv", "good"], ERROR: ["Fehler", "bad"] }[st.state] || [st.state, ""];
  const running = st.state === "RUNNING" || st.state === "STARTING";
  let h = card("Status", `<div class="big ${cls}">${txt}</div>
    ${st.error ? `<div class="bad">${esc(st.error)}</div>` : ""}
    <div class="${st.upstream === "offline" ? "warn" : "good"}">Internet (Uplink): ${esc(st.upstream)}</div>
    ${st.upstream === "offline" ? `<div class="dim">Offline-Modus: Dateiaustausch und Mesh funktionieren trotzdem.</div>` : ""}
    ${st.restartPending ? `<div class="warn small">Neustart läuft …</div>` : ""}
    <div style="height:10px"></div>
    ${running ? `<button class="btn wide danger" data-act="stop">Stoppen</button>` : `<button class="btn wide" data-act="start">Access Point starten</button>`}`);
  if (st.ap?.ssid) {
    const wifi = `WIFI:T:WPA;S:${st.ap.ssid.replace(/([\\;,:"])/g, "\\$1")};P:${st.ap.passphrase.replace(/([\\;,:"])/g, "\\$1")};;`;
    h += card("WLAN beitreten", copyRow("Netzwerkname (SSID)", st.ap.ssid) + copyRow("Passwort", st.ap.passphrase) +
      copyRow("IP des Geräts", st.ap.ip) + (st.ap.ipv6 ? copyRow("IPv6", st.ap.ipv6) : "") +
      `<div class="good">${st.ap.clients.length} Gerät(e) verbunden</div>
       <div class="dim" style="margin:8px 0">Mit der Kamera scannen zum Verbinden:</div>
       <div class="center"><div class="qr">${qrSvg(wifi)}</div></div>`);
  }
  const groups = {};
  (st.endpoints || []).forEach(e => (groups[e.name] ||= []).push(e));
  for (const g of Object.values(groups)) {
    const main = g.find(e => !e.v6) || g.find(e => !e.linkLocal) || g[0];
    const host = urlHost(main.ip.split("%")[0]);
    const port = st.smb?.port && st.smb.port !== 445 ? `:${st.smb.port}` : "";
    let b = "";
    b += copyRow("Web-GUI und Dateien (Browser)", `http://${host}:${s.webPort}`);
    if (s.smbEnabled) {
      b += copyRow("SMB (Windows, macOS, Linux, Dateimanager)", `smb://${host}${port}/${s.shareName}`);
      if (port === "") b += copyRow("Windows-Explorer", `\\\\${main.ip.includes(":") ? main.ip.replace(/:/g, "-") + ".ipv6-literal.net" : main.ip}\\${s.shareName}`);
      b += copyRow("SMB Benutzer / Passwort", `${s.smbUser} / ${s.smbPassword}`);
      b += `<div class="small">Aktive SMB-Sitzungen: ${st.smb?.sessions ?? 0}</div>`;
    }
    if (s.nat && main.kind === "AP") b += `<div class="small good" style="margin-top:6px">Internet wird per NAT geteilt – auf den Geräten ist nichts einzustellen.</div>`;
    const v6 = g.filter(e => e.v6 && e !== main && !e.linkLocal);
    if (v6.length) b += `<div class="sep"></div><div class="dim">IPv6</div>` + v6.map(e => copyRow("Web-GUI (IPv6)", `http://${urlHost(e.ip)}:${s.webPort}`)).join("");
    h += card(`Zugriff über ${main.kind === "AP" ? "WLAN-Access-Point" : main.kind === "USB" ? "USB" : main.kind === "ETHERNET" ? "Ethernet" : main.name} · ${main.ip.split("%")[0]}`, b);
  }
  if (feat("rtl")) h += rtlCard(st, s, running);
  h += apSettings(s) + serviceSettings(s);
  return h;
}

function rtlCard(st, s, running) {
  const r = st.rtl || {};
  let b = sw("rtlEnabled", "RTL-SDR-Stick im Netz freigeben", `Stick per USB anstecken · Port ${s.rtlPort}`, s.rtlEnabled);
  if (s.rtlEnabled) {
    if (running) {
      b += `<div class="small ${r.stick ? "good" : "warn"}">${r.stick ? `Stick bereit · ${esc(r.stick)}` : esc(r.note || "Suche Stick …")}</div>`;
      b += r.client ? `<div class="small good">Verbunden: ${esc(r.client)}${r.bytesPerSec ? ` · ${fmtSize(r.bytesPerSec)}/s` : ""}</div>`
        : r.stick ? `<div class="dim">Wartet auf Client (ein Client gleichzeitig)</div>` : "";
      (st.endpoints || []).filter(e => !e.linkLocal).forEach(e => b += copyRow(`rtl_tcp über ${e.name}${e.v6 ? " (IPv6)" : ""}`, `${urlHost(e.ip)}:${s.rtlPort}`));
    } else b += `<div class="dim">Startet zusammen mit PocketAP.</div>`;
    b += `<div class="dim">Auf dem anderen Gerät z. B. SDR++, SDR#, GQRX oder eine rtl_tcp-App: Quelle „RTL-TCP“, Adresse und Port von oben eintragen.</div>`;
    b += field("rtlPort", "rtl_tcp-Port", s.rtlPort, "number", 'min="1" max="65535"');
  }
  return card("RTL-SDR-Server (rtl_tcp)", b);
}

function apSettings(s) {
  if (!feat("ap")) return "";
  const wifi = S.ifaces?.wifi || [];
  let b = "";
  if ("apMode" in s) {  // Android: Wi-Fi Direct group, system hotspot or none
    b += `<label class="field"><span>Access Point (Modus gilt beim nächsten Start)</span><select class="in" data-set="apMode">
      ${[["WIFI_DIRECT", "Wi-Fi Direct (eigener Name, parallel zum WLAN)"], ["LOCAL_ONLY", "Lokaler Hotspot (vom System)"], ["NONE", "Kein eigenes WLAN"]]
        .map(([v, l]) => `<option value="${v}" ${v === s.apMode ? "selected" : ""}>${l}</option>`).join("")}</select></label>`;
    if (s.apMode === "WIFI_DIRECT") {
      b += field("ssid", "WLAN-Name (Android: beginnt immer mit DIRECT-xy-)", s.ssid, "text", 'maxlength="32"');
      b += field("passphrase", "WLAN-Passwort (min. 8 Zeichen)", s.passphrase, "text", 'minlength="8" maxlength="63"');
      b += sw("band5GHz", "5 GHz verwenden", "Schneller, aber nicht jedes Gerät unterstützt es", s.band5GHz);
    }
    return card("Access-Point-Einstellungen", b);
  }
  b += sw("apEnabled", "Eigenes WLAN (Access Point)", "Ohne AP: Dienste nur über USB/Ethernet", s.apEnabled);
  if (s.apEnabled) {
    b += `<label class="field"><span>WLAN-Schnittstelle</span><select class="in" data-set="wifiIface">
      ${["auto", ...wifi].map(w => `<option value="${esc(w)}" ${w === s.wifiIface ? "selected" : ""}>${w === "auto" ? "Automatisch" : esc(w)}</option>`).join("")}
      ${s.wifiIface !== "auto" && !wifi.includes(s.wifiIface) ? `<option selected>${esc(s.wifiIface)}</option>` : ""}</select></label>`;
    b += field("ssid", "Netzwerkname (SSID)", s.ssid, "text", 'maxlength="32"');
    b += field("passphrase", "WLAN-Passwort (min. 8 Zeichen)", s.passphrase, "text", 'minlength="8" maxlength="63"');
    b += field("country", "Land (Funkregeln)", s.country, "text", 'maxlength="2"');
    b += sw("band5GHz", "5 GHz verwenden", "Schneller, aber nicht jedes Gerät unterstützt es", s.band5GHz);
    b += sw("nat", "Internet teilen (NAT)", "Uplink: Ethernet, WLAN oder LTE-Stick", s.nat);
    b += sw("ipv6", "IPv6 im WLAN", "Eigenes IPv6-Netz mit Router Advertisements und NAT66", s.ipv6);
  }
  return card("Access-Point-Einstellungen", b);
}

function serviceSettings(s) {
  let b = sw("smbEnabled", "SMB-Freigabe", `Ordner ${s.shareDir}`, s.smbEnabled);
  b += sw("webAuth", "Anmeldung für Dateien verlangen", "Sonst darf jeder im WLAN die Dateien sehen", s.webAuth);
  b += sw("readOnly", "Nur lesen", "Andere Geräte können nichts ändern/löschen", s.readOnly);
  b += sw("smbGuest", "Gastzugang SMB (ohne Passwort)", "", s.smbGuest);
  b += field("smbUser", "Benutzer (SMB + Web)", s.smbUser);
  b += field("smbPassword", "Passwort (SMB + Web)", s.smbPassword);
  b += field("shareName", "Name der Freigabe", s.shareName);
  if (S.info?.platform === "linux") b += field("shareDir", "Freigegebener Ordner", s.shareDir);
  b += sw("proxyEnabled", "Internet teilen (Proxy)", `Port ${s.proxyPort} · Geräte tragen den Proxy oder die PAC-URL ein`, s.proxyEnabled);
  if (s.proxyEnabled) b += field("proxyPort", "Proxy-Port", s.proxyPort, "number", 'min="1025" max="65535"') +
    field("upstreamSocks", "Weiter über SOCKS5 (host:port, leer = direkt)", s.upstreamSocks || "");
  b += field("smbPort", "SMB-Port", s.smbPort, "number", 'min="1025" max="65535"');
  b += sw("serveUsb", "Über USB anbieten", "USB-Gadget (BeagleBone) und USB-Tethering", s.serveUsb);
  b += sw("serveEthernet", "Über Ethernet anbieten", "Nur in vertrauenswürdigen Netzen einschalten", s.serveEthernet);
  b += sw("autostart", "Beim Systemstart automatisch starten", "", s.autostart);
  b += field("webPort", "Port des Web-GUI", s.webPort, "number", 'min="1" max="65535"');
  return card("Dienste", b);
}

function files() {
  const f = S.files;
  if (!f) return card("", `<div class="dim">Lade …</div>`);
  if (f.error) return card("Dateien", `<div class="err">${esc(f.error)}</div>`);
  const ro = f.readOnly;
  const crumbs = f.path ? f.path.split("/") : [];
  let h = `<div class="card"><div class="row" style="flex-wrap:wrap">
    ${ro ? "" : `<label class="btn" style="display:inline-flex;gap:6px;align-items:center">+ Hochladen<input type="file" multiple hidden data-upload></label>
    <button class="btn outline" data-act="mkdir">Neuer Ordner</button>`}
    <div class="grow"></div><div class="dim">frei ${fmtSize(f.free)}</div></div>
    <div class="dim" style="margin-top:6px">Freigabe: /${crumbs.map((c, i) => `<a href="#" data-path="${esc(crumbs.slice(0, i + 1).join("/"))}">${esc(c)}</a>`).join("/")}</div>
    <div id="upl"></div></div>`;
  let rows = "";
  if (f.path) rows += `<div class="item click" data-path="${esc(crumbs.slice(0, -1).join("/"))}">${svg("back", "ficon")}<div class="grow name">Zurück</div></div>`;
  for (const e of f.files) {
    const p = (f.path ? f.path + "/" : "") + e.name;
    rows += `<div class="item ${e.dir ? "click" : ""}" ${e.dir ? `data-path="${esc(p)}"` : ""}>${svg(e.dir ? "folder" : "file", "ficon")}
      <div class="grow"><div class="name">${esc(e.name)}</div>${e.dir ? "" : `<div class="dim">${fmtSize(e.size)} · ${fmtTime(e.mtime)}</div>`}</div>
      ${e.dir ? "" : `<a class="icon" href="/api/file?path=${encodeURIComponent(p)}" title="Herunterladen" download>${svg("down")}</a>`}
      ${ro ? "" : `<button class="icon" data-del="${esc(p)}" title="Löschen" style="color:var(--bad)">${svg("del")}</button>`}</div>`;
  }
  if (!f.files.length) rows += `<div class="dim" style="padding:12px 4px">Noch keine Dateien. Lade welche hoch oder kopiere sie per SMB in die Freigabe.</div>`;
  return h + `<section class="card list">${rows}</section>`;
}

function security() {
  const s = S.settings;
  if (!s) return "";
  return card("Werbe- & Tracker-Blocking",
    sw("blocking", "Domain-Blocking aktiv", "Für alle Geräte im PocketAP-WLAN (DNS)", s.blocking) +
    sw("useDefaultBlocklist", "Eingebaute Liste verwenden", "", s.useDefaultBlocklist) +
    `<label class="field"><span>Eigene Sperrliste (eine Domain pro Zeile, hosts-Format ok)</span>
     <textarea class="in" id="customBlocklist">${esc(s.customBlocklist)}</textarea></label>
     <button class="btn" data-act="saveBlocklist">Liste übernehmen</button>
     <div class="dim" style="margin-top:8px">Gesperrte Domains und alle Subdomains liefern 0.0.0.0. Geräte mit „DNS über HTTPS“ umgehen den Filter.</div>`) +
    usersCard() +
    card("Sicherheit", `<div class="small">• Das Web-GUI verlangt das Admin-Passwort, Dateien das Freigabe-Passwort.<br>
      • Benutzerkonten sehen nur die Freigabe und ihre eigenen Mesh-Chats.<br>
      • rtl_tcp und Reticulum-TCP sind nur aus den PocketAP-Netzen erreichbar, nicht vom Uplink.<br>
      • Beim Stoppen werden AP, NAT, Firewall-Regeln und Netzwerk-Einstellungen zurückgesetzt.</div>`);
}

function usersCard() {
  const u = S.users;
  if (!u) return "";
  const rows = u.map(x => `<div class="row"><div class="grow"><b>${esc(x.display || x.name)}</b> <span class="dim">(${esc(x.name)})</span>
      ${x.address ? `<div class="dim mono">LXMF ${esc(x.address)}</div>` : ""}</div>
    <button class="btn text" data-act="userPw" data-name="${esc(x.name)}">Passwort</button>
    <button class="icon" data-act="userDel" data-name="${esc(x.name)}" title="Löschen" style="color:var(--bad)">${svg("del")}</button></div>`).join("");
  return card("Benutzer", `<div class="dim">Jeder Benutzer meldet sich mit eigenem Namen und Passwort an, sieht die gemeinsame Freigabe
      ${feat("mesh") ? "und hat eine eigene LXMF-Adresse mit eigenen Chats" : ""}${feat("smb") ? " · gilt auch für SMB" : ""}. Der Admin heisst „admin“.</div>
    ${rows || `<div class="dim" style="margin:8px 0">Noch keine Benutzer.</div>`}
    <div class="sep"></div>
    <form id="addUser"><label class="field"><span>Benutzername (a–z, 0–9, _ -)</span><input class="in" name="name" maxlength="24" pattern="[a-z0-9_-]+" autocomplete="off" required></label>
    <label class="field"><span>Anzeigename (optional, auch im Mesh)</span><input class="in" name="display" maxlength="40"></label>
    <label class="field"><span>Passwort (min. 8 Zeichen)</span><input class="in" name="password" type="password" minlength="8" autocomplete="new-password" required></label>
    <button class="btn" type="submit">Benutzer anlegen</button></form>`);
}

const ROLE_NAMES = [["auto", "Automatisch"], ["ap", "WLAN-Access-Point"], ["wan", "Internet (WAN/Uplink)"],
  ["lan", "Eigenes Netz (DHCP + NAT)"], ["services", "Nur Dienste anbieten"], ["off", "Nicht verwenden"]];

function rolesCard(d) {
  if (!d.roles || !d.ports?.length) return "";
  const rows = d.ports.map(p => {
    const draft = S.roleDraft[p.name];
    const role = draft?.role ?? p.role, ip = draft?.ip ?? p.roleIp;
    const opts = ROLE_NAMES.filter(([v]) => v !== "ap" || p.kind === "WIFI" || p.role === "ap");
    return `<div style="margin:10px 0"><b>${esc(p.name)}</b> <span class="dim">${esc(p.label)}${p.up ? "" : " · down"}${p.ips?.length ? " · " + esc(p.ips.join(", ")) : ""}</span>
      <select class="in" style="margin-top:4px" data-role="${esc(p.name)}">${opts.map(([v, l]) => `<option value="${v}" ${v === role ? "selected" : ""}>${esc(l)}</option>`).join("")}</select>
      ${role === "lan" ? `<label class="field"><span>Adresse von PocketAP in diesem Netz (privat, z. B. 10.7.0.1/24)</span><input class="in mono" data-roleip="${esc(p.name)}" value="${esc(ip)}"></label>` : ""}</div>`;
  }).join("");
  return card("Netzwerk-Anschlüsse", `<div class="dim">Pro Anschluss wählen: Access Point, Internet-Uplink (WAN), eigenes Netz mit DHCP und NAT
      (z. B. eth1 als LAN für weitere Geräte) oder nur Dienste (Web, SMB, Mesh). „Automatisch“ = bisheriges Verhalten.</div>
    ${rows}<div class="row"><button class="btn" data-act="saveRoles" ${Object.keys(S.roleDraft).length ? "" : "disabled"}>Übernehmen</button>
    <span class="dim">Startet PocketAP neu.</span></div>`);
}

function devices() {
  const st = S.status, d = S.ifaces;
  let h = "";
  if (d) h += rolesCard(d);
  if (d) {
    const byName = new Map();
    d.interfaces.filter(n => n.kind !== "OTHER").forEach(n => { if (!byName.has(n.name)) byName.set(n.name, []); byName.get(n.name).push(n); });
    h += card("Schnittstellen & USB", [...byName.values()].map(g => { const n = g[0];
      return `<div class="row"><div class="grow"><b>${esc(n.label)} · ${esc(n.name)}</b>${g.map(a => `<div class="dim mono">${esc(a.ip.split("%")[0])}/${a.prefix}</div>`).join("")}${n.up ? "" : `<div class="dim">(down)</div>`}</div>
       <div class="dim ${n.served ? "good" : ""}">${n.served ? "Dienste aktiv" : "–"}</div></div>`; }).join("") +
      `<div class="sep"></div><div class="dim">USB-Geräte</div>` +
      (d.usb.length ? d.usb.map(u => `<div class="small">• ${esc(u.name || "Unbekannt")} (${esc(u.ids)})</div>`).join("") : `<div class="small">Keine angeschlossen</div>`));
  }
  const cl = st?.ap?.clientList || [];
  h += card("Verbundene Geräte (WLAN)", cl.length ? cl.map(c => `<div class="row"><div class="grow"><b>${esc(c.name || c.ip || c.mac)}</b>
     <div class="dim">${esc([c.ip, c.mac].filter(Boolean).join(" · "))}</div></div></div>`).join("") : `<div class="dim">Keine</div>`);
  const sc = S.scan || { progress: -1, hosts: [] };
  const eps = (st?.endpoints || []).filter(e => !e.v6);
  h += card("Netzwerkscan", `<button class="btn" data-act="scan" ${!eps.length || sc.progress >= 0 ? "disabled" : ""}>${sc.progress >= 0 ? `Scanne … ${sc.progress}%` : "Netz scannen"}</button>
    ${sc.progress >= 0 ? `<progress max="100" value="${sc.progress}"></progress>` : ""}
    <div class="dim" style="margin-top:6px">${eps.length ? "Scannt das IPv4-Subnetz des Access Points (IPv6-Netze sind zu gross)." : "Erst PocketAP starten."}</div>
    ${sc.hosts.map(x => `<div style="margin-top:8px"><b>${esc(x.ip)}${x.hostname ? " · " + esc(x.hostname) : ""}</b> <span class="dim">(${x.latencyMs} ms)</span>
      <div class="small ${x.openPorts.some(p => [21, 23, 445, 3389].includes(p)) ? "warn" : ""}">${x.openPorts.length ? x.openPorts.join(", ") : "keine offenen Ports"}</div></div>`).join("")}`);
  const tr = S.logs?.traffic || [];
  h += card("DNS-Anfragen pro Gerät", tr.length ? tr.map(t => `<div style="margin-bottom:8px"><b>${esc(t.ip)}</b>
     <div class="small">${t.requests} Anfragen · ${t.blocked} blockiert</div>
     <div class="dim">Top: ${t.top.map(x => `${esc(x.host)} (${x.count})`).join(", ")}</div></div>`).join("") : `<div class="dim">Noch keine Anfragen.</div>`);
  return h;
}

function mesh() {
  const m = (isAdmin() ? S.status?.mesh : S.meshSt) || {};
  const s = S.settings || {};
  let h = "";
  if (!m.running) {
    h += card("Reticulum (RNS)", isAdmin() ? `<div class="${s.rnsEnabled ? "warn" : "dim"}">${s.rnsEnabled ? esc(m.error || "Startet …") : "Ausgeschaltet"}</div>`
      : `<div class="warn">${esc(m.error || "Lade …")}</div>`);
  } else if (S.chatPeer !== null) {
    return chatView();
  } else {
    h += card(isAdmin() ? "Reticulum-Knoten" : `Mesh · ${esc(S.me.user)}`, copyRow("Meine LXMF-Adresse", m.address) +
      `<div class="small">${m.transport ? "Transport-Knoten (leitet für andere weiter)" : "Endpunkt"} · ${m.propagation ? "Propagation-Node aktiv" : "ohne Propagation-Node"}</div>
       <div class="dim">${m.paths} bekannte Pfade · ${m.peers} LXMF-Teilnehmer gehört</div>
       <div class="row" style="margin-top:6px"><button class="btn" data-act="newChat">Neue Nachricht</button>
       <button class="btn outline" data-act="announce">Announce senden</button></div>`);
    if (isAdmin()) h += card("Schnittstellen", (m.interfaces || []).map(i => `<div class="row"><div class="grow"><b>${esc(i.name)}</b>
       <div class="dim">↓ ${fmtSize(i.rx || 0)} · ↑ ${fmtSize(i.tx || 0)}${i.clients != null ? ` · ${i.clients} verbunden` : ""}</div></div>
       <div class="small ${i.online ? "good" : "warn"}">${i.online ? "online" : "offline"}</div></div>`).join("") || `<div class="dim">Keine</div>`);
    const conv = S.conv || [];
    h += card("Unterhaltungen", conv.length ? `<div class="list">${conv.map(c => `<div class="item click" data-chat="${esc(c.peer)}">
       <div class="grow"><div class="name">${esc(c.name || c.peer)}${c.unread ? ` <span class="chip on" style="padding:0 6px">${c.unread}</span>` : ""}</div>
       <div class="dim">${esc(c.last)}</div></div><div class="dim">${fmtTime(c.time)}</div></div>`).join("")}</div>` : `<div class="dim">Noch keine Nachrichten.</div>`);
    const peers = S.peers || [];
    h += card("Gehörte Teilnehmer", peers.length ? `<div class="list">${peers.slice(0, 50).map(p => `<div class="item click" data-chat="${esc(p.hash)}">
       <div class="grow"><div class="name">${esc(p.name || "Unbenannt")}</div><div class="dim mono">${esc(p.hash)}</div></div>
       <div class="dim">${fmtTime(p.heard)}</div></div>`).join("")}</div>` : `<div class="dim">Noch keine Announces empfangen.</div>`);
  }
  h += meshSettings(s);
  return h;
}

function chatView() {
  const c = S.chat || { messages: [], name: "" };
  const peer = S.chatPeer;
  const head = peer ? `<div class="row"><button class="icon" data-act="closeChat">${svg("back")}</button>
     <div class="grow"><b>${esc(c.name || "Unterhaltung")}</b><div class="dim mono">${esc(peer)}</div></div></div>`
    : `<div class="row"><button class="icon" data-act="closeChat">${svg("back")}</button><b>Neue Nachricht</b></div>
       <label class="field"><span>LXMF-Adresse des Empfängers (32 Hex-Zeichen)</span><input class="in mono" id="chatTo" maxlength="34" autocomplete="off"></label>`;
  const msgs = c.messages.map(m => `<div class="bubble ${m.dir}">${esc(m.content)}
     <div class="meta">${fmtTime(m.time)}${m.dir === "out" ? " · " + ({ sending: "wird gesendet", delivered: "zugestellt", failed: "fehlgeschlagen" }[m.state] || m.state) : ""}</div></div>`).join("");
  return card("", head + `<div class="bubbles">${msgs || `<div class="dim">Noch keine Nachrichten.</div>`}</div>
     <div class="composer"><textarea class="in" id="chatText" placeholder="Nachricht"></textarea>
     <button class="btn" data-act="send" title="Senden">${svg("send", "ficon")}</button></div>`);
}

function meshSettings(s) {
  if (!("rnsEnabled" in s)) return "";
  let b = `<div class="dim">Änderungen starten PocketAP neu.</div>` + sw("rnsEnabled", "Reticulum aktiv", "", s.rnsEnabled);
  if (s.rnsEnabled) {
    b += sw("rnsTransport", "Transport-Knoten", "Leitet Pakete für andere Reticulum-Geräte weiter", s.rnsTransport);
    b += sw("rnsAutoInterface", "Im PocketAP-Netz automatisch finden", "AutoInterface auf WLAN-AP und USB", s.rnsAutoInterface);
    b += sw("rnsPropagation", "LXMF-Propagation-Node", "Speichert Nachrichten für Teilnehmer, die gerade offline sind", s.rnsPropagation);
    b += sw("rnsTestnet", "Mit dem öffentlichen Testnetz verbinden", "Über den Uplink, wenn Internet da ist", s.rnsTestnet);
    b += field("rnsConnect", "Mit anderen Knoten verbinden (host:port, mehrere mit Komma)", s.rnsConnect || "", "text", 'placeholder="z. B. 10.0.0.5:4242"');
    b += field("rnsDisplayName", "Anzeigename", s.rnsDisplayName);
    b += field("rnsTcpPort", "TCP-Port für andere Knoten (0 = aus)", s.rnsTcpPort, "number", 'min="0" max="65535"');
    b += `<div class="sep"></div>` + sw("rnodeEnabled", "RNode (LoRa) per USB", "Funkmodul mit RNode-Firmware", s.rnodeEnabled);
    if (s.rnodeEnabled) {
      b += field("rnodePort", "Serieller Port (auto = erstes USB-Gerät)", s.rnodePort);
      b += field("rnodeFrequency", "Frequenz (Hz)", s.rnodeFrequency, "number");
      b += field("rnodeBandwidth", "Bandbreite (Hz)", s.rnodeBandwidth, "number");
      b += field("rnodeSpreadingFactor", "Spreading Factor (7–12)", s.rnodeSpreadingFactor, "number", 'min="5" max="12"');
      b += field("rnodeCodingRate", "Coding Rate (5–8)", s.rnodeCodingRate, "number", 'min="5" max="8"');
      b += field("rnodeTxPower", "Sendeleistung (dBm)", s.rnodeTxPower, "number", 'min="0" max="30"');
      b += `<div class="dim">Frequenz und Leistung nach den Regeln deines Landes wählen (Europa z. B. 869,525 MHz, max. 14 dBm bzw. 27 dBm im Unterband P).</div>`;
    }
  }
  return card("Reticulum-Einstellungen", b);
}

function logs() {
  const l = S.logs || { logs: [], conns: [] };
  const tabs = `<div class="tabs2">${chips([["conns", "DNS-Anfragen"], ["events", "Ereignisse"]], S.logTab, "data-logtab")}</div>`;
  const body = S.logTab === "conns"
    ? (l.conns.length ? l.conns.map(c => `<div class="mono small ${c.blocked ? "bad" : ""}">${new Date(c.time * 1000).toLocaleTimeString("de-CH")} ${esc(c.client)} → ${esc(c.host)} ${esc(c.type)}${c.blocked ? " ✕" : ""}</div>`).join("") : `<div class="dim">Noch keine Anfragen.</div>`)
    : l.logs.map(x => `<div class="mono small">${esc(x)}</div>`).join("");
  return tabs + card("", body);
}

// ------------------------------------------------------------------ dialogs
function settingsDialog() {
  const admin = S.me?.role === "admin";
  return `<div class="scrim" data-act="closeDialog"><div class="dialog" data-stop>
    <h3>Einstellungen</h3>
    <div class="dim">Design</div>${chips(STYLES, theme.style, "data-style")}${chips(MODES, theme.mode, "data-mode")}
    <div class="sep"></div>
    <div class="dim">PocketAP ${esc(S.info?.version)} · ${S.info?.platform === "linux" ? "Linux" : "Android"}</div>
    ${admin && feat("update") ? `<div class="row"><button class="btn outline" data-act="checkUpdate">Nach Updates suchen</button>
      <span class="small">${esc(updateText())}</span></div>
      ${S.update?.state === "found" ? `<button class="btn" data-act="installUpdate">Version ${esc(S.update.version)} installieren</button>` : ""}` : ""}
    ${admin ? `<div class="sep"></div><label class="field"><span>Neues Admin-Passwort (min. 8 Zeichen)</span>
      <input class="in" id="newAdminPw" type="password" minlength="8" autocomplete="new-password"></label>
      <button class="btn outline" data-act="changePw">Passwort ändern</button>` : ""}
    ${S.me?.role === "user" ? `<div class="sep"></div><div class="dim">Angemeldet als ${esc(S.me.user)}</div>
      <label class="field"><span>Aktuelles Passwort</span><input class="in" id="oldPw" type="password" autocomplete="current-password"></label>
      <label class="field"><span>Neues Passwort (min. 8 Zeichen)</span><input class="in" id="newPw" type="password" minlength="8" autocomplete="new-password"></label>
      <button class="btn outline" data-act="changeOwnPw">Passwort ändern</button>` : ""}
    <div class="actions"><button class="btn text" data-act="logout">Abmelden</button><button class="btn text" data-act="closeDialog">Schliessen</button></div>
  </div></div>`;
}
const updateText = () => ({ idle: "", current: "Die installierte Version ist aktuell.", found: `Version ${S.update?.version} ist verfügbar.`,
  loading: "Update wird geladen …", installing: "Wird installiert, PocketAP startet neu …", failed: S.update?.error || "Fehlgeschlagen" }[S.update?.state || "idle"] || "");

function confirmDialog(text, action, run) {
  S.onConfirm = run;
  S.dialog = `<div class="scrim" data-act="closeDialog"><div class="dialog" data-stop><h3>${esc(text)}</h3>
    <div class="actions"><button class="btn text" data-act="closeDialog">Abbrechen</button><button class="btn danger" data-confirm>${esc(action)}</button></div></div></div>`;
}

// ------------------------------------------------------------------ main render
// [id, label, icon, roles allowed, feature]
const TABS = [
  ["overview", "Übersicht", "home", "admin"], ["files", "Dateien", "folder", "admin user files"], ["security", "Sicherheit", "shield", "admin"],
  ["devices", "Geräte", "devices", "admin"], ["mesh", "Mesh", "hub", "admin user", "mesh"], ["log", "Log", "list", "admin"],
];
const visibleTabs = () => TABS.filter(t => t[3].split(" ").includes(S.me.role) && (!t[4] || feat(t[4])));

function loginView() {
  const android = S.info?.platform === "android";
  return `<div class="login"><div class="logo"><img src="icon.svg" alt=""><h1>PocketAP</h1>
    <div class="dim">Admin: Benutzer „admin“ · sonst eigenes Benutzerkonto oder Freigabe-Benutzer</div></div>
    <form class="card" id="login"><label class="field"><span>Benutzer</span><input class="in" name="user" autocomplete="username" value="${esc(S.info?.defaultUser || "admin")}"></label>
    <label class="field"><span>Passwort</span><input class="in" name="password" type="password" autocomplete="current-password" autofocus></label>
    <div id="loginErr" class="bad small"></div><button class="btn wide" type="submit">Anmelden</button></form>
    <div class="dim" style="text-align:center;margin-top:8px">${android ? "Admin-Passwort steht in der PocketAP-App auf dem Handy (Einstellungen)." :
      `Passwort vergessen? Auf dem Gerät: <span class="mono" style="white-space:nowrap">sudo pocketapd --info</span>`}</div></div>`;
}

function render() {
  const app = $app();
  if (!S.me) return;
  if (!S.me.role) { app.innerHTML = loginView(); return; }
  const a = document.activeElement;
  if (a && app.contains(a) && (a.tagName === "TEXTAREA" || (a.tagName === "INPUT" && a.type !== "checkbox") || a.tagName === "SELECT")) return; // don't disturb typing
  const tabs = visibleTabs();
  if (!tabs.find(t => t[0] === S.tab)) S.tab = tabs[0][0];
  const view = { overview, files, security, devices, mesh, log: logs }[S.tab]();
  const unread = (S.conv || []).reduce((n, c) => n + c.unread, 0);
  const y = window.scrollY;
  app.innerHTML = `<div class="shell"><header class="top"><h1>PocketAP</h1>
      <button class="icon" data-act="settings" title="Einstellungen">${svg("gear")}</button>
      ${S.me.role === "admin" && (S.status?.state === "RUNNING" || S.status?.state === "STARTING") ? `<button class="icon" data-act="stop" title="Stoppen" style="color:var(--bad)">${svg("power")}</button>` : ""}
    </header><main class="${["files", "log"].includes(S.tab) || (S.tab === "mesh" && S.chatPeer !== null) ? "wide" : "cols"}">${view}</main></div>
    ${tabs.length > 1 ? `<nav class="bottom"><div class="wrap">${tabs.map(([id, label, icon]) => `<button class="${id === S.tab ? "on" : ""}" data-tab="${id}">
      <span class="pill">${svg(icon)}</span>${id === "mesh" && unread ? `<span class="badge">${unread}</span>` : ""}${label}</button>`).join("")}</div></nav>` : ""}
    ${typeof S.dialog === "function" ? S.dialog() : S.dialog || ""}`;
  window.scrollTo(0, y);
}

// ------------------------------------------------------------------ data
async function refresh(full) {
  if (!S.me?.role) return;
  try {
    if (S.me.role === "admin") {
      const jobs = [api("GET", "/api/status").then(x => S.status = x)];
      if (full || !S.settings) jobs.push(api("GET", "/api/settings").then(x => S.settings = x));
      if (S.tab === "devices" || S.tab === "overview" && !S.ifaces) jobs.push(api("GET", "/api/interfaces").then(x => S.ifaces = x), api("GET", "/api/scan").then(x => S.scan = x));
      if (S.tab === "log" || S.tab === "devices") jobs.push(api("GET", "/api/logs").then(x => S.logs = x));
      if (S.tab === "security") jobs.push(api("GET", "/api/users").then(x => S.users = x.users));
      await Promise.all(jobs);
    }
    if ((isAdmin() || S.me.role === "user") && feat("mesh")) {
      const jobs = [];
      if (S.me.role === "user") jobs.push(api("GET", "/api/mesh/status").then(x => S.meshSt = x).catch(e => S.meshSt = { running: false, error: e.message }));
      jobs.push(api("GET", "/api/mesh/conversations").then(x => S.conv = x.conversations).catch(() => { }));
      if (S.tab === "mesh") {
        jobs.push(api("GET", "/api/mesh/peers").then(x => S.peers = x.peers).catch(() => { }));
        if (S.chatPeer) jobs.push(api("GET", `/api/mesh/messages?peer=${S.chatPeer}`).then(x => S.chat = x).catch(() => { }));
      }
      await Promise.all(jobs);
    }
    if (S.tab === "files" && (full || !S.files)) await loadFiles(S.path);
  } catch (e) { console.warn(e); }
  render();
}

async function loadFiles(path) {
  try {
    S.files = await api("GET", `/api/files?path=${encodeURIComponent(path)}`);
    S.path = S.files.path;
  } catch (e) { S.files = { error: e.message, files: [], path: "" }; S.path = ""; }
}

async function setSetting(key, value) {
  try {
    const r = await api("POST", "/api/settings", { [key]: value });
    S.settings = r.settings;
    if (!r.changed.includes(key)) toast("Ungültiger Wert");
  } catch (e) { toast(e.message); }
  render();
}

async function upload(list) {
  const box = document.getElementById("upl");
  for (const f of list) {
    if (box) box.innerHTML = `<div class="small">Lade ${esc(f.name)} hoch …</div>`;
    try { await api("PUT", `/api/file?path=${encodeURIComponent((S.path ? S.path + "/" : "") + f.name)}`, f, true); }
    catch (e) { toast(`${f.name}: ${e.message}`); }
  }
  await loadFiles(S.path); render();
}

// ------------------------------------------------------------------ events
document.addEventListener("click", async ev => {
  const t = ev.target.closest("[data-act],[data-tab],[data-copy],[data-path],[data-del],[data-style],[data-mode],[data-logtab],[data-chat],[data-confirm]");
  if (!t) return;
  if (t.dataset.act === "closeDialog" && ev.target.closest("[data-stop]") && !ev.target.closest('button[data-act="closeDialog"]')) return;
  if (t.tagName === "A" && t.dataset.path === undefined) return;
  ev.preventDefault();
  const d = t.dataset;
  if (d.tab) { S.tab = d.tab; S.chatPeer = null; window.scrollTo(0, 0); render(); refresh(true); return; }
  if (d.copy !== undefined) return copy(d.copy);
  if (d.path !== undefined) { await loadFiles(d.path); render(); return; }
  if (d.del) {
    const p = d.del;
    confirmDialog(`„${p.split("/").pop()}“ löschen?`, "Löschen", async () => {
      try { await api("DELETE", `/api/file?path=${encodeURIComponent(p)}`); } catch (e) { toast(e.message); }
      await loadFiles(S.path);
    });
    render(); return;
  }
  if (d.confirm !== undefined) {
    S.dialog = null;
    const run = S.onConfirm; S.onConfirm = null;
    if (run) await run();
    render(); return;
  }
  if (d.style) return setTheme(d.style, null);
  if (d.mode) return setTheme(null, d.mode);
  if (d.logtab) { S.logTab = d.logtab; render(); return; }
  if (d.chat) { S.chatPeer = d.chat; S.chat = null; render(); refresh(); return; }
  switch (d.act) {
    case "start": await api("POST", "/api/start").catch(e => toast(e.message)); setTimeout(() => refresh(true), 800); break;
    case "stop": await api("POST", "/api/stop").catch(e => toast(e.message)); setTimeout(() => refresh(true), 800); break;
    case "settings": S.dialog = settingsDialog; render(); break;
    case "closeDialog": S.dialog = null; render(); break;
    case "logout": await api("POST", "/api/logout").catch(() => { }); S.dialog = null; S.me.role = null; render(); break;
    case "checkUpdate":
      try { S.update = await api("POST", "/api/update/check"); } catch (e) { S.update = { state: "failed", error: e.message }; }
      S.dialog = settingsDialog; render(); break;
    case "installUpdate":
      await api("POST", "/api/update/install").catch(e => toast(e.message)); S.update = { state: "loading" }; S.dialog = settingsDialog; render(); break;
    case "changePw": {
      const v = document.getElementById("newAdminPw").value;
      if (v.length < 8) { toast("Mindestens 8 Zeichen"); break; }
      await setSetting("adminPassword", v); S.dialog = null; toast("Passwort geändert"); render(); break;
    }
    case "changeOwnPw": {
      const o = document.getElementById("oldPw").value, n = document.getElementById("newPw").value;
      if (n.length < 8) { toast("Mindestens 8 Zeichen"); break; }
      try { await api("POST", "/api/me/password", { old: o, password: n }); S.dialog = null; S.me.role = null; toast("Passwort geändert – bitte neu anmelden"); }
      catch (e) { toast(e.message); }
      render(); break;
    }
    case "userDel": {
      const n = d.name;
      confirmDialog(`Benutzer „${n}“ löschen?${feat("mesh") ? " Seine LXMF-Adresse und Chats werden gelöscht." : ""}`, "Löschen", async () => {
        try { S.users = (await api("DELETE", `/api/users?name=${encodeURIComponent(n)}`)).users; } catch (e) { toast(e.message); }
      });
      render(); break;
    }
    case "userPw": {
      const pw = prompt(`Neues Passwort für ${d.name} (min. 8 Zeichen)`);
      if (pw) { try { S.users = (await api("POST", "/api/users", { name: d.name, password: pw })).users; toast("Passwort geändert"); } catch (e) { toast(e.message); } render(); }
      break;
    }
    case "saveRoles": {
      const roles = {};
      for (const p of S.ifaces?.ports || []) {
        const dr = S.roleDraft[p.name] || {}, role = dr.role ?? p.role, ip = dr.ip ?? p.roleIp;
        if (role !== "auto") roles[p.name] = role === "lan" ? { role, ip: ip.trim() } : { role };
      }
      try {
        const r = await api("POST", "/api/settings", { ifaceRoles: roles });
        if (!r.changed.includes("ifaceRoles")) toast("Ungültig: nur ein Access Point, LAN-Netz privat (z. B. 10.7.0.1/24) und ohne Überschneidung");
        else { S.roleDraft = {}; toast("Übernommen"); S.ifaces = await api("GET", "/api/interfaces"); }
        S.settings = r.settings;
      } catch (e) { toast(e.message); }
      render(); break;
    }
    case "saveBlocklist": await setSetting("customBlocklist", document.getElementById("customBlocklist").value); toast("Sperrliste übernommen"); break;
    case "mkdir": {
      const n = prompt("Name des neuen Ordners");
      if (n) { await api("POST", `/api/mkdir?path=${encodeURIComponent((S.path ? S.path + "/" : "") + n)}`).catch(e => toast(e.message)); await loadFiles(S.path); render(); }
      break;
    }
    case "scan": S.scan = await api("POST", "/api/scan", {}).catch(e => (toast(e.message), S.scan)); render(); break;
    case "announce": await api("POST", "/api/mesh/announce").catch(e => toast(e.message)); toast("Announce gesendet"); break;
    case "newChat": S.chatPeer = ""; S.chat = { messages: [] }; render(); break;
    case "closeChat": S.chatPeer = null; render(); refresh(); break;
    case "send": {
      const text = document.getElementById("chatText").value.trim();
      const to = S.chatPeer || document.getElementById("chatTo")?.value.trim();
      if (!text || !to) break;
      t.disabled = true;
      try {
        await api("POST", "/api/mesh/send", { to, content: text });
        S.chatPeer = to.toLowerCase(); document.getElementById("chatText").value = ""; document.activeElement?.blur();
      } catch (e) { toast(e.message); }
      t.disabled = false; refresh(); break;
    }
  }
});

document.addEventListener("change", ev => {
  const t = ev.target;
  if (t.dataset.upload !== undefined) return upload([...t.files]);
  if (t.dataset.role || t.dataset.roleip) {
    const n = t.dataset.role || t.dataset.roleip;
    S.roleDraft[n] = { ...S.roleDraft[n], [t.dataset.role ? "role" : "ip"]: t.value };
    if (t.dataset.role && t.value === "lan" && !(S.roleDraft[n].ip ?? S.ifaces.ports.find(p => p.name === n)?.roleIp))
      S.roleDraft[n].ip = `10.${7 + S.ifaces.ports.findIndex(p => p.name === n)}.0.1/24`;
    t.blur(); render(); return;
  }
  const key = t.dataset.set;
  if (!key) return;
  const v = t.type === "checkbox" ? t.checked : t.type === "number" ? Number(t.value) : t.value;
  t.blur();
  setSetting(key, v);
});

document.addEventListener("keydown", ev => {
  if (ev.key === "Escape" && S.dialog) { S.dialog = null; render(); return; }
  if (ev.key === "Enter" && ev.target.tagName === "INPUT" && ev.target.dataset.set) ev.target.blur();
  if (ev.key === "Enter" && (ev.ctrlKey || ev.metaKey) && ev.target.id === "chatText") document.querySelector('[data-act="send"]')?.click();
});

document.addEventListener("submit", async ev => {
  if (ev.target.id === "addUser") {
    ev.preventDefault();
    const f = new FormData(ev.target);
    try {
      S.users = (await api("POST", "/api/users", { name: f.get("name").trim().toLowerCase(), display: f.get("display").trim(), password: f.get("password") })).users;
      ev.target.reset(); document.activeElement?.blur(); toast("Benutzer angelegt");
    } catch (e) { toast(e.message); }
    render(); return;
  }
  if (ev.target.id !== "login") return;
  ev.preventDefault();
  const f = new FormData(ev.target);
  try {
    const r = await api("POST", "/api/login", { user: f.get("user"), password: f.get("password") });
    S.me.role = r.role; S.me.user = r.user || (r.role === "admin" ? "admin" : ""); S.tab = r.role === "admin" ? "overview" : r.role === "user" && feat("mesh") ? "mesh" : "files";
    S.conv = S.peers = S.chat = S.meshSt = S.users = null; S.chatPeer = null;
    document.activeElement?.blur();
    await refresh(true);
  } catch (e) { document.getElementById("loginErr").textContent = e.message; }
});

// drag & drop upload in the file manager
document.addEventListener("dragover", ev => { if (S.tab === "files") ev.preventDefault(); });
document.addEventListener("drop", ev => { if (S.tab === "files" && !S.files?.readOnly) { ev.preventDefault(); upload([...ev.dataTransfer.files]); } });

// ------------------------------------------------------------------ start
(async () => {
  applyTheme();
  try {
    [S.info, S.me] = await Promise.all([api("GET", "/api/info"), api("GET", "/api/me")]);
  } catch (e) { $app().innerHTML = `<div class="boot">PocketAP nicht erreichbar</div>`; return; }
  if (!localStorage.getItem("pa.style") && S.me.theme) { theme.style = S.me.theme; theme.mode = S.me.themeMode; applyTheme(); }
  if (S.me.role === "files") S.tab = "files";
  if (S.me.role === "user") S.tab = feat("mesh") ? "mesh" : "files";
  render();
  await refresh(true);
  setInterval(() => { if (!document.hidden && !S.dialog) refresh(); }, 2500);
})();
