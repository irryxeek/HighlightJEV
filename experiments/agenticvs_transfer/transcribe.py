"""Transcribe original audio once. No annotations, titles, or metadata for scoring."""

import os
import json
import subprocess
import time

from agenticvs_transfer.media import ROOT, sources
from faster_whisper import BatchedInferencePipeline, WhisperModel

MODEL = os.environ.get("JEV_AUX_ROOT", os.path.expanduser("~/.local/share/highlightjev/auxiliary")) + "/svhighlights/videoarm/whisper_large_v3"


def main():
    model = BatchedInferencePipeline(
        model=WhisperModel(MODEL, device="cuda", compute_type="float16", local_files_only=True, cpu_threads=4)
    )
    for key, path in sources():
        target = ROOT / "words" / (key + ".json")
        if target.exists():
            continue
        start = time.monotonic()
        has_audio = subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-select_streams",
                "a",
                "-show_entries",
                "stream=index",
                "-of",
                "csv=p=0",
                str(path),
            ]
        ).strip()
        words, lang = [], None
        if has_audio:
            chunks, info = model.transcribe(
                str(path),
                beam_size=1,
                batch_size=12,
                vad_filter=True,
                word_timestamps=True,
                condition_on_previous_text=False,
            )
            lang = info.language
            for chunk in chunks:
                words.extend([w.start, w.end, w.word] for w in chunk.words or [])
        elapsed = time.monotonic() - start
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(".part")
        tmp.write_text(
            json.dumps(
                dict(lang=lang, has_audio=bool(has_audio), words=words, seconds=elapsed),
                ensure_ascii=False,
                allow_nan=False,
            )
        )
        tmp.rename(target)
        print(key, lang, len(words), round(elapsed, 2), flush=True)


if __name__ == "__main__":
    main()
