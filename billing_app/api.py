from datetime import datetime, time
import json

import frappe
from frappe.utils import add_to_date, cint, get_datetime, getdate, now_datetime

WARNING_DAYS = 2
REDIRECT_URL = "/billing-page"
DEFAULT_LOGO_URL = "/assets/billing_app/images/billing_logo.png"
DEFAULT_WARNING_TITLE = "Subscription Expiring Soon"
DEFAULT_WARNING_MESSAGE = "Subscription notice: please review your billing status."
DEFAULT_MESSAGE = "Subscription notice: please review your billing status."
LOCKED_MESSAGE = "Subscription expired. Only Administrator can log in."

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


def _to_naive_dt(value):
    """Normalize date/datetime/string into a naive datetime in the site timezone."""
    if value is None:
        return None
    if isinstance(value, str):
        dt = get_datetime(getdate(value)) if len(value.strip()) <= 10 else get_datetime(value)
    else:
        dt = get_datetime(value)
    if getattr(dt, "tzinfo", None) is not None:
        dt = dt.replace(tzinfo=None)
    return dt


def _truncate_ms(dt):
    """Align datetime to whole milliseconds for consistent server/JS ISO comparisons."""
    return dt.replace(microsecond=(dt.microsecond // 1000) * 1000)


def _start_of_day(value):
    """Return 00:00:00.000 naive datetime for a date."""
    return datetime.combine(getdate(value), time.min)


def _end_of_day(value):
    """Return 23:59:59.999 naive datetime so the final date is inclusive end-of-day."""
    return datetime.combine(getdate(value), time(23, 59, 59, 999000))


def _to_site_iso(dt_value):
    """Format naive site-timezone datetime as ISO-8601 with site timezone offset."""
    if dt_value is None:
        return None
    dt = _truncate_ms(_to_naive_dt(dt_value))
    try:
        tz_name = frappe.utils.get_system_timezone() if hasattr(frappe.utils, "get_system_timezone") else None
        if tz_name:
            from zoneinfo import ZoneInfo

            return dt.replace(tzinfo=ZoneInfo(tz_name)).isoformat(timespec="milliseconds")
    except Exception:
        pass
    return dt.isoformat(timespec="milliseconds")


def compute_cycle_state(billing_start_date=None, billing_end_date=None, grace_period_days=0, now_dt=None):
    """Compute live cycle state, 2-day warning window, inclusive grace boundaries, and cycle key."""
    now = _truncate_ms(_to_naive_dt(now_dt) if now_dt is not None else _to_naive_dt(now_datetime()))
    server_now_iso = _to_site_iso(now)
    grace_days = max(0, cint(grace_period_days or 0))
    start_obj = getdate(billing_start_date) if billing_start_date else None
    start_str = str(start_obj) if start_obj else None

    if not billing_end_date:
        return {
            "state": "active",
            "is_expired": False,
            "block_non_admin_login": False,
            "show_popup": False,
            "show_countdown": False,
            "allow_dismiss": True,
            "grace_remaining_seconds": 0,
            "remaining_seconds": 0,
            "start_date": start_str,
            "end_date": None,
            "grace_end_date": None,
            "grace_days": grace_days,
            "cycle_key": f"{start_str or ''}:",
            "server_time": str(now),
            "server_now_iso": server_now_iso,
            "grace_start_iso": None,
            "grace_end_iso": None,
        }

    end_obj = getdate(billing_end_date)
    end_eod = _end_of_day(end_obj)
    grace_start_dt = _start_of_day(getdate(add_to_date(end_obj, days=1)))
    grace_end_obj = getdate(add_to_date(end_obj, days=grace_days))
    grace_end_dt = _end_of_day(grace_end_obj)
    warning_start_dt = _start_of_day(getdate(add_to_date(end_obj, days=-WARNING_DAYS)))

    end_str = str(end_obj)
    grace_end_str = str(grace_end_obj)
    cycle_key = f"{start_str or ''}:{end_str}"
    grace_start_iso = _to_site_iso(grace_start_dt)
    grace_end_iso = _to_site_iso(grace_end_dt)

    if now > grace_end_dt:
        state = "expired"
        grace_remaining_seconds = 0
        remaining_seconds = 0
        show_countdown = True
        show_popup = True
        allow_dismiss = False
    elif now > end_eod:
        state = "grace"
        grace_remaining_seconds = max(0, int((grace_end_dt - now).total_seconds()))
        remaining_seconds = grace_remaining_seconds
        show_countdown = True
        show_popup = True
        allow_dismiss = True
    elif now >= warning_start_dt:
        state = "warning"
        grace_remaining_seconds = 0
        remaining_seconds = 0
        show_countdown = False
        show_popup = True
        allow_dismiss = True
    else:
        state = "active"
        grace_remaining_seconds = 0
        remaining_seconds = 0
        show_countdown = False
        show_popup = False
        allow_dismiss = True

    return {
        "state": state,
        "is_expired": state == "expired",
        "block_non_admin_login": state == "expired",
        "show_popup": show_popup,
        "show_countdown": show_countdown,
        "allow_dismiss": allow_dismiss,
        "grace_remaining_seconds": grace_remaining_seconds,
        "remaining_seconds": remaining_seconds,
        "start_date": start_str,
        "end_date": end_str,
        "grace_end_date": grace_end_str,
        "grace_days": grace_days,
        "cycle_key": cycle_key,
        "server_time": str(now),
        "server_now_iso": server_now_iso,
        "grace_start_iso": grace_start_iso,
        "grace_end_iso": grace_end_iso,
    }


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


def _resolve_logo_url(doc):
    """Return custom attached logo/banner URL or default static logo URL."""
    custom_logo = (doc.get("logo") or doc.get("banner_image") or "").strip()
    return custom_logo or DEFAULT_LOGO_URL


def _resolve_notification_text(doc, fallback=DEFAULT_MESSAGE):
    """Return trimmed notification_text (or legacy popup_message) for grace/expired states."""
    text = (doc.get("notification_text") or doc.get("popup_message") or "").strip()
    return text or fallback


def _resolve_warning_title(doc):
    """Return trimmed 2-day pre-expiry warning title with safe fallback."""
    title = (doc.get("warning_title") or "").strip()
    return title or DEFAULT_WARNING_TITLE


def _resolve_warning_message(doc):
    """Return trimmed 2-day pre-expiry warning message kept separate from notification_text."""
    msg = (doc.get("warning_message") or "").strip()
    return msg or DEFAULT_WARNING_MESSAGE


def has_billing_settings_permission(doc=None, ptype="read", user=None):
    """Allow only Administrator to view or modify Billing App Settings."""
    target_user = user or (getattr(frappe.session, "user", None) if getattr(frappe, "session", None) else None)
    return target_user == "Administrator"


def get_billing_settings_status(include_disabled=False):
    """Re-evaluate billing state, 2-day warning copy, overrides, and countdown dynamically."""
    try:
        if not _is_system_ready():
            return None

        has_singles_row = bool(
            frappe.db.sql(
                "SELECT 1 FROM `tabSingles` WHERE `doctype` = %s LIMIT 1",
                ("Billing App Settings",),
            )
        )
        if not has_singles_row:
            if not include_disabled:
                return None
            now = _truncate_ms(_to_naive_dt(now_datetime()))
            return {
                "is_enabled": True,
                "state": "active",
                "is_expired": False,
                "block_non_admin_login": False,
                "lockdown_active": False,
                "force_lock": False,
                "show_countdown": False,
                "allow_dismiss": True,
                "grace_remaining_seconds": 0,
                "remaining_seconds": 0,
                "start_date": None,
                "end_date": None,
                "grace_end_date": None,
                "grace_days": 0,
                "cycle_key": "unconfigured",
                "popup_title": DEFAULT_WARNING_TITLE,
                "popup_message": DEFAULT_WARNING_MESSAGE,
                "notification_text": DEFAULT_MESSAGE,
                "logo_url": DEFAULT_LOGO_URL,
                "banner_image": None,
                "show_popup_to_admin": True,
                "show_popup": False,
                "server_time": str(now),
                "server_now_iso": _to_site_iso(now),
                "grace_start_iso": None,
                "grace_end_iso": None,
            }

        frappe.clear_document_cache("Billing App Settings", "Billing App Settings")
        doc = frappe.get_single("Billing App Settings")

        cycle = compute_cycle_state(
            doc.get("billing_start_date"),
            doc.get("billing_end_date"),
            doc.get("grace_period_days"),
        )
        notification_text = _resolve_notification_text(doc, DEFAULT_MESSAGE)
        warning_title = _resolve_warning_title(doc)
        warning_message = _resolve_warning_message(doc)
        logo_url = _resolve_logo_url(doc)
        banner_image = (doc.get("banner_image") or "").strip() or None
        raw_show_admin = doc.get("show_popup_to_admin")
        show_popup_to_admin = True if raw_show_admin is None else bool(cint(raw_show_admin))

        force_lock = bool(cint(doc.get("force_lock") or 0))
        lockdown_mode = bool(cint(doc.get("lockdown_mode") or doc.get("block_non_admin_login") or 0))
        is_enabled = bool(cint(doc.get("is_enabled")) if doc.get("is_enabled") is not None else True)

        if force_lock or (is_enabled and lockdown_mode):
            locked_text = _resolve_notification_text(doc, LOCKED_MESSAGE)
            return {
                "is_enabled": True,
                "state": "expired",
                "is_expired": True,
                "block_non_admin_login": True,
                "lockdown_active": True,
                "force_lock": force_lock,
                "show_countdown": True,
                "allow_dismiss": False,
                "grace_remaining_seconds": 0,
                "remaining_seconds": 0,
                "start_date": cycle["start_date"],
                "end_date": cycle["end_date"],
                "grace_end_date": cycle["grace_end_date"],
                "grace_days": cycle["grace_days"],
                "cycle_key": cycle["cycle_key"],
                "popup_title": "Subscription Expired",
                "popup_message": locked_text,
                "notification_text": locked_text,
                "logo_url": logo_url,
                "banner_image": banner_image,
                "show_popup_to_admin": show_popup_to_admin,
                "show_popup": True,
                "server_time": cycle["server_time"],
                "server_now_iso": cycle["server_now_iso"],
                "grace_start_iso": cycle["grace_start_iso"],
                "grace_end_iso": cycle["grace_end_iso"],
            }

        if not is_enabled:
            if not include_disabled:
                return None
            return {
                "is_enabled": False,
                "state": "active",
                "is_expired": False,
                "block_non_admin_login": False,
                "lockdown_active": False,
                "force_lock": False,
                "show_countdown": False,
                "allow_dismiss": True,
                "grace_remaining_seconds": 0,
                "remaining_seconds": 0,
                "start_date": cycle["start_date"],
                "end_date": cycle["end_date"],
                "grace_end_date": cycle["grace_end_date"],
                "grace_days": cycle["grace_days"],
                "cycle_key": cycle["cycle_key"],
                "popup_title": warning_title,
                "popup_message": "",
                "notification_text": notification_text,
                "logo_url": logo_url,
                "banner_image": banner_image,
                "show_popup_to_admin": show_popup_to_admin,
                "show_popup": False,
                "server_time": cycle["server_time"],
                "server_now_iso": cycle["server_now_iso"],
                "grace_start_iso": cycle["grace_start_iso"],
                "grace_end_iso": cycle["grace_end_iso"],
            }

        state = cycle["state"]
        if state == "warning":
            popup_title = warning_title
            popup_message = warning_message
            resolved_notice = notification_text
        elif state == "grace":
            popup_title = "Grace Period Active"
            resolved_notice = notification_text
            popup_message = resolved_notice
        elif state == "expired":
            popup_title = "Subscription Expired"
            resolved_notice = _resolve_notification_text(doc, LOCKED_MESSAGE)
            popup_message = resolved_notice
        else:
            popup_title = "Subscription Status"
            resolved_notice = notification_text
            popup_message = ""

        return {
            "is_enabled": True,
            "state": state,
            "is_expired": cycle["is_expired"],
            "block_non_admin_login": cycle["block_non_admin_login"],
            "lockdown_active": cycle["is_expired"],
            "force_lock": force_lock,
            "show_countdown": cycle["show_countdown"],
            "allow_dismiss": cycle["allow_dismiss"],
            "grace_remaining_seconds": cycle["grace_remaining_seconds"],
            "remaining_seconds": cycle["remaining_seconds"],
            "start_date": cycle["start_date"],
            "end_date": cycle["end_date"],
            "grace_end_date": cycle["grace_end_date"],
            "grace_days": cycle["grace_days"],
            "cycle_key": cycle["cycle_key"],
            "popup_title": popup_title,
            "popup_message": popup_message,
            "notification_text": resolved_notice,
            "logo_url": logo_url,
            "banner_image": banner_image,
            "show_popup_to_admin": show_popup_to_admin,
            "show_popup": cycle["show_popup"],
            "server_time": cycle["server_time"],
            "server_now_iso": cycle["server_now_iso"],
            "grace_start_iso": cycle["grace_start_iso"],
            "grace_end_iso": cycle["grace_end_iso"],
        }
    except Exception:
        _safe_log_error("Billing App Status Error")
        return None


def _is_locked_out():
    """Always evaluate live server state from get_billing_state() without trusting caches."""
    if not _is_system_ready():
        return False
    live_state = get_billing_state()
    if not live_state or not live_state.get("is_enabled"):
        return False
    return bool(
        live_state.get("state") == "expired"
        or live_state.get("is_expired")
        or live_state.get("block_non_admin_login")
        or live_state.get("lockdown_active")
    )


def validate_auth_attempt(login_manager=None):
    """Block all non-Administrator logins when expired or force_lock is active."""
    try:
        if getattr(frappe.flags, "in_install", False) or getattr(frappe.flags, "in_migrate", False):
            return
        user = _current_user(login_manager)
        if not user or _is_admin_identifier(user):
            return

        if _is_locked_out():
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
    """Block non-Administrator /api/method/login POSTs and redirect active sessions when expired."""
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
            if usr and not _is_admin_identifier(usr) and _is_locked_out():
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

        if not _is_locked_out():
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
    """Return live server-evaluated billing cycle state, 2-day warning copy, and ISO countdowns."""
    user = getattr(frappe.session, "user", None) if getattr(frappe, "session", None) else None
    is_admin = _is_admin_identifier(user)
    is_guest = not user or user == "Guest"

    failsafe_payload = {
        "is_enabled": True,
        "show_popup": False,
        "show_countdown": False,
        "allow_dismiss": True,
        "state": "active",
        "mode": "active",
        "is_expired": False,
        "block_non_admin_login": False,
        "lockdown_active": False,
        "force_lock": False,
        "is_admin": is_admin,
        "is_guest": is_guest,
        "grace_remaining_seconds": 0,
        "remaining_seconds": 0,
        "seconds_left": 0,
        "start_date": None,
        "end_date": None,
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
        "banner_image": None,
        "redirect_url": REDIRECT_URL,
        "show_popup_to_admin": True,
        "server_time": None,
    }

    try:
        if getattr(frappe.flags, "in_install", False) or getattr(frappe.flags, "in_migrate", False):
            return failsafe_payload
        if not getattr(frappe, "db", None) or not frappe.db.table_exists("tabSingles"):
            return failsafe_payload

        status = get_billing_settings_status(include_disabled=True)
        if not status:
            return failsafe_payload

        state = status["state"]
        grace_remaining_seconds = status["grace_remaining_seconds"]
        return {
            "is_enabled": status["is_enabled"],
            "show_popup": status["show_popup"],
            "show_countdown": status["show_countdown"],
            "allow_dismiss": status["allow_dismiss"],
            "state": state,
            "mode": state,
            "is_expired": status["is_expired"],
            "block_non_admin_login": status["block_non_admin_login"],
            "lockdown_active": status["lockdown_active"],
            "force_lock": status["force_lock"],
            "is_admin": is_admin,
            "is_guest": is_guest,
            "grace_remaining_seconds": grace_remaining_seconds,
            "remaining_seconds": status["remaining_seconds"],
            "seconds_left": grace_remaining_seconds if state == "grace" else 0,
            "start_date": status["start_date"],
            "end_date": status["end_date"],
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
            "banner_image": status["banner_image"],
            "redirect_url": REDIRECT_URL,
            "show_popup_to_admin": status["show_popup_to_admin"],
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
