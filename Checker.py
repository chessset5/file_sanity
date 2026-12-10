import hashlib
import json
from math import e
import os
from collections.abc import Iterator
from pathlib import Path

import blake3
from dotenv import load_dotenv

HASH_EXTENSIONS = (".blak3", ".sha256")
BAR_WIDTH = 10

from decimal import Decimal, ROUND_DOWN


def format_percentage(part: int, whole: int) -> str:
    """Format (part / whole) as a zero-padded percentage truncated to 2 decimals."""
    if whole == 0:
        raise ZeroDivisionError("whole cannot be zero")

    pct = (Decimal(part) / Decimal(whole)) * Decimal(100)
    truncated = pct.quantize(Decimal("0.01"), rounding=ROUND_DOWN)
    return f"{truncated:05.2f}%"


def get_target_dir() -> Path:
    load_dotenv()
    target = os.getenv("TARGET_DIR")
    if not target:
        raise ValueError("TARGET_DIR is not set in the .env file.")
    return Path(target).expanduser().resolve()


def render_bar(read_bytes: int, total_bytes: int) -> str:
    if total_bytes <= 0:
        return "=" * BAR_WIDTH
    filled = min(BAR_WIDTH, int((read_bytes / total_bytes) * BAR_WIDTH))
    return ("=" * filled).ljust(BAR_WIDTH)


def get_file_size(file_path: str | Path) -> int:
    """Return the size of a file in bytes."""
    path = Path(file_path)
    if not path.is_file():
        raise FileNotFoundError(f"File not found or not a regular file: {path}")
    return path.stat().st_size


def walk_files_by_size(
    directory: str | Path,
    followlinks: bool = False,
) -> Iterator[Path]:
    """Walk a directory with os.walk() and yield paths sorted smallest-to-largest."""
    root = Path(directory)
    if not root.is_dir():
        raise NotADirectoryError(f"Not a directory: {root}")

    entries: list[tuple[int, Path]] = []

    for dirpath, _, filenames in os.walk(root, followlinks=followlinks):
        base = Path(dirpath)
        for filename in filenames:
            file_path = base / filename
            try:
                if not followlinks and file_path.is_symlink():
                    continue
                size = file_path.stat(follow_symlinks=followlinks).st_size
                entries.append((size, file_path))
            except OSError:
                continue

    entries.sort(key=lambda item: (item[0], str(item[1])))

    for _, path in entries:
        yield path


def main():
    dir: Path = get_target_dir()

    log = list()

    for file in walk_files_by_size(dir):
        filename: str = file.name
        if filename.endswith(HASH_EXTENSIONS):
            continue

        print(f"checking: {file}")
        print("[", end="s")

        b3_hasher = blake3.blake3()
        sha256_hasher = hashlib.sha256()

        file_size = get_file_size(file)
        increment = file_size // 10
        marker = increment

        with open(file, "rb") as f:
            while chunk := f.read(65536):
                read = len(chunk)
                b3_hasher.update(chunk)
                sha256_hasher.update(chunk)
                if read > marker:
                    print(
                        f"[{render_bar(read, file_size)}] {format_percentage(read, file_size)}",
                        end="\r",
                    )
                    marker += increment
        print(
            f"[{render_bar(read, file_size)}] {format_percentage(read, file_size)} | done"
        )

        for ext in HASH_EXTENSIONS:
            if file.with_suffix(ext).exists():
                ...


if __name__ == "__main__":
    main()
