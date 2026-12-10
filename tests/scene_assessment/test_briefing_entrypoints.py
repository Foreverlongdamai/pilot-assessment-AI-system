import csv
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from pilot_assessment.scene_assessment.briefing import METHOD_VERSION, assess, load_log
from pilot_assessment.scene_assessment.briefing_bayes import score_subject


@pytest.fixture
def log_path(tmp_path):
    """One approach, with a 15 m short first stop and a final on-target stop."""
    path = tmp_path / "合成记录.csv"
    headers = [
        "Simulation time",
        "Phase ID",
        "Xe m",
        "Ye m",
        "psi deg",
        "V_ex m/s",
        "V_ey m/s",
        "V_bx m/s",
        "V_by m/s",
        "Pilot Lon",
        "Pilot Lat",
        "Instructor note",
    ]
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow([" " + name + " " for name in headers])
        for index in range(482):
            phase = 0 if index == 0 else 1 if index <= 150 else 2 if index <= 480 else 3
            braking_index = index - 151
            speed = 30 * 1852 / 3600 if phase == 1 else 0
            if phase == 2 and braking_index < 210:
                speed = 15 - braking_index * (14.49 / 209)
            x = -485.0 if phase == 2 and 210 <= braking_index < 285 else -500.0
            writer.writerow(
                [20 + index / 100, phase, x, 0, 270, -speed, 0, 0, 0, 0, 0, "quoted, text"]
            )
    return path


def _module(name, *args, cwd, stdin=None):
    return subprocess.run(
        [sys.executable, "-X", "utf8", "-m", f"pilot_assessment.scene_assessment{name}", *args],
        input=stdin,
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        check=False,
        timeout=30,
    )


def test_cli_outputs_match_public_csv_api_and_preserve_source(log_path, tmp_path):
    digest = hashlib.sha256(log_path.read_bytes()).hexdigest()
    data = load_log(log_path)
    assert "Instructor note" not in data and len(data["Simulation time"]) == 482
    direct = assess("SCN-001", data, record=log_path.name, pilot="学员甲")
    assert direct["status"] == "pass"
    assert direct["time_range_s"] == [20.0, 24.81]
    assert [s["id"] for s in direct["subjects"]] == ["straight", "stop"]
    stop = direct["subjects"][1]
    assert stop["estimate"] is not None and stop["coverage"]["missing"] == 0
    assert stop["estimate_scope"] == "complete"
    assert stop["initial_position"]["init_lon"]["grade"] == "A"
    assert not any(r["key"].startswith("init_") for r in stop["performances"])
    output = tmp_path / "结果"
    process = _module(
        ".briefing_cli",
        str(log_path),
        "--scene",
        "SCN-001",
        "--output-dir",
        str(output),
        "--pilot",
        "学员甲",
        cwd=tmp_path,
    )
    assert process.returncode == 0, process.stderr
    assert Path(process.stdout.strip()) == output / "report.html"
    report = json.loads((output / "report.json").read_text(encoding="utf-8"))
    assert report == {**direct, "source_sha256": digest, "session_id": None}
    assert report["method_version"] == METHOD_VERSION
    html = (output / "report.html").read_text(encoding="utf-8")
    assert all(term in html for term in ("受控减速与定点停止", log_path.name, "学员甲", "初停"))
    assert hashlib.sha256(log_path.read_bytes()).hexdigest() == digest


@pytest.mark.parametrize(
    ("body", "problem"),
    [
        ("Simulation time, Phase ID,Phase ID\n0,1,1\n", "重名"),
        ("Simulation time,Phase ID\n0,1,3\n", "列数"),
        ("Simulation time,Phase ID\nzero,1\n", "数值"),
        ("Simulation time,Phase ID\n0,1\n0.02,2\n", "100 Hz"),
        ("Simulation time,Xe m\n0,0\n0.01,1\n", "Phase ID"),
    ],
)
def test_cli_invalid_csv_leaves_both_prior_artifacts(tmp_path, body, problem):
    path = tmp_path / "input.csv"
    path.write_text(body, encoding="utf-8")
    for name in ("report.json", "report.html"):
        (tmp_path / name).write_bytes(b"previous result")
    process = _module(
        ".briefing_cli",
        str(path),
        "--scene",
        "SCN-001",
        "--output-dir",
        str(tmp_path),
        cwd=tmp_path,
    )
    assert process.returncode == 2 and problem in process.stderr
    assert (tmp_path / "report.json").read_bytes() == (tmp_path / "report.html").read_bytes()
    assert (tmp_path / "report.html").read_bytes() == b"previous result"


def test_sparse_log_retains_unknowns_in_both_scenes(tmp_path):
    path = tmp_path / "sparse.csv"
    path.write_text("Simulation time,Phase ID,Ye m\n10,0,2\n10.01,1,\n", encoding="utf-8")
    data = load_log(path)
    assert np.isnan(data["Ye m"][1])
    for scene_id, expected in (
        ("SCN-001", ["straight", "stop"]),
        ("SCN-002", ["translation", "hover", "vertical"]),
    ):
        report = assess(scene_id, data)
        assert report["status"] == "incomplete"
        assert [s["id"] for s in report["subjects"]] == expected
        assert all(s["estimate"] is None for s in report["subjects"])
        assert all(s["coverage"]["observed"] == 0 for s in report["subjects"])
        json.dumps(report, allow_nan=False)


@pytest.mark.parametrize("interrupted", [False, True])
def test_transient_forward_breach_fails_subject_and_scene(log_path, interrupted):
    data = load_log(log_path)
    if interrupted:
        data = {name: signal[:-5] for name, signal in data.items()}
    # The excursion occurs after the acceptable first stop. The aircraft then returns.
    data["Xe m"][440] = -515.01
    report = assess("SCN-001", data)
    straight, stop = report["subjects"]
    assert straight["status"] == "pass"
    assert stop["status"] == report["status"] == "fail"
    assert stop["window_complete"] is (not interrupted)
    check = next(c for c in stop["checks"] if c.get("key") == "forward_clearance")
    assert check["first_breach_s"] == pytest.approx(data["Simulation time"][440])
    assert check["peak_overshoot_m"] == pytest.approx(15.01)
    if not interrupted:
        assert next(r["grade"] for r in stop["performances"] if r["key"] == "fin_lon") == "D"


def test_optional_channel_missing_preserves_completed_subject_estimates(log_path):
    data = load_log(log_path)
    del data["Pilot Lat"]
    subjects = assess("SCN-001", data)["subjects"]
    for subject in subjects:
        assert subject["status"] == "pass"
        assert subject["coverage"]["missing"] > 0
        assert subject["coverage"]["observed"] > 0
        assert subject["estimate"] is not None
        assert subject["estimate_scope"] == "observed_only"
        observed = [row for row in subject["performances"] if row["grade"] in ("D", "A", "U")]
        assert len(observed) == subject["coverage"]["observed"]
        assert not any(row["key"] in {"lat1", "lat2"} for row in observed)
        assert subject["estimate"] == score_subject(subject["id"], observed)
    interrupted = {column: samples[:-5] for column, samples in data.items()}
    stop = assess("SCN-001", interrupted)["subjects"][1]
    assert stop["status"] == "incomplete" and stop["estimate"] is None


def test_stdio_briefing_requires_hello_advertises_method_and_recovers(log_path, tmp_path):
    data = load_log(log_path)
    columns = {k: v.tolist() for k, v in data.items()}
    args = {"scene_id": "SCN-001", "columns": columns, "record": "本次记录", "pilot": "学员甲"}
    calls = [
        ("scene.evaluate_briefing", args),
        ("runtime.hello", {"supported_protocols": ["1.0"]}),
        ("capabilities.list", {}),
        ("scene.evaluate_briefing", {**args, "columns": {"Phase ID": [1]}}),
        ("scene.evaluate_briefing", {**args, "wrong": True}),
        ("scene.evaluate_briefing", args),
        ("runtime.shutdown", {}),
    ]
    lines = [
        json.dumps({"id": i, "jsonrpc": "2.0", "method": method, "params": params})
        for i, (method, params) in enumerate(calls)
    ]
    result = _module("", cwd=tmp_path, stdin="\n".join(lines) + "\n")
    assert result.returncode == 0, result.stderr
    replies = [json.loads(line) for line in result.stdout.splitlines()]
    assert [reply["id"] for reply in replies] == list(range(len(calls)))
    assert replies[0]["error"]["data"]["error_code"] == "PROTOCOL_HANDSHAKE_REQUIRED"
    assert replies[1]["result"]["protocol_version"] == "1.0"
    assert "scene.evaluate_briefing" in replies[2]["result"]["methods"]
    assert [reply["error"]["code"] for reply in replies[3:5]] == [-32602, -32602]
    evaluated = replies[5]["result"]
    assert isinstance(evaluated.pop("trace_id"), str)
    assert evaluated == assess(**args)
    assert replies[6]["result"]["state"] == "stopping"
