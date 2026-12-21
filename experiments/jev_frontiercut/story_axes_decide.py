"""Choose substitutions without reading review evidence or grade files."""

import argparse

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import story_axes as axis
from . import story_replace as task
from . import story_replace_ask as ask
from . import story_replace_decide as old
from .local_p01_arms import check_time

DOUBLE = ("control", "split", "joint")
METHODS = (*ask.QUESTIONS, *axis.STEMS, *DOUBLE)


def average(a, b):
    # Check each component before mixing, including the separate abstention weights.
    for rows in (a, b):
        old.verdict(rows)
    return [
        dict(scores={label: (left["scores"][label] + right["scores"][label]) / 2 for label in ask.CHOICES})
        for left, right in zip(a, b, strict=True)
    ]


def component(data, name):
    if len(data) != len(ask.ORDERS) or len({item["key"] for item in data}) != len(ask.ORDERS):
        raise ValueError("Each decision needs two distinct display orders")
    return [dict(scores=v["axes"][name]) for v in data]


def combine(prior, new):
    if sorted(prior) != sorted(ask.QUESTIONS) or set(new) != set(axis.PACKS):
        raise ValueError("Missing controls")
    pairs = {k: [dict(scores=r["scores"]) for r in v] for k, v in prior.items()}
    for key in axis.STEMS:
        pairs[key] = component(new[key], key)
    pairs["control"] = average(pairs["highlight"], pairs["edit"])
    pairs["split"] = average(pairs["focus"], pairs["link"])
    pairs["joint"] = average(*(component(new["joint"], key) for key in axis.STEMS))
    return pairs


def proposals(code):
    check_time()
    doc = task.locked(code)
    raw = axis.unseal(axis.ROOT / code / "record.json")
    prior = axis.unseal(task.ROOT / code / "record.json")
    proof = dict(
        implementation=file_digest(axis.__file__),
        protocol=file_digest(axis.PROTOCOL),
        prior=digest(prior),
        questions={k: axis.prompts(k) for k in axis.PACKS},
    )
    eligible = {k for k, v in doc["slots"].items() if v["alternate"]}
    if (
        raw["proof"] != proof
        or prior["proof"]["proposals"] != digest(doc)
        or set(raw["records"]) != eligible
        or set(prior["records"]) != eligible
    ):
        raise ValueError("Unverified ballots or request drift")
    return doc, raw, prior


def select(code):
    doc, raw, prior = proposals(code)
    original = old.select(code)
    votes = {k: combine(prior["records"][k], v) for k, v in raw["records"].items()}
    rows = task.base.sources(code)[0]
    plans = dict(doc["starts"])
    changed = {}
    decisions = {}
    for label, source in doc["starts"].items():
        for kind in METHODS:
            tag = label + "_" + kind
            local = {
                k: dict(index=doc["slots"][k]["index"], **old.verdict(v[kind]))
                for k, v in votes.items()
                if doc["slots"][k]["base"] == label
            }
            decisions[tag] = local
            chosen = old.strongest(local)
            changed[tag] = chosen
            if chosen is None:
                plans[tag] = source
            else:
                slot = doc["slots"][chosen]
                plans[tag] = task.replace(rows[slot["arm"]], source, slot["index"], slot["alternate"])
            if kind in ask.QUESTIONS and (
                plans[tag] != original["plans"][tag]
                or decisions[tag] != original["decisions"][tag]
                or chosen != original["changed"][tag]
            ):
                raise ValueError("Historical edits must match")
    if len(plans) != len(doc["starts"]) * (1 + len(METHODS)):
        raise ValueError("Unexpected plan count")
    result = dict(
        code=code,
        record=digest(raw),
        implementation=file_digest(__file__),
        plans=plans,
        changed=changed,
        decisions=decisions,
        votes=votes,
    )
    save(axis.ROOT / code / "plans.json", result)
    print(code, len(plans), "variants", sum(v is not None for v in changed.values()), "applied")
    return result


def delivery(code, grid):
    plans = {
        tag: p
        for tag, p in grid["plans"].items()
        if tag.rsplit("_", 1)[1] in DOUBLE and tag in grid["changed"]
    }
    if len(plans) != 4 * len(DOUBLE):
        raise ValueError("Expected four starting edits and three two-question variants")
    folder = axis.ROOT / code / "delivery"
    save(folder / "plans.json", dict(code=code, grid=digest(grid), plans=plans))
    return folder, plans


def export(code):
    folder, plans = delivery(code, select(code))
    reuse = [task.base.story_choice.DEST / code, task.prev.ROOT / code / "delivery"]
    if code == "P05":
        reuse.append(task.base.story_cues.ROOT)
    reuse.append(task.ROOT / code)
    prior = {}
    checked = {}
    for earlier in reuse:
        movies = read(earlier / "movies.json")
        for tag, p in read(earlier / "plans.json")["plans"].items():
            file = movies[tag]["path"]
            if file not in checked:
                checked[file] = file_digest(file)
            if checked[file] != movies[tag]["sha256"]:
                raise ValueError("Archived export changed")
            prior[task.base.physical(p)] = p
    requested = {tag: prior.get(task.base.physical(p), p) for tag, p in plans.items()}
    print(code, len(set(map(task.base.physical, plans.values())) - prior.keys()), "new movies", flush=True)
    task.base.story_choice.export(code, task.base.pilot.inputs(code)[0], requested, folder, reuse=reuse)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("select", "export"))
    parser.add_argument("code", choices=task.prev.CODES)
    args = parser.parse_args()
    (select if args.mode == "select" else export)(args.code)
