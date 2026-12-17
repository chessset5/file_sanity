from pathlib import Path


def get_file_size(file_path: str | Path) -> int:
    """Return the size of a file in bytes."""
    path = Path(file_path)
    if not path.is_file():
        raise FileNotFoundError(f"File not found or not a regular file: {path}")
    return path.stat().st_size
