from datetime import date, datetime, time, timedelta

import frappe
from frappe.utils import cint, get_datetime, getdate, now_datetime

WARNING_DAYS = 3
REDIRECT_URL = "/billing-page"
DEFAULT_MESSAGE = "Your subscription renewal is due."
LOCKED_MESSAGE = "Subscription expired. Only Administrator can log in."

_DATE_FORMATS = (
    "%Y-%m-%d",
    "%d-%m-%Y",
    "%d-%m-%y",
    "%Y/%m/%d",
    "%d/%m/%Y",
    "%d/%m/%y",
)

# Paths exempt from active-session redirect enforcement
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
    "/billing-page",
    "/billing_login",
    "/grace_period",
    "/assets/",
    "/files/",
    "/private/files/",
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
    """Parse date, datetime, YYYY-MM-DD, DD-MM-YYYY, or DD-MM-YY safely into datetime.date."""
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
    """Return site-timezone current datetime as a naive whole-second datetime."""
    now = now_datetime()
    if getattr(now, "tzinfo", None) is not None:
        now = now.replace(tzinfo=None)
    return now.replace(microsecond=0)


def _first_non_blank(mapping, *keys):
    for key in keys:
        val = mapping.get(key)
        if val is not None and str(val).strip() != "":
            return val
    return None


def _is_admin_identifier(usr):
    """Return True strictly for Administrator username or Administrator account email."""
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


def _get_billing_status():
    """
    Evaluate billing state from tabSingles cleanly and deterministically.
    States: 'active' | 'warning' | 'grace' | 'expired'
    """
    if not _is_system_ready():
        return None

    singles = frappe.db.get_singles_dict("Billing App Settings") or {}
    if not singles:
        return None

    raw_enabled = singles.get("is_enabled")
    is_enabled = True if raw_enabled is None or str(raw_enabled).strip() == "" else bool(cint(raw_enabled))
    if not is_enabled:
        return None

    raw_end = _first_non_blank(singles, "billing_end_date", "end_date")
    if raw_end is None:
        return None
    end_obj = _parse_date(raw_end)
    if not end_obj:
        raise ValueError(f"Unparseable billing end date in Billing App Settings: {raw_end!r}")

    raw_grace = _first_non_blank(singles, "grace_period_days", "grace_days")
    grace_days = max(0, cint(raw_grace or 0))

    now = _to_naive_now()
    end_dt = datetime.combine(end_obj, time(23, 59, 59))
    grace_end_dt = datetime.combine(end_obj + timedelta(days=grace_days), time(23, 59, 59))

    seconds_to_end = (end_dt - now).total_seconds()
    seconds_to_grace_end = (grace_end_dt - now).total_seconds()

    if seconds_to_end > WARNING_DAYS * 86400:
        state = "active"
        seconds_left = 0
    elif seconds_to_end >= 0:
        state = "warning"
        seconds_left = seconds_to_end
    elif seconds_to_grace_end >= 0:
        state = "grace"
        seconds_left = seconds_to_grace_end
    else:
        state = "expired"
        seconds_left = 0

    notification_text = str(
        _first_non_blank(singles, "notification_text", "popup_message")
        or (LOCKED_MESSAGE if state == "expired" else DEFAULT_MESSAGE)
    ).strip()
    banner_image = _first_non_blank(singles, "banner_image", "logo")
    if banner_image is not None:
        banner_image = str(banner_image).strip() or None

    return {
        "state": state,
        "mode": state,
        "seconds_left": int(max(0, seconds_left)),
        "notification_text": notification_text,
        "banner_image": banner_image,
        "is_expired": state == "expired",
        "block_non_admin_login": state == "expired",
    }


def _logout_session(login_manager=None, user=None):
    lm = getattr(frappe.local, "login_manager", None) or login_manager
    if lm and hasattr(lm, "logout"):
        try:
            lm.logout()
        except TypeError:
            lm.logout(user=user)
        except Exception:
            pass


def _current_state_is_expired():
    """Evaluate get_billing_state() directly so hooks enforce live state transitions."""
    if not _is_system_ready():
        return False
    live = get_billing_state()
    if not live:
        return False
    return bool(live.get("state") == "expired" or live.get("block_non_admin_login"))


# ── on_login hook ─────────────────────────────────────────────────────────────

def validate_login_access(login_manager=None):
    """Block all logins except Administrator when state == 'expired'."""
    try:
        if getattr(frappe.flags, "in_install", False) or getattr(frappe.flags, "in_migrate", False):
            return
        if not _is_system_ready():
            return

        user = getattr(login_manager, "user", None) if login_manager else None
        if not user and getattr(frappe, "session", None):
            user = getattr(frappe.session, "user", None)
        if not user or user == "Guest" or _is_admin_identifier(user):
            return

        if _current_state_is_expired():
            _logout_session(login_manager=login_manager, user=user)
            frappe.local.response["http_status_code"] = 403
            frappe.local.response["billing_locked"] = True
            frappe.local.response["redirect_url"] = REDIRECT_URL
            raise frappe.AuthenticationError(LOCKED_MESSAGE)
    except frappe.AuthenticationError:
        raise
    except Exception:
        try:
            frappe.log_error(title="billing_app.validate_login_access", message=frappe.get_traceback())
        except Exception:
            pass
        raise


check_subscription_on_login = validate_login_access


# ── before_request hook ───────────────────────────────────────────────────────

def enforce_subscription_redirect():
    """Block non-Administrator POST /api/method/login and redirect sessions when expired."""
    try:
        if getattr(frappe.flags, "in_install", False) or getattr(frappe.flags, "in_migrate", False):
            return
        if not getattr(frappe, "request", None) or not _is_system_ready():
            return

        path = frappe.request.path or ""
        normalized_path = path.rstrip("/") or "/"
        method = (frappe.request.method or "").upper()
        cmd, usr = _extract_login_payload()

        if method == "POST" and (normalized_path == "/api/method/login" or cmd == "login"):
            if usr and not _is_admin_identifier(usr) and _current_state_is_expired():
                _logout_session(user=usr)
                frappe.local.response["http_status_code"] = 403
                frappe.local.response["billing_locked"] = True
                frappe.local.response["redirect_url"] = REDIRECT_URL
                frappe.throw(LOCKED_MESSAGE, exc=frappe.PermissionError)
            return

        if _is_exempt_path(path):
            return

        user = getattr(frappe.session, "user", None) if frappe.session else None
        if not user or user == "Guest" or _is_admin_identifier(user):
            return

        if not _current_state_is_expired():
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


intercept_web_request = enforce_subscription_redirect


# ── Public API ────────────────────────────────────────────────────────────────

@frappe.whitelist(allow_guest=True)
def get_billing_state():
    """Return live date-driven billing state and countdown; log errors cleanly."""
    user = getattr(frappe.session, "user", None) if getattr(frappe, "session", None) else None
    is_admin = _is_admin_identifier(user)
    is_guest = not user or user == "Guest"

    if not _is_system_ready():
        return {
            "is_enabled": False,
            "show_popup": False,
            "show_countdown": False,
            "state": "unconfigured",
            "mode": "unconfigured",
            "is_expired": False,
            "block_non_admin_login": False,
            "login_blocked": False,
            "seconds_left": 0,
            "grace_remaining_seconds": 0,
            "is_admin": is_admin,
            "is_guest": is_guest,
            "redirect_url": REDIRECT_URL,
        }

    try:
        status = _get_billing_status()
        if not status:
            return {
                "is_enabled": False,
                "show_popup": False,
                "show_countdown": False,
                "state": "active",
                "mode": "active",
                "is_expired": False,
                "block_non_admin_login": False,
                "login_blocked": False,
                "seconds_left": 0,
                "grace_remaining_seconds": 0,
                "is_admin": is_admin,
                "is_guest": is_guest,
                "redirect_url": REDIRECT_URL,
            }

        state = status["state"]
        show_popup = state in ("warning", "grace", "expired")
        seconds_left = status["seconds_left"]

        return {
            "is_enabled": True,
            "show_popup": show_popup,
            "show_countdown": state in ("warning", "grace", "expired"),
            "state": state,
            "mode": state,
            "is_expired": status["is_expired"],
            "block_non_admin_login": status["block_non_admin_login"],
            "login_blocked": status["block_non_admin_login"],
            "seconds_left": seconds_left,
            "grace_remaining_seconds": seconds_left if state == "grace" else 0,
            "notification_text": status["notification_text"],
            "banner_image": status["banner_image"],
            "is_admin": is_admin,
            "is_guest": is_guest,
            "redirect_url": REDIRECT_URL,
        }
    except Exception:
        try:
            frappe.log_error(title="billing_app.get_billing_state", message=frappe.get_traceback())
        except Exception:
            pass
        return {
            "is_enabled": False,
            "show_popup": False,
            "show_countdown": False,
            "state": "error",
            "mode": "error",
            "is_expired": False,
            "block_non_admin_login": False,
            "login_blocked": False,
            "error": True,
            "is_admin": is_admin,
            "is_guest": is_guest,
            "redirect_url": REDIRECT_URL,
        }
