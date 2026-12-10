import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing

import pytest

from pilot_assessment.scene_assessment.briefing_history import save_session


def report(*, pilot="P1", version="v1", scene="SCN-001", score=70.0):
    return {
        "method_version": version,
        "pilot": pilot,
        "scene_id": scene,
        "status": "pass",
        "subjects": [
            {
                "id": "stop",
                "name": "定点停止",
                "status": "pass",
                "estimate": {"score": score},
                "performances": [
                    {"ability_group": "位置", "grade": "D"},
                    {"ability_group": "位置", "grade": "U"},
                    {"ability_group": "安全", "grade": "N"},
                    {"ability_group": "位置", "grade": None},
                ],
            }
        ],
    }


def test_retry_replaces_scores_preserving_order_and_group_counts(tmp_path):
    db = tmp_path / "nested" / "history.sqlite"
    assert len(save_session(db, "P1", "flight-a", report())) == 1
    save_session(db, "P1", "flight-b", report())
    history = save_session(db, "P1", "flight-a", report(score=80.0))
    assert [s["session_id"] for s in history] == ["flight-a", "flight-b"]
    subject = history[0]["subjects"][0]
    assert subject["score"] == 80.0
    assert subject["grade_counts"] == {"D": 1, "A": 0, "U": 1, "N": 1, "missing": 1}
    assert subject["ability_groups"]["位置"]["missing"] == 1


def test_versions_pilots_and_scenes_are_isolated(tmp_path):
    db = tmp_path / "history.sqlite"
    save_session(db, "P1", "flight", report())
    save_session(db, "P1", "flight", report(scene="SCN-002"))
    new = save_session(db, "P1", "flight", report(version="v2", score=100))
    other = save_session(db, "P2", "flight", report(pilot="P2", score=22))
    assert len(new) == 1 and new[0]["method_version"] == "v2"
    assert len(other) == 1 and other[0]["subjects"][0]["score"] == 22
    original = save_session(db, "P1", "flight", report())
    assert [s["scene_id"] for s in original] == ["SCN-001", "SCN-002"]


def test_unscored_subject_keeps_none_and_incomplete_status(tmp_path):
    data = report()
    data.update(status="incomplete")
    data["subjects"][0].update(id="hover", estimate=None, status="incomplete", performances=[])
    entry = save_session(tmp_path / "archive.db", "P1", "A", data)[0]
    assert entry["status"] == "incomplete"
    assert entry["subjects"][0]["status"] == "incomplete"
    assert entry["subjects"][0]["score"] is None


def test_concurrent_retries_create_one_row(tmp_path):
    db = tmp_path / "history.db"
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: save_session(db, "P1", "same", report()), range(12)))
    assert all(len(history) == 1 for history in results)
    with closing(sqlite3.connect(db)) as conn:
        assert conn.execute("SELECT count(*) FROM briefing_sessions").fetchone() == (1,)


def test_invalid_session_does_not_replace_existing_row(tmp_path):
    db = tmp_path / "history.db"
    original = save_session(db, "P1", "flight", report())
    with pytest.raises(ValueError):
        save_session(db, "P1", "flight", report(score=float("nan")))
    with pytest.raises(ValueError):
        save_session(db, "P1", "flight", report(pilot="someone else"))
    with pytest.raises(ValueError):
        save_session(db, "P1", "  ", report())
    history = save_session(db, "P1", "flight-2", report())
    assert history[0] == original[0]
