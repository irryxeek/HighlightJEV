"""Make the cut executable. The host only filters cuts incompatible with the two witnesses."""

SHIFTS = {"lead": 8, "split": 6, "tail": 4}
CUTS = {
    "lead": "Play frames 1-10. Keep all four seconds before the common six seconds.",
    "split": "Play frames 3-12. Keep two seconds on each side of the common six seconds.",
    "tail": "Play frames 5-14. Keep all four seconds after the common six seconds.",
}
START = {
    "far": "The viewer needs the build-up already visible in frames 1-2.",
    "near": "Starting at frame 3 is sufficient. Frames 3-4 are necessary.",
    "core": "The start is understandable beginning at frame 5.",
    "unknown": "The needed build-up cannot be located in these samples.",
}
END = {
    "core": "By frame 10 the direct result is already clear.",
    "near": "Frames 11-12 are needed. The result is clear by frame 12.",
    "far": "The result only becomes clear in frames 13-14.",
    "unknown": "The direct result cannot be located in these samples.",
}
REQUIRED = {"core": 0, "near": 2, "far": 4, "unknown": None}


def question(prompt, choices, reverse=False):
    rows = list(choices.items())
    return {"type": "choice", "instructions": prompt, "criteria": dict(rows[::-1] if reverse else rows)}


def diagnose(reverse=False):
    return {
        "begin": question(
            "Find the latest safe start of this play. Preserve the necessary setup, not idle time. "
            "Use the visible pictures only.",
            START,
            reverse,
        ),
        "end": question(
            "Find the earliest safe end of this play. A reaction alone is not proof of the result. "
            "Use the visible pictures only.",
            END,
            reverse,
        ),
    }


def allowed(begin, end):
    left, right = REQUIRED[begin], REQUIRED[end]
    if left is None or right is None:
        return list(CUTS), "unseen"
    valid = [k for k, shift in SHIFTS.items() if shift - 4 >= left and 8 - shift >= right]
    if not valid:
        return list(CUTS), "conflict"
    return valid, "forced" if len(valid) == 1 else "multiple"


def instruct(reverse=False, evidence=None):
    names, hint = list(CUTS), ""
    if evidence is not None:
        begin, end = evidence
        names, reason = allowed(begin, end)
        if reason == "forced":
            raise ValueError("A unique cut needs no further decision")
        hint = f"Earlier observations (check against pictures): {START[begin]} {END[end]} "
    return {
        "edit": question(
            hint + "Edit a ten-second clip of the target play. Select the cut that best shows how it "
            "happens and the direct result, avoiding unrelated play, idle time and celebrations. "
            "Frames 5-10 occur in every cut. Return one executable cut.",
            {k: CUTS[k] for k in names},
            reverse,
        )
    }


def execute(event, action):
    start = event["core_start"] - SHIFTS[action]
    return {"event": event["id"], "start": start, "end": start + 10, "name": action}


def decisions(ask, reverse=False):
    """ask receives one ordered set of choice tasks and returns native JEV answer objects."""
    single = ask(instruct(reverse))["edit"]["choice"]
    replies = ask(diagnose(reverse))
    evidence = tuple(replies[q]["choice"] for q in ("begin", "end"))
    options, reason = allowed(*evidence)
    chosen = options[0] if len(options) == 1 else ask(instruct(reverse, evidence))["edit"]["choice"]
    if chosen not in options or single not in CUTS:
        raise ValueError("Illegal cut")
    return dict(single=single, structured=chosen, begin=evidence[0], end=evidence[1], reason=reason)
