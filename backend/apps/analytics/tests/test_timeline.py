"""Pure, hand-computed checks of the time reconstruction (no database)."""

from datetime import datetime, timedelta, timezone
from fractions import Fraction

from apps.analytics import timeline as tl

T0 = datetime(2030, 1, 1, 10, 0, 0, tzinfo=timezone.utc)


def at(seconds):
    return T0 + timedelta(seconds=seconds)


class Log:
    def __init__(self):
        self.events, self.n = [], 0

    def add(self, kind, offset, key="", payload=None):
        self.n += 1
        self.events.append(tl.TEvent(self.n, kind, key, at(offset), payload or {}))
        return self


def build(log, end=600, sections=None, windows=None):
    return tl.build_timeline(
        start=at(0),
        end=at(end),
        events=log.events,
        question_sections=sections or {"q1": "S1", "q2": "S1", "q3": "S2"},
        windows=windows,
        question_order=["q1", "q2", "q3"],
    )


def full_log():
    log = Log()
    log.add("question_enter", 0, "q1")
    log.add("question_enter", 0, "q1")  # exact duplicate -> dropped
    log.add("question_exit", 10, "q9")  # stray exit
    log.add("visibility_hidden", 60, "q1", {"period_id": "p1", "duration_ms": 20000})  # hidden [40, 60]
    log.add("question_exit", 100, "q1")
    log.add("question_enter", 100, "q2")
    log.add("question_exit", 250, "q2")
    log.add("question_enter", 250, "q3")
    log.add("instructions_opened", 300, "q3")
    log.add("instructions_closed", 330, "q3")
    log.add("calculator_opened", 350, "q3")
    log.add("calculator_closed", 360, "q3")
    # q3 has no exit: the next enter closes it (missing exit)
    log.add("question_enter", 400, "q1")
    log.add("question_exit", 500, "q1")
    # Heartbeats every 15 s except the silent stretch 160..220 (exclusive).
    for s in range(15, 600, 15):
        if not 150 < s < 225:
            log.add("heartbeat", s, "", {"visible": True, "focused": True})
    for s in (160, 220):  # the silent stretch is 160 -> 220
        log.add("heartbeat", s, "", {"visible": True, "focused": True})
    return log


def test_full_telemetry_partition_is_exact():
    t = build(full_log())
    totals = t["totals"]
    assert t["telemetry"] == "full"
    assert totals["elapsed_seconds"] == 600
    # q1 0-100 (+ revisit 400-100... 400-500), q2 100-250, q3 250-400
    assert totals["foreground_seconds"] == 100 + 150 + 150 + 100
    assert totals["hidden_seconds"] == 20  # [40, 60] inside q1's first visit
    assert totals["offline_seconds"] == 15  # silence 160 -> 220: offline from 160 + 45 = 205 to 220
    assert totals["instructions_seconds"] == 30
    assert totals["calculator_seconds"] == 10
    assert totals["viewing_seconds"] == 500 - 20 - 15 - 30 - 10 == 425
    assert totals["unattributed_seconds"] == 100  # 500 -> 600, no open question
    assert totals["paused_seconds"] == 0
    parts = sum(totals[k] for k in ("paused_seconds", "viewing_seconds", "hidden_seconds", "offline_seconds", "instructions_seconds", "calculator_seconds", "unattributed_seconds"))
    assert parts == totals["elapsed_seconds"]
    assert totals["uncertain_seconds"] == 15
    assert t["anomalies"]["duplicate_events"] == 1
    assert t["anomalies"]["stray_exits"] == 1
    assert t["anomalies"]["missing_exits"] == 1


def test_per_question_first_visit_and_revisit():
    t = build(full_log())
    q = {x["question_key"]: x for x in t["questions"]}
    assert [x["question_key"] for x in t["questions"]] == ["q1", "q2", "q3"]
    assert q["q1"]["visits"] == 2
    assert q["q1"]["first_visit_viewing_seconds"] == 80  # 100 - 20 hidden
    assert q["q1"]["revisit_viewing_seconds"] == 100
    assert q["q1"]["viewing_seconds"] == 180
    assert q["q1"]["hidden_seconds"] == 20
    assert q["q2"]["viewing_seconds"] == 135 and q["q2"]["offline_seconds"] == 15
    assert q["q3"]["viewing_seconds"] == 110
    assert q["q3"]["instructions_seconds"] == 30 and q["q3"]["calculator_seconds"] == 10
    assert q["q3"]["foreground_seconds"] == 150
    # transitions: q1 -> q2 -> q3 -> q1 (revisit); section change at q2 -> q3 only
    assert [(x["from_question"], x["to_question"], x["section_change"], x["revisit"]) for x in t["transitions"]] == [
        ("q1", "q2", False, False),
        ("q2", "q3", True, False),
        ("q3", "q1", True, True),
    ]
    v = t["visits"]
    assert [(x["question_key"], x["visit"], x["ended_by"]) for x in v] == [("q1", 1, "exit"), ("q2", 1, "exit"), ("q3", 1, "next_enter"), ("q1", 2, "exit")]


def test_determinism_same_input_same_output():
    log = full_log()
    shuffled = Log()
    shuffled.events = list(reversed(log.events))
    assert build(log)["totals"] == build(shuffled)["totals"]


def test_legacy_attempt_reports_uncertain_time_instead_of_inventing_offline():
    log = Log()
    log.add("question_enter", 0, "q1")
    log.add("visibility_hidden", 50, "q1", {"period_id": "p", "duration_ms": 10000})  # [40, 50]
    log.add("client_online", 70, "", {"offline_ms": 5000})  # [65, 70]
    log.add("question_exit", 100, "q1")
    t = build(log, end=100)
    assert t["telemetry"] == "legacy"
    assert t["heartbeat_count"] == 0
    assert t["totals"]["viewing_seconds"] == 85
    assert t["totals"]["hidden_seconds"] == 10
    assert t["totals"]["offline_seconds"] == 5  # only the client-reported period; silence is not inferred
    assert t["totals"]["uncertain_seconds"] == 90  # 5 offline + all 85 viewing
    assert "legacy" in t["telemetry_note"] or "No heartbeats" in t["telemetry_note"]


def test_partial_coverage_when_heartbeats_are_sparse():
    log = Log()
    log.add("question_enter", 0, "q1")
    log.add("heartbeat", 10, "", {"visible": True, "focused": True})
    log.add("question_exit", 300, "q1")
    t = build(log, end=300)
    assert t["telemetry"] == "partial"
    # silence: signals at 0, 10, 300 -> offline from 10 + 45 = 55 to 300
    assert t["totals"]["offline_seconds"] == 245
    assert t["totals"]["viewing_seconds"] == 55


def test_pause_is_removed_from_everything_else():
    log = Log()
    log.add("question_enter", 0, "q1")
    log.add("attempt_paused", 30)
    log.add("attempt_unpaused", 90)
    log.add("question_exit", 120, "q1")
    t = build(log, end=120)
    assert t["totals"]["paused_seconds"] == 60
    assert t["totals"]["viewing_seconds"] == 60
    assert t["totals"]["elapsed_seconds"] == 120


def test_intervals_are_capped_at_section_window_and_attempt_end():
    log = Log()
    log.add("question_enter", 0, "q1")  # never exited
    t = build(log, end=100, windows={"S1": (at(0), at(60))})
    q1 = t["questions"][0]
    assert q1["viewing_seconds"] == 60
    assert t["totals"]["unattributed_seconds"] == 40
    assert t["visits"][0]["capped"] is True
    # without a window the open interval ends at the submission time
    t2 = build(log, end=100)
    assert t2["questions"][0]["viewing_seconds"] == 100
    # an enter before the section opens is cut to the window start
    log2 = Log()
    log2.add("question_enter", 0, "q1")
    log2.add("question_exit", 100, "q1")
    t3 = build(log2, end=100, windows={"S1": (at(30), at(80))})
    assert t3["questions"][0]["viewing_seconds"] == 50


def test_unclosed_overlay_is_not_guessed():
    log = Log()
    log.add("question_enter", 0, "q1")
    log.add("instructions_opened", 10, "q1")  # V1 never logged a close
    log.add("question_exit", 100, "q1")
    t = build(log, end=100)
    assert t["totals"]["instructions_seconds"] == 0
    assert t["anomalies"]["unclosed_overlays"] == 1
    assert t["totals"]["viewing_seconds"] == 100


def test_response_history_with_and_without_payload():
    log = Log()
    log.add("response_changed", 10, "q1", {"revision": 1, "payload": {"selected": "a"}, "marked_for_review": False})
    log.add("response_changed", 20, "q1", {"revision": 2, "payload": {"selected": "b"}, "marked_for_review": True})
    log.add("response_cleared", 30, "q1", {"revision": 3, "payload": None, "marked_for_review": True})
    log.add("response_changed", 15, "q2", {"revision": 1})  # pre-V2 event
    log.add("response_changed", 25, "q3", {"revision": 1})
    log.add("response_changed", 35, "q3", {"revision": 2, "payload": {"selected": "c"}})
    log.add("review_changed", 22, "q1", {"marked": True})
    h = tl.response_history(log.events, at(0))
    assert h["q1"]["state"] == "available" and h["q1"]["change_count"] == 3
    assert [c["payload"] for c in h["q1"]["changes"]] == [{"selected": "a"}, {"selected": "b"}, None]
    assert [c["offset_seconds"] for c in h["q1"]["changes"]] == [10, 20, 30]
    assert h["q1"]["last_saved_at"] == at(30)
    assert h["q1"]["review_changes"] == [{"at": at(22).isoformat(), "marked": True}]
    assert h["q2"]["state"] == "unavailable" and h["q2"]["changes"][0]["payload"] == "unavailable"
    assert h["q3"]["state"] == "partial"


def test_score_progression_credits_final_score_at_final_save_time():
    scores = {"q1": Fraction(4), "q2": Fraction(-1), "q3": Fraction(2, 3), "q4": Fraction(0), "q5": Fraction(1)}
    saved = {"q1": at(100), "q2": at(50), "q3": at(100), "q4": None}  # q5: scored but never saved
    p = tl.score_progression(at(0), saved, scores)
    assert [(x["question_key"], x["cumulative"]) for x in p["points"]] == [
        ("q2", Fraction(-1)),
        ("q1", Fraction(3)),
        ("q3", Fraction(11, 3)),
    ]
    assert p["uncredited"] == ["q5"]
