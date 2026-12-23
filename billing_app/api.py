import frappe
from frappe.utils import get_datetime, now_datetime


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
# This ensures the public website is NEVER touched.
DESK_ONLY = True


def _safe_log_error(title):
    """Log error only when Error Log table is available and setup/migrate is not active."""
    try:
        if getattr(frappe.flags, "in_install", False) or getattr(frappe.flags, "in_migrate", False):
            return
        if getattr(frappe, "db", None) and frappe.db.table_exists("Error Log"):
            frappe.log_error(title=title, message=frappe.get_traceback())
    except Exception:
        pass


def _is_system_ready():
    """Return True only when database and Billing App Settings DocType are synced."""
    if getattr(frappe.flags, "in_install", False) or getattr(frappe.flags, "in_migrate", False):
        return False
    if not getattr(frappe, "db", None):
        return False
    if not frappe.db.table_exists("tabSingles") or not frappe.db.table_exists("tabDocType"):
        return False
    if not frappe.db.exists("DocType", "Billing App Settings"):
        return False
    return True


def _get_billing_status():
    """
    Internal helper — returns a dict with mode and seconds_left.
    Modes: 'normal' | 'warning' | 'grace' | 'expired'
    Returns None if billing tracking is disabled or not configured.
    """
    try:
        if not _is_system_ready():
            return None

        doc = frappe.get_single("Billing App Settings")
        if not doc.is_enabled or not doc.billing_end_date:
            return None

        now = now_datetime()
        end_date = get_datetime(doc.billing_end_date)
        grace_days = doc.grace_period_days or 0
        grace_end_date = frappe.utils.add_to_date(end_date, days=grace_days)

        seconds_left = (end_date - now).total_seconds()
        grace_seconds_left = (grace_end_date - now).total_seconds()

        if seconds_left > 3 * 86400:
            mode = "normal"
        elif seconds_left > 0:
            mode = "warning"
            seconds_left = seconds_left
        elif grace_seconds_left > 0:
            mode = "grace"
            seconds_left = grace_seconds_left
        else:
            mode = "expired"
            seconds_left = 0

        return {
            "mode": mode,
            "seconds_left": int(max(0, seconds_left)),
            "notification_text": doc.notification_text or "Your subscription renewal is due.",
            "banner_image": doc.banner_image or None,
        }
    except Exception:
        _safe_log_error("Billing App Status Error")
        return None


# ── on_login hook ─────────────────────────────────────────────────────────────

def check_subscription_on_login(login_manager=None):
    """
    Fired after a successful credential check.
    Blocks non-Administrator / non-System Manager users when fully expired.
    """
    if getattr(frappe.flags, "in_install", False) or getattr(frappe.flags, "in_migrate", False):
        return
    if not _is_system_ready():
        return

    user = getattr(login_manager, "user", None) if login_manager else None
    if not user and getattr(frappe, "session", None):
        user = getattr(frappe.session, "user", None)
    if not user or user == "Administrator" or "System Manager" in frappe.get_roles(user):
        return

    status = _get_billing_status()
    if status and status["mode"] == "expired":
        frappe.throw(
            msg="Your subscription has expired. Please contact the administrator to restore access.",
            title="Account Suspended",
            exc=frappe.PermissionError,
        )


# ── before_request hook ───────────────────────────────────────────────────────

def intercept_web_request():
    """
    Fired before every web request.
    Redirects authenticated non-admin users to /billing-page when expired.
    ONLY intercepts /app (desk) routes — never touches the public website.
    """
    if getattr(frappe.flags, "in_install", False) or getattr(frappe.flags, "in_migrate", False):
        return
    if not getattr(frappe, "request", None) or not _is_system_ready():
        return

    path = frappe.request.path or ""

    # Skip whitelisted paths to avoid redirect loops
    if any(path.startswith(p) for p in BYPASS_PATHS):
        return

    # When DESK_ONLY=True, only intercept Frappe desk (/app) routes.
    if DESK_ONLY and not path.startswith("/app"):
        return

    # Only enforce for authenticated sessions; leave guests alone
    user = getattr(frappe.session, "user", None) if frappe.session else None
    if not user or user == "Guest":
        return

    # Administrators and System Managers always have full access
    if user == "Administrator" or "System Manager" in frappe.get_roles(user):
        return

    status = _get_billing_status()
    if not status:
        return

    if status["mode"] == "expired":
        frappe.local.response["type"] = "redirect"
        frappe.local.response["location"] = "/billing-page?status=expired"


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
        }

    except Exception:
        _safe_log_error("Billing App API Error")
        return {"is_enabled": False, "show_popup": False}


# Backwards-compatible aliases if any cached site references remain before migrate/restart
validate_login_access = check_subscription_on_login
enforce_subscription_redirect = intercept_web_request


def inject_billing_website_context(context):
    """No-op hook compatibility wrapper if referenced by cached hooks."""
    return None
