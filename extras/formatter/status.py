def format_status(status: str, width: int) -> str:
    if len(status) > width:
        return status
    return status.ljust(width)
