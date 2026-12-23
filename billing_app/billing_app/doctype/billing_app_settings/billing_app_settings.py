# Copyright (c) 2026, Administrator and contributors
# For license information, please see license.txt

from frappe.model.document import Document


class BillingAppSettings(Document):
    def validate(self):
        """Keep notification_text and legacy popup_message synchronized."""
        text = (self.get("notification_text") or "").strip()
        legacy = (self.get("popup_message") or "").strip()
        if text:
            self.popup_message = text
        elif legacy:
            self.notification_text = legacy
