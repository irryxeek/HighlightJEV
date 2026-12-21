"""Select a single mutually preferred alternative per edit. No reference or judge imports."""

import argparse
import math

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import story_replace as trial
from . import story_replace_ask as ask
from .local_p01_arms import check_time


def verdict(pair):
    raw = []
    winners = []
    leads = []
    for row, order in zip(pair, ask.ORDERS, strict=True):
        scores = row["scores"]
        if (
            scores.keys() != ask.CHOICES.keys()
            or not all(0 <= p <= 1 for p in scores.values())
            or not math.isclose(sum(scores.values()), 1.0, abs_tol=1e-4)
        ):
            raise ValueError("Invalid probability")
        labels = dict(zip(ask.CHOICES, (*order, "abstain"), strict=True))
        best, next_best, _ = sorted(scores, key=scores.get, reverse=True)
        gap = scores[best] - scores[next_best]
        raw.append(best if gap > 0 else "tie")
        winners.append(labels[best] if gap > 0 else "tie")
        leads.append(gap)
    agreed = winners[0] == winners[1] and winners[0] != "tie"
    return dict(
        decision=winners[0] if agreed else "disputed",
        margin=min(leads) if agreed else 0,
        display=raw,
        identity=winners,
    )


def strongest(items):
    eligible = [(label, x) for label, x in items.items() if x["decision"] == "alternate"]
    if not eligible:
        return None
    return max(eligible, key=lambda pair: (pair[1]["margin"], -pair[1]["index"]))[0]


def select(code):
    check_time()
    folder = trial.ROOT / code
    proposals = trial.locked(code)
    response = read(folder / "record.json")
    seal = response.pop("seal")
    if (
        seal != digest(response)
        or response["proof"]["proposals"] != digest(proposals)
        or response["proof"]["implementation"] != file_digest(ask.__file__)
        or set(response["records"]) != {k for k, item in proposals["slots"].items() if item["alternate"]}
    ):
        raise ValueError("Missing verified evidence")
    rows = trial.base.sources(code)[0]
    edits = {}
    changes = {}
    decisions = {}
    for label, source in proposals["starts"].items():
        edits[label] = source
        for kind in ask.QUESTIONS:
            tag = label + "_" + kind
            local = {}
            for key, pair in response["records"].items():
                slot = proposals["slots"][key]
                if slot["base"] != label:
                    continue
                local[key] = dict(index=slot["index"], **verdict(pair[kind]))
            decisions[tag] = local
            chosen = strongest(local)
            changes[tag] = chosen
            if chosen is None:
                edits[tag] = source
            else:
                slot = proposals["slots"][chosen]
                edits[tag] = trial.replace(rows[slot["arm"]], source, slot["index"], slot["alternate"])
    if len(edits) != 12:
        raise ValueError("Missing starting or final edit")
    doc = dict(
        code=code,
        record=seal,
        implementation=file_digest(__file__),
        changed=changes,
        decisions=decisions,
        plans=edits,
    )
    save(folder / "plans.json", doc)
    print(
        code, len(edits), len({trial.base.physical(p) for p in edits.values()}), "unique", changes, flush=True
    )
    return doc


def export(code):
    check_time()
    folder = trial.ROOT / code
    data = select(code)
    tested = trial.prev.ROOT / code / "delivery"
    reuse = [trial.base.story_choice.DEST / code, tested]
    if code == "P05":
        reuse.append(trial.base.story_cues.ROOT)
    prior = {}
    for earlier in reuse:
        movies = read(earlier / "movies.json")
        for tag, p in read(earlier / "plans.json")["plans"].items():
            if file_digest(movies[tag]["path"]) != movies[tag]["sha256"]:
                raise ValueError("Changed media")
            prior[trial.base.physical(p)] = p
    requested = {tag: prior.get(trial.base.physical(p), p) for tag, p in data["plans"].items()}
    trial.base.story_choice.export(code, trial.base.pilot.inputs(code)[0], requested, folder, reuse=reuse)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action", choices=("select", "export"))
    cli.add_argument("code", choices=trial.prev.CODES)
    args = cli.parse_args()
    (select if args.action == "select" else export)(args.code)
