from __future__ import annotations

import pytest

from pilot_assessment.scene_assessment.briefing_bayes import score_subject


def test_stop_case_updates_only_on_the_initial_longitudinal_u():
    # A 15.38 m undershoot is U. The initial lateral position was acceptable.
    rows = [
        {"key": key, "grade": grade, "event": event}
        for event, keys, grades in (
            ("deceleration", "trk2_lat trk2_hdg smo_pp smo_H lat2 smo_B", "DDDADN"),
            ("initial stop", "init_lon", "U"),
            ("end", "fin_lon fin_lat fin_hdg stop_mv stop_ineff stop_rev", "DDDUAU"),
        )
        for key, grade in zip(keys.split(), grades, strict=True)
    ]
    result = score_subject("stop", rows)
    assert result is not None
    assert result["score"] == pytest.approx(74.30414752393291)
    assert result["sd"] == pytest.approx(14.491826494593344)
    assert result["bands"] == pytest.approx(
        {"low": 0.01156351, "mid": 0.21527926, "high": 0.77315722}
    )
    assert [entry["score"] for entry in result["timeline"]] == pytest.approx(
        [73.08743239670864, 65.09931051875527, 74.30414752393291]
    )
    assert len(result["grid"]) == len(result["posterior"]) == 9
    assert sum(result["posterior"]) == pytest.approx(1)
    assert result["posterior"][-1] == pytest.approx(0.2728613411924959)


@pytest.mark.parametrize(("initial", "final"), [("init_lon", "fin_lon"), ("init_lat", "fin_lat")])
def test_initial_position_only_contributes_on_u(initial, final):
    # Hold all observed terminal evidence fixed, including high-grade final positions.
    terminal = [
        {"key": key, "grade": "D"}
        for key in ("fin_lon", "fin_lat", "fin_hdg", "stop_mv", "stop_ineff", "stop_rev")
    ]
    baseline = score_subject("stop", terminal)
    assert baseline is not None and baseline["score"] > 80
    for inactive in ("A", "D", "N", None):
        acceptable = [{"key": initial, "grade": inactive}, *terminal]
        assert score_subject("stop", acceptable) == baseline
    breach = score_subject("stop", [{"key": initial, "grade": "U"}, *terminal])
    assert breach is not None and breach["score"] < baseline["score"]
    # Terminal position always updates across all three grades.
    final_scores = []
    for grade in ("U", "A", "D"):
        result = score_subject("stop", [{"key": final, "grade": grade}])
        assert result is not None
        final_scores.append(result["score"])
    assert final_scores[0] < final_scores[1] < final_scores[2]


def test_three_vertical_instances_share_one_subject_posterior():
    # Archive 13_55_01: second movement started in the wrong direction.
    keys = ("s5_start", "s5_heave", "s5_acc", "s5_mv", "s5_ineff", "s5_rev")
    rows = [
        {"key": key, "grade": grade, "instance": step, "event": "review"}
        for step, grades in enumerate(("DDDDDD", "UDDDDD", "DDDDDD"))
        for key, grade in zip(keys, grades, strict=True)
    ]
    result = score_subject("vertical", rows)
    assert result is not None
    assert result["score"] == pytest.approx(88.96625676617265)
    assert result["sd"] == pytest.approx(5.212076247796197)
    assert [point["instance"] for point in result["timeline"]] == [0, 1, 2]
    assert result["timeline"][0]["score"] == pytest.approx(84.16936079805406)


def test_missing_and_untriggered_do_not_change_available_evidence():
    facts = [{"key": "trk2_lat", "grade": "D"}]
    only_observed = score_subject("stop", facts)
    assert only_observed == score_subject(
        "stop", [*facts, {"key": "trk2_hdg", "grade": None}, {"key": "smo_B", "grade": "N"}]
    )
    assert only_observed is not None
    triggered = score_subject("stop", [*facts, {"key": "smo_B", "grade": "U"}])
    assert triggered is not None
    assert triggered["score"] < only_observed["score"]
    assert score_subject("stop", [{"key": "init_lon", "grade": "D"}]) is None
    assert score_subject("straight", [{"key": "speed", "grade": None}]) is None
    assert score_subject("translation", []) is None
    assert score_subject("hover", []) is None


@pytest.mark.parametrize(
    ("subject", "rows", "reason"),
    [
        ("stop", [{"key": "fin_hdg", "grade": "D"}] * 2, "Duplicate performance"),
        ("stop", [{"key": "smo_B", "grade": "N"}] * 2, "Duplicate performance"),
        ("stop", [{"key": "fin_lon", "grade": "N"}], "Invalid grade"),
        (
            "stop",
            [{"key": "init_lon", "grade": "U"}, {"key": "init_over", "grade": "U"}],
            "Unknown performance",
        ),
        ("stop", [{"key": "smo_B", "grade": "A"}], "Invalid grade"),
        ("straight", [{"key": "speed", "grade": "X"}], "Invalid grade"),
        ("straight", [{"key": "fin_lon", "grade": "D"}], "Unknown performance"),
        ("unknown", [], "Unknown briefing subject"),
    ],
)
def test_invalid_observations_are_rejected(subject, rows, reason):
    with pytest.raises(ValueError, match=reason):
        score_subject(subject, rows)
