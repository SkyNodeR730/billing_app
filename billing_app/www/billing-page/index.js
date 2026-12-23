(function () {
    "use strict";

    var billing = window.__BILLING__ || { mode: "normal", seconds_left: 0, access_blocked: false };

    var mode         = billing.mode;
    var secondsLeft  = parseInt(billing.seconds_left, 10) || 0;
    var accessBlocked = billing.access_blocked;

    var backdrop  = document.getElementById("billing-backdrop");
    var card      = document.getElementById("billing-card");
    var closeBtn  = document.getElementById("billing-close-btn");
    var okBtn     = document.getElementById("billing-ok-btn");
    var timerEl   = document.getElementById("billing-timer");
    var logoEl    = document.getElementById("billing-page-logo");

    var DEFAULT_LOGO_URL = "/assets/billing_app/images/billing_logo.png";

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

    // ── Countdown Timer ──────────────────────────────────────────────────────

    var startTs = Date.now();

    function pad(n) { return n < 10 ? "0" + n : String(n); }

    function formatTime(secs) {
        if (secs <= 0) return "00:00:00:00";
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
                // Page expired mid-session — reload to get updated server context
                setTimeout(function () { window.location.reload(); }, 2000);
                return;
            }
            timerEl.textContent = formatTime(remaining);
        }
        tick();
        timerInterval = setInterval(tick, 1000);
    }

    // ── Close / Dismiss Logic ────────────────────────────────────────────────

    function dismiss() {
        // In expired mode — cannot dismiss, redirect back to billing page
        if (mode === "expired" || accessBlocked) {
            // Bounce back: remove hash/query and keep them here
            window.history.replaceState({}, "", "/billing-page");
            return;
        }
        // Warning/Grace mode — allow user to continue to the system
        window.location.href = "/";
    }

    // Close button
    if (closeBtn) {
        if (mode === "expired" || accessBlocked) {
            // Hide X in lockout modes — clicking backdrop also does nothing
            closeBtn.style.display = "none";
        } else {
            closeBtn.addEventListener("click", dismiss);
        }
    }

    // Backdrop click
    if (backdrop) {
        backdrop.addEventListener("click", function () {
            dismiss();
        });
    }

    // Escape key — in warning/grace mode
    document.addEventListener("keydown", function (e) {
        if (e.key === "Escape" && (mode === "warning" || mode === "grace") && !accessBlocked) {
            dismiss();
        }
    });

    // "Continue to System" button (warning mode only)
    if (okBtn) {
        okBtn.addEventListener("click", function () {
            window.location.href = "/";
        });
    }

    // ── Back-navigation guard for locked users ───────────────────────────────
    // Prevent browser back button escaping the lockout page
    if (mode === "expired" || accessBlocked) {
        history.pushState(null, "", window.location.href);
        window.addEventListener("popstate", function () {
            history.pushState(null, "", window.location.href);
        });
    }

})();
