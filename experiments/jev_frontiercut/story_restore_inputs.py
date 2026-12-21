"""Audit the text Valen actually receives. Processor only, no model weights or network."""

import os
from pathlib import Path

from sv_joint_visible.replay import save

from highlightjev.contracts import digest, file_digest
from highlightjev.valen_score import load_processor

from . import story_restore as job


def native(state, anonymous):
    body = []
    for i, part in enumerate(state["messages"][0]["content"]):
        if part["type"] == "image_url":
            body.append(dict(type="image", path=f"image_{i}.png" if anonymous else part["image_url"]["url"]))
        else:
            body.append(part)
    return [dict(role="user", content=body)]


def validate(processor, state, frames):
    clear, anon = [
        processor.apply_chat_template(native(state, flag), tokenize=False, add_generation_prompt=False)
        for flag in (False, True)
    ]
    if (
        clear != anon
        or any(frame["path"] in clear for frame in frames)
        or clear.count("<|image_pad|>") != len(frames)
    ):
        raise ValueError("Image path leakage or missing image markers")
    return digest(clear)


def main():
    job.check_time()
    model = Path(os.environ["HIGHLIGHTJEV_VALEN_PATH"])
    processor = load_processor(model)
    checked = {}
    for code in job.axes.task.prev.CODES:
        obs = job.inputs(code)
        rows = []
        for slot in job.positions(len(obs)):
            job.check_time()
            for order in job.ask.ORDERS:
                state, frames = job.ask.packet(job.BRIEF, obs, slot, order)
                rows.append(validate(processor, state, frames))
        checked[code] = rows
        print(code, len(rows), "path substitution checks passed")
    save(
        job.ROOT / "input_audit.json",
        dict(
            implementation=file_digest(__file__),
            template=file_digest(model / "chat_template.jinja"),
            texts=checked,
        ),
    )


if __name__ == "__main__":
    main()
