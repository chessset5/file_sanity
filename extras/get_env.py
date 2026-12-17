import os
from pathlib import WindowsPath
from typing import Any

from dotenv import load_dotenv

WS: WindowsPath = WindowsPath(__file__).parents[1]


env_loaded = False


def get_env_val(value: str, default: Any | None = None):
    global env_loaded
    if not env_loaded:
        load_dotenv(dotenv_path=WS / ".env")
        env_loaded = True
    target: str | None = os.getenv(value)
    if not target and default is None:
        raise ValueError(f"{value} is not set in the .env file.")
    if not target and default is not None:
        target = default
    return target
