const $ = (s) => document.querySelector(s);
const L = window.LinkLogic;
const msg = (t, bad) => { const m = $("#msg"); m.textContent = t; m.className = bad ? "bad" : "muted"; $("#signin-link").hidden = true; };
// Calm line, plus a way back to the app (which refreshes the pass; this page cannot).
const needSignIn = (text, needsApp) => { msg(text, false); $("#signin-link").hidden = !needsApp; };
const api = async (path, body) => {
  // Read fresh on every call: after the visitor refreshes the pass in the app, the next click just works.
  const pass = L.readSession(localStorage, Date.now() / 1000);
  const headers = L.authHeaders(pass.token);
  if (body !== undefined) headers["content-type"] = "application/json";
  const r = await fetch(path, body === undefined ? { headers } : { method: "POST", headers, body: JSON.stringify(body) });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) {
    const e = new Error(j.detail || r.statusText);
    e.notice = L.signInNotice(r.status, j.detail);
    throw e;
  }
  return j;
};
// Show a sign-in problem calmly; anything else as an ordinary error.
const fail = (e) => (e.notice ? needSignIn(e.notice.text, e.notice.needsApp) : msg(e.message, true));
let connected = new Set();

async function refresh() {
  const items = await api("/api/items");
  connected = new Set(items.map(i => i.institution_id).filter(Boolean));
  const box = $("#items"); box.replaceChildren();
  if (!items.length) { box.innerHTML = '<div class="muted">Nothing linked yet.</div>'; }
  for (const i of items) {
    const d = document.createElement("div"); d.className = "card row";
    const l = document.createElement("div");
    const b = document.createElement("b"); b.textContent = i.institution; l.append(b);
    const s = document.createElement("div"); s.className = "muted";
    s.textContent = `${i.status} · ` + i.accounts.map(a => `${a.name}${a.mask ? " ··" + a.mask : ""} (${a.class})`).join(", ");
    l.append(s); d.append(l);
    if (i.status !== "healthy") {
      const btn = document.createElement("button"); btn.className = "secondary"; btn.textContent = "Reconnect";
      btn.onclick = () => reconnect(i.id); d.append(btn);
    }
    box.append(d);
  }
}

function run(pending, returning) {
  L.savePending(sessionStorage, pending);   // survive the bank's redirect to /oauth-return
  const handler = Plaid.create(L.plaidConfig(pending, window.location.href, returning, {
    onSuccess: async (public_token, meta) => {
      L.clearPending(sessionStorage);
      try {
        const plan = L.successPlan(pending);
        if (plan.action === "refresh") {
          await api(`/api/items/${plan.itemId}/refresh-status`, {});
          msg("Reconnected.");
        } else {
          const it = await api("/api/link/exchange", { public_token, institution_id: meta.institution?.institution_id, institution_name: meta.institution?.name || "Unknown" });
          msg(`Linked ${it.institution} (${it.accounts.length} accounts).`);
        }
        if (returning) { history.replaceState(null, "", "/link"); }
        await refresh();
      } catch (e) { fail(e); }
    },
    onEvent: (name, meta) => {
      if (pending.mode === "new" && name === "SELECT_INSTITUTION" && connected.has(meta.institution_id)) {
        handler.exit({ force: true });
        msg(`${meta.institution_name} is already connected. Use Reconnect if it needs repair.`, true);
      }
    },
    onExit: (err) => { L.clearPending(sessionStorage); if (err) msg(`Link closed: ${err.error_code || "error"}`, true); },
  }));
  handler.open();
}

async function link(kind) {
  try {
    const { link_token } = await api("/api/link/token", { kind });
    run({ token: link_token, mode: "new" }, false);
  } catch (e) { fail(e); }
}

async function reconnect(id) {
  try {
    const { link_token } = await api(`/api/items/${id}/reconnect-token`, {});
    run({ token: link_token, mode: "reconnect", itemId: id }, false);
  } catch (e) { fail(e); }
}

document.querySelectorAll("button[data-kind]").forEach(b => b.onclick = () => link(b.dataset.kind));
refresh().catch(fail);

if (L.isOAuthReturn(window.location.pathname)) {   // the bank sent the browser back here: resume the same Link session
  const pending = L.loadPending(sessionStorage);
  // The bank trip can outlast the pass. Keep the pending session (this URL still resumes it) until the app has refreshed it.
  if (pending && L.readSession(localStorage, Date.now() / 1000).reason === "expired") {
    needSignIn("Your sign-in ended while you were at the bank. Open alakā to refresh it, then reload this page to continue.", true);
  } else if (pending) refresh().then(() => run(pending, true));
  else msg("Nothing to resume. Start again from the Link page.", true);
}
