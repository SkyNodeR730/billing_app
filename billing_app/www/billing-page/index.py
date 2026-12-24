import frappe

from billing_app.api import DEFAULT_MESSAGE, _get_billing_status, _is_admin_identifier


def get_context(context):
    """Populate billing page context and block non-Administrator users when expired."""
    context.no_cache = 1
    context.show_sidebar = False
    context.show_footer = False
    context.title = "Billing Notice"

    context.is_enabled = False
    context.mode = "active"
    context.seconds_left = 0
    context.notification_text = DEFAULT_MESSAGE
    context.banner_image = None
    context.access_blocked = False
    context.status = frappe.request.args.get("status", "") if getattr(frappe, "request", None) else ""

    try:
        status = _get_billing_status()
        if not status:
            return

        context.is_enabled = True
        context.mode = status["state"]
        context.seconds_left = status["seconds_left"]
        context.notification_text = status["notification_text"] or context.notification_text
        context.banner_image = status["banner_image"]

        user = getattr(frappe.session, "user", None) if getattr(frappe, "session", None) else None
        if status["is_expired"] and not _is_admin_identifier(user):
            context.access_blocked = True
    except Exception:
        try:
            frappe.log_error(title="Billing Page Context Error", message=frappe.get_traceback())
        except Exception:
            pass
