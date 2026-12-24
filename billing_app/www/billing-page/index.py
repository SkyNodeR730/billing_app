import frappe

from billing_app.api import _get_billing_status, sync_users_billing_lock


def get_context(context):
    """
    Calculates billing state from shared _get_billing_status() helper.
    Blocks all non-Administrator users when the grace period has ended.
    """
    context.no_cache = 1
    context.show_sidebar = False
    context.show_footer = False
    context.title = "Billing Notice"

    # Defaults
    context.is_enabled = False
    context.mode = "normal"
    context.seconds_left = 0
    context.notification_text = "Your subscription renewal is due soon."
    context.banner_image = None
    context.access_blocked = False
    context.status = frappe.request.args.get("status", "") if getattr(frappe, "request", None) else ""

    try:
        status = _get_billing_status()
        sync_users_billing_lock(commit=True)
        if not status:
            return

        context.is_enabled = True
        context.mode = status["mode"]
        context.seconds_left = status["seconds_left"]
        context.notification_text = status["notification_text"] or context.notification_text
        context.banner_image = status["banner_image"]

        # Hard block for fully expired non-Administrator users
        user = getattr(frappe.session, "user", None) if getattr(frappe, "session", None) else None
        if context.mode == "expired" and user != "Administrator":
            context.access_blocked = True

    except Exception:
        frappe.log_error(title="Billing Page Context Error", message=frappe.get_traceback())
