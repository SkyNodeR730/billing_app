# Copyright (c) 2026, Administrator and contributors
# For license information, please see license.txt

import frappe
from frappe.model.document import Document
from frappe.utils import cint, getdate

from billing_app.api import compute_cycle_state


class BillingAppSettings(Document):
    def validate(self):
        """Validate cycle bounds, keep warning and grace messages separate, and reset rollover state."""
        text = (self.get("notification_text") or "").strip()
        legacy = (self.get("popup_message") or "").strip()
        if text:
            self.popup_message = text
        elif legacy:
            self.notification_text = legacy

        if not (self.get("warning_title") or "").strip():
            self.warning_title = "Subscription Expiring Soon"
        if not (self.get("warning_message") or "").strip():
            self.warning_message = "Subscription notice: please review your billing status."

        grace_days = cint(self.get("grace_period_days") or 0)
        if grace_days < 0:
            frappe.throw("Grace Period (Days) cannot be negative.")
        self.grace_period_days = grace_days

        start_val = self.get("billing_start_date")
        end_val = self.get("billing_end_date")
        start_obj = getdate(start_val) if start_val else None
        end_obj = getdate(end_val) if end_val else None

        if start_obj and end_obj and end_obj < start_obj:
            frappe.throw("Billing End Date cannot be earlier than Billing Start Date.")

        prev = self.get_doc_before_save()
        prev_start = getdate(prev.billing_start_date) if prev and prev.get("billing_start_date") else None
        prev_end = getdate(prev.billing_end_date) if prev and prev.get("billing_end_date") else None
        prev_grace = cint(prev.get("grace_period_days") or 0) if prev else None

        dates_changed = (
            prev is None
            or prev_start != start_obj
            or prev_end != end_obj
            or (grace_days > (prev_grace if prev_grace is not None else grace_days))
        )
        moved_forward = bool(
            (prev_end and end_obj and end_obj > prev_end)
            or (prev_start and start_obj and start_obj > prev_start)
        )

        cycle_info = compute_cycle_state(start_obj, end_obj, grace_days)

        # Clear cached overrides and cycle dismissal markers when moving into a non-expired cycle.
        if (dates_changed or moved_forward) and not cycle_info["is_expired"]:
            self.last_notified_cycle = ""
            self.dismissed_for_cycle = ""

            newly_locked = bool(prev and not cint(prev.get("lockdown_mode")) and cint(self.get("lockdown_mode")))
            if not newly_locked:
                self.lockdown_mode = 0

        if cint(self.get("force_lock")) or cint(self.get("lockdown_mode")):
            self.current_state = "expired"
        elif not cint(self.get("is_enabled")):
            self.current_state = "active"
        else:
            self.current_state = cycle_info["state"]

    def on_update(self):
        """Clear document/state cache so new cycle dates apply immediately on the next request."""
        try:
            frappe.clear_document_cache("Billing App Settings", "Billing App Settings")
            if getattr(frappe, "cache", None):
                frappe.cache().delete_value("billing_app_state")
        except Exception:
            pass
