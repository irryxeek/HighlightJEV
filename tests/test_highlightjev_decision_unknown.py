"""Offline query-gate counterfactuals must not invent value evidence or model responses."""

from highlightjev.decision_unknown_diagnosis import blocker, gate, state


def sample(match, suff, value=2.0):
    return {"request": {"match": {"probabilities": match, "state": state(match, .7)},
                        "model_assessed_sufficient": {"probabilities": suff, "state": state(suff, .7)}},
            "dimensions": {"one": {"fusion_value": value}, "two": {"fusion_value": None}}}


def test_resolved_negative_is_blocked_by_sufficiency_in_original_policy():
    w = sample([.1, .9], [.1, .9])
    assert blocker(w) == "suff_only"
    assert gate(w, .7, .7) is None
    assert gate(w, .7, None) == 0


def test_change_sufficiency_only_and_preserve_match_gate():
    w = sample([.8, .2], [.65, .35])
    assert gate(w, .7, .7) is None and gate(w, .7, .6) == 2
    both = sample([.6, .4], [.65, .35])
    assert blocker(both) == "both" and gate(both, .7, .6) is None


def test_removed_gate_does_not_invent_unknown_grade():
    w = sample([.8, .2], [.8, .2], None)
    assert gate(w, None, None) is None
    assert gate(w, .7, .7) is None


def test_half_probability_tie_remains_unresolved():
    assert state([.5, .5], .5) == "unresolved"
    assert gate(sample([.5, .5], [.8, .2]), .5, .5) is None


def test_match_gate_can_be_isolated_without_sufficiency_bypass():
    w = sample([.6, .4], [.8, .2])
    assert blocker(w) == "match_only" and gate(w, None, .7) == 2
    assert gate(sample([.8, .2], [.2, .8]), None, .7) is None
