"""
Loads .parchecker.errored into a list of ErrorRecord objects, keeping each
field as a separate attribute and providing a string formatter for writing.
"""

import csv
import os
import shutil
import time
from dataclasses import dataclass
from pathlib import Path, WindowsPath

from blake3 import blake3
from dotenv import load_dotenv

MAX_DURATION_SECONDS = (99 * 3600) + (59 * 60) + 59


WS: WindowsPath = WindowsPath(__file__).parents[2]
DATA_DIR: WindowsPath = WS / "data" / "ParChecker.parser"
DATA_DIR.mkdir(parents=True, exist_ok=True)


PARSER_ERROR_FILE: WindowsPath = DATA_DIR / ".processed.errors"

cached_files: dict[Path, list[Path]] = {}


def get_target_dir() -> Path:
    target_val = "BAD_TARGET_DIR"
    load_dotenv(dotenv_path=WS / ".env")
    target: str | None = os.getenv(target_val)
    if not target:
        raise ValueError(f"{target_val} is not set in the .env file.")
    return Path(target).expanduser().resolve()


@dataclass
class ErrorRecord:
    """Represents a single logged error entry from .parchecker.errored."""

    timestamp: str
    file_path: str
    error_code: str
    error_output: str

    def to_block(self) -> str:
        """Format the record back into a complete log block with trailing blank line."""
        cleaned_msg = self.error_output.strip() or "(no error output captured)"
        return (
            f"{self.timestamp}\n"
            f"{self.file_path}\n"
            f"{self.error_code}\n"
            f"```\n"
            f"{cleaned_msg}\n"
            f"```\n\n"
        )


def format_duration(seconds: float) -> str:
    """Format non-negative seconds as [hh:mm:ss], capped at [99:59:59]."""
    clamped = max(0, min(MAX_DURATION_SECONDS, int(seconds)))
    hours, rem = divmod(clamped, 3600)
    minutes, secs = divmod(rem, 60)
    return f"[{hours:02d}:{minutes:02d}:{secs:02d}]"


def load_error_records(errored_path: Path) -> list[ErrorRecord]:
    """Parse formatted error blocks into a list of ErrorRecord objects."""
    if not errored_path.is_file():
        raise FileNotFoundError(f"Error log not found: {errored_path}")

    records: list[ErrorRecord] = []
    header_lines: list[str] = []
    output_lines: list[str] = []
    in_fence = False

    with open(errored_path, mode="r", encoding="utf-8") as rf:
        for raw_line in rf:
            line = raw_line.rstrip("\r\n")

            if line.strip().startswith("```"):
                if not in_fence:
                    in_fence = True
                    output_lines = []
                else:
                    in_fence = False
                    if len(header_lines) >= 3:
                        records.append(
                            ErrorRecord(
                                timestamp=header_lines[0],
                                file_path=header_lines[1],
                                error_code=header_lines[2],
                                error_output="\n".join(output_lines).strip(),
                            )
                        )
                    header_lines = []
                    output_lines = []
                continue

            if in_fence:
                output_lines.append(line)
                continue

            if not line.strip():
                continue

            header_lines.append(line)

    return records


def file_blake3_hex(path: Path) -> str:
    """Return the hex BLAKE3 digest using memory-mapped file I/O."""
    hasher = blake3(max_threads=blake3.AUTO)
    hasher.update_mmap(str(path))
    return hasher.hexdigest()


def get_par_files(
    base_file: Path | str, start_time: float, show_progress: bool = False
) -> list[Path]:
    src = Path(base_file) if isinstance(base_file, str) else base_file
    parent = src.parent
    prefix = src.name

    if parent not in cached_files:
        par2_files: list[Path] = []
        last_update = time.monotonic()
        count = 0

        with os.scandir(parent) as it:
            for entry in it:
                count += 1
                if show_progress:
                    now = time.monotonic()
                    if now - last_update >= 0.1:
                        print(
                            f"\rScanning {parent} ({count} entries)...",
                            end="",
                            flush=True,
                        )
                        last_update = now

                if entry.name.endswith(".par2"):
                    try:
                        if entry.is_file():
                            par2_files.append(Path(entry.path))
                    except OSError:
                        continue

        if show_progress:
            elapsed: float = time.monotonic() - start_time
            print(
                f"\r{format_duration(elapsed)} Scanning {parent} ({count} entries)... done."
            )

        cached_files[parent] = par2_files

    return [p for p in cached_files[parent] if p.name.startswith(prefix)]


def main() -> None:
    start_time: float = time.monotonic()

    elapsed: float = time.monotonic() - start_time
    print(f"{format_duration(elapsed)} parsing")

    records = load_error_records(PARSER_ERROR_FILE)
    elapsed: float = time.monotonic() - start_time
    print(f"{format_duration(elapsed)} loaded {len(records)} error record(s).")

    files_to_move: list[Path] = []
    for rec in records:
        if int(rec.error_code) == 1:
            files_to_move.extend(
                get_par_files(
                    base_file=rec.file_path, start_time=start_time, show_progress=True
                )
            )

    elapsed: float = time.monotonic() - start_time
    print(f"{format_duration(elapsed)} hashing and logging files")

    with open(file=DATA_DIR / ".parser_to_move.csv", mode="w", encoding="utf-8") as wf:
        writer = csv.writer(wf, lineterminator="\n")
        for f in files_to_move:
            elapsed: float = time.monotonic() - start_time
            print(f"{format_duration(elapsed)} hashing {f}")
            writer.writerow([str(f), "blak3", file_blake3_hex(f)])

    elapsed: float = time.monotonic() - start_time
    print(f"{format_duration(elapsed)} moving files")

    move_to: Path = get_target_dir()
    move_to.mkdir(parents=True, exist_ok=True)
    for p in files_to_move:
        shutil.move(p, move_to)


if __name__ == "__main__":
    main()
