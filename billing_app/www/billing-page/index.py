import json

import frappe

from billing_app.api import (
    DEFAULT_LOGO_URL,
    DEFAULT_MESSAGE,
    DEFAULT_WARNING_MESSAGE,
    DEFAULT_WARNING_TITLE,
    _is_admin_identifier,
    get_billing_state,
)


def get_context(context):
    """Populate billing page context from single-source-of-truth get_billing_state()."""
    context.no_cache = 1
    context.show_sidebar = False
    context.show_footer = False
    context.title = "Billing Notice"

    context.mode = "active"
    context.is_expired = False
    context.is_admin = False
    context.show_countdown = False
    context.grace_remaining_seconds = 0
    context.seconds_left = 0
    context.server_now_iso = ""
    context.grace_end_iso = ""
    context.cycle_key = ""
    context.end_date = ""
    context.grace_end_date = ""
    context.popup_title = DEFAULT_WARNING_TITLE
    context.notification_text = DEFAULT_MESSAGE
    context.logo_url = DEFAULT_LOGO_URL
    context.access_blocked = False
    context.status = frappe.request.args.get("status", "") if getattr(frappe, "request", None) else ""

    try:
        state = get_billing_state() or {}
        mode = state.get("state") or state.get("mode") or "active"
        is_expired = bool(state.get("is_expired") or mode == "expired")
        user = getattr(frappe.session, "user", None) if getattr(frappe, "session", None) else None
        is_admin = bool(state.get("is_admin") or _is_admin_identifier(user))

        if mode == "warning":
            notice_text = state.get("popup_message") or DEFAULT_WARNING_MESSAGE
        else:
            notice_text = state.get("popup_message") or state.get("notification_text") or DEFAULT_MESSAGE

        grace_remaining = int(state.get("grace_remaining_seconds") or state.get("seconds_left") or 0)

        context.mode = mode
        context.is_expired = is_expired
        context.is_admin = is_admin
        context.show_countdown = bool(state.get("show_countdown"))
        context.grace_remaining_seconds = grace_remaining
        context.seconds_left = grace_remaining
        context.server_now_iso = state.get("server_now_iso") or ""
        context.grace_end_iso = state.get("grace_end_iso") or ""
        context.cycle_key = state.get("cycle_key") or ""
        context.end_date = state.get("end_date") or ""
        context.grace_end_date = state.get("grace_end_date") or ""
        context.popup_title = state.get("popup_title") or "Subscription Notice"
        context.notification_text = notice_text
        context.logo_url = state.get("logo_url") or DEFAULT_LOGO_URL
        context.access_blocked = bool(is_expired and not is_admin)
    except Exception:
        try:
            frappe.log_error(title="billing_app.billing_page_context", message=frappe.get_traceback())
        except Exception:
            pass

    payload = {
        "mode": context.mode,
        "state": context.mode,
        "is_expired": context.is_expired,
        "is_admin": context.is_admin,
        "show_countdown": context.show_countdown,
        "grace_remaining_seconds": context.grace_remaining_seconds,
        "seconds_left": context.seconds_left,
        "server_now_iso": context.server_now_iso,
        "grace_end_iso": context.grace_end_iso,
        "cycle_key": context.cycle_key,
        "end_date": context.end_date,
        "grace_end_date": context.grace_end_date,
        "popup_title": context.popup_title,
        "notification_text": context.notification_text,
        "logo_url": context.logo_url,
        "default_logo_url": DEFAULT_LOGO_URL,
        "access_blocked": context.access_blocked,
    }
    context.billing_payload_json = json.dumps(payload).replace("</", "<\\/")
