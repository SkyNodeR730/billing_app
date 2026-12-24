(function () {
    "use strict";

    var billing = window.__BILLING__ || {
        mode: "active",
        state: "active",
        is_expired: false,
        is_admin: false,
        show_countdown: false,
        grace_remaining_seconds: 0,
        seconds_left: 0,
        server_now_iso: "",
        grace_end_iso: "",
        cycle_key: "",
        end_date: "",
        grace_end_date: "",
        popup_title: "Subscription Notice",
        notification_text: "",
        logo_url: "/assets/billing_app/images/billing_logo.png",
        default_logo_url: "/assets/billing_app/images/billing_logo.png",
        access_blocked: false
    };

    var DEFAULT_LOGO = billing.default_logo_url || "/assets/billing_app/images/billing_logo.png";
    var mode = billing.state || billing.mode || "active";
    var isAdmin = Boolean(billing.is_admin);
    var accessBlocked = Boolean(billing.access_blocked || (mode === "expired" && !isAdmin));
    var showCountdown = Boolean(billing.show_countdown && (mode === "grace" || mode === "expired"));
    var timerInterval = null;
    var backGuardAttached = false;
    var clockOffsetMs = 0;

    var backdrop = document.getElementById("billing-backdrop");
    var closeBtn = document.getElementById("billing-close-btn");
    var okBtn = document.getElementById("billing-ok-btn");
    var badgeEl = document.getElementById("billing-badge");
    var headingEl = document.getElementById("billing-heading");
    var noticeTextEl = document.getElementById("billing-notice-text");
    var timerWrap = document.getElementById("billing-timer-wrap");
    var timerLabel = document.getElementById("billing-timer-label");
    var timerEl = document.getElementById("billing-timer");
    var actionsEl = document.getElementById("billing-actions");
    var logoEl = document.getElementById("billing-page-logo");

    function pad(n) {
        return n < 10 ? "0" + n : String(n);
    }

    function formatCountdown(secs) {
        var safe = Math.max(0, Math.floor(Number(secs) || 0));
        var d = Math.floor(safe / 86400);
        var h = Math.floor((safe % 86400) / 3600);
        var m = Math.floor((safe % 3600) / 60);
        var s = Math.floor(safe % 60);
        return pad(d) + ":" + pad(h) + ":" + pad(m) + ":" + pad(s) + " left";
    }

    function clearTimer() {
        if (timerInterval !== null) {
            clearInterval(timerInterval);
            timerInterval = null;
        }
    }

    function applyLogo(url) {
        if (!logoEl) return;
        var primary = url || DEFAULT_LOGO;
        logoEl.dataset.fallbackTried = "";
        logoEl.style.display = "";
        logoEl.src = primary;
    }

    if (logoEl) {
        logoEl.addEventListener("error", function () {
            if (!logoEl.dataset.fallbackTried && logoEl.getAttribute("src") !== DEFAULT_LOGO) {
                logoEl.dataset.fallbackTried = "1";
                logoEl.src = DEFAULT_LOGO;
            } else {
                logoEl.style.display = "none";
            }
        });
        applyLogo(billing.logo_url || DEFAULT_LOGO);
    }

    function computeOffset(serverNowIso) {
        if (!serverNowIso) return 0;
        var parsed = Date.parse(serverNowIso);
        return Number.isNaN(parsed) ? 0 : parsed - Date.now();
    }

    function resolveTargetMs(data) {
        if (data && data.grace_end_iso) {
            var parsed = Date.parse(data.grace_end_iso);
            if (!Number.isNaN(parsed)) return parsed;
        }
        var secs = Number((data && (data.grace_remaining_seconds !== undefined ? data.grace_remaining_seconds : data.seconds_left)) || 0);
        return (Date.now() + clockOffsetMs) + Math.max(0, secs) * 1000;
    }

    function attachBackGuard() {
        if (backGuardAttached) return;
        backGuardAttached = true;
        window.history.pushState(null, "", window.location.href);
        window.addEventListener("popstate", function () {
            if (accessBlocked) {
                window.history.pushState(null, "", window.location.href);
            }
        });
    }

    function renderActionsForState(currentMode) {
        if (!actionsEl) return;
        if (currentMode === "expired") {
            actionsEl.innerHTML = isAdmin
                ? '<a href="/app" id="billing-admin-home-btn" class="billing-btn billing-btn-primary">Continue to Desk</a>' +
                  '<a href="mailto:admin@example.com" class="billing-btn billing-btn-danger">Contact Administrator</a>'
                : '<a href="/login" id="billing-login-btn" class="billing-btn billing-btn-primary">Administrator Sign In</a>' +
                  '<a href="mailto:admin@example.com" class="billing-btn billing-btn-danger">Contact Administrator</a>';
        } else {
            actionsEl.innerHTML = '<button id="billing-ok-btn" class="billing-btn billing-btn-primary">Continue to System</button>';
            var newOkBtn = document.getElementById("billing-ok-btn");
            if (newOkBtn) {
                newOkBtn.addEventListener("click", function () {
                    window.location.href = "/";
                });
            }
        }
    }

    function applyExpiredUI(data) {
        clearTimer();
        mode = "expired";
        isAdmin = Boolean(data ? data.is_admin : isAdmin);
        accessBlocked = !isAdmin;
        showCountdown = true;

        if (badgeEl) {
            badgeEl.className = "billing-page-badge badge-expired";
            badgeEl.textContent = "Subscription Expired";
        }
        if (headingEl && data && data.popup_title) {
            headingEl.textContent = data.popup_title;
        } else if (headingEl) {
            headingEl.textContent = "Subscription Expired";
        }
        if (noticeTextEl && data && (data.popup_message || data.notification_text)) {
            noticeTextEl.textContent = data.popup_message || data.notification_text;
        }
        if (timerWrap) timerWrap.style.display = "";
        if (timerLabel) timerLabel.textContent = "Grace Period Ended";
        if (timerEl) {
            timerEl.classList.add("expired-timer");
            timerEl.textContent = "00:00:00:00 left";
        }
        if (closeBtn) {
            closeBtn.style.display = accessBlocked ? "none" : "";
        }
        renderActionsForState("expired");
        if (accessBlocked) {
            attachBackGuard();
        }
    }

    function applyStateFromServer(data) {
        if (!data) return;
        var nextMode = data.state || data.mode || "active";
        isAdmin = Boolean(data.is_admin);
        clockOffsetMs = computeOffset(data.server_now_iso);
        applyLogo(data.logo_url || DEFAULT_LOGO);

        if (nextMode === "active") {
            clearTimer();
            window.location.href = "/";
            return;
        }

        if (nextMode === "expired" || data.is_expired) {
            applyExpiredUI(data);
            return;
        }

        mode = nextMode;
        accessBlocked = false;
        showCountdown = Boolean(data.show_countdown && nextMode === "grace");

        if (closeBtn) closeBtn.style.display = "";
        if (badgeEl) {
            badgeEl.className = "billing-page-badge " + (nextMode === "warning" ? "badge-warning" : "badge-grace");
            badgeEl.textContent = nextMode === "warning" ? "Subscription Expiring Soon" : "Grace Period Active";
        }
        if (headingEl && data.popup_title) {
            headingEl.textContent = data.popup_title;
        }
        if (noticeTextEl) {
            noticeTextEl.textContent = data.popup_message || data.notification_text || "";
        }
        renderActionsForState(nextMode);

        if (showCountdown) {
            startCountdown(data);
        } else {
            clearTimer();
            if (timerWrap) timerWrap.style.display = "none";
        }
    }

    function pollServerState() {
        var url = "/api/method/billing_app.api.get_billing_state?_=" + Date.now();
        return fetch(url, { credentials: "include", cache: "no-store" })
            .then(function (r) { return r.ok ? r.json() : null; })
            .then(function (json) {
                var data = json && json.message ? json.message : null;
                if (data && data.state !== "error" && data.state !== "unconfigured") {
                    applyStateFromServer(data);
                }
            })
            .catch(function () {});
    }

    function startCountdown(data) {
        clearTimer();
        if (!timerEl) return;
        if (timerWrap) timerWrap.style.display = "";
        if (timerLabel) timerLabel.textContent = "Grace Period Ends In";
        timerEl.classList.remove("expired-timer");

        var targetMs = resolveTargetMs(data);

        function tick() {
            var remainingSecs = Math.max(0, Math.ceil((targetMs - (Date.now() + clockOffsetMs)) / 1000));
            timerEl.textContent = formatCountdown(remainingSecs);
            if (remainingSecs <= 0) {
                applyExpiredUI(data);
                pollServerState();
            }
        }

        tick();
        if (mode === "grace") {
            timerInterval = setInterval(tick, 1000);
        }
    }

    function dismiss() {
        if (mode === "expired" || accessBlocked) {
            window.history.replaceState({}, "", "/billing-page");
            return;
        }
        window.location.href = "/";
    }

    clockOffsetMs = computeOffset(billing.server_now_iso);

    if (mode === "grace" && showCountdown) {
        startCountdown(billing);
    } else if (mode === "expired") {
        applyExpiredUI(billing);
    } else {
        clearTimer();
        if (timerWrap) timerWrap.style.display = "none";
    }

    if (closeBtn) {
        if (accessBlocked) {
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

    if (accessBlocked) {
        attachBackGuard();
    }

    window.addEventListener("beforeunload", clearTimer);

    // Confirm latest server state (handles rollover or mid-load expiry immediately)
    pollServerState();
})();
