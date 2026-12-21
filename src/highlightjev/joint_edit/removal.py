"""Judge the loss of cutting a single play from an otherwise fixed recap."""

from statistics import mean

from .direct import question
from .witness import packet

TASKS = {
    "loss": (
        "Delete only the TARGET from this draft. Given both retained cuts, what important content "
        "would no longer be visible in the recap? Judge the ten seconds, not adjacent commentary.",
        {
            "unique": "A distinct decisive action, finish, stop or exceptional moment would be lost.",
            "support": "Only a reaction, buildup, ordinary passage or extra detail would be lost.",
            "duplicate": "The same action is already visible in a retained cut, even if from another angle.",
            "unknown": "It is unclear what would be lost.",
        },
    ),
    "repeat": (
        "Is the specific play shown in the TARGET already shown in either retained cut? Match the "
        "actual movement, participants and outcome. The same teams or type of play are not sufficient.",
        {
            "same": "Yes, it repeats an action already visible, exactly or in replay.",
            "different": "No, it is a separate play or contains different footage.",
            "unknown": "The identity of the play cannot be established.",
        },
    ),
    "picture": (
        "What is actually visible inside the TARGET? A call can refer to an action outside the cut.",
        {
            "live": "The decisive move itself in the original live sequence.",
            "replay": "The move itself, but shown as a replay.",
            "other": "Neither. The move is absent, or only setup or aftermath is visible.",
            "unknown": "There is not enough evidence to tell.",
        },
    ),
    "own": (
        "Consider the TARGET on its own. How much would be lost by deleting this play from a short "
        "highlights video? Ignore the other two cuts.",
        {
            "unique": "A decisive action, finish, stop or exceptional moment would be lost.",
            "support": "Only a reaction, buildup, ordinary passage or extra detail would be lost.",
            "unknown": "It is unclear what would be lost.",
        },
    ),
}


def questions():
    return {
        f"{k}{r}": question(prompt, choices, bool(r))
        for r in (0, 1)
        for k, (prompt, choices) in TASKS.items()
    }


def presentation(sport, anchors, focus):
    """Each element is a (ten-second excerpt, fifteen two-second transcript bins) pair."""
    if len(anchors) != 2:
        raise ValueError("Two retained clips required")
    body = [
        dict(
            type="text",
            text="Three separate ten-second edits. Each clock restarts. "
            "This is a review layout, not the order in which plays occurred.",
        )
    ]
    images = []
    for label, (clip, ctx) in zip(("RETAINED", "RETAINED", "TARGET"), (*anchors, focus), strict=True):
        if len(ctx) != 15 or ctx[5:10] != clip["lines"]:
            raise ValueError("Mismatched transcript")
        part = packet(sport, clip, ctx, True)
        body.append(dict(type="text", text=f"Begin {label} cut."))
        body.extend(part["messages"][0]["content"])
        images.extend(clip["frames"])
    return {"messages": [{"role": "user", "content": body}]}, images


def votes(answers):
    def avg(k, outcome):
        return mean(answers[f"{k}{i}"]["probabilities"][outcome] for i in (0, 1))

    choices = {k: [answers[f"{k}{i}"]["choice"] for i in (0, 1)] for k in TASKS}
    return dict(
        loss=avg("loss", "unique"),
        repeat=avg("repeat", "same"),
        own=avg("own", "unique"),
        choices=choices,
        uncertain="unknown" in choices["loss"],
        repeated=choices["repeat"] == ["same", "same"] or choices["loss"] == ["duplicate", "duplicate"],
    )


def consent(outgoing, incoming):
    if len(outgoing) != 2 or len(incoming) != 2:
        raise ValueError("Need both retained orders")
    compare = [
        b["loss"] > a["loss"] and not b["uncertain"] and not b["repeated"]
        for a, b in zip(outgoing, incoming, strict=True)
    ]
    return dict(
        proposed=True,
        both=all(compare),
        first=compare[0],
        second=compare[1],
        repeat_only=not any(x["repeated"] for x in incoming),
        own=all(b["own"] > a["own"] for a, b in zip(outgoing, incoming, strict=True)),
    )
