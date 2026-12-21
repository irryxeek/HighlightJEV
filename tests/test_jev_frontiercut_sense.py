import json
from pathlib import Path

import pytest
from jev_frontiercut import (
    story_sense as job,
)
from jev_frontiercut import (
    story_sense_control as testset,
)
from jev_frontiercut import (
    story_sense_control_eval as control,
)
from jev_frontiercut import (
    story_sense_cut as cut,
)
from jev_frontiercut import (
    story_sense_decide as decide,
)
from jev_frontiercut import (
    story_sense_eval as audit,
)
from jev_frontiercut import (
    story_sense_facts as facts,
)
from jev_frontiercut import (
    story_sense_shift as shift,
)
from jev_frontiercut import (
    story_sense_view as viewer,
)

A = dict(A=0.75, B=0.2, skip=0.05)
B = dict(A=0.15, B=0.8, skip=0.05)
UNCERTAIN = dict(A=0.15, B=0.3, skip=0.55)
PARTS = dict(
    original="She liked golf.", alternate="She played a concert.", before="She liked golf very much."
)


def question(p):
    return {k: p for k in job.STEMS}


def pair(p, q):
    return [dict(key=str(i), answers=question(x)) for i, x in enumerate((p, q))]


def test_blind_choices_do_not_leak_condition():
    frames = [
        json.loads(cut.payload("original user task", "keep action", PARTS, order).split("\n", 1)[1])
        for order in job.ORDERS
    ]
    first, next_one = frames
    assert first.keys() == {"goal", "A", "B", "retained"}
    assert (
        [first["A"], first["B"]] == [next_one["B"], next_one["A"]] == [PARTS["original"], PARTS["alternate"]]
    )
    assert first["goal"] == next_one["goal"] == "original user task\nkeep action"
    assert first["retained"] == next_one["retained"] == {"before": PARTS["before"]}
    with pytest.raises(ValueError):
        cut.payload("a", "b", dict(**PARTS, annotation="A1"), (0, 1))
    with pytest.raises(ValueError):
        job.packet("a", ["b"], ["x", "y"], (1, 1))


def test_mixed_answer_order_is_balanced():
    questions = job.questions()
    assert len(questions) == 9
    data = {}
    for k in job.STEMS:
        orders = [list(questions[k + str(i)]["criteria"]) for i in range(3)]
        assert all(set(pos) == set(job.OPTIONS) for pos in zip(*orders, strict=True))
        for i, p in enumerate([A, B, UNCERTAIN]):
            data[k + str(i)] = dict(probabilities=p)
    assert job.combine(data)["gain"] == pytest.approx(dict(A=0.35, B=1.3 / 3, skip=0.65 / 3))


def test_keep_vs_remove_and_order():
    ab = [question(B), question(A)]
    assert job.verdict(ab, "gain")["pick"] == 1
    assert job.verdict(ab, "overlap")["pick"] == 0
    assert job.verdict(ab, "standalone")["margin"] == pytest.approx(0.55)
    assert job.verdict([question(A)] * 2, "gain")["pick"] == "conflict"
    assert job.verdict([question(UNCERTAIN), question(A)], "gain")["pick"] == "skip"
    assert job.verdict([question(UNCERTAIN), question(A)], "gain", True)["pick"] == 1
    for val in (dict(A=0.4, B=0.2, skip=0.4), dict(A=0.5, B=0.5, skip=0.0)):
        assert job.verdict([question(val), question(B)], "gain")["pick"] == "skip"
    for invalid in (
        dict(A=0, B=0, skip=0),
        dict(A=-1, B=2, skip=0),
        dict(A=0.5, B=0.5),
        dict(A=1, B=0, skip=float("nan")),
    ):
        with pytest.raises(ValueError):
            job.verdict([question(invalid), question(B)], "gain")


def test_reference_excerpts_are_not_duplicates():
    def row(s, quote):
        return dict(seconds=[s, s + 1], quote=quote)

    p1 = dict(evidence=[row(0, "Hello"), row(0.3, "third"), row(4, "fourth")])
    p2 = dict(evidence=[row(2, " HELLO "), row(3, "different"), row(5, "last")])
    a, b = testset.quartet([p1, p2])
    assert [r["seconds"][0] for r in a + b] == [0, 4, 3, 5]
    assert testset.quartet([p1, dict(evidence=p2["evidence"][:1])]) is None
    cases = dict(testset.records({"X": dict(goal="goal", pair=[a, b])}))
    assert len(cases) == 4
    assert cases["X-0-0"]["choices"] == cases["X-0-1"]["choices"]
    assert cases["X-0-0"]["retained"] == ["fourth"]
    assert cases["X-0-1"]["retained"] == ["last"]


def test_context_success_is_paired_and_wrong_orientations_do_not_pass():
    data = {}
    for name, seq in zip(("W", "X", "Y", "Z"), [(1, 0), (0, 1), ("skip", 1), (1, 1)], strict=True):
        for i, value in enumerate(seq):
            data[name + "-" + str(i)] = dict(answer=1 - i, strict=dict(gain=dict(pick=value)))
    result = control.summarize(data, "gain", "strict")
    assert result["pairs"] == dict(both=1, reversed=1, fixed=1, incomplete=1)
    with pytest.raises(ValueError):
        control.summarize({"W-0": data["W-0"]}, "gain", "strict")


def test_preference_shift_does_not_require_decision_flip():
    a = dict(
        answer=1, choices=["one", "two"], goal="goal", retained=["first"], probs=[question(B), question(A)]
    )
    b = dict(a, answer=0, retained=["second"], probs=[question(UNCERTAIN), question(A)])
    result = shift.contrast(a, b, "gain")
    assert result["shift"] > 0 and not result["sign_change"]
    assert result["shift"] == pytest.approx(-shift.contrast(a, b, "overlap")["shift"])
    with pytest.raises(ValueError):
        shift.contrast(a, dict(b, choices=list(reversed(a["choices"]))), "gain")


@pytest.mark.parametrize("method", decide.METHODS)
def test_missing_text_never_turns_into_permission(method):
    for k in PARTS:
        row = dict(parts={**PARTS, k: "... "}, missing=[k])
        v = decide.decide(row, pair(B, A), method)
        assert v["decision"] == "missing" and v["margin"] == 0
    with pytest.raises(ValueError):
        decide.decide(dict(parts=PARTS, missing=["before"]), pair(B, A), method)


def test_program_rules_reproduce_registered_ties_and_comparator():
    row = dict(parts=PARTS, missing=[])
    for m in ("gain", "standalone", "longer", "distinct"):
        assert decide.decide(row, pair(B, A), m)["decision"] == "alternate"
    assert decide.decide(row, pair(B, A), "overlap")["decision"] == "original"
    assert decide.rules(PARTS)["distinct"]["margin"] == pytest.approx(3 / 5 - 1 / 8)
    assert all(v["pick"] == "skip" for v in decide.rules(dict(PARTS, alternate=PARTS["original"])).values())
    local = {
        "late": dict(decision="alternate", index=3, margin=0.35),
        "early": dict(decision="alternate", index=1, margin=0.35),
        "no": dict(decision="skip", index=0, margin=0.9),
    }
    assert decide.original.strongest(local) == "early"
    assert decide.original.strongest({"x": local["no"]}) is None


def test_grouping_synonyms_across_chapters_does_not_stitch_through_card():
    labels = {"A1-0-0": [0, 0.8], "A1-0-1": [0.2, 0.7], "A1-1-0": [2, 3], "B1-0-0": [0.5, 1.5]}
    plan = dict(chapters=[dict(cuts=[[0, 1]]), dict(cuts=[[1, 3]]), dict(cuts=[[7, 9]])])
    r = facts.interview(plan, labels)
    assert r["chapter"]["counts"] == [2, 1, 0]
    assert r["anywhere"]["counts"] == [3, 2, 1]
    assert r["anywhere"]["pairs"] == ["A1"]
    assert "B1-0-0" not in r["anywhere"]["examples"]
    assert audit.effect(r, r, "P05") == dict(chapter=[0, 0, 0], anywhere=[0, 0, 0])
    assert audit.effect(dict(count=5), dict(count=4), "P08") == dict(plot=-1)


def test_viewer_escapes_transcript_html():
    page = viewer.write(dict(text="</script><script>not allowed"))
    assert "</script><script>not allowed" not in page
    assert "__COMMON__" not in page and "__THEME__" not in page and "__DATA__" not in page
    assert "default-src 'none'" in page


def test_no_reference_import_to_selector():
    for src in (job, cut, decide):
        code = Path(src.__file__).read_text()
        for name in (
            "story_sense_control",
            "story_sense_facts",
            "story_evidence",
            "story_sense_eval",
            "reference.json",
        ):
            assert name not in code


def test_rotation_exclusion_precedes_averaging():
    from jev_frontiercut import story_sense_stability as stable

    inputs = {
        kind + str(i): dict(probabilities=p) for kind in job.STEMS for i, p in enumerate((A, B, UNCERTAIN))
    }
    assert stable.rotated(inputs, 2)["gain"] == pytest.approx(dict(A=0.45, B=0.5, skip=0.05))
    assert stable.rotated(inputs, 0)["overlap"] == pytest.approx(dict(A=0.15, B=0.55, skip=0.3))
    with pytest.raises(ValueError):
        stable.rotated(inputs, 3)


def test_edit_priority_drift_is_distinct_from_eligibility():
    from jev_frontiercut import story_sense_stability as stable

    a = dict(index=0, decision="alternate", margin=0.5)
    b = dict(index=1, decision="alternate", margin=0.2)
    x = dict(left=a, right=b)
    assert stable.change_category(x, x) == "same"
    assert stable.change_category(x, dict(left=a, right=dict(b, margin=0.8))) == "ranking"
    assert stable.change_category(x, dict(left=dict(a, decision="original"), right=b)) == "eligibility"
    assert stable.change_category(x, {}) == "eligibility"
    assert stable.status(dict(aligned=[1, 0])) == "same_display"
    assert stable.status(dict(aligned=[0, 0])) == "same_clip"
    assert stable.status(dict(aligned=["skip", 0])) == "unclear"


def test_offline_pool_limits_are_per_position_single_swap():
    from jev_frontiercut import story_sense_pool as pool

    items = {"a": [dict(delta=[-1, 1]), dict(delta=[2, 1])], "b": [dict(delta=[1, -2])], "c": []}
    profiles = pool.profile(items, pool.DEPTH, {"A": ["a", "b"], "B": ["c"]}, ["n", "pairs"])
    assert profiles["first"]["n"] == dict(positions=1, maximum={"A": 1, "B": 0})
    assert profiles["all"]["n"] == dict(positions=2, maximum={"A": 2, "B": 0})
    assert profiles["all"]["n"] == profiles["two"]["n"]
    assert profiles["first"]["pairs"] == dict(positions=1, maximum={"A": 1, "B": 0})
    assert pool.same_fact(["A1-0-3"], ["A1-0-0"])
    assert not pool.same_fact(["A1-0-3"], ["A1-0-3", "A1-1-0"])


def test_pool_identifies_first_stage_with_no_path_to_improve():
    from jev_frontiercut import story_sense_pool as pool

    assert pool.funnel(False, False, None, False) == "no_gain_possible"
    assert pool.funnel(True, False, "alternate", True) == "shortlist"
    assert pool.funnel(True, True, "missing", False) == "missing"
    assert pool.funnel(True, True, "skip", False) == "choice"
    assert pool.funnel(True, True, "alternate", False) == "priority"
    assert pool.funnel(True, True, "alternate", True) == "applied"
    with pytest.raises(ValueError):
        pool.funnel(True, True, "missing", True)


def test_second_candidate_swaps_only_if_available():
    from jev_frontiercut import story_second_decide as second

    assert second.include("first", True) == (1,)
    assert second.include("second", True) == (2,)
    assert second.include("both", True) == (1, 2)
    assert all(second.include(name, False) == (1,) for name in second.POLICIES)
    with pytest.raises(ValueError):
        second.include("other", False)


def test_fallback_uses_original_priority_and_exact_ties_prefer_first_alternative():
    from jev_frontiercut import story_second_decide as second

    def record(index, rank, margin, verdict="alternate"):
        return dict(index=index, rank=rank, verdict=dict(decision=verdict, margin=margin))

    local = {
        "2@2": record(2, 2, 0.4),
        "5@1": record(5, 1, 0.4),
        "2@1": record(2, 1, 0.4),
        "1@1": record(1, 1, 0.9, "missing"),
    }
    assert second.strongest(local) == "2@1"
    assert second.strongest(dict(local, win=record(6, 2, 0.41))) == "win"
    assert second.strongest({}) is None
    assert second.strongest({"1@2": record(1, 2, 0.8, "skip")}) is None


def test_second_nomination_does_not_use_reference_marks():
    from jev_frontiercut import story_second, story_second_decide

    for src in (story_second, story_second_decide):
        code = Path(src.__file__).read_text()
        for word in (
            "pool.analyze",
            'read(job.PREVIOUS / "impact.json")',
            "story_evidence",
            "story_sense_eval",
            "questionnaire",
            "reference.json",
        ):
            assert word not in code


def test_second_opportunities_deduplicate_source_and_position_separately():
    from jev_frontiercut import story_second_report

    a = dict(position="manual/2", start="manual", interval=[18.0, 21.5], gained=["plot"], lost=[])
    b = dict(a, position="auto/3", start="auto")
    c = dict(b, interval=[22.0, 24.0])
    r = story_second_report.scopes([a, b, c])
    assert (r["pairs"], r["positions"], r["starts"]) == (3, 2, 2)
    assert r["intervals"] == [(18, 21.5), (22, 24)]
    assert r["plots"] == {"plot": 3}


def test_naming_only_one_repeat_does_not_establish_it_is_safe_to_delete():
    from jev_frontiercut import story_sense_pool

    both = ["A1-0-0", "A2-0-0", "A2-1-0"]
    first = ["A1-0-1"]
    rest = ["A4-0-1", "A4-0-2"]
    assert story_sense_pool.same_fact(both, first)
    assert facts.group(first + both)["pairs"] == ["A2"]
    assert not facts.group(first + rest)["pairs"]
