import "./billing_popup.js";

const billingPopupApi =
    typeof globalThis !== "undefined" && globalThis.__snsBillingPopup
        ? globalThis.__snsBillingPopup
        : {};

export const formatCountdown = billingPopupApi.formatCountdown;
export const initBillingPopup = billingPopupApi.initBillingPopup;

if (typeof initBillingPopup === "function") {
    initBillingPopup();
}
