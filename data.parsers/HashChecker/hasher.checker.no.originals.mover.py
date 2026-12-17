import csv
import shutil
import sys
from pathlib import Path
from typing import cast

ws: Path = Path(__file__).parents[2]

checked_file: Path = ws / "data" / "HashChecker" / ".checker.checked"
files_file: Path = ws / "data" / "HashChecker" / ".checker.files.csv"

data_dir: Path = ws / "data" / "file_compare"
data_dir.mkdir(parents=True, exist_ok=True)

HASH_EXTENSIONS = (".blak3", ".sha256")

# Adjust .parents[1] to match how many levels deep this file is from the workspace root
WORKSPACE_ROOT: Path = ws
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

from extras.formatter.time import format_duration
from extras.get_env import get_env_val
from extras.pushover import can_send, send_pushover_notification
from extras.time import get_local_datetime_ns, get_utc_datetime_ns


def get_target_dir() -> Path:
    target = "BAD_TARGET_DIR"
    return Path(cast(str, (get_env_val(target)))).expanduser().resolve()


def main():
    ch_files: list[str] = []
    with open(file=checked_file, mode="r", encoding="utf-8") as rf:
        ch_files = [l.strip() for l in rf]

    f_files: list[str] = []
    with open(file=files_file, mode="r", encoding="utf-8") as rf:
        reader = csv.reader(rf)
        for row in reader:
            if not row:
                continue
            if len(row) < 2:
                raise ValueError(f"Expected 4 columns, got {len(row)}: {row}")

            file_path, size = (col.strip() for col in row[:2])

            if file_path.endswith(HASH_EXTENSIONS):
                for ext in HASH_EXTENSIONS:
                    if file_path.endswith(ext):
                        o_path = file_path.removesuffix(ext)
                        if not Path(o_path).exists():
                            f_files.append(file_path)

    print(len(ch_files))
    print(len(f_files))

    with open(file=data_dir / ".no.originals.txt", mode="w", encoding="utf-8") as wf:
        wf.writelines(f + "\n" for f in f_files)

    move_dir = get_target_dir()
    move_dir.mkdir(parents=True, exist_ok=True)

    for f in f_files:
        tp = Path(f)
        if tp.exists():
            shutil.move(tp, move_dir)


if __name__ == "__main__":
    main()
