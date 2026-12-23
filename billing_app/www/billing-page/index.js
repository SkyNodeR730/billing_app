(function () {
    "use strict";

    var billing = window.__BILLING__ || { mode: "active", cycle_key: "", seconds_left: 0, access_blocked: false };

    var mode = billing.mode || "active";
    var cycleKey = billing.cycle_key || "";
    var secondsLeft = parseInt(billing.seconds_left, 10) || 0;
    var accessBlocked = Boolean(billing.access_blocked);
    var currentCycleStateKey = (cycleKey || "none") + "::" + mode;

    var backdrop = document.getElementById("billing-backdrop");
    var closeBtn = document.getElementById("billing-close-btn");
    var okBtn = document.getElementById("billing-ok-btn");
    var timerEl = document.getElementById("billing-timer");
    var logoEl = document.getElementById("billing-page-logo");

    var DEFAULT_LOGO_URL = "/assets/billing_app/images/billing_logo.png";
    var STORAGE_ACTIVE_KEY = "sns_billing_active_cycle_state";
    var STORAGE_DISMISSED_PREFIX = "sns_billing_dismissed::";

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

    // ── Countdown Timer ──────────────────────────────────────────────────────

    var startTs = Date.now();

    function pad(n) { return n < 10 ? "0" + n : String(n); }

    function formatTime(secs) {
        if (secs <= 0) return "00:00:00:00 left";
        var d = Math.floor(secs / 86400);
        var h = Math.floor((secs % 86400) / 3600);
        var m = Math.floor((secs % 3600) / 60);
        var s = Math.floor(secs % 60);
        return pad(d) + ":" + pad(h) + ":" + pad(m) + ":" + pad(s) + " left";
    }

    var timerInterval;

    if (timerEl && (mode === "warning" || mode === "grace")) {
        function tick() {
            var elapsed = Math.floor((Date.now() - startTs) / 1000);
            var remaining = secondsLeft - elapsed;
            if (remaining <= 0) {
                timerEl.textContent = "EXPIRED";
                clearInterval(timerInterval);
                setTimeout(function () { window.location.reload(); }, 1500);
                return;
            }
            timerEl.textContent = formatTime(remaining);
        }
        tick();
        timerInterval = setInterval(tick, 1000);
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
    setInterval(pollLiveState, 15 * 1000);
})();
