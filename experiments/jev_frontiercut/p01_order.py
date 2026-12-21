"""Check how sensitive same-request choices are to question and answer permutations."""

from collections import Counter
from pathlib import Path
from statistics import mean

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import p01_attribution, p01_flanks, p01_lead, p01_veto, pilot
from . import recheck_p01 as re
from .local_p01_arms import BASE, allow, check_time

PROTOCOL = Path(__file__).with_name("p01_order_1220.md")
ROOT = p01_flanks.ROOT.parent / "order"
GROUPS = {
    "all": (0, 1, 2),
    "first": (0,),
    "second": (1,),
    "third": (2,),
    "skip_first": (1, 2),
    "skip_second": (0, 2),
    "skip_third": (0, 1),
}


def raw(row, questions):
    path = p01_flanks.api.ROOT / "raw" / (row["key"] + ".json")
    record = read(path)
    data = record["output"]
    if (
        record["sha256"] != digest(data)
        or data["key"] != row["key"]
        or data["questions"] != questions
        or pilot.combine(data["answers"], re.SPEC)["outcome"] != row["p"]
    ):
        raise ValueError("Cannot verify original answers")
    seq = []
    for j, pos in enumerate((0, 2, 1)):
        key = f"outcome{j}"
        opts = list(data["questions"][key]["criteria"])
        if opts != list(questions[key]["criteria"]) or opts[pos] != "yes":
            raise ValueError("Unexpected answer order")
        p = data["answers"][key]["probabilities"]
        allow(p)
        seq.append(p)
    return seq


def variants(seq):
    if len(seq) != 3:
        raise ValueError("Expect exactly three rotations")
    for p in seq:
        allow(p)
    return {
        k: {label: sum(seq[i][label] for i in ix) / len(ix) for label in ("yes", "no", "unclear")}
        for k, ix in GROUPS.items()
    }


def summarize(data, shots, n):
    by_rotation = {i: variants(seq) for i, seq in data.items()}
    selection = {}
    for view in GROUPS:
        probs = {i: xs[view] for i, xs in by_rotation.items()}
        chosen = p01_lead.rank([], list(data), probs, n)
        order = sorted([i for i, p in probs.items() if allow(p)], key=lambda i: (-probs[i]["yes"], i))
        selection[view] = dict(
            n=len(order),
            selected=chosen,
            mean=mean(v["yes"] for v in probs.values()),
            hits=[shots[i] for i in chosen if i in shots],
            ranks={shots[i]: order.index(i) + 1 if i in order else None for i in data if i in shots},
        )
    chosen = set(selection["all"]["selected"])
    for row in selection.values():
        row["shared"] = len(set(row["selected"]) & chosen)
    singles = [set(selection[k]["selected"]) for k in ("first", "second", "third")]
    votes = Counter(str(sum(allow(x) for x in seq)) for seq in data.values())
    return dict(
        n=len(data),
        votes=dict(votes),
        agree=sum(len({p01_attribution.verdict(x) for x in seq}) == 1 for seq in data.values()),
        stable=sorted(set.intersection(*singles)),
        union=sorted(set.union(*singles)),
        results=selection,
    )


def main():
    check_time()
    source = read(p01_flanks.ROOT / "answers.json")
    valid = read(p01_flanks.ROOT / "diagnosis.json")
    gate = read(p01_veto.ROOT / "inputs.json")
    prior = read(re.DEST / "inputs.json")
    ref = BASE / "reference/strict.json"
    if (
        file_digest(ref) != valid["reference"]
        or valid["input"] != digest(source)
        or source["inputs"] != digest(read(p01_flanks.ROOT / "inputs.json"))
        or gate["previous"] != digest(prior)
    ):
        raise ValueError("Frozen assets changed")
    questions = pilot.tasks(re.SPEC)
    table = {
        int(k): {v: raw(item, questions) for v, item in row.items()} for k, row in source["table"].items()
    }
    output = {}
    for kind, original in valid["results"].items():
        check_time()
        ids = gate["groups"][kind]["uncertain"]
        entries = read(re.ROOTS[kind] / "scores.json")["rows"]
        if digest(entries) != prior["banks"][kind]:
            raise ValueError("Original candidate responses changed")
        shots = {i: s["event"] for i, s in p01_attribution.origin(entries, read(ref)["events"]).items()}
        out = {}
        for arm, stats in original.items():
            view = summarize({i: table[i][arm] for i in ids}, shots, {"manual": 8, "auto": 3}[kind])
            base = view["results"]["all"]
            if base["selected"] != stats["selected"] or base["hits"] != stats["hit"]:
                raise ValueError("Did not reproduce the selected set")
            out[arm] = view
            print(kind, arm, "hits", *[len(x["hits"]) for x in view["results"].values()])
            if arm == "real":
                print(
                    kind,
                    "agreed",
                    view["agree"],
                    "votes",
                    view["votes"],
                    "intersection",
                    view["stable"],
                    "union",
                    len(view["union"]),
                )
                for tag, row in view["results"].items():
                    print(tag, row["n"], round(row["mean"], 3), row["shared"], row["hits"])
        output[kind] = out
    save(
        ROOT / "report.json",
        dict(
            official=False,
            scope="sensitivity only, no new inference or movies",
            input=digest(valid),
            protocol=file_digest(PROTOCOL),
            results=output,
        ),
    )


if __name__ == "__main__":
    main()
