"""Extract subject evidence from native SCN-001 simulator columns without a scoring dependency."""

import numpy as np

from .briefing_scn1_measures import (
    axis_corrections,
    band,
    deceleration_change,
    deceleration_end,
    first_stop,
    longitudinal_adjustments,
    process_grade,
)
from .briefing_scn2_signals import first_sustained, reversals, stick_count

TIME, PHASE = "Simulation time", "Phase ID"
VX, VY, BX, BY = "V_ex m/s", "V_ey m/s", "V_bx m/s", "V_by m/s"
X, Y, PSI, LON, LAT = "Xe m", "Ye m", "psi deg", "Pilot Lon", "Pilot Lat"
TRACK_D, TRACK_A = 10 * 0.3048, 20 * 0.3048
TARGET_X = -500.0
STOP_SHORT = (5.0, 15.0)
STOP_OVERSHOOT = (3.0, 15.0)
STOP_LATERAL = (2.0, 5.0)
KT = 1852 / 3600
STRAIGHT = "直线飞行窗口结束"
DECEL = "主减速及操纵窗口归纳"
INITIAL = "第一次停住"
FINAL = "规定末端与停后修正窗口结束"
MEASURES = {
    "straight": (
        ("speed", "速度建立与保持", "kt", (VX, VY), STRAIGHT),
        ("trk1_lat", "直线段横向偏差", "m", (VX, VY, Y), STRAIGHT),
        ("trk1_hdg", "直线段航向偏差", "°", (VX, VY, PSI), STRAIGHT),
        ("stick", "纵向操纵杆输入", "次", (LON,), STRAIGHT),
        ("lat1", "直线段横向杆输入", "次", (LAT,), STRAIGHT),
    ),
    "stop": (
        ("trk2_lat", "减速段横向偏差", "m", (VX, VY, Y), DECEL),
        ("trk2_hdg", "减速段航向偏差", "°", (VX, VY, PSI), DECEL),
        ("smo_pp", "来回推拉次数", "次", (VX, LON), DECEL),
        ("smo_H", "中段杆位变化范围", "杆量", (VX, VY, LON), DECEL),
        ("lat2", "减速段横向杆输入", "次", (VX, VY, LAT), DECEL),
        ("smo_B", "减速度变化幅度（安全线）", "m/s²", (VX, VY), DECEL),
        ("init_lon", "初次停住点纵向位置", "m", (VX, VY, X), INITIAL),
        ("init_lat", "初次停住点横向位置", "m", (VX, VY, Y), INITIAL),
        ("fin_lon", "最终纵向停点", "m", (X,), FINAL),
        ("fin_lat", "最终横向停点", "m", (Y,), FINAL),
        ("fin_hdg", "最终停点航向偏差", "°", (PSI,), FINAL),
        ("stop_mv", "停后挪动次数", "次", (VX, VY, BX, BY), FINAL),
        ("stop_ineff", "停后无效修正次数", "次", (VX, VY, BX, BY, LON, LAT), FINAL),
        ("stop_rev", "停后反复修正次数", "次", (VX, VY, BX, BY, LON, LAT), FINAL),
    ),
}
CHECKS = {
    "straight": ("速度建立与保持", "直线航迹与航向"),
    "stop": ("减速过程飞行精度", "最终停点与停稳", "初次停住点纵向误差"),
}


def _template(subject):
    return {
        "id": subject,
        "window_complete": False,
        "checks": [{"name": name, "passed": None} for name in CHECKS[subject]],
        "performances": [
            {
                "key": key,
                "name": name,
                "unit": unit,
                "signals": [TIME, PHASE, *signals],
                "event": event,
                "grade": None,
                "value": None,
                "window": None,
                "comment": "缺少有效信号或完整的观测窗口。",
            }
            for key, name, unit, signals, event in MEASURES[subject]
        ],
    }


def _forward_clearance(t, phase, x):
    limit = STOP_OVERSHOOT[1]
    check = {
        "key": "forward_clearance",
        "name": "全过程前方防撞线",
        "hard_fail": True,
        "passed": None,
        "limit_m": limit,
        "first_breach_s": None,
        "peak_overshoot_m": None,
        "peak_time_s": None,
        "detail": f"航迹数据不完整，无法确认全程是否在前向 {limit:g} m 限值内。",
    }
    if t.ndim != 1 or t.shape != phase.shape or x is None or np.shape(x) != t.shape:
        return check
    x = np.asarray(x, dtype=float)
    active = (phase == 1) | (phase == 2)
    observed = np.flatnonzero(active & np.isfinite(x))
    if not len(observed):
        return check
    overshoot = np.maximum(TARGET_X - x[observed], 0.0)
    peak = int(np.argmax(overshoot))
    peak_m = float(overshoot[peak])
    peak_t = t[observed[peak]]
    check.update(
        peak_overshoot_m=peak_m,
        peak_time_s=float(peak_t) if np.isfinite(peak_t) else None,
    )
    breaches = np.flatnonzero(overshoot > limit)
    if len(breaches):
        first_t = t[observed[breaches[0]]]
        when = f"{first_t:.2f} s 首次" if np.isfinite(first_t) else "首次越线时间缺失，已"
        check.update(
            passed=False,
            first_breach_s=float(first_t) if np.isfinite(first_t) else None,
            detail=f"{when}越过目标前方 {limit:g} m 防撞线，已观测最大前冲 {peak_m:.2f} m。",
        )
    else:
        # A recorded violation survives gaps. A clean verdict needs the entire active trace.
        transitions = np.diff(phase)
        full_phases = (
            phase[0] == 0 and phase[-1] == 3 and np.all((transitions == 0) | (transitions == 1))
        )
        if (
            full_phases
            and len(observed) == np.count_nonzero(active)
            and np.allclose(np.diff(t), 0.01, rtol=0, atol=1e-6)
        ):
            check.update(
                passed=True,
                detail=f"直线飞行至停止科目结束，最大前冲 {peak_m:.2f} m，限值 {limit:g} m。",
            )
    return check


def _record(rows, key, grade, value, t, comment):
    rows[key].update(
        grade=grade, value=float(value), window=[float(t[0]), float(t[-1])], comment=comment
    )


def _signal(data, name, sl=slice(None)):
    if name not in data:
        return None
    value = data[name][sl]
    return value if len(value) and np.isfinite(value).all() else None


def _angles(heading):
    return np.abs((heading - 270.0 + 180) % 360 - 180)


def _valid_prefix(signal):
    missing = np.flatnonzero(~np.isfinite(signal))
    return int(missing[0]) if len(missing) else len(signal)


def _track(rows, check, key_prefix, data, sl, dt):
    t = data[TIME][sl]
    if not len(t):
        return
    lat = _signal(data, Y, sl)
    hdg = _signal(data, PSI, sl)
    excursions = []
    for suffix, signal, desired, adequate in (("lat", lat, TRACK_D, TRACK_A), ("hdg", hdg, 5, 10)):
        if signal is None:
            continue
        magnitude = np.abs(signal) if suffix == "lat" else _angles(signal)
        d, a = magnitude > desired, magnitude > adequate
        grade = process_grade(t, d, a, dt)
        _record(
            rows,
            key_prefix + "_" + suffix,
            grade,
            np.max(magnitude),
            t,
            f"最大绝对偏差 {np.max(magnitude):.2f} {rows[key_prefix + '_' + suffix]['unit']}，"
            f"窗口内 {np.mean(~d):.1%} 的采样点处于期望区。分档同时考察连续越界时长。",
        )
        excursions.append((d, a))
        if grade == "U":
            check["passed"] = False
    if len(excursions) == 2:
        (d1, a1), (d2, a2) = excursions
        check["passed"] = process_grade(t, d1 | d2, a1 | a2, dt) != "U"


def _straight(rows, checks, data, complete, dt):
    if not complete:
        return
    t = data[TIME]
    for key, signame in (("stick", LON), ("lat1", LAT)):
        signal = _signal(data, signame)
        if signal is not None:
            count = (
                longitudinal_adjustments(t, signal)
                if key == "stick"
                else stick_count(t, signal, 15, first_free=False)
            )
            _record(rows, key, band(count, 1, 3), count, t, "0–1 次为期望，2–3 次为可接受。")
    vx, vy = data.get(VX), data.get(VY)
    if vx is None or vy is None:
        return
    speed = np.hypot(vx, vy)
    n = _valid_prefix(speed)
    moving = first_sustained(t[:n], speed[:n] > 0.5, 0.5)
    if moving is not None:
        _track(rows, checks[1], "trk1", data, slice(moving, None), dt)
    if n != len(t):
        return
    kt = speed / KT
    idx = np.flatnonzero(kt >= 29)
    if not len(idx):
        idx = np.flatnonzero(kt >= 28)
    if len(idx):
        start = int(idx[0])
        error = np.abs(kt[start:] - 30)
        grade = process_grade(t[start:], error > 1, error > 2, dt)
        reason = "目标 30 kt，期望带 ±1 kt，可接受带 ±2 kt。数值为建立后的最高地速。"
    else:
        start, grade, reason = 0, "U", "整段最高地速未达到 28 kt。"
    _record(rows, "speed", grade, np.max(kt[start:]), t[start:], reason)
    checks[0]["passed"] = grade != "U"


def _braking(rows, checks, data, forward, horizontal, complete, dt):
    t = data[TIME][: len(horizontal)]
    end = deceleration_end(t, forward, horizontal)
    if end is None and complete:
        end = len(t)
    if end:
        _track(rows, checks[0], "trk2", data, slice(end), dt)
        lat = _signal(data, LAT, slice(end))
        if lat is not None:
            count = stick_count(t[:end], lat, 15, first_free=False)
            _record(
                rows,
                "lat2",
                band(count, 1, 3),
                count,
                t[:end],
                f"减速期间检出 {count} 次横向杆输入调整，幅值门槛为 15 个杆量单位。",
            )
        b = deceleration_change(t[:end], forward[:end])
        if b is not None:
            _record(
                rows,
                "smo_B",
                "U" if b > 1 else "N",
                b,
                t[:end],
                f"相邻半秒减速度的最大变化为 {b:.2f} m/s²，严格超过 1 m/s² 时触发。",
            )
    h_end = end if end is not None else len(t)
    if h_end:
        mid_start = first_sustained(t[:h_end], forward[:h_end] <= 0.8 * forward[0], 0.30)
        mid_end = first_sustained(t[:h_end], forward[:h_end] <= 0.2 * forward[0], 0.30)
        if mid_start is not None and mid_end is not None and t[mid_end] - t[mid_start] >= 1:
            sl = slice(mid_start, mid_end)
            stick = _signal(data, LON, sl)
            if stick is not None:
                p10, p90 = np.percentile(stick, [10, 90])
                value = p90 - p10
                _record(
                    rows,
                    "smo_H",
                    band(value, 20, 50),
                    value,
                    t[sl],
                    f"从初速的 80% 到 20%，纵向杆量 P90 为 {p90:.2f}、P10 为 {p10:.2f}，"
                    f"相差 {value:.2f} 个杆量单位。",
                )


def _position(rows, data, k, initial):
    t = data[TIME][k : k + 1]
    prefix = "init" if initial else "fin"
    for name, suffix in ((X, "lon"), (Y, "lat")):
        arr = _signal(data, name, slice(k, k + 1))
        if arr is None:
            continue
        value = float(arr[0]) - (TARGET_X if name == X else 0)
        if name == Y:
            limits = STOP_LATERAL
            direction = "横向偏离航线"
        else:
            limits = STOP_SHORT if value >= 0 else STOP_OVERSHOOT
            direction = "停在目标前" if value >= 0 else "向前越过目标"
        grade = band(abs(value), *limits)
        reason = (
            f"{direction} {abs(value):.2f} m，期望上限为 {limits[0]:g} m，"
            f"可接受上限为 {limits[1]:g} m。"
        )
        _record(rows, prefix + "_" + suffix, grade, value, t, reason)


def _corrections(rows, data, k, dt):
    t = data[TIME][k:]
    outputs = []
    for stick_name, velocity_name, gain in ((LON, BX, -1), (LAT, BY, 1)):
        v = _signal(data, velocity_name, slice(k, None))
        if v is None:
            return
        stick = _signal(data, stick_name, slice(k, None))
        outputs.append(axis_corrections(t, v, stick, gain, dt))
    moves = sum(axis[0] for axis in outputs)
    _record(
        rows,
        "stop_mv",
        band(moves, 2, 5),
        moves,
        t,
        f"纵向 {outputs[0][0]} 次、横向 {outputs[1][0]} 次，共 {moves} 次；"
        "逐轴统计速度超过 0.5 m/s 且持续至少 0.5 秒的挪动。",
    )
    if all(axis[1] is not None for axis in outputs):
        ineffective = sum(axis[1] for axis in outputs)
        motion_reversals = sum(axis[2] for axis in outputs)
        stick_reversals = sum(axis[3] for axis in outputs)
        reversals = max(motion_reversals, stick_reversals)
        for key, value, detail in (
            (
                "stop_ineff",
                ineffective,
                f"纵向检出 {outputs[0][1]} 次、横向 {outputs[1][1]} 次无效修正。",
            ),
            (
                "stop_rev",
                reversals,
                f"挪动反向 {motion_reversals} 次，操纵响应反向 {stick_reversals} 次，取较大值。",
            ),
        ):
            _record(
                rows,
                key,
                "D" if moves == 0 else band(value, 0, 2),
                value,
                t,
                detail + "未挪动按期望档；有挪动时按 0 次、1–2 次、3 次及以上分档。",
            )


def _stop(rows, checks, data, complete, dt):
    t = data[TIME]
    vx, vy = data.get(VX), data.get(VY)
    checks[2]["detail"] = "初停纵向位置或初停时刻缺失，无法判定。"
    if vx is not None and (n := _valid_prefix(vx)):
        forward = -vx[:n]
        low = first_sustained(t[:n], forward <= 0.2 * forward[0], 0.30)
        if low is not None and low > 0 and (stick := _signal(data, LON, slice(low))) is not None:
            pp = max(reversals(stick, 25) - 1, 0)
            _record(
                rows,
                "smo_pp",
                band(pp, 0, 2),
                pp,
                t[:low],
                f"在降至初速 20% 前检出 {pp} 次额外推拉，换向幅值门槛为 25 个杆量单位。",
            )
    if vx is not None and vy is not None:
        speed = np.hypot(vx, vy)
        n = _valid_prefix(speed)
        speed_complete = complete and n == len(t)
        if n:
            _braking(rows, checks, data, -vx[:n], speed[:n], speed_complete, dt)
        k = first_stop(t[:n], speed[:n]) if n else None
        if speed_complete and k is None:
            checks[2].update(
                passed=False,
                detail="完整减速段中没有在地速 ≤0.5 m/s 持续至少 0.5 秒的区段内降至 ≤0.2 m/s。",
            )
        if k is not None:
            _position(rows, data, k, True)
            initial = rows["init_lon"]
            if initial["grade"] is not None:
                value = initial["value"]
                direction = "停短" if value >= 0 else "越过"
                limit = STOP_SHORT[1] if value >= 0 else STOP_OVERSHOOT[1]
                checks[2].update(
                    passed=initial["grade"] != "U",
                    detail=f"初停时刻 {t[k]:.2f} s，{direction} {abs(value):.2f} m，"
                    f"该方向的可接受上限为 {limit:g} m（{initial['grade']} 档）。",
                )
            if complete:
                _corrections(rows, data, k, dt)
    if not complete:
        return
    k = len(t) - 1
    _position(rows, data, k, False)
    heading = _signal(data, PSI, slice(k, None))
    if heading is not None:
        delta = _angles(heading)[0]
        _record(
            rows,
            "fin_hdg",
            band(delta, 5, 10),
            delta,
            t[k:],
            "取末帧相对目标航向 270° 的最短角差。",
        )
    final_grades = [rows[key]["grade"] for key in ("fin_lon", "fin_lat", "fin_hdg")]
    last_x, last_y = _signal(data, VX, slice(k, None)), _signal(data, VY, slice(k, None))
    resting = None
    if last_x is not None and last_y is not None:
        resting = bool(np.hypot(last_x[0], last_y[0]) <= 0.5)
    if "U" in final_grades or resting is False:
        checks[1]["passed"] = False
    elif all(final_grades) and resting is True:
        checks[1]["passed"] = True


def _extract_phases(subjects, data):
    t = np.asarray(data.get(TIME, []), dtype=float)
    phase = np.asarray(data.get(PHASE, []), dtype=float)
    subjects[1]["checks"].append(_forward_clearance(t, phase, data.get(X)))
    if t.ndim != 1 or t.shape != phase.shape or len(t) < 2:
        return
    if not (np.isfinite(t).all() and np.isfinite(phase).all() and (np.diff(t) > 0).all()):
        return
    for pid, (subject, evaluate) in enumerate(zip(subjects, (_straight, _stop), strict=True), 1):
        loc = np.flatnonzero(phase == pid)
        if len(loc) < 2 or loc[-1] - loc[0] + 1 != len(loc):
            continue
        start, last = int(loc[0]), int(loc[-1])
        if start == 0 or phase[start - 1] != pid - 1:
            continue
        part = {
            name: np.asarray(a, dtype=float)[start : last + 1]
            for name, a in data.items()
            if np.shape(a) == t.shape
        }
        diffs = np.diff(part[TIME])
        dt = float(np.median(diffs))
        if np.any(diffs > 1.5 * dt):
            continue
        complete = bool(last + 1 < len(phase) and phase[last + 1] == pid + 1)
        subject["window_complete"] = complete
        rows = {entry["key"]: entry for entry in subject["performances"]}
        evaluate(rows, subject["checks"], part, complete, dt)


def extract(data: dict[str, np.ndarray]) -> list[dict]:
    """Evaluate one SCN-001 trace. A following phase records completion of the previous phase."""
    subjects = [_template("straight"), _template("stop")]
    _extract_phases(subjects, data)
    stop = subjects[1]
    stop["initial_position"] = {
        row["key"]: {key: row[key] for key in ("grade", "value", "window")}
        for row in stop["performances"]
        if row["event"] == INITIAL
    }
    # Only an observed U is evidence. Unknown measurements remain visible for coverage.
    stop["performances"] = [
        row
        for row in stop["performances"]
        if row["event"] != INITIAL or row["grade"] in ("U", None)
    ]
    return subjects
