from copy import deepcopy

import pytest
from jev_frontiercut import recheck_p01 as re
from jev_frontiercut import story_choice as story

YES = dict(yes=0.46, no=0.24, unclear=0.30)
NO = dict(yes=0.10, no=0.48, unclear=0.42)
U = dict(yes=0.36, no=0.24, unclear=0.40)
TIE = dict(yes=0.40, no=0.20, unclear=0.40)


def row(**kwargs):
    return {"scores": dict(dict.fromkeys(("rim", "live", "made", "edit"), YES), **kwargs)}


def test_uncertainty_gate_only_one_dimension():
    assert re.eligible(row(made=U)["scores"])
    for f in [
        row(),
        row(made=NO),
        row(made=TIE),
        row(made=U, rim=TIE),
        row(made=U, live=U),
        row(made=U, edit=NO),
    ]:
        assert not re.eligible(f["scores"])
    with pytest.raises(ValueError):
        re.eligible(dict(made=YES))
    with pytest.raises(ValueError):
        re.eligible(row(made={"yes": 0.3, "no": 0.3, "unclear": float("nan")})["scores"])


def test_uncertain_recheck_preserves_the_incumbent():
    rows = [row(), row(made=U), row(made=U), row(made=NO)]
    arms = re.decisions(rows, {"core": {1: YES, 2: NO}, "dense": {1: U, 2: U}, "context": {1: TIE, 2: YES}})
    assert arms == dict(base=[0], open=[0, 1, 2], core=[0, 1], dense=[0], context=[0, 2])


def frame_set(a, n):
    return [dict(path=f"{a}_{i}.png", pts=a + (i + 0.5) * 5 / n) for i in range(n)]


def test_view_evidence_order_and_distinct_context():
    obs = [dict(start=x, end=x + 5, frames=frame_set(x, 10), asr={"inside": "quoted"}) for x in [0, 5, 10]]
    group = re.views(obs, 1, frame_set(5, 20))
    main = obs[1]["frames"]
    for name, parts in group.items():
        state, fs = re.message(obs[1], parts)
        body = state["messages"][0]["content"]
        assert [v["image_url"]["url"] for v in body if v["type"] == "image_url"] == [x["path"] for x in fs]
        assert len(fs) == (10 if name == "core" else 20)
        if name == "context":
            assert fs[5:-5] == main
            assert [x["text"] for x in body[1:] if x["type"] == "text"] == ["BEFORE", "TARGET", "AFTER"]
    with pytest.raises(ValueError):
        re.message(obs[1], group["context"][::-1])
    with pytest.raises(ValueError):
        re.views(obs, 0, frame_set(0, 20))


@pytest.mark.parametrize("code,shared", [("P05", {"guest", "essential"}), ("P08", {"story", "playable"})])
def test_role_permutation_preserves_confidence_spectrum(code, shared):
    keys = story.TASKS[code].questions()
    rows = [dict(start=i, scores={k: p for k in keys}) for i, p in enumerate((U, NO, YES))]
    saved = deepcopy(rows)
    changed, src = story.transplant(code, rows, [5.0, 5.0, -1.0])
    assert rows == saved
    assert set(src) == set(keys) - shared
    for k in keys:
        assert [r["scores"][k] for r in changed] == ([U, NO, YES] if k in shared else [YES, U, NO])
    assert all(x == [2, 0, 1] for x in src.values())
    for invalid in ([1], [1, 2, float("nan")]):
        with pytest.raises(ValueError):
            story.transplant(code, rows, invalid)


def test_context_substitution_is_target_preserving():
    from jev_frontiercut.recheck_negative import substitute

    obs = [dict(start=i, end=i + 5, frames=frame_set(i, 10), asr={"inside": "ASR"}) for i in (0, 5, 10)]
    ctx = re.views(obs, 1, frame_set(5, 20))["context"]
    state, frames = re.message(obs[1], ctx)
    data = dict(state=state, frames=frames)
    other = {"frames": frame_set(15, 20)}
    old = deepcopy(data)
    patched, images = substitute(data, other)
    assert images[5:-5] == frames[5:-5]
    assert images[:5] == other["frames"][:5] and images[-5:] == other["frames"][-5:]
    assert [x["image_url"]["url"] for x in patched["messages"][0]["content"] if "image_url" in x] == [
        f["path"] for f in images
    ]
    assert data == old
    _, repeated = substitute(data, None)
    assert repeated == frames[5:10] + frames[5:15] + frames[10:15]


def test_cut_views_compete_at_same_duration():
    from jev_frontiercut import p01_cut as cut

    assert [cut.crop([5, 14.5], v) for v in cut.FIXED] == [[5, 11.5], [6.5, 13.0], [8.0, 14.5]]
    assert {round(b - a, 2) for a, b in [cut.crop([10, 29.5], v) for v in cut.FIXED]} == {16.5}
    with pytest.raises(ValueError):
        cut.crop([15, 18], "late")
    q = cut.questions("action")
    for pos in range(4):
        assert {list(t["criteria"])[pos] for t in q.values()} == set(cut.OPTIONS)


def test_cut_explicit_fallback():
    from jev_frontiercut.p01_cut import decide

    ans = dict(early=0.4, middle=0.05, late=0.4, unclear=0.15)
    assert decide([ans] * 4)["abstained"]
    x = decide([dict(early=0.15, middle=0.05, late=0.2, unclear=0.6)] * 4)
    assert x["abstained"] and x["choice"] == "middle"
    y = decide([dict(early=0.15, middle=0.05, late=0.6, unclear=0.2)] * 4)
    assert y["choice"] == "late" and not y["abstained"]
    with pytest.raises(ValueError):
        decide([ans] * 3)


def test_one_sentence_only_changes_candidate_extent():
    from jev_frontiercut import story_boundary as edge

    words = [
        (0.0, 1.0, "Name."),
        (2.0, 3.0, " New."),
        (3.5, 4.5, " Cut."),
        (5.0, 7.0, " Now."),
        (8.0, 9.0, " Question?"),
    ]
    ss = list(edge.sentence_ranges(words))
    assert edge.extension(words, ss, 3.25, "before", 0)["spoken"] == "Name. New."
    assert edge.extension(words, ss, 3.25, "before", 0, max_sentences=1)["spoken"] == "New."
    assert edge.extension(words, ss, 4.6, "after", 10)["spoken"] == "Now. Question?"
    assert edge.extension(words, ss, 4.6, "after", 10, [])["spoken"] == "Now."
    assert not edge.extension(words, ss, 4.6, "after", 6)
    assert not edge.extension(words, ss, 4.0, "after", 8)
    with pytest.raises(ValueError):
        edge.extension(words, ss, 4.6, "after", 10, max_sentences=0)
    with pytest.raises(ValueError):
        list(edge.sentence_ranges(words[::-1]))


def test_jev_extensions_decline_tie_and_respect_budget():
    from jev_frontiercut import story_boundary as edge

    old = dict(cuts=[[21.0, 300.0], [310.0, 324.0]], duration=293.0)
    items = [
        dict(cut=0, core=[21.0, 300.0], side="before", interval=[15.0, 21.0], margin=0.0),
        dict(cut=0, core=[21.0, 300.0], side="after", interval=[300.0, 306.0], margin=0.10),
        dict(cut=1, core=[310.0, 324.0], side="before", interval=[305.0, 310.0], margin=0.35),
    ]
    a, why = edge.apply_extensions("P08", old, items, True)
    assert [x["reason"] for x in why] == ["added", "overlap", "not_supported"]
    assert a["cuts"] == [[21.0, 300.0], [305.0, 324.0]]
    b, why = edge.apply_extensions("P08", old, items, False)
    assert b["cuts"] == [[15.0, 300.0], [310.0, 324.0]]
    assert [x["reason"] for x in why] == ["added", "budget", "budget"]
    assert old["cuts"] == [[21.0, 300.0], [310.0, 324.0]]
    with pytest.raises(ValueError):
        edge.apply_extensions("P08", old, [dict(items[0], interval=[15.0, 20.0])], True)


def test_score_reference_union_no_double_counting():
    from jev_frontiercut import story_evidence as audit

    cues = {"a": [10.0, 11.0], "b": [10.5, 12.0], "c": [13.0, 17.0]}
    view = audit.trace([[9.0, 10.5], [10.5, 11.5], [16.0, 17.5]], cues)
    assert view["complete"] == ["a"] and view["partial"] == ["b", "c"]
    assert view["reference_seconds"] == 6.0 and view["intersection_seconds"] == 2.5
    assert view["selected_seconds"] == 4.0
    assert len(audit.anchors()) == 9


def test_audio_alignment_with_known_offset():
    import numpy as np
    from jev_frontiercut import story_evidence as audit

    rng = np.random.default_rng(555)
    x = rng.normal(size=3 * 16000)
    assert audit.audio_patch(x, x, 1.5, 1.5) == dict(ncc=1.0, lag_ms=0.0)
    assert audit.audio_patch(x, np.roll(x, 160), 1.5, 1.5) == dict(ncc=1.0, lag_ms=-10.0)
    assert audit.audio_patch(x, np.zeros_like(x), 1.5, 1.5)["ncc"] is None


def test_equal_cost_controls_share_neither_boundaries_nor_extra_time():
    from jev_frontiercut.p01_adaptive import crops

    old = [[1, 10], [10, 18], [20, 29]]
    edits = crops(old, [(True, False), (False, False), (True, True)])
    assert edits["jev"] == [[2.5, 10], [10, 18], [21.5, 27.5]]
    assert edits["shift"] == [[1, 10], [11.5, 16.5], [21.5, 29]]
    for movie in edits.values():
        assert sum(b - a for a, b in movie) == pytest.approx(21.5)
        assert all(a <= c < d <= b for (a, b), (c, d) in zip(old, movie, strict=True))
    with pytest.raises(ValueError):
        crops(old, [(1, False)] * 3)
    with pytest.raises(ValueError):
        crops([[0, 2]], [(True, True)])
    with pytest.raises(ValueError):
        crops(old, [(False, True)])


def test_blind_controls_require_both_orders():
    from jev_frontiercut.story_blind import direction

    assert direction("A", "B") == "left"
    assert direction("B", "A") == "right"
    assert direction("T", "T") == "tie"
    assert direction("U", "U") == "unknown"
    for pair in ["AA", "BB", "AT", "UB", "TU"]:
        assert direction(*pair) == "order_unstable"
    with pytest.raises(ValueError):
        direction("a", "B")


def test_role_null_permutation_blocks_and_joint_answers():
    from jev_frontiercut.story_null import change, mapping

    rows = [
        dict(
            start=i, end=i + 1, scores=dict(first=YES if i % 2 else NO, second=NO if i % 2 else YES, guest=U)
        )
        for i in range(100)
    ]
    backup = deepcopy(rows)
    m = mapping(rows, 20261220, 10)
    assert sorted(m) == list(range(100))
    assert any(i != j for i, j in enumerate(m)) and all(i // 10 == j // 10 for i, j in enumerate(m))
    r = change(rows, ("first", "second"), "local", 0)
    assert all(
        x["scores"] == rows[j]["scores"] and x["start"] == i
        for i, (x, j) in enumerate(zip(r, m, strict=True))
    )
    swapped = change(rows, ("first", "second"), "rotate", 1)
    assert swapped[0]["scores"]["first"] == YES and swapped[0]["scores"]["second"] == NO
    assert all(x["scores"]["guest"] == U for x in swapped)
    mean = change(rows, ("first", "second"), "mean", 0)
    assert mean[3]["scores"]["second"]["yes"] == pytest.approx(0.28)
    assert rows == backup
    with pytest.raises(ValueError):
        change(rows, ("first", "second"), "rotate", 2)


def test_interview_counts_evidence_in_the_assigned_chapter_only():
    from jev_frontiercut.story_null import measure

    sel = dict(
        cuts=[[1.0, 3.0], [5.0, 8.0], [10.0, 12.0]],
        chapters=[["chemistry", [[1.0, 3.0]]], ["hall", [[5.0, 8.0]]], ["davis", [[10.0, 12.0]]]],
    )
    stats = measure(sel, sel, {"A1": [1.0, 2.0], "B2": [2.0, 2.5], "B3": [6.0, 8.0], "C1": [9.0, 11.0]})
    assert stats["whole"] == 2
    assert stats["fraction"] == pytest.approx(4 / 7)
    assert stats["same"] == 1 and stats["retained"] == 1 and stats["iou"] == 1


def test_wordlist_ablation_changes_no_speaker_or_length_checks():
    from jev_frontiercut import story_cues as cue

    row = dict(
        start=1,
        end=34,
        asr=dict(inside="When I was a chemist, I also studied biology."),
        scores=dict(chemistry=YES, guest=YES, essential=NO),
    )
    full = cue.spans([row], "chemistry", 0, "full")
    assert full == cue.original._spans([row], "chemistry", 0)
    assert full[0][2] - cue.spans([row], "chemistry", 0, "gate")[0][2] == pytest.approx(0.46)
    plain = dict(row, asr=dict(inside="I made a different choice."))
    assert not cue.spans([plain], "chemistry", 0, "gate")
    assert len(cue.spans([plain], "chemistry", 0, "none")) == 1
    host = dict(row, scores={**row["scores"], "guest": NO})
    for bad in [host, dict(plain, end=12), dict(plain, asr=dict(inside="A question?"))]:
        assert not cue.spans([bad], "chemistry", 0, "none")
    assert cue.editor("none").__globals__ is not cue.original.pick.__globals__


def test_beats_use_both_probabilities_but_never_the_reference():
    from jev_frontiercut import story_beats as beat

    raw = "1. First?\n2. Second?\n3. Third?"
    spec = beat.specification(raw)
    assert len(spec) == 6 and "Third?" in spec["davis_outcome"][0]
    assert beat.combine([YES, NO], 1, "jobs") == NO
    assert beat.combine([YES, NO], 1, "reversed") == YES
    assert beat.combine([YES, NO], 1, "average") == beat.combine([YES, NO], 0, "average")
    with pytest.raises(ValueError):
        beat.specification("missing cards")


def test_allocation_rotations_separate_semantic_preference_from_position_bias():
    from jev_frontiercut import story_allocate as bank

    qs = bank.questions("P05", "1. A?\n2. B?\n3. C?")

    def voted(chosen, options):
        return {"probabilities": {x: float(x == chosen) for x in options}}

    by_position = {k: voted(next(iter(v["criteria"])), v["criteria"]) for k, v in qs.items()}
    got = bank.joint(by_position, qs)
    assert set(got["mean"].values()) == {0.2} and got["slot"] == [0] * 5
    stable = {k: voted("davis", v["criteria"]) for k, v in qs.items()}
    correct = bank.joint(stable, qs)
    assert correct["mean"]["davis"] == 1 and sorted(correct["slot"]) == list(range(5))
    stable["job_0"]["probabilities"]["davis"] = float("nan")
    with pytest.raises(ValueError):
        bank.joint(stable, qs)


def test_same_distribution_and_fixed_shared_fields():
    from jev_frontiercut import story_allocation as a

    roles = ("chemistry", "hall", "davis")
    rows = [dict(scores={**dict.fromkeys(roles, x), "guest": YES, "essential": U}) for x in [NO, YES]]
    assigned = a.assign("P05", rows, {r: [1.0, 0.0] for r in roles})
    assert assigned[0]["scores"]["chemistry"] == YES and rows[0]["scores"]["chemistry"] == NO
    assert assigned[1]["scores"]["essential"] == U
    with pytest.raises(ValueError):
        a.assign("P05", rows, {"chemistry": [0.0, 1.0]})


def test_chapter_overlap_cannot_double_count_or_cross_chapters():
    from jev_frontiercut import story_cues as cue

    p = dict(seconds=42, chapters=[dict(id=r, cuts=[[10 * i, 10 * i + 10]]) for i, r in enumerate(cue.ROLES)])
    stats = cue.measure(
        p,
        {
            "A1-0-0": [0.0, 7.0],
            "A1-0-1": [0.0, 7.0],
            "A1-1-0": [5.0, 8.0],
            "B4-0-0": [1.0, 5.0],
            "C1-0-0": [19.0, 23.0],
        },
    )
    assert stats["fraction"] == pytest.approx(11 / 30)
    assert stats["whole"] == 3 and stats["paired"] == 1


def test_panel_rotations_and_exact_legal_budget():
    from jev_frontiercut import story_panel as panel

    assert len(panel.orders()) == 8
    for i in range(4):
        assert all([r[i] for r in panel.orders()].count(k) == 2 for k in panel.CANDIDATES)
    qs = panel.tasks(["first", "second", "third"], 1)
    fake = {k: dict(probabilities={r: float(r == "two") for r in q["criteria"]}) for k, q in qs.items()}
    got = panel.restore(fake, panel.orders()[3], "answer")
    assert got[panel.orders()[3][1]] == 1

    def chapter(i, k):
        begin = 200 * i
        width = 90 if k == "single" else 50
        return {"cuts": [[begin, begin + width], [begin + width, begin + width * 2]]}

    bank = [{k: chapter(i, k) for k in panel.CANDIDATES} for i in range(3)]
    score = {"manual": 0.25, "single": 0.6, "auto_role": 0.05, "salience": 0.02, "unclear": 0.08}
    assert panel.recipe(bank, ["single"] * 3) is None
    ask, edl = panel.select(bank, [score] * 3)
    assert ask["changed"] == [0, 1, 2] and ask["selected"] == ["manual"] * 3 and edl["seconds"] == 312
    ask, _ = panel.select(bank, [dict(score, unclear=0.9)] * 3)
    assert ask["locked"] == [0, 1, 2] and ask["feasible"] == 1


def test_basket_veto_keeps_definitive_negative_separate():
    from jev_frontiercut import p01_veto as gate

    rows = [
        row(),
        row(edit=NO),
        row(made=U),
        row(made=U, edit=NO),
        row(made=NO),
        row(made=TIE),
        row(live=U, made=U),
    ]
    assert gate.groups(rows) == ([0, 1], [2, 3])
    results = gate.decide(rows, {2: YES, 3: dict(yes=0.8, no=0.1, unclear=0.1)})
    assert results["old"] == [0, 2] and results["confirmed"] == [0, 1, 2]
    assert results["expanded"] == [0, 2, 3] and results["both"] == [0, 1, 2, 3]
    assert results["quota"] == [0, 3] and results["no_review"] == [0, 2]
    assert results["budget"] == [0, 2]


def test_fake_flanks_change_only_preceding_images():
    from jev_frontiercut import p01_lead as lead

    obs = [
        dict(
            start=i * 5,
            end=i * 5 + 5,
            asr={},
            frames=[dict(path=str(i * 10 + j), pts=i * 5 + j * 0.5) for j in range(10)],
        )
        for i in range(5)
    ]
    true, frames = lead.observe(obs, 1, "lead")
    wrong, fake = lead.observe(obs, 1, "fake44", 3)
    assert frames[5:] == fake[5:] == obs[1]["frames"] and frames[:5] != fake[:5]
    assert true["messages"][0]["content"][7:] == wrong["messages"][0]["content"][7:]
    for name in lead.ALL:
        state, ordered = lead.observe(obs, 1, name, None if name in lead.TRUE else 3)
        assert [
            x["image_url"]["url"] for x in state["messages"][0]["content"] if x["type"] == "image_url"
        ] == [f["path"] for f in ordered]
    with pytest.raises(ValueError):
        lead.observe(obs, 1, "lead", 3)
    with pytest.raises(ValueError):
        lead.observe(obs, 1, "fake44", 2)
    assert lead.rank([1], [2, 3], {2: NO, 3: U}, 2) == [1]


def test_endpoints_and_edits_use_different_time_axes():
    from jev_frontiercut.p01_attribution import origin
    from jev_frontiercut.recheck_explorer import intersection

    rows = [dict(**row(), start=i * 5, end=i * 5 + 5) for i in range(3)]
    t = origin(rows, [dict(id="evt", start_s=3.0, action_s=5.0, end_s=8.0)])
    assert list(t) == [1] and t[1]["need_lead"] and not t[1]["need_trail"]
    blocks = [
        dict(source=[3.0, 5.0], output=[7.0, 9.0], topic="A"),
        dict(source=[5.0, 7.0], output=[9.0, 11.0], topic="A"),
    ]
    assert intersection(dict(a=4.0, b=6.0, chapter="A"), blocks) == dict(
        status="完整", offset=8.0, seconds=2.0
    )
    assert intersection(dict(a=4.0, b=8.0, chapter="A"), blocks)["status"] == "部分"
    assert intersection(dict(a=5.0, b=7.0, chapter="B"), blocks)["status"] == "别章"
    assert intersection(dict(a=7.0, b=9.0), blocks)["status"] == "缺失"


def test_claim_support_is_semantic_not_letter_agreement():
    from jev_frontiercut.story_claims import messages, verdict

    def answer(a, b):
        return dict(key="anon", mass=0.9, p=dict(A=a, B=b, T=0.1, U=0.1))

    a, b = answer(0.7, 0.1), answer(0.1, 0.7)
    assert verdict(a, b)["state"] == "yes"
    assert verdict(b, a)["state"] == "no"
    assert verdict(a, a)["state"] == "disagree"
    tied = answer(0.4, 0.4)
    assert verdict(tied, tied)["state"] == "disagree"
    q1, q2 = (messages("claim", ["first", "second"], f) for f in [False, True])
    assert q1[1] == q2[1]
    assert "A. The speech clearly" in q1[0]["content"]
    assert "B. The speech clearly" in q2[0]["content"]
    with pytest.raises(ValueError):
        verdict(answer(0.76, 0.6), a)


def test_claim_checks_block_unreliable_auxiliary_scores():
    from jev_frontiercut.story_claims import checks

    def control(yes, total=20):
        return {str(i): dict(state="yes" if i < yes else "no") for i in range(total)}

    base = dict(positive=control(16), empty=control(1), unrelated=control(1))
    assert checks(base)["eligible"]
    for change in [dict(positive=control(15)), dict(empty=control(2)), dict(unrelated=control(2))]:
        assert not checks({**base, **change})["eligible"]
    with pytest.raises(ValueError):
        checks({**base, "empty": control(0, 19)})
    for i in range(15):
        base["empty"][str(i)]["state"] = "disagree"
    assert checks(base)["eligible"]
    base["unrelated"]["10"]["state"] = "disagree"
    assert not checks(base)["eligible"]


def test_claim_cuts_hide_timecodes_and_group_words_by_midpoint():
    from jev_frontiercut.story_claims import transcript

    words = [(0, 1, " a"), (1.5, 2.5, " b"), (2.5, 3, " c"), (3, 4, " d")]
    assert transcript(words, [(0, 2), (2, 3)]) == ["a", "b c"]
    assert transcript(words, [(2, 3), (0, 2)]) == ["b c", "a"]
    assert transcript(words, []) == []


def test_flank_substitution_keeps_question_target_and_unchanged_side():
    from jev_frontiercut.p01_flanks import change

    obs = [
        dict(
            start=i,
            end=i + 1,
            asr=str(i),
            frames=[dict(pts=i + (j + 0.5) / 10, path=f"img{i}-{j}") for j in range(10)],
        )
        for i in range(8)
    ]
    original = deepcopy(obs)
    for side in ("before", "after", "both"):
        state, frames = change(obs, 1, 6, side)
        assert frames[5:15] == obs[1]["frames"]
        assert frames[:5] == obs[0 if side == "after" else 5]["frames"][-5:]
        assert frames[15:] == obs[2 if side == "before" else 7]["frames"][:5]
        body = state["messages"][0]["content"]
        assert [v["image_url"]["url"] for v in body if v["type"] == "image_url"] == [
            v["path"] for v in frames
        ]
        assert body[0]["text"].endswith('"1"')
    assert obs == original
    for donor in (1, 2, 3, 7):
        with pytest.raises(ValueError):
            change(obs, 1, donor, "both")


def test_flank_diagnosis_counts_only_selected_center_hits():
    from jev_frontiercut.p01_flanks import measure_views

    rows = {4: YES, 6: dict(yes=0.8, no=0.1, unclear=0.1), 7: NO}
    changed = {4: rows[6], 6: YES, 7: NO}
    stats = measure_views([4, 6, 7], dict(real=rows, other=changed), {6: dict(event="E")}, 1)
    assert stats["real"]["hit"] == ["E"]
    assert stats["other"]["hit"] == [] and stats["other"]["matches"] == 0


def sample_response(token, preferred="A", status="yes"):
    return dict(
        token=token,
        code="test",
        status="complete",
        reason="synthetic unit test",
        choices=["equal", "unsure", "equal", preferred],
        views=[dict(side=x, suitable=status, watched=True, recall="unit test") for x in "AB"],
    )


def test_opposite_orders_must_be_decoded_before_preferences():
    from jev_frontiercut import reader_pack as reader

    sources = {"test": dict(media=[dict(tag="first"), dict(tag="second")])}
    packets = reader.assignments(sources)
    reader.validate_orders(sources, packets)
    entries = [v["test"] for v in packets.values()]
    x, y = [sample_response(v["token"]) for v in entries]
    assert reader.decide(entries, [x, y])["result"] == "unresolved"
    y["choices"][-1] = "B"
    assert reader.decide(entries, [x, y])["preferred"] == entries[0]["films"]["A"]["tag"]
    y["views"][1]["suitable"] = "unsure"
    assert reader.decide(entries, [x, y])["result"] == "unresolved"
    both = [sample_response(v["token"], status="no") for v in entries]
    assert reader.decide(entries, both)["result"] == "neither"
    equal = [sample_response(v["token"], "equal") for v in entries]
    assert reader.decide(entries, equal)["result"] == "equal"
    packets["2"]["test"]["films"] = packets["1"]["test"]["films"]
    with pytest.raises(ValueError):
        reader.validate_orders(sources, packets)


def test_reader_intake_requires_complete_nonduplicated_local_records():
    from jev_frontiercut import reader_pack as reader

    sources = {"test": dict(media=[dict(tag="first"), dict(tag="second")])}
    packets = reader.assignments(sources)
    a, b = [sample_response(v["test"]["token"]) for v in packets.values()]
    assert len(reader.validate_all(packets, [a, b])) == 2
    for pair in [
        [a],
        [a, a],
        [a, b, b],
        [a, dict(b, token="mock")],
        [a, dict(b, reason=" ")],
        [a, dict(b, choices=["Y"] * 4)],
    ]:
        with pytest.raises(ValueError):
            reader.validate_all(packets, pair)
    skipped = dict(code="test", token=b["token"], status="skip", reason="familiar")
    assert len(reader.validate_all(packets, [a, skipped])) == 2
    assert reader.decide([v["test"] for v in packets.values()], [a, skipped])["result"] == "insufficient"
    b["views"][0]["watched"] = False
    with pytest.raises(ValueError):
        reader.validate_all(packets, [a, b])


def test_quoted_brief_is_only_data_in_anonymous_page():
    from jev_frontiercut import reader_pack as reader

    html = reader.page([dict(brief="</script><b>brief</b>")])
    assert not any(t in html for t in ["__REVIEW_DATA__", "</script><b>", "/data/", "manual_jev"])
    assert "textContent=data.brief" in html


def test_order_replay_does_not_hide_disagreements_in_means():
    from jev_frontiercut import p01_order as order

    table = {2: [YES, YES, NO], 8: [NO, NO, YES]}
    summary = order.summarize(table, {8: "hit"}, 1)
    assert summary["agree"] == 0
    assert summary["votes"] == {"2": 1, "1": 1}
    assert summary["results"]["third"]["hits"] == ["hit"]
    assert summary["union"] == [2, 8] and not summary["stable"]
    with pytest.raises(ValueError):
        order.variants([YES, NO])


def test_position_control_preserves_wording_and_balances_slots():
    from jev_frontiercut import p01_position as pos

    reference = pos.questions("abc")
    grid = []
    for k in pos.BATCH:
        qs = pos.questions(k)
        assert list(qs) == list(reference)
        assert all(q == reference["outcome0"] for q in qs.values())
        grid.append([list(q["criteria"]).index("yes") for q in qs.values()])
    assert all(sorted(xs) == [0, 1, 2] for xs in [*grid, *zip(*grid, strict=True)])
    for i, s in enumerate(pos.SOLO):
        assert list(pos.questions(s)) == ["outcome0"]
        assert list(pos.questions(s)["outcome0"]["criteria"]) == list(reference[f"outcome{i}"]["criteria"])


def test_position_recovers_only_the_injected_effect():
    from jev_frontiercut import p01_position as pos

    for axis in ("slot", "option"):
        rows = {
            k: dict(seq=[[YES, NO, U][i if axis == "option" else j] for j, i in enumerate(order)])
            for k, order in pos.ORDERS.items()
        }
        stats = pos.describe({1: rows})
        other = "slot" if axis == "option" else "option"
        assert stats[f"{axis}_range"] == pytest.approx(0.36)
        assert stats[f"{other}_range"] == pytest.approx(0)
        assert stats["abc_nine_mae"] == pytest.approx(0)
    with pytest.raises(ValueError):
        pos.matrix({**rows, "abc": {"seq": [YES]}})


def test_story_position_preserves_every_question_and_its_option_order():
    from jev_frontiercut import pilot
    from jev_frontiercut import story_position as position

    spec = {
        name: (name + "?", {"yes": "Yes", "no": "No", "unclear": "Cannot tell"}) for name in ("go", "stop")
    }
    questions = pilot.tasks(spec)
    old = position.arrange(questions, list(spec), "old")
    reverse = position.arrange(questions, list(spec), "reversed")
    grouped = position.arrange(questions, list(spec), "grouped")
    assert old == reverse == grouped
    assert list(reverse) == ["stop0", "go0", "stop1", "go1", "stop2", "go2"]
    assert list(grouped) == ["go0", "go1", "go2", "stop0", "stop1", "stop2"]
    assert all(list(grouped[k]["criteria"]) == list(old[k]["criteria"]) for k in old)
    with pytest.raises(ValueError):
        position.arrange(grouped, list(spec), "reversed")


def test_story_choice_rotation_uses_original_keys_after_permutation():
    from jev_frontiercut import story_position as position

    base = [{"scores": {"a": YES, "b": U}}]
    moved = [{"scores": {"b": YES, "a": YES}}]
    values = position.changes(base, moved)
    assert values["a"]["mae"] == 0 and values["b"]["flips"] == 1
    assert values["b"]["delta"] == pytest.approx(0.10)


def test_story_order_overlap_only_credits_complete_intervals():
    from jev_frontiercut import story_order

    base = {"cuts": [[0, 2], [4, 5]]}
    trial = {"cuts": [[0, 3], [6, 7]]}
    out = story_order.inspect_plan("P08", base, trial, {"speaker": [0, 2], "wish": [2.5, 3.5]})
    assert out["whole"] == 1
    assert out["iou"] == pytest.approx(2 / 5)
    assert not out["same"] and out["seconds"] == 4
    assert story_order.inspect_plan("P08", base, None, {}) == {"feasible": False}


def test_trace_swaps_exactly_one_role_on_aligned_evidence():
    from jev_frontiercut.story_trace import replace_role

    a = [dict(start=0, end=5, asr="speech", scores={"guest": YES, "hall": U})]
    b = [dict(start=0, end=5, asr="speech", scores={"guest": U, "hall": NO})]
    seen = deepcopy(a)
    x = replace_role(a, b, "hall")
    assert x[0]["scores"] == {"guest": YES, "hall": NO}
    assert a == seen
    with pytest.raises(ValueError):
        replace_role(a, [dict(b[0], asr="mismatch")], "guest")


def test_recut_does_not_count_internal_boundaries_as_lost_time():
    from jev_frontiercut.story_trace import diff

    original = {"cuts": [[818.39, 846.25], [846.43, 889.22]]}
    later = {"cuts": [[818.39, 867.24], [867.24, 889.22]]}
    assert diff(original, later)["replaced"] == 0.18
    assert diff({"cuts": [[0, 1], [1, 4]]}, {"cuts": [[0, 4]]})["replaced"] == 0.0


def test_recheck_includes_each_source_decision_in_merged_cuts():
    from jev_frontiercut.story_recheck import chosen

    rows = [dict(start=n, end=n + 1) for n in range(4)]
    movie = dict(cuts=[[0, 2], [3, 4]], beats=[{"index": k} for k in (0, 1, 3)])
    interview = dict(cuts=movie["cuts"], chapters=[dict(rows=[[0, 1], [3, 3]])])
    assert chosen(movie, rows) == chosen(interview, rows) == {0, 1, 3}
    with pytest.raises(ValueError):
        chosen(dict(movie, beats=movie["beats"][1:]), rows)


def test_recheck_combines_only_requested_rows_and_preserves_evidence():
    from jev_frontiercut.story_recheck import recheck

    left = [dict(start=i, end=i + 1, asr="here", scores={"a": YES}, key="one") for i in (0, 1)]
    right = [dict(x, scores={"a": NO}, key="two") for x in left]
    old = deepcopy(left)
    changed = recheck(left, right, {1})
    assert changed[0] == left[0]
    assert changed[1]["scores"]["a"]["yes"] == pytest.approx(0.28)
    assert changed[1]["key"] is None and left == old
    assert recheck(left, right, {0, 1}) == recheck(right, left, {0, 1})
    with pytest.raises(ValueError):
        recheck(left, right[::-1], {1})
    with pytest.raises(ValueError):
        recheck(left, right, {2})


def test_recheck_rejects_role_drift_and_nonprobabilities():
    from jev_frontiercut.story_recheck import average

    for other in (
        dict(b=NO),
        dict(a={"no": 1}),
        dict(a=dict(YES, no=0.8)),
        dict(a=dict(YES, yes=float("nan"))),
    ):
        with pytest.raises(ValueError):
            average(dict(a=YES), other)


def test_recheck_compares_same_chapter_only():
    from jev_frontiercut.story_recheck import compare

    x = dict(cuts=[[0, 3], [3, 4]], chapters=[dict(id="a", cuts=[[0, 3]]), dict(id="b", cuts=[[3, 4]])])
    y = dict(cuts=[[0, 1], [1, 4]], chapters=[dict(id="a", cuts=[[0, 1]]), dict(id="b", cuts=[[1, 4]])])
    out = compare("P05", x, y)
    assert out["iou"] == pytest.approx(2 / 6)
    assert not out["same"] and out["only_first"] == out["only_second"] == 2
    assert compare("P08", x, y)["iou"] == 1
    assert compare("P05", x, None) == {"feasible": False}


def test_recheck_follows_new_winners_without_double_counting():
    from jev_frontiercut.story_followup import follow

    def plan(i):
        return {"cuts": [[i, i + 1]], "beats": [{"index": i}]}

    seen = []

    def select(items):
        seen.append([i for i, x in enumerate(items) if x["key"] is None])
        return plan(1 if len(seen) == 1 else 0)

    a = [dict(start=i, end=i + 1, asr="text", scores={"a": YES}, key="first") for i in range(3)]
    b = [dict(x, scores={"a": NO}, key="second") for x in a]
    out = follow(a, b, plan(0), select)
    assert seen == [[0], [0, 1]]
    assert out["rechecked"] == [0, 1] and out["plan"] == plan(0)
    assert [s["added"] for s in out["steps"]] == [[0], [1]]
    assert all(x["key"] == "first" for x in a)


def test_recheck_stops_when_no_legal_sequence_remains():
    from jev_frontiercut.story_followup import follow

    a = [dict(start=0, end=1, asr="text", scores={"a": YES}, key="first")]
    plan = {"cuts": [[0, 1]], "beats": [{"index": 0}]}
    out = follow(a, a, plan, lambda _: None)
    assert out["plan"] is None and out["steps"] == [dict(added=[0], plan=None)]
