self.addEventListener("install", (event) => {
  event.waitUntil(self.skipWaiting());
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((names) =>
        Promise.all(
          names
            .filter((name) => name.startsWith(__CACHE_PREFIX__))
            .map((name) => caches.delete(name)),
        ),
      )
      .then(() => self.registration.unregister()),
  );
});
