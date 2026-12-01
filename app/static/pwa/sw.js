/* Keeps the dashboard installable and shows a short page when the server cannot be reached.
   Live data is never cached: an old reading shown as current would be worse than an error. */
const CACHE = "ntp-dashboard-shell-1";
self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.add("/offline.html")).then(() => self.skipWaiting()));
});
self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys().then((ks) => Promise.all(ks.filter((k) => k !== CACHE).map((k) => caches.delete(k)))).then(() => self.clients.claim()));
});
self.addEventListener("fetch", (e) => {
  if (e.request.mode !== "navigate") return;   // scripts, API and images go straight to the network
  e.respondWith(fetch(e.request).catch(() => caches.match("/offline.html")));
});
