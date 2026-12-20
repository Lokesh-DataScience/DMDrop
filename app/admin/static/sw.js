// Minimal service worker so the panel can be installed to the home screen. Always uses the network:
// the panel shows live data, so nothing is cached.
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (e) => e.waitUntil(self.clients.claim()));
self.addEventListener("fetch", () => {});
