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

  const api = { isOAuthReturn, savePending, loadPending, clearPending, plaidConfig, successPlan, KEY };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  root.LinkLogic = api;
})(typeof window !== "undefined" ? window : globalThis);
