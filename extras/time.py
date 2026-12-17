import time
from datetime import datetime, timezone


def _format_ns_timestamp(dt: datetime, ns_epoch: int) -> str:
    """Format a datetime with exact sub-second nanoseconds from time.time_ns()."""
    nanoseconds = ns_epoch % 1_000_000_000
    return f"{dt:%Y-%m-%d %H:%M:%S}:{nanoseconds:09d}"


def get_local_datetime_ns() -> str:
    """Return the computer's current local date and time as YYYY-MM-DD HH:MM:SS:ns."""
    ns_epoch = time.time_ns()
    local_dt = datetime.fromtimestamp(ns_epoch // 1_000_000_000).astimezone()
    return _format_ns_timestamp(local_dt, ns_epoch)


def get_utc_datetime_ns() -> str:
    """Return the current global (UTC) date and time as YYYY-MM-DD HH:MM:SS:ns."""
    ns_epoch = time.time_ns()
    utc_dt = datetime.fromtimestamp(ns_epoch // 1_000_000_000, tz=timezone.utc)
    return _format_ns_timestamp(utc_dt, ns_epoch)
