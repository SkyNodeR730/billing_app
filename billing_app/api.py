import json

import frappe

from billing_app.utils import (
    DEFAULT_LOGO_URL,
    DEFAULT_MESSAGE,
    DEFAULT_WARNING_MESSAGE,
    DEFAULT_WARNING_TITLE,
    LOCKED_MESSAGE,
    REDIRECT_URL,
    WARNING_DAYS,
    _end_of_day,
    _parse_date,
    _start_of_day,
    _to_naive_dt,
    _to_site_iso,
    _truncate_ms,
    compute_cycle_state,
    parse_date,
)

# Whitelisted exact paths and prefixes that must never trigger active-session redirects
BYPASS_EXACT = frozenset({
    "/login",
    "/logout",
    "/api/method/login",
    "/api/method/logout",
    "/api/method/billing_app.api.get_billing_state",
    "/favicon.ico",
    "/robots.txt",
    "/__status",
    "/sitemap.xml",
})

BYPASS_PREFIXES = (
    "/assets/",
    "/files/",
    "/private/files/",
    "/billing-page",
    "/billing_login",
    "/grace_period",
)


def _safe_log_error(title):
    """Log traceback without triggering secondary database failures during setup or migration."""
    try:
        if getattr(frappe.flags, "in_install", False) or getattr(frappe.flags, "in_migrate", False):
            return
        if getattr(frappe, "db", None) and frappe.db.table_exists("Error Log"):
            frappe.log_error(title=title, message=frappe.get_traceback())
    except Exception:
        pass


def _is_system_ready():
    """Return True only when the site database and Billing App Settings DocType are ready."""
    if getattr(frappe.flags, "in_install", False) or getattr(frappe.flags, "in_migrate", False):
        return False
    if not getattr(frappe, "db", None):
        return False
    if not frappe.db.table_exists("tabSingles") or not frappe.db.table_exists("tabDocType"):
        return False
    if not frappe.db.exists("DocType", "Billing App Settings"):
        return False
    return True


def _is_exempt_path(path):
    """Return True if the request path must bypass active-session subscription redirects."""
    if not path:
        return True
    if path in BYPASS_EXACT:
        return True
    for prefix in BYPASS_PREFIXES:
        if prefix.endswith("/"):
            if path.startswith(prefix):
                return True
        elif path == prefix or path.startswith(prefix + "/"):
            return True
    return False


def _is_api_request(path):
    """Return True if the incoming HTTP request is an API or JSON call."""
    if path.startswith("/api/"):
        return True
    if getattr(frappe.request, "is_xhr", False):
        return True
    accept = (frappe.request.headers.get("Accept") or "").lower()
    if "application/json" in accept and "text/html" not in accept:
        return True
    return False


def _first_non_blank(mapping, *keys):
    """Return the first non-None, non-blank value among keys in mapping."""
    for key in keys:
        val = mapping.get(key)
        if val is not None and str(val).strip() != "":
            return val
    return None


def _current_user(login_manager=None):
    """Return the active or logging-in user identifier."""
    user = getattr(login_manager, "user", None) if login_manager else None
    if not user and getattr(frappe, "session", None):
        user = getattr(frappe.session, "user", None)
    return user


def _is_admin_identifier(usr):
    """Return True if usr identifies Administrator by username or Administrator email."""
    if not usr:
        return False
    cleaned = str(usr).strip()
    if cleaned == "Administrator" or cleaned.lower() == "administrator":
        return True
    try:
        admin_email = frappe.db.get_value("User", "Administrator", "email")
        if admin_email and cleaned.lower() == str(admin_email).strip().lower():
            return True
    except Exception:
        pass
    return False


def _extract_login_usr():
    """Extract usr from form_dict, form payload, or JSON body during login POSTs."""
    usr = None
    if getattr(frappe, "form_dict", None):
        usr = frappe.form_dict.get("usr")
    if not usr and getattr(frappe, "request", None):
        usr = frappe.request.form.get("usr") if getattr(frappe.request, "form", None) else None
        if not usr:
            payload = frappe.request.get_json(silent=True) or {}
            if isinstance(payload, dict):
                usr = payload.get("usr")
    return usr


def _clear_partial_session(user=None):
    """Best-effort logout/cookie cleanup for blocked login attempts."""
    lm = getattr(frappe.local, "login_manager", None)
    if lm and hasattr(lm, "logout"):
        try:
            lm.logout(user=user)
        except Exception:
            pass


def has_billing_settings_permission(doc=None, ptype="read", user=None):
    """Allow only Administrator to view or modify Billing App Settings."""
    target_user = user or (getattr(frappe.session, "user", None) if getattr(frappe, "session", None) else None)
    return target_user == "Administrator"


def get_billing_settings_status():
    """Read date-driven settings directly from tabSingles and evaluate live server state."""
    try:
        if not _is_system_ready():
            return None

        singles = frappe.db.get_singles_dict("Billing App Settings") or {}
        raw_start = _first_non_blank(singles, "start_date", "billing_start_date")
        raw_end = _first_non_blank(singles, "end_date", "billing_end_date")
        raw_grace = _first_non_blank(singles, "grace_days", "grace_period_days")

        cycle = compute_cycle_state(raw_start, raw_end, raw_grace)

        logo_url = str(_first_non_blank(singles, "logo", "banner_image") or DEFAULT_LOGO_URL).strip()
        warning_title = str(_first_non_blank(singles, "warning_title") or DEFAULT_WARNING_TITLE).strip()
        warning_message = str(_first_non_blank(singles, "warning_message") or DEFAULT_WARNING_MESSAGE).strip()
        grace_or_expired_notice = str(
            _first_non_blank(singles, "notification_text", "popup_message")
            or (LOCKED_MESSAGE if cycle["is_expired"] else DEFAULT_MESSAGE)
        ).strip()

        state = cycle["state"]
        if state == "warning":
            popup_title = warning_title
            popup_message = warning_message
        elif state == "grace":
            popup_title = "Grace Period Active"
            popup_message = grace_or_expired_notice
        elif state == "expired":
            popup_title = "Subscription Expired"
            popup_message = grace_or_expired_notice
        else:
            popup_title = "Subscription Status"
            popup_message = ""

        return {
            "state": state,
            "is_expired": cycle["is_expired"],
            "block_non_admin_login": cycle["block_non_admin_login"],
            "show_countdown": cycle["show_countdown"],
            "allow_dismiss": cycle["allow_dismiss"],
            "grace_remaining_seconds": cycle["grace_remaining_seconds"],
            "remaining_seconds": cycle["remaining_seconds"],
            "start_date": cycle["start_date"],
            "end_date": cycle["end_date"],
            "warning_start_date": cycle["warning_start_date"],
            "grace_start_date": cycle["grace_start_date"],
            "grace_end_date": cycle["grace_end_date"],
            "grace_days": cycle["grace_days"],
            "cycle_key": cycle["cycle_key"],
            "popup_title": popup_title,
            "popup_message": popup_message,
            "notification_text": grace_or_expired_notice,
            "logo_url": logo_url,
            "show_popup": cycle["show_popup"],
            "server_time": cycle["server_time"],
            "server_now_iso": cycle["server_now_iso"],
            "grace_start_iso": cycle["grace_start_iso"],
            "grace_end_iso": cycle["grace_end_iso"],
        }
    except Exception:
        _safe_log_error("Billing App Status Error")
        return None


def _is_expired_now():
    """Return True strictly when the live date-driven server state is expired."""
    if not _is_system_ready():
        return False
    live_state = get_billing_state()
    if not live_state:
        return False
    return bool(
        live_state.get("state") == "expired"
        or live_state.get("is_expired")
        or live_state.get("block_non_admin_login")
    )


def validate_auth_attempt(login_manager=None):
    """Allow Administrator always; block non-Administrator logins only when state is expired."""
    try:
        if getattr(frappe.flags, "in_install", False) or getattr(frappe.flags, "in_migrate", False):
            return
        user = _current_user(login_manager)
        if not user or _is_admin_identifier(user):
            return

        if _is_expired_now():
            _clear_partial_session(user=user)
            if login_manager and hasattr(login_manager, "logout"):
                try:
                    login_manager.logout(user=user)
                except Exception:
                    pass
            frappe.local.response["http_status_code"] = 403
            frappe.local.response["billing_locked"] = True
            frappe.local.response["redirect_url"] = REDIRECT_URL
            raise frappe.AuthenticationError(LOCKED_MESSAGE)
    except frappe.AuthenticationError:
        raise
    except Exception:
        _safe_log_error("Billing App Login Hook Error")


validate_login_access = validate_auth_attempt


def enforce_subscription_redirect():
    """Block non-Administrator login POSTs and redirect active sessions strictly on expired."""
    try:
        if getattr(frappe.flags, "in_install", False) or getattr(frappe.flags, "in_migrate", False):
            return
        if not getattr(frappe, "request", None):
            return
        if not _is_system_ready():
            return

        path = frappe.request.path or ""
        method = (frappe.request.method or "").upper()
        cmd = frappe.form_dict.get("cmd") if getattr(frappe, "form_dict", None) else None

        # Pre-auth intercept on /api/method/login POST before LoginManager runs
        if method == "POST" and (path == "/api/method/login" or cmd == "login"):
            usr = _extract_login_usr()
            if usr and not _is_admin_identifier(usr) and _is_expired_now():
                _clear_partial_session(user=usr)
                frappe.local.response["http_status_code"] = 403
                frappe.local.response["billing_locked"] = True
                frappe.local.response["redirect_url"] = REDIRECT_URL
                frappe.throw(LOCKED_MESSAGE, exc=frappe.PermissionError)
            return

        user = getattr(frappe.session, "user", None) if getattr(frappe, "session", None) else None
        if not user or user == "Guest" or _is_admin_identifier(user):
            return

        if _is_exempt_path(path):
            return

        if not _is_expired_now():
            return

        if _is_api_request(path):
            frappe.local.response["http_status_code"] = 403
            frappe.local.response["billing_locked"] = True
            frappe.local.response["redirect_url"] = REDIRECT_URL
            frappe.throw(LOCKED_MESSAGE, exc=frappe.PermissionError)

        frappe.flags.redirect_location = REDIRECT_URL
        frappe.local.response["type"] = "redirect"
        frappe.local.response["location"] = REDIRECT_URL
        raise frappe.Redirect
    except (frappe.Redirect, frappe.PermissionError, frappe.AuthenticationError):
        raise
    except Exception:
        _safe_log_error("Billing App Request Hook Error")


@frappe.whitelist(allow_guest=True)
def get_billing_state():
    """Return 100% date-driven subscription state and ISO countdowns from server time."""
    user = getattr(frappe.session, "user", None) if getattr(frappe, "session", None) else None
    is_admin = _is_admin_identifier(user)
    is_guest = not user or user == "Guest"

    failsafe_payload = {
        "show_popup": False,
        "show_countdown": False,
        "allow_dismiss": True,
        "state": "active",
        "mode": "active",
        "is_expired": False,
        "block_non_admin_login": False,
        "is_admin": is_admin,
        "is_guest": is_guest,
        "grace_remaining_seconds": 0,
        "remaining_seconds": 0,
        "seconds_left": 0,
        "start_date": None,
        "end_date": None,
        "warning_start_date": None,
        "grace_start_date": None,
        "grace_end_date": None,
        "grace_days": 0,
        "cycle_key": "failsafe",
        "server_now_iso": None,
        "grace_start_iso": None,
        "grace_end_iso": None,
        "popup_title": DEFAULT_WARNING_TITLE,
        "popup_message": DEFAULT_WARNING_MESSAGE,
        "message": DEFAULT_MESSAGE,
        "notification_text": DEFAULT_MESSAGE,
        "logo_url": DEFAULT_LOGO_URL,
        "redirect_url": REDIRECT_URL,
        "server_time": None,
    }

    try:
        if getattr(frappe.flags, "in_install", False) or getattr(frappe.flags, "in_migrate", False):
            return failsafe_payload
        if not getattr(frappe, "db", None) or not frappe.db.table_exists("tabSingles"):
            return failsafe_payload

        status = get_billing_settings_status()
        if not status:
            return failsafe_payload

        state = status["state"]
        grace_remaining_seconds = status["grace_remaining_seconds"]
        return {
            "show_popup": status["show_popup"],
            "show_countdown": status["show_countdown"],
            "allow_dismiss": status["allow_dismiss"],
            "state": state,
            "mode": state,
            "is_expired": status["is_expired"],
            "block_non_admin_login": status["block_non_admin_login"],
            "is_admin": is_admin,
            "is_guest": is_guest,
            "grace_remaining_seconds": grace_remaining_seconds,
            "remaining_seconds": status["remaining_seconds"],
            "seconds_left": grace_remaining_seconds if state == "grace" else 0,
            "start_date": status["start_date"],
            "end_date": status["end_date"],
            "warning_start_date": status["warning_start_date"],
            "grace_start_date": status["grace_start_date"],
            "grace_end_date": status["grace_end_date"],
            "grace_days": status["grace_days"],
            "cycle_key": status["cycle_key"],
            "server_now_iso": status["server_now_iso"],
            "grace_start_iso": status["grace_start_iso"],
            "grace_end_iso": status["grace_end_iso"],
            "popup_title": status["popup_title"],
            "popup_message": status["popup_message"],
            "message": status["popup_message"] or status["notification_text"],
            "notification_text": status["notification_text"],
            "logo_url": status["logo_url"],
            "redirect_url": REDIRECT_URL,
            "server_time": status["server_time"],
        }
    except Exception:
        _safe_log_error("Billing App API Error")
        return failsafe_payload


def inject_billing_website_context(context):
    """Inject fail-safe live billing state into website and /login Jinja context."""
    try:
        if getattr(frappe.flags, "in_install", False) or getattr(frappe.flags, "in_migrate", False):
            return
        if not getattr(frappe, "db", None):
            return

        payload = get_billing_state()
        context["billing_state"] = payload

        safe_json = json.dumps(payload).replace("</", "<\\/")
        existing_head = context.get("head_html") or ""
        snippet = f"<script>window.__BILLING_STATE__ = {safe_json};</script>"
        if "window.__BILLING_STATE__" not in existing_head:
            context["head_html"] = f"{existing_head}\n{snippet}" if existing_head else snippet
    except Exception:
        _safe_log_error("Billing App Website Context Error")


# Backwards-compatible aliases for cached hook references during bench update
check_subscription_on_login = validate_login_access
intercept_web_request = enforce_subscription_redirect
