from datetime import date, datetime, time, timedelta

import frappe
from frappe.utils import cint, get_datetime, getdate, now_datetime

WARNING_DAYS = 3
DEFAULT_MESSAGE = "Your subscription renewal is due."
LOCKED_MESSAGE = "Subscription has ended. Only Administrator can log in."

_DATE_FORMATS = (
    "%Y-%m-%d",
    "%d-%m-%Y",
    "%d-%m-%y",
    "%Y/%m/%d",
    "%d/%m/%Y",
    "%d/%m/%y",
)

# ── Whitelisted paths that must never be redirected ──────────────────────────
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


def _safe_log_error(title):
    """Log traceback only when Error Log table is available and install/migrate is inactive."""
    try:
        if getattr(frappe.flags, "in_install", False) or getattr(frappe.flags, "in_migrate", False):
            return
        if getattr(frappe, "db", None) and frappe.db.table_exists("Error Log"):
            frappe.log_error(title=title, message=frappe.get_traceback())
    except Exception:
        pass


def _is_system_ready():
    """Return True only when database and tabSingles are available."""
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
    """Return site-timezone current datetime normalized as naive whole-second datetime."""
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
    Modes: 'normal' | 'warning' | 'grace' | 'expired'
    Returns None only when explicitly disabled or unconfigured.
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
    end_obj = _parse_date(raw_end)
    if not end_obj:
        return None

    raw_grace = _first_non_blank(singles, "grace_period_days", "grace_days")
    grace_days = max(0, cint(raw_grace or 0))

    now = _to_naive_now()
    end_dt = datetime.combine(end_obj, time(23, 59, 59))
    grace_end_dt = datetime.combine(end_obj + timedelta(days=grace_days), time(23, 59, 59))

    seconds_to_end = (end_dt - now).total_seconds()
    seconds_to_grace_end = (grace_end_dt - now).total_seconds()

    if seconds_to_end > WARNING_DAYS * 86400:
        mode = "normal"
        seconds_left = seconds_to_end
    elif seconds_to_end >= 0:
        mode = "warning"
        seconds_left = seconds_to_end
    elif seconds_to_grace_end >= 0:
        mode = "grace"
        seconds_left = seconds_to_grace_end
    else:
        mode = "expired"
        seconds_left = 0

    notification_text = str(
        _first_non_blank(singles, "notification_text", "popup_message") or DEFAULT_MESSAGE
    ).strip()
    banner_image = _first_non_blank(singles, "banner_image", "logo")
    if banner_image is not None:
        banner_image = str(banner_image).strip() or None

    return {
        "mode": mode,
        "seconds_left": int(max(0, seconds_left)),
        "notification_text": notification_text,
        "banner_image": banner_image,
        "login_blocked": mode in ("grace", "expired"),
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


# ── on_login hook ─────────────────────────────────────────────────────────────

def check_subscription_on_login(login_manager=None):
    """Block all logins except Administrator after billing_end_date (grace or expired)."""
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

        status = _get_billing_status()
        if status and status["login_blocked"]:
            _logout_session(login_manager=login_manager, user=user)
            frappe.local.response["http_status_code"] = 403
            frappe.local.response["billing_locked"] = True
            frappe.local.response["redirect_url"] = f"/billing-page?status={status['mode']}"
            raise frappe.AuthenticationError(LOCKED_MESSAGE)
    except frappe.AuthenticationError:
        raise
    except Exception:
        _safe_log_error("Billing App Login Restriction Error")


# ── before_request hook ───────────────────────────────────────────────────────

def intercept_web_request():
    """Block non-Administrator logins and redirect active non-admin sessions after end date."""
    try:
        if getattr(frappe.flags, "in_install", False) or getattr(frappe.flags, "in_migrate", False):
            return
        if not getattr(frappe, "request", None) or not _is_system_ready():
            return

        path = frappe.request.path or ""
        normalized_path = path.rstrip("/") or "/"
        method = (frappe.request.method or "").upper()
        cmd, usr = _extract_login_payload()

        # Block POST /api/method/login and cmd=login for non-Administrator after end date
        if method == "POST" and (normalized_path == "/api/method/login" or cmd == "login"):
            if usr and not _is_admin_identifier(usr):
                status = _get_billing_status()
                if status and status["login_blocked"]:
                    _logout_session(user=usr)
                    frappe.local.response["http_status_code"] = 403
                    frappe.local.response["billing_locked"] = True
                    frappe.local.response["redirect_url"] = f"/billing-page?status={status['mode']}"
                    frappe.throw(LOCKED_MESSAGE, exc=frappe.PermissionError)
            return

        if _is_exempt_path(path):
            return

        user = getattr(frappe.session, "user", None) if frappe.session else None
        if not user or user == "Guest" or _is_admin_identifier(user):
            return

        status = _get_billing_status()
        if not status or not status["login_blocked"]:
            return

        redirect_target = f"/billing-page?status={status['mode']}"
        if _is_api_request(path):
            frappe.local.response["http_status_code"] = 403
            frappe.local.response["billing_locked"] = True
            frappe.local.response["redirect_url"] = redirect_target
            frappe.throw(LOCKED_MESSAGE, exc=frappe.PermissionError)

        frappe.flags.redirect_location = redirect_target
        frappe.local.response["type"] = "redirect"
        frappe.local.response["location"] = redirect_target
        raise frappe.Redirect
    except (frappe.Redirect, frappe.PermissionError, frappe.AuthenticationError):
        raise
    except Exception:
        _safe_log_error("Billing App Request Intercept Error")


# ── Public API ────────────────────────────────────────────────────────────────

@frappe.whitelist(allow_guest=True)
def get_billing_state():
    """Guest-accessible endpoint returning live countdown state for popup & auth screens."""
    user = getattr(frappe.session, "user", None) if getattr(frappe, "session", None) else None
    is_admin = _is_admin_identifier(user)
    is_guest = not user or user == "Guest"

    try:
        status = _get_billing_status()
        if not status:
            return {
                "is_enabled": False,
                "show_popup": False,
                "mode": "normal",
                "state": "normal",
                "seconds_left": 0,
                "login_blocked": False,
                "is_admin": is_admin,
                "is_guest": is_guest,
            }

        mode = status["mode"]
        show_popup = mode in ("warning", "grace", "expired")

        return {
            "is_enabled": True,
            "show_popup": show_popup,
            "mode": mode,
            "state": mode,
            "seconds_left": status["seconds_left"],
            "notification_text": status["notification_text"],
            "banner_image": status["banner_image"],
            "login_blocked": status["login_blocked"],
            "is_admin": is_admin,
            "is_guest": is_guest,
            "redirect_url": f"/billing-page?status={mode}",
        }
    except Exception:
        _safe_log_error("billing_app.get_billing_state")
        return {
            "is_enabled": False,
            "show_popup": False,
            "mode": "error",
            "state": "error",
            "error": True,
        }


# Backwards-compatible hook aliases
validate_login_access = check_subscription_on_login
enforce_subscription_redirect = intercept_web_request
