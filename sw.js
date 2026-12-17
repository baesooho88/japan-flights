// 항상 새 화면을 먼저 받고, 인터넷이 안 될 때만 마지막으로 받은 화면을 보여준다.
const CACHE = "calendar-1";

self.addEventListener("install", e => {
  self.skipWaiting();
  e.waitUntil(caches.open(CACHE).then(c => c.add(new Request("./", { cache: "no-cache" }))));
});
self.addEventListener("activate", e => e.waitUntil(self.clients.claim()));
self.addEventListener("fetch", e => {
  if (e.request.method !== "GET") return;
  const page = e.request.mode === "navigate", key = page ? "./" : e.request;
  e.respondWith((async () => {
    const cache = await caches.open(CACHE);
    try {
      const res = await (page ? fetch("./", { cache: "no-cache" }) : fetch(e.request));
      // 글꼴처럼 다른 사이트에서 온 응답은 상태를 알 수 없어 opaque로 온다
      if (res.ok || res.type === "opaque") e.waitUntil(cache.put(key, res.clone()));
      return res;
    } catch (err) {
      const old = await cache.match(key);
      if (old) return old;
      throw err;
    }
  })());
});
