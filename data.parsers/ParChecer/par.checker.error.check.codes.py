"""
Reads .parchecker.errored and collects a set of all line-3 error codes encountered.
"""

from pathlib import Path, WindowsPath

WS: WindowsPath = WindowsPath(__file__).parents[2]
DATA_DIR: WindowsPath = WS / "data"

ERRORED_FILE: WindowsPath = DATA_DIR / "ParChecker" / ".parchecker.errored"

PARSER_ERROR_FILE: WindowsPath = DATA_DIR / "ParChecker.parser" / ".processed.errors"

for f in [ERRORED_FILE, PARSER_ERROR_FILE]:
    f.parent.mkdir(parents=True, exist_ok=True)


def extract_error_codes(errored_path: Path) -> set[str]:
    """Return a set of all line-3 error codes from formatted error blocks."""
    if not errored_path.is_file():
        raise FileNotFoundError(f"Error log not found: {errored_path}")

    codes: set[str] = set()
    in_fence = False
    block_line_index = 0

    with open(errored_path, mode="r", encoding="utf-8") as rf:
        for raw_line in rf:
            line = raw_line.rstrip("\r\n")

            if line.strip().startswith("```"):
                in_fence = not in_fence
                continue

            if in_fence:
                continue

            if not line.strip():
                block_line_index = 0
                continue

            block_line_index += 1
            if block_line_index == 3:
                codes.add(line.strip())

    return codes


def main() -> None:
    error_codes = extract_error_codes(ERRORED_FILE)

    if not error_codes:
        print("No error codes found.")
        return

    print("Unique error codes encountered:")
    for code in sorted(
        error_codes,
        key=lambda c: (
            not c.lstrip("-").isdigit(),
            int(c) if c.lstrip("-").isdigit() else 0,
            c,
        ),
    ):
        print(code)


if __name__ == "__main__":
    main()
