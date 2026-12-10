import numpy as np
import pytest

from pilot_assessment.scene_assessment.briefing_scn1 import extract


def trace(dx=0.0, dy=0.0):
    # The first resting position and the final position vary independently.
    phases = np.r_[0, np.ones(125), np.full(200, 2), 3]
    n = len(phases)
    in_braking = np.flatnonzero(phases == 2)
    vx = np.zeros(n)
    vx[phases == 1] = -30 * 1852 / 3600
    vx[in_braking[:70]] = -np.linspace(15, 0.51, 70)
    x = np.full(n, -500.0)
    y = np.zeros(n)
    x[in_braking[70]], y[in_braking[70]] = dx - 500.0, dy
    return {
        "Simulation time": 10 + np.arange(n) / 100,
        "Phase ID": phases,
        "Xe m": x,
        "Ye m": y,
        "psi deg": np.full(n, 270.0),
        "V_ex m/s": vx,
        **{
            name: np.zeros(n)
            for name in ("V_ey m/s", "Pilot Lon", "Pilot Lat", "V_bx m/s", "V_by m/s")
        },
    }


def rows(subject):
    return {row["key"]: row for row in subject["performances"]}


@pytest.mark.parametrize(
    ("dx", "grade"),
    [
        (5, "D"),
        (5.001, "A"),
        (15, "A"),
        (15.001, "U"),
        (15.38, "U"),
        (-3, "D"),
        (-3.001, "A"),
        (-10.001, "A"),
        (-15, "A"),
        (-15.001, "U"),
    ],
)
def test_initial_longitudinal_directional_gate(dx, grade):
    stop = extract(trace(dx=dx))[1]
    measures = rows(stop)
    initial = stop["initial_position"]["init_lon"]
    assert initial["grade"] == grade
    assert initial["value"] == pytest.approx(dx)
    assert "init_over" not in measures
    assert [r["grade"] for r in stop["performances"] if r["event"] == "第一次停住"] == (
        ["U"] if grade == "U" else []
    )
    assert stop["checks"][2]["passed"] is (grade != "U")
    assert f"{initial['window'][0]:.2f} s" in stop["checks"][2]["detail"]
    assert measures["fin_lon"]["grade"] == "D"


@pytest.mark.parametrize(
    ("error", "grade"), [(2, "D"), (-2, "D"), (2.001, "A"), (-5, "A"), (5.001, "U")]
)
def test_lateral_boundary_is_graded_separately(error, grade):
    stop = extract(trace(dy=error))[1]
    assert stop["initial_position"]["init_lat"]["grade"] == grade
    assert ("init_lat" in rows(stop)) == (grade == "U")
    if grade == "U":
        assert rows(stop)["init_lat"]["grade"] == "U"
    assert stop["checks"][2]["passed"] is True


def test_missing_initial_position_only_skips_affected_evidence():
    data = trace()
    data["Xe m"][np.flatnonzero(data["Phase ID"] == 2)[70]] = np.nan
    stop = extract(data)[1]
    assert [check["passed"] for check in stop["checks"]] == [True, True, None, None]
    assert rows(stop)["init_lon"]["grade"] is None
    assert "init_lat" not in rows(stop)
    assert stop["initial_position"]["init_lon"]["value"] is None
    assert rows(stop)["fin_lon"]["grade"] == "D"


def test_first_stop_rejects_an_early_low_interval_and_finds_next_qualifying_interval():
    data = trace()
    phase = np.flatnonzero(data["Phase ID"] == 2)
    # First interval lasts 0.60 s but only reaches .30; second reaches .20 exactly.
    speed = np.ones(len(phase))
    speed[10:71] = 0.3
    speed[85:90] = 0.1  # A 0.04 s interval is too short.
    speed[100:151] = 0.5
    speed[140] = 0.2
    data["V_ex m/s"][phase] = -speed
    data["Xe m"][phase[140]] = -499.0
    stop = extract(data)[1]
    observed = stop["initial_position"]["init_lon"]
    assert observed["value"] == 1.0
    assert observed["window"] == [data["Simulation time"][phase[140]]] * 2
    assert stop["checks"][2]["passed"] is True


@pytest.mark.parametrize("missing_or_truncated", ["neither", "missing", "truncated"])
def test_failed_stop_versus_unobserved_stop(missing_or_truncated):
    data = trace()
    phase = np.flatnonzero(data["Phase ID"] == 2)
    data["V_ex m/s"][phase] = -0.3
    if missing_or_truncated == "missing":
        data["V_ey m/s"][phase[-2]] = np.nan
    elif missing_or_truncated == "truncated":
        data = {name: arr[:-1] for name, arr in data.items()}
    stop = extract(data)[1]
    assert stop["checks"][2]["passed"] is (False if missing_or_truncated == "neither" else None)
    assert rows(stop)["init_lon"]["grade"] is None
    assert rows(stop)["init_lat"]["grade"] is None
    assert rows(stop)["stop_mv"]["value"] is None


def test_unfinished_stop_retains_initial_evidence_and_suppresses_final_measurements():
    data = {name: a[:-2] for name, a in trace(dx=22).items()}
    stop = extract(data)[1]
    assert [check["passed"] for check in stop["checks"]] == [True, None, False, None]
    assert rows(stop)["stop_mv"]["grade"] is None
    assert rows(stop)["fin_lon"]["grade"] is None
    assert rows(stop)["smo_pp"]["grade"] == "D"


def test_missing_late_velocity_preserves_completed_braking_windows():
    data = trace(dx=15.38)
    data["V_ey m/s"][np.flatnonzero(data["Phase ID"] == 2)[-2]] = np.nan
    stop = extract(data)[1]
    assert [c["passed"] for c in stop["checks"]] == [True, True, False, True]
    assert rows(stop)["init_lon"]["grade"] == "U"


def test_missing_lateral_stick_does_not_block_rule_or_motion_counts():
    data = trace()
    del data["Pilot Lat"]
    straight, stop = extract(data)
    assert all(c["passed"] for c in straight["checks"] + stop["checks"])
    assert rows(straight)["lat1"]["grade"] is None
    assert rows(stop)["lat2"]["grade"] is None
    assert rows(stop)["stop_mv"]["value"] == 0
    assert rows(stop)["stop_ineff"]["grade"] is None


@pytest.mark.parametrize(
    ("end_dx", "end_grade"),
    [
        (5.0, "D"),
        (5.001, "A"),
        (15.0, "A"),
        (15.001, "U"),
        (-3.0, "D"),
        (-3.001, "A"),
        (-5.0, "A"),
        (-14.60, "A"),
        (-15, "A"),
        (-15.001, "U"),
    ],
)
def test_final_position_always_emits_grade(end_dx, end_grade):
    data = trace()
    data["Xe m"][np.flatnonzero(data["Phase ID"] == 2)[-1]] += end_dx
    stop = extract(data)[1]
    assert rows(stop)["fin_lon"]["grade"] == end_grade
    assert stop["checks"][1]["passed"] is (end_grade != "U")


@pytest.mark.parametrize("phase_id", [1, 2])
def test_trajectory_gate_remembers_first_and_worst_breach_after_recovery(phase_id):
    data = trace()
    phase = np.flatnonzero(data["Phase ID"] == phase_id)
    data["Xe m"][phase[5:8]] = [-515.0, -515.001, -516.7]
    data["Ye m"][phase[5:8]] = 50.0
    stop = extract(data)[1]
    check = stop["checks"][-1]
    assert check["key"] == "forward_clearance" and check["hard_fail"] is True
    assert check["passed"] is False and check["limit_m"] == 15
    assert check["first_breach_s"] == data["Simulation time"][phase[6]]
    assert check["peak_time_s"] == data["Simulation time"][phase[7]]
    assert check["peak_overshoot_m"] == pytest.approx(16.7)
    assert "init_lon" not in rows(stop)
    assert rows(stop)["fin_lon"]["grade"] == "D"


def test_trajectory_exact_limit_passes_and_spawn_and_reset_are_excluded():
    data = trace()
    data["Xe m"][[0, -1]] = -530
    data["Xe m"][1] = -515
    check = extract(data)[1]["checks"][-1]
    assert check["passed"] is True and check["first_breach_s"] is None
    assert check["peak_overshoot_m"] == 15 and check["peak_time_s"] == data["Simulation time"][1]


@pytest.mark.parametrize("phases", [[2], [0, 2, 3], [0, 1, 2], [0, 2, 1, 2, 3]])
def test_incomplete_trajectory_still_fails_on_any_observed_breach(phases):
    n = len(phases)
    data = {
        "Simulation time": np.arange(n) / 100,
        "Phase ID": np.array(phases),
        "Xe m": np.full(n, -500.0),
    }
    assert extract(data)[1]["checks"][-1]["passed"] is None
    data["Xe m"][phases.index(2)] = -516
    assert extract(data)[1]["checks"][-1]["passed"] is False


def test_missing_trajectory_sample_precludes_pass_but_cannot_hide_an_observed_breach():
    data = trace()
    data["Xe m"][2] = np.nan
    assert extract(data)[1]["checks"][-1]["passed"] is None
    data["Xe m"][3] = -515.5
    assert extract(data)[1]["checks"][-1]["passed"] is False
