"""Build a portable Chinese debrief with bounded, local signal replay."""

from __future__ import annotations

import json
from html import escape
from pathlib import Path

import numpy as np

STATUS = {"pass": "通过", "fail": "未通过", "incomplete": "记录不完整"}
GRADES = {"D": "期望", "A": "可接受", "U": "不可接受", "N": "未触发"}
TIME = "Simulation time"
MAX_POINTS = 320
COACHING = {
    "speed": "定位地速首次离开目标带的时刻，对照纵向杆和地速。下次比较最长连续超带时间。",
    "track": "将偏差峰值定位到航迹或航向曲线上，核对偏差是从进入该段时就存在，还是随后逐渐增大。",
    "position": "对照初停和最终停点，回看减速起点与首次达到低速的时刻。下次比较初停误差。",
    "height": "重放高度与垂速，标出向反方向偏离或越过目标高度的时刻，再核对升降杆。",
    "stick": "逐次对照杆输入和速度响应，检查响应后是否再次修杆，并比较同一段的调整次数。",
    "correction": "从首次停住开始逐段标记挪动方向，对照杆输入与位移，找出向目标接近和折返的时刻。",
    "safety": "逐帧核对越线前后的速度和位置，并与教员复盘触发时的操纵与机体响应。",
    "capture": "在地速曲线上标出减速起点和初停时刻，对照水平位置，查看到点时间用在哪里。",
}
COACH_KEYS = {
    **dict.fromkeys(
        ("trk1_lat", "trk1_hdg", "trk2_lat", "trk2_hdg", "s3_track", "fin_hdg"), "track"
    ),
    **dict.fromkeys(
        ("init_lon", "init_lat", "fin_lon", "fin_lat", "s3_init", "s3_final"), "position"
    ),
    **dict.fromkeys(("s5_start", "s5_acc"), "height"),
    **dict.fromkeys(
        ("stick", "lat1", "lat2", "smo_pp", "smo_H", "s3_lon", "s3_lat", "s5_heave"), "stick"
    ),
    **{
        f"{prefix}_{kind}": "correction"
        for prefix in ("stop", "s3", "s5")
        for kind in ("mv", "ineff", "rev")
    },
    "speed": "speed",
    "smo_B": "safety",
    "init_over": "safety",
    "s3_time": "capture",
}


def _text(value):
    return escape(str(value), quote=True) if value is not None else ""


def _number(value, digits=2):
    if value is None:
        return "—"
    try:
        number = float(value)
    except (TypeError, ValueError):
        return _text(value)
    if not np.isfinite(number):
        return "—"
    return f"{number:.{digits}f}".rstrip("0").rstrip(".")


def _window(value):
    if value is None or len(value) != 2:
        return None
    start, end = value
    if start is None or end is None or not np.isfinite([start, end]).all() or start > end:
        return None
    return float(start), float(end)


def _unit(channel):
    if channel.startswith("Pilot "):
        return "杆量"
    if channel == "Phase ID":
        return "阶段编号"
    unit = channel.rsplit(" ", 1)[-1]
    return {"deg": "°", "deg/s": "°/s"}.get(unit, unit if " " in channel else "原始值")


def _trace(t, values, valid_frame, window):
    """Keep extrema from each display bucket, without drawing across missing raw samples."""
    if values is None or np.shape(values) != t.shape or t.ndim != 1:
        return [], 0
    values = np.asarray(values, dtype=float)
    valid = valid_frame & np.isfinite(values) & (t >= window[0]) & (t <= window[1])
    indices = np.flatnonzero(valid)
    if not len(indices):
        return [], 0
    times = t[indices]
    if np.any(np.diff(times) <= 0):
        return [], 0
    steps = np.diff(times)
    gaps = np.diff(indices) > 1
    if len(steps) > 1:
        gaps |= steps > 1.5 * np.median(steps)
    segments = np.r_[0, np.cumsum(gaps)]
    count = len(indices)
    if count > MAX_POINTS:
        positions = [0, count - 1]
        borders = np.linspace(0, count, (MAX_POINTS - 2) // 2 + 1, dtype=int)
        for start, end in zip(borders[:-1], borders[1:], strict=True):
            bucket = values[indices[start:end]]
            positions.extend((start + int(bucket.argmin()), start + int(bucket.argmax())))
        selected = np.unique(positions)
    else:
        selected = np.arange(count)
    breaks = np.r_[True, np.diff(segments[selected]) != 0]
    return [
        [float(t[ix]), float(values[ix]), int(brk)]
        for ix, brk in zip(indices[selected], breaks, strict=True)
    ], count


def _status(value):
    cls = value if value in STATUS else "incomplete"
    return f'<span class="status {cls}">{STATUS[cls]}</span>'


def _checklist(checks):
    rows = []
    for check in checks:
        passed = check.get("passed")
        tag = "incomplete" if passed is None else ("pass" if passed else "fail")
        rows.append(
            f"<li>{_status(tag)} <strong>{_text(check['name'])}</strong> "
            f"<span>{_text(check.get('detail'))}</span></li>"
        )
    return '<h3>必做检查</h3><ul class="checks">' + "".join(rows) + "</ul>"


def _initial_position(subject):
    axes = subject.get("initial_position")
    if not axes:
        return ""
    items = []
    for key, label in (("init_lon", "纵向"), ("init_lat", "横向")):
        axis = axes[key]
        value, grade = axis["value"], axis["grade"]
        if value is None or grade is None:
            result = "缺测，无法判定是否进入 U 区。"
        else:
            if key == "init_lon":
                direction = "停短" if value >= 0 else "越过目标"
                measurement = f"{direction} {_number(abs(value), 4)} m"
            else:
                measurement = f"偏差 {_number(value, 4)} m"
            decision = "触发 U 档 performance" if grade == "U" else "在可接受范围内，未触发"
            result = f"{measurement}，{decision}。"
        items.append(f"<li>{label}　{result}</li>")
    return "<h3>初停位置测量</h3><ul>" + "".join(items) + "</ul>"


def _estimate(subject):
    est = subject.get("estimate")
    if est is None:
        msg = "本项按必做检查判定。" if subject["id"] == "hover" else "本次没有可报告的能力估计。"
        return f'<p class="muted">{msg}</p>'
    bands = "".join(
        f"<li>{label} <strong>{_number(100 * est['bands'][key], 1)}%</strong></li>"
        for key, label in (("low", "低"), ("mid", "中"), ("high", "高"))
    )
    steps = []
    for step in est.get("timeline", []):
        who = _text(step.get("instance"))
        where = _text(step.get("event"))
        steps.append(
            f"<li><span>{who + ' · ' if who else ''}{where}</span>"
            f"<strong>{_number(step['score'], 1)}</strong></li>"
        )
    return (
        "<h3>科目能力估计</h3>"
        + (
            '<p class="muted">仅根据已观测证据估计，部分表现缺测。</p>'
            if subject.get("estimate_scope") == "observed_only"
            else ""
        )
        + '<div class="estimate"><div>参考分 '
        f"<b>{_number(est['score'], 1)}</b> / 100</div>"
        f"<div>分数后验标准差 <strong>{_number(est['sd'], 1)}</strong></div></div>"
        f'<p class="eyeline">能力区间概率</p><ul class="bands">{bands}</ul>'
        '<details class="history"><summary>按事件查看参考分变化</summary>'
        f"<ol>{''.join(steps)}</ol></details>"
    )


def _instances(subject):
    instances = subject.get("instances", [])
    if not instances:
        return ""
    rows = []
    for action in instances:
        estimate = action.get("estimate")
        score = _number(estimate["score"], 1) if estimate is not None else "—"
        if action.get("estimate_scope") == "observed_only":
            score += "（仅按已观测证据）"
        rows.append(
            f'<tr><th scope="row">{_text(action["name"])}</th>'
            f"<td>{_status(action['status'])}</td><td>{score}</td></tr>"
        )
    return (
        "<h3>逐次动作评估</h3><table><thead><tr><th>动作</th><th>规则判定</th>"
        "<th>动作参考分</th></tr></thead><tbody>" + "".join(rows) + "</tbody></table>"
    )


def _advice(row):
    return COACHING.get(
        COACH_KEYS.get(row.get("key")), "回看该项的取证窗口，核对原始信号和观测值。"
    )


def _interpretation(row):
    grade = row.get("grade")
    if grade is None:
        return "本项缺少可用观测，复盘时先核对信号和阶段是否完整。"
    if grade == "N":
        return "本次观测未触发这条安全线，模型跳过该项。"
    return {
        "U": "本项超出可接受范围。",
        "A": "本项达到可接受档，仍有可针对练习的偏差。",
        "D": "本项达到该动作的期望表现。",
    }.get(grade, "")


def _performance_link(row, index, row_index):
    label = _text(row["name"])
    if row.get("instance"):
        label += f"（{_text(row['instance'])}）"
    value = _number(row.get("value"))
    if value != "—":
        label += f" {value} {_text(row.get('unit', ''))}"
    return (
        f'<a href="#evidence-{index}-{row_index}">{label}'
        f" · {_text(GRADES.get(row.get('grade'), '缺测'))}</a>"
    )


def _feedback(subject, index):
    """Return subject-level evidence links and the most relevant item for the sortie summary."""
    grades = {"U": 0, "A": 1, "D": 2}
    ranked = sorted(
        (
            (n, row)
            for n, row in enumerate(subject["performances"], 1)
            if row.get("grade") in grades
        ),
        key=lambda pair: grades[pair[1]["grade"]],
    )
    groups = {}
    for n, row in ranked:
        groups.setdefault(row.get("ability_group") or "本项动作", []).append((n, row))
    if not ranked:
        return "", None
    items = []
    for group, evidence in groups.items():
        n, first = evidence[0]
        weak = [(i, r) for i, r in evidence if r["grade"] in ("A", "U")]
        if weak:
            prompts = dict.fromkeys(_advice(row) for _, row in weak)
            links = "、".join(_performance_link(row, index, i) for i, row in weak)
            items.append(
                f"<li><strong>{_text(group)}</strong><p>{links}</p><p>{' '.join(prompts)}</p></li>"
            )
        else:
            items.append(
                f"<li><strong>{_text(group)}</strong><p>本组已观测项目均达期望档。"
                f"{_performance_link(first, index, n)}</p></li>"
            )
    n, row = ranked[0]
    primary = (grades[row["grade"]], _performance_link(row, index, n), _advice(row))
    return '<h3>按能力分组复盘</h3><ul class="feedback">' + "".join(items) + "</ul>", primary


def _overall(subjects, lead):
    statements = []
    for i, subject in enumerate(subjects, 1):
        name = _text(subject["name"])
        failed = [item for item in subject.get("checks", []) if item.get("passed") is False]
        if failed:
            checks = "、".join(_text(c["name"]) for c in failed)
            statements.append(
                f'<li><a href="#subject-{i}">{name}</a> 的必做检查需复盘：{checks}。</li>'
            )
        elif subject.get("status") == "incomplete":
            statements.append(
                f'<li><a href="#subject-{i}">{name}</a> 的必做阶段或输入不完整。</li>'
            )
    if lead:
        priority, name, linked, advice = min(lead, key=lambda item: item[0])
        if priority < 2:
            statements.append(f"<li>本趟优先复盘<strong>{name}</strong>的 {linked}。{advice}</li>")
        else:
            statements.append(
                f"<li>已观测的常规表现均为期望档，可回看<strong>{name}</strong>的 {linked}。</li>"
            )
    if not statements:
        return ""
    return (
        '<section class="overall"><h2>本趟训练反馈</h2>'
        '<p class="muted">通过状态按必做检查判定。每项能力参考分由本科目观测更新。</p>'
        "<ul>" + "".join(statements) + "</ul></section>"
    )


def _personal_history(report):
    sessions = [
        s for s in report.get("history", []) if s.get("method_version") == report["method_version"]
    ]
    if not sessions:
        return ""
    rows = []
    for session in sessions:
        for subject in session.get("subjects", []):
            rows.append(
                f'<tr><th scope="row">{_text(session["session_id"])}</th>'
                f"<td>{_text(session['scene_id'])}</td><td>{_text(subject['name'])}</td>"
                f"<td>{_status(subject['status'])}</td>"
                f"<td>{_number(subject.get('score'), 1)}</td></tr>"
            )
    return (
        '<section id="personal-history"><h2>个人训练记录</h2>'
        f'<p class="muted">同一评估版本，共 {len(sessions)} 趟。各趟独立计算。</p>'
        '<div class="table-scroll"><table><thead><tr><th>训练记录</th><th>场景</th>'
        "<th>科目</th><th>规则判定</th><th>参考分</th></tr></thead><tbody>"
        + "".join(rows)
        + "</tbody></table></div></section>"
    )


def render_report(report: dict, data: dict[str, np.ndarray]) -> str:
    """Render the supplied scores and evidence as a standalone, network-free HTML page."""
    t = np.asarray(data.get(TIME, []), dtype=float)
    valid_frame = np.isfinite(t)
    traces = []
    trace_index = {}
    toc, sections, lead = [], [], []
    for index, subject in enumerate(report["subjects"], 1):
        name = _text(subject["name"])
        state = _status(subject["status"])
        toc.append(f'<li><a href="#subject-{index}">{name}</a> {state}</li>')
        coverage = subject.get("coverage", {})
        performance_rows = []
        for row_index, row in enumerate(subject["performances"], 1):
            grade = row.get("grade")
            mark = grade if grade in GRADES else "missing"
            badge = grade if grade in GRADES else "缺测"
            display_value = _number(row.get("value"))
            if display_value != "—":
                display_value += " " + _text(row.get("unit", ""))
            details = []
            for field, label in (
                ("instance", "动作实例"),
                ("event", "事件"),
                ("ability_group", "分组"),
            ):
                if row.get(field) is not None:
                    details.append(f"{label}　{_text(row[field])}")
            bounds = _window(row.get("window"))
            when = "取证窗口缺失"
            ids = []
            if bounds:
                start, end = bounds
                when = f"{_number(start, 3)} s"
                if start != end:
                    when += f" 至 {_number(end, 3)} s"
                for channel in dict.fromkeys(row.get("signals", [])):
                    if channel == TIME:
                        continue
                    key = (bounds, channel)
                    if key not in trace_index:
                        points, count = _trace(t, data.get(channel), valid_frame, bounds)
                        trace_index[key] = len(traces)
                        traces.append(
                            dict(name=channel, unit=_unit(channel), points=points, count=count)
                        )
                    ids.append(trace_index[key])
            meta = "　/　".join(details)
            replay = (
                f'<div class="replay" data-refs="{",".join(map(str, ids))}" '
                f'data-low="{bounds[0]}" data-high="{bounds[1]}"></div>'
                if bounds and ids
                else '<p class="muted">该窗口没有可回放的信号。</p>'
            )
            performance_rows.append(
                f'<details id="evidence-{index}-{row_index}" class="evidence"><summary>'
                f'<span class="grade {mark}">{_text(badge)}</span>'
                f"<strong>{_text(row['name'])}</strong><span>{display_value}</span>"
                f'<small>{when}</small></summary><div class="observation">'
                f"<p>{_interpretation(row)} {_text(row.get('comment'))}</p>"
                f'<p class="muted">{meta}</p>'
                f"{replay}</div></details>"
            )
        feedback, primary = _feedback(subject, index)
        if primary is not None:
            order, linked, advice = primary
            lead.append((order, name, linked, advice))
        review = "".join(f"<li>{_text(item)}</li>" for item in subject.get("review", []))
        content = (
            '<h3>Performance 记录</h3><p class="muted">'
            f"已观测 {_text(coverage.get('observed', 0))} 项"
            f"，缺测 {_text(coverage.get('missing', 0))} 项，"
            f"安全线未触发 {_text(coverage.get('not_triggered', 0))} 项。"
            " D 期望 · A 可接受 · U 不可接受 · N 未触发</p>" + "".join(performance_rows)
            if performance_rows
            else ""
        )
        sections.append(
            f'<section id="subject-{index}"><header><h2>{name}</h2>{state}</header>'
            + _checklist(subject["checks"])
            + _initial_position(subject)
            + _estimate(subject)
            + _instances(subject)
            + feedback
            + (
                f"<details><summary>查看逐项评语</summary><ul>{review}</ul></details>"
                if review
                else ""
            )
            + content
            + "</section>"
        )
    payload = json.dumps(traces, ensure_ascii=True, separators=(",", ":"), allow_nan=False)
    payload = payload.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    meta = [
        f"场景 {_text(report['scene_id'])}",
        f"记录 {_text(report['record'])}",
        f"时长 {_number(report.get('duration_s'))} s",
        f"方法版本 {_text(report['method_version'])}",
    ]
    if report.get("pilot"):
        meta.insert(0, f"飞行员 {_text(report['pilot'])}")
    main = (
        f'<header class="intro"><h1>飞行员训练复盘报告</h1>{_status(report["status"])}</header>'
        f'<p class="record">{"　/　".join(meta)}</p>'
        f'<nav aria-label="科目索引"><ul>{"".join(toc)}</ul></nav>'
        + _overall(report["subjects"], lead)
        + "".join(sections)
        + _personal_history(report)
    )
    template = Path(__file__).with_name("briefing_report.html").read_text(encoding="utf-8")
    first, remainder = template.split("<!--REPORT-->", 1)
    middle, end = remainder.split("<!--TRACES-->", 1)
    return first + main + middle + payload + end
