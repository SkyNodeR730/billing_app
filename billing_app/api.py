from datetime import date, datetime, time, timedelta
import json

import frappe
from frappe.utils import cint, get_datetime, getdate, now_datetime

WARNING_DAYS = 2
REDIRECT_URL = "/billing-page"
DEFAULT_LOGO_URL = "/assets/billing_app/images/billing_logo.png"
DEFAULT_WARNING_TITLE = "Subscription Expiring Soon"
DEFAULT_WARNING_MESSAGE = "Subscription notice: please review your billing status."
DEFAULT_MESSAGE = "Subscription notice: please review your billing status."
LOCKED_MESSAGE = "Subscription grace period expired. Only Administrator can log in."

_DATE_FORMATS = (
    "%Y-%m-%d",
    "%d-%m-%Y",
    "%d-%m-%y",
    "%Y/%m/%d",
    "%d/%m/%Y",
    "%d/%m/%y",
)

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


def _is_system_ready():
    """Return True only when database and tabSingles exist and setup/migrate is inactive."""
    if getattr(frappe.flags, "in_install", False) or getattr(frappe.flags, "in_migrate", False):
        return False
    if not getattr(frappe, "db", None):
        return False
    if not frappe.db.table_exists("tabSingles"):
        return False
    return True


def _parse_date(value):
    """Parse date, datetime, YYYY-MM-DD, DD-MM-YY, or DD-MM-YYYY safely into datetime.date."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    cleaned = str(value).strip()
    if not cleaned:
        return None

    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(cleaned, fmt).date()
        except ValueError:
            continue

    if len(cleaned) > 10 and cleaned[10] in ("T", " "):
        date_part = cleaned[:10]
        for fmt in _DATE_FORMATS:
            try:
                return datetime.strptime(date_part, fmt).date()
            except ValueError:
                continue

    try:
        parsed = getdate(cleaned)
        if isinstance(parsed, datetime):
            return parsed.date()
        if isinstance(parsed, date):
            return parsed
    except Exception:
        pass

    try:
        normalized = f"{cleaned[:-1]}+00:00" if cleaned.endswith("Z") else cleaned
        dt = get_datetime(normalized)
        return dt.date() if dt else None
    except Exception:
        return None


def _to_naive_now():
    """Return naive whole-second server datetime in the site timezone."""
    now = now_datetime()
    if getattr(now, "tzinfo", None) is not None:
        now = now.replace(tzinfo=None)
    return now.replace(microsecond=0)


def _to_site_iso(dt_value):
    """Format naive site-timezone datetime as ISO-8601 with site timezone offset."""
    if dt_value is None:
        return None
    dt = dt_value.replace(microsecond=0)
    try:
        tz_name = frappe.utils.get_system_timezone() if hasattr(frappe.utils, "get_system_timezone") else None
        if tz_name:
            from zoneinfo import ZoneInfo

            return dt.replace(tzinfo=ZoneInfo(tz_name)).isoformat(timespec="seconds")
    except Exception:
        pass
    return dt.isoformat(timespec="seconds")


def _is_admin_identifier(usr):
    """Return True strictly for Administrator username (case-insensitive) or Administrator email."""
    if not usr:
        return False
    cleaned = str(usr).strip()
    if cleaned.lower() == "administrator":
        return True
    try:
        admin_email = frappe.db.get_value("User", "Administrator", "email")
        if admin_email and cleaned.lower() == str(admin_email).strip().lower():
            return True
    except Exception:
        pass
    return False


def _extract_login_payload():
    """Extract (cmd, usr) from form_dict, form payload, or JSON body during login POSTs."""
    cmd = frappe.form_dict.get("cmd") if getattr(frappe, "form_dict", None) else None
    usr = frappe.form_dict.get("usr") if getattr(frappe, "form_dict", None) else None
    if getattr(frappe, "request", None):
        form = getattr(frappe.request, "form", None)
        if not cmd and form:
            cmd = form.get("cmd")
        if not usr and form:
            usr = form.get("usr")
        if not cmd or not usr:
            payload = frappe.request.get_json(silent=True) or {}
            if isinstance(payload, dict):
                cmd = cmd or payload.get("cmd")
                usr = usr or payload.get("usr")
    return cmd, usr


def _is_exempt_path(path):
    if not path:
        return True
    normalized = path.rstrip("/") or "/"
    if normalized in BYPASS_EXACT or path in BYPASS_EXACT:
        return True
    for prefix in BYPASS_PREFIXES:
        if prefix.endswith("/"):
            if path.startswith(prefix):
                return True
        elif normalized == prefix or path.startswith(prefix + "/"):
            return True
    return False


def _is_api_request(path):
    if path.startswith("/api/"):
        return True
    if getattr(frappe.request, "is_xhr", False):
        return True
    accept = (frappe.request.headers.get("Accept") or "").lower()
    return "application/json" in accept and "text/html" not in accept


def _raise_locked_auth_error():
    """Raise HTTP 403 AuthenticationError without creating a session cookie."""
    frappe.local.response["http_status_code"] = 403
    frappe.local.response["billing_locked"] = True
    frappe.local.response["redirect_url"] = REDIRECT_URL
    err = frappe.AuthenticationError(LOCKED_MESSAGE)
    err.http_status_code = 403
    raise err


def has_billing_settings_permission(doc=None, ptype="read", user=None):
    """Allow only Administrator to view or modify Billing App Settings."""
    target_user = user or (getattr(frappe.session, "user", None) if getattr(frappe, "session", None) else None)
    return target_user == "Administrator"


def _compute_billing_status():
    """Read exact Billing App Settings fields from tabSingles and compute live state."""
    singles = frappe.db.get_singles_dict("Billing App Settings") or {}
    now = _to_naive_now()
    server_now_iso = _to_site_iso(now)

    logo_url = str(singles.get("logo") or "").strip() or DEFAULT_LOGO_URL
    warning_title = str(singles.get("warning_title") or "").strip() or DEFAULT_WARNING_TITLE
    warning_message = str(singles.get("warning_message") or "").strip() or DEFAULT_WARNING_MESSAGE
    notification_text = str(singles.get("notification_text") or "").strip() or DEFAULT_MESSAGE

    raw_start = singles.get("start_date")
    raw_end = singles.get("end_date")
    raw_grace = singles.get("grace_days")

    start_obj = _parse_date(raw_start)
    start_str = start_obj.isoformat() if start_obj else None

    if raw_end is None or str(raw_end).strip() == "":
        return {
            "state": "active",
            "mode": "active",
            "show_popup": False,
            "show_countdown": False,
            "block_non_admin_login": False,
            "is_expired": False,
            "grace_remaining_seconds": 0,
            "seconds_left": 0,
            "start_date": start_str,
            "end_date": None,
            "grace_days": max(0, int(cint(raw_grace or 0))),
            "grace_end_date": None,
            "cycle_key": f"{start_str or ''}:",
            "server_now_iso": server_now_iso,
            "grace_end_iso": None,
            "popup_title": warning_title,
            "popup_message": "",
            "notification_text": notification_text,
            "logo_url": logo_url,
            "redirect_url": REDIRECT_URL,
        }

    end_obj = _parse_date(raw_end)
    if not end_obj:
        raise ValueError(f"Unparseable end_date in Billing App Settings: {raw_end!r}")

    grace_days = max(0, int(cint(raw_grace or 0)))
    warning_start = datetime.combine(end_obj - timedelta(days=WARNING_DAYS), time.min)
    end_dt = datetime.combine(end_obj, time(23, 59, 59))
    grace_end_obj = end_obj + timedelta(days=grace_days)
    grace_end = datetime.combine(grace_end_obj, time(23, 59, 59))

    end_str = end_obj.isoformat()
    grace_end_iso = _to_site_iso(grace_end)
    cycle_key = f"{start_str or ''}:{end_str}"

    if now < warning_start:
        state = "active"
        show_popup = False
        show_countdown = False
        block_non_admin_login = False
        grace_remaining_seconds = 0
        popup_title = "Subscription Status"
        popup_message = ""
    elif now <= end_dt:
        state = "warning"
        show_popup = True
        show_countdown = False
        block_non_admin_login = False
        grace_remaining_seconds = 0
        popup_title = warning_title
        popup_message = warning_message
    elif now <= grace_end:
        state = "grace"
        show_popup = True
        show_countdown = True
        block_non_admin_login = False
        grace_remaining_seconds = max(0, int((grace_end - now).total_seconds()))
        popup_title = "Grace Period Active"
        popup_message = notification_text
    else:
        state = "expired"
        show_popup = True
        show_countdown = True
        block_non_admin_login = True
        grace_remaining_seconds = 0
        popup_title = "Subscription Expired"
        popup_message = str(singles.get("notification_text") or "").strip() or LOCKED_MESSAGE
        notification_text = popup_message

    return {
        "state": state,
        "mode": state,
        "show_popup": show_popup,
        "show_countdown": show_countdown,
        "block_non_admin_login": block_non_admin_login,
        "is_expired": state == "expired",
        "grace_remaining_seconds": grace_remaining_seconds,
        "seconds_left": grace_remaining_seconds,
        "start_date": start_str,
        "end_date": end_str,
        "grace_days": grace_days,
        "grace_end_date": grace_end_obj.isoformat(),
        "cycle_key": cycle_key,
        "server_now_iso": server_now_iso,
        "grace_end_iso": grace_end_iso,
        "popup_title": popup_title,
        "popup_message": popup_message,
        "notification_text": notification_text,
        "logo_url": logo_url,
        "redirect_url": REDIRECT_URL,
    }


def _is_expired_now():
    """Evaluate live get_billing_state() directly so hooks never trust stale flags."""
    if not _is_system_ready():
        return False
    live = get_billing_state()
    if not live:
        return False
    return bool(live.get("state") == "expired" or live.get("is_expired") or live.get("block_non_admin_login"))


# ── Layer 2: on_login hook ────────────────────────────────────────────────────

def validate_login_access(login_manager=None):
    """Reject all non-Administrator logins when live state == 'expired'."""
    try:
        if getattr(frappe.flags, "in_install", False) or getattr(frappe.flags, "in_migrate", False):
            return
        if not _is_system_ready():
            return

        session_user = getattr(frappe.session, "user", None) if getattr(frappe, "session", None) else None
        if session_user == "Administrator":
            return

        user = getattr(login_manager, "user", None) if login_manager else None
        if not user:
            user = session_user
        if not user or user == "Guest" or _is_admin_identifier(user):
            return

        if _is_expired_now():
            lm = getattr(frappe.local, "login_manager", None) or login_manager
            if lm and hasattr(lm, "logout"):
                try:
                    lm.logout()
                except TypeError:
                    lm.logout(user=user)
                except Exception:
                    pass
            _raise_locked_auth_error()
    except frappe.AuthenticationError:
        raise
    except Exception:
        try:
            frappe.log_error(title="billing_app.validate_login_access", message=frappe.get_traceback())
        except Exception:
            pass
        raise


# ── Layer 1: before_request hook ──────────────────────────────────────────────

def enforce_subscription_redirect():
    """Block non-Administrator POST /api/method/login and redirect expired sessions."""
    try:
        if getattr(frappe.flags, "in_install", False) or getattr(frappe.flags, "in_migrate", False):
            return
        if not getattr(frappe, "request", None) or not _is_system_ready():
            return

        path = frappe.request.path or ""
        normalized_path = path.rstrip("/") or "/"
        method = (frappe.request.method or "").upper()
        cmd, usr = _extract_login_payload()

        # Layer 1: Pre-auth intercept before LoginManager creates a session
        if method == "POST" and (normalized_path == "/api/method/login" or cmd == "login"):
            if not _is_admin_identifier(usr) and _is_expired_now():
                _raise_locked_auth_error()
            return

        if _is_exempt_path(path):
            return

        user = getattr(frappe.session, "user", None) if getattr(frappe, "session", None) else None
        if not user or user == "Guest" or user == "Administrator" or _is_admin_identifier(user):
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
        try:
            frappe.log_error(title="billing_app.enforce_subscription_redirect", message=frappe.get_traceback())
        except Exception:
            pass


@frappe.whitelist(allow_guest=True)
def get_billing_state():
    """Single source of truth returning live billing state, logo_url, and ISO timestamps."""
    user = getattr(frappe.session, "user", None) if getattr(frappe, "session", None) else None
    is_admin = _is_admin_identifier(user)
    is_guest = not user or user == "Guest"

    if not _is_system_ready():
        return {
            "state": "unconfigured",
            "mode": "unconfigured",
            "show_popup": False,
            "show_countdown": False,
            "block_non_admin_login": False,
            "is_expired": False,
            "grace_remaining_seconds": 0,
            "seconds_left": 0,
            "logo_url": DEFAULT_LOGO_URL,
            "server_now_iso": None,
            "grace_end_iso": None,
            "is_admin": is_admin,
            "is_guest": is_guest,
            "redirect_url": REDIRECT_URL,
        }

    try:
        status = _compute_billing_status()
        status["is_admin"] = is_admin
        status["is_guest"] = is_guest
        return status
    except Exception:
        try:
            frappe.log_error(title="billing_app.get_billing_state", message=frappe.get_traceback())
        except Exception:
            pass
        return {
            "state": "error",
            "mode": "error",
            "error": True,
            "show_popup": False,
            "show_countdown": False,
            "block_non_admin_login": False,
            "is_expired": False,
            "grace_remaining_seconds": 0,
            "seconds_left": 0,
            "logo_url": DEFAULT_LOGO_URL,
            "server_now_iso": None,
            "grace_end_iso": None,
            "is_admin": is_admin,
            "is_guest": is_guest,
            "redirect_url": REDIRECT_URL,
        }


def inject_billing_website_context(context):
    """Inject live billing state into website and /login Jinja context."""
    try:
        if not _is_system_ready():
            return
        payload = get_billing_state()
        context["billing_state"] = payload
        safe_json = json.dumps(payload).replace("</", "<\\/")
        existing_head = context.get("head_html") or ""
        snippet = f"<script>window.__BILLING_STATE__ = {safe_json};</script>"
        if "window.__BILLING_STATE__" not in existing_head:
            context["head_html"] = f"{existing_head}\n{snippet}" if existing_head else snippet
    except Exception:
        try:
            frappe.log_error(title="billing_app.inject_billing_website_context", message=frappe.get_traceback())
        except Exception:
            pass


# Backwards-compatible aliases during bench migrate / cached hook transitions
check_subscription_on_login = validate_login_access
intercept_web_request = enforce_subscription_redirect
_get_billing_status = _compute_billing_status
