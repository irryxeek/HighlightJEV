"""Score frozen decisions on the second question order, keeping each starting side separate."""

from statistics import mean

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest

from . import story_contest as exp
from . import story_equal_eval, story_evidence
from . import story_recheck as re
from .local_p01_arms import check_time


def load(key):
    path = exp.locate(key)
    data = read(path / "cuts.json")
    setup = read(path / "schedule.json")
    if data["lock"] != digest(setup):
        raise ValueError("Plan not tied to preselection")
    for arm, batch in setup["requests"].items():
        if batch != [v["ids"] for v in data["trials"][arm]]:
            raise ValueError("Unscheduled review")
    q = read(exp.story_rotate.path(key[0], "novel", key[1]) / "plans.json")
    if data["answers"] != digest(q):
        raise ValueError("Changed output archive")
    return setup, data


def annotate(code, pair, examples):
    all_plans = []
    index = []
    out = {}
    for setup, data in pair:
        full = data["plans"][data["trials"]["all"][0]["edl"]]
        if not full:
            raise ValueError("No all-review baseline")
        all_plans.append(exp.story_equal.compact(full))
        original = data["plans"][data["trials"]["initial"][0]["edl"]]
        first = set(setup["requests"]["kept"][0])
        src = story_equal_eval.kept(code, original, examples)
        bank = {}
        for k, p in data["plans"].items():
            if digest(exp.story_equal.compact(p)) != k:
                raise ValueError("Wrong selected plan")
            m = story_equal_eval.score(code, p, examples, full, src)
            if p:
                selected = (
                    {i for ch in p["chapters"] for a, b in ch["rows"] for i in range(a, b + 1)}
                    if code == "P05"
                    else {x["index"] for x in p["beats"]}
                )
            else:
                selected = set()
            m["dropped"] = len(first - selected)
            bank[k] = m
        index.append(bank)
    if all_plans[0] != all_plans[1]:
        raise ValueError("Full means disagree")
    for arm in pair[0][1]["trials"]:
        samples = []
        for a, b in zip(pair[0][1]["trials"][arm], pair[1][1]["trials"][arm], strict=True):
            p, q = [data["plans"][item["edl"]] for (_, data), item in zip(pair, (a, b), strict=True)]
            score = re.compare(code, p, q)
            score.update(front=index[0][a["edl"]], back=index[1][b["edl"]], cost=[a["calls"], b["calls"]])
            samples.append(score)
        summary = dict(
            iou=mean(s.get("iou", 0) for s in samples),
            exact=mean(s.get("same", False) for s in samples),
            valid=mean(s["feasible"] for s in samples),
            n=len(samples),
            calls=[mean(s["cost"][i] for s in samples) for i in (0, 1)],
        )
        for name in ("whole", "same", "iou", "dropped", "seconds"):
            summary["vs_full" if name == "iou" else name] = [
                mean(s[side][name] for s in samples) for side in exp.SIDES
            ]
        out[arm] = dict(summary=summary, draws=samples)
    return out


def evaluate():
    exp.verify("schedule.json")
    exp.verify("cuts.json")
    for code in exp.story_choice.TASKS:
        examples = story_evidence.examples(code)
        results = {}
        for kind in exp.story_choice.ORIGINS:
            for form in exp.FORMS:
                check_time()
                pair = [load((code, kind, form, side)) for side in exp.SIDES]
                tag = kind + "_" + form
                out = annotate(code, pair, examples)
                results[tag] = out
                print(code, tag, flush=True)
                for arm, item in out.items():
                    s = item["summary"]
                    print(arm, s["calls"], round(s["iou"] * 100, 3), s["whole"], s["dropped"], s["same"])
        save(
            exp.ROOT / code / "diagnosis.json",
            dict(
                official=False,
                examples=digest(examples),
                plans=digest(read(exp.ROOT / "cuts.json")),
                results=results,
            ),
        )


if __name__ == "__main__":
    evaluate()
