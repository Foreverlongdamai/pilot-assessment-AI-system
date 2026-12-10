import numpy as np
import pytest

from pilot_assessment.scene_assessment import briefing_scn2 as scn
from pilot_assessment.scene_assessment.briefing_scn2_signals import runs, stick_count


def translation_log():
    phases = np.repeat([0, 1, 2, 3], [5, 250, 120, 3])
    time = 30 + np.arange(len(phases)) / 100
    x = np.full(len(time), scn.TARGET_X)
    x[:5] -= 10
    vx = np.zeros(len(time))
    vx[5:155] = 4
    return {
        scn.TIME: time,
        scn.PHASE: phases,
        scn.X: x,
        scn.Y: np.full(len(time), scn.TARGET_Y),
        scn.Z: np.full(len(time), -scn.LOW_HEIGHT),
        scn.HDG: np.full(len(time), 226.0),
        scn.VX: vx,
        **{
            key: np.zeros(len(time))
            for key in (scn.VY, scn.VZ, scn.BX, scn.BY, scn.LON, scn.LAT, scn.HEAVE)
        },
    }


def by_key(subject):
    return {item["key"]: item for item in subject["performances"]}


def test_inclusive_runs_and_stick_episode_duration():
    assert runs([False, True, True]) == [(1, 2)]
    t = np.arange(30) / 100
    u = np.zeros(30)
    u[1:11] = 18
    assert stick_count(t, u, first_free=False) == 0
    u[11] = 18
    assert stick_count(t, u, first_free=False) == 1


def test_completed_diagonal_and_interrupted_climb_keep_separate_results():
    data = translation_log()
    translation, hover, vertical = scn.extract(data)
    rows = by_key(translation)
    assert all(c["passed"] for c in translation["checks"])
    assert all(m["grade"] == "D" for m in rows.values())
    assert rows["s3_init"]["window"] == [31.55, 31.55]
    assert rows["s3_time"]["value"] == pytest.approx(0.01)
    assert [c["passed"] for c in hover["checks"]] == [True, None, None, None]
    assert len(vertical["performances"]) == 18
    assert all(m["grade"] is None for m in vertical["performances"])
    assert all(c["passed"] is None for c in vertical["checks"])


def test_uncorroborated_end_of_phase_does_not_close_terminal_evidence():
    data = translation_log()
    data = {key: value[:-3] for key, value in data.items()}
    translation, hover, _ = scn.extract(data)
    rows = by_key(translation)
    assert rows["s3_init"]["grade"] == "D"
    assert rows["s3_final"]["grade"] is None
    assert rows["s3_mv"]["grade"] is None
    assert all(c["passed"] is None for c in translation["checks"] + hover["checks"])


@pytest.mark.parametrize("kind", ["missing", "nan_after_rest"])
def test_stick_channel_quality_is_scoped_to_its_observation_window(kind):
    data = translation_log()
    if kind == "missing":
        del data[scn.LON]
    else:
        data[scn.LON][290] = np.nan
    translation, hover, _ = scn.extract(data)
    rows = by_key(translation)
    assert rows["s3_lon"]["grade"] == (None if kind == "missing" else "D")
    assert rows["s3_lat"]["grade"] == "D"
    assert rows["s3_mv"]["value"] == 0
    assert rows["s3_ineff"]["grade"] is None
    assert rows["s3_rev"]["grade"] is None
    assert hover["checks"][0]["passed"] is True


def test_horizontal_position_uses_body_axis_box_not_euclidean_radius():
    data = translation_log()
    data[scn.HDG][:] = 0
    data[scn.X][-10:] += 0.8
    data[scn.Y][-10:] += 0.8
    translation, _, _ = scn.extract(data)
    final = by_key(translation)["s3_final"]
    assert final["grade"] == "D"
    assert final["value"] == pytest.approx(0.8)


def test_single_final_frame_does_not_establish_hover():
    data = translation_log()
    data[scn.VX][data[scn.PHASE] == 2] = 0.3
    data[scn.VX][-4] = 0
    _, hover, _ = scn.extract(data)
    assert hover["checks"][0]["passed"] is None


def test_vertical_keeps_height_and_gate_when_heave_measure_unavailable():
    data = translation_log()
    phases = np.repeat([0, 3, 4, 5], [5, 150, 100, 1])
    size = len(phases)
    data = {key: value[:size].copy() for key, value in data.items()}
    data[scn.PHASE] = phases
    data[scn.X][:] = scn.TARGET_X
    data[scn.VZ][5:85] = -1
    data[scn.Z][85:] = -scn.HIGH_HEIGHT
    data[scn.HEAVE][15] = np.nan
    _, _, vertical = scn.extract(data)
    first = {m["key"]: m for m in vertical["performances"] if m["instance"] == "phase 3"}
    assert first["s5_heave"]["grade"] is None
    assert first["s5_start"]["grade"] == "D"
    assert first["s5_acc"]["value"] == 0
    assert first["s5_acc"]["window"] == [30.85, 30.85]
    assert first["s5_ineff"]["grade"] == "D"
    assert [c["passed"] for c in vertical["checks"]] == [True, None, None]
