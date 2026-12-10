"""Signal windows and measures for the November SCN-001 simulator protocol."""

import numpy as np

from .briefing_scn2_signals import first_sustained, reversals, runs


def band(value, desired, adequate):
    return "D" if value <= desired else "A" if value <= adequate else "U"


def process_grade(time, outside_d, outside_a, dt):
    """D-016 counts sample exposure, including the last frame of each excursion."""

    def longest(mask):
        return max((time[b] - time[a] + dt for a, b in runs(mask)), default=0.0)

    if longest(outside_a) > 1.0:
        return "U"
    share_inside = 1.0 - float(np.sum(outside_d) * dt) / (len(time) * dt)
    if np.any(outside_a) or longest(outside_d) > 1.0 or share_inside < 0.90:
        return "A"
    return "D"


def longitudinal_adjustments(t, u):
    episodes = [
        (a, b)
        for a, b in runs(np.abs(u) > 5)
        if t[b] - t[a] >= 0.1 - 1e-9
        and np.max(np.abs(u[a : b + 1])) >= 12
        and not (b == len(u) - 1 and u[b] > 5)
    ]
    # First push and normal return establish speed. A final held pull starts deceleration.
    return max(len(episodes) - 1, 0) + sum(
        max(reversals(np.r_[0.0, u[a : b + 1], 0.0], 12) - 1, 0) for a, b in episodes
    )


def deceleration_end(t, forward, horizontal):
    low = first_sustained(t, horizontal <= 0.5, 0.5)
    reverse = first_sustained(t, forward <= -0.5, 0.5)
    if reverse is not None and (low is None or reverse < low):
        while reverse > 0 and not (forward[reverse - 1] >= 0 and forward[reverse] < 0):
            reverse -= 1
        return reverse
    return low


def first_stop(t, horizontal):
    """First <=0.2 m/s sample *inside* a continuous >=0.5 s run at <=0.5 m/s."""
    for start, end in runs(horizontal <= 0.5):
        if t[end] - t[start] >= 0.5 - 1e-9:
            stopped = np.flatnonzero(horizontal[start : end + 1] <= 0.2)
            if len(stopped):
                return start + int(stopped[0])
    return None


def deceleration_change(t, forward):
    rel = t - t[0]
    grid = np.arange(int(np.floor(rel[-1] / 0.1 + 1e-9)) + 1) * 0.1
    if len(grid) < 11:
        return None
    velocity = np.interp(grid, rel, forward)
    accel = (velocity[:-5] - velocity[5:]) / 0.5
    return float(np.max(np.abs(accel[5:] - accel[:-5])))


def axis_corrections(t, velocity, stick, gain, dt):
    # Motion uses the 100-ms moving average of the body-frame axis velocity.
    n = min(len(t), max(1, int(round(0.1 / dt))))
    v = np.convolve(velocity, np.ones(n) / n, mode="same") if n > 1 else velocity
    position = np.cumsum(v) * dt
    moves = [(a, b) for a, b in runs(np.abs(v) > 0.5) if t[b] - t[a] >= 0.5 - 1e-9]
    displacements = [position[b] - position[a] for a, b in moves]
    motion_reversals = sum(
        np.sign(prev) * current <= -0.05
        for prev, current in zip(displacements, displacements[1:], strict=False)
    )
    if stick is None:
        return len(moves), None, int(motion_reversals), None
    # Post-stop inputs count frame exposure, unlike pre-stop stick episodes, which use span.
    inputs = [(a, b) for a, b in runs(np.abs(stick) > 5) if (b - a + 1) * dt >= 0.1 - 1e-9]
    ineffective = command_reversals = 0
    for i, (a, b) in enumerate(inputs):
        direction = gain * np.sign(stick[a])
        end = min(b + int(round(2.0 / dt)), len(t) - 1)
        if i + 1 < len(inputs):
            end = min(end, max(inputs[i + 1][0] - 1, b))
        elapsed = np.arange(end - a + 1) * dt
        response = np.max(direction * (position[a : end + 1] - position[a] - v[a] * elapsed))
        if (b - a + 1) * dt < 1.0 and response < 0.05:
            ineffective += 1
        elif np.sign(v[a]) == -direction and abs(v[a]) > 0.2 and direction * v[end] > 0.2:
            command_reversals += 1
    return len(moves), ineffective, int(motion_reversals), command_reversals
