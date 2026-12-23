import frappe

from billing_app.api import (
    DEFAULT_LOGO_URL,
    DEFAULT_MESSAGE,
    DEFAULT_WARNING_TITLE,
    _safe_log_error,
    get_billing_settings_status,
)


def get_context(context):
    """Populate live billing page template context, 2-day warning copy, and grace metadata."""
    context.no_cache = 1
    context.show_sidebar = False
    context.show_footer = False
    context.title = "Billing Notice"

    user = getattr(frappe.session, "user", None) if getattr(frappe, "session", None) else None
    is_admin = user == "Administrator"

    context.is_enabled = False
    context.mode = "active"
    context.is_expired = False
    context.is_admin = is_admin
    context.show_countdown = False
    context.seconds_left = 0
    context.grace_remaining_seconds = 0
    context.server_now_iso = None
    context.grace_start_iso = None
    context.grace_end_iso = None
    context.cycle_key = ""
    context.end_date = None
    context.grace_end_date = None
    context.popup_title = DEFAULT_WARNING_TITLE
    context.notification_text = DEFAULT_MESSAGE
    context.logo_url = DEFAULT_LOGO_URL
    context.banner_image = None
    context.access_blocked = False
    context.status = frappe.request.args.get("status", "") if getattr(frappe, "request", None) else ""

    try:
        status = get_billing_settings_status(include_disabled=True)
        if not status:
            return

        context.is_enabled = status["is_enabled"]
        context.mode = status["state"]
        context.is_expired = bool(status.get("is_expired") or status["state"] == "expired")
        context.show_countdown = bool(status.get("show_countdown"))
        context.grace_remaining_seconds = int(status.get("grace_remaining_seconds") or 0)
        context.seconds_left = context.grace_remaining_seconds
        context.server_now_iso = status.get("server_now_iso")
        context.grace_start_iso = status.get("grace_start_iso")
        context.grace_end_iso = status.get("grace_end_iso")
        context.cycle_key = status.get("cycle_key") or ""
        context.end_date = status.get("end_date")
        context.grace_end_date = status.get("grace_end_date")
        context.popup_title = status.get("popup_title") or "Subscription Notice"
        if context.mode == "warning":
            context.notification_text = status.get("popup_message") or DEFAULT_MESSAGE
        else:
            context.notification_text = status.get("notification_text") or DEFAULT_MESSAGE
        context.logo_url = status.get("logo_url") or DEFAULT_LOGO_URL
        context.banner_image = status["banner_image"]

        if context.is_expired and not is_admin:
            context.access_blocked = True
    except Exception:
        _safe_log_error("Billing Page Context Error")
