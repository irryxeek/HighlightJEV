"""Read-only source-time and final-MP4 attribution. Never called by an editor."""

import argparse
from statistics import mean

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import p01_lead as lead
from . import p01_veto as gate
from . import recheck_p01 as re
from .local_p01_arms import BASE, allow, check_time

WORK = gate.ROOT.parent


def verdict(p):
    allow(p)
    keys = [k for k, v in p.items() if v == max(p.values())]
    return keys[0] if len(keys) == 1 else "tie"


def origin(rows, events):
    out = {}
    for shot in events:
        a, b, c = [shot[k] for k in ("start_s", "action_s", "end_s")]
        ix = [i for i, r in enumerate(rows) if r["start"] <= b < r["end"]]
        if len(ix) != 1 or not a < b < c:
            raise ValueError("Ambiguous source clock")
        j = ix[0]
        if j in out:
            raise ValueError("Multiple reference centers in one candidate")
        x = rows[j]
        out[j] = dict(
            event=shot["id"],
            id=j,
            full=[a, b, c],
            core=[x["start"], x["end"]],
            need_lead=a < x["start"],
            need_trail=c > x["end"],
            original={k: verdict(p) for k, p in x["scores"].items()},
        )
    return out


def lookup(root, key, history=()):
    if (root, key) in history:
        raise ValueError("Alias cycle")
    recipes = read(WORK / root / "plans.json")
    if key in recipes.get("aliases", {}):
        tag, src = recipes["aliases"][key]
        selected = lookup(tag, src, history + ((root, key),))
        return dict(selected, alias=[tag, src])
    item = recipes["plans"][key]
    row = read(WORK / root / "summary.json")["results"][key]
    stored = read(WORK / root / "movies.json")[row["receipt"]]
    if (
        row["video_sha256"] != stored["sha256"]
        or digest(item["cuts"]) != stored["cuts"]
        or key not in stored["uses"]
    ):
        raise ValueError("Unmatched rendered file")
    s = row["scores"]["strict"]
    return dict(
        kept=item["kept"],
        passed=s["passed"],
        seconds=row["seconds"],
        other=round(row["seconds"] - s["metrics"]["useful_seconds"], 4),
        score=s["score"],
        sensitivity={k: v["score"] for k, v in row["scores"].items()},
        sha=row["video_sha256"],
        file=stored["path"],
    )


def group_stats(indices, views, shots):
    chosen = sorted(set(indices) & set(shots))
    out = {}
    for k, probs in views.items():
        eligible = [i for i in indices if allow(probs[i])]
        pos = [i for i in chosen if i in eligible]
        out[k] = dict(
            accepted=len(eligible),
            n=len(indices),
            targets=len(chosen),
            positive=len(pos),
            actual=[shots[i]["event"] for i in pos],
            mean_yes=mean(probs[i]["yes"] for i in indices),
            target_yes=mean(probs[i]["yes"] for i in chosen) if chosen else None,
            other_yes=mean(probs[i]["yes"] for i in indices if i not in chosen)
            if set(indices) - set(chosen)
            else None,
        )
    return out


def compare(original, new):
    return dict(
        seconds=round(new["seconds"] - original["seconds"], 3),
        outside=round(new["other"] - original["other"], 3),
        added=sorted(set(new["passed"]) - set(original["passed"])),
        lost=sorted(set(original["passed"]) - set(new["passed"])),
        score=round(new["score"] - original["score"], 2),
    )


def summary(scope):
    check_time()
    gt = BASE / "reference/strict.json"
    if file_digest(gt) != read(BASE / "p01_summary.json")["reference_sha256"]["strict"]:
        raise ValueError("Reference changed")
    ref = read(gt)["events"]
    v = read(gate.ROOT / "inputs.json")
    prev = read(re.DEST / "inputs.json")
    dense = read(gate.ROOT / "answers.json")
    if dense["seal"] != digest(v) or v["previous"] != digest(prev):
        raise ValueError("Eligibility changed")
    inputs = {"veto": digest(dense), "strict": file_digest(gt)}
    views = {"dense": {int(i): response for i, response in dense["answers"].items()}}
    if scope in ("responses", "final"):
        extra = read(lead.ROOT / "answers.json")
        lock = read(lead.ROOT / "inputs.json")
        if extra["inputs"] != digest(lock) or lock["eligible"] != digest(v):
            raise ValueError("Lead group changed")
        inputs["lead"] = digest(extra)
        views.update({k: {int(i): z[k]["p"] for i, z in extra["table"].items()} for k in lead.ALL})
        if any(set(table) != set(views["dense"]) for table in views.values()):
            raise ValueError("Inconsistent candidate banks")
    main = {}
    for name, folder in re.ROOTS.items():
        rows = read(folder / "scores.json")["rows"]
        if digest(rows) != prev["banks"][name]:
            raise ValueError("Baseline answers changed")
        shots = origin(rows, ref)
        old = lookup("p01", name + "_dense")
        ids = v["groups"][name]["uncertain"]
        old_set = prev["eligible"][name]
        diff = [i for i in ids if i not in old_set]
        missed = [i for i in diff if i in shots and shots[i]["event"] not in old["passed"]]
        stats = {
            label: group_stats(seq, views, shots)
            for label, seq in dict(all=ids, previous=old_set, additional=diff, missed=missed).items()
            if seq
        }
        for i, shot in shots.items():
            shot["old_pass"] = shot["event"] in old["passed"]
            shot["in_original_followup"] = i in old_set
            shot["in_expanded_followup"] = i in ids
            shot["renewed"] = {k: p[i] for k, p in views.items()} if i in ids else {}
        comparison = {}
        if scope in ("veto", "final"):
            for phase, keys in [
                ("veto", ("confirmed", "expanded", "both", "budget", "quota", "no_review"))
            ] + ([("lead", lead.TRUE)] if scope == "final" else []):
                for key in keys:
                    x = lookup(phase, name + "_" + key)
                    different = compare(old, x)
                    comparison[phase + "_" + key] = dict(new=x, delta=different)
                    print(
                        name,
                        phase,
                        key,
                        len(x["kept"]),
                        x["seconds"],
                        len(x["passed"]),
                        x["score"],
                        different["outside"],
                        different["added"],
                        different["lost"],
                        flush=True,
                    )
        print(
            name,
            "additional missed",
            missed,
            "out-of-window start/end",
            sum(shots[i]["need_lead"] for i in missed),
            sum(shots[i]["need_trail"] for i in missed),
        )
        for s, table in stats.items():
            print(name, s, [(k, r["accepted"], r["positive"]) for k, r in table.items()])
        main[name] = dict(samples=list(shots.values()), old=old, stats=stats, comparisons=comparison)
    save(
        WORK / f"veto_attribution_{scope}.json",
        dict(inputs=inputs, results=main, official=False, scope="diagnosis only"),
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("scope", choices=["veto", "responses", "final"])
    summary(p.parse_args().scope)
