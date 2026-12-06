// Site search helpers: recent searches stay in this browser only (localStorage, never sent
// to the server, switchable off), and shortcuts focus the homepage search.

const RECENT_KEY = "mf:recent-searches";
const OFF_KEY = "mf:recent-searches:off";
const MAX_RECENT = 6;
const MAX_LENGTH = 100;
const EDITABLE = "input, textarea, select, [contenteditable=''], [contenteditable='true']";

function storage() {
  try {
    return window.localStorage;
  } catch {
    return null;
  }
}

export function recentSearchesEnabled() {
  const store = storage();
  return store !== null && store.getItem(OFF_KEY) !== "1";
}

export function setRecentSearchesEnabled(enabled) {
  const store = storage();
  if (store === null) return;
  if (enabled) {
    store.removeItem(OFF_KEY);
  } else {
    store.setItem(OFF_KEY, "1");
    store.removeItem(RECENT_KEY);
  }
}

export function readRecentSearches() {
  const store = storage();
  if (store === null || !recentSearchesEnabled()) return [];
  try {
    const parsed = JSON.parse(store.getItem(RECENT_KEY) ?? "[]");
    return Array.isArray(parsed)
      ? parsed.filter((item) => typeof item === "string" && item.trim() !== "").slice(0, MAX_RECENT)
      : [];
  } catch {
    return [];
  }
}

export function rememberSearch(query) {
  const store = storage();
  const text = String(query ?? "").trim().slice(0, MAX_LENGTH);
  if (store === null || !recentSearchesEnabled() || text.length < 2) return;
  const others = readRecentSearches().filter((item) => item.toLowerCase() !== text.toLowerCase());
  store.setItem(RECENT_KEY, JSON.stringify([text, ...others].slice(0, MAX_RECENT)));
}

export function clearRecentSearches() {
  const store = storage();
  if (store !== null) store.removeItem(RECENT_KEY);
}

function primarySearchInput() {
  const inputs = document.querySelectorAll('[data-primary-search] input[role="combobox"]');
  return Array.from(inputs).find((input) => input.offsetParent !== null) ?? null;
}

function focusPrimarySearch() {
  const input = primarySearchInput();
  if (input === null) return;
  input.focus();
  input.select();
}

function syncRecentToggles() {
  document.querySelectorAll("[data-recent-toggle]").forEach((toggle) => {
    const enabled = recentSearchesEnabled();
    toggle.textContent = enabled ? "Turn off recent searches" : "Turn on recent searches";
    toggle.setAttribute("data-recent-toggle", enabled ? "off" : "on");
    toggle.hidden = false;
  });
}

// "/" (or Ctrl/Cmd+K) focuses the homepage search unless the visitor is typing somewhere.
export function initializeSearchShortcuts() {
  syncRecentToggles();
  if (window.location.hash === "#home-search") {
    if (document.readyState === "loading") {
      document.addEventListener("DOMContentLoaded", focusPrimarySearch, { once: true });
    } else {
      requestAnimationFrame(focusPrimarySearch);
    }
  }
  document.addEventListener("htmx:after:swap", syncRecentToggles);
  document.addEventListener("keydown", (event) => {
    if (event.defaultPrevented || event.altKey) return;
    const slash = event.key === "/" && !event.ctrlKey && !event.metaKey;
    const palette = event.key.toLowerCase() === "k" && (event.ctrlKey || event.metaKey);
    if (!slash && !palette) return;
    const target = event.target;
    if (slash && target instanceof Element && target.closest(EDITABLE)) return;
    event.preventDefault();
    if (primarySearchInput() !== null) {
      focusPrimarySearch();
      return;
    }
    window.location.assign("/#home-search");
  });
  document.addEventListener("click", (event) => {
    const toggle = event.target instanceof Element ? event.target.closest("[data-recent-toggle]") : null;
    if (toggle === null) return;
    const enable = toggle.getAttribute("data-recent-toggle") === "on";
    setRecentSearchesEnabled(enable);
    syncRecentToggles();
  });
}
