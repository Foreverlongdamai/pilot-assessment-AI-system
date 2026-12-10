"""Subject-level inference for the briefing's fixed same-source evidence model."""

from __future__ import annotations

from itertools import groupby

import numpy as np
from scipy.special import log_expit, logsumexp, ndtri

# Each regular group shares one unit of discrimination. Missing members do not
# transfer their strength to the observed members.
_GROUPS = {
    "straight": (("speed", "stick"), ("trk1_lat", "trk1_hdg", "lat1")),
    "stop": (
        ("trk2_lat", "trk2_hdg", "lat2"),
        ("smo_pp", "smo_H"),
        ("init_lon", "fin_lon"),
        ("init_lat", "fin_lat"),
        ("fin_hdg",),
        ("stop_mv", "stop_ineff", "stop_rev"),
    ),
    "translation": (
        ("s3_track", "s3_lon", "s3_lat"),
        ("s3_init", "s3_final"),
        ("s3_time",),
        ("s3_mv", "s3_ineff", "s3_rev"),
    ),
    "vertical": (
        ("s5_start",),
        ("s5_heave", "s5_acc"),
        ("s5_mv", "s5_ineff", "s5_rev"),
    ),
}
_STRENGTHS = {
    subject: {key: 1.0 / len(group) for group in groups for key in group}
    for subject, groups in _GROUPS.items()
}
# The deceleration safety event contributes once, when triggered.
_STRENGTHS["stop"]["smo_B"] = 0.25
_INITIAL_POSITION = frozenset({"init_lon", "init_lat"})
_GRID = ndtri((np.arange(9) + 0.5) / 9.0)


def _log_likelihoods(strength: float) -> dict[str, np.ndarray]:
    slope = 1.7 * strength
    low = slope * (_GRID + 0.605)
    high = slope * (_GRID - 0.605)
    # Log of the difference between the two cumulative category probabilities.
    middle = log_expit(low) + log_expit(-high) + np.log(-np.expm1(-slope * 1.21))
    return {"D": log_expit(high), "A": middle, "U": log_expit(-low)}


_LIKELIHOODS = {
    strength: _log_likelihoods(strength)
    for strength in {strength for weights in _STRENGTHS.values() for strength in weights.values()}
}
_REFERENCE = 100 * np.exp(_LIKELIHOODS[1.0]["D"]) + 50 * np.exp(_LIKELIHOODS[1.0]["A"])


def score_subject(subject_id: str, performances: list[dict]) -> dict | None:
    """Score observed D/A/U grades in input (event) order using nine equal-prior bins.

    A missing grade (None) or an untriggered safety check (N) adds no evidence.
    Each initial stop-position axis contributes only on U, using its usual fixed
    within-axis strength. Re-extract older stop reports from the source CSV to
    apply the current position boundaries and remove the retired init_over item.
    The caller decides whether the applicable windows and required instances are
    complete enough to publish a final result. Hover is assessed by rules alone.
    With no event name, an observed measure supplies its own checkpoint name.
    """
    if subject_id == "hover":
        return None
    if subject_id not in _STRENGTHS:
        raise ValueError(f"Unknown briefing subject: {subject_id!r}")

    weights = _STRENGTHS[subject_id]
    seen = set()
    observations = []
    for row in performances:
        key, grade = row["key"], row["grade"]
        if key not in weights:
            raise ValueError(f"Unknown performance {key!r} for subject {subject_id!r}")
        instance = row.get("instance")
        identity = (instance, key)
        if identity in seen:
            raise ValueError(f"Duplicate performance {key!r} for instance {instance!r}")
        seen.add(identity)
        if grade is None or (key == "smo_B" and grade == "N"):
            continue
        if key in _INITIAL_POSITION and grade in ("D", "A", "N"):
            continue
        if grade not in ("D", "A", "U") or (key == "smo_B" and grade != "U"):
            raise ValueError(f"Invalid grade {grade!r} for performance {key!r}")
        event = row.get("event") or key
        observations.append(((instance, event), _LIKELIHOODS[weights[key]][grade]))

    if not observations:
        return None
    log_mass = np.full(9, -np.log(9.0))
    timeline = []
    for (instance, event), group in groupby(observations, key=lambda obs: obs[0]):
        for _, log_factor in group:
            log_mass += log_factor
        posterior = np.exp(log_mass - logsumexp(log_mass))
        score = float(posterior @ _REFERENCE)
        timeline.append({"instance": instance, "event": event, "score": score})

    # The low/mid/high prior tertiles align with the edges of these nine equal-mass bins.
    low, mid, high = posterior.reshape(3, 3).sum(axis=1)
    return {
        "score": score,
        "sd": float(np.sqrt(posterior @ (_REFERENCE - score) ** 2)),
        "bands": {"low": float(low), "mid": float(mid), "high": float(high)},
        "grid": _GRID.tolist(),
        "posterior": posterior.tolist(),
        "timeline": timeline,
    }
