"""Build the predeclared P05/P08 cuts from cached decisions, without reading review marks."""

import argparse
import math

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import p05_edit as interview
from . import p08_edit as film
from . import pilot, story_blocks, story_choice, story_cues
from . import story_link as trial
from .local_p01_arms import check_time

RULES = ("always", "off", "real", "rotate")
MODES = {"P08": ("fixed", "open"), "P05": ("full", "none")}


def active(row):
    return all(film._evidence(row, key) > 0 for key in ("thread", "together"))


def switches(pairs, n):
    if [[r["a"], r["b"]] for r in pairs] != trial.layout(n, "near"):
        raise ValueError("Only true consecutive pairs can drive an edit")
    flags = [active(r) for r in pairs]
    step = len(flags) // 2
    # Entry i controls the transition from i-1 to i. Index zero has no ingress.
    return dict(
        always=[False] + [True] * (n - 1),
        off=[False] * n,
        real=[False] + flags,
        rotate=[False] + flags[step:] + flags[:step],
    )


def role_for(row, roles, mode):
    if mode not in MODES["P08"]:
        raise ValueError("Bad role policy")
    role = max(roles, key=lambda key: film._evidence(row, key))
    margin = film._evidence(row, role)
    if mode == "fixed" or margin > 0:
        return role, margin
    if all(film._evidence(row, key) > 0 for key in ("playable", "story")):
        return "supplement", 0.0
    return None


def movie(rows, mode, gates):
    """Match the historical integer DP. Do not reduce the number of slots if infeasible."""
    n = len(film._ARC)
    if len(rows) < n:
        return None
    if sum(sorted(r["end"] - r["start"] for r in rows)[:n]) < 181:
        raise ValueError("Cannot compress duration if the lower bound might bind")
    best = [{} for _ in range(n + 1)]
    best[0][0] = (0.0, ())
    previous = [{} for _ in best]
    total = rows[-1]["end"]
    for i, row in enumerate(rows):
        nxt = [{} for _ in best]
        story = film._evidence(row, "story")
        p = row["scores"]["story"]
        if story < 0 and p["no"] >= p["unclear"]:
            previous = nxt
            continue
        position = (row["start"] + row["end"]) / (2 * total)
        length = math.ceil(row["end"] - row["start"])
        touch = i > 0 and gates[i] and row["start"] == rows[i - 1]["end"]
        quality = 0.45 * film._evidence(row, "playable") + 0.25 * story
        for j, roles in enumerate(film._ARC):
            if (j == 0 and position > 0.30) or (j == n - 1 and position < 0.75):
                continue
            candidate = role_for(row, roles, mode)
            if not candidate:
                continue
            role, margin = candidate
            value = margin + quality - abs(position - j / (n - 1))
            for cost, (score, path) in best[j].items():
                if cost + length > 299:
                    continue
                if touch and cost in previous[j]:
                    prior, adjacent = previous[j][cost]
                    if prior + 0.24 > score:
                        score, path = prior + 0.24, adjacent
                nxt[j + 1][cost + length] = score + value, path + ((i, role, margin),)
        for j, states in enumerate(nxt):
            for cost, state in states.items():
                if cost not in best[j] or state[0] > best[j][cost][0]:
                    best[j][cost] = state
        previous = nxt
    if not best[-1]:
        return None
    path = max(best[-1].values())[1]
    beats, cuts = [], []
    for i, role, margin in path:
        r = rows[i]
        a, b = r["start"], r["end"]
        if cuts and cuts[-1][1] == a:
            cuts[-1][1] = b
        else:
            cuts.append([a, b])
        beats.append(
            dict(
                index=i,
                start=a,
                end=b,
                role=role,
                margin=margin,
                supported=margin > 0,
                spoken=r["asr"]["inside"],
            )
        )
    seconds = sum(b - a for a, b in cuts)
    if len(path) != n or not 181 <= seconds <= 299:
        raise ValueError("Invalid film plan")
    return dict(
        cuts=cuts,
        duration=seconds,
        beats=beats,
        external_synopsis=False,
        review_needed=[b["index"] for b in beats if not b["supported"]],
    )


def talk(rows, mode, gates):
    """Keep both original chapter beats, the lexical policy and the 1,200-state beam."""
    if mode not in MODES["P05"]:
        raise ValueError("Bad lexical policy")
    cards = len(interview.TOPICS) * interview.CARD_SECONDS
    states = {(-1, 0): (0.0, 0.0, ())}
    for topic in interview.TOPICS:
        for beat in range(2):
            options = story_cues.spans(rows, topic, beat, mode)
            nxt = {}
            for (prev, _), (value, elapsed, history) in states.items():
                for i, j, quality in options:
                    if i <= prev:
                        continue
                    t = elapsed + rows[j]["end"] - rows[i]["start"]
                    if t + cards > 359:
                        continue
                    score = value + quality + (0.12 if beat and i == prev + 1 and gates[i] else 0)
                    k = j, round(t)
                    if k not in nxt or score > nxt[k][0]:
                        nxt[k] = score, t, history + ((topic, i, j),)
            states = dict(sorted(nxt.items(), key=lambda it: -it[1][0])[:1200])
    valid = [s for s in states.values() if s[1] + cards >= 301]
    if not valid:
        return None
    _, seconds, path = max(valid, key=lambda s: s[0])
    chapters = []
    for topic, (title, _) in interview.TOPICS.items():
        selected = [[i, j] for k, i, j in path if k == topic]
        cuts = [[rows[i]["start"], rows[j]["end"]] for i, j in selected]
        chapters.append(dict(id=topic, title=title, cuts=cuts, rows=selected))
    return dict(
        chapters=chapters,
        cuts=[c for ch in chapters for c in ch["cuts"]],
        seconds=round(seconds + cards, 5),
        card_seconds=interview.CARD_SECONDS,
    )


def physical(plan):
    return digest(
        [
            plan["cuts"],
            [(c["id"], c["title"], c["cuts"]) for c in plan.get("chapters", [])],
            plan.get("card_seconds"),
        ]
    )


def sources(code):
    rows, archive, proof = {}, {}, {}
    for group, arm in trial.ORIGINS.items():
        record = read(story_blocks.ROOT / code / "joint" / arm / "record.json")
        resp, plans = story_blocks.previous(code, arm)
        if record["response"] != resp or record["plans"] != plans:
            raise ValueError("Original decision mismatch")
        rows[group], archive[group], proof[group] = resp["rows"], plans, digest(record)
    for key in trial.PAIRS + (trial.EVIDENCE if code == "P08" else ()):
        data = read(trial.ROOT / code / key / "record.json")
        spec = data["proof"]
        if (
            spec["arm"] != key
            or spec["code"] != code
            or spec["protocol"] != file_digest(trial.PROTOCOL)
            or spec["source"] != file_digest(trial.__file__)
            or data["seal"] != digest([spec, data["response"]])
        ):
            raise ValueError("Bad seal")
        rows[key], proof[key] = data["response"]["rows"], data["seal"]
    for key in rows:
        if key not in trial.PAIRS and [(r["start"], r["end"], r["asr"]) for r in rows[key]] != [
            (r["start"], r["end"], r["asr"]) for r in rows["manual"]
        ]:
            raise ValueError("Changed candidates")
    return rows, archive, proof


def publish(code, mode, rule):
    if code == "P08":
        return (mode, rule) in (("fixed", "always"), ("open", "always"), ("open", "real"))
    return rule in ("always", "real")


def build(code):
    check_time()
    rows, archive, inputs = sources(code)
    act = switches(rows["near"], len(rows["manual"]))
    edits = {}
    deliveries = {}
    for name, clips in rows.items():
        if name in trial.PAIRS:
            continue
        for mode in MODES[code]:
            for rule, flags in act.items():
                check_time()
                label = f"{name}_{mode}_{rule}"
                plan = (movie if code == "P08" else talk)(clips, mode, flags)
                if rule == "always":
                    if name in archive and (code == "P05" or mode == "fixed"):
                        if plan != archive[name]["none" if mode == "none" else "original"]:
                            raise ValueError("Failed to reproduce historical cuts")
                    if mode == "fixed" and plan != film.pick(clips):
                        raise ValueError("Fixed film picker mismatch")
                edits[label] = dict(arm=name, mode=mode, rule=rule, plan=plan)
                if plan and publish(code, mode, rule):
                    deliveries[label] = plan
    if len(edits) != {"P08": 32, "P05": 16}[code]:
        raise ValueError("Missing contrasts")
    frozen = dict(
        code=code,
        inputs=inputs,
        policy=file_digest(__file__),
        protocol=file_digest(trial.PROTOCOL),
        gates=act,
        edits=edits,
    )
    root = trial.ROOT / code
    original = trial.PILOT / code / "grid.json"
    if original.is_file():
        prior = read(original)
        if prior["edits"] != edits or prior["gates"] != act:
            raise ValueError("A prior edit changed")
    save(root / "grid.json", frozen)
    save(root / "delivery/plans.json", dict(seal=digest(frozen), plans=deliveries))
    print(
        code,
        len(edits),
        "plans",
        sum(x["plan"] is None for x in edits.values()),
        "infeasible",
        len(deliveries),
        "deliveries",
        len({physical(p) for p in deliveries.values()}),
        "unique",
    )


def grid(code):
    folder = trial.ROOT / code
    payload = read(folder / "grid.json")
    manifest = read(folder / "delivery/plans.json")
    if (
        manifest["seal"] != digest(payload)
        or payload["code"] != code
        or payload["policy"] != file_digest(__file__)
        or payload["protocol"] != file_digest(trial.PROTOCOL)
        or payload["inputs"] != sources(code)[2]
    ):
        raise ValueError("Modified grid")
    if manifest["plans"] != {
        label: item["plan"]
        for label, item in payload["edits"].items()
        if item["plan"] and publish(code, item["mode"], item["rule"])
    }:
        raise ValueError("Unexpected rendering set")
    return payload, manifest["plans"]


def export(code):
    check_time()
    _, plans = grid(code)
    source = pilot.inputs(code)[0]
    folder = trial.ROOT / code / "delivery"
    reuse = [story_choice.DEST / code]
    if code == "P05":
        reuse.append(story_cues.ROOT)
    tested = trial.PILOT / code / "delivery"
    if (tested / "movies.json").is_file():
        reuse.append(tested)
    # Use a prior plan for the renderer when its card and cut sequence is identical.
    # Keep the new plan with its actual roles and decision margins in plans.json.
    archived = {}
    for prev in reuse:
        media = read(prev / "movies.json")
        for key, plan in read(prev / "plans.json")["plans"].items():
            if file_digest(media[key]["path"]) != media[key]["sha256"]:
                raise ValueError("Changed previous movie")
            archived[physical(plan)] = plan
    selected = {tag: archived.get(physical(p), p) for tag, p in plans.items()}
    story_choice.export(code, source, selected, folder, reuse=reuse)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action", choices=("build", "render"))
    cli.add_argument("code", choices=trial.CODES)
    args = cli.parse_args()
    (build if args.action == "build" else export)(args.code)
