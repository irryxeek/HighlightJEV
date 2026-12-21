import pytest
from jev_frontiercut import story_restore as task
from jev_frontiercut import story_restore_decide as method
from jev_frontiercut import story_restore_eval as report


def observations(n=13):
    return [
        dict(
            start=2 * i,
            end=2 * i + 1,
            asr=dict(inside="text " + str(i)),
            frames=[dict(path=f"{i}-{j}") for j in range(8)],
        )
        for i in range(n)
    ]


@pytest.mark.parametrize("n,size", [(0, 0), (5, 0), (6, 2), (95, 30), (186, 62)])
def test_counterfactual_positions(n, size):
    obs = observations(n)
    slots = list(task.positions(n))
    assert len(slots) == size
    used = set()
    for left, right in zip(slots[::2], slots[1::2], strict=True):
        assert left["original"] == right["original"] and left["alternate"] == right["alternate"]
        assert [report.source_match(x, obs) for x in (left, right)] == ["original", "alternate"]
        indexes = {slot[k][0] for k in ("original", "alternate", "before", "after") for slot in (left, right)}
        assert len(indexes) == 6 and used.isdisjoint(indexes)
        used.update(indexes)


def test_only_context_changes_and_swap_is_complete():
    obs = observations()
    left, right = list(task.positions(len(obs)))[:2]

    def packet(slot, order):
        state, frames = task.ask.packet(task.BRIEF, obs, slot, task.ask.ORDERS[order])
        assert len(frames) == 32
        for line in state["messages"][0]["content"]:
            if line["type"] == "text":
                assert "timestamp" not in line["text"] and "original" not in line["text"]
        return [x["path"] for x in frames]

    a, b, c = packet(left, 0), packet(right, 0), packet(right, 1)
    assert a[8:24] == b[8:24] and a[:8] != b[:8] and a[24:] != b[24:]
    assert b[:8] + b[16:24] + b[8:16] + b[24:] == c


def test_previous_question_wording_is_identical():
    assert task.prompts("highlight") == task.ask.prompts("highlight")
    assert task.prompts("link") == task.axes.prompts("link")
    assert len(task.prompts("restore")) == 3


def test_silent_pairs_and_uninformative_color_have_no_winner(monkeypatch):
    assert method.similarity("", "") == 0
    assert method.similarity("Red blue blue", "red green") == pytest.approx(1 / 3)
    monkeypatch.setattr(method, "edge", lambda a, b: dict(color=0.8, words=0.3))
    results = method.rules(*observations(4))
    assert all(row["decision"] == "abstain" for row in results.values())


@pytest.mark.parametrize(
    "a,b,expected",
    [
        ("original", "alternate", "both"),
        ("alternate", "original", "opposite"),
        ("original", "original", "same"),
        ("alternate", "disputed", "unresolved"),
        ("abstain", "alternate", "unresolved"),
    ],
)
def test_paired_context_accounting(a, b, expected):
    rows = [dict(decision=a, preference=0.42), dict(decision=b, preference=-0.10)]
    result = report.group(rows, ["original", "alternate"])
    assert result["group"] == expected
    assert result["shift"] == pytest.approx(0.52)
    reversed_result = report.group(rows[::-1], ["alternate", "original"])
    assert reversed_result["group"] == expected and reversed_result["shift"] == result["shift"]
    assert sum(report.tally([result])["positions"].values()) == 2


def test_wrong_lock_and_duplicate_target_fail():
    first = next(task.positions(6))
    bad = dict(first, alternate=first["original"])
    with pytest.raises(ValueError):
        report.source_match(bad, observations())
    with pytest.raises(ValueError):
        report.group([], ["original", "original"])
    with pytest.raises(ValueError):
        report.judge("incorrect", "original")


def test_new_result_can_have_both_improvements_and_regressions():
    a = dict(answers=["original", "alternate"], group="both")
    b = dict(answers=["original", "original"], group="same")
    assert report.paired([a, a, b], [b, a, a]) == dict(loss=[0], gain=[2], exact=1)


def test_path_text_is_not_present_in_the_formatted_prompt():
    from jev_frontiercut import story_restore_inputs as inspect

    class Processor:
        def __init__(self, disclose):
            self.disclose = disclose

        def apply_chat_template(self, body, **kwargs):
            return "".join(
                x.get("text", "")
                if x["type"] == "text"
                else "<|image_pad|>" + (x["path"] if self.disclose else "")
                for x in body[0]["content"]
            )

    state, frames = task.ask.packet(task.BRIEF, observations(), next(task.positions(6)), task.ask.ORDERS[0])
    assert inspect.validate(Processor(False), state, frames)
    with pytest.raises(ValueError):
        inspect.validate(Processor(True), state, frames)


def test_shifted_video_samples_keep_both_sides_and_same_candidates():
    from jev_frontiercut.story_restore_probe import inset

    block = observations(1)[0]
    assert inset(block, 0) == block
    assert inset(block, 3)["frames"] == block["frames"][3:5]
    assert len(inset(block, 1)["frames"]) == 6
    assert len(block["frames"]) == 8
    with pytest.raises(ValueError):
        inset(block, 4)


def test_order_mean_uses_identity_and_keeps_abstain():
    from jev_frontiercut.story_axes_mean import averaged

    def row(first, second):
        return {"scores": {"first": first, "second": second, "abstain": 1 - first - second}}

    assert averaged([row(0.35, 0.50), row(0.60, 0.25)])["margin"] == pytest.approx(0.25)
    assert averaged([row(0.35, 0.50), row(0.35, 0.50)])["decision"] == "abstain"
    assert averaged([row(0.10, 0.20), row(0.20, 0.10)])["decision"] == "abstain"


def test_averaging_new_slots_is_distinct_from_changing_priority():
    from jev_frontiercut.story_axes_mean import choose

    def record(a, b):
        return {
            "link": [
                dict(scores=dict(first=1 - a, second=a, abstain=0.0)),
                dict(scores=dict(first=b, second=1 - b, abstain=0.0)),
            ]
        }

    rows = {"1": record(0.61, 0.61), "2": record(0.99, 0.55), "3": record(0.99, 0.35)}
    grid = {
        "changed": {"t_link": "1"},
        "decisions": {
            "t_link": {
                str(i): dict(index=i, decision="disputed" if i == 3 else "alternate") for i in range(1, 4)
            }
        },
    }
    d = choose(rows, grid)["t_link"]
    assert d["mean"] == d["rank_only"] == "2"
    assert d["fill_empty"] == "1"
    rows["2"] = record(0.6, 0.6)
    d = choose(rows, grid)["t_link"]
    assert d["rank_only"] == d["fill_empty"] == "1"
    assert d["mean"] == "3"
