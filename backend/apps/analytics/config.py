"""
Documented, configurable thresholds for analytics (override in Django settings with
``PAPERLINE_ANALYTICS = {"slow_factor": 2.0, ...}``). Every value is echoed in the API
payloads that use it, so the UI never has to guess.
"""

from __future__ import annotations

from django.conf import settings

DEFAULTS = {
    # Cohort privacy: below this many participants no peer aggregate is shown.
    "cohort_suppress_below": 5,
    # The top-10% figures need at least this many participants.
    "top10_min_n": 10,
    # Time classification: viewing time >= slow_factor x reference is "slow",
    # < fast_factor x reference is "fast".
    "slow_factor": 1.5,
    "fast_factor": 0.5,
    # Median viewing time of fully-correct participants is used as the reference only with this many of them.
    "reference_min_correct": 5,
    # Without any reference, a question is "time-intensive" when its viewing time is at least this
    # multiple of the median per-question viewing time of the same attempt.
    "intensive_vs_own_median": 2.0,
    # Topic weakness: marks ratio below this, over at least `weak_topic_min_questions` questions.
    "weak_topic_ratio": 0.5,
    "weak_topic_min_questions": 2,
    # Item analysis: minimum participants for discrimination / alpha / percentile statistics.
    "item_min_n": 10,
    "facility_low": 0.10,
    "facility_high": 0.95,
    "discrimination_negative": 0.0,
    # Recommendations
    "late_half_drop_points": 15.0,
    "uncertain_time_share": 0.25,
    # Hard bound on events read for one attempt, and on attempts whose timelines are rebuilt at once.
    "max_events_per_attempt": 20000,
    "max_cohort_timelines": 1000,
}


def cfg(name: str):
    override = getattr(settings, "PAPERLINE_ANALYTICS", None) or {}
    return override.get(name, DEFAULTS[name])


def snapshot() -> dict:
    """All effective thresholds, as echoed in API payloads."""
    return {k: cfg(k) for k in DEFAULTS}
