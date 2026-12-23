# Copyright (c) 2026, Administrator and contributors
# For license information, please see license.txt

import frappe
from frappe.model.document import Document
from frappe.utils import cint

from billing_app.utils import DEFAULT_WARNING_MESSAGE, DEFAULT_WARNING_TITLE, _parse_date


class BillingAppSettings(Document):
    def validate(self):
        """Validate billing dates and keep warning defaults separate from notification_text."""
        grace_days = cint(self.get("grace_days") or 0)
        if grace_days < 0:
            frappe.throw("Grace Days cannot be negative.")
        self.grace_days = grace_days

        start_obj = _parse_date(self.get("start_date"))
        end_obj = _parse_date(self.get("end_date"))
        if start_obj and end_obj and end_obj < start_obj:
            frappe.throw("End Date cannot be earlier than Start Date.")

        if not (self.get("warning_title") or "").strip():
            self.warning_title = DEFAULT_WARNING_TITLE
        if not (self.get("warning_message") or "").strip():
            self.warning_message = DEFAULT_WARNING_MESSAGE

    def on_update(self):
        """Clear Singles cache so date changes apply immediately across workers."""
        try:
            frappe.clear_document_cache("Billing App Settings", "Billing App Settings")
            if getattr(frappe, "cache", None):
                frappe.cache().delete_value("billing_app_state")
        except Exception:
            pass
