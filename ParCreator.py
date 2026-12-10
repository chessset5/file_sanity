import os
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path, WindowsPath

from dotenv import load_dotenv

load_dotenv()

raw_target_dir = os.getenv("TARGET_DIR")
if not raw_target_dir:
    raise ValueError("TARGET_DIR is not set in .env")

TARGET_DIR = WindowsPath(raw_target_dir)
SKIP_EXTENSIONS = (".blak3", ".sha256", ".par2")
REDUNDANCY_PCT = 20
PARALLEL_CUTOFF_BYTES = 10 * 1024 * 1024  # 100 MB
# MAX_WORKERS = min(8, os.cpu_count() or 4)
MAX_WORKERS = 16


def split_size(size_bytes: int) -> tuple[str, str]:
    gb_threshold = 1024**3
    if size_bytes >= gb_threshold:
        return f"{size_bytes / gb_threshold:.2f}", "GB"
    return f"{size_bytes / 1024:.2f}", "KB"


def has_par2_files(file_path: Path) -> bool:
    return file_path.with_name(f"{file_path.name}.par2").is_file()


def collect_and_sort_files(directory: Path) -> list[tuple[Path, int]]:
    entries: list[tuple[Path, int]] = []
    for root, _, files in os.walk(directory):
        for filename in files:
            if filename.endswith(SKIP_EXTENSIONS):
                continue
            file_path = WindowsPath(root) / filename
            if has_par2_files(file_path):
                continue
            size = file_path.stat().st_size
            entries.append((file_path, size))

    entries.sort(key=lambda item: item[1])
    return entries


def preprocess_entries(
    entries: list[tuple[Path, int]],
) -> list[tuple[Path, int, str, str, str]]:
    if not entries:
        return []

    total_files = len(entries)
    index_width = len(str(total_files))
    max_path_len = max(len(str(path)) for path, _ in entries)
    split_sizes = [split_size(size) for _, size in entries]
    max_num_len = max(len(num_str) for num_str, _ in split_sizes)
    max_unit_len = max(len(unit_str) for _, unit_str in split_sizes)

    prepared: list[tuple[Path, int, str, str, str]] = []
    for idx, ((file_path, size), (num_str, unit_str)) in enumerate(
        zip(entries, split_sizes), start=1
    ):
        position = f"{str(idx).rjust(index_width)} / {total_files}"
        padded_path = str(file_path).ljust(max_path_len)
        padded_size = (
            f"{num_str.rjust(max_num_len)} {unit_str.ljust(max_unit_len)}"
        )
        prepared.append((file_path, size, position, padded_path, padded_size))

    return prepared


def emit_subprocess_output(result: subprocess.CompletedProcess[str]) -> None:
    combined = "\n".join(part for part in (result.stdout, result.stderr) if part)
    for line in combined.splitlines():
        cleaned = line.strip()
        if cleaned:
            print(f"  [par2] {cleaned}")


def generate_par2_for_file(
    file_path: Path, redundancy_pct: int
) -> subprocess.CompletedProcess[str]:
    par2_base = file_path.with_name(f"{file_path.name}.par2")
    return subprocess.run(
        [
            "par2",
            "create",
            "-q",
            f"-r{redundancy_pct}",
            str(par2_base),
            str(file_path),
        ],
        capture_output=True,
        text=True,
        check=True,
    )


def verify_par2_for_file(file_path: Path) -> subprocess.CompletedProcess[str]:
    par2_base = file_path.with_name(f"{file_path.name}.par2")
    return subprocess.run(
        [
            "par2",
            "verify",
            "-q",
            str(par2_base),
        ],
        capture_output=True,
        text=True,
        check=True,
    )


def verify_par2_files(
    prepared_files: list[tuple[Path, int, str, str, str]],
) -> None:
    for file_path, _, position, padded_path, padded_size in prepared_files:
        print(
            f"Verifying PAR2 [{position}] {padded_path} | {padded_size}",
            flush=True,
        )
        result = verify_par2_for_file(file_path)
        emit_subprocess_output(result)


def generate_par2_directory(directory: Path) -> None:
    if shutil.which("par2") is None:
        raise RuntimeError(
            "`par2` executable not found. Install `par2cmdline-turbo` via uv."
        )

    entries = collect_and_sort_files(directory)
    prepared_files = preprocess_entries(entries)
    if not prepared_files:
        return

    small_files = [
        item for item in prepared_files if item[1] < PARALLEL_CUTOFF_BYTES
    ]
    large_files = [
        item for item in prepared_files if item[1] >= PARALLEL_CUTOFF_BYTES
    ]

    # Stage 1: Files under PARALLEL_CUTOFF_BYTES in parallel
    if small_files:
        with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
            future_to_meta = {
                executor.submit(
                    generate_par2_for_file, file_path, REDUNDANCY_PCT
                ): (position, padded_path, padded_size)
                for file_path, _, position, padded_path, padded_size in small_files
            }
            for future in as_completed(future_to_meta):
                position, padded_path, padded_size = future_to_meta[future]
                result = future.result()
                print(
                    f"Generating PAR2 [{position}] {padded_path} | {padded_size}",
                    flush=True,
                )
                emit_subprocess_output(result)
                print()

    # Stage 2: Files at or above PARALLEL_CUTOFF_BYTES sequentially
    for file_path, _, position, padded_path, padded_size in large_files:
        print(
            f"Generating PAR2 [{position}] {padded_path} | {padded_size}",
            flush=True,
        )
        result = generate_par2_for_file(file_path, REDUNDANCY_PCT)
        emit_subprocess_output(result)
        print()

    # verify_par2_files(prepared_files)


if __name__ == "__main__":
    generate_par2_directory(TARGET_DIR)