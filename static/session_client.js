(() => {
  "use strict";

  const body = document.body;
  const jobId = body?.dataset?.jobId || "";
  const snapshotKey = jobId ? `auth-session-editor:${jobId}` : "";
  const refreshPath = "/api/auth/session/refresh";
  const expiredCode = "AUTH_SESSION_EXPIRED";
  const originalFetch = window.fetch.bind(window);
  const stateHandlers = new Set();
  let expired = false;
  let redirecting = false;
  let warningTimer = null;
  let expiryTimer = null;
  const lockedControls = new Set();
  const lockedEditors = new Set();

  function localNextUrl() {
    return `${window.location.pathname}${window.location.search}${window.location.hash}`;
  }

  function isExpiredPayload(response, payload) {
    return response.status === 401 && payload?.error_code === expiredCode;
  }

  function makeExpiredResponse() {
    return new Response(
      JSON.stringify({ ok: false, error_code: expiredCode, error: "登入已逾時，請重新登入。" }),
      { status: 401, headers: { "Content-Type": "application/json" } },
    );
  }

  function setWriteLock(locked) {
    body?.classList.toggle("auth-session-expired", locked);
    document.querySelectorAll("button, input, select, textarea").forEach((element) => {
      if (element.closest(".auth-session-dialog")) return;
      if (element.matches("#prevPage, #nextPage, #pageSelect, #zoomRange, #zoomNumber, #fitToWidthBtn, #toggleThumbsBtn, #toggleViewModeBtn, .sidebar-rail__item")) return;
      if (locked) {
        if (!element.disabled) lockedControls.add(element);
        element.disabled = true;
      } else if (lockedControls.has(element)) {
        element.disabled = false;
        lockedControls.delete(element);
      }
    });
    document.querySelectorAll('[contenteditable="true"], [contenteditable="false"]').forEach((element) => {
      if (element.closest(".auth-session-dialog")) return;
      if (locked) {
        if (element.getAttribute("contenteditable") === "true") lockedEditors.add(element);
        element.setAttribute("contenteditable", "false");
      } else if (lockedEditors.has(element)) {
        element.setAttribute("contenteditable", "true");
        lockedEditors.delete(element);
      }
    });
  }

  function showDialog() {
    if (document.getElementById("authSessionDialog")) return;
    const overlay = document.createElement("div");
    overlay.id = "authSessionDialog";
    overlay.className = "auth-session-dialog";
    overlay.innerHTML = `
      <div class="auth-session-dialog__card" role="alertdialog" aria-modal="true" aria-labelledby="authSessionTitle">
        <h2 id="authSessionTitle">登入已逾時</h2>
        <p>為保護帳號安全，請重新登入後繼續工作。未儲存的編輯內容會保留在本分頁。</p>
        <div class="auth-session-dialog__actions">
          <button type="button" class="ghost" data-auth-session-refresh>繼續工作</button>
          <button type="button" class="primary" data-auth-session-login>重新登入</button>
        </div>
      </div>`;
    document.body.appendChild(overlay);
    overlay.querySelector("[data-auth-session-refresh]").addEventListener("click", refresh);
    overlay.querySelector("[data-auth-session-login]").addEventListener("click", redirectToLogin);
  }

  function showWarning() {
    if (document.getElementById("authSessionWarning")) return;
    const warning = document.createElement("div");
    warning.id = "authSessionWarning";
    warning.className = "auth-session-warning";
    warning.innerHTML = `
      <span>登入即將逾時，請繼續工作以延長登入時間。</span>
      <button type="button" data-auth-session-refresh>繼續工作</button>`;
    document.body.appendChild(warning);
    warning.querySelector("[data-auth-session-refresh]").addEventListener("click", refresh);
  }

  function hideWarning() {
    document.getElementById("authSessionWarning")?.remove();
  }

  function captureSnapshots() {
    for (const handler of stateHandlers) {
      try {
        const snapshot = handler.capture?.();
        if (snapshot && snapshot.jobId && snapshot.payload && snapshotKey) {
          sessionStorage.setItem(snapshotKey, JSON.stringify(snapshot));
        }
      } catch (error) {
        console.warn("Unable to preserve editor state before re-login", error);
      }
    }
  }

  function redirectToLogin() {
    if (redirecting) return;
    redirecting = true;
    captureSnapshots();
    window.location.assign(`/auth/login?next=${encodeURIComponent(localNextUrl())}`);
  }

  function markExpired() {
    if (expired) return;
    expired = true;
    setWriteLock(true);
    stateHandlers.forEach((handler) => {
      try { handler.onExpired?.(); } catch (error) { console.warn(error); }
    });
    showDialog();
    window.setTimeout(redirectToLogin, 300);
  }

  function schedule(info) {
    window.clearTimeout(warningTimer);
    window.clearTimeout(expiryTimer);
    hideWarning();
    const now = Math.floor(Date.now() / 1000);
    const idleExpiry = Number(info.last_activity_at) + Number(info.idle_timeout_seconds);
    const absoluteExpiry = Number(info.login_at) + Number(info.absolute_timeout_seconds);
    const expiry = Math.min(idleExpiry, absoluteExpiry);
    const warningAt = expiry - Number(info.idle_warning_seconds);
    warningTimer = window.setTimeout(showWarning, Math.max(0, warningAt - now) * 1000);
    expiryTimer = window.setTimeout(markExpired, Math.max(0, expiry - now) * 1000);
  }

  async function refresh() {
    try {
      const response = await originalFetch(refreshPath, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: "{}",
        credentials: "same-origin",
      });
      const payload = await response.clone().json().catch(() => ({}));
      if (isExpiredPayload(response, payload)) {
        markExpired();
        return false;
      }
      if (!response.ok || !payload.session) {
        markExpired();
        return false;
      }
      expired = false;
      setWriteLock(false);
      document.getElementById("authSessionDialog")?.remove();
      schedule(payload.session);
      return true;
    } catch (error) {
      console.warn("Unable to refresh authentication session", error);
      return false;
    }
  }

  window.fetch = async (input, init = {}) => {
    const method = String(init.method || (input instanceof Request ? input.method : "GET")).toUpperCase();
    if (expired && method !== "GET" && method !== "HEAD" && method !== "OPTIONS") return makeExpiredResponse();
    const response = await originalFetch(input, init);
    if (response.status !== 401) return response;
    const payload = await response.clone().json().catch(() => ({}));
    if (isExpiredPayload(response, payload)) markExpired();
    return response;
  };

  window.pdfOcrSession = {
    isExpired: () => expired,
    refresh,
    registerEditorState(handler) { stateHandlers.add(handler); },
    consumeEditorSnapshot() {
      if (!snapshotKey) return null;
      const raw = sessionStorage.getItem(snapshotKey);
      if (!raw) return null;
      try { return JSON.parse(raw); } catch (error) { sessionStorage.removeItem(snapshotKey); return null; }
    },
    clearEditorSnapshot() {
      if (snapshotKey) sessionStorage.removeItem(snapshotKey);
    },
  };

  const style = document.createElement("style");
  style.textContent = `
    .auth-session-warning { position: fixed; z-index: 10000; right: 20px; bottom: 20px; display: flex; gap: 12px; align-items: center; padding: 12px 16px; background: #fff8e1; border: 1px solid #e6b800; border-radius: 8px; box-shadow: 0 4px 18px rgba(0,0,0,.16); color: #463600; }
    .auth-session-warning button { border: 0; border-radius: 4px; padding: 7px 12px; background: #1769aa; color: #fff; cursor: pointer; }
    .auth-session-dialog { position: fixed; inset: 0; z-index: 10001; display: grid; place-items: center; background: rgba(0,0,0,.35); }
    .auth-session-dialog__card { width: min(420px, calc(100vw - 32px)); padding: 24px; background: #fff; border-radius: 8px; box-shadow: 0 8px 32px rgba(0,0,0,.22); }
    .auth-session-dialog__actions { display: flex; justify-content: flex-end; gap: 8px; margin-top: 20px; }
    body.auth-session-expired .text[contenteditable="false"] { pointer-events: none; }
  `;
  document.head.appendChild(style);
  if (body) refresh().catch(() => {});
})();
