import frappe


LEGACY_FIELD_MAP = {
    "billing_start_date": "start_date",
    "billing_end_date": "end_date",
    "grace_period_days": "grace_days",
    "banner_image": "logo",
    "popup_message": "notification_text",
}

OBSOLETE_FIELDS = (
    "is_enabled",
    "billing_start_date",
    "billing_end_date",
    "grace_period_days",
    "banner_image",
    "popup_message",
    "current_state",
    "last_notified_cycle",
    "dismissed_for_cycle",
    "force_lock",
    "lockdown_mode",
    "block_non_admin_login",
    "show_popup_to_admin",
)


def execute():
    """Copy legacy tabSingles fields to the clean schema and drop obsolete keys."""
    if not getattr(frappe, "db", None) or not frappe.db.table_exists("tabSingles"):
        return

    doctype = "Billing App Settings"
    singles = frappe.db.get_singles_dict(doctype) or {}

    for old_field, new_field in LEGACY_FIELD_MAP.items():
        old_val = singles.get(old_field)
        new_val = singles.get(new_field)
        is_new_empty = new_val is None or str(new_val).strip() == ""
        has_old_val = old_val is not None and str(old_val).strip() != ""
        if is_new_empty and has_old_val:
            frappe.db.set_single_value(doctype, new_field, old_val, update_modified=False)

    placeholders = ", ".join(["%s"] * len(OBSOLETE_FIELDS))
    frappe.db.sql(
        f"DELETE FROM `tabSingles` WHERE `doctype` = %s AND `field` IN ({placeholders})",
        (doctype, *OBSOLETE_FIELDS),
    )
    frappe.clear_document_cache(doctype, doctype)
