export function initializePwa() {
  const workerMeta = document.querySelector('meta[name="pwa-worker"]');
  if (!workerMeta || !("serviceWorker" in navigator)) return;

  const workerUrl = new URL(workerMeta.content, window.location.href);
  if (workerUrl.origin !== window.location.origin || workerUrl.pathname !== "/sw.js") {
    console.error("PWA worker URL must be the same-origin root /sw.js endpoint.");
    return;
  }

  Promise.resolve()
    .then(() => navigator.serviceWorker.register(workerUrl.href, { scope: "/" }))
    .catch((error) => console.error("PWA service worker registration failed.", error));
}
