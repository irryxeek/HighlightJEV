"""A promotion is an editorial action. Require the high-stakes moment to belong to this cut."""

from .direct import question

COMMANDS = {
    "promote": "Reserve one of only three slots for this play. It takes priority over other good plays.",
    "hold": "Keep the draft order. This is a plausible clip without grounds to displace a different highlight.",
    "pass": "Leave this out. The important action itself is missing, routine or unrelated.",
    "unknown": "Not enough evidence to decide.",
}
STAKES = {
    "turn": "It directly settles or changes a match, set, lead or crucial scoring chance, or shows a rare feat or incident.",
    "normal": "An ordinary play, routine score or commentary without a demonstrated turning point.",
    "unknown": "No reliable way to tell from the supplied evidence.",
}
ACTION = {
    "inside": "The pictures show that action unfolding inside the cut, live or in replay.",
    "outside": "It is a different play, still to come, or only a reaction or description is present.",
    "unknown": "The action cannot be verified.",
}


def questions():
    tasks = {
        "stakes": (
            "What is the consequence of the play shown in this ten-second cut? Distinguish exceptional match impact from an excited voice. The surrounding speech may supply missing context.",
            STAKES,
        ),
        "action": (
            "Where does the important move described around this clip occur? Check the actual pictures. Use the off-screen calls only to resolve the identity of the play.",
            ACTION,
        ),
        "decision": (
            "Edit a very short match recap. Give priority only if these pictures show a turning point, a decisive outcome or an extraordinary achievement the audience must see. A delayed call may confirm it. Do not credit the next play.",
            COMMANDS,
        ),
        "generic": (
            "Edit a very short match recap. Give priority if these pictures show a particularly exciting highlight, with a visually impressive action the audience would enjoy. Do not credit actions from outside this edit.",
            COMMANDS,
        ),
    }
    return {
        k + str(r): question(text, items, bool(r)) for r in range(2) for k, (text, items) in tasks.items()
    }


def votes(q):
    def check(name):
        x, y = [q[name + str(i)]["choice"] for i in range(2)]
        return x if x == y else "split"

    decisions = {k: check(k) for k in ("stakes", "action", "decision", "generic")}

    def pro(k):
        return sum(q[k + str(i)]["probabilities"]["promote"] for i in range(2)) / 2

    return dict(
        **decisions,
        score=pro("decision"),
        general_score=pro("generic"),
        promote=decisions["stakes"] == "turn"
        and decisions["action"] == "inside"
        and decisions["decision"] == "promote",
    )


def issue(ranks, votes, rule):
    if sorted(ranks.values()) != list(range(1, 7)) or set(votes) != set(ranks):
        raise ValueError("Need six ranked answers")
    order = sorted(ranks, key=ranks.get)
    if rule in ("score", "general_score"):
        return sorted(order, key=lambda k: -votes[k][rule])[:3]
    if rule not in ("promote", "decision", "generic"):
        raise ValueError("Invalid decision")

    def priority(k):
        return votes[k][rule] if rule == "promote" else votes[k][rule] == "promote"

    add = next((k for k in order[3:] if priority(k)), None)
    remove = next(
        (
            k
            for k in order[2::-1]
            if not priority(k)
            and votes[k]["generic" if rule == "generic" else "decision"] in ("hold", "pass")
        ),
        None,
    )
    if remove is None or add is None:
        return order[:3]
    return [add if k == remove else k for k in order[:3]]
