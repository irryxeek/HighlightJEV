"""Hold branch score distributions fixed and test chapter assignment and film position priors."""

import argparse
import math
from statistics import mean
from types import FunctionType

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import p08_edit, pilot
from . import story_allocate as model
from . import story_choice as choice
from . import story_cues as cues
from . import story_null as controls
from .local_p01_arms import check_time
from .p08_edit import _evidence


# Frozen dynamic program with independently switchable location penalty and endpoint gate.
def _sequence(rows, arc, hard, soft):
    """Keep the best path by beat and conservative whole-second duration.

    At a fixed source position the only predecessor with a continuity advantage is
    the immediately preceding excerpt. Retain its paths separately. Integer ceiling
    per beat reserves time for output rounding. Check actual time again at the end.
    """
    timeline = rows[-1]["end"]
    best = [{} for _ in range(len(arc) + 1)]
    best[0][0] = (0.0, ())
    prev = [{} for _ in best]
    for i, row in enumerate(rows):
        nxt = [{} for _ in best]
        story = _evidence(row, "story")
        if story < 0 and row["scores"]["story"]["no"] >= row["scores"]["story"]["unclear"]:
            prev = nxt
            continue
        position = (row["start"] + row["end"]) / (2 * timeline)
        length = math.ceil(row["end"] - row["start"])
        contiguous = i > 0 and row["start"] == rows[i - 1]["end"]
        qual = 0.45 * _evidence(row, "playable") + 0.25 * story
        for j, roles in enumerate(arc):
            # Constrain the first and final beats to the film's opening and final acts.
            if hard and ((j == 0 and position > 0.30) or (j == len(arc) - 1 and position < 0.75)):
                continue
            role = max(roles, key=lambda r: _evidence(row, r))
            value = _evidence(row, role) + qual - (abs(position - j / (len(arc) - 1)) if soft else 0)
            for cost, (score, path) in best[j].items():
                if cost + length > 299:
                    continue
                if contiguous and cost in prev[j]:
                    local_score, local_path = prev[j][cost]
                    if local_score + 0.24 > score:
                        score, path = local_score + 0.24, local_path
                nxt[j + 1][cost + length] = (score + value, path + ((i, role),))
        for j, states in enumerate(nxt):
            for cost, node in states.items():
                if cost not in best[j] or node[0] > best[j][cost][0]:
                    best[j][cost] = node
        prev = nxt
    feasible = [
        (score, path)
        for score, path in best[-1].values()
        if sum(rows[i]["end"] - rows[i]["start"] for i, _ in path) >= 181
    ]
    return max(feasible, default=(None, ()))[1]


def picker(code, variant):
    if code == "P05" and variant == "lexicon_free":
        return cues.editor("none")
    if code != "P08" or variant not in ("both", "soft", "hard", "no_prior"):
        raise ValueError("No matching policy")
    hard = variant in ("both", "hard")
    soft = variant in ("both", "soft")

    def get_path(rows, arc):
        return _sequence(rows, arc, hard, soft)

    pick = p08_edit.pick
    return FunctionType(pick.__code__, {**pick.__globals__, "_sequence": get_path}, pick.__name__)


def assign(code, rows, targets):
    roles = controls.ROLE_ORDER[code]
    if set(targets) != set(roles) or not rows:
        raise ValueError("Invalid role map")
    result = [{**r, "scores": dict(r["scores"])} for r in rows]
    for k in roles:
        if len(targets[k]) != len(rows) or not all(math.isfinite(x) for x in targets[k]):
            raise ValueError("Incomplete ranking")
        old = sorted(range(len(rows)), key=lambda i: (-choice.value(code, rows[i]["scores"][k]), i))
        order = sorted(range(len(rows)), key=lambda i: (-targets[k][i], i))
        for i, j in zip(order, old, strict=True):
            result[i]["scores"][k] = rows[j]["scores"][k]
    return result


def transform(code, rows, answers, prior):
    roles = controls.ROLE_ORDER[code]
    values = [{k: choice.value(code, r["scores"][k]) for k in roles} for r in rows]
    centered = {k: [row[k] - mean(row.values()) for row in values] for k in roles}
    scores = {k: [x["mean"][k] for x in answers] for k in roles}
    first = {k: [x["rounds"][0][k] for x in answers] for k in roles}
    wrong = {k: scores[roles[(i + 1) % len(roles)]] for i, k in enumerate(roles)}
    margin = {k: [x["mean"][k] - max(x["mean"][b] for b in roles if k != b) for x in answers] for k in roles}
    single = [
        dict(
            r,
            scores={
                **r["scores"],
                **{k: rows[prior["permutations"]["single"][k][i]]["scores"][k] for k in roles},
            },
        )
        for i, r in enumerate(rows)
    ]
    out = dict(manual=rows, constant=controls.change(rows, roles, "mean", 0), single=single)
    for label, score in dict(
        centered=centered, first=first, joint=scores, margin=margin, wrong=wrong
    ).items():
        out[label] = assign(code, rows, score)
    return out


def plan(code):
    root = model.ROOT / code
    obs = read(root / "inputs.json")
    ans = read(root / "answers.json")
    matter = read(choice.DEST / code / "inputs.json")
    old = read(choice.DEST / code / "plans.json")
    baseline = pilot.ROOT / code / "scores.json"
    if (
        file_digest(model.PROTOCOL) != obs["protocol"]
        or ans["seal"] != digest(obs)
        or obs["observations"] != matter["observations"]
        or old["inputs"] != digest(matter)
        or file_digest(baseline) != matter["prior"]["manual"]
    ):
        raise ValueError("Changed manifest")
    rows = read(baseline)["rows"]
    raw = ans["rows"]
    if len(rows) != len(raw) or any(i != r["index"] for i, r in enumerate(raw)):
        raise ValueError("Mismatched candidates")
    counterfactual = transform(code, rows, raw, old)
    variants = ("both", "soft", "hard", "no_prior") if code == "P08" else ("lexicon_free",)
    expected = read(controls.ROOT / code / "plans.json")["trials"]["mean"][0]
    for k in ["manual", "single", "constant"]:
        baseline = expected if k == "constant" else controls.fields(old["plans"][k])
        if controls.fields(choice.TASKS[code].pick(counterfactual[k])) != baseline:
            raise ValueError("Original role attribution drift")
    results = {}
    for v in variants:
        results[v] = {}
        for name, changed in counterfactual.items():
            check_time()
            decision = picker(code, v)(changed)
            if code == "P08" and v == "both" and decision != p08_edit.pick(changed):
                raise ValueError("Movie scheduler drift")
            if code == "P05" and name in ("constant", "manual", "single"):
                col = "mean" if name == "constant" else name
                if decision != read(cues.ROOT / "all.json")["plans"]["none_" + col]:
                    raise ValueError("Interview scheduler drift")
            results[v][name] = decision
    full = dict(
        answers=digest(ans),
        roles=digest(rows),
        old=digest(old),
        editor=file_digest(__file__),
        variants=results,
    )
    save(root / "all.json", full)
    save(
        root / "plans.json",
        dict(inputs=digest(full), plans={k: results[variants[0]][k] for k in ("joint", "centered")}),
    )
    print(code, len(results), len(counterfactual), flush=True)


def checked(code):
    root = model.ROOT / code
    data = read(root / "all.json")
    answer = read(root / "answers.json")
    subset = read(root / "plans.json")
    if (
        data["answers"] != digest(answer)
        or data["editor"] != file_digest(__file__)
        or digest(data) != subset["inputs"]
        or subset["plans"] != {k: next(iter(data["variants"].values()))[k] for k in ("joint", "centered")}
    ):
        raise ValueError("Archive changed")
    return data, answer, subset["plans"]


def evaluate(code):
    from .story_evidence import examples, trace

    data, answer, _ = checked(code)
    labels = examples(code)
    cue = list(labels)[-1]
    outcome = {}
    for variant, results in data["variants"].items():
        outcome[variant] = {}
        for label, result in results.items():
            pick = result["cuts"]
            if code == "P05":
                row = cues.measure(result, labels)
                values = (round(row["fraction"] * 100, 2), row["whole"], row["paired"])
            else:
                stats = trace(pick, labels)
                row = dict(
                    seconds=result["duration"],
                    number=len(pick),
                    whole=len(stats["complete"]),
                    closing=cue in stats["complete"],
                    evidence=stats,
                )
                values = (row["whole"], int(row["closing"]), row["number"])
            outcome[variant][label] = row
            print(code, variant, label, round(row["seconds"], 2), *values, flush=True)
    rs = answer["rows"]
    stability = dict(
        rows=len(rs),
        consistent=sum(len(set(r["picks"])) == 1 for r in rs),
        same_slot=sum(len(set(r["slot"])) == 1 for r in rs),
        first_slot=sum(r["slot"].count(0) for r in rs),
        prompts=sum(len(r["slot"]) for r in rs),
        unique_modes=sum(len(set(r["picks"])) for r in rs) / len(rs),
    )
    save(
        model.ROOT / code / "report.json",
        dict(
            official=False, labels=digest(labels), inputs=digest(data), stability=stability, results=outcome
        ),
    )
    print(code, stability, flush=True)


def export(code):
    root = model.ROOT / code
    _, _, plans = checked(code)
    src, *_ = pilot.inputs(code)
    reuse = [choice.DEST / code, choice.DEST.parent / "boundary" / code, choice.DEST.parent / "join" / code]
    if code == "P05":
        reuse.extend([cues.ROOT, choice.DEST.parent / "beats" / code])
    choice.export(code, src, plans, root, reuse=reuse)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode", choices=["plan", "evaluate", "export"])
    p.add_argument("--tasks", nargs="+", choices=choice.TASKS, default=list(choice.TASKS))
    arg = p.parse_args()
    for task in arg.tasks:
        check_time()
        {"plan": plan, "evaluate": evaluate, "export": export}[arg.mode](task)
