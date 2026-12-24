// billing_popup.js — Public Site Billing Notification Popup
// Loaded on ALL web routes (public + desk) via web_include_js & app_include_js.
// Shows a centered popup when subscription is within 3 days of expiry,
// in grace period, or expired.
// Works for guests (unauthenticated) and logged-in users alike.

(function () {
    'use strict';

    // ── Skip dedicated billing pages (they have their own UI) ───────────────
    var path = window.location.pathname;
    if (path.indexOf('/billing-page') === 0 || path.indexOf('/grace_period') === 0) {
        return;
    }

    // ── Per-PAGE-LOAD dismiss flag ──────────────────────────────────────────
    var _dismissedThisLoad = false;
    function isDismissed()  { return _dismissedThisLoad; }
    function setDismissed() { _dismissedThisLoad = true; }

    // ── Utility ──────────────────────────────────────────────────────────────
    function pad(n) { return String(n).padStart(2, '0'); }

    function formatCountdown(sec) {
        if (sec <= 0) return '00d 00h 00m 00s';
        var d = Math.floor(sec / 86400);
        var h = Math.floor((sec % 86400) / 3600);
        var m = Math.floor((sec % 3600) / 60);
        var s = Math.floor(sec % 60);
        return pad(d) + 'd ' + pad(h) + 'h ' + pad(m) + 'm ' + pad(s) + 's';
    }

    function escapeHtml(str) {
        var d = document.createElement('div');
        d.appendChild(document.createTextNode(String(str)));
        return d.innerHTML;
    }

    var _countdownInterval = null;

    // ── Inject CSS once into <head> ──────────────────────────────────────────
    function ensureStyles() {
        if (document.getElementById('snsBillingStyles')) return;
        var s = document.createElement('style');
        s.id  = 'snsBillingStyles';
        s.textContent =
            '@import url("https://fonts.googleapis.com/css2?family=Inter:wght@400;600;700;800&display=swap");' +
            '@keyframes snsPopupFadeIn { from { opacity: 0; transform: scale(0.95); } to { opacity: 1; transform: scale(1); } }' +
            '@keyframes snsPopupFadeOut { from { opacity: 1; transform: scale(1); } to { opacity: 0; transform: scale(0.95); } }' +
            '@keyframes snsTimerPulse { 0%, 100% { opacity: 1; } 50% { opacity: 0.7; } }' +
            '#snsBannerBackdrop {' +
                'position: fixed; inset: 0; z-index: 2147483639;' +
                'background: rgba(0, 0, 0, 0.6); backdrop-filter: blur(4px);' +
                'display: flex; align-items: center; justify-content: center;' +
                'animation: snsPopupFadeIn 0.3s ease-out both;' +
            '}' +
            '#snsBannerBackdrop.snsHide {' +
                'animation: snsPopupFadeOut 0.25s ease-in both;' +
            '}' +
            '#snsBillingPopup {' +
                'width: 600px; max-width: 90vw; min-height: 400px;' +
                'background: #ffffff; border-radius: 16px;' +
                'box-shadow: 0 20px 40px rgba(0,0,0,0.4);' +
                'position: relative; display: flex; flex-direction: column;' +
                'font-family: "Inter", -apple-system, sans-serif;' +
                'overflow: hidden;' +
            '}' +
            '#snsPopupImage {' +
                'width: 100%; height: 180px; object-fit: cover;' +
                'background: #f1f5f9;' +
            '}' +
            '#snsPopupContent {' +
                'padding: 24px 32px 32px 32px;' +
                'display: flex; flex-direction: column; align-items: center; text-align: center;' +
                'flex: 1;' +
            '}' +
            '#snsPopupClose {' +
                'position: absolute; top: 16px; right: 16px;' +
                'background: rgba(0,0,0,0.5); color: #fff; border: none;' +
                'width: 32px; height: 32px; border-radius: 50%;' +
                'font-size: 16px; display: flex; align-items: center; justify-content: center;' +
                'cursor: pointer; transition: background 0.2s;' +
                'z-index: 10;' +
            '}' +
            '#snsPopupClose:hover { background: rgba(0,0,0,0.8); }' +
            '#snsPopupTitle {' +
                'font-size: 24px; font-weight: 800; color: #1e293b; margin: 0 0 12px 0;' +
            '}' +
            '#snsPopupText {' +
                'font-size: 15px; color: #475569; line-height: 1.5; margin: 0 0 24px 0;' +
            '}' +
            '#snsPopupTimerWrap {' +
                'background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 12px;' +
                'padding: 16px 24px; display: inline-block; width: 100%; max-width: 400px;' +
            '}' +
            '#snsPopupTimerLabel {' +
                'display: block; font-size: 11px; font-weight: 700; color: #64748b; text-transform: uppercase; letter-spacing: 1px; margin-bottom: 8px;' +
            '}' +
            '#snsPopupTimer {' +
                'display: block; font-family: "SF Mono", monospace; font-size: 28px; font-weight: 800; color: #ef4444; letter-spacing: 2px;' +
                'animation: snsTimerPulse 2s infinite;' +
            '}';
        (document.head || document.documentElement).appendChild(s);
    }

    function removeBanner(withAnimation) {
        clearInterval(_countdownInterval);
        _countdownInterval = null;
        var bd = document.getElementById('snsBannerBackdrop');
        if (!bd) return;
        if (withAnimation) {
            bd.classList.add('snsHide');
            setTimeout(function () { if (bd.parentNode) bd.remove(); }, 300);
        } else {
            bd.remove();
        }
    }

    function dismissBanner() {
        setDismissed();
        removeBanner(true);
    }

    function showBanner(data) {
        ensureStyles();
        removeBanner(false);

        var mode        = data.mode || 'expired';
        var secondsLeft = parseInt(data.seconds_left || 0, 10);
        var msg         = data.notification_text || 'Your subscription requires attention. Please contact the administrator.';
        var imageUrl    = data.banner_image || '';
        var isExpired   = (mode === 'expired');
        
        var titleText = 'Notification';
        if (mode === 'warning') titleText = 'Subscription Expiring Soon';
        if (mode === 'grace') titleText = 'Grace Period Active';
        if (mode === 'expired') titleText = 'Subscription Expired';

        var backdrop = document.createElement('div');
        backdrop.id  = 'snsBannerBackdrop';
        backdrop.addEventListener('click', dismissBanner);

        var popup = document.createElement('div');
        popup.id  = 'snsBillingPopup';
        popup.addEventListener('click', function(e) { e.stopPropagation(); });

        var imgHtml = imageUrl ? '<img id="snsPopupImage" src="' + escapeHtml(imageUrl) + '" alt="Banner">' : '';
        
        var timerHtml = isExpired 
            ? '<span id="snsPopupTimer" style="animation:none;color:#64748b;">EXPIRED</span>'
            : '<span id="snsPopupTimer">' + formatCountdown(secondsLeft) + '</span>';

        popup.innerHTML = 
            '<button id="snsPopupClose">&#x2715;</button>' +
            imgHtml +
            '<div id="snsPopupContent">' +
                '<h2 id="snsPopupTitle">' + titleText + '</h2>' +
                '<p id="snsPopupText">' + escapeHtml(msg) + '</p>' +
                '<div id="snsPopupTimerWrap">' +
                    '<span id="snsPopupTimerLabel">Time Remaining</span>' +
                    timerHtml +
                '</div>' +
            '</div>';

        backdrop.appendChild(popup);
        document.body.appendChild(backdrop);

        var closeBtn = document.getElementById('snsPopupClose');
        if (closeBtn) closeBtn.addEventListener('click', dismissBanner);

        if (!isExpired && secondsLeft > 0) {
            var startMs = Date.now();
            _countdownInterval = setInterval(function () {
                var remaining = secondsLeft - Math.floor((Date.now() - startMs) / 1000);
                var timerEl   = document.getElementById('snsPopupTimer');
                if (remaining <= 0) {
                    clearInterval(_countdownInterval);
                    if (timerEl) timerEl.textContent = '00d 00h 00m 00s';
                    setTimeout(function () { window.location.reload(); }, 2000);
                    return;
                }
                if (timerEl) timerEl.textContent = formatCountdown(remaining);
            }, 1000);
        }
    }

    function fetchAndShow() {
        if (isDismissed()) return;
        if (document.getElementById('snsBannerBackdrop')) return;

        fetch('/api/method/billing_app.api.get_billing_state?_=' + Date.now(), {
            method:      'GET',
            credentials: 'same-origin',
            cache:       'no-store',
            headers:     { 'Accept': 'application/json', 'Cache-Control': 'no-cache', 'X-Requested-With': 'XMLHttpRequest' }
        })
        .then(function (r) {
            if (!r.ok) return null;
            return r.json();
        })
        .then(function (data) {
            if (!data) return;
            var msg = (data && data.message) ? data.message : {};
            if (msg.is_enabled && msg.show_popup) {
                showBanner(msg);
            }
        })
        .catch(function () {});
    }

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', fetchAndShow);
    } else {
        fetchAndShow();
    }

    setInterval(function () {
        if (!isDismissed() && !document.getElementById('snsBannerBackdrop')) {
            fetchAndShow();
        }
    }, 90 * 1000);

})();

