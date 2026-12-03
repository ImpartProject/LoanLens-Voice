// Minimal app-shell cache so the PWA installs; API and WebSocket traffic is never cached.
const CACHE = "loanlens-shell-v1";
const SHELL = ["/", "/static/styles.css", "/static/app.js", "/static/icon.svg"]; // registered from /sw.js so scope is "/"
self.addEventListener("install", e => e.waitUntil(caches.open(CACHE).then(c => c.addAll(SHELL)).then(() => self.skipWaiting())));
self.addEventListener("activate", e => e.waitUntil(self.clients.claim()));
self.addEventListener("fetch", e => {
  const u = new URL(e.request.url);
  if (e.request.method !== "GET" || u.pathname.startsWith("/api") || u.pathname.startsWith("/ws") || u.pathname === "/metrics") return;
  e.respondWith(fetch(e.request).catch(() => caches.match(e.request)));
});
