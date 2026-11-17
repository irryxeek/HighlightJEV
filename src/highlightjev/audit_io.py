"""Read interrupted experiment logs without repairing or discarding source bytes."""

import json
from pathlib import Path


def ledger_rows(path):
    """Accept an unterminated malformed final row only, and report it separately."""
    lines = Path(path).read_bytes().splitlines(keepends=True)
    rows, torn = [], None
    for index, line in enumerate(lines):
        try:
            row = json.loads(line)
        except (json.JSONDecodeError, UnicodeDecodeError):
            if index != len(lines) - 1 or line.endswith(b"\n"):
                raise ValueError("Interior or terminated malformed ledger row") from None
            torn = {"path": str(path), "line": index + 1, "bytes": len(line),
                    "policy": "original bytes retained; no successful answer fabricated"}
            continue
        if not isinstance(row, dict):
            raise ValueError("Expected a ledger object")
        rows.append(row)
    return rows, torn
