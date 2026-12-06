const config = self.MF_PWA;
const cacheName = `${config.cachePrefix}${config.version}`;

function isSameOrigin(value) {
  return new URL(value, self.location.origin).origin === self.location.origin;
}

function isAllowedStatic(url) {
  return (
    url.origin === self.location.origin &&
    config.staticPrefixes.some((prefix) => {
      const allowed = new URL(prefix, self.location.origin);
      return allowed.origin === self.location.origin && url.pathname.startsWith(allowed.pathname);
    })
  );
}

function isExcludedNavigation(url) {
  return config.neverHandle.some((prefix) => url.pathname.startsWith(prefix));
}

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches
      .open(cacheName)
      .then((cache) => {
        const staticFiles = config.precache.filter(
          (url) => isSameOrigin(url) && isAllowedStatic(new URL(url, self.location.origin)),
        );
        const offline = new URL(config.offlineUrl, self.location.origin);
        if (offline.origin !== self.location.origin) {
          throw new TypeError("The offline fallback must be same-origin.");
        }
        return cache.addAll([...new Set([...staticFiles, offline.href])]);
      })
      .then(() => self.skipWaiting()),
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((names) =>
        Promise.all(
          names
            .filter((name) => name.startsWith(config.cachePrefix) && name !== cacheName)
            .map((name) => caches.delete(name)),
        ),
      )
      .then(() => self.clients.claim()),
  );
});

self.addEventListener("fetch", (event) => {
  const request = event.request;
  if (request.method !== "GET") return;

  const url = new URL(request.url);
  if (request.mode === "navigate") {
    if (url.origin !== self.location.origin || isExcludedNavigation(url)) return;
    event.respondWith(
      fetch(request).catch(async () => {
        const cache = await caches.open(cacheName);
        return (await cache.match(new URL(config.offlineUrl, self.location.origin).href)) ||
          Response.error();
      }),
    );
    return;
  }

  if (isAllowedStatic(url)) {
    event.respondWith(
      caches.open(cacheName).then(async (cache) => {
        const cached = await cache.match(request);
        return cached || fetch(request);
      }),
    );
  }
});
