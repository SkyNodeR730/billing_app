import frappe
from frappe.utils import add_to_date, get_datetime, now_datetime


# Whitelisted exact paths and prefixes that must never be redirected
BYPASS_EXACT = frozenset({
    "/login",
    "/logout",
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
    "/billing-page",
    "/billing_login",
    "/grace_period",
    "/api/",
)

# Only intercept requests going into Frappe Desk (/app) so public website routes stay untouched.
DESK_ONLY = True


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


def _is_privileged_user(user):
    """Return True for Administrator or users holding the System Manager role."""
    if user == "Administrator":
        return True
    return "System Manager" in frappe.get_roles(user)


def get_billing_settings_status(include_disabled=False):
    """Compute billing mode and remaining seconds from Billing App Settings safely."""
    try:
        if not _is_system_ready():
            return None

        doc = frappe.get_single("Billing App Settings")
        default_text = "Your subscription renewal is due."
        notification_text = doc.notification_text or default_text
        banner_image = doc.banner_image or None

        if not doc.is_enabled or not doc.billing_end_date:
            if not include_disabled:
                return None
            return {
                "is_enabled": bool(doc.is_enabled),
                "mode": "normal",
                "seconds_left": 0,
                "notification_text": notification_text,
                "banner_image": banner_image,
            }

        now = now_datetime()
        end_date = get_datetime(doc.billing_end_date)
        grace_days = int(doc.grace_period_days or 0)
        grace_end_date = add_to_date(end_date, days=grace_days)

        seconds_left = (end_date - now).total_seconds()
        grace_seconds_left = (grace_end_date - now).total_seconds()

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

        return {
            "is_enabled": True,
            "mode": mode,
            "seconds_left": int(max(0, seconds_left)),
            "notification_text": notification_text,
            "banner_image": banner_image,
        }
    except Exception:
        _safe_log_error("Billing App Status Error")
        return None


def validate_login_access(login_manager=None):
    """Block non-Administrator / non-System Manager users on login when expired."""
    try:
        if not _is_system_ready():
            return

        user = getattr(login_manager, "user", None) if login_manager else None
        if not user and getattr(frappe, "session", None):
            user = getattr(frappe.session, "user", None)

        if not user or user == "Guest" or _is_privileged_user(user):
            return

        status = get_billing_settings_status()
        if status and status["mode"] == "expired":
            frappe.throw(
                msg="Your subscription has expired. Please contact the administrator to restore access.",
                title="Account Suspended",
                exc=frappe.PermissionError,
            )
    except frappe.PermissionError:
        raise
    except Exception:
        _safe_log_error("Billing App Login Hook Error")


def enforce_subscription_redirect():
    """Redirect authenticated non-admin Desk users to /billing-page when expired."""
    try:
        if not _is_system_ready():
            return
        if not getattr(frappe, "request", None):
            return

        path = frappe.request.path or ""
        if _is_exempt_path(path):
            return

        if DESK_ONLY and not path.startswith("/app"):
            return

        user = getattr(frappe.session, "user", None) if getattr(frappe, "session", None) else None
        if not user or user == "Guest" or _is_privileged_user(user):
            return

        status = get_billing_settings_status()
        if not status:
            return

        if status["mode"] == "expired":
            frappe.local.response["type"] = "redirect"
            frappe.local.response["location"] = "/billing-page?status=expired"
    except Exception:
        _safe_log_error("Billing App Request Hook Error")


@frappe.whitelist(allow_guest=True)
def get_billing_state():
    """Guest-accessible endpoint called by billing_popup.bundle.js for banner state."""
    try:
        status = get_billing_settings_status()
        if not status:
            return {"is_enabled": False, "show_popup": False}

        mode = status["mode"]
        return {
            "is_enabled": True,
            "show_popup": mode in ("warning", "grace", "expired"),
            "mode": mode,
            "seconds_left": status["seconds_left"],
            "notification_text": status["notification_text"],
            "banner_image": status["banner_image"],
        }
    except Exception:
        _safe_log_error("Billing App API Error")
        return {"is_enabled": False, "show_popup": False}


# Backwards-compatible aliases for cached hook references during bench update
check_subscription_on_login = validate_login_access
intercept_web_request = enforce_subscription_redirect
