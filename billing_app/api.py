from datetime import date, datetime, time, timedelta
import json

import frappe
from frappe.utils import cint, get_datetime, getdate, now_datetime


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
PROTECTED_USERS = frozenset({"Administrator", "Guest"})

# Stored under its own tabSingles doctype so saving "Billing App Settings"
# (which runs DELETE FROM tabSingles WHERE doctype='Billing App Settings')
# NEVER wipes the list of disabled users.
LOCK_STATE_DOCTYPE = "Billing App Lock State"
LOCK_STATE_USERS_FIELD = "disabled_users"
LOCK_STATE_ACTIVE_FIELD = "lock_active"
LEGACY_DISABLED_USERS_KEY = "_billing_disabled_users"

EXEMPT_API_PATHS = frozenset({
    "/api/method/login",
    "/api/method/logout",
    "/api/method/billing_app.api.get_billing_state",
})

_DATE_FORMATS = (
    "%Y-%m-%d",
    "%d-%m-%Y",
    "%d-%m-%y",
    "%Y/%m/%d",
    "%d/%m/%Y",
    "%d/%m/%y",
)


def _table_exists(doctype_name):
    """Check table existence safely in Frappe v15 (table_exists prepends 'tab')."""
    clean = doctype_name[3:] if doctype_name.startswith("tab") else doctype_name
    try:
        if frappe.db.table_exists(clean):
            return True
    except Exception:
        pass
    try:
        return bool(frappe.db.sql("SHOW TABLES LIKE %s", (f"tab{clean}",)))
    except Exception:
        return False


def _is_db_ready(require_user_table=False):
    """Return False during install/migrate/patch or before core tables exist."""
    if (
        getattr(frappe.flags, "in_install", False)
        or getattr(frappe.flags, "in_migrate", False)
        or getattr(frappe.flags, "in_patch", False)
    ):
        return False
    if not getattr(frappe, "db", None):
        return False
    if not _table_exists("Singles"):
        return False
    if require_user_table and not _table_exists("User"):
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
    frappe.local.response["message"] = LOCKED_MESSAGE
    err = frappe.AuthenticationError(LOCKED_MESSAGE)
    err.http_status_code = 403
    raise err


def _get_lock_single(doctype, field):
    rows = frappe.db.sql(
        "SELECT value FROM `tabSingles` WHERE doctype=%s AND field=%s LIMIT 1",
        (doctype, field),
    )
    return rows[0][0] if rows else None


def _set_lock_single(doctype, field, value):
    frappe.db.sql(
        "DELETE FROM `tabSingles` WHERE doctype=%s AND field=%s",
        (doctype, field),
    )
    if value is not None and value != "":
        frappe.db.sql(
            "INSERT INTO `tabSingles` (doctype, field, value) VALUES (%s, %s, %s)",
            (doctype, field, value),
        )


def _get_stored_disabled_users():
    """Return list of users previously disabled by billing_app (reads protected lock state + legacy key)."""
    users = set()
    for doctype, field in (
        (LOCK_STATE_DOCTYPE, LOCK_STATE_USERS_FIELD),
        ("Billing App Settings", LEGACY_DISABLED_USERS_KEY),
    ):
        raw = _get_lock_single(doctype, field)
        if not raw:
            continue
        try:
            data = json.loads(raw)
            if isinstance(data, list):
                for u in data:
                    cleaned = str(u).strip()
                    if cleaned and cleaned not in PROTECTED_USERS:
                        users.add(cleaned)
        except Exception:
            pass
    return sorted(users)


def _save_stored_disabled_users(users, lock_active=None):
    """Persist disabled users under Billing App Lock State (never wiped by Billing App Settings save)."""
    cleaned = sorted({str(u).strip() for u in users if u and str(u).strip() not in PROTECTED_USERS})
    _set_lock_single(LOCK_STATE_DOCTYPE, LOCK_STATE_USERS_FIELD, json.dumps(cleaned) if cleaned else None)
    # Clean up any legacy key so it never goes stale
    _set_lock_single("Billing App Settings", LEGACY_DISABLED_USERS_KEY, None)
    if lock_active is not None:
        _set_lock_single(LOCK_STATE_DOCTYPE, LOCK_STATE_ACTIVE_FIELD, "1" if lock_active else None)


def _is_lock_active():
    return _get_lock_single(LOCK_STATE_DOCTYPE, LOCK_STATE_ACTIVE_FIELD) == "1"


def _clear_user_cache(user):
    try:
        frappe.clear_document_cache("User", user)
    except Exception:
        pass
    try:
        frappe.clear_cache(user=user)
    except Exception:
        pass


def _clear_user_sessions(users):
    """Immediately terminate active sessions and clear user caches."""
    for user in users:
        try:
            from frappe.sessions import clear_sessions

            clear_sessions(user=user, keep_current=False, force=True)
        except Exception:
            try:
                frappe.db.sql("DELETE FROM `tabSessions` WHERE user=%s", (user,))
            except Exception:
                pass
        _clear_user_cache(user)


def _read_settings_fields(doc=None):
    """Read active Billing App Settings fields cleanly across legacy and migrated schemas."""
    singles = frappe.db.get_singles_dict("Billing App Settings") or {}

    meta = None
    try:
        meta = frappe.get_meta("Billing App Settings")
    except Exception:
        meta = None

    has_legacy_fields = bool(meta and meta.has_field("billing_end_date"))
    has_new_fields = bool(meta and meta.has_field("end_date"))

    def _get(field):
        if doc is not None:
            return doc.get(field)
        return singles.get(field)

    if has_legacy_fields or not has_new_fields:
        raw_enabled = _get("is_enabled")
        is_disabled = raw_enabled in (0, "0", False, "false", "False")
        raw_start = _get("billing_start_date")
        raw_end = _get("billing_end_date")
        if raw_end not in (None, ""):
            # Do NOT fall back to stale migrated grace_days when billing_end_date is active;
            # missing/blank grace_period_days means 0.
            raw_grace = _get("grace_period_days")
        else:
            raw_start = raw_start or _get("start_date")
            raw_end = _get("end_date")
            raw_grace = _get("grace_days")
            if raw_grace in (None, ""):
                raw_grace = _get("grace_period_days")
    else:
        is_disabled = False
        raw_start = _get("start_date")
        raw_end = _get("end_date")
        if raw_end not in (None, ""):
            # Do NOT fall back to stale legacy grace_period_days when end_date is active;
            # missing/blank grace_days means 0.
            raw_grace = _get("grace_days")
        else:
            raw_start = raw_start or _get("billing_start_date")
            raw_end = _get("billing_end_date")
            raw_grace = _get("grace_period_days")
            if raw_grace in (None, ""):
                raw_grace = _get("grace_days")

    notification_text = str(
        _get("notification_text")
        or _get("popup_message")
        or ""
    ).strip() or "Your subscription renewal is due."
    banner_image = str(
        _get("banner_image")
        or _get("logo")
        or ""
    ).strip() or None

    return {
        "is_disabled": is_disabled,
        "raw_start": raw_start,
        "raw_end": raw_end,
        "raw_grace": raw_grace,
        "notification_text": notification_text,
        "banner_image": banner_image,
    }


def _evaluate_billing_window(settings):
    """Compute billing mode from settings dict against current server datetime."""
    if settings["is_disabled"]:
        return None

    now = now_datetime()
    if getattr(now, "tzinfo", None) is not None:
        now = now.replace(tzinfo=None)
    now = now.replace(microsecond=0)

    start_obj = _parse_date(settings["raw_start"])
    end_obj = _parse_date(settings["raw_end"])
    grace_days = max(0, int(cint(settings["raw_grace"] or 0)))

    # If start_date is set in the future, the new cycle has not started yet (not expired)
    if start_obj and start_obj > now.date():
        return {
            "mode": "normal",
            "seconds_left": 0,
            "notification_text": settings["notification_text"],
            "banner_image": settings["banner_image"],
            "start_date": start_obj.isoformat(),
            "end_date": end_obj.isoformat() if end_obj else None,
            "grace_days": grace_days,
            "grace_end_date": (end_obj + timedelta(days=grace_days)).isoformat() if end_obj else None,
        }

    if not end_obj:
        return None

    # Use midnight boundary (matches Frappe get_datetime(Date) from the working app):
    # - When grace_days == 0 and today >= end_date: immediately expired & users disabled.
    # - When grace_days > 0: grace period runs for grace_days after end_date 00:00:00.
    end_dt = datetime.combine(end_obj, time.min)
    grace_end_dt = end_dt + timedelta(days=grace_days)

    seconds_left = (end_dt - now).total_seconds()
    grace_seconds_left = (grace_end_dt - now).total_seconds()

    if seconds_left > 3 * 86400:
        mode = "normal"
    elif seconds_left > 0:
        mode = "warning"
    elif grace_days > 0 and grace_seconds_left > 0:
        mode = "grace"
        seconds_left = grace_seconds_left
    else:
        mode = "expired"
        seconds_left = 0

    return {
        "mode": mode,
        "seconds_left": int(max(0, seconds_left)),
        "notification_text": settings["notification_text"],
        "banner_image": settings["banner_image"],
        "start_date": start_obj.isoformat() if start_obj else None,
        "end_date": end_obj.isoformat(),
        "grace_days": grace_days,
        "grace_end_date": (end_obj + timedelta(days=grace_days)).isoformat(),
    }


def _get_billing_status(doc=None):
    """
    Internal helper — returns a dict with mode and seconds_left.
    Modes: 'normal' | 'warning' | 'grace' | 'expired'
    Returns None if billing tracking is explicitly disabled or not configured.
    """
    try:
        if not _is_db_ready():
            return None
        settings = _read_settings_fields(doc=doc)
        return _evaluate_billing_window(settings)
    except Exception:
        frappe.log_error(title="Billing App Status Error", message=frappe.get_traceback())
        return None


# ── Automatic User Disable / Re-Enable Sync ───────────────────────────────────

def sync_users_billing_lock(commit=True, doc=None, recover_from_renewal=False):
    """
    Idempotently sync user enabled status with live billing state:
    - When grace period has ended (mode == 'expired', including when grace_days == 0):
      Disable ALL enabled users EXCEPT Administrator and Guest, record them in
      tabSingles under 'Billing App Lock State', and terminate their active sessions.
    - When start/end dates are set for the future, grace period is extended, or
      billing is disabled (mode != 'expired'):
      Re-enable all users previously disabled by billing_app (leaving already-disabled
      users untouched) and clear 'Billing App Lock State'.
    """
    try:
        if getattr(frappe.flags, "read_only", False) or not _is_db_ready(require_user_table=True):
            return {"action": "skipped", "mode": None, "count": 0}

        status = _get_billing_status(doc=doc)
        mode = status["mode"] if status else "disabled"

        if mode == "expired":
            rows = frappe.db.sql(
                "SELECT name FROM `tabUser` WHERE enabled = 1 AND name NOT IN ('Administrator', 'Guest')"
            )
            to_disable = [r[0] for r in rows if r and r[0] and r[0] not in PROTECTED_USERS]
            existing = _get_stored_disabled_users()
            if not to_disable:
                if existing and not _is_lock_active():
                    _save_stored_disabled_users(existing, lock_active=True)
                    if commit:
                        frappe.db.commit()
                return {"action": "noop", "mode": mode, "count": 0}

            merged = sorted(set(existing) | set(to_disable))
            _save_stored_disabled_users(merged, lock_active=True)

            for user in to_disable:
                frappe.db.sql("UPDATE `tabUser` SET enabled = 0 WHERE name = %s", (user,))

            _clear_user_sessions(to_disable)

            if commit:
                frappe.db.commit()

            return {"action": "disabled", "mode": mode, "count": len(to_disable)}

        # Not expired (future start/end date, extended grace period, or billing disabled)
        stored = _get_stored_disabled_users()
        lock_active = _is_lock_active()

        # One-time recovery if a site expired on an older version whose _billing_disabled_users
        # row was wiped by Billing App Settings save before Billing App Lock State existed.
        if not stored and recover_from_renewal:
            rows = frappe.db.sql(
                "SELECT name FROM `tabUser` WHERE enabled = 0 AND name NOT IN ('Administrator', 'Guest')"
            )
            stored = [r[0] for r in rows if r and r[0] and r[0] not in PROTECTED_USERS]

        if not stored and not lock_active:
            return {"action": "noop", "mode": mode, "count": 0}

        re_enabled = []
        for user in stored:
            if user in PROTECTED_USERS:
                continue
            exists = frappe.db.sql(
                "SELECT name FROM `tabUser` WHERE name = %s AND enabled = 0 LIMIT 1",
                (user,),
            )
            if exists:
                frappe.db.sql("UPDATE `tabUser` SET enabled = 1 WHERE name = %s", (user,))
                re_enabled.append(user)
                _clear_user_cache(user)

        _save_stored_disabled_users([], lock_active=False)

        if commit:
            frappe.db.commit()

        return {"action": "enabled", "mode": mode, "count": len(re_enabled)}
    except Exception:
        frappe.log_error(title="Billing App User Sync Error", message=frappe.get_traceback())
        return {"action": "error", "mode": None, "count": 0}


def restore_disabled_users():
    """Admin utility to re-enable non-Administrator disabled users when subscription is not expired."""
    if not _is_db_ready(require_user_table=True):
        return {"action": "skipped", "count": 0}
    status = _get_billing_status()
    if status and status["mode"] == "expired":
        return {"action": "blocked_expired", "mode": "expired", "count": 0}
    return sync_users_billing_lock(commit=True, recover_from_renewal=True)


def on_billing_settings_update(doc=None, method=None):
    """Fired when Administrator saves Billing App Settings (date renewal / grace extension)."""
    try:
        frappe.clear_document_cache("Billing App Settings", "Billing App Settings")
    except Exception:
        pass

    recover = False
    try:
        prev_doc = doc.get_doc_before_save() if doc and hasattr(doc, "get_doc_before_save") else None
        if prev_doc:
            prev_status = _get_billing_status(doc=prev_doc)
            if prev_status and prev_status["mode"] == "expired":
                recover = True
    except Exception:
        pass

    sync_users_billing_lock(commit=False, doc=doc, recover_from_renewal=recover)


# ── on_login hook ─────────────────────────────────────────────────────────────

def check_subscription_on_login(login_manager=None):
    """
    Fired after a successful credential check.
    Blocks ALL non-Administrator users (including System Managers) when fully expired.
    """
    if not _is_db_ready():
        return

    user = getattr(login_manager, "user", None) if login_manager else None
    if not user:
        user = getattr(frappe.session, "user", None) if getattr(frappe, "session", None) else None
    if not user or user == "Guest" or user == "Administrator":
        return

    status = _get_billing_status()
    if status and status["mode"] == "expired":
        sync_users_billing_lock(commit=True)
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
    1. Rejects non-Administrator POST /api/method/login with HTTP 403 when expired
       and ensures non-Administrator users are disabled.
    2. Redirects authenticated non-Administrator users to /billing-page when expired.
    3. Rejects non-exempt API calls from authenticated non-Administrator users when expired.
    """
    if not _is_db_ready():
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
            status = _get_billing_status()
            if status and status["mode"] == "expired":
                sync_users_billing_lock(commit=True)
                if usr and not _is_administrator(usr):
                    _raise_locked_error()
            else:
                # Re-enable users immediately if dates were renewed / grace extended
                sync_users_billing_lock(commit=True)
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
            sync_users_billing_lock(commit=True)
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
        sync_users_billing_lock(commit=True)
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
        sync_users_billing_lock(commit=True)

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
            "start_date": status.get("start_date"),
            "end_date": status.get("end_date"),
            "grace_days": status.get("grace_days"),
            "grace_end_date": status.get("grace_end_date"),
        }

    except Exception:
        frappe.log_error(title="Billing App API Error", message=frappe.get_traceback())
        return {"is_enabled": False, "show_popup": False}
