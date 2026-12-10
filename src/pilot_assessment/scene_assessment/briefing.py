"""Offline assessment of one native-rate simulator recording."""

from __future__ import annotations

import csv
from collections import Counter
from collections.abc import Iterable, Mapping
from pathlib import Path

import numpy as np

from . import briefing_scn1, briefing_scn2
from .briefing_bayes import score_subject

METHOD_VERSION = "briefing-2026-12-10.3"
SCENES = {"SCN-001": briefing_scn1.extract, "SCN-002": briefing_scn2.extract}
NAMES = {
    "straight": "直线飞行与速度变换",
    "stop": "受控减速与定点停止",
    "translation": "45°斜向移位与到点悬停",
    "hover": "定点悬停",
    "vertical": "垂直升降与悬停建立",
}
GROUPS = {
    "速度控制": "speed",
    "航迹与航向保持": "trk1_lat trk1_hdg trk2_lat trk2_hdg s3_track fin_hdg",
    "停点控制": "init_lon init_lat fin_lon fin_lat s3_init s3_final s3_time",
    "高度控制": "s5_start s5_acc",
    "操纵熟练度": (
        "stick lat1 lat2 smo_pp smo_H smo_B stop_mv stop_rev stop_ineff s3_lon s3_lat "
        "s3_mv s3_rev s3_ineff s5_heave s5_mv s5_rev s5_ineff"
    ),
}
ABILITY = {key: group for group, keys in GROUPS.items() for key in keys.split()}
CHANNELS = frozenset(
    (
        "Simulation time",
        "Phase ID",
        "Xe m",
        "Ye m",
        "Ze m",
        "psi deg",
        "V_ex m/s",
        "V_ey m/s",
        "V_ez m/s",
        "V_bx m/s",
        "V_by m/s",
        "Pilot Lon",
        "Pilot Lat",
        "Pilot Heave",
    )
)


def load_log(path: Path) -> dict[str, np.ndarray]:
    """Read the relevant simulator columns. An empty measurement stays unknown."""
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream, strict=True)
        header = [v.strip() for v in next(reader, [])]
        if len(header) != len(set(header)):
            raise ValueError("CSV 含重名列。")
        indices = [(i, name) for i, name in enumerate(header) if name in CHANNELS]
        columns: dict[str, list[float]] = {name: [] for _, name in indices}
        for row in reader:
            if not row or (len(row) == 1 and not row[0].strip()):
                continue
            if len(row) != len(header):
                raise ValueError(f"CSV 第 {reader.line_num} 行的列数与表头不同。")
            for i, name in indices:
                raw = row[i].strip()
                try:
                    number = float(raw) if raw else np.nan
                except ValueError as exc:
                    raise ValueError(f"CSV 第 {reader.line_num} 行的 {name} 不是数值。") from exc
                columns[name].append(number)
    return {key: np.asarray(values) for key, values in columns.items()}


def check_columns(scene_id: str, columns: Mapping) -> dict[str, np.ndarray]:
    if not isinstance(scene_id, str) or scene_id not in SCENES:
        raise ValueError("scene_id 必须为 SCN-001 或 SCN-002。")
    if not isinstance(columns, Mapping):
        raise ValueError("columns 必须是按模拟器表头命名的信号数组。")
    data = {}
    for key, values in columns.items():
        if key not in CHANNELS:
            continue
        try:
            vector = np.asarray(values, dtype=float)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError(f"{key} 不是数值数组。") from exc
        if vector.ndim != 1 or np.isinf(vector).any():
            raise ValueError(f"{key} 须为一维信号，缺测可留空，不能含无穷值。")
        data[key] = vector
    if "Simulation time" not in data or "Phase ID" not in data:
        raise ValueError("缺少 Simulation time 或 Phase ID，无法定位任务窗口。")
    t, phase = data["Simulation time"], data["Phase ID"]
    if len(t) < 2 or any(len(v) != len(t) for v in data.values()):
        raise ValueError("各信号必须等长，并包含至少两帧。")
    if not np.isfinite(t).all() or not np.allclose(np.diff(t), 0.01, rtol=0, atol=1e-6):
        raise ValueError("本方法使用连续的 100 Hz 原始日志，时间戳缺失、重复或采样间隔不符。")
    last_phase = 3 if scene_id == "SCN-001" else 9
    if (
        not np.isfinite(phase).all()
        or np.any(phase != np.floor(phase))
        or np.any((phase < 0) | (phase > last_phase))
        or np.any(np.diff(phase) < 0)
    ):
        raise ValueError(f"Phase ID 必须是该场景按时间递增或保持的 0 至 {last_phase} 整数。")
    return data


def _status(checks: Iterable[dict], window_complete: bool) -> str:
    items = list(checks)
    if any(item.get("hard_fail") and item["passed"] is False for item in items):
        return "fail"
    if not window_complete:
        return "incomplete"
    passed = [item["passed"] for item in items]
    if False in passed:
        return "fail"
    return "pass" if passed and None not in passed else "incomplete"


def _estimate(subject_id: str, rows: list[dict], complete: bool) -> dict:
    estimate = score_subject(subject_id, rows) if complete else None
    scope = None
    if estimate:
        scope = "observed_only" if any(row["grade"] is None for row in rows) else "complete"
    return {"estimate": estimate, "estimate_scope": scope}


def assess(scene_id: str, columns: Mapping, *, record: str = "", pilot: str | None = None) -> dict:
    """Assess one recording; each subject uses its own evidence and common prior."""
    if not isinstance(record, str) or (pilot is not None and not isinstance(pilot, str)):
        raise ValueError("record 和 pilot 应为文本。")
    data = check_columns(scene_id, columns)
    subjects = SCENES[scene_id](data)
    for subject in subjects:
        rows = subject["performances"]
        subject["name"] = NAMES[subject["id"]]
        subject["status"] = _status(subject["checks"], subject["window_complete"])
        for row in rows:
            row["ability_group"] = ABILITY[row["key"]]
        counts = Counter(row["grade"] for row in rows)
        subject["coverage"] = {
            "observed": sum(counts[g] for g in "DAU"),
            "missing": counts[None],
            "not_triggered": counts["N"],
        }
        subject.update(_estimate(subject["id"], rows, subject["window_complete"]))
        if "instances" in subject:
            for action, check in zip(subject["instances"], subject["checks"], strict=True):
                observed = [row for row in rows if row.get("instance") == action["instance"]]
                action["status"] = _status([check], action["window_complete"])
                action.update(_estimate(subject["id"], observed, action["window_complete"]))
        subject["review"] = [
            f"必做检查未通过：{check['name']}"
            for check in subject["checks"]
            if check["passed"] is not None and not check["passed"]
        ]
        subject["review"].extend(
            f"{row['name']}：{row['comment']}"
            for grade in ("U", "A")
            for row in rows
            if row["grade"] == grade
        )
    t = data["Simulation time"]
    return {
        "method_version": METHOD_VERSION,
        "record": record,
        "pilot": pilot,
        "scene_id": scene_id,
        "status": _status(
            (c for sub in subjects for c in sub["checks"]),
            all(sub["window_complete"] for sub in subjects),
        ),
        "duration_s": float(t[-1] - t[0]),
        "samples": len(t),
        "time_range_s": [float(t[0]), float(t[-1])],
        "subjects": subjects,
    }
