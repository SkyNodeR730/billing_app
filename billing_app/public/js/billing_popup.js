// billing_popup.js — Public Site & Desk Billing Notification Popup
// Bundled by billing_popup.bundle.js for /login, website routes, and Desk.

(function () {
    "use strict";

    if (window.__snsBillingPopupLoaded) {
        return;
    }
    window.__snsBillingPopupLoaded = true;

    var path = window.location.pathname || "";
    if (path.indexOf("/billing-page") === 0 || path.indexOf("/grace_period") === 0) {
        return;
    }

    var _dismissedMode = null;
    var _dismissedAuthLockedInMemory = false;
    var _countdownInterval = null;
    var _pollInterval = null;

    function isDismissed(mode) {
        return _dismissedMode !== null && _dismissedMode === mode;
    }

    function pad(n) {
        return String(n).padStart(2, "0");
    }

    function formatCountdown(sec) {
        if (sec <= 0) return "00d 00h 00m 00s";
        var d = Math.floor(sec / 86400);
        var h = Math.floor((sec % 86400) / 3600);
        var m = Math.floor((sec % 3600) / 60);
        var s = Math.floor(sec % 60);
        return pad(d) + "d " + pad(h) + "h " + pad(m) + "m " + pad(s) + "s";
    }

    function escapeHtml(str) {
        var d = document.createElement("div");
        d.appendChild(document.createTextNode(String(str)));
        return d.innerHTML;
    }

    function isAuthPage(pathname) {
        return pathname === "/login" || pathname.indexOf("/login/") === 0 || pathname.indexOf("/billing_login") === 0;
    }

    function isBlockedPayload(bodyText) {
        if (!bodyText) return false;
        return (
            bodyText.indexOf("billing_locked") !== -1 ||
            bodyText.indexOf("Only Administrator can log in") !== -1 ||
            bodyText.indexOf("Subscription expired") !== -1
        );
    }

    function hookBlockedLoginRedirect() {
        if (!isAuthPage(window.location.pathname || "")) return;

        if (window.jQuery && !window.__snsLoginAjaxHooked) {
            window.__snsLoginAjaxHooked = true;
            window.jQuery(document).ajaxComplete(function (_e, xhr) {
                if (xhr && (xhr.status === 401 || xhr.status === 403) && isBlockedPayload(xhr.responseText || "")) {
                    window.location.replace("/billing-page?status=expired");
                }
            });
        }

        if (window.fetch && !window.__snsLoginFetchHooked) {
            window.__snsLoginFetchHooked = true;
            var origFetch = window.fetch;
            window.fetch = function () {
                return origFetch.apply(this, arguments).then(function (resp) {
                    if (resp && (resp.status === 401 || resp.status === 403)) {
                        resp.clone()
                            .text()
                            .then(function (text) {
                                if (isBlockedPayload(text)) {
                                    window.location.replace("/billing-page?status=expired");
                                }
                            })
                            .catch(function () {});
                    }
                    return resp;
                });
            };
        }
    }

    function ensureStyles() {
        if (document.getElementById("snsBillingStyles")) return;
        var s = document.createElement("style");
        s.id = "snsBillingStyles";
        s.textContent =
            "@keyframes snsPopupFadeIn { from { opacity: 0; transform: scale(0.95); } to { opacity: 1; transform: scale(1); } }" +
            "@keyframes snsPopupFadeOut { from { opacity: 1; transform: scale(1); } to { opacity: 0; transform: scale(0.95); } }" +
            "@keyframes snsTimerPulse { 0%, 100% { opacity: 1; } 50% { opacity: 0.7; } }" +
            "#snsBannerBackdrop {" +
                "position: fixed; inset: 0; z-index: 2147483639;" +
                "background: rgba(0, 0, 0, 0.6); backdrop-filter: blur(4px); -webkit-backdrop-filter: blur(4px);" +
                "display: flex; align-items: center; justify-content: center;" +
                "animation: snsPopupFadeIn 0.3s ease-out both;" +
            "}" +
            "#snsBannerBackdrop.snsHide {" +
                "animation: snsPopupFadeOut 0.25s ease-in both;" +
            "}" +
            "#snsBillingPopup {" +
                "width: 600px; max-width: 90vw; min-height: 340px;" +
                "background: #ffffff; border-radius: 16px;" +
                "box-shadow: 0 20px 40px rgba(0,0,0,0.4);" +
                "position: relative; display: flex; flex-direction: column;" +
                "font-family: 'Inter', -apple-system, BlinkMacSystemFont, sans-serif;" +
                "overflow: hidden;" +
            "}" +
            "#snsPopupImage {" +
                "width: 100%; height: 180px; object-fit: cover; background: #f1f5f9;" +
            "}" +
            "#snsPopupContent {" +
                "padding: 24px 32px 32px 32px;" +
                "display: flex; flex-direction: column; align-items: center; text-align: center; flex: 1;" +
            "}" +
            "#snsPopupClose {" +
                "position: absolute; top: 16px; right: 16px;" +
                "background: rgba(0,0,0,0.5); color: #fff; border: none;" +
                "width: 32px; height: 32px; border-radius: 50%;" +
                "font-size: 16px; display: flex; align-items: center; justify-content: center;" +
                "cursor: pointer; transition: background 0.2s; z-index: 10;" +
            "}" +
            "#snsPopupClose:hover { background: rgba(0,0,0,0.8); }" +
            "#snsPopupTitle {" +
                "font-size: 24px; font-weight: 800; color: #1e293b; margin: 0 0 12px 0;" +
            "}" +
            "#snsPopupText {" +
                "font-size: 15px; color: #475569; line-height: 1.5; margin: 0 0 24px 0; white-space: pre-line;" +
            "}" +
            "#snsPopupTimerWrap {" +
                "background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 12px;" +
                "padding: 16px 24px; display: inline-block; width: 100%; max-width: 400px; margin-bottom: 16px;" +
            "}" +
            "#snsPopupTimerLabel {" +
                "display: block; font-size: 11px; font-weight: 700; color: #64748b; text-transform: uppercase; letter-spacing: 1px; margin-bottom: 8px;" +
            "}" +
            "#snsPopupTimer {" +
                "display: block; font-family: 'SF Mono', 'Courier New', monospace; font-size: 28px; font-weight: 800; color: #ef4444; letter-spacing: 2px;" +
                "animation: snsTimerPulse 2s infinite;" +
            "}" +
            ".snsPopupActionBtn {" +
                "margin-top: 4px; padding: 10px 20px; border-radius: 8px; border: 1px solid #cbd5e1;" +
                "background: #1e293b; color: #ffffff; font-size: 13px; font-weight: 600; cursor: pointer;" +
            "}";
        (document.head || document.documentElement).appendChild(s);
    }

    function clearTimer() {
        if (_countdownInterval) {
            clearInterval(_countdownInterval);
            _countdownInterval = null;
        }
    }

    function removeBanner(withAnimation) {
        clearTimer();
        var bd = document.getElementById("snsBannerBackdrop");
        if (!bd) return;
        if (withAnimation) {
            bd.classList.add("snsHide");
            setTimeout(function () {
                if (bd.parentNode) bd.remove();
            }, 300);
        } else {
            bd.remove();
        }
    }

    function dismissBanner(mode, isLockedOnAuth) {
        if (isLockedOnAuth) {
            _dismissedAuthLockedInMemory = true;
        } else {
            _dismissedMode = mode;
        }
        removeBanner(true);
    }

    function showBanner(data) {
        if (!document.body) return;
        ensureStyles();
        removeBanner(false);

        var mode = data.state || data.mode || "expired";
        var secondsLeft = parseInt(data.seconds_left || 0, 10) || 0;
        var msg = data.notification_text || "Your subscription requires attention. Please contact the administrator.";
        var imageUrl = data.banner_image || "";
        var isExpired = mode === "expired" || Boolean(data.is_expired) || Boolean(data.block_non_admin_login);
        var isAdmin = Boolean(data.is_admin);
        var onAuthRoute = isAuthPage(window.location.pathname || "");
        var canDismiss = !isExpired || isAdmin;

        var titleText = "Notification";
        if (mode === "warning") titleText = "Subscription Expiring Soon";
        if (mode === "grace") titleText = "Grace Period Active";
        if (isExpired) titleText = "Subscription Expired";

        var backdrop = document.createElement("div");
        backdrop.id = "snsBannerBackdrop";
        backdrop.dataset.mode = mode;
        if (canDismiss) {
            backdrop.addEventListener("click", function () {
                dismissBanner(mode, false);
            });
        }

        var popup = document.createElement("div");
        popup.id = "snsBillingPopup";
        popup.addEventListener("click", function (e) {
            e.stopPropagation();
        });

        var closeHtml = canDismiss ? '<button id="snsPopupClose" type="button" aria-label="Close">&#x2715;</button>' : "";
        var imgHtml = imageUrl ? '<img id="snsPopupImage" src="' + escapeHtml(imageUrl) + '" alt="Banner">' : "";
        var timerHtml = isExpired
            ? '<span id="snsPopupTimer" style="animation:none;color:#64748b;">EXPIRED</span>'
            : '<span id="snsPopupTimer">' + formatCountdown(secondsLeft) + "</span>";
        var adminAuthBtnHtml =
            isExpired && onAuthRoute && !isAdmin
                ? '<button id="snsPopupAdminLoginBtn" type="button" class="snsPopupActionBtn">Administrator Sign In</button>'
                : "";

        popup.innerHTML =
            closeHtml +
            imgHtml +
            '<div id="snsPopupContent">' +
                '<h2 id="snsPopupTitle">' + titleText + "</h2>" +
                '<p id="snsPopupText">' + escapeHtml(msg) + "</p>" +
                '<div id="snsPopupTimerWrap">' +
                    '<span id="snsPopupTimerLabel">Time Remaining</span>' +
                    timerHtml +
                "</div>" +
                adminAuthBtnHtml +
            "</div>";

        backdrop.appendChild(popup);
        document.body.appendChild(backdrop);

        var closeBtn = document.getElementById("snsPopupClose");
        if (closeBtn) {
            closeBtn.addEventListener("click", function () {
                dismissBanner(mode, false);
            });
        }

        var adminBtn = document.getElementById("snsPopupAdminLoginBtn");
        if (adminBtn) {
            adminBtn.addEventListener("click", function () {
                dismissBanner(mode, true);
            });
        }

        if (!isExpired && secondsLeft > 0) {
            var targetEndMs = Date.now() + secondsLeft * 1000;
            _countdownInterval = setInterval(function () {
                var remaining = Math.ceil((targetEndMs - Date.now()) / 1000);
                var timerEl = document.getElementById("snsPopupTimer");
                if (!timerEl) {
                    clearTimer();
                    return;
                }
                if (remaining <= 0) {
                    clearTimer();
                    timerEl.textContent = "00d 00h 00m 00s";
                    setTimeout(function () {
                        fetchAndShow(true);
                    }, 1500);
                    return;
                }
                timerEl.textContent = formatCountdown(remaining);
            }, 1000);
        }
    }

    function fetchAndShow(forceRefresh) {
        if (!document.body) return;

        fetch("/api/method/billing_app.api.get_billing_state?_=" + Date.now(), {
            method: "GET",
            credentials: "same-origin",
            cache: "no-store",
            headers: {
                Accept: "application/json",
                "Cache-Control": "no-cache",
                "X-Requested-With": "XMLHttpRequest",
            },
        })
            .then(function (r) {
                return r.ok ? r.json() : null;
            })
            .then(function (data) {
                if (!data || !data.message) return;
                var msg = data.message;
                var mode = msg.state || msg.mode || "active";
                var isExpired = mode === "expired" || Boolean(msg.is_expired) || Boolean(msg.block_non_admin_login);
                var onAuthRoute = isAuthPage(window.location.pathname || "");

                if (!msg.is_enabled || !msg.show_popup) {
                    _dismissedMode = null;
                    _dismissedAuthLockedInMemory = false;
                    removeBanner(false);
                    return;
                }

                if (isExpired && !msg.is_admin && !msg.is_guest && !onAuthRoute) {
                    window.location.replace(msg.redirect_url || "/billing-page");
                    return;
                }

                if (isExpired && onAuthRoute && _dismissedAuthLockedInMemory) {
                    return;
                }

                if (!forceRefresh && !isExpired && isDismissed(mode)) {
                    return;
                }

                var existing = document.getElementById("snsBannerBackdrop");
                if (existing && existing.dataset.mode === mode && !forceRefresh) {
                    return;
                }

                showBanner(msg);
            })
            .catch(function () {});
    }

    hookBlockedLoginRedirect();

    if (!document.body || document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", function () {
            hookBlockedLoginRedirect();
            fetchAndShow(true);
        });
    } else {
        fetchAndShow(true);
    }

    if (window.frappe && window.frappe.router && typeof window.frappe.router.on === "function") {
        window.frappe.router.on("change", function () {
            fetchAndShow(false);
        });
    }

    _pollInterval = setInterval(function () {
        fetchAndShow(false);
    }, 60 * 1000);
})();
