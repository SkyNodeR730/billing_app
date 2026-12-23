import frappe

from billing_app.api import DEFAULT_LOGO_URL, DEFAULT_MESSAGE, _safe_log_error, get_billing_settings_status


def get_context(context):
    """Populate live billing page template context and lock non-Administrator users when expired."""
    context.no_cache = 1
    context.show_sidebar = False
    context.show_footer = False
    context.title = "Billing Notice"

    context.is_enabled = False
    context.mode = "active"
    context.is_expired = False
    context.seconds_left = 0
    context.cycle_key = ""
    context.end_date = None
    context.grace_end_date = None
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
        context.seconds_left = status["remaining_seconds"]
        context.cycle_key = status.get("cycle_key") or ""
        context.end_date = status.get("end_date")
        context.grace_end_date = status.get("grace_end_date")
        context.notification_text = status["notification_text"] or context.notification_text
        context.logo_url = status.get("logo_url") or DEFAULT_LOGO_URL
        context.banner_image = status["banner_image"]

        user = getattr(frappe.session, "user", None) if getattr(frappe, "session", None) else None
        if context.is_expired and user != "Administrator":
            context.access_blocked = True
    except Exception:
        _safe_log_error("Billing Page Context Error")
