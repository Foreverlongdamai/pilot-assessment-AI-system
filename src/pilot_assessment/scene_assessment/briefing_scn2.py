"""SCN-002 extraction for the subject-level assessment in the December briefing.

The world-frame target and height references are the calibrated D-017/D-021
simulator geometry, fixed for all runs. Each reported time is simulator time.
"""

import numpy as np

from .briefing_scn2_signals import (
    correction_counts,
    final_settle,
    first_sustained,
    initial_rest,
    runs,
    stick_count,
)

TIME, PHASE = "Simulation time", "Phase ID"
X, Y, Z, HDG = "Xe m", "Ye m", "Ze m", "psi deg"
VX, VY, VZ = "V_ex m/s", "V_ey m/s", "V_ez m/s"
BX, BY = "V_bx m/s", "V_by m/s"
LON, LAT, HEAVE = "Pilot Lon", "Pilot Lat", "Pilot Heave"
TARGET_X, TARGET_Y = -213.225, 4.868
LOW_HEIGHT, HIGH_HEIGHT = 40.92, 65.93
BOX_D, BOX_A, HOLD_ALT = 0.9144, 1.8288, 1.2192

# In both position measures, the *larger body-axis error* is what is graded.
# The exported audit input column stores a separate Euclidean distance.
FIELDS = {
    "s3_track": ("移位航迹横向偏差", "m", [X, Y, VX, VY], "移位航迹"),
    "s3_lon": ("移位段纵向杆调整", "次", [LON], "第一次停住"),
    "s3_lat": ("移位段横向杆调整", "次", [LAT], "第一次停住"),
    "s3_time": ("减速至初停用时", "s", [VX, VY], "第一次停住"),
    "s3_init": ("初停位置误差", "m", [X, Y, HDG], "第一次停住"),
    "s3_final": ("最终悬停位置误差", "m", [X, Y, HDG], "末端与停后修正"),
    "s3_mv": ("停后挪动次数", "次", [X, Y, VX, VY], "末端与停后修正"),
    "s3_ineff": ("停后无效修正", "次", [LON, LAT, BX, BY], "末端与停后修正"),
    "s3_rev": ("停后反复修正", "次", [LON, LAT, BX, BY, X, Y, VX, VY], "末端与停后修正"),
    "s5_start": ("起动反向偏离", "m", [Z, VZ], "主运动开始"),
    "s5_heave": ("升降杆调整", "次", [HEAVE, VZ], "第一次停住"),
    "s5_acc": ("初停高度误差", "m", [Z, VZ], "第一次停住"),
    "s5_mv": ("停后垂直挪动次数", "次", [Z, VZ], "末端与停后修正"),
    "s5_ineff": ("停后无效修正", "次", [HEAVE, VZ], "末端与停后修正"),
    "s5_rev": ("停后反复修正", "次", [HEAVE, Z, VZ], "末端与停后修正"),
}
HOLD_NAMES = {2: "首次下方保持", 4: "首次上方保持", 6: "再次下方保持", 8: "再次上方保持"}
VERTICAL_NAMES = {3: "第一次上升", 5: "下降", 7: "第二次上升"}


def _grade(v, desired, acceptable):
    return "D" if v <= desired + 1e-12 else "A" if v <= acceptable + 1e-12 else "U"


def _available(data, *keys, at=slice(None)):
    return all(k in data and np.isfinite(data[k][at]).all() for k in keys)


def _phase_window(data, start, stop):
    phases = data[PHASE]
    indices = np.flatnonzero((phases >= start) & (phases <= stop))
    if not indices.size:
        return {}, False
    observed = phases[indices]
    if np.any(np.diff(indices) != 1) or np.any(np.diff(observed) < 0) or observed[0] != start:
        return {}, False
    window = {key: series[indices[0] : indices[-1] + 1] for key, series in data.items()}
    # The following phase confirms that the assessment window actually ended.
    closed = (
        observed[-1] == stop
        and indices[-1] + 1 < len(phases)
        and phases[indices[-1] + 1] == stop + 1
    )
    return window, bool(closed)


def _records(prefix, instance):
    return {
        key: dict(
            key=key,
            name=name,
            unit=unit,
            signals=list(signals),
            instance=instance,
            event=event,
            grade=None,
            value=None,
            window=None,
            comment="所需数据或动作窗口不完整。",
        )
        for key, (name, unit, signals, event) in FIELDS.items()
        if key.startswith(prefix)
    }


def _put(row, value, grade, t, start, stop, explanation):
    row.update(
        value=float(value),
        grade=grade,
        window=[float(t[start]), float(t[stop])],
        comment=explanation,
    )


def _check(name, passed=None, detail="所需数据或阶段不完整。", window=None):
    return dict(
        name=name, passed=None if passed is None else bool(passed), detail=detail, window=window
    )


def _within(name, value, limit, unit, window=None):
    if value is None or not np.isfinite(value):
        return _check(name)
    return _check(
        name,
        abs(value) <= limit + 1e-12,
        f"实测 {value:.3f} {unit}，限值 {limit:g} {unit}。",
        window,
    )


def _box_error(x, y, heading):
    angle = np.radians(heading)
    dx, dy = x - TARGET_X, y - TARGET_Y
    along = dx * np.sin(angle) + dy * np.cos(angle)
    across = dx * np.cos(angle) - dy * np.sin(angle)
    return np.maximum(np.abs(along), np.abs(across))


def _heading_error(heading, initial):
    return np.abs((heading - initial + 180) % 360 - 180)


def _track_grade(values, dt):
    def max_exposure(mask):
        return max(((b - a + 1) * dt for a, b in runs(mask)), default=0.0)

    outside = values > 6.096
    if max_exposure(outside) > 1.0:
        return "U"
    desired = values <= 3.048
    if outside.any() or max_exposure(~desired) > 1.0 or np.mean(desired) < 0.90:
        return "A"
    return "D"


def _corrections(rows, prefix, d, first, speed, pos, channel_axes, dt):
    # Movement counts only need position and speed. Missing stick signals
    # leave the stick-dependent measures unknown even when movement is visible.
    available_axes = all(
        _available(d, stick, velocity, at=slice(first, None)) for stick, velocity, _ in channel_axes
    )
    axes = []
    if available_axes:
        for stick, velocity, gain in channel_axes:
            samples = d[velocity][first:]
            axes.append((d[stick][first:], -samples if velocity == VZ else samples, gain))
    count, ineffective, reversals = correction_counts(speed[first:], pos[first:], axes, dt)
    t = d[TIME]
    _put(
        rows[prefix + "mv"],
        count,
        _grade(count, 2, 5),
        t,
        first,
        -1,
        f"初停至保持阶段末共识别 {count} 次挪动。",
    )
    if available_axes:
        for key, n, definition in [
            ("ineff", ineffective, "短时输入后，定向位移响应不足"),
            ("rev", reversals, "按杆输入与飞机运动分别计数，取较大值"),
        ]:
            grade = "D" if count == 0 else _grade(n, 0, 2)
            _put(rows[prefix + key], n, grade, t, first, -1, f"{definition}，观测 {n} 次。")


def _observed_rest(t, speed, go, limit, closed):
    first = initial_rest(t[:limit], speed[:limit], go)
    if (
        first is not None
        and speed[first] > 0.2
        and (not closed or limit < len(t))
        and first_sustained(t[first:limit], speed[first:limit] > 0.5, 0.5) is None
    ):
        return None
    return first


def _translation(data, origin, heading0, initial_height):
    rows = _records("s3_", "phase 1")
    names = ["移位末端水平地速", "到点悬停位置", "到点悬停高度", "到点悬停航向"]
    checks = [_check(name) for name in names]
    d, closed = _phase_window(data, 1, 2)
    if not d or len(d[TIME]) < 2:
        return dict(
            id="translation", window_complete=False, checks=checks, performances=list(rows.values())
        )
    t = d[TIME]
    dt = float(np.median(np.diff(t)))
    boxes = _box_error(d[X], d[Y], d[HDG]) if all(k in d for k in (X, Y, HDG)) else None
    speed = np.hypot(d[VX], d[VY]) if VX in d and VY in d else None
    # An unknown sample before a transition can hide an earlier qualifying
    # event. Missing samples after an observed first rest do not erase it.
    gaps = np.flatnonzero(~np.isfinite(speed)) if speed is not None else []
    limit = gaps[0] if len(gaps) else len(t)
    go = first_sustained(t[:limit], speed[:limit] > 1.0, 1.0) if speed is not None else None
    first = _observed_rest(t, speed, go, limit, closed) if go is not None else None
    if first is not None and speed is not None and go is not None:
        fast = np.flatnonzero(speed[:first] >= 6 * 1852 / 3600)
        brake = int(fast[-1]) if fast.size else go
        duration = t[first] - t[brake]
        _put(
            rows["s3_time"],
            duration,
            _grade(duration, 5, 8),
            t,
            brake,
            first,
            f"减速开始至初停用时 {duration:.2f} s，期望上限 5 s，可接受上限 8 s。",
        )
        if _available(d, X, Y, at=slice(0, brake + 1)) and origin is not None:
            direction = np.asarray([TARGET_X, TARGET_Y]) - origin
            length = np.linalg.norm(direction)
            if length > 0:
                ux, uy = direction / length
                deviations = np.abs(
                    (d[X][: brake + 1] - origin[0]) * uy - (d[Y][: brake + 1] - origin[1]) * ux
                )
                value = deviations.max()
                _put(
                    rows["s3_track"],
                    value,
                    _track_grade(deviations, dt),
                    t,
                    0,
                    brake,
                    f"相对起点至目标连线的横偏峰值 {value:.2f} m，按越界时长与覆盖率分档。",
                )
        for key, col in [("s3_lon", LON), ("s3_lat", LAT)]:
            if _available(d, col, at=slice(0, first + 1)):
                n = stick_count(t[: first + 1], d[col][: first + 1])
                _put(
                    rows[key],
                    n,
                    _grade(n, 1, 3),
                    t,
                    0,
                    first,
                    f"免计首次建立输入，移位至初停共 {n} 次调整。",
                )
        if boxes is not None and np.isfinite(boxes[first]):
            _put(
                rows["s3_init"],
                boxes[first],
                _grade(boxes[first], BOX_D, BOX_A),
                t,
                first,
                first,
                f"初停时机体纵横两轴的较大绝对误差为 {boxes[first]:.2f} m。",
            )
        if closed and _available(d, X, Y, VX, VY, at=slice(first, None)):
            _corrections(
                rows,
                "s3_",
                d,
                first,
                speed,
                np.column_stack((d[X], d[Y])),
                [(LON, BX, -1), (LAT, BY, 1)],
                dt,
            )
    if closed:
        end = [float(t[-1]), float(t[-1])]
        checks = [
            _within(names[0], speed[-1] if speed is not None else None, 0.5, "m/s", end),
            _within(names[1], boxes[-1] if boxes is not None else None, BOX_A, "m", end),
            _within(
                names[2],
                -d[Z][-1] - initial_height
                if initial_height is not None and _available(d, Z, at=-1)
                else None,
                HOLD_ALT,
                "m",
                end,
            ),
            _within(
                names[3],
                _heading_error(d[HDG][-1], heading0)
                if heading0 is not None and _available(d, HDG, at=-1)
                else None,
                10,
                "°",
                end,
            ),
        ]
        if boxes is not None and np.isfinite(boxes[-1]):
            _put(
                rows["s3_final"],
                boxes[-1],
                _grade(boxes[-1], BOX_D, BOX_A),
                t,
                -1,
                -1,
                f"下方保持末帧的两轴较大绝对误差为 {boxes[-1]:.2f} m。",
            )
    return dict(
        id="translation", window_complete=closed, checks=checks, performances=list(rows.values())
    )


def _hover(data, heading0):
    checks = []
    complete = True
    for ph, name in HOLD_NAMES.items():
        d, closed = _phase_window(data, ph, ph)
        complete = complete and closed
        result = _check(name)
        if closed:
            start = 0
            if ph == 2:
                start = final_settle(np.hypot(d[VX], d[VY])) if _available(d, VX, VY) else None
            if start is not None and start < len(d[TIME]) - 1:
                target = LOW_HEIGHT if ph in (2, 6) else HIGH_HEIGHT
                span = slice(start, None)
                pos = (
                    float(_box_error(d[X][span], d[Y][span], d[HDG][span]).max())
                    if _available(d, X, Y, HDG, at=span)
                    else None
                )
                height = (
                    float(np.abs(-d[Z][span] - target).max()) if _available(d, Z, at=span) else None
                )
                heading = (
                    float(_heading_error(d[HDG][span], heading0).max())
                    if heading0 is not None and _available(d, HDG, at=span)
                    else None
                )
                parts = [
                    _within("位置偏差峰值", pos, BOX_A, "m"),
                    _within("高度偏差峰值", height, HOLD_ALT, "m"),
                    _within("航向偏差峰值", heading, 10.0, "°"),
                ]
                result = _group_check(name, parts, d[TIME][span])
                result.update(pos_max=pos, h_max=height, hdg_max=heading)
            elif ph == 2:
                result["detail"] = "下方保持窗缺少持续至末端的可用水平稳定段。"
        checks.append(result)
    return dict(id="hover", window_complete=complete, checks=checks, performances=[])


def _group_check(name, parts, t):
    flags = [item["passed"] for item in parts]
    passed = False if False in flags else None if None in flags else True
    check = _check(
        name,
        passed,
        " ".join(f"{p['name']}：{p['detail']}" for p in parts),
        [float(t[0]), float(t[-1])],
    )
    check["criteria"] = parts
    return check


def _vertical(data, heading0):
    checks, measures, instances = [], [], []
    for ph, name in VERTICAL_NAMES.items():
        rows = _records("s5_", f"phase {ph}")
        measures.extend(rows.values())
        d, closed = _phase_window(data, ph, ph + 1)
        instances.append({"instance": f"phase {ph}", "name": name, "window_complete": closed})
        result = _check(name)
        checks.append(result)
        if not closed or len(d[TIME]) < 2:
            continue
        t = d[TIME]
        height = -d[Z] if Z in d else np.full(len(t), np.nan)
        vz = -d[VZ] if VZ in d else np.full(len(t), np.nan)
        speed = np.abs(vz)
        dt = float(np.median(np.diff(t)))
        sign = -1 if ph == 5 else 1
        target = LOW_HEIGHT if ph == 5 else HIGH_HEIGHT
        gaps = np.flatnonzero(~np.isfinite(speed))
        limit = gaps[0] if gaps.size else len(t)
        go = first_sustained(t[:limit], sign * vz[:limit] >= 0.5, 0.5)
        if go is None and not gaps.size:
            result.update(
                passed=False, detail="未建立达到规定速度并持续 0.5 s 的目标方向升降运动。"
            )
            continue
        if go is not None and _available(d, Z, at=slice(0, go + 1)):
            wrong = max(0.0, float((-sign * (height[: go + 1] - height[0])).max()))
            _put(
                rows["s5_start"],
                wrong,
                _grade(wrong, BOX_D, BOX_A),
                t,
                0,
                go,
                f"主运动建立前，沿目标反方向偏离起始高度 {wrong:.2f} m。",
            )
        first = _observed_rest(t, speed, go, limit, closed)
        if first is not None:
            error = height[first] - target
            if np.isfinite(error):
                _put(
                    rows["s5_acc"],
                    error,
                    _grade(abs(error), BOX_D, BOX_A),
                    t,
                    first,
                    first,
                    f"初停高度相对 {target:.2f} m 目标的有符号偏差为 {error:+.2f} m。",
                )
            end = min(first, int(np.flatnonzero(d[PHASE] == ph)[-1]))
            if _available(d, HEAVE, at=slice(0, end + 1)):
                n = stick_count(t[: end + 1], d[HEAVE][: end + 1], start_sign=sign)
                _put(
                    rows["s5_heave"],
                    n,
                    _grade(n, 1, 3),
                    t,
                    0,
                    end,
                    f"扣除首次正确方向的建立输入后，升降杆调整 {n} 次。",
                )
            if _available(d, Z, VZ, at=slice(first, None)):
                _corrections(rows, "s5_", d, first, speed, height, [(HEAVE, VZ, 1)], dt)
        settled = final_settle(speed) if not gaps.size else None
        # match the terminal altitude convention even when speed has not settled
        final_error = None if gaps.size else height[settled if settled is not None else -1] - target
        drift = np.hypot(d[X] - d[X][0], d[Y] - d[Y][0]).max() if _available(d, X, Y) else None
        head = (
            _heading_error(d[HDG], heading0).max()
            if heading0 is not None and _available(d, HDG)
            else None
        )
        parts = [
            _within("末段高度偏差", final_error, BOX_A, "m"),
            _within("末端垂速", speed[-1], 0.5, "m/s"),
            _within("水平漂移", drift, BOX_A, "m"),
            _within("航向偏差", head, 10, "°"),
        ]
        result.update(_group_check(name, parts, t))
    return dict(
        id="vertical",
        checks=checks,
        performances=measures,
        instances=instances,
        window_complete=all(item["window_complete"] for item in instances),
    )


def extract(data: dict[str, np.ndarray]) -> list[dict]:
    """Extract observed manoeuvres; unresolved events remain explicitly missing."""
    phases = data[PHASE]
    start = np.flatnonzero(phases == 0)

    def spawn_value(key):
        if start.size and key in data and np.isfinite(data[key][start[0]]):
            return float(data[key][start[0]])
        return None

    x0, y0, z0, heading0 = map(spawn_value, (X, Y, Z, HDG))
    origin = np.array([x0, y0]) if x0 is not None and y0 is not None else None
    return [
        _translation(data, origin, heading0, -z0 if z0 is not None else None),
        _hover(data, heading0),
        _vertical(data, heading0),
    ]
