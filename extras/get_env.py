import os
from pathlib import WindowsPath
from typing import Any, cast

from dotenv import load_dotenv

WS: WindowsPath = WindowsPath(__file__).parents[1]


env_loaded = False
truthy: set[str] = {"1", "true", "on", "yes"}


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
