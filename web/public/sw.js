// alakā service worker: makes the app installable and quick to open, without ever storing anyone's financial data.
// Only the app's own code is cached: the page shell and Vite's fingerprinted files under /assets/. API responses,
// sign-in, bank-linking pages and anything from another site always go to the network and never touch a cache.
const VERSION = "v1";
const SHELL = `alaka-shell-${VERSION}`;
const ASSETS = `alaka-assets-${VERSION}`;
const MAX_ASSETS = 80; // each deploy adds new fingerprinted files; drop the oldest beyond this
const NEVER_CACHE = ["/api/", "/link", "/oauth-return", "/static/"];

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(SHELL).then((c) => c.add(new Request("/index.html", { cache: "no-cache" }))).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (event) => {
  event.waitUntil((async () => {
    for (const key of await caches.keys()) {
      if (key.startsWith("alaka-") && key !== SHELL && key !== ASSETS) await caches.delete(key);
    }
    await self.clients.claim();
  })());
});

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return; // Plaid, Supabase, Google: straight to the network
  if (NEVER_CACHE.some((p) => url.pathname.startsWith(p))) return;
  if (url.pathname.startsWith("/assets/")) event.respondWith(fromCacheFirst(req));
  else if (req.mode === "navigate") event.respondWith(shellFromNetworkFirst(req));
});

/** Fingerprinted files never change, so a cached copy is always right. */
async function fromCacheFirst(req) {
  const cache = await caches.open(ASSETS);
  const hit = await cache.match(req);
  if (hit) return hit;
  const res = await fetch(req);
  if (res.ok && res.type === "basic") {
    await cache.put(req, res.clone());
    const keys = await cache.keys();
    for (const old of keys.slice(0, Math.max(0, keys.length - MAX_ASSETS))) await cache.delete(old);
  }
  return res;
}

/** Pages: always ask the network first so a new deploy shows at once; the saved shell is only for when offline. */
async function shellFromNetworkFirst(req) {
  const cache = await caches.open(SHELL);
  try {
    const res = await fetch(req);
    if (res.ok && res.type === "basic" && (res.headers.get("content-type") || "").includes("text/html")) {
      await cache.put("/index.html", res.clone());
    }
    return res;
  } catch {
    return (await cache.match("/index.html")) || Response.error();
  }
}
