"""Persist per-sortie summaries for one pilot, isolated by assessment version."""

import json
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path


def _identity(value: str, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} 需要非空文本。")
    return value.strip()


def _grade_counts():
    return dict.fromkeys(("D", "A", "U", "N", "missing"), 0)


def _summary(subject):
    counts = _grade_counts()
    groups = {}
    for performance in subject["performances"]:
        grade = performance["grade"] or "missing"
        counts[grade] += 1
        group = performance.get("ability_group")
        if group:
            if group not in groups:
                groups[group] = _grade_counts()
            groups[group][grade] += 1
    estimate = subject["estimate"]
    return {
        "id": subject["id"],
        "name": subject["name"],
        "status": subject["status"],
        "score": estimate["score"] if estimate is not None else None,
        "grade_counts": counts,
        "ability_groups": groups,
    }


@contextmanager
def pending_session(db: Path, pilot: str, session_id: str, report: dict):
    """Expose the tentative history, committing only after the caller finishes its work."""
    pilot = _identity(pilot, "pilot")
    session_id = _identity(session_id, "session_id")
    version = _identity(report["method_version"], "method_version")
    scene = _identity(report["scene_id"], "scene_id")
    if report.get("pilot") is not None and _identity(report["pilot"], "report.pilot") != pilot:
        raise ValueError("报告的飞行员与写入个人档案的飞行员不一致。")
    summary = {
        "session_id": session_id,
        "scene_id": scene,
        "method_version": version,
        "status": report["status"],
        "subjects": [_summary(subject) for subject in report["subjects"]],
    }
    serialized = json.dumps(summary, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    db = Path(db)
    db.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(db, timeout=15)) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS briefing_sessions (
                id INTEGER PRIMARY KEY,
                pilot TEXT NOT NULL,
                method_version TEXT NOT NULL,
                session_id TEXT NOT NULL,
                scene_id TEXT NOT NULL,
                summary_json TEXT NOT NULL,
                UNIQUE (pilot, method_version, session_id, scene_id)
            )
        """)
        conn.execute(
            """
            INSERT INTO briefing_sessions
                (pilot, method_version, session_id, scene_id, summary_json)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(pilot, method_version, session_id, scene_id)
            DO UPDATE SET summary_json=excluded.summary_json
        """,
            (pilot, version, session_id, scene, serialized),
        )
        yield [
            json.loads(row[0])
            for row in conn.execute(
                "SELECT summary_json FROM briefing_sessions "
                "WHERE pilot=? AND method_version=? ORDER BY id",
                (pilot, version),
            )
        ]


def save_session(db: Path, pilot: str, session_id: str, report: dict) -> list[dict]:
    """Upsert a single session and return same-version summaries in insertion order."""
    with pending_session(db, pilot, session_id, report) as history:
        return history
