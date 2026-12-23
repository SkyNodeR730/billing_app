import frappe
from frappe.utils import now_datetime, get_datetime, add_to_date


def get_context(context):
    """
    Calculates billing state from Billing App Settings and passes it to the template.
    Blocks non-admin users when the subscription is fully expired.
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
    context.status = frappe.request.args.get("status", "")

    try:
        doc = frappe.get_single("Billing App Settings")
        context.is_enabled = bool(doc.is_enabled)
        context.notification_text = doc.notification_text or context.notification_text
        context.banner_image = doc.banner_image or None

        if not doc.is_enabled or not doc.billing_end_date:
            return

        now = now_datetime()
        end_date = get_datetime(doc.billing_end_date)
        grace_days = doc.grace_period_days or 0
        grace_end_date = add_to_date(end_date, days=grace_days)

        seconds_left = (end_date - now).total_seconds()
        grace_seconds_left = (grace_end_date - now).total_seconds()

        if seconds_left > 3 * 86400:
            context.mode = "normal"
        elif seconds_left > 0:
            context.mode = "warning"
            context.seconds_left = int(seconds_left)
        elif grace_seconds_left > 0:
            context.mode = "grace"
            context.seconds_left = int(grace_seconds_left)
        else:
            context.mode = "expired"
            context.seconds_left = 0

        # Hard block for fully expired non-admin users
        user = frappe.session.user
        if context.mode == "expired":
            if user != "Administrator" and "System Manager" not in frappe.get_roles(user):
                # Keep them on this page — do not allow further navigation.
                context.access_blocked = True

    except Exception:
        frappe.log_error(title="Billing Page Context Error", message=frappe.get_traceback())
