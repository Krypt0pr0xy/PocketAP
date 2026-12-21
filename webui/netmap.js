// Network map: force-directed graph (own small simulation, no library) and the device type rules
// of PocketNETScan (net/DeviceType.kt), applied to what the discovery found.
import { I } from "./icons.js";

// ------------------------------------------------------------------ device types
export const TYPES = {
  ROUTER: ["Router / Gateway", "router"], NETWORK: ["Switch / Access Point", "switch"], PRINTER: ["Drucker", "printer"],
  NAS: ["NAS / Speicher", "nas"], CAMERA: ["Kamera", "camera"], MEDIA: ["TV / Medien", "tv"], WINDOWS: ["Windows-PC", "desktop"],
  APPLE: ["Mac", "laptop"], PHONE: ["Handy / Tablet", "phone"], IOT: ["Smart Home", "bulb"], SERVER: ["Linux / Server", "server"],
  VIRTUAL: ["Virtuelle Maschine", "cube"], UNKNOWN: ["Unbekannt", "help"],
};
const V = {
  net: ["cisco", "ubiquiti", "mikrotik", "routerboard", "juniper", "aruba", "hewlett packard enterprise", "netgear", "tp-link",
    "zyxel", "d-link", "lancom", "avm", "draytek", "fortinet", "extreme networks", "ruckus", "allied telesis", "meraki", "huawei",
    "edimax", "linksys", "netgate", "sophos", "watchguard", "palo alto"],
  iot: ["espressif", "tuya", "shelly", "sonoff", "itead", "signify", "philips lighting", "nanoleaf", "tado", "netatmo", "ecobee",
    "eq-3", "bosch smart", "amazon technologies", "google", "xiaomi", "aqara", "lifx", "meross"],
  cam: ["hikvision", "dahua", "axis communications", "reolink", "uniview", "mobotix", "hanwha", "vivotek", "foscam", "amcrest"],
  printer: ["brother", "canon", "epson", "lexmark", "kyocera", "ricoh", "xerox", "konica", "sharp", "oki"],
  nas: ["synology", "qnap", "western digital", "buffalo", "asustor", "terramaster", "netapp"],
  media: ["sonos", "roku", "lg electronics", "sony", "samsung electronics", "panasonic", "bose", "denon", "yamaha", "philips", "tcl",
    "vestel", "hisense", "nvidia"],
  vm: ["vmware", "microsoft", "xensource", "parallels", "qemu", "red hat"],
};

/** Best name to show: Bonjour, NetBIOS, UPnP, DHCP, reverse DNS, then the manufacturer. */
export const devName = h => (h.mdns || "").replace(/\.local$/, "") || h.netbios || h.upnp?.name || h.dhcpName ||
  (h.hostname || "").split(".")[0] || (h.vendor ? `${h.vendor.split(" ")[0]}-Gerät` : "") || h.ip || h.mac || "Gerät";

export function guessType(h) {
  const v = (h.vendor || "").toLowerCase();
  const up = `${h.upnp?.name || ""} ${h.upnp?.model || ""} ${h.upnp?.server || ""}`.toLowerCase();
  const names = `${h.mdns || ""} ${h.netbios || ""} ${h.dhcpName || ""} ${h.hostname || ""} ${h.upnp?.name || ""}`.toLowerCase();
  const P = new Set(h.openPorts || []);
  const any = (l, s) => l.some(x => s.includes(x));
  const samba = up.includes("samba");
  if (h.gateway) return "ROUTER";
  if (P.has(9100) || up.includes("printer") || any(["printer", "drucker", "brn0", "epson", "laserjet", "officejet"], names)) return "PRINTER";
  if (any(["synology", "qnap", "diskstation", "truenas", "readynas", "unraid", "openmediavault", "zimaos"], up + names) ||
    any(V.nas, v) || / nas|^nas|-nas/.test(names) || P.has(5001) && P.has(5000)) return "NAS";
  if (P.has(554) && !P.has(445) || any(["camera", "ipcam", "nvr", "hikvision", "dahua"], up) || any(V.cam, v)) return "CAMERA";
  if (any(["shelly", "tasmota", "esphome", "sonoff", "tuya", "wled", "hue-bridge", "philips-hue", "esp32", "esp8266", "esp-"], names) ||
    P.has(1883)) return "IOT";
  if (any(["macbook", "imac", "mac-mini", "macmini", "mac-pro", "mac-studio", "mbp", "mba"], names)) return "APPLE";
  if (any(["iphone", "ipad", "android", "pixel", "galaxy", "redmi", "oneplus", "handy", "phone"], names) || P.has(62078)) return "PHONE";
  if (P.has(8008) || P.has(8009) || P.has(32400) || any(["mediarenderer", "chromecast", "sonos", "fire tv", "firetv", "roku",
    "apple-tv", "appletv", "fernseher", " tv", "-tv", "tv-"], up + " " + names)) return "MEDIA";
  if (P.has(3389) || h.netbios && !samba && !P.has(22)) return "WINDOWS";
  if (P.has(8123) || any(V.iot, v)) return "IOT";
  if (any(V.net, v) || any(["router", "gateway", "fritz!box", "access point"], up)) return "NETWORK";
  if (any(V.vm, v)) return "VIRTUAL";
  if (h.randomMac) return "PHONE";
  if (any(V.media, v)) return "MEDIA";
  if (any(V.printer, v)) return "PRINTER";
  if (v.includes("apple")) return P.size ? "APPLE" : "PHONE";
  if (samba || P.has(22) || any(["raspberry", "super micro", "dell", "intel"], v)) return "SERVER";
  return "UNKNOWN";
}

// categorical colours of the networks (readable on light and dark backgrounds)
const PALETTE = ["#4e79a7", "#f28e2b", "#59a14f", "#b07aa1", "#e15759", "#76b7b2", "#edc948", "#ff9da7", "#9c755f"];
export const groupColor = i => PALETTE[i % PALETTE.length];

// ------------------------------------------------------------------ graph
const NS = "http://www.w3.org/2000/svg";
const mk = (tag, attrs = {}, parent) => {
  const e = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
  if (parent) parent.appendChild(e);
  return e;
};

/**
 * Model: nodes [{id, kind, label, sub, icon, color, r, parent, charge}], links [{s, t, w, kind}].
 * update() keeps the positions of known nodes, new ones start next to their parent.
 */
export class Graph {
  constructor({ onSelect, onBusy }) {
    this.onSelect = onSelect; this.onBusy = onBusy || (() => { });
    this.nodes = new Map(); this.links = []; this.adj = new Map();
    this.view = { x: 0, y: 0, k: 1 }; this.userView = false; this.alpha = 1; this.alphaTarget = 0;
    this.sel = null; this.hover = null; this.raf = 0; this.ticks = 0;
    this.el = document.createElement("div");
    this.el.className = "graph";
    this.svg = mk("svg", { class: "gsvg" }, this.el);
    this.vp = mk("g", {}, this.svg);
    this.gl = mk("g", { class: "links" }, this.vp);
    this.gn = mk("g", { class: "nodes" }, this.vp);
    const tb = document.createElement("div");
    tb.className = "gtools";
    tb.innerHTML = [["plus", "Vergrössern"], ["minus", "Verkleinern"], ["fit", "Alles zeigen"]]
      .map(([n, t]) => `<button class="icon" data-g="${n}" title="${t}"><svg viewBox="0 0 24 24" class="ic">${I[n]}</svg></button>`).join("");
    tb.addEventListener("click", e => {
      const b = e.target.closest("[data-g]");
      if (!b) return;
      if (b.dataset.g === "fit") { this.userView = false; this.fit(true); }
      else this.zoomAt(b.dataset.g === "plus" ? 1.3 : 1 / 1.3);
    });
    this.el.appendChild(tb);
    this.pointers = new Map();
    this.svg.addEventListener("pointerdown", e => this.down(e));
    this.svg.addEventListener("pointermove", e => this.move(e));
    this.svg.addEventListener("pointerup", e => this.up(e));
    this.svg.addEventListener("pointercancel", e => this.up(e));
    this.svg.addEventListener("wheel", e => {
      e.preventDefault();
      const r = this.svg.getBoundingClientRect();
      this.zoomAt(Math.exp(-e.deltaY * (e.deltaMode ? 0.05 : 0.0015)), e.clientX - r.left, e.clientY - r.top);
    }, { passive: false });
    new ResizeObserver(() => { if (!this.userView) this.fit(); }).observe(this.el);
  }

  update(model) {
    const old = this.nodes;
    this.nodes = new Map();
    let added = 0;
    for (const m of model.nodes) {
      const n = old.get(m.id) || { x: NaN, y: NaN, vx: 0, vy: 0 };
      Object.assign(n, m);
      if (isNaN(n.x)) {
        const p = (m.parent && (this.nodes.get(m.parent) || old.get(m.parent))) || { x: 0, y: 0 };
        const a = Math.random() * Math.PI * 2, d = 30 + Math.random() * 30;
        n.x = p.x + Math.cos(a) * d; n.y = p.y + Math.sin(a) * d;
        added++;
      }
      if (m.fixed) { n.fx = 0; n.fy = 0; n.x = 0; n.y = 0; }
      this.nodes.set(m.id, n);
    }
    const removed = [...old.keys()].some(k => !this.nodes.has(k));
    this.links = model.links.filter(l => this.nodes.has(l.s) && this.nodes.has(l.t))
      .map(l => ({ ...l, source: this.nodes.get(l.s), target: this.nodes.get(l.t) }));
    this.adj = new Map([...this.nodes.keys()].map(k => [k, new Set([k])]));
    const deg = new Map();
    for (const l of this.links) {
      this.adj.get(l.s).add(l.t); this.adj.get(l.t).add(l.s);
      deg.set(l.s, (deg.get(l.s) || 0) + 1); deg.set(l.t, (deg.get(l.t) || 0) + 1);
    }
    for (const l of this.links) l.bias = (deg.get(l.s) || 1) / ((deg.get(l.s) || 1) + (deg.get(l.t) || 1));
    this.draw();
    if (added || removed) this.heat(added > 3 || removed ? 0.8 : 0.4);
    else this.paint();
    if (this.sel && !this.nodes.has(this.sel)) this.sel = null;
    this.applyFocus();
  }

  draw() {
    // links
    this.gl.textContent = "";
    for (const l of this.links) {
      l.el = mk("line", { class: `link k-${l.kind || "dev"}`, "stroke-width": l.w || 1.5 }, this.gl);
      if (l.dash) l.el.setAttribute("stroke-dasharray", "4 4");
      if (l.color) l.el.style.setProperty("--lc", l.color);
    }
    // nodes (re-created: cheap for a few hundred)
    this.gn.textContent = "";
    for (const n of this.nodes.values()) {
      const g = mk("g", { class: `node k-${n.kind}${n.dim ? " dimmed" : ""}`, "data-id": n.id }, this.gn);
      g.style.setProperty("--nc", n.color || "var(--accent)");
      mk("circle", { class: "halo", r: n.r + 5 }, g);
      mk("circle", { class: "body", r: n.r }, g);
      const s = n.r * 1.05;
      const ico = mk("g", { class: "ico", transform: `translate(${-s / 2},${-s / 2}) scale(${s / 24})` }, g);
      ico.innerHTML = I[n.icon] || I.help;
      const below = n.kind === "self" || n.kind === "net";
      const t = mk("text", below ? { class: "lbl", x: 0, y: n.r + 15, "text-anchor": "middle" } : { class: "lbl", x: n.r + 6, dy: "0.32em" }, g);
      t.textContent = n.label;
      if (n.sub) {
        const t2 = mk("text", below ? { class: "sub", x: 0, y: n.r + 28, "text-anchor": "middle" } : { class: "sub", x: n.r + 6, dy: "1.55em" }, g);
        t2.textContent = n.sub;
      }
      const tt = mk("title", {}, g);
      tt.textContent = [n.label, n.sub].filter(Boolean).join("\n");
      g.addEventListener("pointerenter", () => { this.hover = n.id; this.applyFocus(); });
      g.addEventListener("pointerleave", () => { this.hover = null; this.applyFocus(); });
      n.el = g;
    }
  }

  applyFocus() {
    const f = this.hover || this.sel;
    this.svg.classList.toggle("focus", !!f);
    if (this.nodes.size && [...this.nodes.values()][0].el) queueMicrotask(() => this.cullLabels());
    const near = f ? this.adj.get(f) || new Set() : new Set();
    for (const n of this.nodes.values()) {
      n.el?.classList.toggle("hl", near.has(n.id));
      n.el?.classList.toggle("sel", n.id === this.sel);
    }
    for (const l of this.links) l.el?.classList.toggle("hl", !!f && (l.s === f || l.t === f));
  }

  select(id) { this.sel = id; this.applyFocus(); }

  heat(a) {
    this.alpha = Math.max(this.alpha, a);
    if (!this.raf) this.raf = requestAnimationFrame(() => this.loop());
  }

  loop() {
    this.raf = 0;
    for (let i = 0; i < 2; i++) this.tick();
    this.paint();
    if (!this.userView && this.ticks % 8 === 0) this.fit();
    if (this.alpha > 0.004 || this.alphaTarget) this.raf = requestAnimationFrame(() => this.loop());
    else if (!this.userView) this.fit();
  }

  tick() {
    this.ticks++;
    const N = [...this.nodes.values()], a = this.alpha;
    for (let i = 0; i < N.length; i++) {
      const p = N[i];
      for (let j = i + 1; j < N.length; j++) {
        const q = N[j];
        let dx = p.x - q.x, dy = p.y - q.y;
        if (!dx && !dy) { dx = Math.random() - .5; dy = Math.random() - .5; }
        const d2 = Math.max(dx * dx + dy * dy, 30), d = Math.sqrt(d2);
        const f = ((p.charge || 160) + (q.charge || 160)) / 2 * a / d2;
        p.vx += dx * f; p.vy += dy * f; q.vx -= dx * f; q.vy -= dy * f;
        const min = p.r + q.r + 10;
        if (d < min) {
          const push = (min - d) / d * 0.5;
          p.x += dx * push * 0.5; p.y += dy * push * 0.5; q.x -= dx * push * 0.5; q.y -= dy * push * 0.5;
        }
      }
    }
    for (const l of this.links) {
      const s = l.source, t = l.target;
      const dx = t.x + t.vx - s.x - s.vx, dy = t.y + t.vy - s.y - s.vy, d = Math.sqrt(dx * dx + dy * dy) || 1;
      const k = (d - (l.dist || 70)) / d * a * (l.strength ?? 0.5);
      t.vx -= dx * k * l.bias; t.vy -= dy * k * l.bias;
      s.vx += dx * k * (1 - l.bias); s.vy += dy * k * (1 - l.bias);
    }
    for (const n of N) {
      n.vx -= n.x * 0.012 * a; n.vy -= n.y * 0.012 * a;
      if (n.fx != null) { n.x = n.fx; n.y = n.fy; n.vx = n.vy = 0; continue; }
      n.vx *= 0.6; n.vy *= 0.6;
      n.x += n.vx; n.y += n.vy;
    }
    this.alpha += (this.alphaTarget - this.alpha) * 0.02;
  }

  paint() {
    for (const l of this.links) {
      l.el.setAttribute("x1", l.source.x.toFixed(1)); l.el.setAttribute("y1", l.source.y.toFixed(1));
      l.el.setAttribute("x2", l.target.x.toFixed(1)); l.el.setAttribute("y2", l.target.y.toFixed(1));
    }
    for (const n of this.nodes.values()) n.el.setAttribute("transform", `translate(${n.x.toFixed(1)},${n.y.toFixed(1)})`);
    if (!this.alpha || this.alpha < 0.02 || (this.paints = (this.paints || 0) + 1) % 4 === 0) this.cullLabels();
    this.vp.setAttribute("transform", `translate(${this.view.x},${this.view.y}) scale(${this.view.k})`);
  }

  /** Shows a label only where it has room: important and focused nodes first, the others when they do not
   * overlap a label already placed or another node. Hidden labels show on hover/selection. */
  cullLabels() {
    const f = this.hover || this.sel, near = f ? this.adj.get(f) || new Set() : new Set();
    const rank = n => (near.has(n.id) ? 0 : 10) + ({ self: 0, net: 1 }[n.kind] ?? (n.gateway ? 2 : 3)) - n.r / 100;
    const nodes = [...this.nodes.values()].sort((a, b) => rank(a) - rank(b));
    const k = this.view.k || 1, placed = [];
    const hit = (a, b) => a[0] < b[2] && b[0] < a[2] && a[1] < b[3] && b[1] < a[3];
    for (const n of nodes) {
      if (!n.el) continue;
      const w = (n.label || "").length * (n.kind === "self" ? 8 : 6.8) / Math.max(k, 0.6) + 4, h = 15 / Math.max(k, 0.6);
      const subH = n.sub && n.kind !== "dev" ? h * 0.85 : 0;
      const box = n.kind === "self" || n.kind === "net" ? [n.x - w / 2, n.y + n.r + 2, n.x + w / 2, n.y + n.r + 4 + h + subH]
        : [n.x + n.r + 4, n.y - h / 2, n.x + n.r + 6 + w, n.y + h / 2 + subH];
      const forced = near.has(n.id) || n.kind === "self";
      const free = !placed.some(b => hit(box, b)) &&
        ![...this.nodes.values()].some(o => o !== n && o.x + o.r > box[0] && o.x - o.r < box[2] && o.y + o.r > box[1] && o.y - o.r < box[3]);
      const show = forced || free && (k > 0.45 || n.kind !== "dev");
      n.el.classList.toggle("nolbl", !show);
      if (show) placed.push(box);
    }
  }

  fit(animate) {
    const W = this.el.clientWidth, H = this.el.clientHeight;
    if (!W || !H || !this.nodes.size) return;
    let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
    for (const n of this.nodes.values()) {
      x0 = Math.min(x0, n.x - n.r); y0 = Math.min(y0, n.y - n.r);
      x1 = Math.max(x1, n.x + n.r + 8 + Math.min(18, (n.label || "").length) * 6.6); y1 = Math.max(y1, n.y + n.r + 14);
    }
    const k = Math.max(0.25, Math.min(1.5, (W - 32) / (x1 - x0), (H - 32) / (y1 - y0)));
    const to = { k, x: W / 2 - (x0 + x1) / 2 * k, y: H / 2 - (y0 + y1) / 2 * k };
    if (!animate) { this.view = to; this.paint(); return; }
    const from = { ...this.view }, t0 = performance.now();
    const step = t => {
      const u = Math.min(1, (t - t0) / 300), e = 1 - (1 - u) ** 3;
      this.view = { k: from.k + (to.k - from.k) * e, x: from.x + (to.x - from.x) * e, y: from.y + (to.y - from.y) * e };
      this.paint();
      if (u < 1) requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  }

  zoomAt(f, cx, cy) {
    const W = this.el.clientWidth, H = this.el.clientHeight;
    cx ??= W / 2; cy ??= H / 2;
    const k = Math.max(0.15, Math.min(5, this.view.k * f));
    const r = k / this.view.k;
    this.view = { k, x: cx - (cx - this.view.x) * r, y: cy - (cy - this.view.y) * r };
    this.userView = true;
    this.paint();
  }

  world(e) {
    const r = this.svg.getBoundingClientRect();
    return { x: (e.clientX - r.left - this.view.x) / this.view.k, y: (e.clientY - r.top - this.view.y) / this.view.k };
  }

  down(e) {
    this.svg.setPointerCapture(e.pointerId);
    this.pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
    this.onBusy(true);
    if (this.pointers.size === 2) { this.drag = { pinch: this.pinchState() }; return; }
    const g = e.target.closest(".node");
    const n = g && this.nodes.get(g.dataset.id);
    this.drag = { node: n, sx: e.clientX, sy: e.clientY, vx: this.view.x, vy: this.view.y, moved: false };
  }

  pinchState() {
    const [a, b] = [...this.pointers.values()];
    return { d: Math.hypot(a.x - b.x, a.y - b.y), cx: (a.x + b.x) / 2, cy: (a.y + b.y) / 2, view: { ...this.view } };
  }

  move(e) {
    if (!this.pointers.has(e.pointerId)) return;
    this.pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
    const d = this.drag;
    if (!d) return;
    if (d.pinch) {
      if (this.pointers.size < 2) return;
      const now = this.pinchState(), r = this.svg.getBoundingClientRect();
      const k = Math.max(0.15, Math.min(5, d.pinch.view.k * now.d / d.pinch.d)), f = k / d.pinch.view.k;
      const cx = d.pinch.cx - r.left, cy = d.pinch.cy - r.top;
      this.view = { k, x: cx - (cx - d.pinch.view.x) * f + now.cx - d.pinch.cx, y: cy - (cy - d.pinch.view.y) * f + now.cy - d.pinch.cy };
      this.userView = true; this.paint();
      return;
    }
    if (!d.moved && Math.hypot(e.clientX - d.sx, e.clientY - d.sy) < 5) return;
    d.moved = true;
    if (d.node) {
      const w = this.world(e);
      if (!d.node.fixed) { d.node.fx = w.x; d.node.fy = w.y; }
      this.alphaTarget = 0.25; this.heat(0.3);
    } else {
      this.view.x = d.vx + e.clientX - d.sx; this.view.y = d.vy + e.clientY - d.sy;
      this.userView = true; this.paint();
    }
  }

  up(e) {
    this.pointers.delete(e.pointerId);
    const d = this.drag;
    if (this.pointers.size) return;
    this.drag = null;
    this.onBusy(false);
    if (!d || d.pinch) return;
    if (d.node && d.moved) {
      if (!d.node.fixed) { d.node.fx = d.node.fy = null; }
      this.alphaTarget = 0;
    } else if (!d.moved) {
      this.sel = d.node ? d.node.id : null;
      this.applyFocus();
      this.onSelect(this.sel);
    }
  }
}
