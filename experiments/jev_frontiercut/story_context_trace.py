"""Post-selection speech-location diagnostics. Count repeated references separately from usage."""

from pathlib import Path
from statistics import fmean

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import story_context as job
from . import story_context_plan as plan
from . import story_evidence

PROTOCOL = Path(__file__).with_name("story_context_trace_1221.md")
CATS = ("inside", "near", "extra", "partial", "none")


def positions(words, start, end):
    return {i for i, (a, b, _) in enumerate(words) if start <= (a + b) / 2 < end}


def layer(marks, inside, close, additional):
    if inside & close or inside & additional or close & additional:
        raise ValueError("Overlapping context")
    evidence = {
        "inside": [k for k, s in marks.items() if s & inside],
        "near": [k for k, s in marks.items() if s & close],
        "extra": [k for k, s in marks.items() if s and s <= additional],
        "partial": [k for k, s in marks.items() if s & additional and not s <= additional],
        "none": [],
    }
    return next((k for k in CATS if evidence[k]), "none"), evidence


def active(p):
    return p["yes"] > max(p["no"], p["unclear"])


def summarize(rows):
    table = {}
    for category in CATS:
        g = [x for x in rows if x["group"] == category]
        if not g:
            continue
        table[category] = dict(
            n=len(g),
            up=sum(x["switch"] == 1 for x in g),
            down=sum(x["switch"] == -1 for x in g),
            same=sum(x["switch"] == 0 for x in g),
            delta=fmean(x["delta"] for x in g),
            witnesses=sorted({k for x in g for k in x["matches"][category]}),
        )
    if sum(x["n"] for x in table.values()) != len(rows):
        raise ValueError("Not exhaustive")
    return table


def trace(code):
    job.check_resource()
    path = job.ROOT / code
    review = read(path / "comparison.json")
    if review["official"] or review["proof"]["protocol"] != digest(
        {c: plan.frozen(c) for c in job.base.CODES}
    ):
        raise ValueError("Different prior experiment")
    meta = read(path / "inputs.json")
    bank = plan.sealed_answers(code)
    _, _, words, identity = job.pilot.inputs(code)
    if meta["subjects"] != identity:
        raise ValueError("Changed words")
    ref = story_evidence.examples(code)
    if review["proof"]["references"] != digest(ref):
        raise ValueError("Changed evidence")
    marks = {k: positions(words, *span) for k, span in ref.items()}
    if not all(marks.values()):
        raise ValueError("No word in anchor")
    tasks = {"direct": ("direct", "keep", marks), "loss": ("loss", "keep", marks)}
    if code == "P05":
        for name, q in zip("ABC", job.base.story_null.ROLE_ORDER[code], strict=True):
            tasks[q] = ("manual", q, {k: s for k, s in marks.items() if k.startswith(name)})
    else:
        k = list(marks)[-1]
        tasks["ending"] = ("manual", "ending", {k: marks[k]})
    original = read(job.base.choice.ORIGINS["manual"] / code / "scores.json")["rows"]
    out = {}
    body = []
    for mode in ("long", "distant"):
        for label, (source, field, points) in tasks.items():
            data = []
            for i, (r, t) in enumerate(zip(original, meta["rows"], strict=True)):
                first, last = r["start"], r["end"]
                inside = positions(words, first, last)
                near = positions(words, first - 5, last + 5) - inside
                extra = set(sum(t["extra"][mode], []))
                cat, matched = layer(points, inside, near, extra)
                a, b = [bank[source + "_" + s]["rows"][i]["scores"][field] for s in ("short", mode)]
                row = dict(
                    index=i,
                    start=first,
                    end=last,
                    question=label,
                    mode=mode,
                    group=cat,
                    matches=matched,
                    old=a["yes"],
                    new=b["yes"],
                    switch=int(active(b)) - int(active(a)),
                    delta=b["yes"] - a["yes"],
                )
                data.append(row)
                body.append(row)
            table = summarize(data)
            out[mode + "_" + label] = table
            print(
                code,
                mode,
                label,
                [
                    (k, x["n"], x["up"], x["down"], round(x["delta"], 3), len(x["witnesses"]))
                    for k, x in table.items()
                ],
            )
    result = dict(proof=digest(review), protocol=file_digest(PROTOCOL), summary=out, rows=body)
    save(path / "trace.json", result)
    return result


if __name__ == "__main__":
    for code in job.base.CODES:
        trace(code)
