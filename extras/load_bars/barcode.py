import sys
from pathlib import Path
from typing import cast

# Adjust .parents[1] to match how many levels deep this file is from the workspace root
WORKSPACE_ROOT: Path = Path(__file__).resolve().parents[1]
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

from extras.get_env import get_env_val  # noqa: E402

BARCODE_CHARS = " ▏▎▍▌▋▊▉█"

barcode_bar_width: int | None = None


def render_barcode_bar(
    read_bytes: int, total_bytes: int, width: int | None = None
) -> str:
    global barcode_bar_width
    if barcode_bar_width is None:
        barcode_bar_width = int(cast(str, get_env_val("BAR_WIDTH", 10)))

    if width is None:
        width = barcode_bar_width

    if total_bytes <= 0:
        return BARCODE_CHARS[-1] * width

    ratio = max(0.0, min(1.0, read_bytes / total_bytes))
    steps = len(BARCODE_CHARS) - 1
    exact = ratio * width * steps
    full_cells = int(exact // steps)
    remainder = int(exact % steps)

    if full_cells >= width:
        return BARCODE_CHARS[-1] * width

    current = BARCODE_CHARS[remainder] if full_cells < width else ""
    empty = " " * max(0, width - full_cells - 1)
    return (BARCODE_CHARS[-1] * full_cells) + current + empty
