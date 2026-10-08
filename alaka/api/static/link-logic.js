// Pure logic for resuming Plaid Link after an OAuth bank (Chase, Amex, Schwab) redirects back to /oauth-return.
// Kept free of DOM access so Node can test it (tests/test_link_js.py).
(function (root) {
  const KEY = "alaka_link_pending";

  function isOAuthReturn(pathname) { return pathname === "/oauth-return"; }

  // pending = { token, mode: "new" | "reconnect", itemId }. The link_token is short-lived and not a credential for
  // account data; it must survive the redirect so Link can resume the same session.
  function savePending(storage, pending) { storage.setItem(KEY, JSON.stringify(pending)); }
  function loadPending(storage) {
    try { const v = JSON.parse(storage.getItem(KEY)); return v && typeof v.token === "string" && v.token ? v : null; }
    catch (e) { return null; }
  }
  function clearPending(storage) { storage.removeItem(KEY); }

  // On the return trip Plaid needs the full redirect URL (it carries the bank's oauth_state_id).
  function plaidConfig(pending, href, returning, handlers) {
    const cfg = Object.assign({ token: pending.token }, handlers);
    if (returning) cfg.receivedRedirectUri = href;
    return cfg;
  }

  function successPlan(pending) {
    return pending.mode === "reconnect" ? { action: "refresh", itemId: pending.itemId } : { action: "exchange" };
  }

  // The sign-in pass. supabase-js (in the app) keeps the session in localStorage under this key; this page has no bundler, so
  // it reads the pass from there. It never writes it back and never refreshes it: the app does that when it is opened.
  const SESSION_KEY = "sb-fnzgdlutmoqerojzyvqg-auth-token";
  const SLACK_SECONDS = 30;   // a pass about to lapse counts as lapsed, so a request does not die in flight

  // -> { token } when usable; { token: null, reason: "missing" | "expired" } otherwise.
  // "missing" is normal while the server still runs without sign-in (auth=dev); only "expired" proves a real session aged out.
  function readSession(storage, nowSeconds) {
    let v;
    try { v = JSON.parse(storage.getItem(SESSION_KEY)); } catch (e) { return { token: null, reason: "missing" }; }
    if (!v || typeof v.access_token !== "string" || !v.access_token) return { token: null, reason: "missing" };
    if (typeof v.expires_at === "number" && v.expires_at <= nowSeconds + SLACK_SECONDS) return { token: null, reason: "expired" };
    return { token: v.access_token };
  }

  function authHeaders(token) { return token ? { authorization: "Bearer " + token } : {}; }

  // The line shown instead of a failure the visitor cannot act on. needsApp: also show the link back to the app.
  function signInNotice(status, detail) {
    if (status === 403 && detail === "not_invited") return { text: "This Google account isn't on the invitation list.", needsApp: false };
    if (status === 401) return { text: "Your sign-in has ended.", needsApp: true };
    return null;
  }

  const api = { SESSION_KEY, readSession, authHeaders, signInNotice, isOAuthReturn, savePending, loadPending, clearPending, plaidConfig, successPlan, KEY };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  root.LinkLogic = api;
})(typeof window !== "undefined" ? window : globalThis);
