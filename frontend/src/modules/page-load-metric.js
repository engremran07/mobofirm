const DURATION_SELECTOR = "[data-page-load-duration]";
const METRIC_SELECTOR = "[data-page-performance-metric]";
const NAVIGATION_METRICS = [
  "ttfb",
  "redirect",
  "dns",
  "connection",
  "request",
  "response",
  "interactive",
  "dom-content-loaded",
  "load-event",
  "full-load",
  "fcp",
];

function elapsed(end, start) {
  if (
    !Number.isFinite(end) ||
    !Number.isFinite(start) ||
    end < start ||
    (end === 0 && start === 0)
  ) {
    return null;
  }
  return end - start;
}

function displayDuration(value) {
  if (typeof value === "string") return value;
  return Number.isFinite(value) && value >= 0
    ? `${(value / 1000).toFixed(4)}s`
    : "Unavailable";
}

function writeMetric(metrics, name, value) {
  const output = metrics.get(name);
  if (output) output.textContent = displayDuration(value);
}

function updateNavigationMetrics(metrics) {
  const [navigation] = performance.getEntriesByType("navigation");
  if (!navigation) {
    for (const name of NAVIGATION_METRICS) writeMetric(metrics, name, null);
    return;
  }

  const fullLoad = elapsed(navigation.loadEventEnd, navigation.startTime);
  writeMetric(metrics, "full-load", fullLoad);
  writeMetric(metrics, "ttfb", elapsed(navigation.responseStart, navigation.startTime));
  writeMetric(
    metrics,
    "redirect",
    navigation.redirectEnd === 0 && navigation.redirectStart === 0
      ? "No redirect"
      : elapsed(navigation.redirectEnd, navigation.redirectStart),
  );
  writeMetric(
    metrics,
    "dns",
    elapsed(navigation.domainLookupEnd, navigation.domainLookupStart),
  );
  writeMetric(
    metrics,
    "connection",
    elapsed(navigation.connectEnd, navigation.connectStart),
  );
  writeMetric(
    metrics,
    "request",
    elapsed(navigation.responseStart, navigation.requestStart),
  );
  writeMetric(
    metrics,
    "response",
    elapsed(navigation.responseEnd, navigation.responseStart),
  );
  writeMetric(
    metrics,
    "interactive",
    elapsed(navigation.domInteractive, navigation.startTime),
  );
  writeMetric(
    metrics,
    "dom-content-loaded",
    elapsed(navigation.domContentLoadedEventEnd, navigation.startTime),
  );
  writeMetric(
    metrics,
    "load-event",
    elapsed(navigation.loadEventEnd, navigation.loadEventStart),
  );

  const firstContentfulPaint = performance
    .getEntriesByType("paint")
    .find((entry) => entry.name === "first-contentful-paint");
  writeMetric(metrics, "fcp", firstContentfulPaint?.startTime ?? null);
}

function observeLargestContentfulPaint(metrics) {
  writeMetric(metrics, "lcp", null);
  const supported =
    typeof PerformanceObserver !== "undefined" &&
    PerformanceObserver.supportedEntryTypes?.includes("largest-contentful-paint");
  if (!supported) return;

  const observer = new PerformanceObserver((list) => {
    const entries = list.getEntries();
    const latest = entries.at(-1);
    if (latest) writeMetric(metrics, "lcp", latest.startTime);
  });
  observer.observe({ type: "largest-contentful-paint", buffered: true });

  const stop = () => observer.disconnect();
  window.addEventListener("pointerdown", stop, { once: true, passive: true });
  window.addEventListener("keydown", stop, { once: true });
  window.addEventListener("pagehide", stop, { once: true });
  document.addEventListener(
    "visibilitychange",
    () => {
      if (document.visibilityState === "hidden") stop();
    },
    { once: true },
  );
}

export function initializePageLoadMetric() {
  const output = document.querySelector(DURATION_SELECTOR);
  if (!output) return;

  const metrics = new Map(
    Array.from(document.querySelectorAll(METRIC_SELECTOR), (element) => [
      element.dataset.pagePerformanceMetric,
      element,
    ]),
  );
  observeLargestContentfulPaint(metrics);

  const update = () => {
    const [navigation] = performance.getEntriesByType("navigation");
    const duration = navigation
      ? elapsed(navigation.loadEventEnd, navigation.startTime)
      : null;
    output.textContent = displayDuration(duration);
    updateNavigationMetrics(metrics);
  };

  if (document.readyState === "complete") {
    window.setTimeout(update, 0);
  } else {
    window.addEventListener("load", () => window.setTimeout(update, 0), {
      once: true,
    });
  }
}
