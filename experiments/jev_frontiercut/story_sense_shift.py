"""Descriptive context sensitivity. No probability threshold, rescore or replacement."""

from statistics import mean, median

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import story_sense as job
from . import story_sense_control as control


def margin(record, kind):
    # In both display orders positive means keep the second underlying candidate.
    # "overlap" asks which one to exclude, so invert its sign.
    p, q = (x[kind] for x in record["probs"])
    u, v = p["B"] - p["A"], q["A"] - q["B"]
    if kind == "overlap":
        u, v = -u, -v
    return dict(second=(u + v) / 2, by_order=[u, v], skip=(p["skip"] + q["skip"]) / 2)


def contrast(x, y, kind):
    if (
        x["choices"] != y["choices"]
        or x["goal"] != y["goal"]
        or x["retained"] == y["retained"]
        or (x["answer"], y["answer"]) != (1, 0)
    ):
        raise ValueError("Only compare fixed candidates with opposite retained context")
    a, b = [margin(v, kind) for v in (x, y)]
    return dict(
        first=a,
        second=b,
        shift=a["second"] - b["second"],
        sign_change=a["second"] > 0 > b["second"],
        both_orders=all(u > v for u, v in zip(a["by_order"], b["by_order"], strict=True)),
    )


def run():
    answers = read(control.ROOT / "answers.json")
    data = read(control.ROOT / "results.json")
    if data["answers"] != digest(answers):
        raise ValueError("Changed answers")
    inputs = data["rows"]
    out = {}
    for kind in job.STEMS:
        cases = {
            k[:-2]: contrast(row, inputs[k[:-1] + "1"], kind) for k, row in inputs.items() if k.endswith("-0")
        }
        values = list(cases.values())
        shifts = [v["shift"] for v in values]
        count = dict(
            direction=sum(x > 0 for x in shifts),
            both_orders=sum(v["both_orders"] for v in values),
            sign_change=sum(v["sign_change"] for v in values),
            median_shift=median(shifts),
            mean_skip=mean(x[label]["skip"] for x in values for label in ("first", "second")),
        )
        out[kind] = dict(cases=cases, stats=count)
        print(kind, count)
        print(
            [
                (k, *[round(100 * v[label]["second"], 2) for label in ("first", "second")])
                for k, v in cases.items()
            ]
        )
    result = dict(
        official=False, diagnostic_only=True, program=file_digest(__file__), source=digest(data), methods=out
    )
    save(control.ROOT / "movement.json", result)
    return result


if __name__ == "__main__":
    run()
