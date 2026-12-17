from decimal import ROUND_DOWN, Decimal


def format_percentage(part: int, whole: int) -> str:
    """Format (part / whole) as a right-aligned percentage truncated to 2 decimals."""
    if whole == 0:
        return f"{'0.00%':>7}"

    pct = (Decimal(part) / Decimal(whole)) * Decimal(100)
    truncated = pct.quantize(Decimal("0.01"), rounding=ROUND_DOWN)
    return f"{f'{truncated:.2f}%':>7}"
