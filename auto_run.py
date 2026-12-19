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
    return Path(cast(str, get_env_val("TARGET_DIR"))).expanduser().resolve()


def get_backup_dir() -> Path:
    return Path(cast(str, get_env_val("BACKUP_DIR"))).expanduser().resolve()


def copy_via_teracopy(from_dir: Path, to_dir: Path) -> None:
    dir: Path = from_dir if from_dir.is_dir() else from_dir.parent
    subprocess.Popen(
        ["TeraCopy.exe", "Copy", str(dir), to_dir, "/SkipAll"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP,
        close_fds=True,
    )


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


if __name__ == "__main__":
    start = time.monotonic()
    start_local = get_local_datetime_ns()
    start_global = get_utc_datetime_ns()

    msg_e = ""
    try:
        main()
    except Exception as e:
        msg_e = str(e)

    end = time.monotonic() - start
    duration = format_duration(end)
    end_local = get_local_datetime_ns()
    end_global = get_utc_datetime_ns()

    msg: str = (
        f"{Path(__file__).name} completed in {duration}\n"
        + f"Started at {start_local} ({start_global})\n"
        + f"Ended at {end_local} ({end_global})\n"
    ) + msg_e

    if can_send():
        send_pushover_notification(
            message=msg,
            title="Script Complete",
            priority=2 if msg_e else 0,
        )
