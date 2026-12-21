"""
Docstring for Checker

Checks and creates hashes for files in a given path.

If existing hash file exists, it is checked, if it is missing, it is created.

Use the .env to point the checker at a directory to target.
"""

import csv
import hashlib
import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path, WindowsPath
from typing import cast

import blake3
import psutil

HASH_EXTENSIONS = (".blak3", ".sha256")


BRAILLE_INCREMENT = 1

STATUS_WIDTH: int = 19

MAX_READ_WORKERS: int = 8

MAX_WORKERS: int = 32
SMALL_FILE_THRESHOLD = 1_000_000 * 32  # 1 MB * x
BATCH_SIZE = 10

CHUNK_SIZE = 65536


WS: WindowsPath = WindowsPath(__file__).parent
DATA_DIR: WindowsPath = WS / "data" / "HashChecker"

HISTORY_FILE: WindowsPath = DATA_DIR / ".checker.checked"
ADDED_FILE: WindowsPath = DATA_DIR / ".checker.added"
MISSING_FILE: WindowsPath = DATA_DIR / ".checker.missmatch.csv"
FILE_CACHE_FILE: WindowsPath = DATA_DIR / ".checker.files.csv"


for f in [HISTORY_FILE, ADDED_FILE, MISSING_FILE]:
    if not f.exists():
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("")

# Adjust .parents[1] to match how many levels deep this file is from the workspace root
WORKSPACE_ROOT: Path = WS
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

from extras.formatter.file_size import format_size
from extras.formatter.percentages import format_percentage
from extras.formatter.status import format_status
from extras.formatter.time import format_duration
from extras.get_env import (
    get_env_val,
    get_option_alphabetical,
    get_option_skip_cache_verification,
)
from extras.load_bars.barcode import render_barcode_bar
from extras.load_bars.braille import render_braille_bar, render_braille_row
from extras.pushover import can_send, send_pushover_notification
from extras.time import get_local_datetime_ns, get_utc_datetime_ns

write_lock = threading.Lock()
print_lock = threading.Lock()
loaded = False


def calc_eta_seconds(elapsed: float, total_read: int, total_process_size: int) -> float:
    """Calculate remaining seconds from total size and measured read speed."""
    remaining_bytes = total_process_size - total_read
    if remaining_bytes <= 0:
        return 0.0
    if total_read <= 0:
        return 0.0

    safe_elapsed = max(elapsed, 1e-6)
    bytes_per_sec = total_read / safe_elapsed
    if bytes_per_sec <= 0.0:
        return 0.0

    return remaining_bytes / bytes_per_sec


def get_target_dir() -> Path:
    return Path(cast(str, get_env_val("TARGET_DIR"))).expanduser().resolve()


def load_cached_files(
    cache_path: Path,
    followlinks: bool = False,
    max_workers: int = MAX_WORKERS,
    skip_verification: bool | None = None,
) -> list[tuple[int, Path]]:
    """Load (size, path) rows from cache_path, optionally verifying in threads."""
    if skip_verification is None:
        skip_verification = get_option_skip_cache_verification()

    cached_rows: list[tuple[int, Path]] = []
    with open(cache_path, mode="r", encoding="utf-8", newline="") as rf:
        reader = csv.reader(rf)
        for row in reader:
            if len(row) < 2 or not row[0]:
                continue
            try:
                size = int(row[1])
            except ValueError:
                continue
            cached_rows.append((size, Path(row[0])))

    if skip_verification:
        print(f"skipping verification for {cache_path.name}...", flush=True)
        return cached_rows

    def check_entry(item: tuple[int, Path]) -> tuple[int, Path] | None:
        cached_size, path = item
        try:
            if not followlinks and path.is_symlink():
                return None
            if not path.is_file():
                return None
            return (cached_size, path)
        except OSError:
            return None

    entries: list[tuple[int, Path]] = []
    total = len(cached_rows)
    completed = 0
    last_len = 0

    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        for result in executor.map(check_entry, cached_rows):
            completed += 1
            status = f"verifying stored files ({completed}/{total})..."
            print(status.ljust(last_len), end="\r", flush=True)
            last_len = len(status)
            if result is not None:
                entries.append(result)

    if last_len:
        print(" " * last_len, end="\r", flush=True)
    print(flush=True)
    return entries


def walk_files(
    directory: str | Path,
    followlinks: bool = False,
    sort_alphabetically: bool | None = None,
    cache_path: Path = FILE_CACHE_FILE,
    skip_verification: bool | None = None,
) -> list[tuple[int, Path]]:
    """Load (size, path) entries from cache_path or walk directory, then sort once."""
    if skip_verification is None:
        skip_verification = get_option_skip_cache_verification()

    if sort_alphabetically is None:
        sort_alphabetically = get_option_alphabetical()

    root = Path(directory)
    if not root.is_dir():
        raise NotADirectoryError(f"Not a directory: {root}")

    if cache_path.exists():
        print(f"reading from stored file ({cache_path.name})...", flush=True)
        entries = load_cached_files(
            cache_path,
            followlinks=followlinks,
            skip_verification=skip_verification,
        )
    else:
        entries = []
        last_len = 0

        for dirpath, _, filenames in os.walk(root, followlinks=followlinks):
            base = Path(dirpath)
            for filename in filenames:
                file_path = base / filename
                line = str(file_path)
                padded = line.ljust(last_len)
                last_len = len(line)
                print(padded, flush=True, end="\r")
                try:
                    if not followlinks and file_path.is_symlink():
                        continue
                    size = file_path.stat(follow_symlinks=followlinks).st_size
                    entries.append((size, file_path))
                except OSError:
                    continue

        if last_len:
            print(" " * last_len, flush=True, end="\r")
        print(flush=True)

        # with write_lock, open(cache_path, mode="w", encoding="utf-8", newline="") as wf:
        #     writer = csv.writer(wf, lineterminator="\n")
        #     for size, file_path in entries:
        #         writer.writerow([str(file_path), size])

    print("sorting...", flush=True)
    if sort_alphabetically:
        entries.sort(key=lambda item: str(item[1]).lower())
    else:
        entries.sort(key=lambda item: (item[0], str(item[1])))

    return entries


def load_check() -> set[str]:
    checked: set[str] = set()
    with open(HISTORY_FILE, mode="r", encoding="utf-8") as rf:
        for line in rf:
            cleaned = line.rstrip("\r\n")
            if cleaned:
                checked.add(cleaned)
    return checked


def get_existing_hash(file: Path, ext: str) -> str:
    hash_path = file.parent / f"{file.name}{ext}"
    with open(hash_path, mode="r", encoding="utf-8") as rf:
        parts = rf.read().split()
    return parts[0] if parts else ""


def process_hash(file: Path, chv: str, ext: str) -> str:
    hash_path = file.parent / f"{file.name}{ext}"
    if not hash_path.exists():
        hash_path.write_text(f"{chv}  {file.name}\n", encoding="utf-8")
        with write_lock, open(ADDED_FILE, mode="a", encoding="utf-8") as wf:
            wf.write(f"{hash_path}\n")
        return "created"

    hash_value = get_existing_hash(file, ext)
    if chv != hash_value:
        with (
            write_lock,
            open(MISSING_FILE, mode="a", encoding="utf-8", newline="") as wf,
        ):
            writer = csv.writer(wf, lineterminator="\n")
            writer.writerow([str(hash_path), ext, hash_value, chv])
        return "miss-matched"

    return "matched"


def _get_available_ram_bytes() -> int | None:
    """Return available system memory in bytes, or None if unavailable."""
    try:
        return int(psutil.virtual_memory().available)
    except Exception:
        return None


def compute_file_hashes(file: Path) -> tuple[str, str, float]:
    """Compute (blake3_hex, sha256_hex, elapsed_seconds) for a single file."""
    b3_hasher = blake3.blake3()
    sha256_hasher = hashlib.sha256()
    start = time.monotonic()

    file_size = file.stat().st_size
    available_ram = _get_available_ram_bytes()
    read_all = available_ram is not None and file_size < available_ram

    with open(file, "rb") as f:
        if read_all:
            data = f.read()
            if data:
                b3_hasher.update(data)
                sha256_hasher.update(data)
            del data
        else:
            while chunk := f.read(CHUNK_SIZE):
                b3_hasher.update(chunk)
                sha256_hasher.update(chunk)

    return b3_hasher.hexdigest(), sha256_hasher.hexdigest(), (time.monotonic() - start)


def run_hash_with_spinner(
    file: Path,
    file_size: int,
    idx: int,
    total_count: int,
    idx_width: int,
    total_read: int,
    total_process_size: int,
    overall_size_width: int,
    human_total: str,
    start_time: float,
    inner_start_time: float,
    braille_step: int,
    proc_str: str,
    print_lock: threading.Lock,
    interval: float = 0.12,
) -> tuple[str, str]:
    """Run hash while animating the Braille ripple on the current terminal line."""
    stop_event = threading.Event()
    step = braille_step

    def _animate() -> None:
        nonlocal step
        overall_pct = format_percentage(total_read, total_process_size)
        overall_bar = render_braille_bar(total_read, total_process_size)
        while not stop_event.wait(interval):
            step += BRAILLE_INCREMENT
            proc_status = format_status(
                f"{proc_str} {render_braille_row(step)}", STATUS_WIDTH
            )
            elapsed = time.monotonic() - start_time
            inner_elapse: float = time.monotonic() - inner_start_time
            status_text = proc_status

            line = (
                f"hash: {format_duration(elapsed)}{format_duration(inner_elapse)}"
                f"[{idx:>{idx_width}}/{total_count}]{format_size(total_read):>{overall_size_width}}/{human_total} "
                f"{overall_pct} [{overall_bar}] |"
                f"{format_size(file_size):>{overall_size_width}} "
                f"| {status_text} | {file.name}"
            )
            with print_lock:
                print(
                    line,
                    end="\r",
                    flush=True,
                )

    anim_thread = threading.Thread(target=_animate, daemon=True)
    anim_thread.start()
    try:
        b3_digest, sha256_digest, elapse = compute_file_hashes(file)
    finally:
        stop_event.set()
        anim_thread.join()

    return b3_digest, sha256_digest


def finalize_file_result(
    file: Path,
    b3_hex: str,
    sha_hex: str,
) -> str:
    """Write sidecar hashes, update logs, and return formatted status text."""
    b3_status = process_hash(file, b3_hex, HASH_EXTENSIONS[0])
    sha_status = process_hash(file, sha_hex, HASH_EXTENSIONS[1])

    if b3_status == "matched" and sha_status == "matched":
        raw_status = "matched"
        with write_lock, open(HISTORY_FILE, mode="a", encoding="utf-8") as wf:
            wf.write(f"{file}\n")
    else:
        raw_status = f"blak3:{b3_status}, sha256:{sha_status}"

    return format_status(raw_status, STATUS_WIDTH)


def main():
    print()
    spacer = 52
    print(("=" * spacer) + " " + "Starting Mass Hash" + " " + ("=" * spacer))

    print("preprocessing...", flush=True)
    target_dir: Path = get_target_dir()

    print("checking history...", flush=True)
    checked = load_check()

    print("finding files...", flush=True)
    all_files: list[tuple[int, Path]] = walk_files(target_dir)

    print("pruning complete...", flush=True)
    to_process: list[tuple[int, Path]] = []
    total_process_size = 0
    total_read = 0
    for size, file in all_files:
        if file.name.endswith(HASH_EXTENSIONS):
            continue
        if str(file) in checked:
            continue
        to_process.append((size, file))
        total_process_size += size

    small_files: list[tuple[int, Path]] = []
    large_files: list[tuple[int, Path]] = []
    for size, file in to_process:
        if size < SMALL_FILE_THRESHOLD:
            small_files.append((size, file))
        else:
            large_files.append((size, file))

    human_total: str = format_size(total_process_size)
    total_count = len(to_process)
    idx_width = len(str(total_count))

    biggest_file_size: int = max(
        (size for size, _ in to_process),
        default=0,
    )

    overall_size_width: int = 0
    tmp_size = 0
    while tmp_size <= biggest_file_size:
        overall_size_width = max(overall_size_width, len(format_size(tmp_size)))
        tmp_size += CHUNK_SIZE

    proc_str = "processing"

    start_time: float = time.monotonic()
    elapsed: float = 0
    idx: int = 0
    braille_step = 0

    if small_files:
        # done in batches to allow a clean exit in the case of a sigexit sent from the terminal.
        for start in range(0, len(small_files), BATCH_SIZE):
            batch_small_files: list[tuple[int, Path]] = small_files[
                start : start + BATCH_SIZE
            ]
            with ThreadPoolExecutor(max_workers=MAX_READ_WORKERS) as executor:
                future_meta = {
                    executor.submit(compute_file_hashes, file): (file_size, file)
                    for file_size, file in batch_small_files
                }
                for future in as_completed(future_meta):
                    file_size, file = future_meta[future]
                    idx += 1
                    b3_hex, sha_hex, thread_duration = future.result()

                    total_read += file_size

                    status_text = finalize_file_result(file, b3_hex, sha_hex)

                    elapsed: float = time.monotonic() - start_time
                    overall_pct = format_percentage(total_read, total_process_size)
                    overall_bar = render_braille_bar(total_read, total_process_size)
                    # file_bar = render_barcode_bar(file_size, file_size)
                    # file_pct = format_percentage(file_size, file_size)
                    human_file_size = format_size(file_size)
                    inner_elapse = thread_duration

                    line = (
                        f"hash: {format_duration(elapsed)}{format_duration(inner_elapse)}"
                        f"[{idx:>{idx_width}}/{total_count}]{format_size(total_read):>{overall_size_width}}/{human_total} "
                        f"{overall_pct} [{overall_bar}] |"
                        f"{format_size(file_size):>{overall_size_width}} "
                        f"| {status_text} | {file.name}"
                    )
                    with print_lock:
                        print(
                            line,
                            end="\r",
                            flush=True,
                        )

    print(("=" * spacer) + " big files " + ("=" * spacer))

    for file_size, file in large_files:
        idx += 1

        human_file_size = format_size(file_size)
        # read = 0

        braille_step += BRAILLE_INCREMENT
        proc_status = format_status(
            f"{proc_str} {render_braille_row(braille_step)}", STATUS_WIDTH
        )

        elapsed = time.monotonic() - start_time
        overall_pct: str = format_percentage(total_read, total_process_size)
        overall_bar: str = render_braille_bar(total_read, total_process_size)
        # file_bar: str = render_barcode_bar(0, file_size)
        # file_pct: str = format_percentage(0, file_size)

        inner_start: float = time.monotonic()
        inner_elapse: float = time.monotonic() - inner_start
        print(
            f"hash: {format_duration(elapsed)}{format_duration(inner_elapse)}"
            f"[{idx:>{idx_width}}/{total_count}]{format_size(total_read):>{overall_size_width}}/{human_total} "
            f"{overall_pct} [{overall_bar}] | "
            f"{human_file_size:>{overall_size_width}} "
            f"| {proc_status} | {file.name}",
            end="\r",
            flush=True,
        )

        b3_digest, sha256_digest = run_hash_with_spinner(
            file=file,
            file_size=file_size,
            idx=idx,
            total_count=total_count,
            idx_width=idx_width,
            total_read=total_read,
            total_process_size=total_process_size,
            overall_size_width=overall_size_width,
            human_total=human_total,
            start_time=start_time,
            inner_start_time=inner_start,
            braille_step=braille_step,
            proc_str=proc_str,
            print_lock=print_lock,
        )

        status_text = finalize_file_result(file, b3_digest, sha256_digest)

        elapsed = time.monotonic() - start_time
        overall_pct = format_percentage(total_read, total_process_size)
        overall_bar = render_braille_bar(total_read, total_process_size)
        # file_bar = render_barcode_bar(read, file_size)
        # file_pct = format_percentage(read, file_size)
        inner_elapse: float = time.monotonic() - inner_start

        line = (
            f"hash: {format_duration(elapsed)}{format_duration(inner_elapse)}"
            f"[{idx:>{idx_width}}/{total_count}]{format_size(total_read):>{overall_size_width}}/{human_total} "
            f"{overall_pct} [{overall_bar}] |"
            f"{format_size(file_size):>{overall_size_width}} "
            f"| {status_text} | {file.name}"
        )
        with print_lock:
            print(
                line,
                end="\r",
                flush=True,
            )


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
