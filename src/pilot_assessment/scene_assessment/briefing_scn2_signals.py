"""Sample-window definitions used in the November briefing assessments."""

import numpy as np


def runs(mask):
    """Inclusive bounds of each continuous true run."""
    boundaries = np.diff(np.r_[False, mask, False].astype(np.int8))
    return list(
        zip(np.flatnonzero(boundaries == 1), np.flatnonzero(boundaries == -1) - 1, strict=False)
    )


def first_sustained(t, mask, seconds):
    return next((a for a, b in runs(mask) if t[b] - t[a] >= seconds - 1e-9), None)


def reversals(u, hyst):
    if len(u) < 2:
        return 0
    direction = count = 0
    high = low = extreme = u[0]
    for value in u[1:]:
        if direction == 0:
            high, low = max(high, value), min(low, value)
            if value < high - hyst:
                direction, extreme = -1, value
            elif value > low + hyst:
                direction, extreme = 1, value
        elif direction * (value - extreme) > 0:
            extreme = value
        elif direction * (extreme - value) > hyst:
            direction, extreme = -direction, value
            count += 1
    return count


def stick_count(t, u, threshold=12.0, first_free=True, start_sign=None):
    """D-029/D-039: timestamp span for adjustments, including within-episode retraces."""
    episodes = []
    for a, b in runs(np.abs(u) > 5):
        values = u[a : b + 1]
        peak = values[np.argmax(np.abs(values))]
        if t[b] - t[a] < 0.1 - 1e-9 or abs(peak) < threshold:
            continue
        if not episodes and start_sign is not None and np.sign(peak) != start_sign:
            continue
        episodes.append(values)
    retraces = sum(max(reversals(np.r_[0, values, 0], threshold) - 1, 0) for values in episodes)
    return max(len(episodes) - int(first_free), 0) + retraces


def initial_rest(t, speed, go):
    if go is None:
        return None
    low = first_sustained(t[go:], speed[go:] <= 0.5, 0.5)
    if low is None:
        return None
    low += go
    renewed = first_sustained(t[low:], speed[low:] > 0.5, 0.5)
    segment = speed[low : low + renewed] if renewed is not None else speed[low:]
    rest = np.flatnonzero(segment <= 0.2)
    return low + int(rest[0] if rest.size else np.argmin(segment))


def final_settle(speed):
    if not len(speed) or speed[-1] > 0.2:
        return None
    moving = np.flatnonzero(speed > 0.2)
    return int(moving[-1] + 1) if moving.size else 0


def correction_counts(speed, position, axes, dt):
    """D-020/D-039 movement, ineffective inputs and reversals after the first stop."""
    vectors = []
    for start, end in runs(speed > 0.2):
        displacement = np.atleast_1d(position[end] - position[start])
        if np.linalg.norm(displacement) >= 0.05:
            vectors.append(displacement)
    moving_reversals = sum(
        np.dot(prev / np.linalg.norm(prev), current) <= -0.05
        for prev, current in zip(vectors, vectors[1:], strict=False)
    )
    ineffective = stick_reversals = 0
    smoothing = max(1, min(len(speed), int(round(0.1 / dt))))
    for stick, raw_velocity, gain in axes:
        velocity = np.convolve(raw_velocity, np.ones(smoothing) / smoothing, mode="same")
        position_from_speed = np.cumsum(velocity) * dt
        episodes = [(a, b) for a, b in runs(np.abs(stick) > 5) if (b - a + 1) * dt >= 0.1 - 1e-9]
        for index, (a, b) in enumerate(episodes):
            end = min(len(stick) - 1, b + int(2.0 / dt))
            if index + 1 < len(episodes):
                end = min(end, episodes[index + 1][0] - 1)
            direction = gain * np.sign(stick[a])
            baseline = position_from_speed[a] + velocity[a] * np.arange(end - a + 1) * dt
            response = direction * (position_from_speed[a : end + 1] - baseline)
            if (b - a + 1) * dt < 1 and response.max() < 0.05:
                ineffective += 1
            elif velocity[a] * direction < -0.2 and velocity[end] * direction > 0.2:
                stick_reversals += 1
    return len(vectors), ineffective, max(int(moving_reversals), stick_reversals)
