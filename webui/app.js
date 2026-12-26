// PocketAP web GUI: the same screens as the app, for the Linux edition (Pi, BeagleBone) and the
// Android app. Plain JavaScript, no build step. Talks to /api/* (see linux/pocketapd/web.py).
import { PALETTES } from "./themes.js";
import { svg } from "./icons.js";
import { Graph, guessType, devName, TYPES, groupColor } from "./netmap.js";
import { initRouter, travelView, rulesView, systemView, routerAct, routerChange, routerSubmit, netBanner, loginBar } from "./router.js";
import { lang, setLang, translate } from "./i18n.js";

// ------------------------------------------------------------------ state, helpers
const S = {
  info: null, me: null, status: null, settings: null, tab: "overview", files: null, path: "",
  ifaces: null, scan: null, logs: null, logTab: "conns", conv: null, peers: null, chat: null, chatPeer: null,
  dialog: null, update: null, users: null, meshSt: null, roleDraft: {}, portSel: null, wifiNets: {},
  dev: null, sel: null, scanNets: null, devFilter: "", devNet: "all", busy: false, graph: null,
};
const isAdmin = () => S.me?.role === "admin";
const $app = () => document.getElementById("app");
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fmtSize = b => b < 1024 ? `${b} B` : b < 1 << 20 ? `${(b / 1024).toFixed(0)} KB` : b < 1 << 30 ? `${(b / 1048576).toFixed(1)} MB` : `${(b / 1073741824).toFixed(2)} GB`;
const fmtTime = t => new Date(t * 1000).toLocaleString("de-CH", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
const fmtDur = s => s < 60 ? `${s} s` : s < 3600 ? `${Math.floor(s / 60)} min` : s < 86400 ? `${Math.floor(s / 3600)} h ${Math.floor(s % 3600 / 60)} min` : `${Math.floor(s / 86400)} d`;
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
  style: STYLES.some(x => x[0] === localStorage.getItem("pa.style")) ? localStorage.getItem("pa.style") : "STANDARD",
  mode: MODES.some(x => x[0] === localStorage.getItem("pa.mode")) ? localStorage.getItem("pa.mode") : "DARK",
};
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
  set("--accentSoft", mix(p.bg, p.accent, dark ? .12 : .1));
  set("--shadow", dark ? "0 1px 2px rgba(0,0,0,.35), 0 8px 24px rgba(0,0,0,.18)" : "0 1px 2px rgba(16,24,40,.06), 0 8px 24px rgba(16,24,40,.07)");
  const fam = f => f === "serif" ? "Georgia, 'Times New Roman', serif" : f === "monospace" ? "ui-monospace, Menlo, Consolas, monospace" : "system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif";
  set("--head", fam(p.headlineFont || p.font)); set("--body", fam(p.font));
  document.querySelector('meta[name="color-scheme"]').content = dark ? "dark" : "light";
  document.documentElement.style.colorScheme = dark ? "dark" : "light";
  document.documentElement.dataset.dark = dark ? "1" : "0";
  document.querySelector('meta[name="theme-color"]')?.setAttribute("content", p.bg);
}
function setTheme(style, mode) {
  if (style && STYLES.some(x => x[0] === style)) theme.style = style;
  if (mode && MODES.some(x => x[0] === mode)) theme.mode = mode;
  localStorage.setItem("pa.style", theme.style); localStorage.setItem("pa.mode", theme.mode);
  applyTheme();
  if (S.me?.role === "admin") api("POST", "/api/settings", { theme: theme.style, themeMode: theme.mode }).catch(() => { });
  render();
}
matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => theme.mode === "SYSTEM" && applyTheme());

// ------------------------------------------------------------------ building blocks
const card = (title, body, o = {}) => `<section class="card ${o.cls || ""}">${title ? `<div class="card-h">${o.icon ? svg(o.icon) : ""}<h2>${esc(title)}</h2>${o.extra || ""}</div>` : ""}${body}</section>`;
const copyRow = (label, value) => `<div class="row copy"><div class="grow"><div class="dim">${esc(label)}</div><div class="v">${esc(value)}</div></div>
  <button class="icon" data-copy="${esc(value)}" title="Kopieren">${svg("copy")}</button></div>`;
const kv = (k, v) => v === "" || v == null ? "" : `<div class="kv"><span>${esc(k)}</span><b>${v}</b></div>`;
// rows for settings the platform does not have (e.g. NAT on Android, proxy on Linux) are left out
const has = key => !S.settings || key in S.settings;
const sw = (key, label, sub, checked, disabled) => !has(key) ? "" : `<label class="row sw"><div class="grow"><div>${esc(label)}</div>${sub ? `<div class="dim">${esc(sub)}</div>` : ""}</div>
  <span class="switch"><input type="checkbox" data-set="${key}" ${checked ? "checked" : ""} ${disabled ? "disabled" : ""}><span></span></span></label>`;
const field = (key, label, value, type = "text", attrs = "") => !has(key) ? "" : `<label class="field"><span>${esc(label)}</span>
  <input class="in" data-set="${key}" type="${type}" value="${esc(value)}" ${attrs}></label>`;
const chips = (items, current, attr) => `<div class="chips">${items.map(([v, l]) => `<button class="chip ${v === current ? "on" : ""}" ${attr}="${esc(v)}">${esc(l)}</button>`).join("")}</div>`;
const feat = f => S.info?.features?.[f];
/** Inside the Android app (WebView): native actions such as the DNS-filter VPN, update and quit. */
const AND = window.PocketAndroid;
// in the app the page draws under status and gesture bar: take their size from the app (never less than
// 16 px at the bottom, so the gesture bar never sits on the menu labels)
function appInsets() {
  if (!AND) return;
  let i = {};
  try { i = JSON.parse(AND.insets?.() || "{}"); } catch { i = {}; }
  const r = document.documentElement.style, cur = parseFloat(r.getPropertyValue("--sab")) || 0;
  if (i.t) r.setProperty("--sat", i.t + "px");
  r.setProperty("--sab", Math.max(16, i.b ?? cur) + "px");
  if (i.l) r.setProperty("--sal", i.l + "px");
  if (i.r) r.setProperty("--sar", i.r + "px");
}
if (AND) { appInsets(); addEventListener("resize", appInsets); [500, 1500, 4000].forEach(t => setTimeout(appInsets, t)); }
const isRunning = () => ["RUNNING", "STARTING"].includes(S.status?.state);
const STATE = { STOPPED: ["Gestoppt", "dim"], STARTING: ["Startet …", "warn"], RUNNING: ["Aktiv", "good"], ERROR: ["Fehler", "bad"] };

// ------------------------------------------------------------------ overview
// iPhone/iPad in Safari (not yet on the home screen): how to add PocketAP as an app
const IOS = /iPhone|iPad|iPod/.test(navigator.userAgent) || navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1;
const STANDALONE = navigator.standalone === true || matchMedia("(display-mode: standalone)").matches;
const WIFI_CLS = { online: "good", captive: "warn", connected: "warn", password: "bad", stuck: "bad", none: "bad", setup: "warn" };
function homeScreenHint() {
  if (AND || !IOS || STANDALONE || localStorage.getItem("pa.a2hs")) return "";
  return `<section class="card banner"><div class="row"><span class="pico">${svg("down")}</span>
    <div class="grow"><b>PocketAP als App aufs iPhone</b><div class="small dim">In Safari unten auf <b>Teilen</b> (Quadrat mit Pfeil) → <b>Zum Home-Bildschirm</b>.
    Dann öffnet PocketAP im Vollbild mit eigenem Symbol – solange das iPhone im PocketAP-WLAN ist.</div></div>
    <button class="btn text" data-act="a2hsHide">Ok</button></div></section>`;
}

function overview() {
  const st = S.status, s = S.settings;
  if (!st || !s) return card("", `<div class="dim">Lade …</div>`);
  const [txt, cls] = STATE[st.state] || [st.state, ""];
  const run = isRunning();
  const clients = st.ap?.clientList?.length ?? st.ap?.clients?.length ?? 0;
  let h = `<section class="card hero ${cls}"><div class="hero-main">
      <div class="pulse ${cls}"></div>
      <div class="grow"><div class="dim">Status</div><div class="big">${txt}</div>
        <div class="small ${st.upstream === "offline" ? "warn" : "dim"}">${svg(st.upstream === "offline" ? "unlink" : "globe", "sm")} Internet: ${esc(st.upstream)}${{ online: ` · <span class="good" id="netState">online</span>`, captive: ` · <span class="warn" id="netState">Anmeldung nötig</span>`, offline: st.upstream === "offline" ? "" : ` · <span class="warn" id="netState">kein Internet</span>` }[st.net?.state] || ""}</div></div>
      ${run ? `<button class="btn danger" data-act="stop">${svg("power", "sm")} Stoppen</button>` : `<button class="btn" data-act="start">${svg("power", "sm")} Starten</button>`}
    </div>
    ${(st.phones || []).map(f => `<div class="small" style="margin-top:6px">${esc(f.name)}: ${phoneText(f)}</div>`).join("")}
    ${st.wifi && !(st.wifi.state === "none" && st.phones?.length) ? `<div class="small" style="margin-top:6px" id="wifiState">WLAN-Stick: <span class="${WIFI_CLS[st.wifi.state] || ""}">${esc(st.wifi.text)}</span></div>` : ""}
    ${st.error ? `<div class="bad small" style="margin-top:8px">${esc(st.error)}</div>` : ""}
    ${st.upstream === "offline" ? `<div class="dim" style="margin-top:6px">Offline-Modus: Dateiaustausch und Mesh funktionieren trotzdem.</div>` : ""}
    ${st.restartPending ? `<div class="warn small">Neustart läuft …</div>` : ""}</section>`;
  if (feat("travel")) h = netBanner() + h;
  h = homeScreenHint() + h;
  const tiles = [
    ["graph", "Geräte im WLAN", clients, "map"],
    ["ports", "Anschlüsse", (st.endpoints || []).filter(e => !e.v6).length + " aktiv", "ports"],
    feat("smb") && s.smbEnabled ? ["folder", "SMB-Sitzungen", st.smb?.sessions ?? 0, "files"] : null,
    feat("mesh") && st.mesh?.running ? ["hub", "Mesh-Teilnehmer", st.mesh.peers ?? 0, "mesh"] : null,
  ].filter(Boolean);
  h += setupBanner();
  h += `<div class="tiles">${tiles.map(([i, l, v, tab]) => `<button class="tile" data-tab="${tab}">${svg(i)}<div><b>${esc(v)}</b><span>${esc(l)}</span></div></button>`).join("")}</div>`;
  if (st.ap?.ssid) {
    const q = x => x.replace(/([\;,:"])/g, "\\$1");
    const wifi = `WIFI:T:WPA;S:${q(st.ap.ssid)};P:${q(st.ap.passphrase)};;`;
    h += card("WLAN beitreten", `<div class="join"><div class="grow">` + copyRow("Netzwerkname (SSID)", st.ap.ssid) + copyRow("Passwort", st.ap.passphrase) +
      copyRow("IP des Geräts", st.ap.ip) + (st.ap.ipv6 ? copyRow("IPv6", st.ap.ipv6) : "") +
      `<div class="good small">${clients} Gerät(e) verbunden</div></div>
       <div class="qrbox"><div class="qr">${qrSvg(wifi)}</div><div class="dim">Mit der Kamera scannen</div></div></div>`, { icon: "wifi" });
  }
  const groups = {};
  (st.endpoints || []).forEach(e => (groups[e.name] ||= []).push(e));
  for (const g of Object.values(groups)) {
    const main = g.find(e => !e.v6) || g.find(e => !e.linkLocal) || g[0];
    const host = urlHost(main.ip.split("%")[0]);
    const port = st.smb?.port && st.smb.port !== 445 ? `:${st.smb.port}` : "";
    let b = copyRow("Web-GUI und Dateien (Browser)", `http://${host}:${s.webPort}`);
    if (s.smbEnabled) {
      b += copyRow("SMB (Windows, macOS, Linux, Dateimanager)", `smb://${host}${port}/${s.shareName}`);
      if (port === "") b += copyRow("Windows-Explorer", `\\\\${main.ip.includes(":") ? main.ip.replace(/:/g, "-") + ".ipv6-literal.net" : main.ip}\\${s.shareName}`);
      b += copyRow("SMB Benutzer / Passwort", `${s.smbUser} / ${s.smbPassword}`);
    }
    if (s.chatPort && s.rnsEnabled && feat("mesh")) b += copyRow("Chat (Reticulum) für alle im Netz", `http://${host}:${s.chatPort}`);
    if (s.nat && main.kind === "AP") b += `<div class="small good" style="margin-top:6px">Internet wird per NAT geteilt – auf den Geräten ist nichts einzustellen.</div>`;
    const v6 = g.filter(e => e.v6 && e !== main && !e.linkLocal);
    if (v6.length) b += `<div class="sep"></div>` + v6.map(e => copyRow("Web-GUI (IPv6)", `http://${urlHost(e.ip)}:${s.webPort}`)).join("");
    const kind = { AP: ["WLAN-Access-Point", "wifi"], USB: ["USB", "usb"], ETHERNET: ["Ethernet", "ethernet"] }[main.kind] || [main.name, "ports"];
    h += card(`Zugriff über ${kind[0]}`, b, { icon: kind[1], extra: `<span class="pill mono">${esc(main.ip.split("%")[0])}</span>` });
  }
  if (feat("rtl")) h += rtlCard(st, s, run);
  h += apSettings(s) + serviceSettings(s);
  return h;
}

function rtlCard(st, s, run) {
  const r = st.rtl || {};
  let b = sw("rtlEnabled", "RTL-SDR-Stick im Netz freigeben", `Stick per USB anstecken · Port ${s.rtlPort}`, s.rtlEnabled);
  if (s.rtlEnabled) {
    if (run) {
      b += `<div class="small ${r.stick ? "good" : "warn"}">${r.stick ? `Stick bereit · ${esc(r.stick)}` : esc(r.note || "Suche Stick …")}</div>`;
      b += r.client ? `<div class="small good">Verbunden: ${esc(r.client)}${r.bytesPerSec ? ` · ${fmtSize(r.bytesPerSec)}/s` : ""}</div>`
        : r.stick ? `<div class="dim">Wartet auf Client (ein Client gleichzeitig)</div>` : "";
      (st.endpoints || []).filter(e => !e.linkLocal).forEach(e => b += copyRow(`rtl_tcp über ${e.name}${e.v6 ? " (IPv6)" : ""}`, `${urlHost(e.ip)}:${s.rtlPort}`));
    } else b += `<div class="dim">Startet zusammen mit PocketAP.</div>`;
    b += `<div class="dim">Auf dem anderen Gerät z. B. SDR++, SDR#, GQRX oder eine rtl_tcp-App: Quelle „RTL-TCP“, Adresse und Port von oben eintragen.</div>`;
    b += field("rtlPort", "rtl_tcp-Port", s.rtlPort, "number", 'min="1" max="65535"');
  }
  return card("RTL-SDR-Server (rtl_tcp)", b, { icon: "sdr" });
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
    return card("Access-Point-Einstellungen", b, { icon: "wifi" });
  }
  b += sw("apEnabled", "Eigenes WLAN (Access Point)", "Ohne AP: Dienste nur über USB/Ethernet", s.apEnabled);
  if (s.apEnabled) {
    b += `<label class="field"><span>WLAN-Schnittstelle (oder unter „Anschlüsse“ zuordnen)</span><select class="in" data-set="wifiIface">
      ${["auto", ...wifi].map(w => `<option value="${esc(w)}" ${w === s.wifiIface ? "selected" : ""}>${w === "auto" ? "Automatisch" : esc(w)}</option>`).join("")}
      ${s.wifiIface !== "auto" && !wifi.includes(s.wifiIface) ? `<option selected>${esc(s.wifiIface)}</option>` : ""}</select></label>`;
    b += field("ssid", "Netzwerkname (SSID)", s.ssid, "text", 'maxlength="32"');
    b += field("passphrase", "WLAN-Passwort (min. 8 Zeichen)", s.passphrase, "text", 'minlength="8" maxlength="63"');
    b += field("country", "Land (Funkregeln)", s.country, "text", 'maxlength="2"');
    b += sw("band5GHz", "5 GHz verwenden", "Schneller, aber nicht jedes Gerät unterstützt es", s.band5GHz);
    b += sw("nat", "Internet teilen (NAT)", "Uplink: Ethernet, WLAN-Client oder LTE-Stick", s.nat);
    b += sw("ipv6", "IPv6 im WLAN", "Eigenes IPv6-Netz mit Router Advertisements und NAT66", s.ipv6);
    if ("apSecurity" in s) {
      b += `<label class="field"><span>Verschlüsselung</span><select class="in" data-set="apSecurity">
        ${[["wpa2", "WPA2 (alle Geräte)"], ["mixed", "WPA2 + WPA3 (empfohlen, falls der Stick WPA3 kann)"], ["wpa3", "Nur WPA3 (modern, alte Geräte draussen)"]]
          .map(([v, l]) => `<option value="${v}" ${v === s.apSecurity ? "selected" : ""}>${l}</option>`).join("")}</select></label>`;
      b += sw("apHidden", "WLAN-Name verstecken", "Geräte müssen den Namen kennen (QR-Code geht weiter)", s.apHidden);
      b += field("txPower", "Sendeleistung in dBm (0 = automatisch, weniger = reicht nur bis zur Zimmertür)", s.txPower, "number", 'min="0" max="30"');
    }
  }
  if ("rescueAp" in s) b += sw("rescueAp", "Notfall-WLAN", "Ist das fremde WLAN 3 Minuten nicht erreichbar und läuft kein eigenes WLAN, öffnet der WLAN-Stick das eigene WLAN – so bleibt PocketAP immer erreichbar", s.rescueAp);
  return card("Access-Point-Einstellungen", b, { icon: "wifi" });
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
  return card("Dienste", b, { icon: "server" });
}

// ------------------------------------------------------------------ ports: graphical role editor
const ROLES = {
  wan: { t: "Internet holen", d: "Internet kommt hier rein", icon: "globe", c: "#f28e2b", side: "up" },
  sta: { t: "Mit WLAN verbinden", d: "Internet aus einem fremden WLAN", icon: "wifi", c: "#edc948", side: "up", wifi: true, feat: "sta" },
  ap: { t: "Eigenes WLAN", d: "Handys und Laptops verbinden sich", icon: "wifi", c: "#4e79a7", side: "dev", wifi: true, ap: true },
  lan: { t: "Eigenes Netz", d: "Geräte bekommen Adresse + Internet", icon: "switch", c: "#59a14f", side: "dev" },
  services: { t: "Nur Dienste", d: "Web, Dateien, Mesh – ohne DHCP", icon: "server", c: "#76b7b2", side: "dev" },
  off: { t: "Aus", d: "PocketAP lässt ihn in Ruhe", icon: "x", c: "#6b7685", side: "off" },
  auto: { t: "Automatisch", d: "PocketAP entscheidet", icon: "radar", c: "#6b7685", side: "off" },
};
const portIcon = p => p.phone ? "phone" : p.wireless || p.kind === "WIFI" ? "wifi" : p.kind === "USB" ? "usb" : p.kind === "MOBILE" ? "cell" : p.kind === "VPN" ? "key" : "ethernet";
const eff = p => S.roleDraft[p.name] || { role: p.role, ip: p.roleIp || "", ssid: p.ssid || "", psk: p.psk || "", mac: p.cloneMac || "" };
// role object as stored on the device (MAC only for uplinks and only when set)
const roleObj = e => { const m = ["wan", "sta"].includes(e.role) && e.mac ? { mac: e.mac } : {};
  return e.role === "lan" ? { role: "lan", ip: (e.ip || "").trim() } : e.role === "sta" ? { role: "sta", ssid: e.ssid, psk: e.psk, ...m } : { role: e.role, ...m }; };
const roleOk = (p, r) => r === "auto" || (!ROLES[r]?.wifi || isWifi(p)) && (ROLES[r]?.wifi || !isWifi(p) || ["services", "off"].includes(r)) &&
  (!ROLES[r]?.ap || p.apCapable !== false) && (!ROLES[r]?.feat || feat(ROLES[r].feat));
const plabel = p => isGadget(p) ? "USB-Direkt (Micro-USB zum PC)" : isWifi(p) ? (p.bus === "usb" ? "WLAN-Stick" : "WLAN") : p.label;
const roleName = (p, r) => r === "lan" && isGadget(p) ? "PC-Netz" : ROLES[r]?.t || r;
const linked = p => p.up && (p.wireless ? !!(p.link || eff(p).role === "ap" && S.status?.ap?.iface === p.name) : p.carrier !== false);

/** What is wrong with the pending roles, in plain words: [{port, msg}] (the server checks the same). */
function roleProblems() {
  const ports = allPorts(), out = [];
  const ip4 = t => { const m = /^(\d+)\.(\d+)\.(\d+)\.(\d+)\/(\d+)$/.exec((t || "").trim()); if (!m) return null;
    const b = m.slice(1, 5).map(Number); if (b.some(x => x > 255)) return null;
    const pre = +m[5], n = ((b[0] << 24) >>> 0) + (b[1] << 16) + (b[2] << 8) + b[3], mask = pre ? (~0 << (32 - pre)) >>> 0 : 0;
    return { net: (n & mask) >>> 0, mask, pre, b }; };
  const priv = b => b[0] === 10 || b[0] === 172 && b[1] >= 16 && b[1] < 32 || b[0] === 192 && b[1] === 168;
  const overlap = (a, b) => { const m = (a.mask & b.mask) >>> 0; return ((a.net & m) >>> 0) === ((b.net & m) >>> 0); };
  const nets = [];
  const apNet = ip4(`${S.settings?.apIp || "192.168.49.1"}/${S.settings?.apPrefix || 24}`);
  if (apNet) nets.push(["dem eigenen WLAN", apNet]);
  const aps = ports.filter(p => eff(p).role === "ap");
  if (aps.length > 1) out.push({ port: aps[1].name, msg: `Nur ein eigenes WLAN möglich (${aps.map(p => p.name).join(", ")})` });
  // ports being changed are checked last, so a clash is reported at the port the user just edited
  for (const p of [...ports].sort((a, b) => !!S.roleDraft[a.name] - !!S.roleDraft[b.name])) {
    const e = eff(p);
    if (["wan", "sta"].includes(e.role) && e.mac && e.mac !== "random" && !/^[0-9a-f][02468ace](:[0-9a-f]{2}){5}$/.test(e.mac))
      out.push({ port: p.name, msg: `${p.name}: MAC-Adresse im Format aa:bb:cc:dd:ee:ff angeben (keine Gruppenadresse)` });
    if (e.role === "sta") {
      if (!e.ssid?.trim()) out.push({ port: p.name, msg: `${p.name}: WLAN-Name fehlt – mit welchem WLAN soll er sich verbinden?` });
      else if (e.psk && (e.psk.length < 8 || e.psk.length > 63)) out.push({ port: p.name, msg: `${p.name}: WLAN-Passwort braucht 8–63 Zeichen (oder leer für offenes WLAN)` });
    }
    if (e.role === "lan") {
      const n = ip4(e.ip);
      if (!n || n.pre < 16 || n.pre > 30) { out.push({ port: p.name, msg: `${p.name}: Netz im Format 10.10.0.1/24 angeben (/16 bis /30)` }); continue; }
      if (!priv(n.b)) { out.push({ port: p.name, msg: `${p.name}: nur private Netze (10.x, 172.16–31.x, 192.168.x)` }); continue; }
      const clash = nets.find(([, o]) => overlap(n, o));
      if (clash) out.push({ port: p.name, msg: `${p.name}: Netz überschneidet sich mit ${clash[0]}` });
      nets.push([p.name, n]);
    }
  }
  return out;
}

// all ports incl. those with a saved role that are not plugged in right now (USB stick, adapter)
function allPorts() {
  const ports = S.ifaces?.ports || [];
  const gone = Object.entries(S.settings?.ifaceRoles || {}).filter(([n]) => !ports.some(p => p.name === n))
    .map(([n, r]) => ({ name: n, missing: true, up: false, wireless: ["ap", "sta"].includes(r.role), kind: ["ap", "sta"].includes(r.role) ? "WIFI" : "ETHERNET",
      label: "nicht eingesteckt", role: r.role, roleIp: r.ip || "", ssid: r.ssid || "", psk: r.psk || "", cloneMac: r.mac || "" }));
  return [...ports, ...gone];
}

function portState(p) {
  const e = eff(p), st = S.status;
  if (p.missing) return [false, "nicht eingesteckt"];
  if (e.role === "ap") {
    if (st?.ap?.iface === p.name) { const n = st.ap?.clientList?.length ?? st.ap?.clients?.length ?? 0; return [true, `„${st.ap.ssid}“ · ${n} Gerät${n === 1 ? "" : "e"}`]; }
    return [false, p.up ? "WLAN startet nicht" : "WLAN-Stick nicht bereit"];
  }
  const w = st?.wifi;
  if (e.role === "sta" && w && w.iface === p.name && !S.roleDraft[p.name] && ["stuck", "none"].includes(w.state)) return [false, w.text];
  if (e.role === "sta") return p.link ? [true, `mit „${p.link.ssid}“ verbunden`] : [false, !S.roleDraft[p.name] && p.staError === "password" ? "Passwort falsch" : e.ssid ? `sucht „${e.ssid}“` : "WLAN wählen"];
  if (!p.up) return [false, "aus"];
  if (p.carrier === false && !p.wireless) return [false, "kein Kabel"];
  if (isGadget(p) && e.role === "lan") return [true, "PC verbunden"];
  return [true, ["verbunden", p.speed ? `${p.speed} Mbit/s` : ""].filter(Boolean).join(" · ")];
}

function portTile(p) {
  const e = eff(p), r = ROLES[e.role] || ROLES.auto, [on, txt] = portState(p);
  const ip = e.role === "lan" ? e.ip : (p.ips || [])[0] || "";
  const own = new Set(S.dev?.self?.ips || []), devs = (S.dev?.hosts || []).filter(h => h.iface === p.name && !own.has(h.ip)).length;
  const bad = S.roleDraft[p.name] && roleProblems().some(x => x.port === p.name);
  return `<button class="pt ${S.portSel === p.name ? "sel" : ""} ${S.roleDraft[p.name] ? "draft" : ""} ${bad ? "bad" : ""}" data-port="${esc(p.name)}" style="--c:${r.c}">
    <span class="pico">${svg(isGadget(p) ? "usb" : portIcon(p))}</span>
    <span class="grow"><b>${esc(p.name)} · ${esc(roleName(p, e.role))}</b><span class="d">${esc([plabel(p), p.bus === "usb" && !isWifi(p) && !isGadget(p) ? "USB" : ""].filter(Boolean).join(" · "))}</span>
      <span class="st ${on ? "on" : ""} ${txt === "Passwort falsch" ? "badtxt" : ""}"><i></i>${esc(txt)}${devs && e.role !== "ap" ? ` · ${devs} Gerät${devs === 1 ? "" : "e"}` : ""}</span></span>
    <span class="mono dim small">${esc(ip)}</span></button>`;
}

function ports() {
  const d = S.ifaces;
  if (!d) return card("", `<div class="dim">Lade …</div>`);
  if (!d.roles || !d.ports) return androidPorts(d);
  const list = allPorts(), side = p => (ROLES[eff(p).role] || ROLES.auto).side;
  const up = list.filter(p => side(p) === "up"), dev = list.filter(p => side(p) === "dev"), rest = list.filter(p => side(p) === "off");
  const sel = S.portSel && list.find(p => p.name === S.portSel);  // also not plugged-in ports
  const st = S.status, running = st?.state === "RUNNING";
  const empty = t => `<div class="pt empty"><span class="dim">${t}</span></div>`;
  const tether = S.settings?.mode === "tether";
  let h = (feat("travel") ? netBanner() : "") + (tether ? "" : sitesCard() + setupBanner(true)) + modeCard(d);
  if (!tether && S.status?.phones?.length) h += card("Handy als Internetquelle", S.status.phones.map(f => kv(esc(f.name), phoneText(f))).join("") + sourceOrder(S.settings), { icon: "phone" });
  for (const u of d.usbProblems || []) h += `<section class="card banner warnbox"><div class="row">${svg(u.kind === "power" ? "bolt" : "usb")}<div class="grow"><b>${esc(u.title)}</b>
    <div class="dim">${esc(u.text)}</div></div></div></section>`;
  const D = S.dev, scanning = S.netBusy || D?.progress >= 0;
  const own = new Set(D?.self?.ips || []), found = (D?.hosts || []).filter(x => !own.has(x.ip)).length;
  h += `<section class="card flowcard"><div class="row searchrow">${svg("radar", `sm ${scanning ? "spin" : ""}`)}<span class="grow dim small">${scanning
      ? `Suche nach Anschlüssen und Geräten …${D?.progress > 0 ? ` ${D.progress} %` : ""}`
      : `${list.length} Anschlüsse${feat("devmap") && D ? ` · ${found} Geräte${D.scanned ? ` · gesucht ${new Date(D.scanned * 1000).toLocaleTimeString("de-CH", { hour: "2-digit", minute: "2-digit" })}` : ""}` : ""}`}</span>
    <button class="btn text" data-act="reloadPorts" ${scanning ? "disabled" : ""}>Neu suchen</button></div>
    <div class="flow">
    <div class="col"><div class="colh">${svg("globe", "sm")} Internet kommt von</div>${up.map(portTile).join("") || empty("Kein Internet – Offline-Betrieb")}</div>
    <div class="hubx ${running ? "on" : ""}"><img src="icon.svg" alt=""><b>PocketAP</b><span class="dim small">${running ? up.length ? "leitet weiter" : "offline" : esc(STATE[st?.state]?.[0] || "")}</span></div>
    <div class="col"><div class="colh">${svg("laptop", "sm")} Geräte hängen an</div>${dev.map(portTile).join("") || empty("Noch kein Netz für Geräte")}</div></div>
    ${rest.length ? `<div class="col restcol"><div class="colh">Nicht zugeordnet</div><div class="restgrid">${rest.map(portTile).join("")}</div></div>` : ""}
    ${sel && !tether ? portSheet(sel) : `<div class="dim small sheethint">Anschluss antippen, um festzulegen, wofür er dient.</div>`}
    <details class="tech usbs"><summary>Angeschlossene USB-Geräte (${(d.usb || []).length})</summary>
      ${(d.usb || []).map(u => `<div class="row">${svg("usb", "sm")}<span class="grow">${esc(u.name || "Unbekannt")}</span><span class="dim mono">${esc(u.ids)}</span></div>`).join("") || `<div class="dim">Keine</div>`}
      <div class="dim small">Ein Gerät steht hier, aber nicht oben? Dann fehlt der Treiber oder die Firmware. Fehlt es auch hier, bekommt es keinen Strom oder ist nicht eingesteckt.</div></details></section>`;
  const n = Object.keys(S.roleDraft).length;
  const probs = n ? roleProblems() : [];
  if (n) h += `<div class="savebar ${probs.length ? "bad" : ""}"><div class="grow"><b>${n} Änderung${n > 1 ? "en" : ""}</b>
      <div class="${probs.length ? "badtxt" : "dim"}">${probs.length ? esc(probs[0].msg) : "Übernehmen startet PocketAP neu"}</div></div>
    <button class="btn text" data-act="dropRoles">Verwerfen</button>
    <button class="btn" data-act="saveRoles" ${probs.length || S.saving ? "disabled" : ""}>${svg("check", "sm")} ${S.saving ? "Wird übernommen …" : "Übernehmen"}</button></div>`;
  return h;
}

const PHONE_CLS = { online: "good", standby: "good", connected: "warn", connecting: "warn" };
const phoneText = f => `<span class="${PHONE_CLS[f.state] || "warn"}">${esc(f.text)}</span>${f.state === "tools" ? ` <a href="https://github.com/Krypt0pr0xy/PocketAP/raw/apk/PocketAP-iPhone-armhf.deb" target="_blank" rel="noopener">iPhone-Paket (BeagleBone)</a>` : ""}`;
const ethPort = d => (d.ports || []).find(p => p.kind === "ETHERNET" && !p.phone && p.bus !== "usb")?.name;
const SOURCES = { cable: "Kabel", phone: "Handy", wifi: "WLAN" };
/** Which internet source comes first when there are several. */
function sourceOrder(s) {
  if (!has("uplinkOrder")) return "";
  const all = [["cable", "phone", "wifi"], ["phone", "cable", "wifi"], ["phone", "wifi", "cable"], ["wifi", "phone", "cable"], ["wifi", "cable", "phone"], ["cable", "wifi", "phone"]];
  return `<label class="field"><span>Reihenfolge der Internetquellen (fällt eine aus, übernimmt die nächste)</span><select class="in" data-order>
    ${all.map(o => `<option value="${o.join()}" ${o.join() === s.uplinkOrder.join() ? "selected" : ""}>${o.map(x => SOURCES[x]).join(" → ")}</option>`).join("")}</select></label>`;
}

/** Operating mode: ports as assigned, or WLAN -> USB (board on the USB cable of a laptop). */
function modeCard(d) {
  const s = S.settings;
  if (!has("mode") || !s) return "";
  const on = s.mode === "tether", opt = (m, i, t, x) => `<button class="opt ${s.mode === m ? "on" : ""}" data-act="setMode" data-mode2="${m}" style="--c:${m === "tether" ? "#59a14f" : "#4e79a7"}">${svg(i, "sm")}<span>${t}<small>${x}</small></span></button>`;
  let b = `<div class="opts">${opt("normal", "ports", "Normal", "Jeder Anschluss mit seiner Rolle")}${opt("tether", "usb", "WLAN → USB", "Stick oder Handy holt Internet für den PC")}</div>`;
  if (on) {
    const p = (d.ports || []).find(x => x.role === "sta"), nets = p ? S.wifiNets[p.name] : undefined, w = S.status?.wifi;
    for (const f of S.status?.phones || []) b += kv(f.kind === "iphone" ? "iPhone" : "Handy", phoneText(f));
    if (w) b += kv("WLAN-Stick", `<span class="${WIFI_CLS[w.state] || ""}" id="stickState">${esc(w.text)}</span>`);
    b += `<div class="colh">Bekannte WLANs (oben = Vorrang)</div>${s.knownWifis.map((k, i) => `<div class="row"><span class="grow">${i + 1}. ${esc(k.ssid)} ${k.psk ? svg("lock", "sm") : `<span class="dim small">offen</span>`}</span>
      ${i ? `<button class="icon" data-act="tetherUse" data-i="${i}" title="Nach oben und verbinden">${svg("wifi", "sm")}</button>` : ""}
      <button class="icon" data-act="tetherDel" data-i="${i}" title="Löschen">${svg("del", "sm")}</button></div>`).join("") || `<div class="dim small">Noch keine – WLAN suchen und auswählen.</div>`}`;
    if (p) b += `<button class="btn outline" data-act="wifiScan" data-name="${esc(p.name)}">${svg("radar", "sm")} ${nets === null ? "Suche …" : "WLANs suchen"}</button>
      ${nets?.length ? `<div class="wlist">${nets.map(n => `<button class="witem" data-act="tetherPick" data-ssid="${esc(n.ssid)}">${bars(n.signal)}<span class="grow">${esc(n.ssid)}</span>${n.secure ? svg("lock", "sm") : ""}</button>`).join("")}</div>` : ""}`;
    b += `<form id="tetherWifi" class="grid2"><label class="field"><span>WLAN-Name</span><input class="in" name="ssid" maxlength="32" autocomplete="off" required value="${esc(S.tetherSsid || "")}"></label>
      <label class="field"><span>Passwort (leer = offen)</span><input class="in" type="password" name="psk" maxlength="63" autocomplete="new-password"></label>
      <button class="btn">Verbinden</button></form>
      ${ethPort(d) ? `<label class="row sw"><div class="grow"><div>LAN-Buchse gibt auch Internet weiter</div><div class="dim">Ein Gerät oder Switch an ${esc(ethPort(d))} bekommt Adresse und Internet. Nur einschalten, wenn dort kein fremdes Netz (Router, Firmennetz) angeschlossen ist.</div></div>
        <span class="switch"><input type="checkbox" data-tetheth="${esc(ethPort(d))}" ${s.ifaceRoles?.[ethPort(d)]?.role === "lan" ? "checked" : ""}><span></span></span></label>` : ""}
      ${sourceOrder(s)}
      ${sw("lowPower", "Strom sparen", "Für Strom nur vom Laptop: 2,4 GHz, wenig Sendeleistung, langsamer Prozessortakt, LAN-Buchse ohne Kabel aus. Mit eigenem Netzteil ausschalten.", s.lowPower)}`;
  }
  return card("Betriebsart", b, { icon: "usb" });
}

/** "What is this port for?" – big choice buttons, the fields of the role and the technical details. */
function portSheet(p) {
  const e = eff(p);
  const main = isWifi(p) ? ["ap", "sta", "off", "auto"] : ["wan", "lan", "off", "auto"];
  const opts = [...main, ...(e.role === "services" ? ["services"] : [])].filter(r => roleOk(p, r));
  let b = `<div class="sheet" id="sheet"><div class="row"><div class="grow"><div class="big2">${esc(p.name)} – wofür?</div>
      <div class="dim small">${esc([plabel(p), p.driver, portState(p)[1]].filter(Boolean).join(" · "))}</div></div>
      <button class="icon" data-act="unselPort" title="Schließen">${svg("x")}</button></div>
    <div class="opts">${opts.map(r => `<button class="opt ${r === e.role ? "on" : ""}" data-setrole="${esc(p.name)}:${r}" style="--c:${ROLES[r].c}">${svg(ROLES[r].icon, "sm")}
      <span>${esc(roleName(p, r))}<small>${esc(r === "lan" && isGadget(p) ? "PC bekommt Adresse + Internet" : ROLES[r].d)}</small></span></button>`).join("")}</div>`;
  if (isWifi(p) && p.apCapable === false) b += `<div class="dim small">Dieser Stick kann kein eigenes WLAN aufspannen.</div>`;
  if (e.role === "lan") b += `<label class="field inline"><span>Netz (Adresse von PocketAP)</span><input class="in mono" data-rolefield="${esc(p.name)}:ip" value="${esc(e.ip)}"></label>`;
  if (e.role === "ap") b += `<div class="row"><div class="grow dim">WLAN „${esc(S.settings?.ssid || "")}“ – Name und Passwort unter Start</div></div>`;
  if (e.role === "sta") {
    const nets = S.wifiNets[p.name];
    if (p.staError === "password" && !S.roleDraft[p.name]) b += `<div class="badtxt">„${esc(e.ssid)}“ lehnt das Passwort ab – bitte neu eingeben und übernehmen.</div>`;
    b += `<div class="grid2"><label class="field"><span>WLAN-Name</span><input class="in" data-rolefield="${esc(p.name)}:ssid" value="${esc(e.ssid)}" maxlength="32" autocomplete="off"></label>
      <label class="field"><span>Passwort (leer = offen)</span><input class="in" type="password" data-rolefield="${esc(p.name)}:psk" value="${esc(e.psk)}" maxlength="63" autocomplete="new-password"></label></div>
      <button class="btn outline" data-act="wifiScan" data-name="${esc(p.name)}">${svg("radar", "sm")} ${nets === null ? "Suche …" : "WLANs suchen"}</button>
      ${nets?.length ? `<div class="wlist">${nets.map(n => `<button class="witem ${n.ssid === e.ssid ? "on" : ""}" data-pickssid="${esc(n.ssid)}" data-name="${esc(p.name)}">
        ${bars(n.signal)}<span class="grow">${esc(n.ssid)}</span>${n.secure ? svg("lock", "sm") : ""}<span class="dim">${n.freq > 4000 ? "5 GHz" : "2,4 GHz"}</span></button>`).join("")}</div>` : ""}`;
  }
  if (["wan", "sta"].includes(e.role) && feat("travel")) {
    const cl = (S.status?.ap?.clientList || []).filter(c => c.mac);
    const mode = !e.mac ? "" : e.mac === "random" ? "random" : "own";
    b += `<label class="field"><span>MAC-Adresse am Uplink</span><select class="in" data-rolefield="${esc(p.name)}:macmode">
        <option value="" ${mode === "" ? "selected" : ""}>Original (${esc(p.mac || "–")})</option>
        <option value="random" ${mode === "random" ? "selected" : ""}>Zufällig, fest pro WLAN (Privatsphäre)</option>
        <option value="own" ${mode === "own" ? "selected" : ""}>Eigene / von einem Gerät übernehmen</option></select></label>
      ${mode === "own" ? `<input class="in mono" data-rolefield="${esc(p.name)}:mac" value="${esc(e.mac === "own" ? "" : e.mac)}" placeholder="aa:bb:cc:dd:ee:ff" maxlength="17">
        ${cl.length ? `<div class="chips">${cl.map(c => `<button class="chip" data-clonemac="${esc(c.mac.toLowerCase())}" data-name="${esc(p.name)}">${esc(c.name || c.ip || c.mac)}</button>`).join("")}</div>` : ""}
        <div class="dim small">Hotel erlaubt nur ein Gerät? MAC des Laptops übernehmen, der schon angemeldet ist.</div>` : ""}`;
  }
  const pr = roleProblems().filter(x => x.port === p.name);
  if (pr.length) b += `<div class="badtxt small">${pr.map(x => esc(x.msg)).join("<br>")}</div>`;
  b += `<details class="tech"><summary>Technische Details${roleOk(p, "services") && e.role !== "services" ? " · Nur Dienste" : ""}</summary><div class="kvs">
    ${kv("Treiber", esc(p.driver || "–"))}${kv("Anschluss", esc({ usb: "USB", pci: "PCI/PCIe", sdio: "SDIO", platform: "Eingebaut", virtual: "Virtuell" }[p.bus] || p.bus || ""))}
    ${kv("MAC", `<span class="mono">${esc(p.mac || "–")}</span>`)}${p.speed ? kv("Geschwindigkeit", `${p.speed} Mbit/s`) : ""}
    ${p.ips?.length ? kv("IPv4", `<span class="mono">${esc(p.ips.join(", "))}</span>`) : ""}${p.link ? kv("Signal", `${p.link.signal ?? "?"} dBm`) : ""}</div>
    ${roleOk(p, "services") && e.role !== "services" ? `<button class="btn outline" data-setrole="${esc(p.name)}:services">${svg("server", "sm")} Nur Dienste (Web, Dateien, Mesh – ohne DHCP)</button>` : ""}</details></div>`;
  return b;
}

const bars = dbm => { const n = dbm >= -55 ? 4 : dbm >= -65 ? 3 : dbm >= -75 ? 2 : 1;
  return `<span class="bars" title="${dbm} dBm">${[1, 2, 3, 4].map(i => `<i class="${i <= n ? "on" : ""}" style="height:${i * 3 + 2}px"></i>`).join("")}</span>`; };

function androidPorts(d) {
  const byName = new Map();
  (d.interfaces || []).filter(n => n.kind !== "OTHER").forEach(n => { if (!byName.has(n.name)) byName.set(n.name, []); byName.get(n.name).push(n); });
  return card("Schnittstellen", `<div class="dim">Auf Android legt das System die Rollen fest (ohne Root). Rollen pro Anschluss gibt es in der Linux-Version.</div>` +
    [...byName.values()].map(g => { const n = g[0];
      return `<div class="row">${svg(portIcon({ kind: n.kind }))}<div class="grow"><b>${esc(n.label)} · ${esc(n.name)}</b>${g.map(a => `<div class="dim mono">${esc(a.ip.split("%")[0])}/${a.prefix}</div>`).join("")}</div>
       <span class="pill ${n.served ? "good" : ""}">${n.served ? "Dienste aktiv" : n.up ? "aktiv" : "aus"}</span></div>`; }).join(""), { icon: "ports" }) +
    card("USB-Geräte", (d.usb || []).length ? d.usb.map(u => `<div class="small">• ${esc(u.name || "Unbekannt")} (${esc(u.ids)})</div>`).join("") : `<div class="dim">Keine angeschlossen</div>`, { icon: "usb" });
}

function assignRole(name, role) {
  const p = allPorts().find(x => x.name === name);
  if (!p) return;
  if (!roleOk(p, role)) { toast("Für diesen Anschluss nicht möglich"); return; }
  const next = { ...eff(p), role };
  if (role === "lan" && !next.ip) {
    const roles = Object.fromEntries(allPorts().map(x => [x.name, eff(x)]));
    next.ip = isGadget(p) ? "192.168.7.2/24" : freeSubnet(roles, name);
  }
  if (role === "ap") for (const o of allPorts()) if (o.name !== name && eff(o).role === "ap") S.roleDraft[o.name] = { ...eff(o), role: "auto" };
  S.roleDraft[name] = next;
  const orig = { role: p.role, ip: p.roleIp || "", ssid: p.ssid || "", psk: p.psk || "", mac: p.cloneMac || "" };
  if (JSON.stringify(orig) === JSON.stringify({ ...orig, ...next })) delete S.roleDraft[name];
  render();
}

// ------------------------------------------------------------------ setup assistant, locations
const isWifi = p => p.wireless || p.kind === "WIFI";
const isGadget = p => /^(usb|rndis)/.test(p.name) && p.bus !== "pci" && !p.phone;
const clone = x => JSON.parse(JSON.stringify(x));

function wizInit(mode) {
  const d = S.setup;
  if (!d) return;
  const cur = S.settings?.ifaceRoles || {};
  const base = mode === "edit" && Object.keys(cur).length ? cur : d.suggestion;
  S.wiz = { mode, name: mode === "new" ? "" : d.knownSite || d.site || "Zuhause", remember: true, ssid: d.ssid, passphrase: d.passphrase,
    nat: d.nat !== false, roles: clone(base || {}) };
}

function freeSubnet(roles, except) {
  const used = new Set(Object.entries(roles).filter(([n, r]) => n !== except && r.role === "lan").map(([, r]) => r.ip.split(".").slice(0, 3).join(".")));
  for (let x = 10; x < 250; x++) if (!used.has(`10.${x}.0`)) return `10.${x}.0.1/24`;
  return "10.99.0.1/24";
}

function wizSet(iface, role) {
  const R = S.wiz.roles, p = S.setup.ports.find(x => x.name === iface);
  if (role === "ap") for (const [n, r] of Object.entries(R)) if (r.role === "ap") delete R[n];
  if (role === "auto") { delete R[iface]; return; }
  if (role === "wan" && p && isWifi(p)) role = "sta";
  if (role === "lan") R[iface] = { role, ip: R[iface]?.role === "lan" ? R[iface].ip : isGadget(p) ? "192.168.7.2/24" : freeSubnet(R, iface) };
  else if (role === "sta") R[iface] = { role, ssid: R[iface]?.ssid || "", psk: R[iface]?.psk || "" };
  else R[iface] = { role };
}

const segBtn = (iface, role, label, cur) => `<button class="seg ${cur === role ? "on" : ""}" data-wizset="${esc(iface)}:${role}">${esc(label)}</button>`;

function setupView() {
  if (!feat("sites")) return card("Einrichtung", `<div class="dim">Nur in der Linux-Version.</div>`);
  const d = S.setup, w = S.wiz;
  if (!d || !w) return card("", `<div class="dim">Suche Anschlüsse …</div>`);
  const ports = d.ports, R = w.roles;
  const role = n => R[n]?.role || "auto";
  const wifi = ports.filter(isWifi), apPort = Object.keys(R).find(n => R[n].role === "ap");
  const wanPorts = Object.keys(R).filter(n => ["wan", "sta"].includes(R[n].role));
  const facts = p => [p.label, p.bus === "usb" && !isGadget(p) ? "USB-Adapter" : "", (p.ips || [])[0], p.up ? "" : "nicht verbunden"].filter(Boolean).join(" · ");
  const num = (n, t, sub) => `<div class="step"><span class="num">${n}</span><div><h2>${esc(t)}</h2>${sub ? `<div class="dim">${esc(sub)}</div>` : ""}</div></div>`;
  let h = `<section class="card wizhead"><div class="row"><div class="grow"><div class="big2">${d.setupDone ? "Standort einrichten" : "Willkommen bei PocketAP"}</div>
      <div class="dim">PocketAP hat die Anschlüsse erkannt und schlägt vor, wie sie genutzt werden. Meist reicht „Speichern und starten“.</div></div></div>
      ${d.knownSite ? `<div class="good small">Dieser Ort ist bekannt: „${esc(d.knownSite)}“ (Router ${esc(d.gateway.ip || "")})</div>` : ""}</section>`;

  // 1 location
  h += card("", num(1, "Standort", "Name für diese Umgebung, z. B. Zuhause, Büro, Kunde Müller") +
    `<label class="field"><span>Name</span><input class="in" data-wiz="name" value="${esc(w.name)}" maxlength="32" placeholder="Zuhause"></label>
     <label class="row sw"><div class="grow"><div>Automatisch wiedererkennen</div><div class="dim">${d.gateway?.mac ? `Am Router ${esc(d.gateway.ip)} (${esc(d.gateway.mac)}) – beim nächsten Mal wird dieser Standort selbst geladen`
      : "Kein Router am Uplink gefunden – erkennen geht erst mit Internet-Anschluss"}</div></div>
      <span class="switch"><input type="checkbox" data-wizsw="remember" ${w.remember ? "checked" : ""} ${d.gateway?.mac ? "" : "disabled"}><span></span></span></label>`);

  // 2 Wi-Fi access point
  let b = num(2, "Eigenes WLAN", "Das WLAN von PocketAP für Handys und Laptops");
  b += wifi.length ? `<div class="chips">${wifi.map(p => `<button class="chip ${role(p.name) === "ap" ? "on" : ""}" data-wizset="${esc(p.name)}:ap" ${p.apCapable === false ? "disabled" : ""}>${svg("wifi", "sm")} ${esc(p.name)}${p.apCapable === false ? " (kann keinen AP)" : ""}</button>`).join("")}
      <button class="chip ${apPort ? "" : "on"}" data-wizset="${esc(apPort || "")}:auto" ${apPort ? "" : "disabled"}>Kein eigenes WLAN</button></div>`
    : `<div class="warn small">Kein WLAN-Stick gefunden – der Access Point startet von selbst, sobald einer steckt.</div>`;
  if (apPort || !wifi.length) b += `<div class="grid2"><label class="field"><span>WLAN-Name</span><input class="in" data-wiz="ssid" value="${esc(w.ssid)}" maxlength="32"></label>
      <label class="field"><span>WLAN-Passwort (min. 8)</span><input class="in" data-wiz="passphrase" value="${esc(w.passphrase)}" minlength="8" maxlength="63"></label></div>`;
  h += card("", b);

  // 3 internet
  const cand = ports.filter(p => p.name !== apPort);
  b = num(3, "Internet", "Über welchen Anschluss kommt das Internet?");
  b += `<div class="chips">${cand.map(p => `<button class="chip ${wanPorts.includes(p.name) ? "on" : ""}" data-wizset="${esc(p.name)}:${wanPorts.includes(p.name) ? "auto" : "wan"}">
      ${svg(portIcon(p), "sm")} ${esc(p.name)}${isWifi(p) ? " (WLAN-Client)" : ""}${d.gateway?.iface === p.name ? ` <span class="tagok">hat Internet</span>` : p.ips?.length ? ` <span class="dim">${esc(p.ips[0])}</span>` : ""}</button>`).join("")}
    <button class="chip ${wanPorts.length ? "" : "on"}" data-wizclearwan>Kein Internet (offline)</button></div>`;
  for (const n of wanPorts.filter(n => R[n].role === "sta")) {
    const nets = S.wifiNets[n];
    b += `<div class="stabox"><div class="dim">${esc(n)} verbindet sich mit diesem WLAN:</div>
      <div class="grid2"><label class="field"><span>WLAN-Name</span><input class="in" data-wizsta="${esc(n)}:ssid" value="${esc(R[n].ssid)}" maxlength="32"></label>
      <label class="field"><span>Passwort</span><input class="in" type="password" data-wizsta="${esc(n)}:psk" value="${esc(R[n].psk)}" maxlength="63" autocomplete="new-password"></label></div>
      <button class="btn outline" data-act="wifiScan" data-name="${esc(n)}">${svg("radar", "sm")} ${nets === null ? "Suche …" : "WLANs suchen"}</button>
      ${nets?.length ? `<div class="wlist">${nets.map(x => `<button class="witem ${x.ssid === R[n].ssid ? "on" : ""}" data-wizssid="${esc(x.ssid)}" data-name="${esc(n)}">${bars(x.signal)}<span class="grow">${esc(x.ssid)}</span>${x.secure ? svg("lock", "sm") : ""}</button>`).join("")}</div>` : ""}</div>`;
  }
  b += `<label class="row sw"><div class="grow"><div>Internet an alle Netze weitergeben (NAT)</div><div class="dim">WLAN, USB-Direkt und Subnetze kommen ins Internet</div></div>
    <span class="switch"><input type="checkbox" data-wizsw="nat" ${w.nat ? "checked" : ""}><span></span></span></label>`;
  h += card("", b);

  // 4 further ports
  const rest = ports.filter(p => p.name !== apPort && !wanPorts.includes(p.name));
  b = num(4, "Weitere Anschlüsse", "USB-Direkt zum PC und zusätzliche Netzwerkkarten");
  b += rest.length ? rest.map(p => {
    const r = role(p.name);
    return `<div class="prow"><div class="row">${svg(isGadget(p) ? "usb" : portIcon(p))}<div class="grow"><b>${esc(p.name)}</b> ${isGadget(p) ? `<span class="pill">USB-Direkt (Micro-USB zum PC)</span>` : ""}
        <div class="dim">${esc(facts(p))}</div></div></div>
      <div class="segs">${isWifi(p) ? "" : segBtn(p.name, "lan", isGadget(p) ? "PC-Netz + Internet" : "Eigenes Subnetz", r)}${isWifi(p) ? "" : segBtn(p.name, "wan", "Internet", r)}
        ${segBtn(p.name, "services", "Nur Dienste", r)}${segBtn(p.name, "off", "Aus", r)}${segBtn(p.name, "auto", "Auto", r)}</div>
      ${r === "lan" ? `<label class="field inline"><span>Netz (Adresse von PocketAP)</span><input class="in mono" data-wizip="${esc(p.name)}" value="${esc(R[p.name].ip)}"></label>` : ""}
      ${d.reasons?.[p.name] && JSON.stringify(R[p.name]) === JSON.stringify(d.suggestion[p.name]) ? `<div class="dim">Vorschlag: ${esc(d.reasons[p.name])}</div>` : ""}</div>`;
  }).join("") : `<div class="dim">Keine weiteren Anschlüsse. Steckst du später eine Netzwerkkarte ein, fragt PocketAP hier nach.</div>`;
  h += card("", b);

  // 5 summary
  const line = (icon, t, sub) => `<div class="sumline">${svg(icon, "sm")}<span class="grow">${t}</span><span class="dim mono">${esc(sub || "")}</span></div>`;
  let sum = wanPorts.length ? wanPorts.map(n => line("globe", `Internet über <b>${esc(n)}</b>${R[n].role === "sta" ? ` (WLAN „${esc(R[n].ssid || "?")}“)` : ""}`)).join("") : line("unlink", "Kein Internet – Offline-Betrieb");
  if (apPort) sum += line("wifi", `WLAN „<b>${esc(w.ssid)}</b>“ auf ${esc(apPort)}`, S.setup.apNet);
  for (const [n, r] of Object.entries(R)) if (r.role === "lan") sum += line(isGadget(ports.find(p => p.name === n) || { name: n }) ? "usb" : "switch", `<b>${esc(n)}</b>: eigenes Netz mit DHCP${w.nat && wanPorts.length ? " und Internet" : ""}`, r.ip);
  for (const [n, r] of Object.entries(R)) if (r.role === "services") sum += line("server", `<b>${esc(n)}</b>: nur Dienste (Web, SMB, Mesh)`);
  h += card("", num(5, "Zusammenfassung") + `<div class="sum">${sum}</div>`);
  h += `<div class="savebar static"><div class="grow"><b>${esc(w.name || "Neuer Standort")}</b><div class="dim">Speichern startet PocketAP mit diesen Einstellungen</div></div>
    ${d.setupDone ? `<button class="btn text" data-act="wizCancel">Abbrechen</button>` : ""}<button class="btn" data-act="wizSave">${svg("check", "sm")} Speichern und starten</button></div>`;
  return h;
}

function sitesCard() {
  if (!feat("sites")) return "";
  const s = S.settings || {}, sites = s.sites || [];
  return `<section class="card span2 sites"><div class="row wrap">${svg("home")}<b>Standort</b>
    ${sites.map(x => `<button class="chip ${x.name === s.site ? "on" : ""}" data-site="${esc(x.name)}" title="${x.gatewayMac ? "Wird am Router erkannt" : ""}">${esc(x.name)}${x.gatewayMac ? " " + svg("radar", "xs") : ""}</button>`).join("")}
    ${sites.length ? "" : `<span class="dim">noch keiner gespeichert</span>`}<div class="grow"></div>
    <button class="btn outline" data-act="wizOpen" data-wizmode="edit">${svg("gear", "sm")} Assistent</button>
    <button class="btn text" data-act="wizOpen" data-wizmode="new">+ Neuer Standort</button></div></section>`;
}

/** Overview/ports: first start not finished, or a network card without a role was plugged in. */
function setupBanner(portsTab) {
  if (!isAdmin() || !feat("sites") || !S.settings) return "";
  if (!S.settings.setupDone) return portsTab ? "" : `<section class="card banner"><div class="row">${svg("gear")}<div class="grow"><b>PocketAP einrichten</b>
      <div class="dim">Gerade läuft der automatische Vorschlag. Im Assistenten siehst und änderst du ihn und speicherst den Standort.</div></div>
      <button class="btn" data-act="wizOpen" data-wizmode="suggest">Assistent öffnen</button></div></section>`;
  const fresh = (S.ifaces?.ports || []).filter(p => p.role === "auto" && !isWifi(p) && ["ETHERNET", "USB"].includes(p.kind) && !(S.dismissed || []).includes(p.name));
  return fresh.map(p => `<section class="card banner"><div class="row wrap">${svg(isGadget(p) ? "usb" : "ethernet")}<div class="grow"><b>Neuer Anschluss: ${esc(p.name)}</b>
      <div class="dim">${esc([p.label, p.driver, p.bus === "usb" ? "USB" : ""].filter(Boolean).join(" · "))} – wofür soll er dienen?</div></div>
      <button class="btn" data-quick="${esc(p.name)}:lan">${isGadget(p) ? "PC-Netz + Internet" : "Eigenes Subnetz"}</button>
      <button class="btn outline" data-quick="${esc(p.name)}:wan">Internet</button>
      <button class="btn text" data-quick="${esc(p.name)}:off">Ignorieren</button></div></section>`).join("");
}

async function quickRole(name, role) {
  const roles = clone(S.settings.ifaceRoles || {});
  const p = (S.ifaces?.ports || []).find(x => x.name === name);
  roles[name] = role === "lan" ? { role, ip: p && isGadget(p) ? "192.168.7.2/24" : freeSubnet(roles, name) } : { role };
  try {
    const r = await api("POST", "/api/settings", { ifaceRoles: roles });
    if (!r.changed.includes("ifaceRoles")) toast("Nicht möglich (Netz überschneidet sich?)");
    else {
      S.settings = r.settings; toast(`${name}: übernommen`);
      if (S.settings.site) {  // keep the saved location up to date
        const sites = (S.settings.sites || []).map(x => x.name === S.settings.site ? { ...x, roles } : x);
        S.settings = (await api("POST", "/api/settings", { sites })).settings;
      }
      S.ifaces = await api("GET", "/api/interfaces");
    }
  } catch (e) { toast(e.message); }
  render();
}

async function wizSave() {
  const w = S.wiz;
  if (!w.name.trim()) { toast("Bitte einen Namen für den Standort"); return; }
  if (Object.values(w.roles).some(r => r.role === "sta" && !r.ssid)) { toast("WLAN-Name für den WLAN-Client fehlt"); return; }
  if (w.passphrase.length < 8) { toast("WLAN-Passwort: mindestens 8 Zeichen"); return; }
  try {
    const r = await api("POST", "/api/setup", { name: w.name.trim(), roles: w.roles, ssid: w.ssid, passphrase: w.passphrase, nat: w.nat, remember: w.remember });
    S.settings = r.settings; S.wiz = null; S.setup = null; S.ifaces = null;
    toast("Gespeichert – PocketAP startet"); S.tab = "overview"; history.replaceState(null, "", "#overview");
  } catch (e) { toast(e.message); }
  render(); refresh(true);
}

// ------------------------------------------------------------------ network map
const hostKey = h => h.ip || h.mac;
const PORT_NAMES = { 21: "FTP", 22: "SSH", 23: "Telnet", 53: "DNS", 80: "HTTP", 139: "NetBIOS", 443: "HTTPS", 445: "SMB", 548: "AFP",
  554: "RTSP", 631: "IPP", 1234: "rtl_tcp", 1883: "MQTT", 3389: "RDP", 4242: "Reticulum", 5000: "UPnP/DSM", 5001: "DSM", 5353: "mDNS",
  7000: "AirPlay", 8008: "Cast", 8009: "Cast", 8080: "HTTP-Alt", 8123: "Home Assistant", 8443: "HTTPS-Alt", 9100: "Drucker",
  32400: "Plex", 62078: "iPhone-Sync" };
const WEB = { 80: "http", 8080: "http", 8123: "http", 5000: "http", 443: "https", 8443: "https", 5001: "https", 32400: "http" };

/** Devices for the map: Linux has /api/devices, Android only the ping/TCP scan and the AP clients. */
function devData() {
  if (feat("devmap")) return S.dev;
  const st = S.status;
  if (!st) return null;
  const eps = (st.endpoints || []).filter(e => !e.v6);
  const nets = eps.map(e => ({ iface: e.name, kind: e.kind === "AP" ? "ap" : "services", label: e.kind === "AP" ? (st.ap?.ssid || "WLAN") : e.name,
    ip: e.ip, prefix: e.prefix, cidr: `${e.ip}/${e.prefix}`, up: true }));
  const hosts = (S.scan?.hosts || []).map(x => ({ ip: x.ip, mac: x.mac || "", hostname: x.hostname || "", openPorts: x.openPorts || [],
    iface: nets[0]?.iface, foundBy: ["Ping/TCP"], latencyMs: x.latencyMs }));
  return { nets, hosts, progress: S.scan?.progress ?? -1, self: { name: "PocketAP" } };
}

function mapModel(D) {
  const nodes = [], links = [], st = S.status || {};
  const idx = new Map(D.nets.map((n, i) => [n.iface, i]));
  const cnt = new Map(); for (const h of D.hosts) cnt.set(h.iface, (cnt.get(h.iface) || 0) + 1);
  nodes.push({ id: "self", kind: "self", label: D.self?.name || "PocketAP", sub: (D.self?.name || "PocketAP") === "PocketAP" ? "" : "PocketAP", icon: "pocket", r: 22, fixed: true, charge: 700, color: "var(--accent)" });
  D.nets.forEach((n, i) => {
    const icon = n.kind === "ap" || n.kind === "sta" ? "wifi" : n.kind === "lan" ? "switch" : n.iface.startsWith("usb") ? "usb" : "ethernet";
    nodes.push({ id: "net:" + n.iface, kind: "net", label: n.kind === "ap" ? `WLAN ${n.label}` : `${n.iface} · ${n.label}`, sub: n.cidr,
      icon, r: 15, color: groupColor(i), parent: "self", charge: 500, dim: !n.up });
    links.push({ s: "self", t: "net:" + n.iface, w: 4, dist: 110 + Math.min(160, 8 * (cnt.get(n.iface) || 0)), strength: .8, kind: "trunk", color: groupColor(i) });
  });
  const gw = D.hosts.find(h => h.gateway);
  for (const h of D.hosts) {
    const k = hostKey(h);
    if (!k) continue;
    const gi = idx.get(h.iface) ?? -1, type = guessType(h);
    const traffic = Math.log2(1 + (h.dns || 0) / 4) + (h.wifi?.rx != null ? Math.log10(1 + ((h.wifi.rx || 0) + (h.wifi.tx || 0)) / 1e6) : 0);
    const w = 1.2 + Math.min(5, traffic);
    nodes.push({ id: "dev:" + k, kind: h.gateway ? "router" : "dev", label: devName(h), sub: h.ip || h.mac, icon: TYPES[type][1],
      r: h.gateway ? 14 : 10, color: gi >= 0 ? groupColor(gi) : "#8e9aa8", parent: gi >= 0 ? "net:" + h.iface : "self", charge: 170 });
    links.push({ s: gi >= 0 ? "net:" + h.iface : "self", t: "dev:" + k, w, dist: 60 + Math.min(70, 9 * Math.sqrt(cnt.get(h.iface) || 1)) + Math.min(30, w * 4), strength: .6, kind: "dev", color: gi >= 0 ? groupColor(gi) : "" });
  }
  if (st.upstream && st.upstream !== "offline" || gw) {
    const up = D.nets.find(n => n.kind === "wan" || n.kind === "sta");
    nodes.push({ id: "inet", kind: "inet", label: "Internet", icon: "globe", r: 17, color: "#8e9aa8", charge: 500, parent: gw ? "dev:" + hostKey(gw) : "self" });
    links.push({ s: gw ? "dev:" + hostKey(gw) : up ? "net:" + up.iface : "self", t: "inet", w: 3, dist: 90, kind: "trunk", dash: !gw });
  }
  return { nodes, links };
}

function mapView() {
  const D = devData();
  if (!D) return card("", `<div class="dim">Lade …</div>`);
  const sel = S.sel && D.hosts.find(h => "dev:" + hostKey(h) === S.sel);
  let h = `<section class="card mapcard"><div class="card-h">${svg("graph")}<h2>Netzkarte</h2>
      <span class="dim">${D.hosts.length} Geräte · ${D.nets.length} Netze</span><div class="grow"></div>
      <button class="btn ${D.progress >= 0 ? "outline" : ""}" data-act="devScan" ${D.progress >= 0 ? "disabled" : ""}>${svg("radar", "sm")} ${D.progress >= 0 ? `${D.progress} %` : "Erkennen"}</button></div>
    ${D.progress >= 0 ? `<progress max="100" value="${D.progress}"></progress>` : ""}
    <div id="mapHost" class="maphost"></div>
    <div class="legend">${D.nets.map((n, i) => `<span><i style="background:${groupColor(i)}"></i>${esc(n.kind === "ap" ? `WLAN ${n.label}` : n.iface)}</span>`).join("")}
      <span class="dim">Ziehen, Zoomen · Zeigen hebt Verbindungen hervor · Linienstärke = Verkehr</span></div></section>`;
  h += `<div class="mapside">${sel ? deviceCard(sel, D) : scanCard(D)}</div>`;
  h += `<section class="card span2"><div class="card-h">${svg("list")}<h2>Alle Geräte</h2><div class="grow"></div>
      <label class="search">${svg("search", "sm")}<input class="in" id="devSearch" placeholder="Name, IP, MAC, Hersteller" value="${esc(S.devFilter)}"></label></div>
    <div id="devlist">${deviceRows(D)}</div></section>`;
  return h;
}

function scanCard(D) {
  if (!S.scanNets) S.scanNets = new Set(D.nets.filter(n => ["ap", "lan", "services"].includes(n.kind)).map(n => n.iface));
  const nets = D.nets.map((n, i) => `<button class="chip ${S.scanNets.has(n.iface) ? "on" : ""}" data-scannet="${esc(n.iface)}" ${feat("devmap") ? "" : "disabled"}>
      <i class="dotc" style="background:${groupColor(i)}"></i>${esc(n.kind === "ap" ? `WLAN ${n.label}` : n.iface)} <span class="dim">${esc(n.cidr || "")}</span></button>`).join("");
  return card("Geräte-Erkennung", `<div class="dim">${feat("devmap") ? "Wie PocketNETScan: ARP-Scan, Namen über mDNS/Bonjour, NetBIOS, UPnP und DNS, Hersteller aus der MAC, offene Ports."
      : "Ping und TCP im Netz des Access Points."}</div>
    <div class="dim" style="margin:10px 0 4px">Netze</div><div class="chips">${nets || `<span class="dim">Kein aktives Netz – erst PocketAP starten.</span>`}</div>
    ${D.nets.some(n => (n.kind === "wan" || n.kind === "other") && S.scanNets.has(n.iface)) ? `<div class="warn small">Fremdes Netz gewählt: nur scannen, wenn du darfst.</div>` : ""}
    <button class="btn wide" data-act="devScan" ${D.progress >= 0 || !D.nets.length ? "disabled" : ""}>${svg("radar", "sm")} ${D.progress >= 0 ? `Erkenne … ${D.progress} %` : "Geräte erkennen"}</button>
    ${D.scanned ? `<div class="dim" style="margin-top:6px">Letzter Scan: ${fmtTime(D.scanned)} (${esc((D.scannedNets || []).join(", "))})</div>` : ""}
    <div class="dim" style="margin-top:6px">Tipp: Ein Gerät in der Karte oder Liste antippen für Details.</div>`, { icon: "radar" });
}

function deviceCard(h, D) {
  const t = TYPES[guessType(h)], net = D.nets.find(n => n.iface === h.iface), gi = D.nets.indexOf(net);
  const names = [["DHCP", h.dhcpName], ["mDNS", h.mdns], ["NetBIOS", h.netbios && `${h.netbios}${h.workgroup ? ` (${h.workgroup})` : ""}`],
    ["UPnP", h.upnp?.name && `${h.upnp.name}${h.upnp.model ? ` · ${h.upnp.model}` : ""}`], ["DNS", h.hostname]].filter(x => x[1]);
  const tr = (S.logs?.traffic || []).find(x => x.ip === h.ip);
  const ports = (h.openPorts || []).map(p => WEB[p] && h.ip ? `<a class="chip" href="${WEB[p]}://${h.ip}${[80, 443].includes(p) ? "" : ":" + p}/" target="_blank" rel="noopener">${p} ${esc(PORT_NAMES[p] || "")} ${svg("open", "xs")}</a>`
    : `<span class="chip">${p} ${esc(PORT_NAMES[p] || "")}</span>`).join("");
  let b = `<div class="devhead"><div class="devicon" style="--nc:${gi >= 0 ? groupColor(gi) : "#8e9aa8"}">${svg(t[1])}</div>
      <div class="grow"><div class="big2">${esc(devName(h))}</div><div class="dim">${esc(t[0])}${h.vendor ? " · " + esc(h.vendor) : ""}</div></div>
      <button class="icon" data-act="unsel" title="Schliessen">${svg("x")}</button></div>`;
  if (h.ip) b += copyRow("IP-Adresse", h.ip);
  if (h.mac) b += copyRow("MAC-Adresse" + (h.randomMac ? " (private, zufällige MAC)" : ""), h.mac);
  b += `<div class="kvs">${kv("Netz", net ? esc(`${net.kind === "ap" ? "WLAN " + net.label : net.iface} · ${net.cidr || ""}`) : "")}
    ${kv("Gefunden über", esc((h.foundBy || []).join(", ")))}${names.map(([k, v]) => kv(k, esc(v))).join("")}
    ${h.wifi ? kv("WLAN-Signal", `${h.wifi.signal != null ? bars(h.wifi.signal) + ` ${h.wifi.signal} dBm` : "–"}`) : ""}
    ${h.wifi?.connected != null ? kv("Verbunden seit", fmtDur(h.wifi.connected)) : ""}
    ${h.wifi?.rx != null ? kv("Daten", `↓ ${fmtSize(h.wifi.tx || 0)} · ↑ ${fmtSize(h.wifi.rx || 0)}`) : ""}
    ${h.wifi?.rate ? kv("Rate", esc(h.wifi.rate)) : ""}
    ${tr ? kv("DNS-Anfragen", `${tr.requests} (${tr.blocked} blockiert)`) : ""}</div>`;
  if (tr?.top?.length) b += `<div class="dim" style="margin-top:6px">Häufigste Domains</div><div class="small">${tr.top.map(x => `${esc(x.host)} (${x.count})`).join(", ")}</div>`;
  b += `<div class="dim" style="margin-top:10px">Offene Ports</div><div class="chips">${ports || `<span class="dim">${h.openPorts ? "keine gefunden" : "noch nicht geprüft"}</span>`}</div>`;
  b += `<div class="row wrap" style="margin-top:8px">${feat("devmap") && h.ip ? `<button class="btn outline" data-act="probe" data-ip="${esc(h.ip)}">${svg("search", "sm")} Ports prüfen</button>` : ""}
    ${feat("devmap") && h.mac ? `<button class="btn outline" data-act="wol" data-mac="${esc(h.mac)}" data-iface="${esc(h.iface || "")}">${svg("bolt", "sm")} Wake-on-LAN</button>` : ""}</div>`;
  return card("", b, { cls: "devcard" });
}

function deviceRows(D) {
  const q = S.devFilter.trim().toLowerCase();
  const rows = D.hosts.filter(h => !q || [devName(h), h.ip, h.mac, h.vendor, h.hostname, h.mdns, h.netbios, TYPES[guessType(h)][0]].join(" ").toLowerCase().includes(q));
  if (!rows.length) return `<div class="dim" style="padding:10px 2px">${D.hosts.length ? "Nichts gefunden." : "Noch keine Geräte – „Geräte erkennen“ starten."}</div>`;
  return `<div class="dtable">${rows.map(h => {
    const gi = D.nets.findIndex(n => n.iface === h.iface), t = TYPES[guessType(h)], id = "dev:" + hostKey(h);
    return `<button class="drow ${S.sel === id ? "on" : ""}" data-dev="${esc(id)}"><span class="devicon sm" style="--nc:${gi >= 0 ? groupColor(gi) : "#8e9aa8"}">${svg(t[1])}</span>
      <span class="c1"><b>${esc(devName(h))}</b><span class="dim">${esc(t[0])}${h.vendor ? " · " + esc(h.vendor) : ""}</span></span>
      <span class="c2 mono">${esc(h.ip || "–")}</span><span class="c3 mono dim">${esc(h.mac || "")}</span>
      <span class="c4 dim">${h.wifi?.signal != null ? bars(h.wifi.signal) : ""}${(h.openPorts || []).length ? ` ${h.openPorts.length} Ports` : ""}</span></button>`;
  }).join("")}</div>`;
}

let mapSig = "";
function mountMap() {
  const host = document.getElementById("mapHost");
  if (!host) return;
  if (!S.graph) S.graph = new Graph({
    onSelect: id => { S.sel = id && id.startsWith("dev:") ? id : null; render(); },
    onBusy: b => { S.busy = b; },
  });
  host.appendChild(S.graph.el);
  const D = devData();
  if (!D) return;
  const m = mapModel(D);
  const sig = JSON.stringify([m.nodes.map(n => [n.id, n.label, n.icon, n.color, n.dim]), m.links.map(l => [l.s, l.t, Math.round(l.w * 2)])]);
  if (sig !== mapSig) { mapSig = sig; S.graph.update(m); }
  S.graph.select(S.sel);
  if (!S.graph.userView) S.graph.fit();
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
    (AND ? card("DNS-Filter für dieses Handy", `<label class="row sw"><div class="grow"><div>DNS-Filter-VPN</div>
      <div class="dim">Lokales VPN, filtert DNS-Anfragen aller Apps. Endet automatisch beim Schliessen.</div></div>
      <span class="switch"><input type="checkbox" data-vpn ${S.status?.vpnActive ? "checked" : ""}><span></span></span></label>
      <div class="dim small">„Privates DNS“ in den Android-Einstellungen umgeht den Filter. Es wird keine Systemeinstellung verändert.</div>`, { icon: "shield" }) : "") +
    usersCard() +
    card("Sicherheit", `<div class="small">• Das Web-GUI verlangt das Admin-Passwort, Dateien das Freigabe-Passwort.<br>
      • Benutzerkonten sehen nur die Freigabe und ihre eigenen Mesh-Chats.<br>
      • rtl_tcp und Reticulum-TCP sind nur aus den PocketAP-Netzen erreichbar, nicht vom Uplink.<br>
      • Beim Stoppen werden AP, NAT, Firewall-Regeln und Netzwerk-Einstellungen zurückgesetzt.</div>`);
}

function usersCard() {
  const u = S.users;
  if (!u) return "";
  const rows = u.map(x => `<div class="row"><div class="grow"><b>${esc(x.display || x.name)}</b> <span class="dim">(${esc(x.name)})</span>${x.chatOnly ? ` <span class="chip tiny">nur Chat</span>` : ""}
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
    if ("chatPort" in s) {
      b += `<div class="sep"></div>` + field("chatPort", "Port der Chat-Seite (0 = aus)", s.chatPort, "number", 'min="0" max="65535"');
      b += sw("chatSignup", "Eigenes Chat-Konto erlauben", "Wer im PocketAP-Netz ist, kann auf der Chat-Seite ein Konto anlegen – nur für den Chat, ohne Dateien", s.chatSignup);
    }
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
    ${admin && feat("update") && !AND ? `<div class="row"><button class="btn outline" data-act="checkUpdate">Nach Updates suchen</button>
      <span class="small">${esc(updateText())}</span></div>
      ${S.update?.state === "found" ? `<button class="btn" data-act="installUpdate">Version ${esc(S.update.version)} installieren</button>` : ""}
      <div class="row"><label class="btn outline">Update oder iPhone-Paket aus Datei (.deb)<input type="file" accept=".deb" data-updfile hidden></label>
        <span class="small dim">Ohne Internet: Datei am PC oder Handy laden und hier wählen. Die Signatur wird geprüft.</span></div>
      ${has("autoUpdate") && S.settings ? sw("autoUpdate", "Automatisch aktualisieren", `Sucht alle 6 Stunden und installiert nachts um ${S.settings.autoUpdateHour ?? 3}:00 Uhr (kurzer Neustart)`, S.settings.autoUpdate) : ""}` : ""}
    ${AND ? `<div class="row wrap"><button class="btn outline" data-act="andUpdate">Nach Updates suchen</button>
      <button class="btn outline" data-act="andTether">USB-Tethering-Einstellungen</button></div>` : ""}
    ${admin ? `<div class="sep"></div><label class="field"><span>Neues Admin-Passwort (min. 8 Zeichen)</span>
      <input class="in" id="newAdminPw" type="password" minlength="8" autocomplete="new-password"></label>
      <button class="btn outline" data-act="changePw">Passwort ändern</button>` : ""}
    ${S.me?.role === "user" ? `<div class="sep"></div><div class="dim">Angemeldet als ${esc(S.me.user)}</div>
      <label class="field"><span>Aktuelles Passwort</span><input class="in" id="oldPw" type="password" autocomplete="current-password"></label>
      <label class="field"><span>Neues Passwort (min. 8 Zeichen)</span><input class="in" id="newPw" type="password" minlength="8" autocomplete="new-password"></label>
      <button class="btn outline" data-act="changeOwnPw">Passwort ändern</button>` : ""}
    <div class="actions">${AND ? `<button class="btn danger" data-act="andQuit">App beenden</button>` : `<button class="btn text" data-act="logout">Abmelden</button>`}
      <button class="btn text" data-act="closeDialog">Schliessen</button></div>
  </div></div>`;
}
const updateText = () => ({ idle: "", current: "Die installierte Version ist aktuell.", found: `Version ${S.update?.version} ist verfügbar.`,
  upload: "Datei wird übertragen und geprüft …", loading: "Update wird geladen …", installing: S.update?.kind === "iphone" ? "iPhone-Unterstützung wird installiert …" : "Wird installiert, PocketAP startet neu …", done: "iPhone-Unterstützung ist installiert.", failed: S.update?.error || "Fehlgeschlagen" }[S.update?.state || "idle"] || "");

/** Update without internet: upload the .deb, PocketAP checks the signature, then ask and install. */
async function updateFile(f) {
  S.update = { state: "upload" }; S.dialog = settingsDialog; render();
  try {
    const u = await api("POST", "/api/update/upload", f, true);
    S.update = null;
    confirmDialog(u.kind === "iphone" ? `iPhone-Unterstützung installieren? Die Signatur ist echt. PocketAP läuft dabei weiter.` : u.older ? `Version ${u.version} ist älter als die installierte ${u.installed}. Trotzdem installieren?`
      : `PocketAP ${u.version} installieren? Die Signatur ist echt, installiert ist ${u.installed}. PocketAP startet danach neu.`, "Installieren", async () => {
      try { S.update = await api("POST", "/api/update/install", { file: true, older: u.older }); }
      catch (e) { S.update = { state: "failed", error: e.message }; }
      S.dialog = settingsDialog; render();
    });
  } catch (e) { S.update = { state: "failed", error: e.message }; }
  render();
}

async function wifiScanPause(name) {
  S.wifiNets[name] = null; S.dialog = null; render();
  try {
    const r = await api("POST", "/api/wifi/networks", { iface: name, pause: true });
    S.wifiNets[name] = r.networks;
    if (!r.networks.length) toast("Keine WLANs gefunden");
  } catch (e) {
    S.wifiNets[name] = [];
    toast(e instanceof TypeError ? "Verbindung kurz weg – bitte nochmals suchen oder den WLAN-Namen eintippen" : e.message);
  }
  render();
}

function confirmDialog(text, action, run) {
  S.onConfirm = run;
  S.dialog = `<div class="scrim" data-act="closeDialog"><div class="dialog" data-stop><h3>${esc(text)}</h3>
    <div class="actions"><button class="btn text" data-act="closeDialog">Abbrechen</button><button class="btn danger" data-confirm>${esc(action)}</button></div></div></div>`;
}

// ------------------------------------------------------------------ main render
// [id, label, icon, roles allowed, feature, subtitle]
const TABS = [
  ["overview", "Start", "home", "admin", null, "Status, WLAN und Zugriff"],
  ["setup", "Einrichtung", "gear", "admin", null, "Standort einrichten – PocketAP schlägt alles vor", true],
  ["ports", "Netzwerk", "ports", "admin", null, "Woher kommt das Internet, wo hängen die Geräte"],
  ["map", "Geräte", "graph", "admin", null, "Alle Geräte in den Netzen von PocketAP"],
  ["files", "Dateien", "folder", "admin user files", null, "Gemeinsame Freigabe", false, true],
  ["security", "Sicherheit", "shield", "admin", null, "Blocking, Benutzer und Zugriff", false, true],
  ["mesh", "Mesh", "hub", "admin user", "mesh", "Reticulum und LXMF-Chat", false, true],
  ["speed", "Speedtest", "bolt", "admin", "speedtest", "Wie schnell ist WLAN, Kabel und Internet", false, true],
  ["hw", "Hardware", "server", "admin", "hardware", "Prozessor, Temperatur, Speicher, WLAN-Stick, Strom", false, true],
  ["travel", "Unterwegs", "globe", "admin", "travel", "Login-Seite, Uhrzeit, bekannte WLANs, VPN, Fernzugriff", false, true],
  ["rules", "Regeln", "key", "admin", "travel", "Gäste-WLAN, Geräte sperren, Daten, DNS, Ports, Tor", false, true],
  ["system", "System", "cube", "admin", "travel", "HTTPS, Sicherung, LEDs, Knopf, Benachrichtigungen, Sprache", false, true],
  ["log", "Log", "list", "admin", null, "DNS-Anfragen und Ereignisse", false, true],
  ["more", "Mehr", "more", "admin", null, "Dateien, Sicherheit, Unterwegs, Regeln, System und Log"],
];
const SHORT = {};
const allowedTabs = () => TABS.filter(t => t[3].split(" ").includes(S.me.role) && (!t[4] || feat(t[4])));
// admins see four main entries, the rest sits behind "Mehr"; other users see their few tabs directly
const visibleTabs = () => allowedTabs().filter(t => !t[6] && (!isAdmin() || !t[7]));
const navTab = () => isAdmin() && TABS.find(t => t[0] === S.tab)?.[7] ? "more" : S.tab;

// ------------------------------------------------------------------ speed test
const mbit = v => v == null ? "–" : v >= 100 ? v.toFixed(0) : v.toFixed(1);

function speedGauge(label, v, live, unit = "Mbit/s") {
  return `<div class="gauge${live ? " live" : ""}"><div class="dim small">${esc(label)}</div><div class="gv"><b>${v == null ? "–" : esc(String(v))}</b> <span class="dim">${unit}</span></div></div>`;
}

function speedView() {
  const L = S.speedL || {}, N = S.speedN || {}, busy = L.phase || N.busy;
  const ph = { ping: "Antwortzeit …", down: "Download läuft …", up: "Upload läuft …" }[L.phase] || "";
  let h = card("Dieses Gerät ↔ PocketAP", `<div class="dim small">Misst die Strecke zwischen diesem Handy/PC und PocketAP – also WLAN oder Kabel, ohne Internet.
    Für den Wert „durch den AP“ ist das die entscheidende Zahl.</div>
    <div class="gauges">${speedGauge("Download", L.down != null ? mbit(L.down) : null, L.phase === "down")}${speedGauge("Upload", L.up != null ? mbit(L.up) : null, L.phase === "up")}${speedGauge("Antwortzeit", L.ping != null ? L.ping.toFixed(0) : null, L.phase === "ping", "ms")}</div>
    ${L.error ? `<div class="badtxt small">${esc(L.error)}</div>` : ""}
    <div class="row"><div class="grow dim small">${esc(ph || (L.at ? `Gemessen ${new Date(L.at).toLocaleTimeString()}` : ""))}</div>
    <button class="btn" data-act="speedLocal" ${busy ? "disabled" : ""}>${svg("bolt", "sm")} ${L.at ? "Nochmal messen" : "Test starten"}</button></div>`, { icon: "wifi" });
  h += card("Internet von PocketAP", `<div class="dim small">PocketAP selbst lädt von einem öffentlichen Testserver (Cloudflare). Zeigt, was der Internet-Anschluss hergibt.</div>
    <div class="gauges">${speedGauge("Download", N.down != null ? mbit(N.down) : null, N.busy)}${speedGauge("Upload", N.up != null ? mbit(N.up) : null, N.busy)}${speedGauge("Antwortzeit", N.ping != null ? N.ping.toFixed(0) : null, N.busy, "ms")}</div>
    ${N.error ? `<div class="badtxt small">${esc(N.error)}</div>` : ""}
    <div class="row"><div class="grow dim small">${N.busy ? "Läuft ca. 15 Sekunden …" : N.at ? `Gemessen ${new Date(N.at).toLocaleTimeString()}` : ""}</div>
    <button class="btn outline" data-act="speedNet" ${busy ? "disabled" : ""}>${svg("globe", "sm")} Internet messen</button></div>`, { icon: "globe" });
  const L2 = S.speedL, N2 = S.speedN;
  if (L2?.down != null && N2?.down != null) {
    const slow = L2.down < N2.down * 0.8 ? "Die Strecke zu PocketAP (WLAN/Kabel) bremst – näher hin, 5 GHz verwenden oder Kabel." :
      "Das Internet bremst, nicht PocketAP.";
    h += card("", `<div class="small">${esc(slow)}</div>`);
  }
  return h;
}

async function speedLocal() {
  const L = S.speedL = { phase: "ping" };
  const upd = () => { if (S.tab === "speed") render(); };
  const DUR = 7000, STREAMS = 2;
  try {
    const pings = [];
    for (let i = 0; i < 8; i++) { const t = performance.now(); await api("GET", "/api/speed/ping"); pings.push(performance.now() - t); }
    L.ping = Math.min(...pings); L.phase = "down"; upd();
    // download: parallel streams, counted while they arrive; stop after DUR
    let bytes = 0, t0 = performance.now();
    const ctl = new AbortController(), tick = setInterval(() => { L.down = bytes * 8 / ((performance.now() - t0) / 1000) / 1e6; upd(); }, 300);
    const one = async () => {
      const r = await fetch("/api/speed/down?mb=500", { credentials: "same-origin", cache: "no-store", signal: ctl.signal });
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      const rd = r.body.getReader();
      while (performance.now() - t0 < DUR) { const { done, value } = await rd.read(); if (done) break; bytes += value.length; }
      rd.cancel().catch(() => { });
    };
    await Promise.all(Array.from({ length: STREAMS }, one)).finally(() => { clearInterval(tick); ctl.abort(); });
    L.down = bytes * 8 / ((performance.now() - t0) / 1000) / 1e6;
    L.phase = "up"; upd();
    // upload: 4 MB blocks of random data, back to back
    const blk = new Uint8Array(4 << 20);
    for (let i = 0; i < blk.length; i += 65536) crypto.getRandomValues(blk.subarray(i, i + 65536));
    // as a Blob: every request sends the same memory (an array would be copied each time, > 1 GB on fast links)
    const body = new Blob([blk]);
    bytes = 0; t0 = performance.now();
    const up = async () => {
      while (performance.now() - t0 < DUR) {
        const r = await fetch("/api/speed/up", { method: "POST", body, credentials: "same-origin", headers: { "X-PocketAP": "1", "Content-Type": "application/octet-stream" } });
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        bytes += blk.length; L.up = bytes * 8 / ((performance.now() - t0) / 1000) / 1e6; upd();
      }
    };
    await Promise.all(Array.from({ length: STREAMS }, up));
    L.up = bytes * 8 / ((performance.now() - t0) / 1000) / 1e6;
  } catch (e) { if (e.name !== "AbortError") L.error = `Test abgebrochen: ${e.message}`; }
  L.phase = null; L.at = Date.now(); upd();
}

async function speedNet() {
  S.speedN = { busy: true }; render();
  try { S.speedN = { ...(await api("POST", "/api/speed/internet", {})), at: Date.now() }; }
  catch (e) { S.speedN = { error: e.message }; }
  render();
}

// ------------------------------------------------------------------ hardware
const pct = (v, warn = 75, bad = 90) => `<div class="meter ${v >= bad ? "bad" : v >= warn ? "warn" : ""}"><i style="width:${Math.min(100, Math.max(0, v)).toFixed(0)}%"></i></div>`;
const dur = s => s == null ? "–" : s < 3600 ? `${Math.floor(s / 60)} min` : s < 86400 ? `${Math.floor(s / 3600)} h ${Math.floor(s % 3600 / 60)} min` : `${Math.floor(s / 86400)} T ${Math.floor(s % 86400 / 3600)} h`;

function hwView() {
  const h = S.hw;
  if (!h) return card("", `<div class="dim">Lade …</div>`);
  const b = h.board, c = h.cpu, m = h.mem, p = S.hwPrev, dt = p ? h.time - p.time : 0;
  const temp = (h.temps || []).reduce((a, t) => t.c > (a?.c ?? -99) ? t : a, null);
  const memUsed = m.total ? 100 * (1 - m.available / m.total) : 0;
  let out = "";
  const warn = [];
  for (const u of h.usbProblems || []) warn.push(`${u.title}: ${u.text}`);
  if (temp && temp.c >= 80) warn.push(`Sehr warm: ${temp.c} °C – Kühlung oder Gehäuse prüfen.`);
  if (h.rpi?.underVoltage) warn.push("Unterspannung: Netzteil zu schwach.");
  else if (h.rpi?.underVoltageSinceBoot) warn.push("Seit dem Start gab es Unterspannung (Netzteil zu schwach).");
  if (h.rpi?.throttled) warn.push("Prozessor wird gedrosselt (Hitze oder Strom).");
  if (warn.length) out += `<section class="card banner warnbox"><div class="row">${svg("bolt")}<div class="grow"><b>Achtung</b>${warn.map(w => `<div class="dim">${esc(w)}</div>`).join("")}</div></div></section>`;
  out += card("Gerät", `${kv("Modell", esc(b.model || "–"))}${kv("System", esc(b.os || "–"))}${kv("Kernel", `<span class="mono">${esc(b.kernel)}</span>`)}
    ${kv("Läuft seit", esc(dur(b.uptime)))}${kv("Last (1/5/15 min)", esc((b.load || []).map(x => x.toFixed(2)).join(" · ")))}
    ${(h.power || []).map(x => kv(`Strom ${x.name}`, esc(`${x.online == null ? "" : x.online ? "angeschlossen" : "nicht angeschlossen"}${x.volt ? ` · ${x.volt} V` : ""}`))).join("")}`, { icon: "server" });
  out += card("Prozessor", `<div class="kv"><span>Auslastung (seit letzter Messung)</span><b>${c.usage == null ? "–" : c.usage.toFixed(0) + " %"}</b></div>${c.usage != null ? pct(c.usage) : ""}
    ${kv("Typ", esc(`${c.model || "–"} · ${c.cores} Kern${c.cores > 1 ? "e" : ""}`))}${c.mhz ? kv("Takt", esc(`${c.mhz} MHz${c.maxMhz ? ` von ${c.maxMhz}` : ""}${c.governor ? ` (${c.governor})` : ""}`)) : ""}
    ${(h.temps || []).map(t => kv(`Temperatur ${t.name}`, `<span class="${t.c >= 80 ? "badtxt" : ""}">${t.c.toFixed(1)} °C</span>`)).join("") || kv("Temperatur", "kein Sensor") +
      `<div class="dim small">${/BeagleBone|AM33/i.test(b.model || "") ? "Der Prozessor des BeagleBone (AM335x) hat keinen Temperatursensor, den Linux auslesen kann. Ein externer Sensor (z. B. LM75, TMP102 an I²C) erscheint hier, sobald der Kernel ihn kennt."
        : "Der Kernel meldet keinen Temperatursensor."}</div>`}`, { icon: "cube" });
  out += card("Speicher", `<div class="kv"><span>Arbeitsspeicher</span><b>${fmtSize(m.total - m.available)} von ${fmtSize(m.total)}</b></div>${pct(memUsed, 80, 92)}
    ${m.swapTotal ? kv("Auslagerung", `${fmtSize(m.swapTotal - m.swapFree)} von ${fmtSize(m.swapTotal)}`) : ""}
    ${(h.disk || []).map(d => `<div class="kv"><span>${esc(d.label)} <span class="mono">${esc(d.path)}</span></span><b>${fmtSize(d.free)} frei von ${fmtSize(d.total)}</b></div>${pct(100 * d.used / d.total, 85, 95)}`).join("")}`, { icon: "nas" });
  const names = Object.fromEntries((S.dev?.hosts || []).map(x => [(x.mac || "").toLowerCase(), x.name || x.vendor || ""]));
  for (const w of h.wifi || []) {
    out += card(`WLAN ${w.name}`, `${kv("Betrieb", esc(w.type === "AP" ? `Eigenes WLAN „${w.ssid || ""}“` : w.type === "managed" ? (w.ssid ? `Verbunden mit „${w.ssid}“` : "Nicht verbunden") : w.type || "–"))}
      ${w.channel ? kv("Kanal", esc(`${w.channel} · ${w.mhz >= 5000 ? "5 GHz" : "2,4 GHz"}${w.width ? ` · ${w.width} MHz breit` : ""}`)) : ""}
      ${w.txpower != null ? kv("Sendeleistung", `${w.txpower} dBm`) : ""}${kv("Treiber", esc(w.driver || "–"))}
      ${w.width === 20 && w.type === "AP" ? `<div class="dim small">Nur 20 MHz breit: ${w.mhz >= 5000 ? "" : "auf 2,4 GHz verhindern Nachbar-WLANs breitere Kanäle – „5 GHz verwenden“ in den Einstellungen ist schneller."}</div>` : ""}
      ${(w.stations || []).length ? `<div class="dim small" style="margin-top:8px">Verbundene Geräte</div>` + w.stations.map(st => kv(names[st.mac] || st.mac,
        esc(`${st.signal != null ? `${st.signal} dBm · ` : ""}${st.txMbit != null ? `↓ ${st.txMbit} ` : ""}${st.rxMbit != null ? `↑ ${st.rxMbit} Mbit/s` : ""}`))).join("") : ""}`, { icon: "wifi" });
  }
  const rate = (n, k) => { const o = p?.net?.find(x => x.name === n.name); return o && dt > 0 && n[k] != null && o[k] != null ? (n[k] - o[k]) * 8 / dt / 1e6 : null; };
  out += card("Anschlüsse", (h.net || []).map(n => {
    const rx = rate(n, "rx"), tx = rate(n, "tx");
    return kv(n.name, esc(`${n.up ? "aktiv" : "aus"}${n.speed ? ` · ${n.speed} Mbit/s` : ""}${rx != null ? ` · ↓ ${mbit(rx)} ↑ ${mbit(tx)} Mbit/s` : ""}${n.rxErrors || n.txErrors ? ` · ${(n.rxErrors || 0) + (n.txErrors || 0)} Fehler` : ""}`));
  }).join("") + `<div class="dim small">↓/↑ = aktueller Verkehr, alle 5 s aktualisiert.</div>`, { icon: "ports" });
  return out;
}

function moreView() {
  const unread = (S.conv || []).reduce((n, c) => n + c.unread, 0);
  return `<section class="card morelist">${allowedTabs().filter(t => t[7]).map(([id, label, icon, , , sub]) => `<button class="moreitem" data-tab="${id}">
    <span class="pico">${svg(icon)}</span><span class="grow"><b>${esc(label)}</b><span class="dim">${esc(sub)}</span></span>
    ${id === "mesh" && unread ? `<span class="badge">${unread}</span>` : ""}<span class="dim">›</span></button>`).join("")}</section>`;
}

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
  if (S.busy) return; // dragging in the map or the port editor
  const a = document.activeElement;
  if (a && app.contains(a) && (a.tagName === "TEXTAREA" || (a.tagName === "INPUT" && a.type !== "checkbox") || a.tagName === "SELECT")) return; // don't disturb typing
  const tabs = visibleTabs();
  if (!allowedTabs().find(t => t[0] === S.tab) || S.tab === "setup" && !feat("sites")) S.tab = tabs[0][0];
  const cur = allowedTabs().find(t => t[0] === S.tab);
  const view = { overview, setup: setupView, ports, map: mapView, files, security, mesh, log: logs, more: moreView, speed: speedView, hw: hwView,
    travel: travelView, rules: rulesView, system: systemView }[S.tab]();
  const unread = (S.conv || []).reduce((n, c) => n + c.unread, 0);
  const [stTxt, stCls] = STATE[S.status?.state] || ["", "dim"];
  const y = window.scrollY;
  const mainCls = S.tab === "setup" ? "wizard" : ["files", "log"].includes(S.tab) || (S.tab === "mesh" && S.chatPeer !== null) ? "wide" : S.tab === "map" ? "mapgrid" : S.tab === "ports" ? "netw" : S.tab === "more" ? "wizard" : "cols";
  const navItems = (cls) => tabs.map(([id, label, icon]) => `<button class="${cls} ${id === navTab() ? "on" : ""}" data-tab="${id}" title="${esc(label)}">
      <span class="pill">${svg(icon)}${(id === "mesh" || id === "more" && isAdmin()) && unread ? `<span class="badge">${unread}</span>` : ""}</span><span class="lbl">${esc(label)}</span><span class="lbs">${esc(SHORT[label] || label)}</span></button>`).join("");
  const html = `<div class="shell">
    <aside class="side"><div class="brand"><img src="icon.svg" alt=""><div><b>PocketAP</b><span>${esc(S.info?.version || "")} · ${S.info?.platform === "linux" ? "Linux" : "Android"}</span></div></div>
      <nav>${navItems("nav")}</nav>
      <div class="sidefoot">${isAdmin() ? `<span class="spill ${stCls}"><i></i>${esc(stTxt)}</span>` : ""}<span class="dim">${esc(S.me.user || S.me.role)}</span></div></aside>
    <div class="page"><header class="top">${navTab() === "more" && S.tab !== "more" ? `<button class="icon back" data-tab="more" title="Zurück">${svg("back")}</button>` : `<img class="mlogo" src="icon.svg" alt="">`}<div class="ttl"><h1>${esc(cur[1])}</h1><div class="sub">${esc(cur[5] || "")}</div></div>
      ${isAdmin() && S.status ? `<span class="spill ${stCls}" title="${esc(S.status.upstream || "")}"><i></i>${esc(stTxt)}</span>` : ""}
      <button class="icon" data-act="settings" title="Einstellungen">${svg("gear")}</button>
      ${isAdmin() && isRunning() ? `<button class="icon" data-act="stop" title="Stoppen" style="color:var(--bad)">${svg("power")}</button>` : ""}
    </header>${isAdmin() && feat("travel") ? loginBar() : ""}<main class="${mainCls}">${view}</main></div>
    ${tabs.length > 1 ? `<nav class="bottom"><div class="wrap">${navItems("bn")}</div></nav>` : ""}</div>
    ${typeof S.dialog === "function" ? S.dialog() : S.dialog || ""}`;
  // keep opened <details> (USB devices, technical details) open across the refresh
  const dkey = el => S.tab + "|" + (S.portSel || "") + "|" + el.className + "|" + (el.querySelector("summary")?.textContent || "").replace(/[\d()·]/g, "").trim();
  const open = new Set([...app.querySelectorAll("details[open]")].map(dkey));
  app.innerHTML = html;
  // play the fade-in only when a sheet / savebar first appears, not on every refresh
  const shown = new Set();
  for (const el of app.querySelectorAll(".sheet, .savebar")) {
    const k = el.classList.contains("sheet") ? "sheet:" + (S.portSel || el.id) : "savebar";
    if (S.animShown?.has(k)) el.style.animation = "none";
    shown.add(k);
  }
  S.animShown = shown;
  if (lang() !== "de") translate(app);
  for (const el of app.querySelectorAll("details")) if (open.has(dkey(el))) el.open = true;
  window.scrollTo(0, y);
  if (S.tab === "map") mountMap();
}

// ------------------------------------------------------------------ data
async function refresh(full) {
  if (!S.me?.role) return;
  try {
    if (S.me.role === "admin") {
      const jobs = [api("GET", "/api/status").then(x => { S.status = x; clockCheck(x.time); })];
      if (full || !S.settings) jobs.push(api("GET", "/api/settings").then(x => S.settings = x));
      S.tick = (S.tick || 0) + 1;
      if (S.tab === "ports" && (full || !S.ifaces || S.tick % 4 === 0) || S.tab === "overview" && (!S.ifaces || S.tick % 4 === 0))
        jobs.push(api("GET", "/api/interfaces").then(x => S.ifaces = x));
      if (S.tab === "setup" && !S.wiz && feat("sites")) jobs.push(api("GET", "/api/setup").then(x => { S.setup = x; wizInit("suggest"); }));
      if (S.tab === "ports" && feat("devmap") && (S.dev?.progress >= 0 || S.tick % 4 === 0)) jobs.push(api("GET", "/api/devices").then(x => S.dev = x));
      if (S.tab === "map") {
        if (feat("devmap")) jobs.push(api("GET", "/api/devices").then(x => S.dev = x));
        else jobs.push(api("GET", "/api/scan").then(x => S.scan = x));
      }
      if (S.tab === "log" || S.tab === "map") jobs.push(api("GET", "/api/logs").then(x => S.logs = x));
      if (S.tab === "security") jobs.push(api("GET", "/api/users").then(x => S.users = x.users));
      if (S.tab === "hw" && feat("hardware") && (full || !S.hw || S.tick % 2 === 0)) jobs.push(api("GET", "/api/hardware").then(x => { S.hwPrev = S.hw; S.hw = x; }));
      if (["travel", "rules", "system"].includes(S.tab) && feat("travel") && (full || !S.travel || S.tick % 4 === 0))
        jobs.push(api("GET", "/api/travel").then(x => S.travel = x));
      if (S.tab === "rules" && feat("devmap") && (!S.dev || S.tick % 8 === 0)) jobs.push(api("GET", "/api/devices").then(x => S.dev = x));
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

/** Netzwerk tab opened or reloaded: look for new ports right away and start a device discovery in the
 * own networks (never in a foreign WAN network without asking). */
async function netSearch() {
  if (!isAdmin()) return;
  const before = new Set((S.ifaces?.ports || []).map(p => p.name));
  S.netBusy = true; render();
  try {
    const jobs = [api("GET", "/api/interfaces").then(x => S.ifaces = x)];
    if (feat("devmap")) jobs.push(api("POST", "/api/devices/scan", {}).then(x => S.dev = x).catch(() => api("GET", "/api/devices").then(x => S.dev = x)));
    await Promise.all(jobs);
    const fresh = before.size ? (S.ifaces?.ports || []).filter(p => !before.has(p.name)) : [];
    if (fresh.length) toast(`Neuer Anschluss: ${fresh.map(p => p.name).join(", ")}`);
  } catch (e) { toast(e.message); }
  S.netBusy = false; render();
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

async function saveRoles() {
  const probs = roleProblems();
  if (probs.length) { toast(probs[0].msg); S.portSel = probs[0].port; render(); return; }
  if (S.saving) return;
  S.saving = true; render();
  const roles = {};
  const known = new Set((S.ifaces?.ports || []).map(p => p.name));
  // roles of ports that are not plugged in right now (USB sticks) are kept
  for (const [n, r] of Object.entries(S.settings?.ifaceRoles || {})) {
    if (known.has(n)) continue;
    const dr = S.roleDraft[n];  // "Automatisch" for a port that is not plugged in = forget it
    if (!dr) roles[n] = r; else if (dr.role !== "auto") roles[n] = roleObj(dr);
  }
  for (const p of S.ifaces?.ports || []) {
    const e = eff(p);
    if (e.role === "auto") continue;
    roles[p.name] = roleObj(e);
  }
  try {
    const r = await api("POST", "/api/settings", { ifaceRoles: roles });
    const same = JSON.stringify(r.settings?.ifaceRoles) === JSON.stringify(roles);
    if (!r.changed.includes("ifaceRoles") && !same) {
      toast("Vom Gerät abgelehnt – bitte Netze und WLAN-Angaben prüfen");
    } else {
      S.roleDraft = {}; S.portSel = null; toast("Übernommen – wird umgeschaltet");
      S.ifaces = await api("GET", "/api/interfaces");
    }
    S.settings = r.settings;
  } catch (e) { toast(e.message); }
  S.saving = false;
  render();
}

// ------------------------------------------------------------------ events
document.addEventListener("click", async ev => {
  const t = ev.target.closest("[data-wizset],[data-wizclearwan],[data-wizssid],[data-site],[data-quick],[data-act],[data-tab],[data-copy],[data-path],[data-del],[data-style],[data-mode],[data-logtab],[data-chat],[data-confirm],[data-port],[data-setrole],[data-dev],[data-scannet],[data-pickssid],[data-clonemac]");
  if (!t) return;
  if (t.dataset.act === "closeDialog" && ev.target.closest("[data-stop]") && !ev.target.closest('button[data-act="closeDialog"]')) return;
  if (t.tagName === "A" && t.dataset.path === undefined) return;
  ev.preventDefault();
  const d = t.dataset;
  if (d.tab) { S.tab = d.tab; S.chatPeer = null; S.portSel = null; history.replaceState(null, "", "#" + d.tab); window.scrollTo(0, 0); render(); refresh(true); if (d.tab === "ports") netSearch(); return; }
  if (d.copy !== undefined) return copy(d.copy);
  if (d.path !== undefined) { await loadFiles(d.path); render(); return; }
  if (d.wizset) { const [n, r] = d.wizset.split(":"); if (n) wizSet(n, r); render(); return; }
  if (d.wizclearwan !== undefined) { for (const [n, r] of Object.entries(S.wiz.roles)) if (["wan", "sta"].includes(r.role)) delete S.wiz.roles[n]; render(); return; }
  if (d.wizssid !== undefined) { S.wiz.roles[d.name].ssid = d.wizssid; render(); return; }
  if (d.quick) { const [n, r] = d.quick.split(":"); if (r === "off" && !confirm(`${n} ignorieren? (später unter Anschlüsse änderbar)`)) return; await quickRole(n, r); return; }
  if (d.site) {
    const n = d.site;
    if (n === S.settings?.site) return;
    confirmDialog(`Standort „${n}“ laden? PocketAP startet mit dessen Einstellungen neu.`, "Laden", async () => {
      try { S.settings = (await api("POST", "/api/sites/activate", { name: n })).settings; S.ifaces = null; toast(`„${n}“ geladen`); } catch (e) { toast(e.message); }
    });
    render(); return;
  }
  if (d.port) { S.portSel = S.portSel === d.port ? null : d.port; render(); if (S.portSel) document.getElementById("sheet")?.scrollIntoView({ behavior: "smooth", block: "nearest" }); return; }
  if (d.setrole) { const [n, r] = d.setrole.split(":"); assignRole(n, r); return; }
  if (d.clonemac) { const p = allPorts().find(x => x.name === d.name); S.roleDraft[d.name] = { ...eff(p), mac: d.clonemac }; render(); return; }
  if (d.dev) { S.sel = S.sel === d.dev ? null : d.dev; S.graph?.select(S.sel); render(); return; }
  if (d.scannet) { S.scanNets.has(d.scannet) ? S.scanNets.delete(d.scannet) : S.scanNets.add(d.scannet); render(); return; }
  if (d.pickssid !== undefined) { S.roleDraft[d.name] = { ...eff(allPorts().find(p => p.name === d.name)), ssid: d.pickssid }; render(); return; }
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
    case "setMode": {
      const m = d.mode2;
      if (m === S.settings.mode) break;
      const go = async () => { await setSetting("mode", m); toast("Wird umgeschaltet …"); setTimeout(() => refresh(true), 1500); };
      if (m === "tether") confirmDialog("WLAN → USB: Der Stick wird WLAN-Client, das eigene WLAN geht aus. Der PC am USB-Kabel bekommt das Internet.", "Umschalten", go); else await go();
      render();
      break;
    }
    case "tetherPick": S.tetherSsid = d.ssid; render(); document.querySelector("#tetherWifi [name=psk]")?.focus(); break;
    case "tetherUse": await api("POST", "/api/wifi/connect", { ssid: S.settings.knownWifis[+d.i].ssid }).then(() => toast("Wird verbunden …"), e => toast(e.message)); await refresh(true); break;
    case "tetherDel": await setSetting("knownWifis", S.settings.knownWifis.filter((_, i) => i !== +d.i)); render(); break;
    case "a2hsHide": localStorage.setItem("pa.a2hs", "1"); render(); break;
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
    case "saveRoles": await saveRoles(); break;
    case "andUpdate": AND?.checkUpdate(); S.dialog = null; toast("Suche Update …"); render(); break;
    case "andTether": AND?.tetherSettings(); break;
    case "andQuit": AND?.quit(); break;
    case "wizOpen":
      S.wiz = null; S.tab = "setup"; history.replaceState(null, "", "#setup"); render();
      try { S.setup = await api("GET", "/api/setup"); wizInit(d.wizmode); } catch (e) { toast(e.message); }
      render(); break;
    case "wizCancel": S.wiz = null; S.tab = "ports"; render(); refresh(true); break;
    case "wizSave": await wizSave(); break;
    case "dropRoles": S.roleDraft = {}; render(); break;
    case "unselPort": S.portSel = null; render(); break;
    case "reloadPorts": await netSearch(); break;
    case "speedLocal": await speedLocal(); break;
    case "speedNet": await speedNet(); break;
    case "wifiScan": {
      S.wifiNets[d.name] = null; render();
      try {
        const r = await api("GET", `/api/wifi/networks?iface=${encodeURIComponent(d.name)}`);
        S.wifiNets[d.name] = r.networks;
        // the stick runs the own WLAN and cannot search meanwhile: ask only when somebody is connected
        if (r.needPause && !r.clients) await wifiScanPause(d.name);
        else if (r.needPause) confirmDialog(`Für die Suche geht das eigene WLAN etwa 10 Sekunden aus (${r.clients} Gerät(e) verbunden, sie verbinden sich danach von selbst wieder).`,
          "Suchen", () => wifiScanPause(d.name));
      } catch (e) { S.wifiNets[d.name] = []; toast(e.message); }
      render(); break;
    }
    case "saveBlocklist": await setSetting("customBlocklist", document.getElementById("customBlocklist").value); toast("Sperrliste übernommen"); break;
    case "mkdir": {
      const n = prompt("Name des neuen Ordners");
      if (n) { await api("POST", `/api/mkdir?path=${encodeURIComponent((S.path ? S.path + "/" : "") + n)}`).catch(e => toast(e.message)); await loadFiles(S.path); render(); }
      break;
    }
    case "devScan":
      if (feat("devmap")) S.dev = await api("POST", "/api/devices/scan", { ifaces: [...(S.scanNets || [])] }).catch(e => (toast(e.message), S.dev));
      else S.scan = await api("POST", "/api/scan", {}).catch(e => (toast(e.message), S.scan));
      render(); break;
    case "unsel": S.sel = null; S.graph?.select(null); render(); break;
    case "probe": {
      t.disabled = true; toast("Prüfe Ports …");
      try { const r = await api("POST", "/api/devices/probe", { ip: d.ip }); toast(`${r.openPorts.length} offene Ports`); S.dev = await api("GET", "/api/devices"); }
      catch (e) { toast(e.message); }
      render(); break;
    }
    case "wol": await api("POST", "/api/devices/wol", { mac: d.mac, iface: d.iface }).then(() => toast("Magic Packet gesendet")).catch(e => toast(e.message)); break;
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
    default: await routerAct(d.act, t);
  }
});

document.addEventListener("input", ev => {
  if (ev.target.id === "devSearch") {
    S.devFilter = ev.target.value;
    const D = devData(), box = document.getElementById("devlist");
    if (D && box) box.innerHTML = deviceRows(D);
  }
});

document.addEventListener("change", ev => {
  const t = ev.target;
  if (t.dataset.upload !== undefined) return upload([...t.files]);
  if (t.dataset.tetheth) {
    const roles = { ...S.settings.ifaceRoles }, n = t.dataset.tetheth;
    delete roles[n];
    if (t.checked) roles[n] = { role: "lan", ip: freeSubnet(roles, n) };
    setSetting("ifaceRoles", roles).then(() => render()); return;
  }
  if (t.dataset.order !== undefined) { t.blur(); setSetting("uplinkOrder", t.value.split(",")).then(() => render()); return; }
  if (t.dataset.updfile !== undefined) { const f = t.files[0]; t.blur(); if (f) updateFile(f); return; }
  if (t.dataset.vpn !== undefined) { AND?.vpn(t.checked); setTimeout(() => refresh(), 1500); return; }
  if (t.dataset.wiz) { S.wiz[t.dataset.wiz] = t.value; t.blur(); render(); return; }
  if (t.dataset.wizsw) { S.wiz[t.dataset.wizsw] = t.checked; render(); return; }
  if (t.dataset.wizip) { S.wiz.roles[t.dataset.wizip].ip = t.value.trim(); t.blur(); render(); return; }
  if (t.dataset.wizsta) { const [n, f] = t.dataset.wizsta.split(":"); S.wiz.roles[n][f] = t.value; t.blur(); render(); return; }
  if (t.dataset.rolefield) {
    const [n, f] = t.dataset.rolefield.split(":");
    if (f === "role") { t.blur(); assignRole(n, t.value); return; }
    const p = allPorts().find(x => x.name === n);
    if (f === "macmode") { S.roleDraft[n] = { ...eff(p), mac: t.value === "own" ? "own" : t.value }; t.blur(); render(); return; }
    S.roleDraft[n] = { ...eff(p), [f]: f === "mac" ? t.value.trim().toLowerCase() : t.value };
    t.blur(); render(); return;
  }
  if (t.dataset.rule || t.dataset.vpnfile !== undefined || t.dataset.restore !== undefined) { routerChange(t); return; }
  const key = t.dataset.set;
  if (!key) return;
  const v = t.type === "checkbox" ? t.checked : t.type === "number" ? Number(t.value) : t.value;
  t.blur();
  setSetting(key, v);
});

document.addEventListener("keydown", ev => {
  if (ev.key === "Escape" && S.dialog) { S.dialog = null; render(); return; }
  if (ev.key === "Escape" && S.portSel) { S.portSel = null; render(); return; }
  if (ev.key === "Enter" && ev.target.tagName === "INPUT" && (ev.target.dataset.set || ev.target.dataset.rolefield || ev.target.dataset.wiz || ev.target.dataset.wizip || ev.target.dataset.wizsta)) ev.target.blur();
  if (ev.key === "Enter" && (ev.ctrlKey || ev.metaKey) && ev.target.id === "chatText") document.querySelector('[data-act="send"]')?.click();
});

document.addEventListener("submit", async ev => {
  if (["rWifiAdd", "rFwdAdd"].includes(ev.target.id)) { await routerSubmit(ev); return; }
  if (ev.target.id === "tetherWifi") {
    ev.preventDefault();
    const f = new FormData(ev.target);
    try {
      await api("POST", "/api/wifi/connect", { ssid: f.get("ssid"), psk: f.get("psk") });
      S.tetherSsid = ""; ev.target.reset(); toast("Gespeichert, wird verbunden …");
    } catch (e) { toast(e.message); }
    document.activeElement?.blur(); await refresh(true); return;
  }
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
    const want = location.hash.slice(1);
    if (TABS.some(t => t[0] === want && t[3].split(" ").includes(r.role))) S.tab = want;
    S.conv = S.peers = S.chat = S.meshSt = S.users = null; S.chatPeer = null;
    document.activeElement?.blur();
    await refresh(true);
    if (isAdmin() && feat("sites") && S.settings && !S.settings.setupDone && !sessionStorage.getItem("pa.wizShown")) { S.tab = "setup"; sessionStorage.setItem("pa.wizShown", "1"); S.wiz = null; refresh(true); }
    else if (S.tab === "ports") netSearch();
  } catch (e) { document.getElementById("loginErr").textContent = e.message; }
});

// drag & drop upload in the file manager
document.addEventListener("dragover", ev => { if (S.tab === "files") ev.preventDefault(); });
document.addEventListener("drop", ev => { if (S.tab === "files" && !S.files?.readOnly) { ev.preventDefault(); upload([...ev.dataTransfer.files]); } });

// boards without real-time clock: if NTP did not work, take the time of this browser (once per page)
function clockCheck(t) {
  if (!t || t.ntp || S.clockSent || Math.abs(Date.now() / 1000 - t.now) < 120) return;
  S.clockSent = true;
  api("POST", "/api/time", { epoch: Date.now() / 1000 }).then(r => r.set && toast("Uhrzeit von PocketAP gestellt")).catch(() => { });
}

initRouter({ S, api, card, sw, field, esc, toast, render, svg, kv, copyRow, confirmDialog, refresh, fmtSize, lang,
  devLabel: mac => { const h = (S.dev?.hosts || []).find(x => (x.mac || "").toLowerCase() === mac); return h ? devName(h) : ""; },
  setLang: l => { setLang(l); render(); } });

// ------------------------------------------------------------------ start
(async () => {
  applyTheme();
  try {
    [S.info, S.me] = await Promise.all([api("GET", "/api/info"), api("GET", "/api/me")]);
  } catch (e) { $app().innerHTML = `<div class="boot">PocketAP nicht erreichbar</div>`; return; }
  if (!localStorage.getItem("pa.style") && S.me.theme) { theme.style = S.me.theme; theme.mode = S.me.themeMode; applyTheme(); }
  if (S.me.role === "files") S.tab = "files";
  if (S.me.role === "user") S.tab = feat("mesh") ? "mesh" : "files";
  const h = location.hash.slice(1);
  if (TABS.some(t => t[0] === h)) S.tab = h;
  render();
  await refresh(true);
  if (isAdmin() && feat("sites") && S.settings && !S.settings.setupDone && !sessionStorage.getItem("pa.wizShown") && !h) { S.tab = "setup"; sessionStorage.setItem("pa.wizShown", "1"); refresh(true); }
  else if (S.tab === "ports") netSearch();
  setInterval(() => { if (!document.hidden && !S.dialog) refresh(); }, 2500);
})();
