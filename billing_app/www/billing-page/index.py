import frappe

from billing_app.api import _safe_log_error, get_billing_settings_status


def get_context(context):
    """Populate billing page template context and lock non-admin users when expired."""
    context.no_cache = 1
    context.show_sidebar = False
    context.show_footer = False
    context.title = "Billing Notice"

    context.is_enabled = False
    context.mode = "normal"
    context.seconds_left = 0
    context.notification_text = "Your subscription renewal is due soon."
    context.banner_image = None
    context.access_blocked = False
    context.status = frappe.request.args.get("status", "") if getattr(frappe, "request", None) else ""

    try:
        status = get_billing_settings_status(include_disabled=True)
        if not status:
            return

        context.is_enabled = status["is_enabled"]
        context.mode = status["mode"]
        context.seconds_left = status["seconds_left"]
        context.notification_text = status["notification_text"] or context.notification_text
        context.banner_image = status["banner_image"]

        user = getattr(frappe.session, "user", None) if getattr(frappe, "session", None) else None
        if context.mode == "expired" and user:
            if user != "Administrator" and "System Manager" not in frappe.get_roles(user):
                context.access_blocked = True
    except Exception:
        _safe_log_error("Billing Page Context Error")
