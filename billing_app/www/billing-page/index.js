(function () {
    "use strict";

    var billing = window.__BILLING__ || {
        mode: "active",
        cycle_key: "",
        show_countdown: false,
        seconds_left: 0,
        grace_remaining_seconds: 0,
        server_now_iso: null,
        grace_end_iso: null,
        is_admin: false,
        access_blocked: false,
    };

    var mode = billing.mode || "active";
    var cycleKey = billing.cycle_key || "";
    var showCountdown = Boolean(billing.show_countdown) || mode === "grace" || mode === "expired";
    var isAdmin = Boolean(billing.is_admin);
    var accessBlocked = Boolean(billing.access_blocked);
    var currentCycleStateKey = (cycleKey || "none") + "::" + mode;

    var _clockOffsetMs = 0;
    var _clockOffsetSynced = false;
    var _timerInterval = null;
    var _pollInterval = null;

    var backdrop = document.getElementById("billing-backdrop");
    var badgeEl = document.getElementById("billing-badge");
    var closeBtn = document.getElementById("billing-close-btn");
    var okBtn = document.getElementById("billing-ok-btn");
    var timerLabelEl = document.getElementById("billing-timer-label");
    var timerEl = document.getElementById("billing-timer");
    var logoEl = document.getElementById("billing-page-logo");

    var DEFAULT_LOGO_URL = "/assets/billing_app/images/billing_logo.png";
    var STORAGE_ACTIVE_KEY = "sns_billing_active_cycle_state";
    var STORAGE_DISMISSED_PREFIX = "sns_billing_dismissed::";

    function syncClockOffset(data) {
        if (_clockOffsetSynced || !data || !data.server_now_iso) return;
        var serverNowMs = Date.parse(data.server_now_iso);
        if (!isNaN(serverNowMs)) {
            _clockOffsetMs = serverNowMs - Date.now();
            _clockOffsetSynced = true;
        }
    }

    function resolveGraceEndMs(data) {
        if (data && data.grace_end_iso) {
            var parsed = Date.parse(data.grace_end_iso);
            if (!isNaN(parsed)) return parsed;
        }
        var fallbackSecs = parseInt(
            (data && data.grace_remaining_seconds !== undefined
                ? data.grace_remaining_seconds
                : (data && data.seconds_left)) || 0,
            10
        ) || 0;
        return Date.now() + _clockOffsetMs + fallbackSecs * 1000;
    }

    function clearGraceInterval() {
        if (_timerInterval) {
            clearInterval(_timerInterval);
            _timerInterval = null;
        }
        if (window.__billingPageCountdownInterval) {
            clearInterval(window.__billingPageCountdownInterval);
            window.__billingPageCountdownInterval = null;
        }
    }

    function syncCycleStorage() {
        try {
            var prevKey = window.sessionStorage.getItem(STORAGE_ACTIVE_KEY);
            if (prevKey && prevKey !== currentCycleStateKey) {
                var toRemove = [];
                for (var i = 0; i < window.sessionStorage.length; i++) {
                    var k = window.sessionStorage.key(i);
                    if (k && k.indexOf(STORAGE_DISMISSED_PREFIX) === 0 && k !== STORAGE_DISMISSED_PREFIX + currentCycleStateKey) {
                        toRemove.push(k);
                    }
                }
                toRemove.forEach(function (k) { window.sessionStorage.removeItem(k); });
            }
            window.sessionStorage.setItem(STORAGE_ACTIVE_KEY, currentCycleStateKey);
            window.localStorage.setItem(STORAGE_ACTIVE_KEY, currentCycleStateKey);
        } catch (_e) {}
    }

    syncCycleStorage();
    syncClockOffset(billing);

    if (logoEl) {
        logoEl.addEventListener("error", function () {
            if (!logoEl.dataset.fallbackTried && logoEl.getAttribute("src") !== DEFAULT_LOGO_URL) {
                logoEl.dataset.fallbackTried = "1";
                logoEl.src = DEFAULT_LOGO_URL;
            } else {
                logoEl.style.display = "none";
            }
        });
    }

    function pad(n) { return n < 10 ? "0" + n : String(n); }

    function formatTime(secs) {
        if (secs <= 0) return "00:00:00:00 left";
        var d = Math.floor(secs / 86400);
        var h = Math.floor((secs % 86400) / 3600);
        var m = Math.floor((secs % 3600) / 60);
        var s = Math.floor(secs % 60);
        return pad(d) + ":" + pad(h) + ":" + pad(m) + ":" + pad(s) + " left";
    }

    function flipPageToExpired() {
        clearGraceInterval();
        mode = "expired";
        if (!isAdmin) accessBlocked = true;

        if (badgeEl) {
            badgeEl.className = "billing-page-badge badge-expired";
            badgeEl.textContent = "🔒 Subscription Expired";
        }
        if (timerLabelEl) {
            timerLabelEl.textContent = "Grace Period Ended";
        }
        if (timerEl) {
            timerEl.className = "billing-page-timer expired-timer";
            timerEl.textContent = "00:00:00:00 left";
        }
        if (!isAdmin) {
            if (closeBtn) closeBtn.style.display = "none";
            if (okBtn) okBtn.style.display = "none";
        }
    }

    function pollLiveState() {
        fetch("/api/method/billing_app.api.get_billing_state?_=" + Date.now(), {
            method: "GET",
            credentials: "same-origin",
            cache: "no-store",
            headers: { Accept: "application/json", "Cache-Control": "no-cache" },
        })
            .then(function (r) { return r.ok ? r.json() : null; })
            .then(function (data) {
                var msg = data && data.message;
                if (!msg) return;
                syncClockOffset(msg);
                var nextState = msg.state || msg.mode || "active";
                var nextCycleKey = msg.cycle_key || "";
                if (nextCycleKey !== cycleKey || nextState !== mode) {
                    if (mode === "expired" && nextState === "active" && !msg.is_expired) {
                        window.location.replace("/");
                    } else {
                        window.location.reload();
                    }
                }
            })
            .catch(function () {});
    }

    // ── Grace Period Live Reverse Countdown ─────────────────────────────────

    if (timerEl && mode === "grace" && showCountdown) {
        var graceEndMs = resolveGraceEndMs(billing);

        function tick() {
            var remainingMs = graceEndMs - (Date.now() + _clockOffsetMs);
            if (remainingMs <= 0) {
                flipPageToExpired();
                pollLiveState();
                setTimeout(function () { window.location.reload(); }, 1500);
                return;
            }
            var remainingSec = Math.ceil(remainingMs / 1000);
            timerEl.textContent = formatTime(remainingSec);
        }

        clearGraceInterval();
        tick();
        _timerInterval = setInterval(tick, 1000);
        window.__billingPageCountdownInterval = _timerInterval;
    }

    // ── Close / Dismiss Logic ────────────────────────────────────────────────

    function dismiss() {
        if (mode === "expired" || accessBlocked) {
            window.history.replaceState({}, "", "/billing-page");
            return;
        }
        window.location.href = "/";
    }

    if (closeBtn) {
        if (mode === "expired" || accessBlocked) {
            closeBtn.style.display = "none";
        } else {
            closeBtn.addEventListener("click", dismiss);
        }
    }

    if (backdrop) {
        backdrop.addEventListener("click", dismiss);
    }

    document.addEventListener("keydown", function (e) {
        if (e.key === "Escape" && mode !== "expired" && !accessBlocked) {
            dismiss();
        }
    });

    if (okBtn) {
        okBtn.addEventListener("click", function () {
            if (mode === "expired" || accessBlocked) return;
            window.location.href = "/";
        });
    }

    if (mode === "expired" || accessBlocked) {
        history.pushState(null, "", window.location.href);
        window.addEventListener("popstate", function () {
            history.pushState(null, "", window.location.href);
        });
    }

    document.addEventListener("visibilitychange", function () {
        if (!document.hidden) pollLiveState();
    });
    window.addEventListener("focus", pollLiveState);
    window.addEventListener("beforeunload", clearGraceInterval);

    if (window.__billingPagePollInterval) {
        clearInterval(window.__billingPagePollInterval);
    }
    _pollInterval = setInterval(pollLiveState, 15 * 1000);
    window.__billingPagePollInterval = _pollInterval;
})();
