import copy

import pytest
from jev_frontiercut import story_axes as ask
from jev_frontiercut import story_axes_decide as decide
from jev_frontiercut import story_axes_eval as audit


def vectors(a, b, c):
    return [dict(scores=dict(first=x, second=y, abstain=c)) for x, y in [(a, b), (b, a)]]


def example():
    original = vectors(0.8, 0.1, 0.1)
    alternate = vectors(0.1, 0.8, 0.1)
    abstain = vectors(0.05, 0.05, 0.9)
    prior = dict(highlight=original, edit=alternate)
    ans = dict(focus=alternate, link=alternate)
    new = {
        k: [dict(key=k + str(i), axes={name: ans[name][i]["scores"] for name in names}) for i in range(2)]
        for k, names in ask.PACKS.items()
    }
    for item, row in zip(new["joint"], abstain, strict=True):
        item["axes"] = {k: row["scores"] for k in ans}
    return prior, new


def test_interleaved_questions_and_three_answer_positions():
    joint = ask.prompts("joint")
    assert list(joint) == ["focus0", "link0", "focus1", "link1", "focus2", "link2"]
    for key in ask.STEMS:
        separate = ask.prompts(key)
        assert all(joint[name] == spec for name, spec in separate.items())
        for label in ask.ask.CHOICES:
            assert sorted(list(r["criteria"]).index(label) for r in separate.values()) == [0, 1, 2]


def test_averages_per_direction_and_preserves_abstain():
    data = example()
    frozen = copy.deepcopy(data)
    pairs = decide.combine(*data)
    assert data == frozen
    assert list(pairs) == list(decide.METHODS)
    assert decide.old.verdict(pairs["split"])["decision"] == "alternate"
    assert decide.old.verdict(pairs["control"])["decision"] == "disputed"
    assert decide.old.verdict(pairs["joint"])["decision"] == "abstain"
    assert pairs["split"][0]["scores"]["second"] == 0.8
    assert pairs["split"][1]["scores"]["first"] == 0.8


def test_invalid_component_cannot_be_hidden_by_average():
    with pytest.raises(ValueError):
        decide.average(vectors(1.1, -0.1, 0), vectors(0.1, 0.9, 0))


@pytest.mark.parametrize("bad", ["missing", "repeat", "order"])
def test_incomplete_record_cannot_be_used(bad):
    prior, new = example()
    if bad == "missing":
        del prior["edit"]
    elif bad == "repeat":
        new["joint"][0]["key"] = new["joint"][1]["key"]
    else:
        new["link"].pop()
    with pytest.raises(ValueError):
        decide.combine(prior, new)


def test_cost_checks_call_and_question_counts():
    costs = dict(preprocess_s=0.1, forward_s=0.2, elapsed_s=0.4, logical_tokens=3011, visual_tokens=672)
    traces = {k: {"sample": dict(n=len(v) * 3, cost=costs)} for k, v in ask.PACKS.items()}
    assert ask.cost_by_pack(traces, "P05")["joint"]["questions"] == 6
    with pytest.raises(ValueError):
        ask.cost_by_pack(traces, "P08")
    traces["joint"]["sample"]["n"] = 3
    with pytest.raises(ValueError):
        ask.cost_by_pack(traces, "P05")


def test_disputed_subset_does_not_count_other_edits():
    votes = decide.combine(*example())
    grid = dict(
        changed={"film_split": "two"},
        votes={k: votes for k in ["one", "two"]},
        decisions={
            "film_split": {
                "one": dict(decision="disputed", display=["first", "first"]),
                "two": dict(decision="alternate", display=["second", "first"]),
            }
        },
    )
    markers = {k: dict(difference=dict(change=v)) for k, v in [("one", "improved"), ("two", "worse")]}
    subset = audit.per_method(grid, "split", markers, ["one"])
    assert subset["possible"]["disputed"] == {"improved": 1}
    assert subset["executed"] == []
    full = audit.per_method(grid, "split", markers)
    assert full["possible"]["alternate"] == {"worse": 1}
    assert full["executed"] == ["two"]
    with pytest.raises(ValueError):
        audit.effects_for(grid["decisions"]["film_split"], {})
