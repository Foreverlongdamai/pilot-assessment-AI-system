import json
import re

import numpy as np

from pilot_assessment.scene_assessment.briefing_report import MAX_POINTS, render_report


def _report(windows, signals):
    subject = {
        "id": "stop",
        "name": "受控减速",
        "status": "fail",
        "checks": [{"name": "点停", "passed": False, "detail": "纵向距离超限"}],
        "performances": [
            dict(
                name="初停位置",
                key="init_lon",
                grade="U",
                value=18.0,
                unit="m",
                window=window,
                signals=signals,
                comment="检查停点",
                ability_group="纵向控制",
            )
            for window in windows
        ],
        "review": ["复盘初停纵向误差"],
        "coverage": {"observed": 1, "missing": 0, "not_triggered": 0},
        "estimate": {
            "score": 77.3,
            "sd": 13.3,
            "bands": {"low": 0.01, "mid": 0.15, "high": 0.84},
            "timeline": [{"instance": "动作一", "event": "初停", "score": 65}],
        },
    }
    return dict(
        subjects=[subject],
        pilot=None,
        scene_id="SCN-001",
        duration_s=20,
        method_version="fixture",
        status="fail",
        record="模拟器 <test>",
    )


def _data(page):
    match = re.search(r'<script id="trace-data" type="application/json">(.*?)</script>', page, re.S)
    assert match
    return json.loads(match[1])


def test_view_retains_aggregate_diagnostics_and_independent_signal_breaks():
    data = {
        "Simulation time": np.array([0, 1, 2, 3, 4, 5, 6.0]),
        "Xe m": np.array([1, 2, np.nan, 4, 5, np.inf, 7.0]),
    }
    page = render_report(_report([[0, 6], [0, 6], [3, 3], None], list(data)), data)
    traces = _data(page)
    assert len(traces) == 2  # repeated windows share a single set of trace samples
    assert traces[0]["points"] == [[0, 1, 1], [1, 2, 0], [3, 4, 1], [4, 5, 0], [6, 7, 1]]
    assert traces[1]["points"] == [[3, 4, 1]]
    assert traces[0]["unit"] == "m"
    for phrase in (
        "77.3",
        "13.3",
        "84%",
        "纵向距离超限",
        "动作一",
        "纵向控制",
        "取证窗口缺失",
        "复盘初停纵向误差",
        "模拟器 &lt;test&gt;",
    ):
        assert phrase in page


def test_large_window_preserves_extreme_and_endpoints_with_bounded_payload():
    t = np.arange(10000, dtype=float) / 100
    values = np.zeros_like(t)
    values[[3501, 4250]] = [-12.34, 432.1]
    page = render_report(
        _report([[0, 99.99]], ["Pilot Lon"]), {"Simulation time": t, "Pilot Lon": values}
    )
    (trace,) = _data(page)
    points = trace["points"]
    assert len(points) <= MAX_POINTS
    assert trace["count"] == 10000 and trace["unit"] == "杆量"
    assert points[0][0] == 0 and points[-1][0] == 99.99
    assert {p[1] for p in points} == {0, -12.34, 432.1}


def test_no_nonfinite_or_injected_script_reaches_embedded_trace_data():
    key = "</script><svg onload=alert(1)>"
    page = render_report(
        _report([[0, 1]], [key, "missing"]),
        {"Simulation time": np.array([np.nan, 0, 1]), key: np.array([2, -3, 4])},
    )
    first, absent = _data(page)
    assert key not in page
    assert first["name"] == key and first["points"] == [[0, -3, 1], [1, 4, 0]]
    assert absent["points"] == []
    assert " fetch(" not in page and "<script src=" not in page


def test_coaching_and_evidence_links_follow_grade_priority_and_keep_gates_visible():
    report = _report([[0, 1], [2, 3]], ["Pilot Lon"])
    first, second = report["subjects"][0]["performances"]
    first.update(key="speed", name="速度保持", grade="A", ability_group="速度控制")
    second.update(key="stop_rev", name="反复修正", grade="U", ability_group="操纵熟练度")
    page = render_report(report, {})
    overview = page.split('<section class="overall">', 1)[1].split("</section>", 1)[0]
    assert "点停" in overview
    assert 'href="#evidence-1-2"' in overview and "反复修正" in overview
    assert 'id="evidence-1-2"' in page
    assert "首次停住开始逐段标记挪动方向" in page
    assert "比较最长连续超带时间" in page


def test_optional_history_and_per_instance_scopes_preserve_missing_scores():
    report = _report([[0, 1]], ["Xe m"])
    subject = report["subjects"][0]
    subject.update(
        estimate_scope="observed_only",
        instances=[
            dict(
                name="第一次上升",
                status="pass",
                estimate={"score": 80},
                estimate_scope="observed_only",
            ),
            dict(name="下降", status="incomplete", estimate=None, estimate_scope=None),
        ],
    )
    assert 'id="personal-history"' not in render_report(report, {})
    report["history"] = [
        dict(session_id="old-only", scene_id="SCN-002", method_version="old", subjects=[]),
        dict(
            session_id="A < B",
            scene_id="SCN-002",
            method_version="fixture",
            subjects=[dict(name="定点悬停", status="incomplete", score=None)],
        ),
    ]
    page = render_report(report, {})
    assert "old-only" not in page and "A &lt; B" in page and "共 1 趟" in page
    assert "部分表现缺测" in page and "80（仅按已观测证据）" in page
    assert (
        '定点悬停</td><td><span class="status incomplete">记录不完整</span></td><td>—</td>' in page
    )


def test_initial_measurements_show_suppressed_and_triggered_axes_separately():
    report = _report([[1, 1]], ["Ye m"])
    stop = report["subjects"][0]
    stop["initial_position"] = {
        "init_lon": dict(value=-15.0, grade="A", window=[1, 1]),
        "init_lat": dict(value=5.01, grade="U", window=[1, 1]),
    }
    stop["performances"][0].update(key="init_lat", name="初停横向位置", grade="U", value=5.01)
    page = render_report(report, {})
    assert "越过目标 15 m，在可接受范围内，未触发" in page
    assert "偏差 5.01 m，触发 U 档 performance" in page
    assert page.count('class="evidence"') == 1
    assert "已观测 1 项，缺测 0 项" in page

    stop["initial_position"]["init_lon"] = dict(value=None, grade=None, window=None)
    stop["performances"].append(dict(key="init_lon", name="初停纵向位置", grade=None))
    stop["coverage"]["missing"] = 1
    page = render_report(report, {})
    assert "纵向　缺测，无法判定是否进入 U 区" in page
    assert "已观测 1 项，缺测 1 项" in page
