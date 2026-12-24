# Copyright (c) 2026, Administrator and contributors
# For license information, please see license.txt

from frappe.model.document import Document


class BillingAppSettings(Document):
    def on_update(self):
        from billing_app.api import on_billing_settings_update

        on_billing_settings_update(self, "on_update")
