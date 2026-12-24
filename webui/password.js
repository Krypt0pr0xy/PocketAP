// Eye button in every password field (main GUI and chat page): shows or hides what was typed.
// Works on the finished DOM, so new password fields get it by themselves; stays open across the refresh.
import { svg } from "./icons.js";

const open = new Set();
const keyOf = i => i.dataset.rolefield || i.dataset.wizsta || i.dataset.set || i.id || `${i.form?.id || ""}:${i.name}`;
const en = () => localStorage.getItem("pa.lang") === "en";

function paint(input, btn) {
  const on = open.has(keyOf(input));
  input.type = on ? "text" : "password";
  const t = on ? (en() ? "Hide password" : "Passwort verbergen") : (en() ? "Show password" : "Passwort anzeigen");
  btn.innerHTML = svg(on ? "eyeoff" : "eye", "sm");
  btn.title = t;
  btn.setAttribute("aria-label", t);
  btn.setAttribute("aria-pressed", on);
}

function enhance() {
  for (const input of document.querySelectorAll("input[type=password]:not([data-eye])")) {
    const focused = document.activeElement === input;
    input.dataset.eye = "1";
    input.spellcheck = false;
    input.autocapitalize = "off";
    const box = document.createElement("div");
    box.className = "pw" + (input.classList.contains("grow") ? " grow" : "");
    input.replaceWith(box);
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "eye";
    btn.onmousedown = ev => ev.preventDefault();   // the field keeps the focus (and what was typed)
    btn.onclick = ev => {
      ev.preventDefault(); ev.stopPropagation();
      const k = keyOf(input);
      open.has(k) ? open.delete(k) : open.add(k);
      paint(input, btn);
    };
    box.append(input, btn);
    paint(input, btn);
    if (focused) input.focus();
  }
  // field gone (other page, dialog closed): hidden again next time
  const there = new Set([...document.querySelectorAll("input[data-eye]")].map(keyOf));
  for (const k of open) if (!there.has(k)) open.delete(k);
}

new MutationObserver(enhance).observe(document.documentElement, { childList: true, subtree: true });
enhance();
