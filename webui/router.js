// Travel-router pages of the web GUI (Linux): Unterwegs (internet, login page, clock, known WLANs, VPN, remote
// access), Regeln (guest WLAN, devices, data, DNS, ports, UPnP, QoS, Tor) and System (HTTPS, backup, LEDs, button,
// notifications, extra programs). app.js hands in its building blocks with initRouter().
let C = null;
export function initRouter(ctx) { C = ctx; }

const sel = (key, label, value, opts) => `<label class="field"><span>${C.esc(label)}</span><select class="in" data-set="${key}">
  ${opts.map(([v, l]) => `<option value="${C.esc(v)}" ${v === value ? "selected" : ""}>${C.esc(l)}</option>`).join("")}</select></label>`;
const mb = b => b == null ? "–" : C.fmtSize(b);
const ago = t => { const s = Math.max(0, Date.now() / 1000 - t); return s < 90 ? `${Math.round(s)} s` : s < 5400 ? `${Math.round(s / 60)} min` : `${Math.round(s / 3600)} h`; };
const tool = (pkg, what) => {
  const T = C.S.travel?.tools || {};
  if (T[pkg]) return "";
  const busy = C.S.travel?.jobs?.[pkg] && Date.now() / 1000 - C.S.travel.jobs[pkg] < 300;
  return `<div class="row warnbox"><div class="grow small">${C.esc(what)} braucht das Programm <b>${C.esc(pkg)}</b>.</div>
    <button class="btn outline" data-act="rInstall" data-name="${C.esc(pkg)}" ${busy ? "disabled" : ""}>${busy ? "Wird installiert …" : "Installieren"}</button></div>`;
};

// ------------------------------------------------------------------ status banner (Start + Netzwerk)
// The address must stay http: a login page can only step in front of an unencrypted page.
const LOGIN_URL = "http://neverssl.com";

/** WLAN with a login page: a notice above every page until PocketAP is online. */
export function loginBar() {
  const n = C.S.status?.net, L = C.S.login;
  if (n?.state !== "captive" || C.S.status.state !== "RUNNING") { C.S.login = null; return ""; }
  const name = n.ssid ? ` ‚${n.ssid}‘` : "";
  const open = `<a class="btn" id="loginLink" href="${LOGIN_URL}" target="_blank" rel="noopener">Anmeldeseite öffnen</a>`;
  return `<section class="loginbar" role="alert"><span class="pico">${C.svg("lock")}</span><div class="grow">
    <b>Anmeldung im WLAN${C.esc(name)} nötig.</b> <span>Öffne ${LOGIN_URL} und bestätige dort die Nutzung. Danach hast du Internet.</span>
    <div class="row wrap">${!L ? `<button class="btn" data-act="loginNow">Jetzt anmelden</button>` : L === "wait" ? `<button class="btn" disabled>Einen Moment …</button>` : open}
      <span class="mono sel" id="loginUrl">${LOGIN_URL}</span><button class="icon" data-copy="${LOGIN_URL}" title="Adresse kopieren">${C.svg("copy")}</button>
      <button class="btn text" data-act="rNetCheck">Neu prüfen</button></div>
    ${L === "wait" ? `<div class="small">Dieser Computer übernimmt gerade die Verbindung von PocketAP (bis zu 1 Minute), dann öffnet sich die Seite.</div>` : ""}
    ${L === "blocked" ? `<div class="small">Der Browser hat das Fenster blockiert – auf den Knopf klicken.</div>` : ""}</div></section>`;
}

/** PocketAP gives this computer the router first (a PC on the USB cable has none before), then the page opens. */
async function loginNow() {
  const S = C.S, sleep = ms => new Promise(r => setTimeout(r, ms));
  S.login = "wait"; C.render();
  try { await C.api("POST", "/api/login/page"); } catch (e) { S.login = null; C.toast(e.message); C.render(); return; }
  let ready = false;
  for (const end = Date.now() + 100000; Date.now() < end && S.login === "wait";) {
    // the USB network goes off for two seconds meanwhile: errors are normal
    try { const r = await Promise.race([C.api("GET", "/api/login/page"), sleep(4000).then(() => ({}))]); if (r.ready) { ready = true; break; } } catch { /* try again */ }
    await sleep(1000);
  }
  if (S.login !== "wait") return;
  const w = window.open(LOGIN_URL, "_blank");
  if (w) { try { w.opener = null; } catch { /* other origin */ } }
  S.login = w ? "open" : "blocked"; C.render();
}

export function netBanner() {
  const n = C.S.status?.net;
  if (!n || C.S.status.state !== "RUNNING") return "";
  if (n.state === "captive") return "";   // loginBar, on every page
  const nc = C.S.status?.netcheck;
  if (nc?.stage >= 3 && C.S.tab !== "travel") {
    return `<section class="card banner ${nc.stage >= 4 ? "bad" : "warn"}"><div class="row"><span class="pico">${C.svg("shield")}</span>
      <div class="grow"><b>Unsicheres Netz – Risiko ${nc.stage >= 4 ? "sehr hoch" : "hoch"}</b><div class="small">Unter „Unterwegs“ steht, was passiert ist und was hilft (z. B. VPN).</div></div>
      <button class="btn text" data-tab="travel">Ansehen</button></div></section>`;
  }
  if (n.state === "offline" && C.S.status.upstream !== "offline") {
    return `<section class="card banner"><div class="row"><span class="pico">${C.svg("unlink")}</span><div class="grow"><b>Kein Internet</b>
      <div class="small dim">Verbunden, aber das Internet antwortet nicht${C.S.settings?.knownWifis?.length ? " – PocketAP versucht die bekannten WLANs" : ""}.</div></div>
      <button class="btn text" data-act="rNetCheck">Neu prüfen</button></div></section>`;
  }
  return "";
}

// ------------------------------------------------------------------ Unterwegs
export function travelView() {
  const s = C.S.settings, st = C.S.status || {}, T = C.S.travel || {};
  if (!s) return C.card("", `<div class="dim">Lade …</div>`);
  const n = st.net || {};
  const nTxt = { online: ["Internet erreichbar", "good"], captive: ["Login-Seite wartet", "warn"], offline: ["Kein Internet", "bad"], unknown: ["Wird geprüft …", "dim"] }[n.state] || ["–", "dim"];
  let h = netBanner();
  h += C.card("Internet", `${C.kv("Zustand", `<span class="${nTxt[1]}">${nTxt[0]}</span>`)}${C.kv("Uplink", C.esc(st.upstream || "–"))}
    ${Object.entries(st.uplinkWifi || {}).map(([i, w]) => C.kv(`WLAN ${C.esc(i)}`, `„${C.esc(w)}“ (aus der Liste)`)).join("")}
    ${n.checked ? C.kv("Geprüft vor", ago(n.checked)) : ""}
    ${C.sw("uplinkPriority", "Kabel vor WLAN vor Mobilfunk", "Mehrere Uplinks: Ethernet zuerst, dann WLAN, dann Handy per USB oder LTE-Stick", s.uplinkPriority)}
    <button class="btn outline" data-act="rNetCheck">Jetzt prüfen</button>`, { icon: "globe" });
  h += securityCard(s, T.netcheck || {}, T);
  h += clockCard(s, st.time || T.time);
  h += wifiListCard(s);
  h += vpnCard(s, st, T);
  h += remoteCard(s, T);
  return h;
}

// ------------------------------------------------------------------ network security + risk
const LV = { ok: ["✓", "good"], info: ["i", "dim"], warn: ["!", "warn"], bad: ["✕", "bad"] };
const STAGE_CLS = { 1: "good", 2: "warn", 3: "warn", 4: "bad" };
const NEED_CLS = { "nötig": "bad", "empfohlen": "warn", "optional": "dim", "aktiv": "good", "nicht nötig": "dim" };
const ADVICE = { vpn: "VPN", kill: "Kill-Switch", dot: "Verschlüsseltes DNS", shield: "Im fremden Netz sperren", tor: "Tor" };

function securityCard(s, nc, T) {
  const r = nc.risk, up = nc.uplink || {};
  const running = nc.running || C.S.ncBusy;
  let h = "";
  if (!up.iface && !running) {
    h += `<div class="dim small">Kein fremdes Netz verbunden – nichts zu prüfen.</div>`;
  } else if (!r) {
    h += `<div class="dim small">${running ? "Wird geprüft …" : "Noch nicht geprüft."}</div>`;
  } else {
    const bar = [1, 2, 3, 4].map(i => `<i class="${i <= r.stage ? STAGE_CLS[r.stage] : ""}"></i>`).join("");
    h += `<div class="risk"><div class="riskbar">${bar}</div>
      <div><b class="${STAGE_CLS[r.stage]}">Risiko: ${C.esc(r.label)}</b> <span class="dim small">(Stufe ${r.stage} von 4)</span></div>
      <div class="small">${C.esc(r.text)}</div>
      ${r.protected < r.stage ? `<div class="small good">Mit deinem Schutz: ${C.esc(r.protectedLabel)}</div>` : ""}</div>`;
    h += C.kv("Netz", C.esc(up.ssid ? `„${up.ssid}“ (${up.iface})` : up.iface || "–") + (nc.known ? ` <span class="chip tiny">bekannt</span>` : ""));
    h += `<div class="nclist">${nc.items.map(i => `<div class="ncitem"><span class="ncl ${LV[i.level][1]}">${LV[i.level][0]}</span>
      <div class="grow"><b>${C.esc(i.title)}</b>${i.text ? `<div class="small dim">${C.esc(i.text)}</div>` : ""}</div></div>`).join("")}</div>`;
    h += `<div class="colh" style="margin-top:12px">Was du brauchst</div><div class="nclist">${r.advice.map(a => {
      const act = a.need !== "aktiv" && a.need !== "nicht nötig" ? adviceBtn(a.id, s, T) : "";
      return `<div class="ncitem"><span class="chip tiny ${NEED_CLS[a.need]}">${C.esc(a.need)}</span>
        <div class="grow"><b>${ADVICE[a.id]}</b><div class="small dim">${C.esc(a.text)}</div>${act ? `<div>${act}</div>` : ""}</div></div>`;
    }).join("")}</div>`;
    if (nc.checked) h += `<div class="small dim">Geprüft vor ${ago(nc.checked)} · wird alle 30 min und bei jedem neuen Netz wiederholt, die Router-Adresse alle 30 s.</div>`;
  }
  h += sel("uplinkShield", "PocketAP aus dem fremden Netz sperren (Web-GUI, HTTPS, Dateien)", s.uplinkShield, [
    ["auto", "Automatisch (offenes WLAN, Login-Seite, unbekannter Standort)"], ["on", "Immer sperren"], ["off", "Nie sperren"]]);
  h += `<button class="btn outline" data-act="rNcRun" ${running ? "disabled" : ""}>${running ? "Prüft …" : "Jetzt prüfen"}</button>`;
  return C.card("Netzwerk-Sicherheit", h, { icon: "shield" });
}

function adviceBtn(id, s, T) {
  const b = (v, l) => `<button class="btn text tiny" data-act="rAdvice" data-k="${id}" data-v="${v}">${l}</button>`;
  if (id === "vpn") return T.vpnConfig?.[s.vpnType] ? b("on", "Einschalten") : `<span class="small dim">erst VPN-Datei hochladen</span>`;
  if (id === "kill") return s.vpnEnabled ? b("on", "Einschalten") : "";
  if (id === "dot") return b("on", "Einschalten");
  if (id === "shield") return b("on", "Sperren");
  return "";
}

function clockCard(s, t) {
  if (!t) return "";
  const diff = Math.round(Date.now() / 1000 - t.now);
  const zones = ["", "Europe/Zurich", "Europe/Berlin", "Europe/Vienna", "Europe/London", "Europe/Paris", "Europe/Rome", "Europe/Madrid",
    "Europe/Lisbon", "Europe/Athens", "Europe/Istanbul", "America/New_York", "America/Chicago", "America/Los_Angeles", "Asia/Dubai",
    "Asia/Bangkok", "Asia/Tokyo", "Australia/Sydney", "UTC"];
  const mine = Intl.DateTimeFormat().resolvedOptions().timeZone;
  if (mine && !zones.includes(mine)) zones.push(mine);
  return C.card("Uhrzeit", `${C.kv("Uhrzeit von PocketAP", new Date(t.now * 1000).toLocaleString())}
    ${C.kv("Abgleich", t.ntp ? `<span class="good">NTP synchron</span>` : `<span class="warn">NTP nicht synchron</span>`)}
    ${Math.abs(diff) > 60 ? `<div class="warn small">Weicht ${Math.abs(diff)} s von diesem Gerät ab.</div>` : ""}
    ${sel("timezone", "Zeitzone", s.timezone, zones.map(z => [z, z || `System (${t.timezone || "?"})`]))}
    <div class="row wrap"><button class="btn outline" data-act="rTime">Zeit von diesem Gerät übernehmen</button></div>
    <div class="dim small">Boards ohne Uhr-Batterie (BeagleBone) holen die Zeit per NTP, sonst aus dem Internet oder von deinem Browser – ohne richtige Zeit scheitern HTTPS, VPN und Updates.</div>`, { icon: "help" });
}

function wifiListCard(s) {
  const list = s.knownWifis || [];
  const rows = list.map((w, i) => `<div class="row"><span class="dim mono">${i + 1}</span><div class="grow"><b>${C.esc(w.ssid)}</b>
      <div class="dim small">${w.psk ? "mit Passwort" : "offen"}</div></div>
      <button class="icon" data-act="rWifiUp" data-i="${i}" title="Nach oben" ${i ? "" : "disabled"}>${C.svg("down", "sm").replace("<svg", '<svg style="transform:rotate(180deg)"')}</button>
      <button class="icon" data-act="rWifiDel" data-i="${i}" title="Entfernen" style="color:var(--bad)">${C.svg("del")}</button></div>`).join("");
  return C.card("Bekannte WLANs", `<div class="dim small">Für „Mit WLAN verbinden“: Ist das WLAN weg oder ohne Internet, nimmt PocketAP das nächste bekannte WLAN in Reichweite (Reihenfolge = Vorrang). Neue WLANs kommen von selbst dazu.</div>
    ${rows || `<div class="dim" style="margin:8px 0">Noch keine.</div>`}
    <div class="sep"></div>
    <form id="rWifiAdd" class="row wrap"><input class="in grow" name="ssid" placeholder="WLAN-Name" maxlength="32" required>
      <input class="in grow" name="psk" placeholder="Passwort (leer = offen)" type="password" maxlength="63">
      <button class="btn" type="submit">Hinzufügen</button></form>`, { icon: "wifi" });
}

function vpnCard(s, st, T) {
  const v = st.vpn, cfg = T.vpnConfig || {};
  const state = !s.vpnEnabled ? ["Aus", "dim"] : !v ? ["–", "dim"] : v.ok ? ["Verbunden", "good"] : v.state === "error" ? ["Fehler", "bad"] : ["Verbindet …", "warn"];
  let b = `${C.kv("VPN", `<span class="${state[1]}">${state[0]}</span>`)}
    ${v?.error ? `<div class="bad small">${C.esc(v.error)}</div>` : ""}
    ${v?.handshake ? C.kv("Letzter Handshake", `vor ${ago(v.handshake)}`) : ""}
    ${sel("vpnType", "Art", s.vpnType, [["wireguard", "WireGuard"], ["openvpn", "OpenVPN"]])}
    ${tool(s.vpnType === "wireguard" ? "wireguard-tools" : "openvpn", s.vpnType === "wireguard" ? "WireGuard" : "OpenVPN")}
    <div class="row wrap"><label class="btn outline">${C.svg("file", "sm")} ${s.vpnType === "wireguard" ? ".conf" : ".ovpn"}-Datei hochladen<input type="file" data-vpnfile hidden accept=".conf,.ovpn,.txt"></label>
      <span class="small ${cfg[s.vpnType] ? "good" : "dim"}">${cfg[s.vpnType] ? "Konfiguration vorhanden" : "Noch keine Konfiguration"}</span></div>`;
  if (s.vpnType === "openvpn") b += `${C.field("vpnUser", "Benutzer (falls verlangt)", s.vpnUser, "text", 'autocomplete="off"')}${C.field("vpnPass", "Passwort", s.vpnPass, "password", 'autocomplete="new-password"')}`;
  b += C.sw("vpnEnabled", "VPN für alle Geräte", "Der ganze Verkehr der Geräte geht verschlüsselt durch das VPN", s.vpnEnabled, !cfg[s.vpnType]);
  b += C.sw("vpnKill", "Kill-Switch", "Ohne VPN kein Internet – nichts geht ungeschützt raus (offen, solange eine Login-Seite wartet)", s.vpnKill);
  b += `<div class="dim small">Befehle in der Datei (PostUp, up, script-security …) werden entfernt. DNS läuft mit VPN ebenfalls durch den Tunnel.</div>`;
  return C.card("VPN", b, { icon: "lock" });
}

function remoteCard(s, T) {
  const R = T.remote || {}, tl = R.tools || {};
  let b = `<div class="dim small">Von unterwegs auf PocketAP (und die Geräte dahinter) zugreifen, ohne Ports zu öffnen.</div>`;
  b += C.sw("tailscaleEnabled", "Tailscale", tl.tailscale ? "PocketAP meldet seine Netze als Routen an" : "Nicht installiert: curl -fsSL https://tailscale.com/install.sh | sh", s.tailscaleEnabled, !tl.tailscale);
  if (s.tailscaleEnabled) {
    b += C.field("tailscaleKey", "Auth-Key (optional, sonst Login-Link)", s.tailscaleKey, "password", 'autocomplete="off"');
    const t = R.tailscale || {};
    if (t.login) b += `<a class="btn outline" href="${C.esc(t.login)}" target="_blank" rel="noopener">Bei Tailscale anmelden</a>`;
    if (t.state) b += C.kv("Zustand", C.esc(t.state)) + (t.ips?.length ? C.kv("Adresse", C.esc(t.ips.join(", "))) : "");
    if (t.error) b += `<div class="bad small">${C.esc(t.error)}</div>`;
  }
  b += `<div class="sep"></div>` + C.field("zerotierNetwork", tl.zerotier ? "ZeroTier-Netzwerk-ID (16 Zeichen, leer = keins)" : "ZeroTier (nicht installiert: curl -s https://install.zerotier.com | bash)", s.zerotierNetwork, "text", `maxlength="16" ${tl.zerotier ? "" : "disabled"}`);
  if (R.zerotier) b += C.kv("Zustand", C.esc(R.zerotier.status || "–")) + (R.zerotier.ips?.length ? C.kv("Adresse", C.esc(R.zerotier.ips.join(", "))) : "");
  return C.card("Fernzugriff", b, { icon: "globe" });
}

// ------------------------------------------------------------------ Regeln
export function rulesView() {
  const s = C.S.settings, st = C.S.status || {}, T = C.S.travel || {};
  if (!s) return C.card("", `<div class="dim">Lade …</div>`);
  let h = guestCard(s, st);
  h += devicesCard(s, st, T);
  h += usageCard(s, st, T);
  h += dnsCard(s, st, T);
  h += portsCard(s);
  h += C.card("Datenverkehr", `${C.sw("qosEnabled", "Videocalls flüssig halten (QoS)", "Verteilt die Leitung fair, wenn jemand gross lädt (cake). Werte etwas unter dem Speedtest-Ergebnis eintragen", s.qosEnabled)}
    ${s.qosEnabled ? `${C.field("qosDown", "Download in Mbit/s", s.qosDown, "number", 'min="0" max="10000"')}${C.field("qosUp", "Upload in Mbit/s", s.qosUp, "number", 'min="0" max="10000"')}${tool("iproute2", "QoS")}` : ""}
    <div class="sep"></div>
    ${C.sw("torEnabled", "Alle Geräte über Tor", "Anonym surfen – Webseiten laden deutlich langsamer, IPv6 und UDP (ausser DNS) gehen dann nicht", s.torEnabled)}
    ${s.torEnabled ? tool("tor", "Tor") + (st.tor ? C.kv("Tor", `${st.tor.progress}% verbunden`) : "") : ""}`, { icon: "bolt" });
  return h;
}

function guestCard(s, st) {
  const g = st.ap?.guest;
  let b = C.sw("guestEnabled", "Gäste-WLAN", "Zweites WLAN nur mit Internet: kein Zugriff auf Dateien, Web-GUI und deine Geräte; Gäste sehen sich nicht", s.guestEnabled);
  if (s.guestEnabled) {
    b += C.field("guestSsid", "Name", s.guestSsid, "text", 'maxlength="32"') + C.field("guestPassphrase", "Passwort (min. 8 Zeichen)", s.guestPassphrase, "text", 'minlength="8" maxlength="63"')
      + C.field("guestIp", "Netz der Gäste", s.guestIp, "text", 'maxlength="18"');
    b += st.ap?.guestError ? `<div class="bad small">${C.esc(st.ap.guestError)}</div>` : g ? `<div class="good small">Aktiv: „${C.esc(g.ssid)}“</div>` + (window.qrcode ? `<div class="qr small">${guestQr(g)}</div>` : "") : "";
  }
  b += `<div class="sep"></div>${C.sw("apIsolate", "Geräte im eigenen WLAN trennen", "Geräte sehen sich gegenseitig nicht (Hotelzimmer mit Fremden)", s.apIsolate)}`;
  return C.card("Gäste", b, { icon: "users" });
}

function guestQr(g) {
  try {
    const q = window.qrcode(0, "M");
    const e = v => v.replace(/([\\;,:"])/g, "\\$1");
    q.addData(`WIFI:T:WPA;S:${e(g.ssid)};P:${e(g.passphrase)};;`); q.make();
    return q.createSvgTag({ cellSize: 4, margin: 2, scalable: true });
  } catch (_) { return ""; }
}

function devicesCard(s, st, T) {
  const rules = s.deviceRules || [];
  const clients = st.ap?.clientList || [];
  const blocked = new Set(T.blocked || []);
  const usage = Object.fromEntries((T.usage?.devices || []).map(d => [d.mac, d]));
  const macs = [...new Set([...rules.map(r => r.mac), ...clients.map(c => (c.mac || "").toLowerCase()).filter(Boolean)])];
  const name = m => rules.find(r => r.mac === m)?.name || clients.find(c => (c.mac || "").toLowerCase() === m)?.name || C.devLabel(m) || usage[m]?.name || m;
  const rows = macs.map(m => {
    const r = rules.find(x => x.mac === m) || { mac: m };
    const on = clients.some(c => (c.mac || "").toLowerCase() === m);
    return `<div class="devrule"><div class="row"><div class="grow"><b>${C.esc(name(m))}</b> ${on ? `<span class="chip tiny">online</span>` : ""} ${blocked.has(m) ? `<span class="chip tiny bad">gesperrt</span>` : ""}
        <div class="dim small mono">${C.esc(m)}${usage[m] ? ` · heute ${mb(usage[m].day)}` : ""}</div></div>
      <label class="switch" title="Internet sperren"><input type="checkbox" data-rule="${C.esc(m)}:block" ${r.block ? "checked" : ""}><span></span></label></div>
      <div class="row wrap small"><span class="dim">Ohne Internet von</span><input class="in tiny" type="time" data-rule="${C.esc(m)}:from" value="${C.esc(r.from || "")}">
        <span class="dim">bis</span><input class="in tiny" type="time" data-rule="${C.esc(m)}:to" value="${C.esc(r.to || "")}">
        <span class="dim">Limit/Tag</span><input class="in tiny" type="number" min="0" data-rule="${C.esc(m)}:limitMb" value="${r.limitMb || ""}" placeholder="MB">
        ${rules.find(x => x.mac === m) ? `<button class="icon" data-act="rRuleDel" data-mac="${C.esc(m)}" title="Regel löschen" style="color:var(--bad)">${C.svg("del")}</button>` : ""}</div></div>`;
  }).join("");
  return C.card("Geräte sperren", `<div class="dim small">Einzelne Geräte vom Internet trennen, zu bestimmten Zeiten (z. B. 20:00–07:00) oder ab einem Tageslimit. Das Gerät bleibt im WLAN.</div>
    ${rows || `<div class="dim" style="margin:8px 0">Keine Geräte verbunden.</div>`}`, { icon: "shield" });
}

function usageCard(s, st, T) {
  const t = T.usage?.total || st.usage || {};
  const devs = (T.usage?.devices || []).slice(0, 12);
  const lim = s.dataLimitMb;
  const pct = lim ? Math.min(100, Math.round((t.month || 0) / (lim * 1e6) * 100)) : 0;
  return C.card("Datenverbrauch", `${C.kv("Heute", mb(t.day))}${C.kv("Dieser Monat", mb(t.month))}
    ${lim ? `<div class="meter"><i style="width:${pct}%" class="${pct >= 100 ? "bad" : pct > 80 ? "warn" : ""}"></i></div><div class="dim small">${pct}% von ${lim} MB</div>` : ""}
    ${C.field("dataLimitMb", "Warnung ab (MB pro Monat, 0 = aus)", s.dataLimitMb, "number", 'min="0"')}
    ${C.sw("usagePerDevice", "Verbrauch pro Gerät messen", "Braucht Zähler in der Firewall: die schnelle Weiterleitung ist dann aus. Bei einem Tageslimit automatisch an", s.usagePerDevice)}
    ${devs.length ? `<div class="sep"></div>` + devs.map(d => C.kv(d.name || d.mac, `${mb(d.month)} <span class="dim">(heute ${mb(d.day)})</span>`)).join("") : ""}`, { icon: "list" });
}

function dnsCard(s, st, T) {
  const mode = { auto: "vom Uplink", custom: "eigene Server", dot: "verschlüsselt (DNS über TLS)", vpn: "durch das VPN", captive: "vom Uplink (Login-Seite)" }[st.dns] || "–";
  return C.card("DNS", `${C.kv("Gerade", C.esc(mode))}
    ${sel("dnsMode", "Namensauflösung", s.dnsMode, [["auto", "Automatisch (vom Uplink / VPN)"], ["custom", "Eigene DNS-Server"], ["dot", "Verschlüsselt (DNS über TLS)"]])}
    ${s.dnsMode === "custom" ? C.field("dnsServers", "Server (Komma-getrennt, z. B. 9.9.9.9, 1.1.1.1)", s.dnsServers) : ""}
    ${s.dnsMode === "dot" ? sel("dnsProvider", "Anbieter", s.dnsProvider, [["quad9", "Quad9 (Schweiz, filtert Schadseiten)"], ["cloudflare", "Cloudflare"], ["mullvad", "Mullvad"], ["google", "Google"]]) + tool("stubby", "DNS über TLS") : ""}
    ${C.sw("dnsForce", "DNS erzwingen", "Geräte mit eigenem DNS-Server werden zu PocketAP umgeleitet – der Werbeblocker lässt sich nicht umgehen", s.dnsForce)}
    <div class="dim small">Solange eine Login-Seite wartet, nutzt PocketAP kurz das DNS des WLANs, sonst lädt die Login-Seite nicht.</div>`, { icon: "search" });
}

function portsCard(s) {
  const list = s.portForwards || [];
  const rows = list.map((f, i) => `<div class="row"><div class="grow"><b>${C.esc(f.name || `Port ${f.port}`)}</b>
      <div class="dim small mono">${f.proto.toUpperCase()} ${f.port} → ${C.esc(f.ip)}:${f.toPort || f.port}</div></div>
      <button class="icon" data-act="rFwdDel" data-i="${i}" title="Löschen" style="color:var(--bad)">${C.svg("del")}</button></div>`).join("");
  return C.card("Port-Weiterleitung", `<div class="dim small">Verbindungen von aussen (Uplink) an ein Gerät im PocketAP-Netz, z. B. Spielkonsole oder Server. Im Hotel-WLAN meist wirkungslos.</div>
    ${rows}
    <form id="rFwdAdd" class="fwdform"><input class="in" name="name" placeholder="Name" maxlength="40">
      <select class="in" name="proto"><option value="tcp">TCP</option><option value="udp">UDP</option><option value="both">TCP+UDP</option></select>
      <input class="in" name="port" type="number" min="1" max="65535" placeholder="Port aussen" required>
      <input class="in" name="ip" placeholder="Gerät (IP)" required>
      <input class="in" name="toPort" type="number" min="0" max="65535" placeholder="Port innen">
      <button class="btn" type="submit">Hinzufügen</button></form>
    <div class="sep"></div>
    ${C.sw("upnpEnabled", "UPnP / NAT-PMP", "Geräte (Konsolen) öffnen ihre Ports selbst – nur aus den eigenen Netzen, Ports ab 1024", s.upnpEnabled)}
    ${s.upnpEnabled ? tool("miniupnpd-nftables", "UPnP") : ""}`, { icon: "ports" });
}

// ------------------------------------------------------------------ System
export function systemView() {
  const s = C.S.settings, T = C.S.travel || {};
  if (!s) return C.card("", `<div class="dim">Lade …</div>`);
  const host = location.hostname.includes(":") ? `[${location.hostname}]` : location.hostname;
  let h = C.card("HTTPS", `${C.field("httpsPort", "Port für HTTPS (0 = aus, Änderung startet neu)", s.httpsPort, "number", 'min="0" max="65535"')}
    ${s.httpsPort ? `<a class="btn outline" href="https://${C.esc(host)}:${s.httpsPort}/" target="_blank" rel="noopener">Web-GUI über HTTPS öffnen</a>
      ${T.https?.fingerprint ? `<div class="dim small">Eigenes Zertifikat (der Browser warnt einmal). Fingerabdruck SHA-256:</div><div class="mono small" style="word-break:break-all">${C.esc(T.https.fingerprint)}</div>` : ""}` : ""}
    <div class="dim small">Das Zertifikat entsteht auf dem Gerät selbst und verlässt es nie.</div>`, { icon: "lock" });
  h += C.card("Sicherung", `<div class="dim small">Alle Einstellungen, Benutzer und VPN-Dateien als Datei – zum Umziehen auf ein anderes Gerät. Enthält Passwörter: gut aufbewahren.</div>
    <div class="row wrap"><a class="btn outline" href="/api/backup" download>${C.svg("down", "sm")} Sicherung herunterladen</a>
      <label class="btn outline">${C.svg("file", "sm")} Sicherung einspielen<input type="file" data-restore hidden accept=".json"></label></div>
    <div class="sep"></div>
    <button class="btn danger" data-act="rReset">Werkseinstellungen</button>
    <div class="dim small">Alles zurück auf Anfang, neue WLAN- und Freigabe-Passwörter. Das Admin-Passwort bleibt.</div>`, { icon: "folder" });
  h += C.card("LEDs und Knopf", `${C.sw("ledStatus", "Status auf den LEDs", T.leds?.length ? "USR1 Internet (blinkt: Login-Seite) · USR2 eigenes WLAN (blinkt: Notfall-WLAN) · USR3 VPN" : "Keine Status-LEDs gefunden (BeagleBone: USR0–3)", s.ledStatus)}
    ${C.field("buttonGpio", "Taster an GPIO (Chip:Leitung, z. B. 1:16 – leer = keiner)", s.buttonGpio, "text", 'maxlength="7" placeholder="1:16"')}
    <div class="dim small">Taster gegen Masse: kurz drücken = Notfall-WLAN sofort · 10 Sekunden = Netzwerk zurück auf automatisch.</div>`, { icon: "bulb" });
  h += C.card("Benachrichtigungen", `${C.field("ntfyUrl", "ntfy-Adresse (z. B. https://ntfy.sh/mein-geheimes-thema)", s.ntfyUrl, "url", 'maxlength="200"')}
    <div class="row wrap"><button class="btn outline" data-act="rNotifyTest" ${s.ntfyUrl ? "" : "disabled"}>Test senden</button></div>
    <div class="dim small">Nachricht aufs Handy (App ntfy): Internet weg oder wieder da, Login-Seite, Datenlimit, Notfall-WLAN.</div>`, { icon: "send" });
  const T2 = T.tools || {};
  const pk = [["wireguard-tools", "WireGuard-VPN"], ["openvpn", "OpenVPN"], ["stubby", "DNS über TLS"], ["tor", "Tor"], ["miniupnpd-nftables", "UPnP"], ["iproute2", "QoS (tc)"]];
  h += C.card("Zusatzprogramme", pk.map(([p, l]) => `<div class="row"><div class="grow">${C.esc(l)} <span class="dim small mono">${p}</span></div>
      ${T2[p] ? `<span class="good small">installiert</span>` : `<button class="btn outline" data-act="rInstall" data-name="${p}">Installieren</button>`}</div>`).join("")
    + `<div class="dim small">Installiert über apt (braucht Internet).</div>`, { icon: "cube" });
  h += C.card("Sprache", `<div class="chips"><button class="chip ${C.lang() === "de" ? "on" : ""}" data-act="rLang" data-lang="de">Deutsch</button>
    <button class="chip ${C.lang() === "en" ? "on" : ""}" data-act="rLang" data-lang="en">English</button></div>`, { icon: "globe" });
  return h;
}

// ------------------------------------------------------------------ actions
async function save(values) {
  try {
    const r = await C.api("POST", "/api/settings", values);
    C.S.settings = r.settings;
    if (Object.keys(values).some(k => !r.changed.includes(k) && JSON.stringify(r.settings[k]) !== JSON.stringify(values[k]))) C.toast("Ungültiger Wert");
  } catch (e) { C.toast(e.message); }
  C.render();
}

export async function routerAct(act, t) {
  const S = C.S, s = S.settings;
  switch (act) {
    case "loginNow": await loginNow(); return true;
    case "rNetCheck": C.toast("Prüfe Internet …"); try { S.status.net = await C.api("POST", "/api/internet/check"); } catch (e) { C.toast(e.message); } C.render(); return true;
    case "rNcRun":
      S.ncBusy = true; C.render();
      try { await C.api("POST", "/api/netcheck"); } catch (e) { C.toast(e.message); }
      for (let i = 0; i < 15; i++) {
        await new Promise(r => setTimeout(r, 2000));
        try { const nc = await C.api("GET", "/api/netcheck"); if (S.travel) S.travel.netcheck = nc; if (!nc.running) break; } catch { break; }
      }
      S.ncBusy = false; C.refresh(true); return true;
    case "rAdvice": {
      const v = { vpn: { vpnEnabled: true }, kill: { vpnKill: true }, dot: { dnsMode: "dot" }, shield: { uplinkShield: "on" } }[t.dataset.k];
      if (v) { await save(v); C.toast("Eingeschaltet – neu prüfen, sobald es läuft"); }
      return true;
    }
    case "rTime": try { const r = await C.api("POST", "/api/time", { epoch: Date.now() / 1000 }); C.toast(r.set ? "Uhrzeit gestellt" : "Uhrzeit stimmt schon (oder NTP ist synchron)"); } catch (e) { C.toast(e.message); } C.refresh(true); return true;
    case "rWifiUp": { const l = [...s.knownWifis], i = +t.dataset.i; [l[i - 1], l[i]] = [l[i], l[i - 1]]; await save({ knownWifis: l }); return true; }
    case "rWifiDel": { const l = s.knownWifis.filter((_, i) => i !== +t.dataset.i); await save({ knownWifis: l }); return true; }
    case "rFwdDel": await save({ portForwards: s.portForwards.filter((_, i) => i !== +t.dataset.i) }); return true;
    case "rRuleDel": await save({ deviceRules: s.deviceRules.filter(r => r.mac !== t.dataset.mac) }); return true;
    case "rInstall": try { await C.api("POST", "/api/packages/install", { name: t.dataset.name }); C.toast(`${t.dataset.name} wird installiert …`); } catch (e) { C.toast(e.message); } C.refresh(true); return true;
    case "rNotifyTest": try { const r = await C.api("POST", "/api/notify/test"); C.toast(r.ok ? "Gesendet" : "Senden fehlgeschlagen (Log)"); } catch (e) { C.toast(e.message); } return true;
    case "rLang": C.setLang(t.dataset.lang); return true;
    case "rReset":
      C.confirmDialog("Alle Einstellungen zurücksetzen? Neue WLAN-Passwörter – das Admin-Passwort bleibt.", "Zurücksetzen", async () => {
        try { await C.api("POST", "/api/reset", { confirm: "RESET" }); C.toast("Zurückgesetzt – PocketAP startet neu"); } catch (e) { C.toast(e.message); }
      });
      C.render(); return true;
  }
  return false;
}

export async function routerChange(t) {
  const S = C.S, s = S.settings;
  if (t.dataset.rule) {
    const [mac, f] = t.dataset.rule.split(/:(?=[a-zA-Z]+$)/);
    const rules = (s.deviceRules || []).map(r => ({ ...r }));
    let r = rules.find(x => x.mac === mac);
    if (!r) { r = { mac, name: (S.status?.ap?.clientList || []).find(c => (c.mac || "").toLowerCase() === mac)?.name?.slice(0, 40) || "" }; rules.push(r); }
    if (f === "block") r.block = t.checked;
    else if (f === "limitMb") r.limitMb = Math.max(0, Math.round(Number(t.value) || 0));
    else r[f] = t.value;
    if (f === "from" && r.from && !r.to) r.to = "07:00";
    if (f === "to" && r.to && !r.from) r.from = "20:00";
    if (!r.from || !r.to) { delete r.from; delete r.to; }
    t.blur();
    await save({ deviceRules: rules });
    return true;
  }
  if (t.dataset.vpnfile !== undefined) {
    const f = t.files[0]; if (!f) return true;
    try { await C.api("POST", "/api/vpn/config", { type: s.vpnType, text: await f.text() }); C.toast("VPN-Datei gespeichert"); } catch (e) { C.toast(e.message); }
    t.value = ""; C.refresh(true); return true;
  }
  if (t.dataset.restore !== undefined) {
    const f = t.files[0]; if (!f) return true;
    try { const j = JSON.parse(await f.text()); const r = await C.api("POST", "/api/restore", j); C.toast(`Eingespielt (${r.changed.length} Einstellungen) – PocketAP startet neu`); }
    catch (e) { C.toast(e.message); }
    t.value = ""; return true;
  }
  return false;
}

export async function routerSubmit(ev) {
  const s = C.S.settings;
  if (ev.target.id === "rWifiAdd") {
    ev.preventDefault();
    const f = new FormData(ev.target), w = { ssid: f.get("ssid").trim(), psk: f.get("psk") };
    if (w.psk && w.psk.length < 8) { C.toast("Passwort: 8–63 Zeichen"); return true; }
    await save({ knownWifis: [...(s.knownWifis || []).filter(x => x.ssid !== w.ssid), w] });
    return true;
  }
  if (ev.target.id === "rFwdAdd") {
    ev.preventDefault();
    const f = new FormData(ev.target);
    const x = { name: f.get("name").trim(), proto: f.get("proto"), port: +f.get("port"), ip: f.get("ip").trim(), toPort: +f.get("toPort") || 0 };
    await save({ portForwards: [...(s.portForwards || []), x] });
    return true;
  }
  return false;
}
