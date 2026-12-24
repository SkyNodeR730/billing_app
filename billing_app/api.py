from datetime import date, datetime, time, timedelta

import frappe
from frappe.utils import cint, get_datetime, getdate, now_datetime


_DATE_FORMATS = (
    "%Y-%m-%d",
    "%d-%m-%Y",
    "%d-%m-%y",
    "%Y/%m/%d",
    "%d/%m/%Y",
    "%d/%m/%y",
)


# ── Whitelisted paths that must never be redirected ──────────────────────────
BYPASS_PATHS = (
    "/billing-page",
    "/billing",
    "/billing_login",
    "/grace_period",
    "/login",
    "/logout",
    "/api/",
    "/assets/",
    "/files/",
    "/favicon.ico",
    "/robots.txt",
    "/__status",
    "/sitemap.xml",
)

# Only intercept requests that are going into the Frappe desk (/app)
# This ensures the public website (sky_node_services) is NEVER touched.
DESK_ONLY = True


LOCKED_MESSAGE = "Your subscription grace period has expired. Only Administrator can log in."

EXEMPT_API_PATHS = frozenset({
    "/api/method/login",
    "/api/method/logout",
    "/api/method/billing_app.api.get_billing_state",
})


def _is_administrator(usr):
    """Return True strictly for the Administrator account (username or its email)."""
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
    """Extract (cmd, usr) from form_dict, form body, or JSON body."""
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


def _raise_locked_error():
    """Reject non-Administrator login attempts with HTTP 403 and no session."""
    frappe.local.response["http_status_code"] = 403
    frappe.local.response["billing_locked"] = True
    frappe.local.response["redirect_url"] = "/billing-page?status=expired"
    frappe.local.response["message"] = LOCKED_MESSAGE
    err = frappe.AuthenticationError(LOCKED_MESSAGE)
    err.http_status_code = 403
    raise err


def _get_billing_status():
    """
    Internal helper — reads tabSingles directly (no AttributeError across legacy/new schemas)
    and returns a dict with mode and seconds_left.
    Modes: 'normal' | 'warning' | 'grace' | 'expired'
    Returns None if billing tracking is explicitly disabled or no end date is configured.
    """
    try:
        if getattr(frappe.flags, "in_install", False) or getattr(frappe.flags, "in_migrate", False):
            return None
        if not getattr(frappe, "db", None) or not frappe.db.table_exists("tabSingles"):
            return None

        singles = frappe.db.get_singles_dict("Billing App Settings") or {}

        # Respect explicit is_enabled=0 from legacy schema; treat missing/blank row as enabled
        # so sites migrated onto the newer schema (without is_enabled) stay enforced.
        raw_enabled = singles.get("is_enabled")
        if raw_enabled in (0, "0", False, "false", "False"):
            return None

        using_legacy_end = bool(str(singles.get("billing_end_date") or "").strip())
        raw_end = singles.get("billing_end_date") if using_legacy_end else singles.get("end_date")
        end_obj = _parse_date(raw_end)
        if not end_obj:
            return None

        if using_legacy_end:
            raw_grace = singles.get("grace_period_days")
            if raw_grace in (None, ""):
                raw_grace = singles.get("grace_days")
        else:
            raw_grace = singles.get("grace_days")
            if raw_grace in (None, ""):
                raw_grace = singles.get("grace_period_days")

        grace_days = max(0, int(cint(raw_grace or 0)))

        now = now_datetime()
        if getattr(now, "tzinfo", None) is not None:
            now = now.replace(tzinfo=None)
        now = now.replace(microsecond=0)

        end_dt = datetime.combine(end_obj, time(23, 59, 59))
        grace_end_dt = datetime.combine(end_obj + timedelta(days=grace_days), time(23, 59, 59))

        seconds_left = (end_dt - now).total_seconds()
        grace_seconds_left = (grace_end_dt - now).total_seconds()

        if seconds_left > 3 * 86400:
            mode = "normal"
        elif seconds_left > 0:
            mode = "warning"
        elif grace_seconds_left > 0:
            mode = "grace"
            seconds_left = grace_seconds_left
        else:
            mode = "expired"
            seconds_left = 0

        notification_text = str(
            singles.get("notification_text")
            or singles.get("popup_message")
            or ""
        ).strip() or "Your subscription renewal is due."
        banner_image = str(
            singles.get("banner_image")
            or singles.get("logo")
            or ""
        ).strip() or None

        return {
            "mode": mode,
            "seconds_left": int(max(0, seconds_left)),
            "notification_text": notification_text,
            "banner_image": banner_image,
            "end_date": end_obj.isoformat(),
            "grace_end_date": (end_obj + timedelta(days=grace_days)).isoformat(),
        }
    except Exception:
        frappe.log_error(title="Billing App Status Error", message=frappe.get_traceback())
        return None


# ── on_login hook ─────────────────────────────────────────────────────────────

def check_subscription_on_login(login_manager=None):
    """
    Fired after a successful credential check.
    Blocks ALL non-Administrator users (including System Managers) when fully expired.
    """
    if getattr(frappe.flags, "in_install", False) or getattr(frappe.flags, "in_migrate", False):
        return

    user = getattr(login_manager, "user", None) if login_manager else None
    if not user:
        user = getattr(frappe.session, "user", None) if getattr(frappe, "session", None) else None
    if not user or user == "Guest" or user == "Administrator":
        return

    status = _get_billing_status()
    if status and status["mode"] == "expired":
        lm = getattr(frappe.local, "login_manager", None) or login_manager
        if lm and hasattr(lm, "logout"):
            try:
                lm.logout()
            except TypeError:
                lm.logout(user=user)
            except Exception:
                pass
        _raise_locked_error()


# ── before_request hook ───────────────────────────────────────────────────────

def intercept_web_request():
    """
    Fired before every web request.
    1. Rejects non-Administrator POST /api/method/login with HTTP 403 when expired.
    2. Redirects authenticated non-Administrator users to /billing-page when expired.
    3. Rejects non-exempt API calls from authenticated non-Administrator users when expired.
    """
    if getattr(frappe.flags, "in_install", False) or getattr(frappe.flags, "in_migrate", False):
        return
    if not getattr(frappe, "request", None):
        return

    path = frappe.request.path or ""
    normalized_path = path.rstrip("/") or "/"
    method = (frappe.request.method or "").upper()

    # Layer 1: Pre-auth login rejection before LoginManager creates a session
    if method == "POST":
        cmd, usr = _extract_login_payload()
        if normalized_path == "/api/method/login" or cmd == "login":
            if usr and not _is_administrator(usr):
                status = _get_billing_status()
                if status and status["mode"] == "expired":
                    _raise_locked_error()
            return

    # Always allow exempt API calls (logout, billing state check, login GET)
    if normalized_path in EXEMPT_API_PATHS:
        return

    # Only enforce for authenticated sessions; leave guests alone
    user = getattr(frappe.session, "user", None) if getattr(frappe, "session", None) else None
    if not user or user == "Guest":
        return

    # Only Administrator has access when grace period has ended
    if user == "Administrator":
        return

    # Block non-exempt API calls for logged-in non-Administrator users when expired
    if path.startswith("/api/"):
        status = _get_billing_status()
        if status and status["mode"] == "expired":
            frappe.local.response["http_status_code"] = 403
            frappe.local.response["billing_locked"] = True
            frappe.local.response["redirect_url"] = "/billing-page?status=expired"
            frappe.throw(LOCKED_MESSAGE, exc=frappe.PermissionError)
        return

    # Skip whitelisted paths to avoid redirect loops
    if any(path.startswith(p) for p in BYPASS_PATHS):
        return

    # When DESK_ONLY=True, only intercept Frappe desk (/app) browser routes.
    if DESK_ONLY and not path.startswith("/app"):
        return

    status = _get_billing_status()
    if not status:
        return

    if status["mode"] == "expired":
        # Hard redirect — grace period ended
        frappe.flags.redirect_location = "/billing-page?status=expired"
        frappe.local.response["type"] = "redirect"
        frappe.local.response["location"] = "/billing-page?status=expired"
        raise frappe.Redirect


# ── Public API ────────────────────────────────────────────────────────────────

@frappe.whitelist(allow_guest=True)
def get_billing_state():
    """
    Guest-accessible API endpoint called by billing_popup.js
    to determine whether to show the notification banner.
    """
    try:
        status = _get_billing_status()
        if not status:
            return {"is_enabled": False, "show_popup": False}

        mode = status["mode"]
        show_popup = mode in ("warning", "grace", "expired")

        return {
            "is_enabled": True,
            "show_popup": show_popup,
            "mode": mode,
            "seconds_left": status["seconds_left"],
            "notification_text": status["notification_text"],
            "banner_image": status["banner_image"],
            "end_date": status.get("end_date"),
            "grace_end_date": status.get("grace_end_date"),
        }

    except Exception:
        frappe.log_error(title="Billing App API Error", message=frappe.get_traceback())
        return {"is_enabled": False, "show_popup": False}
