import sys
from pathlib import Path
from typing import cast

# Adjust .parents[1] to match how many levels deep this file is from the workspace root
WORKSPACE_ROOT: Path = Path(__file__).resolve().parents[1]
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

from extras.get_env import get_env_val  # noqa: E402

BRAILLE_RAMP = "⠀⡀⡄⡆⡇⣇⣧⣷⣿"
DROP_RIPPLE: tuple[tuple[str, ...], ...] = (
    ("\u2800", "\u2800", "\u2800", "\u2806", "\u2800", "\u2800", "\u2800"),
    ("\u2800", "\u2800", "\u2806", "\u2836", "\u2806", "\u2800", "\u2800"),
    ("\u2800", "\u2806", "\u2836", "\u28ff", "\u2836", "\u2806", "\u2800"),
    ("\u2806", "\u2836", "\u28ff", "\u2836", "\u28ff", "\u2836", "\u2806"),
    ("\u2836", "\u28ff", "\u2836", "\u2806", "\u2836", "\u28ff", "\u2836"),
    ("\u28ff", "\u2836", "\u2806", "\u2800", "\u2806", "\u2836", "\u28ff"),
    ("\u2836", "\u2806", "\u2800", "\u2800", "\u2800", "\u2806", "\u2836"),
    ("\u2806", "\u2800", "\u2800", "\u2800", "\u2800", "\u2800", "\u2806"),
    ("\u2800", "\u2800", "\u2800", "\u2800", "\u2800", "\u2800", "\u2800"),
)

braille_bar_width: int | None = None


def render_braille_row(
    step: int, frames: tuple[tuple[str, ...], ...] = DROP_RIPPLE
) -> str:
    """Return a multi-cell Braille ripple string for the given step."""
    return "".join(frames[step % len(frames)])


def render_braille_bar(
    read_bytes: int, total_bytes: int, width: int | None = None
) -> str:
    global braille_bar_width
    if braille_bar_width is None:
        braille_bar_width = int(cast(str, get_env_val("BAR_WIDTH", 10)))

    if width is None:
        width = braille_bar_width

    if total_bytes <= 0:
        return BRAILLE_RAMP[-1] * width

    ratio = max(0.0, min(1.0, read_bytes / total_bytes))
    exact = ratio * width * (len(BRAILLE_RAMP) - 1)
    full_cells = int(exact // (len(BRAILLE_RAMP) - 1))
    remainder = int(exact % (len(BRAILLE_RAMP) - 1))

    if full_cells >= width:
        return BRAILLE_RAMP[-1] * width

    current = BRAILLE_RAMP[remainder]
    empty = BRAILLE_RAMP[0] * max(0, width - full_cells - 1)
    return (BRAILLE_RAMP[-1] * full_cells) + current + empty
