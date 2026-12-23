// billing_popup.js — Always-Visible Billing Notification & Lockout Modal
// Bundled via billing_popup.bundle.js and loaded on Website, /login, and Desk routes.

var _initialized = false;
var _dismissedThisLoad = false;
var _countdownInterval = null;
var _pollInterval = null;
var _latestState = null;

var DEFAULT_LOGO_URL = "/assets/billing_app/images/billing_logo.png";

var FALLBACK_STATE = {
    is_enabled: true,
    show_popup: true,
    state: "warning",
    mode: "warning",
    lockdown_active: false,
    is_admin: false,
    is_guest: true,
    remaining_seconds: 0,
    logo_url: DEFAULT_LOGO_URL,
    notification_text: "Subscription notice: please review your billing status.",
    message: "Subscription notice: please review your billing status.",
    redirect_url: "/billing-page",
    show_popup_to_admin: true,
};

function pad(n) {
    return String(n).padStart(2, "0");
}

export function formatCountdown(sec) {
    if (sec <= 0) return "00:00:00:00 left";
    var d = Math.floor(sec / 86400);
    var h = Math.floor((sec % 86400) / 3600);
    var m = Math.floor((sec % 3600) / 60);
    var s = Math.floor(sec % 60);
    return pad(d) + ":" + pad(h) + ":" + pad(m) + ":" + pad(s) + " left";
}

function escapeHtml(str) {
    var d = document.createElement("div");
    d.appendChild(document.createTextNode(String(str)));
    return d.innerHTML;
}

function isAuthRoute(pathname) {
    return (
        pathname === "/login" ||
        pathname.indexOf("/login/") === 0 ||
        pathname === "/logout" ||
        pathname.indexOf("/billing_login") === 0
    );
}

function isBlockedLoginPayload(bodyText) {
    if (!bodyText) return false;
    return (
        bodyText.indexOf("billing_locked") !== -1 ||
        bodyText.indexOf("Subscription expired") !== -1 ||
        bodyText.indexOf("Only Administrator can log in") !== -1
    );
}

function handleBlockedLoginRedirect(redirectUrl) {
    _dismissedThisLoad = false;
    var target = redirectUrl || "/billing-page?status=expired";
    if (target.indexOf("status=") === -1) {
        target += (target.indexOf("?") === -1 ? "?" : "&") + "status=expired";
    }
    window.location.replace(target);
}

function hookBlockedLoginRedirect() {
    var pathname = window.location.pathname || "";
    if (!isAuthRoute(pathname)) return;

    if (window.jQuery && !window.__snsLoginAjaxHooked) {
        window.__snsLoginAjaxHooked = true;
        window.jQuery(document).ajaxComplete(function (_event, xhr, settings) {
            var url = (settings && settings.url) || "";
            if (url.indexOf("/api/method/login") === -1) return;
            if (xhr && (xhr.status === 401 || xhr.status === 403) && isBlockedLoginPayload(xhr.responseText || "")) {
                handleBlockedLoginRedirect(_latestState && _latestState.redirect_url);
            }
        });
    }

    if (window.fetch && !window.__snsLoginFetchHooked) {
        window.__snsLoginFetchHooked = true;
        var origFetch = window.fetch;
        window.fetch = function (input) {
            var reqUrl = typeof input === "string" ? input : (input && input.url) || "";
            return origFetch.apply(this, arguments).then(function (resp) {
                if (reqUrl.indexOf("/api/method/login") !== -1 && resp && (resp.status === 401 || resp.status === 403)) {
                    resp.clone()
                        .text()
                        .then(function (text) {
                            if (isBlockedLoginPayload(text)) {
                                handleBlockedLoginRedirect(_latestState && _latestState.redirect_url);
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
        "@keyframes snsTimerPulse { 0%, 100% { opacity: 1; } 50% { opacity: 0.72; } }" +
        "#snsBannerBackdrop {" +
            "position: fixed; inset: 0; z-index: 2147483639;" +
            "background: rgba(15, 23, 42, 0.72);" +
            "backdrop-filter: blur(10px); -webkit-backdrop-filter: blur(10px);" +
            "display: flex; align-items: center; justify-content: center; padding: 16px;" +
            "animation: snsPopupFadeIn 0.3s ease-out both;" +
        "}" +
        "#snsBannerBackdrop.snsHide { animation: snsPopupFadeOut 0.25s ease-in both; }" +
        "#snsBillingPopup {" +
            "width: 560px; max-width: 92vw; min-height: 360px;" +
            "background: rgba(15, 23, 42, 0.88);" +
            "backdrop-filter: blur(18px); -webkit-backdrop-filter: blur(18px);" +
            "border: 1px solid rgba(255, 255, 255, 0.18);" +
            "border-radius: 20px;" +
            "box-shadow: 0 24px 60px rgba(0, 0, 0, 0.55), inset 0 1px 0 rgba(255, 255, 255, 0.14);" +
            "position: relative; display: flex; flex-direction: column;" +
            "font-family: 'Inter', -apple-system, BlinkMacSystemFont, sans-serif;" +
            "color: #f8fafc; overflow: hidden;" +
        "}" +
        "#snsPopupContent {" +
            "padding: 28px 32px 28px; display: flex; flex-direction: column;" +
            "align-items: center; justify-content: center; text-align: center; flex: 1;" +
        "}" +
        ".billing-modal-logo {" +
            "display: block; margin: 0 auto 14px auto;" +
            "max-height: 56px; max-width: 220px; width: auto; height: auto; object-fit: contain;" +
        "}" +
        "#snsPopupClose {" +
            "position: absolute; top: 14px; right: 16px;" +
            "background: rgba(255, 255, 255, 0.12); color: #e2e8f0; border: none;" +
            "width: 34px; height: 34px; border-radius: 50%; font-size: 16px;" +
            "display: flex; align-items: center; justify-content: center;" +
            "cursor: pointer; transition: background 0.2s, color 0.2s; z-index: 10;" +
        "}" +
        "#snsPopupClose:hover { background: rgba(255, 255, 255, 0.25); color: #ffffff; }" +
        "#snsPopupBadge {" +
            "display: inline-block; font-size: 11px; font-weight: 700; text-transform: uppercase;" +
            "letter-spacing: 0.08em; padding: 5px 14px; border-radius: 999px; margin-bottom: 12px;" +
            "background: rgba(245, 158, 11, 0.2); color: #fcd34d; border: 1px solid rgba(245, 158, 11, 0.45);" +
        "}" +
        "#snsPopupBadge.snsActive { background: rgba(99, 102, 241, 0.22); color: #c7d2fe; border-color: rgba(99, 102, 241, 0.45); }" +
        "#snsPopupBadge.snsGrace { background: rgba(249, 115, 22, 0.22); color: #fdba74; border-color: rgba(249, 115, 22, 0.45); }" +
        "#snsPopupBadge.snsExpired { background: rgba(239, 68, 68, 0.22); color: #fca5a5; border-color: rgba(239, 68, 68, 0.45); }" +
        "#snsPopupTitle { font-size: 24px; font-weight: 800; color: #f8fafc; margin: 0 0 12px 0; }" +
        "#snsPopupNoticeBox {" +
            "width: 100%; max-width: 440px; margin: 0 auto 20px auto;" +
            "padding: 14px 18px; border-radius: 12px;" +
            "background: rgba(255, 255, 255, 0.07); border: 1px solid rgba(255, 255, 255, 0.14);" +
        "}" +
        "#snsPopupText {" +
            "font-size: 15px; font-weight: 500; color: #e2e8f0; line-height: 1.6;" +
            "margin: 0; white-space: pre-line; word-break: break-word;" +
        "}" +
        "#snsPopupTimerWrap {" +
            "background: rgba(239, 68, 68, 0.12); border: 1px solid rgba(239, 68, 68, 0.3);" +
            "border-radius: 14px; padding: 16px 22px; width: 100%; max-width: 440px; margin-bottom: 20px;" +
        "}" +
        "#snsPopupTimerLabel {" +
            "display: block; font-size: 11px; font-weight: 700; color: #94a3b8;" +
            "text-transform: uppercase; letter-spacing: 1px; margin-bottom: 6px;" +
        "}" +
        "#snsPopupTimer {" +
            "display: block; font-family: 'SF Mono', 'Courier New', monospace;" +
            "font-size: 28px; font-weight: 800; color: #f87171; letter-spacing: 1.5px;" +
            "animation: snsTimerPulse 2s infinite;" +
        "}" +
        "#snsPopupActions { display: flex; gap: 10px; justify-content: center; flex-wrap: wrap; }" +
        ".snsPopupBtn {" +
            "display: inline-flex; align-items: center; justify-content: center;" +
            "padding: 10px 20px; border-radius: 10px; font-size: 13px; font-weight: 600;" +
            "cursor: pointer; border: none; text-decoration: none; transition: opacity 0.15s, transform 0.15s;" +
        "}" +
        ".snsPopupBtn:hover { opacity: 0.9; transform: translateY(-1px); }" +
        ".snsPopupBtnPrimary { background: linear-gradient(135deg, #6366f1 0%, #4f46e5 100%); color: #ffffff; }" +
        ".snsPopupBtnGhost { background: rgba(255, 255, 255, 0.12); color: #e2e8f0; border: 1px solid rgba(255, 255, 255, 0.18); }";
    (document.head || document.documentElement).appendChild(s);
}

function attachLogoFallback(imgEl) {
    if (!imgEl) return;
    imgEl.addEventListener("error", function () {
        if (!imgEl.dataset.fallbackTried && imgEl.getAttribute("src") !== DEFAULT_LOGO_URL) {
            imgEl.dataset.fallbackTried = "1";
            imgEl.src = DEFAULT_LOGO_URL;
        } else {
            imgEl.style.display = "none";
        }
    });
}

function removeBanner(withAnimation) {
    if (_countdownInterval) {
        clearInterval(_countdownInterval);
        _countdownInterval = null;
    }
    var bd = document.getElementById("snsBannerBackdrop");
    if (!bd) return;
    if (withAnimation) {
        bd.classList.add("snsHide");
        setTimeout(function () {
            if (bd.parentNode) bd.remove();
        }, 280);
    } else {
        bd.remove();
    }
}

function dismissBanner() {
    _dismissedThisLoad = true;
    removeBanner(true);
}

function showBanner(data) {
    if (!document.body) return;
    ensureStyles();
    removeBanner(false);

    var state = data.state || data.mode || "warning";
    var remainingRaw = data.remaining_seconds !== undefined ? data.remaining_seconds : data.seconds_left;
    var secondsLeft = parseInt(remainingRaw || 0, 10) || 0;
    var msg = (data.notification_text || data.message || FALLBACK_STATE.notification_text).trim();
    if (!msg) msg = FALLBACK_STATE.notification_text;
    var logoUrl = (data.logo_url || DEFAULT_LOGO_URL).trim();
    var redirectUrl = data.redirect_url || "/billing-page";
    var isExpired = state === "expired" || Boolean(data.lockdown_active);
    var isAdmin = Boolean(data.is_admin);
    var isGuest = Boolean(data.is_guest);
    var onAuthRoute = isAuthRoute(window.location.pathname || "");
    var lockModal = isExpired && !isAdmin && !isGuest && !onAuthRoute;

    var badgeText = "Subscription Notice";
    var badgeClass = "";
    var titleText = "Subscription Notice";

    if (state === "active" || state === "normal") {
        badgeText = "Subscription Active";
        badgeClass = "snsActive";
        titleText = "Subscription Status";
    } else if (state === "warning") {
        badgeText = "Expiring Soon";
        titleText = "Subscription Expiring Soon";
    } else if (state === "grace") {
        badgeText = "Grace Period Active";
        badgeClass = "snsGrace";
        titleText = "Grace Period Active";
    } else if (isExpired) {
        badgeText = "Subscription Expired";
        badgeClass = "snsExpired";
        titleText = "Subscription Expired";
    }

    var backdrop = document.createElement("div");
    backdrop.id = "snsBannerBackdrop";

    var popup = document.createElement("div");
    popup.id = "snsBillingPopup";
    popup.setAttribute("role", "dialog");
    popup.setAttribute("aria-modal", "true");
    popup.addEventListener("click", function (e) {
        e.stopPropagation();
    });

    var closeHtml = lockModal ? "" : '<button id="snsPopupClose" type="button" aria-label="Close">&#x2715;</button>';
    var timerHtml = isExpired
        ? '<span id="snsPopupTimer" style="animation:none;color:#fca5a5;">EXPIRED</span>'
        : '<span id="snsPopupTimer">' + formatCountdown(secondsLeft) + "</span>";
    var dismissBtnHtml = lockModal
        ? ""
        : '<button id="snsPopupDismiss" type="button" class="snsPopupBtn snsPopupBtnGhost">' +
              (onAuthRoute ? "Continue to Sign In" : "Dismiss") +
          "</button>";

    popup.innerHTML =
        closeHtml +
        '<div id="snsPopupContent">' +
            '<img id="snsPopupLogo" class="billing-modal-logo" src="' + escapeHtml(logoUrl) + '" alt="Billing Logo">' +
            '<div id="snsPopupBadge" class="' + badgeClass + '">' + badgeText + "</div>" +
            '<h2 id="snsPopupTitle">' + titleText + "</h2>" +
            '<div id="snsPopupNoticeBox"><p id="snsPopupText"></p></div>' +
            '<div id="snsPopupTimerWrap">' +
                '<span id="snsPopupTimerLabel">Time Remaining</span>' +
                timerHtml +
            "</div>" +
            '<div id="snsPopupActions">' +
                '<a href="' + escapeHtml(redirectUrl) + '" class="snsPopupBtn snsPopupBtnPrimary">Open Billing Notice</a>' +
                dismissBtnHtml +
            "</div>" +
        "</div>";

    backdrop.appendChild(popup);
    document.body.appendChild(backdrop);

    var textEl = document.getElementById("snsPopupText");
    if (textEl) textEl.textContent = msg;

    attachLogoFallback(document.getElementById("snsPopupLogo"));

    if (!lockModal) {
        backdrop.addEventListener("click", dismissBanner);
        var closeBtn = document.getElementById("snsPopupClose");
        if (closeBtn) closeBtn.addEventListener("click", dismissBanner);
        var dismissBtn = document.getElementById("snsPopupDismiss");
        if (dismissBtn) dismissBtn.addEventListener("click", dismissBanner);
    }

    if (!isExpired && secondsLeft > 0) {
        var startMs = Date.now();
        _countdownInterval = setInterval(function () {
            var remaining = secondsLeft - Math.floor((Date.now() - startMs) / 1000);
            var timerEl = document.getElementById("snsPopupTimer");
            if (remaining <= 0) {
                clearInterval(_countdownInterval);
                _countdownInterval = null;
                if (timerEl) timerEl.textContent = "00:00:00:00 left";
                setTimeout(function () {
                    window.location.reload();
                }, 1500);
                return;
            }
            if (timerEl) timerEl.textContent = formatCountdown(remaining);
        }, 1000);
    }
}

function applyBillingState(msg) {
    if (!msg) return;
    _latestState = msg;

    var pathname = window.location.pathname || "";
    var onAuthRoute = isAuthRoute(pathname);
    var state = msg.state || msg.mode || "warning";
    var isLocked = state === "expired" || Boolean(msg.lockdown_active);

    if (msg.is_admin && !msg.show_popup_to_admin) {
        return;
    }

    if (isLocked && !msg.is_admin && !msg.is_guest && !onAuthRoute) {
        showBanner(msg);
        window.location.replace(msg.redirect_url || "/billing-page");
        return;
    }

    if (_dismissedThisLoad) {
        return;
    }

    if (msg.show_popup || onAuthRoute) {
        showBanner(msg);
    } else {
        removeBanner(false);
    }
}

function fetchAndShow() {
    if (_dismissedThisLoad) return;
    if (document.getElementById("snsBannerBackdrop")) return;

    if (window.__BILLING_STATE__) {
        applyBillingState(window.__BILLING_STATE__);
    }

    fetch("/api/method/billing_app.api.get_billing_state", {
        method: "GET",
        credentials: "same-origin",
        headers: {
            Accept: "application/json",
            "X-Requested-With": "XMLHttpRequest",
        },
    })
        .then(function (r) {
            if (!r.ok) return null;
            return r.json();
        })
        .then(function (data) {
            if (!data || !data.message) {
                if (!document.getElementById("snsBannerBackdrop")) {
                    applyBillingState(window.__BILLING_STATE__ || FALLBACK_STATE);
                }
                return;
            }
            applyBillingState(data.message);
        })
        .catch(function () {
            if (!document.getElementById("snsBannerBackdrop")) {
                applyBillingState(window.__BILLING_STATE__ || FALLBACK_STATE);
            }
        });
}

export function initBillingPopup() {
    if (_initialized) return;
    _initialized = true;

    var path = window.location.pathname || "";
    if (path.indexOf("/billing-page") === 0 || path.indexOf("/grace_period") === 0) {
        return;
    }

    if (window.location.search && window.location.search.indexOf("billing_expired=1") !== -1) {
        _dismissedThisLoad = false;
    }

    hookBlockedLoginRedirect();

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", function () {
            hookBlockedLoginRedirect();
            fetchAndShow();
        });
    } else {
        fetchAndShow();
    }

    document.addEventListener("keydown", function (e) {
        if (e.key !== "Escape") return;
        var closeBtn = document.getElementById("snsPopupClose");
        if (closeBtn) dismissBanner();
    });

    _pollInterval = setInterval(function () {
        if (!_dismissedThisLoad && !document.getElementById("snsBannerBackdrop")) {
            fetchAndShow();
        }
    }, 90 * 1000);
}
