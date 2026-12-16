"""
Docstring for ParChecker

Checks and creates PAR2 parity sets for files in a given path using par2cmdline-turbo.

If a matching .par2 file exists, it is verified; if missing, a new PAR2 set is created.
No repair is attempted so the target drive remains the source of truth.
"""

import csv
import os
import shutil
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from decimal import ROUND_DOWN, Decimal
from pathlib import Path, WindowsPath
from typing import Any, cast

from dotenv import load_dotenv

EXCLUDED_EXTENSIONS = (".par2", ".blak3", ".sha256")

PARITY_PERCENT: int = 20
MAX_WORKERS: int = 8

BATCH_SIZE: int = 10
SMALL_FILE_THRESHOLD = 1_000_000 * 32  # 32 MB threshold for pooled small files
CHUNK_SIZE = 65536

BRAILLE_RAMP = "⠀⡀⡄⡆⡇⣇⣧⣷⣿"
BARCODE_CHARS = " ▏▎▍▌▋▊▉█"
BRAILLE_INCREMENT = 1

BAR_WIDTH: int = 10
STATUS_WIDTH: int = 18


MAX_DURATION_SECONDS = (99 * 3600) + (59 * 60) + 59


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
DATA_DIR: WindowsPath = WS / "data" / "ParChecker"

HISTORY_FILE: WindowsPath = DATA_DIR / ".parchecker.checked"
ADDED_FILE: WindowsPath = DATA_DIR / ".parchecker.added"
ERRORED_FILE: WindowsPath = DATA_DIR / ".parchecker.errored"
FILE_CACHE_FILE: WindowsPath = DATA_DIR / ".parchecker.files.csv"

for f in [HISTORY_FILE, ADDED_FILE, ERRORED_FILE]:
    if not f.exists():
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("", encoding="utf-8")

print_lock = threading.Lock()
write_lock = threading.Lock()
loaded = False
truthy: set[str] = {"1", "true", "on", "yes"}


def resolve_par2_binary() -> str:
    """Locate par2 / par2.exe inside the active uv/Python environment or PATH."""
    scripts_dir = Path(sys.executable).resolve().parent
    for candidate in (scripts_dir / "par2.exe", scripts_dir / "par2"):
        if candidate.is_file():
            return str(candidate)

    found = shutil.which("par2") or shutil.which("par2.exe")
    if found:
        return found

    raise FileNotFoundError(
        "Could not find 'par2' or 'par2.exe'. Install 'par2cmdline-turbo' in uv "
        "(e.g., `uv add par2cmdline-turbo`) or add par2 to PATH."
    )


def get_par2_path(file: Path) -> Path:
    """Return the per-file .par2 index path alongside the source file."""
    return file.parent / f"{file.name}.par2"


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
        in truthy
    )


def get_option_skip_cache_verification() -> bool:
    return (
        cast(str, get_env_val("SKIP_CACHE_VERIFICATION", default="True"))
        .strip()
        .lower()
        in truthy
    )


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
    total: int = len(cached_rows)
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
    root = Path(directory)
    if not root.is_dir():
        raise NotADirectoryError(f"Not a directory: {root}")

    if sort_alphabetically is None:
        sort_alphabetically = get_option_alphabetical()
    if skip_verification is None:
        skip_verification = get_option_skip_cache_verification()

    entries: list[tuple[int, Path]] = []
    if cache_path.exists():
        print(f"reading from stored file ({cache_path.name})...", flush=True)
        entries = load_cached_files(
            cache_path,
            followlinks=followlinks,
            skip_verification=skip_verification,
        )
    else:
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
    with open(file=HISTORY_FILE, mode="r", encoding="utf-8") as rf:
        for line in rf:
            cleaned: str = line.rstrip("\r\n")
            if cleaned:
                checked.add(cleaned)
    return checked


def append_error_record(file: Path, returncode: int, error_message: str) -> None:
    """
    Append an error entry in order:
    Line 1: timestamp (local system time)
    Line 2: file path
    Line 3: return code / error code
    Line 4+: fenced code block containing the error status message
    Followed by a blank separator line.
    """
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    cleaned_msg = error_message.strip() or "(no error output captured)"
    block = f"{timestamp}\n{file}\n{returncode}\n```\n{cleaned_msg}\n```\n\n"
    with write_lock, open(ERRORED_FILE, mode="a", encoding="utf-8") as wf:
        wf.write(block)


def run_par2_for_file(file: Path, par2_bin: str) -> tuple[str, int, str]:
    """
    Verify existing .par2 for `file` or create a new .par2 set.
    Does not capture normal stdout; captures returncode and stderr.
    Returns (outcome, returncode, stderr_text).
    """
    par2_file = get_par2_path(file)

    if par2_file.exists():
        action = "verify"
        cmd = [par2_bin, "v", "-q", str(par2_file), str(file)]
    else:
        action = "create"
        cmd = [
            par2_bin,
            "c",
            f"-r{PARITY_PERCENT}",
            "-q",
            str(par2_file),
            str(file),
        ]

    try:
        proc = subprocess.run(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except OSError as exc:
        return (action, -1, str(exc))

    stderr_text = (proc.stderr or "").strip()
    return (action, proc.returncode, stderr_text)


def finalize_par2_result(
    file: Path,
    action: str,
    returncode: int,
    stderr_text: str,
) -> str:
    """Update logs for a completed par2 create or verify call and return status text."""
    # 0 is success, 3221225786 is manual cancel
    if returncode != 0 and returncode != 3221225786:
        append_error_record(file, returncode, stderr_text)
        return format_status(f"{action}:error({returncode})")

    if returncode == 3221225786:
        return format_status("cancelled")

    if action == "create":
        par2_file = get_par2_path(file)
        with write_lock, open(ADDED_FILE, mode="a", encoding="utf-8") as wf:
            wf.write(f"{par2_file}\n")

    if action == "verify":
        with write_lock, open(HISTORY_FILE, mode="a", encoding="utf-8") as wf:
            wf.write(f"{file}\n")

    return format_status("verified" if action == "verify" else "created")


def run_par2_with_spinner(
    file: Path,
    file_size: int,
    par2_bin: str,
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
) -> tuple[str, int, str, int]:
    """Run par2 while animating the Braille ripple on the current terminal line."""
    stop_event = threading.Event()
    step = braille_step

    def _animate() -> None:
        nonlocal step
        while not stop_event.wait(interval):
            step += BRAILLE_INCREMENT
            proc_status = format_status(f"{proc_str} {render_braille_row(step)}")
            elapsed = time.monotonic() - start_time
            inner_elapsed: float = time.monotonic() - inner_start_time

            overall_pct = format_percentage(total_read, total_process_size)
            overall_bar = render_braille_bar(total_read, total_process_size)
            line = (
                f"{format_duration(elapsed)} {format_duration(inner_elapsed)} "
                f"[{idx:>{idx_width}}/{total_count}] "
                f"{format_size(total_read):>{overall_size_width}} / {human_total} "
                f"{overall_pct} [{overall_bar}] | {format_size(file_size):>{overall_size_width}} "
                f"| {proc_status} | {file.name}"
            )
            with print_lock:
                print(line, end="\r", flush=True)

    anim_thread = threading.Thread(target=_animate, daemon=True)
    anim_thread.start()
    try:
        action, returncode, stderr_text = run_par2_for_file(file, par2_bin)
    finally:
        stop_event.set()
        anim_thread.join()

    return action, returncode, stderr_text, step


def main() -> None:
    print("preprocessing...", flush=True)
    par2_bin = resolve_par2_binary()
    target_dir: Path = get_target_dir()

    print("checking history...", flush=True)
    checked: set[str] = load_check()

    print("finding files...", flush=True)
    all_files: list[tuple[int, Path]] = walk_files(target_dir)

    print("pruning complete...", flush=True)
    to_process: list[tuple[int, Path]] = []
    total_process_size = 0
    total_read = 0
    for size, file in all_files:
        if file.name.lower().endswith(EXCLUDED_EXTENSIONS):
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

            with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
                future_meta = {
                    executor.submit(run_par2_for_file, file, par2_bin): (
                        file_size,
                        file,
                    )
                    for file_size, file in batch_small_files
                }
                for future in as_completed(future_meta):
                    file_size, file = future_meta[future]
                    idx += 1
                    action, returncode, stderr_text = future.result()

                    total_read += file_size

                    elapsed = time.monotonic() - start_time
                    status_text = finalize_par2_result(
                        file, action, returncode, stderr_text
                    )
                    overall_pct = format_percentage(total_read, total_process_size)
                    overall_bar = render_braille_bar(total_read, total_process_size)

                    print(
                        f"{format_duration(elapsed)} "
                        f"[{idx:>{idx_width}}/{total_count}] "
                        f"{format_size(total_read):>{overall_size_width}} / {human_total} "
                        f"{overall_pct} [{overall_bar}] | {format_size(file_size):>{overall_size_width}} "
                        f"| {status_text} | {file.name}",
                        flush=True,
                    )

    for file_size, file in large_files:
        idx += 1

        braille_step += BRAILLE_INCREMENT
        proc_status = format_status(f"{proc_str} {render_braille_row(braille_step)}")

        inner_start_time: float = time.monotonic()
        overall_pct: str = format_percentage(total_read, total_process_size)
        overall_bar: str = render_braille_bar(total_read, total_process_size)

        elapsed = time.monotonic() - start_time
        inner_elapsed: float = time.monotonic() - inner_start_time
        initial_line: str = (
            f"{format_duration(elapsed)} {format_duration(inner_elapsed)} "
            f"[{idx:>{idx_width}}/{total_count}] "
            f"{format_size(total_read):>{overall_size_width}} / {human_total} "
            f"{overall_pct} [{overall_bar}] | {format_size(file_size):>{overall_size_width}} "
            f"| {proc_status} | {file.name}"
        )
        with print_lock:
            print(initial_line, end="\r", flush=True)

        action, returncode, stderr_text, braille_step = run_par2_with_spinner(
            file=file,
            file_size=file_size,
            par2_bin=par2_bin,
            idx=idx,
            total_count=total_count,
            idx_width=idx_width,
            total_read=total_read,
            total_process_size=total_process_size,
            overall_size_width=overall_size_width,
            human_total=human_total,
            start_time=start_time,
            inner_start_time=inner_start_time,
            braille_step=braille_step,
            proc_str=proc_str,
            print_lock=print_lock,
        )
        total_read += file_size

        elapsed = time.monotonic() - start_time
        inner_elapsed: float = time.monotonic() - inner_start_time
        status_text = finalize_par2_result(file, action, returncode, stderr_text)
        overall_pct = format_percentage(total_read, total_process_size)
        overall_bar = render_braille_bar(total_read, total_process_size)

        final_line = (
            f"{format_duration(elapsed)} {format_duration(inner_elapsed)} "
            f"[{idx:>{idx_width}}/{total_count}] "
            f"{format_size(total_read):>{overall_size_width}} / {human_total} "
            f"{overall_pct} [{overall_bar}] | {format_size(file_size):>{overall_size_width}} "
            f"| {status_text} | {file.name}"
        )
        with print_lock:
            print(final_line, flush=True)


if __name__ == "__main__":
    main()
