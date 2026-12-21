"""Match target frames and distinguish causal context from mere display position."""

import argparse
from pathlib import Path

from sv_jev_direct.measure import trace_summary
from sv_jev_direct.run import Cache
from sv_jev_position import api
from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import p01_veto as veto
from . import pilot
from . import recheck_p01 as re
from .local_p01_arms import allow, check_time

ROOT = re.DEST.parent / "lead"
PROTOCOL = Path(__file__).with_name("p01_lead_1220.md")
TRUE = ("core", "lead", "trail", "context")
ALL = TRUE + ("fake44", "fake45")


def observe(obs, i, view, donor=None):
    if view not in ALL or not 0 < i < len(obs) - 1 or (donor is not None) != (view not in TRUE):
        raise ValueError("Bad display")
    row = obs[i]
    target = row["frames"]
    if view == "core":
        return re.message(row, ([], target, []))
    pre = obs[i - 1]["frames"][-5:]
    post = obs[i + 1]["frames"][:5]
    state, frames = re.message(row, (pre, target, post))
    if view == "context":
        return state, frames
    chunks = state["messages"][0]["content"]
    if len(chunks) != 24 or [chunks[j]["text"] for j in (1, 7, 18)] != ["BEFORE", "TARGET", "AFTER"]:
        raise ValueError("Changed frame headers")
    if view == "trail":
        del chunks[1:7]
        return state, frames[5:]
    del chunks[18:]
    frames = frames[:15]
    if donor is not None:
        if not 0 < donor < len(obs) or abs(i - donor) < 2:
            raise ValueError("Same play")
        foreign = obs[donor - 1]["frames"][-5:]
        if len(foreign) != 5:
            raise ValueError("Missing flank")
        frames = foreign + target
        for cell, pic in zip(chunks[2:7], foreign, strict=True):
            cell["image_url"]["url"] = pic["path"]
    return state, frames


def rank(base, available, out, n):
    if not available or len(set(available)) != len(available) or set(base) & set(available) or n < 0:
        raise ValueError("Invalid admission list")
    new = sorted([i for i in available if allow(out[i])], key=lambda i: (-out[i]["yes"], i))
    return sorted(base + new[:n])


def run(measure):
    check_time()
    cache = Cache(measure)
    source, obs, oid, *_ = re.prepare(cache)
    old = read(re.DEST / "inputs.json")
    prior = read(re.DEST / "plans.json")
    v = read(veto.ROOT / "inputs.json")
    wide = read(veto.ROOT / "plans.json")
    if (
        v["previous"] != digest(old)
        or old["observations"] != oid
        or old["model"] != cache.model
        or old["questions"] != pilot.tasks(re.SPEC)
        or old["source"] != file_digest(source)
        or prior["seal"] != digest(old)
    ):
        raise ValueError("Wrong source")
    origins = {k: read(folder / "scores.json")["rows"] for k, folder in re.ROOTS.items()}
    for key, rows in origins.items():
        if digest(rows) != old["banks"][key] or veto.groups(rows)[1] != v["groups"][key]["uncertain"]:
            raise ValueError("Eligibility changed")
    ids = sorted(set().union(*(set(s["uncertain"]) for s in v["groups"].values())))
    if len(ids) != 89:
        raise ValueError("Wrong group")
    proof = dict(
        old=digest(old), eligible=digest(v), protocol=file_digest(PROTOCOL), candidates=ids, views=list(ALL)
    )
    save(ROOT / "inputs.json", proof)
    table = {}
    logs = {k: [] for k in ALL}
    for j, i in enumerate(ids):
        check_time()
        entries = {}
        for arm in ALL:
            donor = None if arm in TRUE else ids[(j + int(arm[4:])) % len(ids)]
            st, pics = observe(obs, i, arm, donor)
            raw, tr = api.call(cache, st, pics, old["questions"])
            p = pilot.combine(raw, re.SPEC)["outcome"]
            if arm in ("core", "context") and i in set().union(*[set(x) for x in old["eligible"].values()]):
                x = read(re.DEST / f"responses/{arm}_{i}.json")
                if tr["key"] != x["request"] or x["probabilities"] != p:
                    raise ValueError("Wrong original call")
            logs[arm].append(tr)
            entries[arm] = dict(donor=donor, key=tr["key"], p=p)
        table[str(i)] = entries
        if j % 15 == 0:
            print(j + 1, cache.added, flush=True)
    results = dict(inputs=digest(proof), table=table, costs={k: trace_summary(x) for k, x in logs.items()})
    save(ROOT / "answers.json", results)
    known = {}
    for tag in ["p01", "negative", "cut", "adaptive", "veto"]:
        for k, p in read(ROOT.parent / tag / "plans.json")["plans"].items():
            known[digest(p["cuts"])] = [tag, k]
    plans = {}
    aliases = {}
    for group in origins:
        eligible = v["groups"][group]["uncertain"]
        base = prior["plans"][group + "_base"]["kept"]
        n = len(prior["plans"][group + "_dense"]["kept"]) - len(base)
        for view in TRUE:
            ans = {i: table[str(i)][view]["p"] for i in eligible}
            k = group + "_" + view
            job = re.plan(obs, rank(base, eligible, ans, n))
            h = digest(job["cuts"])
            if h in known:
                aliases[k] = known[h]
            else:
                plans[k] = job
                known[h] = [ROOT.name, k]
            print(k, len(job["kept"]), job["seconds"], aliases.get(k, "new"), flush=True)
    save(ROOT / "plans.json", dict(proof=digest(results), prior=digest(wide), plans=plans, aliases=aliases))
    return source, plans


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode", choices=["measure", "replay", "export"])
    opt = p.parse_args()
    source, arms = run(opt.mode == "measure")
    if opt.mode == "export":
        re.export(source, arms, ROOT, workers=2)
