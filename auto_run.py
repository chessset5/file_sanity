import subprocess
import time
from pathlib import Path, WindowsPath
from typing import cast

WS: WindowsPath = WindowsPath(__file__).parent


HASH_DATA_DIR: WindowsPath = WS / "data" / "HashChecker"
HASH_HISTORY_FILE: WindowsPath = HASH_DATA_DIR / ".checker.checked"
HASH_ADDED_FILE: WindowsPath = HASH_DATA_DIR / ".checker.added"
HASH_MISSING_FILE: WindowsPath = HASH_DATA_DIR / ".checker.missmatch.csv"
HASH_FILE_CACHE_FILE: WindowsPath = HASH_DATA_DIR / ".checker.files.csv"

PAR_DATA_DIR: WindowsPath = WS / "data" / "ParChecker"
PAR_HISTORY_FILE: WindowsPath = PAR_DATA_DIR / ".parchecker.checked"
PAR_ADDED_FILE: WindowsPath = PAR_DATA_DIR / ".parchecker.added"
PAR_ERRORED_FILE: WindowsPath = PAR_DATA_DIR / ".parchecker.errored"
PAR_FILE_CACHE_FILE: WindowsPath = PAR_DATA_DIR / ".parchecker.files.csv"


from extras.formatter.time import format_duration
from extras.get_env import get_env_val
from extras.pushover import can_send, send_pushover_notification
from extras.time import get_local_datetime_ns, get_utc_datetime_ns
from HashChecker import main as hasher_main
from ParChecker import main as par_main
from Parsers.HashChecker.MoveErroredHashes import HASHER_MISSMATCHED_FILE
from Parsers.HashChecker.MoveErroredHashes import main as hash_error_move_main
from Parsers.ParChecer.LoadErrorFile import main as par_error_load_main
from Parsers.ParChecer.MoveErroredPars import main as par_error_move_main


def get_target_dir() -> Path:
    v = get_env_val("TARGET_DIR")
    p = Path(cast(str, v))
    return p


def get_backup_dir() -> Path:
    v = get_env_val("BACKUP_DIR")
    p = Path(cast(str, v))
    return p


def copy_via_teracopy(from_dir: Path, to_dir: Path) -> None:
    sf = str(from_dir)
    st = str(to_dir)
    subprocess.Popen(
        ["TeraCopy.exe", "Copy", sf, st, "/SkipAll"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP,
        close_fds=True,
    )


def clear_errors():
    # cleanup errored files
    for zf in [PAR_ERRORED_FILE, HASH_MISSING_FILE]:
        zero_file: list[Path] = []
        zero_file.append(zf)
        for f in zf.parent.iterdir():
            if f.name.endswith("0") and f.name.startswith(zf.name):
                zero_file.append(f)
        for f in zero_file:
            if f.exists():
                txt = f.read_text().strip()
                if not txt:
                    f.unlink()


def main():
    print("running AutoScript")

    if PAR_ERRORED_FILE.exists():
        rename = True
        new_name = PAR_ERRORED_FILE.name + "0"
        while rename:
            if PAR_ERRORED_FILE.with_name(new_name).exists():
                new_name += "0"
            else:
                PAR_ERRORED_FILE.rename(PAR_ERRORED_FILE.with_name(new_name))
                rename = False
    par_main()
    if PAR_ERRORED_FILE.exists():
        par_error_load_main()
        par_error_move_main()
    par_main()

    if HASH_MISSING_FILE.exists():
        rename = True
        new_name = HASH_MISSING_FILE.name + "0"
        while rename:
            if HASH_MISSING_FILE.with_name(new_name).exists():
                new_name += "0"
            else:
                HASH_MISSING_FILE.rename(HASH_MISSING_FILE.with_name(new_name))
                rename = False
    hasher_main()
    if HASHER_MISSMATCHED_FILE.exists():
        hash_error_move_main()
    hasher_main()

    target_dir = get_target_dir()
    backup_root = get_backup_dir()
    copy_via_teracopy(target_dir, backup_root)


def run():
    start = time.monotonic()
    start_local = get_local_datetime_ns()
    start_global = get_utc_datetime_ns()

    msg_e = ""
    try:
        main()
        clear_errors()
    except Exception as e:
        msg_e = str(e)

    end = time.monotonic() - start
    duration = format_duration(end)
    end_local = get_local_datetime_ns()
    end_global = get_utc_datetime_ns()

    msg: str = (
        f"{Path(__file__).name} completed in {duration}\n"
        + "Files sent to TeraCopy"
        + f"Started at {start_local} ({start_global})\n"
        + f"Ended at {end_local} ({end_global})\n"
    ) + msg_e

    if can_send():
        send_pushover_notification(
            message=msg, title="Script Complete", priority=1 if msg_e else 0
        )


if __name__ == "__main__":
    run()
