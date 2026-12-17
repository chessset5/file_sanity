def format_size(size_bytes: float, binary: bool = False, precision: int = 2) -> str:
    if size_bytes == 0:
        return "0 B"

    sign = "-" if size_bytes < 0 else ""
    size = abs(float(size_bytes))

    base = 1024 if binary else 1000
    units = (
        ["B", "KiB", "MiB", "GiB", "TiB", "PiB", "EiB"]
        if binary
        else ["B", "KB", "MB", "GB", "TB", "PB", "EB"]
    )

    for unit in units[:-1]:
        if size < base:
            break
        size /= base
    else:
        unit = units[-1]

    if unit == "B":
        return f"{sign}{int(size)} B"
    return f"{sign}{size:.{precision}f} {unit}"
