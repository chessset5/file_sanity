"""
Loads .parchecker.errored into a list of ErrorRecord objects, keeping each
field as a separate attribute and providing a string formatter for writing.
"""

from dataclasses import dataclass
from pathlib import Path, WindowsPath

WS: WindowsPath = WindowsPath(__file__).parents[2]
DATA_DIR: WindowsPath = WS / "data"

ERRORED_FILE: WindowsPath = DATA_DIR / "ParChecker" / ".parchecker.errored"

PARSER_ERROR_FILE: WindowsPath = DATA_DIR / "ParChecker.parser" / ".processed.errors"

for f in [ERRORED_FILE, PARSER_ERROR_FILE]:
    f.parent.mkdir(parents=True, exist_ok=True)

@dataclass
class ErrorRecord:
    """Represents a single logged error entry from .parchecker.errored."""

    timestamp: str
    file_path: str
    error_code: str
    error_output: str

    def to_block(self) -> str:
        """Format the record back into a complete log block with trailing blank line."""
        cleaned_msg = self.error_output.strip() or "(no error output captured)"
        return (
            f"{self.timestamp}\n"
            f"{self.file_path}\n"
            f"{self.error_code}\n"
            f"```\n"
            f"{cleaned_msg}\n"
            f"```\n\n"
        )


def load_error_records(errored_path: Path) -> list[ErrorRecord]:
    """Parse formatted error blocks into a list of ErrorRecord objects."""
    if not errored_path.is_file():
        raise FileNotFoundError(f"Error log not found: {errored_path}")

    records: list[ErrorRecord] = []
    header_lines: list[str] = []
    output_lines: list[str] = []
    in_fence = False

    with open(errored_path, mode="r", encoding="utf-8") as rf:
        for raw_line in rf:
            line = raw_line.rstrip("\r\n")

            if line.strip().startswith("```"):
                if not in_fence:
                    in_fence = True
                    output_lines = []
                else:
                    in_fence = False
                    if len(header_lines) >= 3:
                        records.append(
                            ErrorRecord(
                                timestamp=header_lines[0],
                                file_path=header_lines[1],
                                error_code=header_lines[2],
                                error_output="\n".join(output_lines).strip(),
                            )
                        )
                    header_lines = []
                    output_lines = []
                continue

            if in_fence:
                output_lines.append(line)
                continue

            if not line.strip():
                continue

            header_lines.append(line)

    return records


def write_error_records(output_path: Path, records: list[ErrorRecord]) -> None:
    """Write a list of ErrorRecord objects out to a file."""
    with open(output_path, mode="w", encoding="utf-8") as wf:
        for record in records:
            wf.write(record.to_block())


def main() -> None:
    records = load_error_records(ERRORED_FILE)
    print(f"Loaded {len(records)} error record(s).")

    with open(file=PARSER_ERROR_FILE, mode="a", encoding="utf-8") as af:
        for rec in records:
            # print(f"[{rec.timestamp}] code={rec.error_code} -> {rec.file_path}")
            # Example: write rec.to_block() out when filtering or re-saving records:
            # print(rec.to_block(), end="")
            if int(rec.error_code) == 1:
                af.write(rec.to_block())


if __name__ == "__main__":
    main()
