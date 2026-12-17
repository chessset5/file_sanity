import sys
from pathlib import Path
from typing import cast

# Adjust .parents[1] to match how many levels deep this file is from the workspace root
WORKSPACE_ROOT: Path = Path(__file__).resolve().parents[1]
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

from extras.get_env import get_env_val  # noqa: E402

equal_bar_width: int | None = None


def render_bar(read_bytes: int, total_bytes: int) -> str:
    global equal_bar_width
    if equal_bar_width is None:
        equal_bar_width = int(cast(str, get_env_val("BAR_WIDTH", 10)))

    if total_bytes <= 0:
        return "=" * equal_bar_width
    filled = min(equal_bar_width, int((read_bytes / total_bytes) * equal_bar_width))
    return ("=" * filled).ljust(equal_bar_width)
