"""Compare the stability of two single-call layouts after the edits are frozen."""

import argparse
from statistics import mean

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import story_choice, story_equal_eval, story_evidence, story_rotate
from . import story_recheck as re
from .local_p01_arms import check_time


def compare(code, plans, answers, form, examples):
    keys = [form + "_" + k for k in ("front", "back")]
    a, b = [plans["plans"][key]["plan"] for key in keys]
    fixed = [x["cost"] for x in answers.values()]
    for key in ("calls", "questions", "visual_tokens"):
        if len({x[key] for x in fixed}) != 1:
            raise ValueError("Different call or frame count")
    if len({tuple(sorted(x["order"])) for x in answers.values()}) != 1:
        raise ValueError("Different question set")
    stats = story_rotate.stability(answers, form)
    reference = [sorted(story_equal_eval.kept(code, p, examples)) for p in (a, b)]
    same = set(reference[0]) & set(reference[1])
    costs = [answers[k]["cost"] for k in keys]
    return dict(
        **stats,
        timelines=re.compare(code, a, b),
        hits=reference,
        common=sorted(same),
        costs=costs,
        mean_forward=mean(c["forward_s"] for c in costs),
        mean_elapsed=mean(c["elapsed_s"] for c in costs),
    )


def audit(base):
    if base == "novel" and not story_rotate.gate():
        raise ValueError("Primary gate closed")
    frozen = {
        (code, kind): story_rotate.verified(code, base, kind)
        for code in story_choice.TASKS
        for kind in story_choice.ORIGINS
    }
    examples = {code: story_evidence.examples(code) for code in story_choice.TASKS}
    results = {}
    for (code, kind), (plans, answers) in frozen.items():
        check_time()
        detail = {}
        for form in ("fixed", "rotate"):
            metrics = compare(code, plans, answers, form, examples[code])
            detail[form] = metrics
            print(
                base,
                code,
                kind,
                form,
                metrics["flips"],
                metrics["n"],
                round(100 * metrics["mae"], 3),
                round(100 * metrics["timelines"].get("iou", -1), 3),
                [len(x) for x in metrics["hits"]],
                len(metrics["common"]),
                [c["logical_tokens"] for c in metrics["costs"]],
                round(metrics["mean_forward"], 3),
                round(metrics["mean_elapsed"], 3),
            )
        policy = read(story_rotate.path(code, base, kind) / "inputs.json")
        results[code + "_" + kind] = dict(source=digest(plans), orders=policy["order"], metrics=detail)
    save(
        story_rotate.ROOT / base / "diagnosis.json",
        dict(
            protocol=file_digest(story_rotate.PROTOCOL),
            official=False,
            examples=digest(examples),
            scope="stability on two development timelines",
            results=results,
        ),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", choices=["initial", "novel"])
    audit(parser.parse_args().base)
