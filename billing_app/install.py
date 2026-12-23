import frappe
from frappe.utils import add_days, today


def after_install():
    """Create default date-driven Billing App Settings after installation when schema is ready."""
    try:
        if not getattr(frappe, "db", None):
            return
        if not frappe.db.table_exists("tabSingles") or not frappe.db.table_exists("tabDocType"):
            return
        if not frappe.db.exists("DocType", "Billing App Settings"):
            return

        doc = frappe.get_single("Billing App Settings")
        if not doc.end_date:
            doc.start_date = add_days(today(), -32)
            doc.end_date = add_days(today(), -2)
            doc.grace_days = 7
            doc.warning_title = "Subscription Expiring Soon"
            doc.warning_message = "Subscription notice: please review your billing status."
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
