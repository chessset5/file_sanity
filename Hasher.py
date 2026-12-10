import hashlib
import os
from pathlib import Path, WindowsPath

import blake3
from dotenv import load_dotenv

load_dotenv()

raw_target_dir = os.getenv("TARGET_DIR")
if not raw_target_dir:
    raise ValueError("TARGET_DIR is not set in .env")

TARGET_DIR = WindowsPath(raw_target_dir)
SKIP_EXTENSIONS = (".blak3", ".sha256")
BAR_WIDTH = 10


def render_bar(read_bytes: int, total_bytes: int) -> str:
    if total_bytes <= 0:
        return "=" * BAR_WIDTH
    filled = min(BAR_WIDTH, int((read_bytes / total_bytes) * BAR_WIDTH))
    return ("=" * filled).ljust(BAR_WIDTH)


def split_size(size_bytes: int) -> tuple[str, str]:
    gb_threshold = 1024**3
    if size_bytes >= gb_threshold:
        return f"{size_bytes / gb_threshold:.2f}", "GB"
    return f"{size_bytes / 1024:.2f}", "KB"


def has_both_hashes(file_path: Path) -> bool:
    filename = file_path.name
    blak3_file = file_path.with_name(f"{filename}.blak3")
    sha256_file = file_path.with_name(f"{filename}.sha256")
    return blak3_file.is_file() and sha256_file.is_file()


def collect_and_sort_files(directory: Path) -> list[tuple[Path, int]]:
    entries: list[tuple[Path, int]] = []
    for root, _, files in os.walk(directory):
        for filename in files:
            if filename.endswith(SKIP_EXTENSIONS):
                continue
            file_path = Path(root) / filename
            if has_both_hashes(file_path):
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
        padded_size = f"{num_str.rjust(max_num_len)} {unit_str.ljust(max_unit_len)}"
        prepared.append((file_path, size, position, padded_path, padded_size))

    return prepared


def hash_directory(directory: Path) -> None:
    entries = collect_and_sort_files(directory)
    prepared_files = preprocess_entries(entries)
    if not prepared_files:
        return

    for file_path, total_bytes, position, padded_path, padded_size in prepared_files:
        read_bytes = 0

        b3_hasher = blake3.blake3()
        sha256_hasher = hashlib.sha256()

        print(
            f"Hashing [{position}] {padded_path} | {padded_size} | [{render_bar(0, total_bytes)}]",
            end="\r",
            flush=True,
        )

        with open(file_path, "rb") as f:
            while chunk := f.read(65536):
                read_bytes += len(chunk)
                b3_hasher.update(chunk)
                sha256_hasher.update(chunk)
                print(
                    f"Hashing [{position}] {padded_path} | {padded_size} | [{render_bar(read_bytes, total_bytes)}]",
                    end="\r",
                    flush=True,
                )

        print(
            f"Hashing [{position}] {padded_path} | {padded_size} | [{'=' * BAR_WIDTH}] done"
        )

        filename = file_path.name
        file_path.with_name(f"{filename}.blak3").write_text(
            f"{b3_hasher.hexdigest()}  {filename}\n", encoding="utf-8"
        )
        file_path.with_name(f"{filename}.sha256").write_text(
            f"{sha256_hasher.hexdigest()}  {filename}\n", encoding="utf-8"
        )


if __name__ == "__main__":
    hash_directory(TARGET_DIR)
