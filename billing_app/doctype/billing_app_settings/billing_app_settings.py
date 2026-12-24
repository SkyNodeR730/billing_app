# Copyright (c) 2026, Administrator and contributors
# For license information, please see license.txt

import frappe
from frappe.model.document import Document
from frappe.utils import cint

from billing_app.api import _parse_date


class BillingAppSettings(Document):
    def validate(self):
        grace_days = cint(self.get("grace_period_days") or self.get("grace_days") or 0)
        if grace_days < 0:
            frappe.throw("Grace Period (Days) cannot be negative.")

        start_obj = _parse_date(self.get("billing_start_date") or self.get("start_date"))
        end_obj = _parse_date(self.get("billing_end_date") or self.get("end_date"))
        if start_obj and end_obj and end_obj < start_obj:
            frappe.throw("Billing End Date cannot be earlier than Billing Start Date.")
