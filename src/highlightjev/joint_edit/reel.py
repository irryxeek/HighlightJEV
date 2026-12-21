"""A finite action space for direct, stateful editing. No event scores or reference data."""

from itertools import combinations

from .direct import CUTS, execute, question

IDS = "ABCDEF"


def panel(game, images):
    events = sorted(game["events"], key=lambda e: e["core_start"])
    if len(events) != 6 or len({e["id"] for e in events}) != 6:
        raise ValueError("Expected six different plays")
    sport = game["sport"].replace("_", " ")
    content = [
        {
            "type": "text",
            "text": f"Edit a {sport} highlight reel. Six camera excerpts A to F appear "
            "in match order. Each has fourteen numbered pictures one second apart. The target action "
            "is near pictures 9 and 10 in each excerpt. The numbers restart at each new excerpt.",
        }
    ]
    by_id = dict(zip(IDS, events, strict=True))
    frames = []
    last = 0
    for tag, event in by_id.items():
        t = event["core_start"]
        if t - 8 < last or t + 6 > game["eval_end"]:
            raise ValueError("Out of range or overlapping candidates")
        last = t + 6
        obs = images[event["id"]]
        if len(obs) != 14:
            raise ValueError("Each excerpt needs 14 pictures")
        content.append({"type": "text", "text": f"Excerpt {tag}. Target play near {t} seconds."})
        for i, item in enumerate(obs, 1):
            if not t - 9 + i <= item["pts"] < t - 8 + i:
                raise ValueError("Off-time picture")
            content.extend(
                [
                    {"type": "text", "text": f"{tag}{i}"},
                    {"type": "image_url", "image_url": {"url": item["path"]}},
                ]
            )
        frames.extend(obs)
    return by_id, {"messages": [{"role": "user", "content": content}]}, frames


def add_question(remaining, history, reverse):
    size = len(remaining)
    if size not in (4, 5, 6) or len(history) != 6 - size:
        raise ValueError("Invalid budget")
    seen = " ".join(f"{i}: {CUTS[edit]}" for i, edit in history) or "None."
    return question(
        f"The reel already includes: {seen} There are {10 * (size - 3)} seconds left. "
        "Add ONE different play next. Prefer the most important new action whose outcome viewers can "
        "understand, avoid another angle of a play already chosen. Final playback is chronological.",
        {k: f"Add excerpt {k}." for k in remaining},
        reverse,
    )


def opening(reverse):
    qs = {}
    for i in IDS:
        qs["trim_" + i] = question(
            f"Set the in and out points for excerpt {i} alone. Pick the ten seconds showing the "
            "setup, key action and direct outcome with least unrelated footage. Use its own frame numbers.",
            CUTS,
            reverse,
        )
    qs["slate"] = question(
        "Select three excerpts for a thirty-second reel with important, distinct "
        "plays and visible results. Each gets ten seconds. Choose the entire set.",
        {"".join(c): f"Use excerpts {', '.join(c)}." for c in combinations(IDS, 3)},
        reverse,
    )
    qs["next"] = add_question(IDS, [], reverse)
    return qs


def edit(ask, reverse=False):
    """JEV decides all edit boundaries and the contents of three ordered slots."""
    initial = ask(opening(reverse))
    trims = {k: initial["trim_" + k]["choice"] for k in IDS}
    slate = initial["slate"]["choice"]
    if slate not in opening(False)["slate"]["criteria"] or not set(trims.values()) <= set(CUTS):
        raise ValueError("Invalid edit command")
    first = initial["next"]
    if set(first["probabilities"]) != set(IDS):
        raise ValueError("Missing event probabilities")
    rank = sorted(IDS, key=lambda k: -first["probabilities"][k])
    selected = []
    for slot in range(3):
        remaining = [k for k in IDS if k not in selected]
        used = [(k, trims[k]) for k in selected]
        answer = first if slot == 0 else ask({"next": add_question(remaining, used, reverse)})["next"]
        who = answer["choice"]
        if who not in remaining:
            raise ValueError("Selected an unavailable play")
        selected.append(who)
    return dict(slate=slate, serial="".join(selected), rank="".join(rank[:3]), trims=trims)


def play(by_id, order, trims):
    if len(order) != 3 or len(set(order)) != 3 or not set(order) <= set(IDS):
        raise ValueError("Invalid selection")
    clips = [execute(by_id[i], trims[i]) for i in order]
    clips.sort(key=lambda c: c["start"])
    if any(a["end"] > b["start"] for a, b in zip(clips, clips[1:], strict=False)):
        raise ValueError("Overlapping instructions")
    return {"seconds": 30, "clips": clips}
