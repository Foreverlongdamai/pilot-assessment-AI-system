import json
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from pathlib import Path

import pytest

from pilot_assessment.scene_assessment import briefing_cli as cli


def args(tmp_path, session, *, with_history=True):
    src = tmp_path / "input.csv"
    if not src.exists():
        src.write_text("Simulation time,Phase ID\n10,0\n10.01,1\n", encoding="utf-8")
    options = [
        str(src),
        "--scene",
        "SCN-001",
        "--pilot",
        "pilot-A",
        "--session-id",
        session,
        "--output-dir",
        str(tmp_path / "out"),
    ]
    return options + ["--history", str(tmp_path / "h.db")] if with_history else options


def published(tmp_path):
    return {name: (tmp_path / "out" / name).read_bytes() for name in cli.REPORT_FILES}


def stored_sessions(tmp_path):
    with closing(sqlite3.connect(tmp_path / "h.db")) as conn:
        return conn.execute("SELECT session_id FROM briefing_sessions ORDER BY id").fetchall()


@pytest.mark.parametrize("failure", ["render", "second_replace", "commit"])
def test_archive_and_existing_outputs_rollback_as_a_unit(tmp_path, monkeypatch, failure):
    assert cli.main(args(tmp_path, "saved")) == 0
    old = published(tmp_path)
    if failure == "render":

        def broken(*_):
            raise ValueError("render failed")

        monkeypatch.setattr(cli, "render_report", broken)
    elif failure == "second_replace":
        replace = Path.replace

        def blocked(source, target):
            if source.name == "report.html":
                raise PermissionError("report locked")
            return replace(source, target)

        monkeypatch.setattr(Path, "replace", blocked)
    else:
        pending = cli.pending_session

        @contextmanager
        def commit_failure(*params):
            with pending(*params) as entries:
                yield entries
                raise sqlite3.OperationalError("simulated commit failure")

        monkeypatch.setattr(cli, "pending_session", commit_failure)
    assert cli.main(args(tmp_path, "retry")) == 2
    assert published(tmp_path) == old
    assert stored_sessions(tmp_path) == [("saved",)]
    assert not list((tmp_path / "out").glob(".briefing-stage-*"))


def test_initial_pair_failure_removes_new_first_file(tmp_path, monkeypatch):
    replace = Path.replace

    def blocked(source, target):
        if source.name == "report.html":
            raise PermissionError("cannot publish second file")
        return replace(source, target)

    monkeypatch.setattr(Path, "replace", blocked)
    assert cli.main(args(tmp_path, "first", with_history=False)) == 2
    assert all(not (tmp_path / "out" / name).exists() for name in cli.REPORT_FILES)


def test_same_destination_serializes_writers_without_archive(tmp_path, monkeypatch):
    # Slow the gap between the two renames to make interleaving observable.
    replace = Path.replace

    def delayed(source, target):
        result = replace(source, target)
        if source.name == "report.json":
            time.sleep(0.025)
        return result

    monkeypatch.setattr(Path, "replace", delayed)
    monkeypatch.setattr(cli, "render_report", lambda report, data: report["session_id"])
    commands = [args(tmp_path, f"run-{i}", with_history=False) for i in range(5)]
    with ThreadPoolExecutor(max_workers=5) as pool:
        assert list(pool.map(cli.main, commands)) == [0] * len(commands)
    files = published(tmp_path)
    assert json.loads(files["report.json"])["session_id"] == files["report.html"].decode()
