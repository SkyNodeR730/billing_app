import frappe
from frappe.utils import add_days, today


def after_install():
    """
    Auto-creates a default Billing App Settings doc after installation.
    Sets the billing_end_date to 2 days ago so the grace period banner
    is immediately visible and testable after installation.
    Admins should update the billing_end_date to reflect the real subscription period.
    """
    try:
        if not getattr(frappe, "db", None):
            return
        if not frappe.db.table_exists("tabSingles") or not frappe.db.table_exists("tabDocType"):
            return
        if not frappe.db.exists("DocType", "Billing App Settings"):
            return

        doc = frappe.get_single("Billing App Settings")
        # Only set defaults if billing has not been configured yet
        if not doc.billing_end_date:
            doc.is_enabled = 1
            # Set end date to 2 days ago -> puts system in grace period immediately
            doc.billing_start_date = add_days(today(), -32)
            doc.billing_end_date = add_days(today(), -2)
            doc.grace_period_days = 7
            doc.notification_text = (
                "Your subscription has expired. Please contact the administrator "
                "to renew and restore full access."
            )
            doc.save(ignore_permissions=True)
            frappe.db.commit()
    except Exception:
        try:
            if getattr(frappe, "db", None) and frappe.db.table_exists("Error Log"):
                frappe.log_error(
                    title="Billing App: After Install Error",
                    message=frappe.get_traceback(),
                )
        except Exception:
            pass
