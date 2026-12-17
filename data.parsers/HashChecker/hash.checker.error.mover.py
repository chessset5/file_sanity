"""
Docstring for data.parsers.HashChecker.hash.checker.error.mover

Moves missmatched files from their orignal location into a validation location to be deteled
"""

from __future__ import annotations

import csv
import os
import shutil
import sys
import time
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath, WindowsPath
from typing import cast

WS: WindowsPath = WindowsPath(__file__).parents[2]
DATA_DIR: WindowsPath = WS / "data"
HASHER_DATA_DIR: WindowsPath = DATA_DIR / "HashChecker"
PARSER_DATA_DIR: WindowsPath = DATA_DIR / "HashChecker.parser"

HASHER_MISSMATCHED_FILE: WindowsPath = HASHER_DATA_DIR / ".checker.missmatch.csv"
MOVER_LOG_FILE: WindowsPath = PARSER_DATA_DIR / ".mover.log.txt"

for f in [HASHER_MISSMATCHED_FILE, MOVER_LOG_FILE]:
    f.parent.mkdir(parents=True, exist_ok=True)

# Adjust .parents[1] to match how many levels deep this file is from the workspace root
WORKSPACE_ROOT: Path = WS
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

from extras.formatter.time import format_duration
from extras.get_env import get_env_val
from extras.pushover import can_send, send_pushover_notification
from extras.time import get_local_datetime_ns, get_utc_datetime_ns


@dataclass(frozen=True)
class FileRecord:
    path: Path
    name: str
    extension: str
    hash_1: str
    hash_2: str


def parse_file_records(
    file_path: str | Path,
    *,
    encoding: str = "utf-8",
) -> list[FileRecord]:
    """Read a CSV file at file_path and return a list of FileRecord objects."""
    path = Path(file_path)
    if not path.is_file():
        raise FileNotFoundError(f"CSV file not found: {path}")

    records: list[FileRecord] = []
    with path.open("r", encoding=encoding, newline="") as handle:
        reader = csv.reader(handle)
        for row in reader:
            if not row:
                continue
            if len(row) < 4:
                raise ValueError(f"Expected 4 columns, got {len(row)}: {row}")

            raw_path, extension, hash_1, hash_2 = (col.strip() for col in row[:4])
            win_path = Path(raw_path)

            records.append(
                FileRecord(
                    path=win_path,
                    name=win_path.name,
                    extension=extension,
                    hash_1=hash_1,
                    hash_2=hash_2,
                )
            )

    return records


def get_target_dir() -> Path:
    target = "BAD_TARGET_DIR"
    return Path(cast(str, (get_env_val(target)))).expanduser().resolve()


def main():
    data: list[FileRecord] = parse_file_records(HASHER_MISSMATCHED_FILE)

    set_paths: set[Path] = set()
    for d in data:
        if d.path.exists():
            set_paths.add(d.path)

    paths: list[Path] = list(set_paths)
    paths.sort()

    with open(MOVER_LOG_FILE, mode="w", encoding="utf-8") as wf:
        wf.writelines([f"{p}\n" for p in paths])

    bad_folder: Path = get_target_dir()
    bad_folder.mkdir(parents=True, exist_ok=True)
    for p in paths:
        shutil.move(p, bad_folder)


if __name__ == "__main__":
    start = time.monotonic()
    start_local = get_local_datetime_ns()
    start_global = get_utc_datetime_ns()

    main()

    end = time.monotonic() - start
    duration = format_duration(end)
    end_local = get_local_datetime_ns()
    end_global = get_utc_datetime_ns()

    msg: str = (
        f"{Path(__file__).name} completed in {duration}\n"
        + f"Started at {start_local} ({start_global})\n"
        + f"Ended at {end_local} ({end_global})\n"
    )

    if can_send():
        send_pushover_notification(
            message=msg,
            title="Script Complete",
            priority=0,
        )
