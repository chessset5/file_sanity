MAX_DURATION_SECONDS = (99 * 3600) + (59 * 60) + 59


def format_duration(seconds: float) -> str:
    """Format non-negative seconds as [hh:mm:ss], capped at [99:59:59]."""
    clamped = max(0, min(MAX_DURATION_SECONDS, int(seconds)))
    hours, rem = divmod(clamped, 3600)
    minutes, secs = divmod(rem, 60)
    return f"[{hours:02d}:{minutes:02d}:{secs:02d}]"

