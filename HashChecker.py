"""
Docstring for Checker

Checks and creates hashes for files in a given path.

If existing hash file exists, it is checked, if it is missing, it is created.

Use the .env to point the checker at a directory to target.
"""

import csv
import hashlib
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from decimal import ROUND_DOWN, Decimal
from pathlib import Path, WindowsPath
from typing import Any, cast

import blake3
from dotenv import load_dotenv

HASH_EXTENSIONS = (".blak3", ".sha256")

BRAILLE_RAMP = "⠀⡀⡄⡆⡇⣇⣧⣷⣿"
BARCODE_CHARS = " ▏▎▍▌▋▊▉█"
BRAILLE_INCREMENT = 1

BAR_WIDTH: int = 10
STATUS_WIDTH: int = 34

MAX_READ_WORKERS: int = 8

MAX_WORKERS: int = 32
MAX_DURATION_SECONDS = (99 * 3600) + (59 * 60) + 59
SMALL_FILE_THRESHOLD = 1_000_000 * 32  # 1 MB * x
BATCH_SIZE = 10

CHUNK_SIZE = 65536


# Example with 7 cells so the wave travels farther before fading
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

write_lock = threading.Lock()
loaded = False


def render_braille_row(
    step: int, frames: tuple[tuple[str, ...], ...] = DROP_RIPPLE
) -> str:
    """Return a multi-cell Braille ripple string for the given step."""
    return "".join(frames[step % len(frames)])


def format_duration(seconds: float) -> str:
    """Format non-negative seconds as [hh:mm:ss], capped at [99:59:59]."""
    clamped = max(0, min(MAX_DURATION_SECONDS, int(seconds)))
    hours, rem = divmod(clamped, 3600)
    minutes, secs = divmod(rem, 60)
    return f"[{hours:02d}:{minutes:02d}:{secs:02d}]"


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


def format_status(status: str, width: int = STATUS_WIDTH) -> str:
    if len(status) > width:
        return status
    return status.ljust(width)


def render_barcode_bar(
    read_bytes: int, total_bytes: int, width: int = BAR_WIDTH
) -> str:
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


def render_braille_bar(
    read_bytes: int, total_bytes: int, width: int = BAR_WIDTH
) -> str:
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


def format_size(
    size_bytes: int | float, binary: bool = False, precision: int = 2
) -> str:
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


def format_percentage(part: int, whole: int) -> str:
    """Format (part / whole) as a right-aligned percentage truncated to 2 decimals."""
    if whole == 0:
        return f"{'0.00%':>7}"

    pct = (Decimal(part) / Decimal(whole)) * Decimal(100)
    truncated = pct.quantize(Decimal("0.01"), rounding=ROUND_DOWN)
    return f"{f'{truncated:.2f}%':>7}"


def get_env_val(value: str, default: Any | None = None):
    global loaded
    if not loaded:
        load_dotenv(dotenv_path=WS / ".env")
        loaded = True
    target: str | None = os.getenv(value)
    if not target and default is None:
        raise ValueError(f"{value} is not set in the .env file.")
    if not target and default is not None:
        target = default
    return target


def get_target_dir() -> Path:
    return Path(cast(str, get_env_val("TARGET_DIR"))).expanduser().resolve()


def get_option_alphabetical() -> bool:
    return (
        cast(str, get_env_val("SORT_ALPHABETICALLY", default="False")).strip().lower()
        == "true"
    )


def get_option_skip_cache_verification() -> bool:
    return (
        cast(str, get_env_val("SKIP_CACHE_VERIFICATION", default="True"))
        .strip()
        .lower()
        == "true"
    )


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

        with write_lock, open(cache_path, mode="w", encoding="utf-8", newline="") as wf:
            writer = csv.writer(wf, lineterminator="\n")
            for size, file_path in entries:
                writer.writerow([str(file_path), size])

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
        return "missing"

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


def compute_file_hashes(file: Path) -> tuple[str, str]:
    """Compute (blake3_hex, sha256_hex) for a single file."""
    b3_hasher = blake3.blake3()
    sha256_hasher = hashlib.sha256()

    with open(file, "rb") as f:
        while chunk := f.read(CHUNK_SIZE):
            b3_hasher.update(chunk)
            sha256_hasher.update(chunk)

    return b3_hasher.hexdigest(), sha256_hasher.hexdigest()


def finalize_file_result(
    file: Path,
    b3_hex: str,
    sha_hex: str,
    checked: set[str],
) -> str:
    """Write sidecar hashes, update logs, and return formatted status text."""
    b3_status = process_hash(file, b3_hex, HASH_EXTENSIONS[0])
    sha_status = process_hash(file, sha_hex, HASH_EXTENSIONS[1])

    if b3_status == "matched" and sha_status == "matched":
        raw_status = "matched"
    else:
        raw_status = f"blak3:{b3_status}, sha256:{sha_status}"

    if "miss-matched" not in (b3_status, sha_status):
        file_key = str(file)
        if file_key not in checked:
            checked.add(file_key)
            with write_lock, open(HISTORY_FILE, mode="a", encoding="utf-8") as wf:
                wf.write(f"{file}\n")

    return format_status(raw_status)


def main():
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
                    b3_hex, sha_hex = future.result()

                    total_read += file_size

                    elapsed: float = time.monotonic() - start_time
                    status_text = finalize_file_result(file, b3_hex, sha_hex, checked)
                    overall_pct = format_percentage(total_read, total_process_size)
                    overall_bar = render_braille_bar(total_read, total_process_size)
                    file_bar = render_barcode_bar(file_size, file_size)
                    file_pct = format_percentage(file_size, file_size)
                    human_file_size = format_size(file_size)

                    print(
                        f"{format_duration(elapsed)} "
                        f"[{idx:>{idx_width}}/{total_count}] {format_size(total_read):>{overall_size_width}} / {human_total} "
                        f"{overall_pct} [{overall_bar}] | [{file_bar}] {file_pct} "
                        f"{format_size(file_size):>{overall_size_width}} / {human_file_size} "
                        f"| {status_text} | {file.name}",
                        flush=True,
                    )

    for file_size, file in large_files:
        idx += 1
        b3_hasher = blake3.blake3()
        sha256_hasher = hashlib.sha256()

        human_file_size = format_size(file_size)
        increment = max(1, file_size // 100)
        marker = increment
        read = 0

        braille_step += BRAILLE_INCREMENT
        proc_status = format_status(f"{proc_str} {render_braille_row(braille_step)}")

        elapsed = time.monotonic() - start_time
        overall_pct = format_percentage(total_read, total_process_size)
        overall_bar = render_braille_bar(total_read, total_process_size)
        file_bar = render_barcode_bar(0, file_size)
        file_pct = format_percentage(0, file_size)

        print(
            f"{format_duration(elapsed)} "
            f"[{idx:>{idx_width}}/{total_count}] {format_size(total_read):>{overall_size_width}} / {human_total} "
            f"{overall_pct} [{overall_bar}] | [{file_bar}] {file_pct} "
            f"{format_size(read):>{overall_size_width}} / {human_file_size} "
            f"| {proc_status} | {file.name}",
            end="\r",
            flush=True,
        )

        with open(file, "rb") as f:
            while chunk := f.read(CHUNK_SIZE):
                braille_step += BRAILLE_INCREMENT
                proc_status = format_status(
                    f"{proc_str} {render_braille_row(braille_step)}"
                )

                chunk_len = len(chunk)
                read += chunk_len
                total_read += chunk_len
                b3_hasher.update(chunk)
                sha256_hasher.update(chunk)

                elapsed = time.monotonic() - start_time

                if read >= marker or read == file_size:
                    overall_pct = format_percentage(total_read, total_process_size)
                    overall_bar = render_braille_bar(total_read, total_process_size)
                    file_bar = render_barcode_bar(read, file_size)
                    file_pct = format_percentage(read, file_size)
                    print(
                        f"{format_duration(elapsed)} "
                        f"[{idx:>{idx_width}}/{total_count}] {format_size(total_read):>{overall_size_width}} / {human_total} "
                        f"{overall_pct} [{overall_bar}] | [{file_bar}] {file_pct} "
                        f"{format_size(read):>{overall_size_width}} / {human_file_size} "
                        f"| {proc_status} | {file.name}",
                        end="\r",
                        flush=True,
                    )
                    marker += increment

        elapsed = time.monotonic() - start_time
        status_text = finalize_file_result(
            file, b3_hasher.hexdigest(), sha256_hasher.hexdigest(), checked
        )
        overall_pct = format_percentage(total_read, total_process_size)
        overall_bar = render_braille_bar(total_read, total_process_size)
        file_bar = render_barcode_bar(read, file_size)
        file_pct = format_percentage(read, file_size)
        print(
            f"{format_duration(elapsed)} "
            f"[{idx:>{idx_width}}/{total_count}] {format_size(total_read):>{overall_size_width}} / {human_total} "
            f"{overall_pct} [{overall_bar}] | [{file_bar}] {file_pct} "
            f"{format_size(read):>{overall_size_width}} / {human_file_size} "
            f"| {status_text} | {file.name}",
            flush=True,
        )


if __name__ == "__main__":
    main()
