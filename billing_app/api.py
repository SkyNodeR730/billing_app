import frappe
from frappe.utils import now_datetime, get_datetime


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


def _raise_locked_error():
    """Reject non-Administrator login attempts with HTTP 403 and no session."""
    frappe.local.response["http_status_code"] = 403
    frappe.local.response["billing_locked"] = True
    frappe.local.response["redirect_url"] = "/billing-page?status=expired"
    err = frappe.AuthenticationError(LOCKED_MESSAGE)
    err.http_status_code = 403
    raise err


def _get_billing_status():
    """
    Internal helper — returns a dict with mode and seconds_left.
    Modes: 'normal' | 'warning' | 'grace' | 'expired'
    Returns None if billing tracking is disabled or not configured.
    """
    try:
        if getattr(frappe.flags, "in_install", False) or getattr(frappe.flags, "in_migrate", False):
            return None
        if not getattr(frappe, "db", None) or not frappe.db.table_exists("tabSingles"):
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
        }

    except Exception:
        frappe.log_error(title="Billing App API Error", message=frappe.get_traceback())
        return {"is_enabled": False, "show_popup": False}
