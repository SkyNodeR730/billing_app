import json

import frappe
from frappe.utils import add_to_date, get_datetime, getdate, now_datetime

WARNING_DAYS = 3
REDIRECT_URL = "/billing-page"
DEFAULT_LOGO_URL = "/assets/billing_app/images/billing_logo.png"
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
    if cleaned == "Administrator":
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
    """Return trimmed notification_text (or legacy popup_message) with safe fallback."""
    text = (doc.get("notification_text") or doc.get("popup_message") or "").strip()
    return text or fallback


def has_billing_settings_permission(doc=None, ptype="read", user=None):
    """Allow only Administrator to view or modify Billing App Settings."""
    target_user = user or (getattr(frappe.session, "user", None) if getattr(frappe, "session", None) else None)
    return target_user == "Administrator"


def get_billing_settings_status(include_disabled=False):
    """Compute billing state, lockdown status, and remaining seconds safely."""
    try:
        if not _is_system_ready():
            return None

        has_singles_row = bool(
            frappe.db.sql(
                "SELECT 1 FROM `tabSingles` WHERE `doctype` = %s LIMIT 1",
                ("Billing App Settings",),
            )
        )
        if not has_singles_row and not include_disabled:
            return {
                "is_enabled": True,
                "state": "warning",
                "lockdown_active": False,
                "remaining_seconds": 0,
                "end_date": None,
                "grace_end_date": None,
                "notification_text": DEFAULT_MESSAGE,
                "logo_url": DEFAULT_LOGO_URL,
                "banner_image": None,
                "show_popup_to_admin": True,
                "show_popup": True,
            }

        doc = frappe.get_single("Billing App Settings")
        notification_text = _resolve_notification_text(doc, DEFAULT_MESSAGE)
        logo_url = _resolve_logo_url(doc)
        banner_image = (doc.get("banner_image") or "").strip() or None
        raw_show_admin = doc.get("show_popup_to_admin")
        show_popup_to_admin = True if raw_show_admin is None else bool(int(raw_show_admin))
        lockdown_mode = bool(int(doc.get("lockdown_mode") or doc.get("block_non_admin_login") or 0))
        is_enabled = bool(doc.is_enabled)

        if lockdown_mode:
            end_str = str(getdate(doc.billing_end_date)) if doc.billing_end_date else None
            grace_days = max(0, int(doc.grace_period_days or 0))
            grace_str = None
            if doc.billing_end_date:
                end_dt = _to_naive_dt(getdate(doc.billing_end_date))
                grace_str = str(getdate(_to_naive_dt(add_to_date(end_dt, days=grace_days))))
            return {
                "is_enabled": True,
                "state": "expired",
                "lockdown_active": True,
                "remaining_seconds": 0,
                "end_date": end_str,
                "grace_end_date": grace_str,
                "notification_text": _resolve_notification_text(doc, LOCKED_MESSAGE),
                "logo_url": logo_url,
                "banner_image": banner_image,
                "show_popup_to_admin": show_popup_to_admin,
                "show_popup": True,
            }

        if not is_enabled:
            if not include_disabled:
                return None
            return {
                "is_enabled": False,
                "state": "active",
                "lockdown_active": False,
                "remaining_seconds": 0,
                "end_date": str(getdate(doc.billing_end_date)) if doc.billing_end_date else None,
                "grace_end_date": None,
                "notification_text": notification_text,
                "logo_url": logo_url,
                "banner_image": banner_image,
                "show_popup_to_admin": show_popup_to_admin,
                "show_popup": False,
            }

        if not doc.billing_end_date:
            return {
                "is_enabled": True,
                "state": "warning",
                "lockdown_active": False,
                "remaining_seconds": 0,
                "end_date": None,
                "grace_end_date": None,
                "notification_text": notification_text,
                "logo_url": logo_url,
                "banner_image": banner_image,
                "show_popup_to_admin": show_popup_to_admin,
                "show_popup": True,
            }

        now = _to_naive_dt(now_datetime())
        end_date_obj = getdate(doc.billing_end_date)
        end_dt = _to_naive_dt(end_date_obj)
        grace_days = max(0, int(doc.grace_period_days or 0))
        grace_end_dt = _to_naive_dt(add_to_date(end_dt, days=grace_days))

        seconds_to_end = (end_dt - now).total_seconds()
        seconds_to_grace_end = (grace_end_dt - now).total_seconds()

        if seconds_to_end > WARNING_DAYS * 86400:
            state = "active"
            remaining_seconds = seconds_to_end
        elif seconds_to_end > 0:
            state = "warning"
            remaining_seconds = seconds_to_end
        elif seconds_to_grace_end > 0:
            state = "grace"
            remaining_seconds = seconds_to_grace_end
        else:
            state = "expired"
            remaining_seconds = 0

        return {
            "is_enabled": True,
            "state": state,
            "lockdown_active": state == "expired",
            "remaining_seconds": int(max(0, remaining_seconds)),
            "end_date": str(end_date_obj),
            "grace_end_date": str(getdate(grace_end_dt)),
            "notification_text": notification_text,
            "logo_url": logo_url,
            "banner_image": banner_image,
            "show_popup_to_admin": show_popup_to_admin,
            "show_popup": True,
        }
    except Exception:
        _safe_log_error("Billing App Status Error")
        return None


def validate_auth_attempt(login_manager=None):
    """Block all non-Administrator logins when expired or lockdown_mode is active."""
    try:
        if getattr(frappe.flags, "in_install", False) or getattr(frappe.flags, "in_migrate", False):
            return
        if not _is_system_ready():
            return

        user = _current_user(login_manager)
        if not user or _is_admin_identifier(user):
            return

        status = get_billing_settings_status()
        if status and (status["state"] == "expired" or status.get("lockdown_active")):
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
            if usr and not _is_admin_identifier(usr):
                status = get_billing_settings_status()
                if status and (status["state"] == "expired" or status.get("lockdown_active")):
                    _clear_partial_session(user=usr)
                    frappe.local.response["http_status_code"] = 403
                    frappe.local.response["billing_locked"] = True
                    frappe.local.response["redirect_url"] = REDIRECT_URL
                    frappe.throw(LOCKED_MESSAGE, exc=frappe.PermissionError)
            return

        user = getattr(frappe.session, "user", None) if getattr(frappe, "session", None) else None
        if not user or user in ("Administrator", "Guest"):
            return

        if _is_exempt_path(path):
            return

        status = get_billing_settings_status()
        if not status or not (status["state"] == "expired" or status.get("lockdown_active")):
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
    """Fail-safe guest endpoint returning subscription state and countdown for popup/login."""
    user = getattr(frappe.session, "user", None) if getattr(frappe, "session", None) else None
    is_admin = user == "Administrator"
    is_guest = not user or user == "Guest"

    failsafe_payload = {
        "is_enabled": True,
        "show_popup": True,
        "state": "warning",
        "mode": "warning",
        "lockdown_active": False,
        "is_admin": is_admin,
        "is_guest": is_guest,
        "remaining_seconds": 0,
        "seconds_left": 0,
        "end_date": None,
        "grace_end_date": None,
        "message": DEFAULT_MESSAGE,
        "notification_text": DEFAULT_MESSAGE,
        "logo_url": DEFAULT_LOGO_URL,
        "banner_image": None,
        "redirect_url": REDIRECT_URL,
        "show_popup_to_admin": True,
    }

    try:
        if getattr(frappe.flags, "in_install", False) or getattr(frappe.flags, "in_migrate", False):
            return failsafe_payload
        if not getattr(frappe, "db", None) or not frappe.db.table_exists("tabSingles"):
            return failsafe_payload

        status = get_billing_settings_status()
        if not status:
            # Explicit disable (is_enabled == 0 with lockdown_mode == 0)
            return {
                **failsafe_payload,
                "is_enabled": False,
                "show_popup": False,
                "state": "active",
                "mode": "active",
                "message": "",
                "notification_text": "",
            }

        state = status["state"]
        remaining_seconds = status["remaining_seconds"]
        return {
            "is_enabled": status["is_enabled"],
            "show_popup": status["show_popup"],
            "state": state,
            "mode": state,
            "lockdown_active": status["lockdown_active"],
            "is_admin": is_admin,
            "is_guest": is_guest,
            "remaining_seconds": remaining_seconds,
            "seconds_left": remaining_seconds,
            "end_date": status["end_date"],
            "grace_end_date": status["grace_end_date"],
            "message": status["notification_text"],
            "notification_text": status["notification_text"],
            "logo_url": status["logo_url"],
            "banner_image": status["banner_image"],
            "redirect_url": REDIRECT_URL,
            "show_popup_to_admin": status["show_popup_to_admin"],
        }
    except Exception:
        _safe_log_error("Billing App API Error")
        return failsafe_payload


def inject_billing_website_context(context):
    """Inject fail-safe billing state into website and /login Jinja context."""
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
