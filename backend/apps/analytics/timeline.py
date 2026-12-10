"""
Deterministic reconstruction of an attempt's time (docs/V2-CONTRACTS.md section 5).

Pure functions: they take already-loaded events and attempt facts and return plain
data, so the same input always yields the same output and nothing touches the
database or the clock. All timestamps are *server* timestamps (``AttemptEvent.server_ts``);
client timestamps are never used for a time calculation.

Partition of the attempt
------------------------
The span ``[start, end]`` is cut at every interval boundary and every piece goes to
exactly one bucket, so the buckets always add up to ``elapsed_seconds``:

1. ``paused``       - an exceptional pause (``attempt_paused`` .. ``attempt_unpaused``);
2. otherwise, if a question is open (server ``question_enter`` .. ``question_exit``):
   ``offline`` > ``hidden`` > ``instructions`` > ``calculator`` > ``viewing`` (first match wins);
3. otherwise ``unattributed`` (no question was open: between sections, before the first
   question, after the last exit).

"Viewing" time is time the question was the open question *and* the page was observed
to be visible/online. It is **not** solving time or effort.

Evidence
--------
* hidden:    ``visibility_hidden`` event: ``[server_ts - duration_ms, server_ts]`` (the report is
             sent when the page becomes visible again). The duration is client-reported.
* offline:   (a) when heartbeats exist: any gap of more than ``OFFLINE_GAP_SECONDS`` between two
             presence signals (any event, the attempt start and end) counts as offline from
             ``previous_signal + OFFLINE_GAP_SECONDS`` to the next signal;
             (b) ``client_online`` events with ``payload.offline_ms``: ``[server_ts - offline_ms, server_ts]``.
* overlays:  ``instructions_opened/closed`` and ``calculator_opened/closed`` pairs. An overlay that
             was never closed in the log contributes nothing (legacy attempts have no close events)
             and is counted in ``anomalies.unclosed_overlays``.
* telemetry: ``legacy`` (no heartbeats: offline time cannot be observed, viewing time is reported
             as uncertain), ``partial`` (heartbeats cover less than ``FULL_COVERAGE`` of the
             attempt), ``full``.
"""

from __future__ import annotations

from bisect import bisect_right
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta
from fractions import Fraction
from typing import Any, Iterable

OFFLINE_GAP_SECONDS = 45
FULL_COVERAGE = 0.9
MAX_EVENTS = 20000  # per attempt scan cap (callers load at most this many events)
MAX_HIDDEN_PERIOD_SECONDS = 86_400

# Event kinds the reconstruction reads (also the filter used when loading events).
TIMELINE_KINDS = (
    "attempt_started",
    "question_enter",
    "question_exit",
    "response_changed",
    "response_cleared",
    "review_changed",
    "visibility_hidden",
    "client_online",
    "instructions_opened",
    "instructions_closed",
    "calculator_opened",
    "calculator_closed",
    "focus_lost",
    "focus_gained",
    "fullscreen_exit",
    "fullscreen_enter",
    "attempt_paused",
    "attempt_unpaused",
    "heartbeat",
    "section_enter",
    "section_finished",
    "submitted",
    "expired",
    "force_submitted",
)


@dataclass(frozen=True)
class TEvent:
    id: int
    kind: str
    question_key: str
    ts: datetime
    payload: dict


def to_tevents(rows: Iterable[tuple]) -> list[TEvent]:
    """``(id, kind, question_key, server_ts, payload)`` rows -> ``TEvent`` list."""
    return [TEvent(r[0], r[1], r[2] or "", r[3], r[4] or {}) for r in rows]


def _secs(a: datetime, b: datetime) -> float:
    return (b - a).total_seconds()


def _r(value: float) -> float:
    return round(value + 0.0, 3)


# --- interval helpers ---------------------------------------------------------------------------


def merge(intervals: list[tuple[datetime, datetime]]) -> list[tuple[datetime, datetime]]:
    out: list[tuple[datetime, datetime]] = []
    for a, b in sorted(i for i in intervals if i[1] > i[0]):
        if out and a <= out[-1][1]:
            if b > out[-1][1]:
                out[-1] = (out[-1][0], b)
        else:
            out.append((a, b))
    return out


class _Cover:
    """Point-in-interval lookup over a merged list."""

    def __init__(self, intervals: list[tuple[datetime, datetime]]):
        self.items = merge(intervals)
        self.starts = [a for a, _ in self.items]

    def covers(self, t: datetime) -> bool:
        i = bisect_right(self.starts, t) - 1
        return i >= 0 and self.items[i][0] <= t < self.items[i][1]

    def total(self, lo: datetime, hi: datetime) -> float:
        return sum(max(0.0, _secs(max(a, lo), min(b, hi))) for a, b in self.items if b > lo and a < hi)


def _clip(intervals, lo, hi):
    out = []
    for a, b in intervals:
        a, b = max(a, lo), min(b, hi)
        if b > a:
            out.append((a, b))
    return out


# --- evidence ---------------------------------------------------------------------------------------


def dedupe(events: list[TEvent]) -> tuple[list[TEvent], int]:
    """Sort by (server_ts, id) and drop exact repeats (same kind/question/timestamp, or
    the same hidden ``period_id``). Returns the events and the number dropped."""
    seen: set = set()
    out: list[TEvent] = []
    dropped = 0
    for e in sorted(events, key=lambda e: (e.ts, e.id)):
        if e.kind == "visibility_hidden":
            key: Any = ("vis", e.payload.get("period_id") or (e.ts, e.payload.get("duration_ms")))
        else:
            key = (e.kind, e.question_key, e.ts)
        if key in seen:
            dropped += 1
            continue
        seen.add(key)
        out.append(e)
    return out, dropped


def presence_gaps(signals: list[datetime], start: datetime, end: datetime) -> list[tuple[datetime, datetime]]:
    """Offline intervals implied by silence: for consecutive signals more than
    ``OFFLINE_GAP_SECONDS`` apart, ``[previous + OFFLINE_GAP_SECONDS, next]``."""
    points = sorted({s for s in signals if start <= s <= end} | {start, end})
    grace = timedelta(seconds=OFFLINE_GAP_SECONDS)
    gaps = []
    for a, b in zip(points, points[1:]):
        if b - a > grace:
            gaps.append((a + grace, b))
    return gaps


def _pairs(
    events: list[TEvent], open_kind: str, close_kind: str, end: datetime, *, until_end: bool = False
) -> tuple[list[tuple[datetime, datetime]], int]:
    """Open/close pairs by server time. An unclosed pair is dropped unless ``until_end``."""
    out, opened, unclosed = [], None, 0
    for e in events:
        if e.kind == open_kind:
            if opened is not None:
                unclosed += 1
            opened = e.ts
        elif e.kind == close_kind and opened is not None:
            out.append((opened, e.ts))
            opened = None
    if opened is not None:
        unclosed += 1
        if until_end:
            out.append((opened, end))
    return out, unclosed


def _foreground(events, qsec, windows, start, end, anomalies):
    """Sequential question intervals from server enter/exit events, capped."""
    raw: list[tuple[str, datetime, datetime, str]] = []
    open_key, open_ts = None, None

    def close(stop: datetime, how: str):
        raw.append((open_key, open_ts, stop, how))

    for e in events:
        if e.kind == "question_enter":
            if open_key == e.question_key:
                continue  # repeated enter of the open question
            if open_key is not None:
                anomalies["missing_exits"] += 1
                close(e.ts, "next_enter")
            open_key, open_ts = e.question_key, e.ts
        elif e.kind == "question_exit":
            if open_key == e.question_key:
                close(e.ts, "exit")
                open_key, open_ts = None, None
            else:
                anomalies["stray_exits"] += 1
    if open_key is not None:
        close(end, "open_at_end")

    out = []
    for key, a, b, how in raw:
        win = windows.get(qsec.get(key, ""))
        lo, hi = start, end
        if win:
            lo, hi = max(lo, win[0]), min(hi, win[1])
        a2, b2 = max(a, lo), min(b, hi)
        if b2 > a2:
            out.append({"question_key": key, "section_id": qsec.get(key, ""), "start": a2, "end": b2, "ended_by": how, "capped": (a2, b2) != (a, b)})
        else:
            anomalies["discarded_intervals"] += 1
    return out


# --- main reconstruction ------------------------------------------------------------------------------


def build_timeline(
    *,
    start: datetime,
    end: datetime,
    events: list[TEvent],
    question_sections: dict[str, str] | None = None,
    windows: dict[str, tuple[datetime, datetime]] | None = None,
    question_order: list[str] | None = None,
) -> dict:
    """Reconstruct elapsed time, per-question viewing time and the transitions of one attempt.

    ``windows`` maps section id -> (starts_at, ends_at) for sectional timing; intervals are
    cut to them. ``end`` is the submission time (or "now" for a running attempt).
    """
    qsec = question_sections or {}
    windows = windows or {}
    if end < start:
        end = start
    anomalies = defaultdict(int)
    evs, dropped = dedupe([e for e in events if e.ts <= end + timedelta(seconds=1)])
    anomalies["duplicate_events"] = dropped
    anomalies["missing_exits"] = 0
    anomalies["stray_exits"] = 0
    anomalies["discarded_intervals"] = 0

    # --- evidence intervals ---------------------------------------------------------------
    fg = _foreground(evs, qsec, windows, start, end, anomalies)

    paused, _ = _pairs(evs, "attempt_paused", "attempt_unpaused", end, until_end=True)
    hidden = []
    for e in evs:
        if e.kind == "visibility_hidden":
            dur = min(max(float(e.payload.get("duration_ms") or 0), 0.0) / 1000.0, MAX_HIDDEN_PERIOD_SECONDS)
            hidden.append((max(start, e.ts - timedelta(seconds=dur)), e.ts))
    reported_offline = []
    for e in evs:
        if e.kind == "client_online" and e.payload.get("offline_ms"):
            dur = min(max(float(e.payload["offline_ms"]), 0.0) / 1000.0, MAX_HIDDEN_PERIOD_SECONDS)
            reported_offline.append((max(start, e.ts - timedelta(seconds=dur)), e.ts))
    instr, u1 = _pairs(evs, "instructions_opened", "instructions_closed", end)
    calc, u2 = _pairs(evs, "calculator_opened", "calculator_closed", end)
    anomalies["unclosed_overlays"] = u1 + u2
    focus_lost, _ = _pairs(evs, "focus_lost", "focus_gained", end)

    heartbeats = [e.ts for e in evs if e.kind == "heartbeat"]
    if not heartbeats:
        telemetry = "legacy"
    else:
        grace = timedelta(seconds=OFFLINE_GAP_SECONDS)
        covered = _Cover(_clip([(h, h + grace) for h in heartbeats], start, end)).total(start, end)
        span = _secs(start, end)
        telemetry = "full" if span <= 0 or covered / span >= FULL_COVERAGE else "partial"
    gaps = presence_gaps([e.ts for e in evs], start, end) if heartbeats else []
    offline = merge(_clip(gaps + reported_offline, start, end))

    cover = {
        "paused": _Cover(_clip(paused, start, end)),
        "offline": _Cover(offline),
        "hidden": _Cover(_clip(hidden, start, end)),
        "instructions": _Cover(_clip(instr, start, end)),
        "calculator": _Cover(_clip(calc, start, end)),
    }
    unfocused = _Cover(_clip(focus_lost, start, end))
    fg_starts = [f["start"] for f in fg]

    # --- partition ---------------------------------------------------------------------------
    points = {start, end}
    for f in fg:
        points.add(f["start"])
        points.add(f["end"])
    for c in cover.values():
        for a, b in c.items:
            points.add(a)
            points.add(b)
    for a, b in unfocused.items:
        points.add(a)
        points.add(b)
    ordered = sorted(p for p in points if start <= p <= end)

    buckets = defaultdict(float)
    per_visit: list[dict] = [defaultdict(float) for _ in fg]
    unfocused_within_viewing = 0.0
    priority = ("offline", "hidden", "instructions", "calculator")
    for a, b in zip(ordered, ordered[1:]):
        length = _secs(a, b)
        if length <= 0:
            continue
        mid = a + (b - a) / 2
        if cover["paused"].covers(mid):
            buckets["paused"] += length
            continue
        i = bisect_right(fg_starts, mid) - 1
        if i < 0 or not (fg[i]["start"] <= mid < fg[i]["end"]):
            buckets["unattributed"] += length
            continue
        category = "viewing"
        for name in priority:
            if cover[name].covers(mid):
                category = name
                break
        buckets[category] += length
        per_visit[i][category] += length
        if category == "viewing" and unfocused.covers(mid):
            unfocused_within_viewing += length

    # --- per question and per visit --------------------------------------------------------------
    questions: dict[str, dict] = {}
    visit_no: dict[str, int] = defaultdict(int)
    visits = []
    for f, parts in zip(fg, per_visit):
        key = f["question_key"]
        visit_no[key] += 1
        n = visit_no[key]
        q = questions.setdefault(
            key,
            {
                "question_key": key,
                "section_id": f["section_id"],
                "visits": 0,
                "viewing_seconds": 0.0,
                "first_visit_viewing_seconds": 0.0,
                "revisit_viewing_seconds": 0.0,
                "hidden_seconds": 0.0,
                "offline_seconds": 0.0,
                "instructions_seconds": 0.0,
                "calculator_seconds": 0.0,
                "first_entered_at": f["start"],
            },
        )
        q["visits"] += 1
        q["viewing_seconds"] += parts["viewing"]
        q["first_visit_viewing_seconds" if n == 1 else "revisit_viewing_seconds"] += parts["viewing"]
        for name in ("hidden", "offline", "instructions", "calculator"):
            q[f"{name}_seconds"] += parts[name]
        visits.append(
            {
                "question_key": key,
                "section_id": f["section_id"],
                "visit": n,
                "start": f["start"].isoformat(),
                "end": f["end"].isoformat(),
                "offset_seconds": _r(_secs(start, f["start"])),
                "foreground_seconds": _r(sum(parts.values())),
                "viewing_seconds": _r(parts["viewing"]),
                "hidden_seconds": _r(parts["hidden"]),
                "offline_seconds": _r(parts["offline"]),
                "overlay_seconds": _r(parts["instructions"] + parts["calculator"]),
                "ended_by": f["ended_by"],
                "capped": f["capped"],
            }
        )
    for q in questions.values():
        q["foreground_seconds"] = q["viewing_seconds"] + q["hidden_seconds"] + q["offline_seconds"] + q["instructions_seconds"] + q["calculator_seconds"]
        q["first_entered_at"] = q["first_entered_at"].isoformat()
        for k, v in list(q.items()):
            if isinstance(v, float):
                q[k] = _r(v)

    transitions = []
    prev = None
    for v in visits:
        if prev is not None:
            transitions.append(
                {
                    "at_offset_seconds": v["offset_seconds"],
                    "from_question": prev["question_key"],
                    "to_question": v["question_key"],
                    "from_section": prev["section_id"],
                    "to_section": v["section_id"],
                    "section_change": prev["section_id"] != v["section_id"],
                    "revisit": v["visit"] > 1,
                }
            )
        prev = v

    elapsed = _secs(start, end)
    viewing = buckets["viewing"]
    foreground = sum(buckets[k] for k in ("viewing", "offline", "hidden", "instructions", "calculator"))
    uncertain = buckets["offline"] + (viewing if telemetry == "legacy" else 0.0)
    totals = {
        "elapsed_seconds": _r(elapsed),
        "paused_seconds": _r(buckets["paused"]),
        "foreground_seconds": _r(foreground),
        "viewing_seconds": _r(viewing),
        "hidden_seconds": _r(buckets["hidden"]),
        "offline_seconds": _r(buckets["offline"]),
        "instructions_seconds": _r(buckets["instructions"]),
        "calculator_seconds": _r(buckets["calculator"]),
        "unattributed_seconds": _r(buckets["unattributed"]),
        "uncertain_seconds": _r(uncertain),
        "unfocused_viewing_seconds": _r(unfocused_within_viewing),
    }
    ordered_questions = list(question_order or [])
    rank = {k: i for i, k in enumerate(ordered_questions)}
    q_rows = sorted(questions.values(), key=lambda q: (rank.get(q["question_key"], 10**9), q["first_entered_at"]))
    return {
        "telemetry": telemetry,
        "telemetry_note": {
            "full": "Heartbeats cover at least 90% of the attempt; offline gaps are observable.",
            "partial": "Heartbeats cover less than 90% of the attempt; uncovered time is reported as offline (uncertain).",
            "legacy": "No heartbeats were recorded for this attempt (taken before heartbeats existed): offline time cannot be observed, so all viewing time is reported as uncertain.",
        }[telemetry],
        "heartbeat_count": len(heartbeats),
        "start": start.isoformat(),
        "end": end.isoformat(),
        "totals": totals,
        "questions": q_rows,
        "visits": visits,
        "transitions": transitions,
        "offline_intervals": [{"start": a.isoformat(), "end": b.isoformat(), "seconds": _r(_secs(a, b))} for a, b in offline],
        "anomalies": {k: int(v) for k, v in anomalies.items()},
        "fullscreen_exits": sum(1 for e in evs if e.kind == "fullscreen_exit"),
        "definitions": DEFINITIONS,
    }


DEFINITIONS = {
    "viewing_seconds": "Time a question was the open question while the page was visible and online and no overlay (instructions/calculator) was open. This is viewing time, not solving time or effort.",
    "hidden_seconds": "Time inside question intervals during which the browser reported the page hidden (tab switch); the duration is client-reported.",
    "offline_seconds": f"Time inside question intervals with no event or heartbeat for more than {OFFLINE_GAP_SECONDS} seconds (counted from {OFFLINE_GAP_SECONDS} s after the last signal), or a reported offline period. Uncertain.",
    "unattributed_seconds": "Time with no open question (between sections, before the first question, after the last exit).",
    "paused_seconds": "Time under an administrator pause; excluded from everything else.",
    "uncertain_seconds": "Offline time, plus all viewing time when the attempt has no heartbeats (legacy).",
}


# --- response history ---------------------------------------------------------------------------------


def response_history(events: list[TEvent], start: datetime | None = None) -> dict[str, dict]:
    """Per-question change sequence from ``response_changed`` / ``response_cleared``.

    ``state``: ``available`` (every change event has a payload), ``partial`` or
    ``unavailable`` (events written before V2 carry no payload). ``last_saved_at`` is the
    server time of the final save of the question, whatever the state.
    """
    out: dict[str, dict] = {}
    review: dict[str, list] = defaultdict(list)
    for e in sorted(events, key=lambda e: (e.ts, e.id)):
        if e.kind == "review_changed":
            review[e.question_key].append({"at": e.ts.isoformat(), "marked": bool(e.payload.get("marked"))})
            continue
        if e.kind not in ("response_changed", "response_cleared"):
            continue
        q = out.setdefault(e.question_key, {"changes": [], "with_payload": 0, "total": 0, "last_saved_at": None})
        q["total"] += 1
        has = "payload" in e.payload
        if has:
            q["with_payload"] += 1
        q["last_saved_at"] = e.ts
        q["changes"].append(
            {
                "at": e.ts.isoformat(),
                "offset_seconds": _r(_secs(start, e.ts)) if start else None,
                "kind": e.kind,
                "revision": e.payload.get("revision"),
                "payload": e.payload.get("payload") if has else "unavailable",
                "marked_for_review": e.payload.get("marked_for_review") if "marked_for_review" in e.payload else None,
            }
        )
    for key, q in out.items():
        q["state"] = "available" if q["with_payload"] == q["total"] else ("unavailable" if q["with_payload"] == 0 else "partial")
        q["change_count"] = q["total"]
        q["review_changes"] = review.get(key, [])
    for key, items in review.items():
        out.setdefault(key, {"changes": [], "with_payload": 0, "total": 0, "last_saved_at": None, "state": "none", "change_count": 0, "review_changes": items})
    return out


# --- cumulative score progression ---------------------------------------------------------------------


def score_progression(start: datetime, last_saved: dict[str, datetime | None], scores: dict[str, Fraction]) -> dict:
    """Cumulative marks over time.

    Definition: each question's *final* score is credited at the server time its final
    response was saved. Questions never saved (unanswered) contribute 0 and are not plotted;
    questions that have a score but no recorded save time are listed in ``uncredited``.
    """
    points = []
    uncredited = []
    for key, score in scores.items():
        t = last_saved.get(key)
        if t is None:
            if score != 0:
                uncredited.append(key)
            continue
        points.append((t, key, score))
    points.sort(key=lambda p: (p[0], p[1]))
    running = Fraction(0)
    out = []
    for t, key, score in points:
        running += score
        out.append({"offset_seconds": _r(_secs(start, t)), "at": t.isoformat(), "question_key": key, "credited": score, "cumulative": running})
    return {"points": out, "uncredited": sorted(uncredited)}
