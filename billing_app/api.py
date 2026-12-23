import frappe
from frappe.utils import add_to_date, get_datetime, getdate, now_datetime

WARNING_DAYS = 3
REDIRECT_URL = "/billing-page"

# Whitelisted exact paths and prefixes that must never be redirected or blocked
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
    """Return True if the request path must bypass subscription redirects."""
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


def has_billing_settings_permission(doc=None, ptype="read", user=None):
    """Allow only Administrator to view or modify Billing App Settings."""
    target_user = user or (getattr(frappe.session, "user", None) if getattr(frappe, "session", None) else None)
    return target_user == "Administrator"


def get_billing_settings_status(include_disabled=False):
    """Compute billing state and remaining seconds from Billing App Settings safely."""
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
            return None

        doc = frappe.get_single("Billing App Settings")
        default_text = "Your subscription renewal is due."
        notification_text = doc.notification_text or default_text
        banner_image = doc.banner_image or None
        raw_show_admin = doc.get("show_popup_to_admin")
        show_popup_to_admin = True if raw_show_admin is None else bool(int(raw_show_admin))

        if not doc.is_enabled or not doc.billing_end_date:
            if not include_disabled:
                return None
            return {
                "is_enabled": bool(doc.is_enabled),
                "state": "active",
                "remaining_seconds": 0,
                "end_date": str(getdate(doc.billing_end_date)) if doc.billing_end_date else None,
                "grace_end_date": None,
                "notification_text": notification_text,
                "banner_image": banner_image,
                "show_popup_to_admin": show_popup_to_admin,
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
            "remaining_seconds": int(max(0, remaining_seconds)),
            "end_date": str(end_date_obj),
            "grace_end_date": str(getdate(grace_end_dt)),
            "notification_text": notification_text,
            "banner_image": banner_image,
            "show_popup_to_admin": show_popup_to_admin,
        }
    except Exception:
        _safe_log_error("Billing App Status Error")
        return None


def validate_login_access(login_manager=None):
    """Block all non-Administrator logins when the grace period has expired."""
    try:
        if getattr(frappe.flags, "in_install", False) or getattr(frappe.flags, "in_migrate", False):
            return
        if not _is_system_ready():
            return

        user = _current_user(login_manager)
        if not user or user == "Administrator":
            return

        status = get_billing_settings_status()
        if status and status["state"] == "expired":
            lm = getattr(frappe.local, "login_manager", None) or login_manager
            if lm and hasattr(lm, "logout"):
                try:
                    lm.logout(user=user)
                except Exception:
                    pass
            raise frappe.AuthenticationError("Subscription expired. Only Administrator can log in.")
    except frappe.AuthenticationError:
        raise
    except Exception:
        _safe_log_error("Billing App Login Hook Error")


def enforce_subscription_redirect():
    """Redirect non-Administrator sessions to /billing-page and reject API calls when expired."""
    try:
        if getattr(frappe.flags, "in_install", False) or getattr(frappe.flags, "in_migrate", False):
            return
        if not getattr(frappe, "request", None):
            return
        if not _is_system_ready():
            return

        user = getattr(frappe.session, "user", None) if getattr(frappe, "session", None) else None
        if not user or user in ("Administrator", "Guest"):
            return

        path = frappe.request.path or ""
        if _is_exempt_path(path):
            return

        status = get_billing_settings_status()
        if not status or status["state"] != "expired":
            return

        if _is_api_request(path):
            frappe.throw(
                "Subscription expired. Only Administrator can access this site.",
                exc=frappe.PermissionError,
            )

        frappe.flags.redirect_location = REDIRECT_URL
        frappe.local.response["type"] = "redirect"
        frappe.local.response["location"] = REDIRECT_URL
        raise frappe.Redirect
    except (frappe.Redirect, frappe.PermissionError):
        raise
    except Exception:
        _safe_log_error("Billing App Request Hook Error")


@frappe.whitelist(allow_guest=True)
def get_billing_state():
    """Guest-accessible endpoint returning non-sensitive subscription state and countdown."""
    user = getattr(frappe.session, "user", None) if getattr(frappe, "session", None) else None
    is_admin = user == "Administrator"
    is_guest = not user or user == "Guest"

    default_payload = {
        "is_enabled": False,
        "show_popup": False,
        "state": "active",
        "mode": "normal",
        "is_admin": is_admin,
        "is_guest": is_guest,
        "remaining_seconds": 0,
        "seconds_left": 0,
        "end_date": None,
        "grace_end_date": None,
        "notification_text": "",
        "banner_image": None,
        "redirect_url": REDIRECT_URL,
        "show_popup_to_admin": True,
    }

    try:
        status = get_billing_settings_status()
        if not status:
            return default_payload

        state = status["state"]
        remaining_seconds = status["remaining_seconds"]
        return {
            "is_enabled": True,
            "show_popup": state in ("warning", "grace", "expired"),
            "state": state,
            "mode": state,
            "is_admin": is_admin,
            "is_guest": is_guest,
            "remaining_seconds": remaining_seconds,
            "seconds_left": remaining_seconds,
            "end_date": status["end_date"],
            "grace_end_date": status["grace_end_date"],
            "notification_text": status["notification_text"],
            "banner_image": status["banner_image"],
            "redirect_url": REDIRECT_URL,
            "show_popup_to_admin": status["show_popup_to_admin"],
        }
    except Exception:
        _safe_log_error("Billing App API Error")
        return default_payload


# Backwards-compatible aliases for cached hook references during bench update
check_subscription_on_login = validate_login_access
intercept_web_request = enforce_subscription_redirect
