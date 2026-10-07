import { useSyncExternalStore } from "react";

// "Hide amounts": one switch, shared by every page, remembered in this browser only. CSS does the blurring (.private).
const KEY = "alaka-hide-amounts";
const listeners = new Set<() => void>();

function read(): boolean {
  try { return localStorage.getItem(KEY) === "1"; } catch { return false; }
}
function apply(on: boolean) {
  document.documentElement.classList.toggle("private", on);
}
let hidden = read();
apply(hidden);

function set(on: boolean) {
  hidden = on;
  try { localStorage.setItem(KEY, on ? "1" : "0"); } catch { /* private window: still works for this visit */ }
  apply(on);
  listeners.forEach((l) => l());
}

export function usePrivacy(): [boolean, () => void] {
  const on = useSyncExternalStore((l) => { listeners.add(l); return () => listeners.delete(l); }, () => hidden);
  return [on, () => set(!on)];
}

export function PrivacyToggle() {
  const [on, toggle] = usePrivacy();
  return (
    <button type="button" className="pill-btn" aria-pressed={on} onClick={toggle}>
      <svg className="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12z" /><circle cx="12" cy="12" r="3" /></svg>
      {on ? "Show amounts" : "Hide amounts"}
    </button>
  );
}
