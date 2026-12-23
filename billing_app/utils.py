from datetime import date, datetime, time, timedelta

import frappe
from frappe.utils import cint, get_datetime, getdate, now_datetime

WARNING_DAYS = 2
REDIRECT_URL = "/billing-page"
DEFAULT_LOGO_URL = "/assets/billing_app/images/billing_logo.png"
DEFAULT_WARNING_TITLE = "Subscription Expiring Soon"
DEFAULT_WARNING_MESSAGE = "Subscription notice: please review your billing status."
DEFAULT_MESSAGE = "Subscription notice: please review your billing status."
LOCKED_MESSAGE = "Subscription expired. Only Administrator can log in."

_DATE_FORMATS = (
    "%Y-%m-%d",
    "%d-%m-%Y",
    "%d-%m-%y",
    "%Y/%m/%d",
    "%d/%m/%Y",
    "%d/%m/%y",
)


def parse_date(value):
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

    # ISO / space-separated datetime strings such as "2026-11-30T12:00:00+05:00"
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


_parse_date = parse_date


def _to_naive_dt(value):
    """Normalize datetime/date/string into a naive whole-second datetime in the site timezone."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, date):
        dt = datetime.combine(value, time.min)
    else:
        parsed_day = parse_date(value)
        cleaned = str(value).strip()
        if parsed_day and len(cleaned) <= 10:
            dt = datetime.combine(parsed_day, time.min)
        else:
            try:
                normalized = f"{cleaned[:-1]}+00:00" if cleaned.endswith("Z") else cleaned
                dt = get_datetime(normalized)
            except Exception:
                dt = datetime.combine(parsed_day, time.min) if parsed_day else None
    if dt is not None and getattr(dt, "tzinfo", None) is not None:
        dt = dt.replace(tzinfo=None)
    return dt.replace(microsecond=0) if dt is not None else None


def _start_of_day(day_obj):
    """Return 00:00:00 naive datetime for day_obj."""
    return datetime.combine(day_obj, time.min)


def _end_of_day(day_obj):
    """Return 23:59:59 naive datetime for day_obj so the final day is inclusive."""
    return datetime.combine(day_obj, time(23, 59, 59))


def _to_site_iso(dt_value):
    """Format naive site-timezone datetime as ISO-8601 with site timezone offset."""
    if dt_value is None:
        return None
    dt = _to_naive_dt(dt_value)
    try:
        tz_name = frappe.utils.get_system_timezone() if hasattr(frappe.utils, "get_system_timezone") else None
        if tz_name:
            from zoneinfo import ZoneInfo

            return dt.replace(tzinfo=ZoneInfo(tz_name)).isoformat(timespec="seconds")
    except Exception:
        pass
    return dt.isoformat(timespec="seconds")


def compute_cycle_state(start_date=None, end_date=None, grace_days=0, now_dt=None):
    """Evaluate 100% date-driven cycle state and inclusive grace boundaries from server time."""
    now = _to_naive_dt(now_dt) if now_dt is not None else _to_naive_dt(now_datetime())
    server_now_iso = _to_site_iso(now)
    grace_days_int = max(0, cint(grace_days or 0))
    start_obj = _parse_date(start_date)
    end_obj = _parse_date(end_date)
    start_str = start_obj.isoformat() if start_obj else None

    if not end_obj:
        return {
            "state": "active",
            "is_expired": False,
            "block_non_admin_login": False,
            "show_popup": False,
            "show_countdown": False,
            "allow_dismiss": True,
            "grace_remaining_seconds": 0,
            "remaining_seconds": 0,
            "start_date": start_str,
            "end_date": None,
            "warning_start_date": None,
            "grace_start_date": None,
            "grace_end_date": None,
            "grace_days": grace_days_int,
            "cycle_key": f"{start_str or ''}:",
            "server_time": str(now),
            "server_now_iso": server_now_iso,
            "grace_start_iso": None,
            "grace_end_iso": None,
        }

    warning_start_obj = end_obj - timedelta(days=WARNING_DAYS)
    grace_start_obj = end_obj + timedelta(days=1)
    grace_end_obj = end_obj + timedelta(days=grace_days_int)

    warning_start = _start_of_day(warning_start_obj)
    end_eod = _end_of_day(end_obj)
    grace_start = _start_of_day(grace_start_obj)
    grace_end = _end_of_day(grace_end_obj)

    end_str = end_obj.isoformat()
    cycle_key = f"{start_str or ''}:{end_str}"
    grace_start_iso = _to_site_iso(grace_start)
    grace_end_iso = _to_site_iso(grace_end)

    if now < warning_start:
        state = "active"
        grace_remaining_seconds = 0
        remaining_seconds = 0
        show_popup = False
        show_countdown = False
        allow_dismiss = True
        block_non_admin_login = False
    elif now <= end_eod:
        state = "warning"
        grace_remaining_seconds = 0
        remaining_seconds = 0
        show_popup = True
        show_countdown = False
        allow_dismiss = True
        block_non_admin_login = False
    elif now <= grace_end:
        state = "grace"
        grace_remaining_seconds = max(0, int((grace_end - now).total_seconds()))
        remaining_seconds = grace_remaining_seconds
        show_popup = True
        show_countdown = True
        allow_dismiss = True
        block_non_admin_login = False
    else:
        state = "expired"
        grace_remaining_seconds = 0
        remaining_seconds = 0
        show_popup = True
        show_countdown = True
        allow_dismiss = False
        block_non_admin_login = True

    return {
        "state": state,
        "is_expired": state == "expired",
        "block_non_admin_login": block_non_admin_login,
        "show_popup": show_popup,
        "show_countdown": show_countdown,
        "allow_dismiss": allow_dismiss,
        "grace_remaining_seconds": grace_remaining_seconds,
        "remaining_seconds": remaining_seconds,
        "start_date": start_str,
        "end_date": end_str,
        "warning_start_date": warning_start_obj.isoformat(),
        "grace_start_date": grace_start_obj.isoformat(),
        "grace_end_date": grace_end_obj.isoformat(),
        "grace_days": grace_days_int,
        "cycle_key": cycle_key,
        "server_time": str(now),
        "server_now_iso": server_now_iso,
        "grace_start_iso": grace_start_iso,
        "grace_end_iso": grace_end_iso,
    }
