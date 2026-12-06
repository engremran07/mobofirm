function setCountdownText(element, seconds, visible, label) {
  if (!element) return;
  if (seconds <= 0) {
    element.textContent = `${label} complete.`;
  } else if (visible) {
    element.textContent =
      `${label} running: ${seconds} second${seconds === 1 ? "" : "s"} remaining. ` +
      "Keep this tab visible; switching tabs pauses the timer.";
  } else {
    element.textContent =
      `${label} paused: ${seconds} second${seconds === 1 ? "" : "s"} remain. ` +
      "Return to this tab to resume.";
  }
}

export function initializeDownloadCountdown() {
  const timer = document.querySelector("[data-download-countdown]");
  if (!(timer instanceof HTMLElement)) return;

  const csrf = document.querySelector('input[name="csrfmiddlewaretoken"]');
  const startButton = document.querySelector("[data-download-start]");
  const adButton = document.querySelector("[data-ad-gate-confirm]");
  const downloadStatus = timer.querySelector("[data-countdown-status]");
  const adStatus = timer.querySelector("[data-ad-countdown-status]");
  const token = timer.dataset.token;
  const signature = timer.dataset.signature;
  const timerUrl = timer.dataset.timerUrl;
  let interval = 0;
  let sending = false;
  let terminal = false;
  let desiredVisibility = null;

  function showFailure() {
    if (downloadStatus) {
      downloadStatus.textContent =
        "The timer could not sync. Keep this tab visible; Mobofirm will retry.";
      downloadStatus.dataset.state = "error";
    } else if (adStatus) {
      adStatus.textContent =
        "The sponsor timer could not sync. Keep this tab visible; Mobofirm will retry.";
      adStatus.dataset.state = "error";
    }
    if (startButton instanceof HTMLButtonElement) startButton.disabled = true;
    if (adButton instanceof HTMLButtonElement) adButton.disabled = true;
  }

  function showExpired() {
    terminal = true;
    desiredVisibility = null;
    window.clearInterval(interval);
    interval = 0;
    for (const status of [downloadStatus, adStatus]) {
      if (status) {
        status.textContent =
          "This download session expired. Reload this page to start a new session.";
        status.dataset.state = "error";
      }
    }
    if (startButton instanceof HTMLButtonElement) startButton.disabled = true;
    if (adButton instanceof HTMLButtonElement) adButton.disabled = true;
  }

  function applyState(data, visible) {
    const remaining = Number(data.remaining_seconds);
    const adRemaining = Number(data.ad_remaining_seconds);
    if (!Number.isFinite(remaining) || !Number.isFinite(adRemaining)) {
      showFailure();
      return;
    }
    timer.dataset.remainingSeconds = String(remaining);
    timer.dataset.adRemainingSeconds = String(adRemaining);
    if (downloadStatus) delete downloadStatus.dataset.state;
    if (adStatus) delete adStatus.dataset.state;
    setCountdownText(downloadStatus, remaining, visible, "Download timer");
    if (data.ad_required) {
      setCountdownText(adStatus, adRemaining, visible, "Sponsor step");
    }
    if (startButton instanceof HTMLButtonElement) {
      startButton.disabled = !data.can_start;
    }
    if (adButton instanceof HTMLButtonElement) {
      adButton.disabled = Boolean(data.ad_required && adRemaining > 0);
    }
  }

  async function sendVisibility(visible) {
    if (terminal) return;
    if (
      !(csrf instanceof HTMLInputElement) ||
      !token ||
      !signature ||
      !timerUrl
    ) {
      showFailure();
      return;
    }
    const response = await fetch(timerUrl, {
      method: "POST",
      credentials: "same-origin",
      keepalive: !visible,
      headers: {
        Accept: "application/json",
        "Content-Type": "application/x-www-form-urlencoded;charset=UTF-8",
        "X-CSRFToken": csrf.value,
      },
      body: new URLSearchParams({
        token,
        sig: signature,
        visible: String(visible),
      }),
    });
    const data = await response.json();
    if (response.status === 410) {
      showExpired();
      return;
    }
    if (!response.ok || !data.ok) {
      showFailure();
      return;
    }
    applyState(data, visible);
  }

  async function flushVisibility() {
    if (sending) return;
    sending = true;
    while (desiredVisibility !== null) {
      const visible = desiredVisibility;
      desiredVisibility = null;
      try {
        await sendVisibility(visible);
      } catch {
        showFailure();
      }
    }
    sending = false;
  }

  function queueVisibility(visible) {
    if (terminal) return;
    desiredVisibility = visible;
    void flushVisibility();
  }

  function onVisibilityChange() {
    if (terminal) return;
    const visible = document.visibilityState === "visible";
    window.clearInterval(interval);
    interval = visible ? window.setInterval(() => queueVisibility(true), 1000) : 0;
    if (!visible) {
      setCountdownText(
        downloadStatus,
        Number(timer.dataset.remainingSeconds || 0),
        false,
        "Download timer",
      );
      setCountdownText(
        adStatus,
        Number(timer.dataset.adRemainingSeconds || 0),
        false,
        "Sponsor step",
      );
    }
    queueVisibility(visible);
  }

  document.addEventListener("visibilitychange", onVisibilityChange);
  window.addEventListener("pagehide", () => queueVisibility(false));
  onVisibilityChange();
}
