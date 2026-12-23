// billing_popup.js — 2-Day Warning, Clock-Synced Grace Countdown, and Expiry Lockout Modal
// Written as an idempotent IIFE so it works both when bundled via billing_popup.bundle.js (esbuild)
// and when loaded directly as a classic script without syntax errors.

(function (globalScope) {
    "use strict";

    var _countdownInterval = null;
    var _pollInterval = null;
    var _latestState = null;
    var _activeCycleStateKey = null;
    var _renderedCycleStateKey = null;
    var _renderedGraceEndIso = null;
    var _renderedLogoUrl = null;
    var _dismissedAuthLockedInMemory = false;
    var _hasAppliedBootState = false;
    var _lastPollAtMs = 0;
    var _clockOffsetMs = 0;
    var _clockOffsetSynced = false;

    var DEFAULT_LOGO_URL = "/assets/billing_app/images/billing_logo.png";
    var DEFAULT_WARNING_TITLE = "Subscription Expiring Soon";
    var DEFAULT_WARNING_MESSAGE = "Subscription notice: please review your billing status.";
    var STORAGE_ACTIVE_KEY = "sns_billing_active_cycle_state";
    var STORAGE_COUNTDOWN_KEY = "sns_billing_countdown_state";
    var STORAGE_DISMISSED_PREFIX = "sns_billing_dismissed::";

    var FALLBACK_STATE = {
        show_popup: false,
        show_countdown: false,
        allow_dismiss: true,
        state: "active",
        mode: "active",
        is_expired: false,
        block_non_admin_login: false,
        cycle_key: "failsafe",
        is_admin: false,
        is_guest: true,
        grace_remaining_seconds: 0,
        remaining_seconds: 0,
        logo_url: DEFAULT_LOGO_URL,
        popup_title: DEFAULT_WARNING_TITLE,
        popup_message: DEFAULT_WARNING_MESSAGE,
        notification_text: DEFAULT_WARNING_MESSAGE,
        message: DEFAULT_WARNING_MESSAGE,
        redirect_url: "/billing-page",
    };

    function pad(n) {
        return String(n).padStart(2, "0");
    }

    function formatCountdown(sec) {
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
                : (data && data.remaining_seconds)) || 0,
            10
        ) || 0;
        return Date.now() + _clockOffsetMs + fallbackSecs * 1000;
    }

    function getGraceRemainingMs(graceEndMs) {
        return graceEndMs - (Date.now() + _clockOffsetMs);
    }

    function clearCountdownInterval() {
        if (_countdownInterval) {
            clearInterval(_countdownInterval);
            _countdownInterval = null;
        }
        if (globalScope.__snsBillingCountdownInterval) {
            clearInterval(globalScope.__snsBillingCountdownInterval);
            globalScope.__snsBillingCountdownInterval = null;
        }
    }

    function clearPollInterval() {
        if (_pollInterval) {
            clearInterval(_pollInterval);
            _pollInterval = null;
        }
        if (globalScope.__snsBillingPollInterval) {
            clearInterval(globalScope.__snsBillingPollInterval);
            globalScope.__snsBillingPollInterval = null;
        }
    }

    function readStore(store, key) {
        if (!store) return null;
        try {
            return store.getItem(key);
        } catch (_e) {
            return null;
        }
    }

    function writeStore(store, key, value) {
        if (!store) return;
        try {
            store.setItem(key, value);
        } catch (_e) {}
    }

    function removeStore(store, key) {
        if (!store) return;
        try {
            store.removeItem(key);
        } catch (_e) {}
    }

    function getCycleStateKey(msg) {
        var cycleKey = (msg && msg.cycle_key) ? String(msg.cycle_key) : "";
        if (!cycleKey && msg) {
            cycleKey = String(msg.start_date || "") + ":" + String(msg.end_date || "");
        }
        var state = (msg && (msg.state || msg.mode)) ? String(msg.state || msg.mode) : "active";
        return (cycleKey || "none") + "::" + state;
    }

    function isLockedState(msg) {
        if (!msg) return false;
        var state = msg.state || msg.mode || "";
        return state === "expired" || Boolean(msg.is_expired) || Boolean(msg.block_non_admin_login);
    }

    function resolvePopupTitle(data) {
        var state = (data && (data.state || data.mode)) || "warning";
        if (isLockedState(data)) {
            return (data && data.popup_title && String(data.popup_title).trim()) || "Subscription Expired";
        }
        if (state === "warning") {
            return (data && data.popup_title && String(data.popup_title).trim()) || DEFAULT_WARNING_TITLE;
        }
        if (state === "grace") {
            return (data && data.popup_title && String(data.popup_title).trim()) || "Grace Period Active";
        }
        if (state === "active" || state === "normal") {
            return "Subscription Status";
        }
        return (data && data.popup_title && String(data.popup_title).trim()) || "Subscription Notice";
    }

    function resolvePopupBody(data) {
        var state = (data && (data.state || data.mode)) || "warning";
        var text = "";
        if (state === "warning" && !isLockedState(data)) {
            text = (data && (data.popup_message || data.message || "")) || "";
        } else {
            text = (data && (data.notification_text || data.popup_message || data.message || "")) || "";
        }
        return String(text).trim() || DEFAULT_WARNING_MESSAGE;
    }

    function purgeStaleCycleStorage(currentKey) {
        var stores = [];
        try {
            if (globalScope.sessionStorage) stores.push(globalScope.sessionStorage);
        } catch (_e) {}
        try {
            if (globalScope.localStorage) stores.push(globalScope.localStorage);
        } catch (_e) {}

        stores.forEach(function (store) {
            try {
                var keysToDelete = [];
                for (var i = 0; i < store.length; i++) {
                    var k = store.key(i);
                    if (!k) continue;
                    if (
                        k === STORAGE_COUNTDOWN_KEY ||
                        k.indexOf(STORAGE_COUNTDOWN_KEY + "::") === 0 ||
                        (k.indexOf(STORAGE_DISMISSED_PREFIX) === 0 && k !== STORAGE_DISMISSED_PREFIX + currentKey)
                    ) {
                        keysToDelete.push(k);
                    }
                }
                keysToDelete.forEach(function (k) {
                    store.removeItem(k);
                });
            } catch (_e) {}
        });
    }

    function syncCycleStorage(msg, newKey) {
        var prevKey =
            _activeCycleStateKey ||
            readStore(globalScope.sessionStorage, STORAGE_ACTIVE_KEY) ||
            readStore(globalScope.localStorage, STORAGE_ACTIVE_KEY);

        if (prevKey && prevKey !== newKey) {
            purgeStaleCycleStorage(newKey);
            _dismissedAuthLockedInMemory = false;
            removeBanner(false);
        }

        _activeCycleStateKey = newKey;
        writeStore(globalScope.sessionStorage, STORAGE_ACTIVE_KEY, newKey);
        writeStore(globalScope.localStorage, STORAGE_ACTIVE_KEY, newKey);

        var state = msg.state || msg.mode || "";
        if (state === "grace" && msg.show_countdown !== false) {
            var countdownPayload = JSON.stringify({
                cycle_state_key: newKey,
                grace_end_ms: resolveGraceEndMs(msg),
            });
            writeStore(globalScope.sessionStorage, STORAGE_COUNTDOWN_KEY + "::" + newKey, countdownPayload);
        } else {
            removeStore(globalScope.sessionStorage, STORAGE_COUNTDOWN_KEY + "::" + newKey);
        }
    }

    function isDismissedForKey(cycleStateKey) {
        if (!cycleStateKey) return false;
        var k = STORAGE_DISMISSED_PREFIX + cycleStateKey;
        return (
            readStore(globalScope.sessionStorage, k) === "1" ||
            readStore(globalScope.localStorage, k) === "1"
        );
    }

    function markDismissedForKey(cycleStateKey) {
        if (!cycleStateKey) return;
        writeStore(globalScope.sessionStorage, STORAGE_DISMISSED_PREFIX + cycleStateKey, "1");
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
        var target = redirectUrl || "/billing-page?status=expired";
        if (target.indexOf("status=") === -1) {
            target += (target.indexOf("?") === -1 ? "?" : "&") + "status=expired";
        }
        globalScope.location.replace(target);
    }

    function hookBlockedLoginRedirect() {
        var pathname = globalScope.location.pathname || "";
        if (!isAuthRoute(pathname)) return;

        if (globalScope.jQuery && !globalScope.__snsLoginAjaxHooked) {
            globalScope.__snsLoginAjaxHooked = true;
            globalScope.jQuery(document).ajaxComplete(function (_event, xhr, settings) {
                var url = (settings && settings.url) || "";
                var body = xhr && xhr.responseText ? xhr.responseText : "";
                if (!isBlockedLoginPayload(body)) return;
                if (url.indexOf("/api/method/login") !== -1 || (xhr && (xhr.status === 401 || xhr.status === 403))) {
                    handleBlockedLoginRedirect(_latestState && _latestState.redirect_url);
                }
            });
        }

        if (globalScope.fetch && !globalScope.__snsLoginFetchHooked) {
            globalScope.__snsLoginFetchHooked = true;
            var origFetch = globalScope.fetch;
            globalScope.fetch = function () {
                return origFetch.apply(this, arguments).then(function (resp) {
                    if (resp && (resp.status === 401 || resp.status === 403)) {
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
                "width: 560px; max-width: 92vw; min-height: 280px;" +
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
                "width: 100%; max-width: 440px; margin: 0 auto 18px auto;" +
                "padding: 14px 18px; border-radius: 12px;" +
                "background: rgba(255, 255, 255, 0.07); border: 1px solid rgba(255, 255, 255, 0.14);" +
            "}" +
            "#snsPopupText {" +
                "font-size: 15px; font-weight: 500; color: #e2e8f0; line-height: 1.6;" +
                "margin: 0; white-space: pre-line; word-break: break-word;" +
            "}" +
            "#snsPopupCycleMeta { font-size: 12px; color: #94a3b8; margin: 0 0 18px 0; }" +
            "#snsPopupTimerWrap {" +
                "background: rgba(239, 68, 68, 0.12); border: 1px solid rgba(239, 68, 68, 0.3);" +
                "border-radius: 14px; padding: 16px 22px; width: 100%; max-width: 440px; margin-bottom: 20px;" +
            "}" +
            "#snsPopupTimerLabel {" +
                "display: block; font-size: 11px; font-weight: 700; color: #cbd5e1;" +
                "text-transform: uppercase; letter-spacing: 1px; margin-bottom: 6px;" +
            "}" +
            "#snsPopupTimer {" +
                "display: block; font-family: 'SF Mono', 'Courier New', monospace;" +
                "font-variant-numeric: tabular-nums; font-feature-settings: 'tnum';" +
                "font-size: 28px; font-weight: 800; color: #f87171; letter-spacing: 1.5px;" +
                "animation: snsTimerPulse 2s infinite;" +
            "}" +
            "#snsPopupTimer.snsTimerExpired { animation: none; color: #fca5a5; }" +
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
        clearCountdownInterval();
        _renderedCycleStateKey = null;
        _renderedGraceEndIso = null;
        _renderedLogoUrl = null;
        if (typeof document === "undefined") return;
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

    function dismissBanner(cycleStateKey) {
        if (isLockedState(_latestState) && isAuthRoute(globalScope.location.pathname || "")) {
            _dismissedAuthLockedInMemory = true;
        } else {
            markDismissedForKey(cycleStateKey || _activeCycleStateKey);
        }
        removeBanner(true);
    }

    function flipModalToExpired(data) {
        var badgeEl = document.getElementById("snsPopupBadge");
        if (badgeEl) {
            badgeEl.className = "snsExpired";
            badgeEl.textContent = "Subscription Expired";
        }

        var titleEl = document.getElementById("snsPopupTitle");
        if (titleEl) {
            titleEl.textContent = "Subscription Expired";
        }

        var labelEl = document.getElementById("snsPopupTimerLabel");
        if (labelEl) {
            labelEl.textContent = "Grace Period Ended";
        }

        var timerEl = document.getElementById("snsPopupTimer");
        if (timerEl) {
            timerEl.classList.add("snsTimerExpired");
            timerEl.textContent = "00:00:00:00 left";
        }

        var isAdmin = Boolean(data && data.is_admin);
        var onAuthRoute = isAuthRoute(globalScope.location.pathname || "");

        if (!isAdmin) {
            var closeBtn = document.getElementById("snsPopupClose");
            if (closeBtn) closeBtn.style.display = "none";

            var dismissBtn = document.getElementById("snsPopupDismiss");
            if (dismissBtn) {
                if (onAuthRoute) {
                    dismissBtn.textContent = "Administrator Sign In";
                } else {
                    dismissBtn.style.display = "none";
                }
            }
        }
    }

    function handleGraceTimerExpired(data) {
        clearCountdownInterval();
        flipModalToExpired(data);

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
            .then(function (resp) {
                var msg = resp && resp.message;
                if (!msg) return;
                globalScope.__BILLING_STATE__ = msg;
                syncClockOffset(msg);
                applyBillingState(msg);
            })
            .catch(function () {});
    }

    function startGraceCountdown(data) {
        clearCountdownInterval();
        var graceEndMs = resolveGraceEndMs(data);

        function tick() {
            var timerEl = document.getElementById("snsPopupTimer");
            if (!timerEl) {
                clearCountdownInterval();
                return;
            }
            var remainingMs = getGraceRemainingMs(graceEndMs);
            if (remainingMs <= 0) {
                handleGraceTimerExpired(data);
                return;
            }
            var remainingSec = Math.ceil(remainingMs / 1000);
            timerEl.textContent = formatCountdown(remainingSec);
        }

        tick();
        _countdownInterval = setInterval(tick, 1000);
        globalScope.__snsBillingCountdownInterval = _countdownInterval;
    }

    function showBanner(data, cycleStateKey) {
        if (typeof document === "undefined" || !document.body) return;
        ensureStyles();
        removeBanner(false);

        var state = data.state || data.mode || "warning";
        var isExpired = isLockedState(data);
        var isWarning = state === "warning" && !isExpired;
        var isGrace = state === "grace" && !isExpired;
        var showCountdown = !isWarning && (Boolean(data.show_countdown) || isGrace || isExpired);

        var titleText = resolvePopupTitle(data);
        var bodyText = resolvePopupBody(data);
        var logoUrl = (data.logo_url || DEFAULT_LOGO_URL).trim();
        var redirectUrl = data.redirect_url || "/billing-page";
        var isAdmin = Boolean(data.is_admin);
        var isGuest = Boolean(data.is_guest);
        var onAuthRoute = isAuthRoute(globalScope.location.pathname || "");
        var allowDismiss = data.allow_dismiss !== undefined ? Boolean(data.allow_dismiss) : !isExpired;
        var lockModal = isExpired && !isAdmin && (!isGuest || !onAuthRoute);
        var allowBackdropDismiss = !lockModal && allowDismiss;

        var badgeText = "Subscription Notice";
        var badgeClass = "";
        if (state === "active" || state === "normal") {
            badgeText = "Subscription Active";
            badgeClass = "snsActive";
        } else if (isWarning) {
            badgeText = "Expiring Soon";
        } else if (isGrace) {
            badgeText = "Grace Period Active";
            badgeClass = "snsGrace";
        } else if (isExpired) {
            badgeText = "Subscription Expired";
            badgeClass = "snsExpired";
        }

        var backdrop = document.createElement("div");
        backdrop.id = "snsBannerBackdrop";

        var popup = document.createElement("div");
        popup.id = "snsBillingPopup";
        popup.setAttribute("role", "dialog");
        popup.setAttribute("aria-modal", "true");
        popup.dataset.cycleStateKey = cycleStateKey;
        popup.addEventListener("click", function (e) {
            e.stopPropagation();
        });

        var canShowClose = !lockModal && (allowDismiss || isAdmin);
        var closeHtml = canShowClose
            ? '<button id="snsPopupClose" type="button" aria-label="Close">&#x2715;</button>'
            : "";

        var cycleMetaHtml = "";
        if (!showCountdown && data.end_date) {
            cycleMetaHtml =
                '<p id="snsPopupCycleMeta">Billing End Date: <strong>' +
                escapeHtml(data.end_date) +
                "</strong></p>";
        }

        var timerWrapHtml = "";
        if (showCountdown) {
            var timerLabel = isExpired ? "Grace Period Ended" : "Grace Period Ends In";
            var timerClass = isExpired ? "snsTimerExpired" : "";
            var initialTimerText = isExpired
                ? "00:00:00:00 left"
                : formatCountdown(Math.max(0, Math.ceil(getGraceRemainingMs(resolveGraceEndMs(data)) / 1000)));
            timerWrapHtml =
                '<div id="snsPopupTimerWrap">' +
                    '<span id="snsPopupTimerLabel">' + timerLabel + "</span>" +
                    '<span id="snsPopupTimer" class="' + timerClass + '">' + initialTimerText + "</span>" +
                "</div>";
        }

        var dismissBtnHtml = "";
        if (canShowClose || (isExpired && onAuthRoute)) {
            var dismissLabel = onAuthRoute
                ? (isExpired ? "Administrator Sign In" : "Continue to Sign In")
                : "Dismiss";
            dismissBtnHtml =
                '<button id="snsPopupDismiss" type="button" class="snsPopupBtn snsPopupBtnGhost">' +
                    dismissLabel +
                "</button>";
        }

        popup.innerHTML =
            closeHtml +
            '<div id="snsPopupContent">' +
                '<img id="snsPopupLogo" class="billing-modal-logo" src="' + escapeHtml(logoUrl) + '" alt="Billing Logo">' +
                '<div id="snsPopupBadge" class="' + badgeClass + '">' + badgeText + "</div>" +
                '<h2 id="snsPopupTitle"></h2>' +
                '<div id="snsPopupNoticeBox"><p id="snsPopupText"></p></div>' +
                cycleMetaHtml +
                timerWrapHtml +
                '<div id="snsPopupActions">' +
                    '<a href="' + escapeHtml(redirectUrl) + '" class="snsPopupBtn snsPopupBtnPrimary">Open Billing Notice</a>' +
                    dismissBtnHtml +
                "</div>" +
            "</div>";

        backdrop.appendChild(popup);
        document.body.appendChild(backdrop);
        _renderedCycleStateKey = cycleStateKey;
        _renderedGraceEndIso = data.grace_end_iso || null;
        _renderedLogoUrl = logoUrl;

        var titleEl = document.getElementById("snsPopupTitle");
        if (titleEl) titleEl.textContent = titleText;

        var textEl = document.getElementById("snsPopupText");
        if (textEl) textEl.textContent = bodyText;

        attachLogoFallback(document.getElementById("snsPopupLogo"));

        if (allowBackdropDismiss) {
            backdrop.addEventListener("click", function () {
                dismissBanner(cycleStateKey);
            });
        }
        var closeBtn = document.getElementById("snsPopupClose");
        if (closeBtn) {
            closeBtn.addEventListener("click", function () {
                dismissBanner(cycleStateKey);
            });
        }
        var dismissBtn = document.getElementById("snsPopupDismiss");
        if (dismissBtn) {
            dismissBtn.addEventListener("click", function () {
                dismissBanner(cycleStateKey);
            });
        }

        if (isGrace && showCountdown) {
            startGraceCountdown(data);
        }
    }

    function shouldRerenderExistingModal(msg, cycleStateKey) {
        var existingBackdrop = document.getElementById("snsBannerBackdrop");
        if (!existingBackdrop) return true;
        if (_renderedCycleStateKey !== cycleStateKey) return true;
        if ((msg.grace_end_iso || null) !== _renderedGraceEndIso) return true;
        if ((msg.logo_url || DEFAULT_LOGO_URL).trim() !== _renderedLogoUrl) return true;

        var titleEl = document.getElementById("snsPopupTitle");
        if (titleEl && titleEl.textContent.trim() !== resolvePopupTitle(msg)) return true;

        var textEl = document.getElementById("snsPopupText");
        if (textEl && textEl.textContent.trim() !== resolvePopupBody(msg)) return true;

        return false;
    }

    function applyBillingState(msg) {
        if (!msg) return;
        _latestState = msg;
        syncClockOffset(msg);

        var state = msg.state || msg.mode || "active";
        var isLocked = isLockedState(msg);
        if (state === "warning" || !msg.show_countdown) {
            clearCountdownInterval();
        }

        var cycleStateKey = getCycleStateKey(msg);
        syncCycleStorage(msg, cycleStateKey);

        var pathname = globalScope.location.pathname || "";
        var onAuthRoute = isAuthRoute(pathname);

        if (!msg.show_popup && !isLocked) {
            removeBanner(false);
            return;
        }

        if (isLocked && !msg.is_admin && !msg.is_guest && !onAuthRoute) {
            showBanner(msg, cycleStateKey);
            globalScope.location.replace(msg.redirect_url || "/billing-page");
            return;
        }

        if (!msg.show_popup) {
            removeBanner(false);
            return;
        }

        if (!isLocked && isDismissedForKey(cycleStateKey)) {
            removeBanner(false);
            return;
        }

        if (isLocked && onAuthRoute && _dismissedAuthLockedInMemory) {
            return;
        }

        if (shouldRerenderExistingModal(msg, cycleStateKey)) {
            showBanner(msg, cycleStateKey);
        }
    }

    function fetchAndShow(forceImmediate) {
        if (typeof document === "undefined" || !document.body) return;

        var nowMs = Date.now();
        if (!forceImmediate && nowMs - _lastPollAtMs < 3000) {
            return;
        }
        _lastPollAtMs = nowMs;

        if (!_hasAppliedBootState && globalScope.__BILLING_STATE__) {
            _hasAppliedBootState = true;
            applyBillingState(globalScope.__BILLING_STATE__);
        }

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
                if (!r.ok) return null;
                return r.json();
            })
            .then(function (data) {
                if (!data || !data.message) {
                    if (!_latestState && globalScope.__BILLING_STATE__) {
                        applyBillingState(globalScope.__BILLING_STATE__);
                    }
                    return;
                }
                globalScope.__BILLING_STATE__ = data.message;
                syncClockOffset(data.message);
                applyBillingState(data.message);
            })
            .catch(function () {
                if (!_latestState && !document.getElementById("snsBannerBackdrop") && globalScope.__BILLING_STATE__) {
                    applyBillingState(globalScope.__BILLING_STATE__);
                }
            });
    }

    function hookDeskRouter() {
        if (globalScope.__snsBillingRouterHooked) return;
        if (globalScope.frappe && globalScope.frappe.router && typeof globalScope.frappe.router.on === "function") {
            globalScope.__snsBillingRouterHooked = true;
            globalScope.frappe.router.on("change", function () {
                fetchAndShow(false);
            });
        }
    }

    function initBillingPopup() {
        if (typeof document === "undefined" || !globalScope.location) return;
        if (globalScope.__snsBillingPopupInitialized) return;
        globalScope.__snsBillingPopupInitialized = true;

        clearCountdownInterval();
        clearPollInterval();

        var path = globalScope.location.pathname || "";
        if (path.indexOf("/billing-page") === 0 || path.indexOf("/grace_period") === 0) {
            return;
        }

        if (globalScope.location.search && globalScope.location.search.indexOf("billing_expired=1") !== -1) {
            purgeStaleCycleStorage("force_refresh");
        }

        hookBlockedLoginRedirect();
        hookDeskRouter();

        if (!document.body || document.readyState === "loading") {
            document.addEventListener("DOMContentLoaded", function () {
                hookBlockedLoginRedirect();
                hookDeskRouter();
                fetchAndShow(true);
            });
        } else {
            fetchAndShow(true);
        }

        document.addEventListener("keydown", function (e) {
            if (e.key !== "Escape") return;
            var closeBtn = document.getElementById("snsPopupClose");
            if (closeBtn && closeBtn.style.display !== "none") {
                dismissBanner(_activeCycleStateKey);
            }
        });

        document.addEventListener("visibilitychange", function () {
            if (!document.hidden) {
                fetchAndShow(false);
            }
        });

        globalScope.addEventListener("focus", function () {
            fetchAndShow(false);
        });

        globalScope.addEventListener("beforeunload", clearCountdownInterval);

        _pollInterval = setInterval(function () {
            fetchAndShow(false);
        }, 30 * 1000);
        globalScope.__snsBillingPollInterval = _pollInterval;
    }

    globalScope.__snsBillingPopup = {
        formatCountdown: formatCountdown,
        initBillingPopup: initBillingPopup,
    };

    if (typeof module !== "undefined" && module.exports) {
        module.exports = globalScope.__snsBillingPopup;
    }

    if (typeof document !== "undefined") {
        initBillingPopup();
    }
})(typeof window !== "undefined" ? window : globalThis);
