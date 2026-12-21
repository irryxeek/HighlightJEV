"""Use local Whisper on the three authorized sources, without accessing evaluation materials."""

import os
import json
from pathlib import Path

from agenticvs_transfer import transcribe

from .access import CATALOG, check_file, first_three

DATA = Path(os.environ.get("JEV_DATA_ROOT", os.path.expanduser("~/.local/share/highlightjev")) + "/FrontierCutBench")
OUTPUT = DATA.parent / "jev_frontiercut_official_pilot_v1"


def sources():
    by_code = {}
    for key, rel, meta in first_three(json.loads(CATALOG.read_text()), "en"):
        source = DATA / rel
        if check_file(DATA, DATA / "tasks/en" / key, meta) != "ok":
            raise ValueError("Unverified source " + key)
        if rel.endswith(".mp4"):
            by_code[key[:3]] = source
    yield from ((k, by_code[k]) for k in ("P05", "P08", "P01"))


if __name__ == "__main__":
    transcribe.ROOT = OUTPUT
    transcribe.sources = sources
    transcribe.main()
