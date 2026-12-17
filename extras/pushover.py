import sys
from pathlib import Path
from typing import Any

import requests

# Adjust .parents[1] to match how many levels deep this file is from the workspace root
WORKSPACE_ROOT: Path = Path(__file__).resolve().parents[1]
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

from extras.get_env import get_env_val  # noqa: E402

PUSHOVER_API_URL = "https://api.pushover.net/1/messages.json"


def can_send() -> bool:
    token_env_key: str = "PUSHOVER_APP_TOKEN"
    user_env_key: str = "PUSHOVER_USER_KEY"
    try:
        app_token = get_env_val(token_env_key)
        user_key = get_env_val(user_env_key)
    except ValueError:
        return False
    return True


def send_pushover_notification(
    message: str,
    *,
    title: str | None = None,
    priority: int = 0,
    device: str | None = None,
    sound: str | None = None,
    url: str | None = None,
    url_title: str | None = None,
    retry: int | None = None,
    expire: int | None = None,
    token_env_key: str = "PUSHOVER_APP_TOKEN",
    user_env_key: str = "PUSHOVER_USER_KEY",
    timeout: float = 10.0,
) -> dict[str, Any]:
    """Send a Pushover notification using credentials loaded via get_env_val."""
    if not message or not message.strip():
        raise ValueError("Notification 'message' cannot be empty.")

    app_token = get_env_val(token_env_key)
    user_key = get_env_val(user_env_key)

    if not app_token:
        raise RuntimeError(f"Missing required environment value: {token_env_key}")
    if not user_key:
        raise RuntimeError(f"Missing required environment value: {user_env_key}")

    if priority not in (-2, -1, 0, 1, 2):
        raise ValueError("Priority must be an integer between -2 and 2.")

    payload: dict[str, Any] = {
        "token": app_token,
        "user": user_key,
        "message": message,
        "priority": priority,
    }

    # Pushover requires 'retry' (>= 30s) and 'expire' (up to 86400s) for priority 2
    if priority == 2:
        if retry is None or expire is None:
            raise ValueError(
                "Both 'retry' and 'expire' (in seconds) are required when priority=2."
            )
        payload["retry"] = retry
        payload["expire"] = expire

    optional_fields = {
        "title": title,
        "device": device,
        "sound": sound,
        "url": url,
        "url_title": url_title,
    }
    for key, val in optional_fields.items():
        if val is not None:
            payload[key] = val

    response = requests.post(PUSHOVER_API_URL, data=payload, timeout=timeout)
    response.raise_for_status()

    result: dict[str, Any] = response.json()
    if result.get("status") != 1:
        errors = result.get("errors", ["Unknown Pushover API error"])
        raise RuntimeError(f"Pushover API rejected request: {', '.join(errors)}")

    return result
