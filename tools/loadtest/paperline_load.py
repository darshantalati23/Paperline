#!/usr/bin/env python3
"""
Modest, reproducible load test for a *local* Paperline stack.

Simulates N concurrent students taking one exam end to end through the real
HTTP API: log in, start, (navigate + autosave) every question with short
think times, send heartbeats, then submit. Records per-endpoint latency
percentiles and errors. Standard library only.

    python tools/loadtest/paperline_load.py --base http://127.0.0.1:8010 \
        --admin-email admin@paperline.com --admin-password 1234 --students 25

Run it only against a local or explicitly authorised environment. It creates
throw-away student accounts (`load-<run>-<n>@example.invalid`) and one exam.
Results describe *this* machine and configuration only; do not extrapolate
them to hosted capacity.
"""

from __future__ import annotations

import argparse
import http.cookiejar
import json
import random
import statistics
import threading
import time
import urllib.error
import urllib.request
import uuid
from collections import defaultdict
from datetime import datetime, timedelta, timezone


class Client:
    """A cookie-keeping JSON client that mimics the SPA (CSRF header, session)."""

    def __init__(self, base: str, stats: "Stats"):
        self.base = base.rstrip("/")
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))
        self.stats = stats

    def csrf(self) -> str:
        return next((c.value for c in self.jar if c.name == "csrftoken"), "")

    def call(self, method: str, path: str, body=None, headers=None, label: str | None = None):
        data = json.dumps(body).encode() if body is not None else None
        h = {"Content-Type": "application/json", "Accept": "application/json", "Origin": self.base,
             "Referer": self.base + "/"}
        if method != "GET":
            h["X-CSRFToken"] = self.csrf()
        h.update(headers or {})
        req = urllib.request.Request(self.base + path, data=data, method=method, headers=h)
        started = time.perf_counter()
        status, payload = 0, None
        try:
            with self.opener.open(req, timeout=30) as resp:
                status = resp.status
                raw = resp.read()
                payload = json.loads(raw) if raw else None
        except urllib.error.HTTPError as exc:
            status = exc.code
            try:
                payload = json.loads(exc.read() or b"null")
            except ValueError:
                payload = None
        except Exception as exc:  # connection errors, timeouts
            payload = {"error": {"code": type(exc).__name__}}
        self.stats.record(label or f"{method} {path}", time.perf_counter() - started, status)
        return status, payload

    def login(self, email: str, password: str) -> None:
        self.call("GET", "/api/auth/csrf", label="GET csrf")
        status, payload = self.call("POST", "/api/auth/login", {"email": email, "password": password}, label="POST login")
        if status != 200:
            raise RuntimeError(f"login failed for {email}: {status} {payload}")


class Stats:
    def __init__(self):
        self.lock = threading.Lock()
        self.latency: dict[str, list[float]] = defaultdict(list)
        self.errors: dict[str, dict[int, int]] = defaultdict(lambda: defaultdict(int))

    def record(self, label: str, seconds: float, status: int) -> None:
        with self.lock:
            self.latency[label].append(seconds)
            if status == 0 or status >= 400:
                self.errors[label][status] += 1

    def report(self) -> dict:
        rows = {}
        for label, values in sorted(self.latency.items()):
            ordered = sorted(values)

            def pct(p):
                return ordered[min(len(ordered) - 1, int(round(p / 100 * (len(ordered) - 1))))]

            rows[label] = {
                "count": len(values),
                "p50_ms": round(statistics.median(ordered) * 1000, 1),
                "p95_ms": round(pct(95) * 1000, 1),
                "p99_ms": round(pct(99) * 1000, 1),
                "max_ms": round(ordered[-1] * 1000, 1),
                "errors": dict(self.errors.get(label, {})),
            }
        return rows


def create_exam(admin: Client, questions: int) -> str:
    _, exam = admin.call("POST", "/api/admin/exams", {"title": f"Load test {uuid.uuid4().hex[:6]}", "template": "custom"})
    exam_id = exam["id"]
    _, tree = admin.call("GET", f"/api/admin/exams/{exam_id}/tree")
    node = tree["sections"][0]["id"]
    for i in range(questions):
        admin.call("POST", f"/api/admin/exams/{exam_id}/questions", {
            "node_id": node, "type": "mcq", "title": f"Load {i + 1}", "content_md": f"Load question {i + 1}",
            "definition": {"options": [{"id": k, "content_md": k.upper()} for k in "abcd"]},
            "answer_key": {"correct": ["b"]}, "solution_md": "B.", "preset": "mcq-4-1",
        })
    now = datetime.now(timezone.utc)
    admin.call("PATCH", f"/api/admin/exams/{exam_id}", {
        "timing_mode": "window", "duration_seconds": 3600,
        "opens_at": (now - timedelta(minutes=5)).isoformat(), "closes_at": (now + timedelta(hours=3)).isoformat(),
    })
    status, payload = admin.call("POST", f"/api/admin/exams/{exam_id}/publish")
    if status != 200:
        raise RuntimeError(f"publish failed: {payload}")
    return exam_id


def student_journey(base: str, stats: Stats, exam_id: str, email: str, password: str, think: float,
                    barrier: threading.Barrier, failures: list) -> None:
    c = Client(base, stats)
    try:
        c.call("GET", "/api/auth/csrf", label="GET csrf")
        status, payload = c.call("POST", "/api/auth/register",
                                 {"email": email, "password": password, "display_name": email.split("@")[0]},
                                 label="POST register")
        if status not in (200, 201):
            c.login(email, password)
        barrier.wait(timeout=120)  # everyone starts together: worst-case start burst
        status, started = c.call("POST", f"/api/student/exams/{exam_id}/start", {"acknowledged": True}, label="POST start")
        if status not in (200, 201):
            raise RuntimeError(f"start {status} {started}")
        attempt, token = started["attempt_id"], started["session_token"]
        session = {"X-Attempt-Session": token}
        _, state = c.call("GET", f"/api/student/attempts/{attempt}", headers=session, label="GET attempt state")
        last_beat = 0.0
        for key in state["paper"]["sequence"]:
            c.call("POST", f"/api/student/attempts/{attempt}/navigate", {"question_key": key, "op_id": uuid.uuid4().hex},
                   headers=session, label="POST navigate")
            time.sleep(random.uniform(0.5, 1.5) * think)
            c.call("PUT", f"/api/student/attempts/{attempt}/responses/{key}",
                   {"payload": {"selected": random.choice("abcd")}, "marked_for_review": False,
                    "base_revision": 0, "op_id": uuid.uuid4().hex, "commit": False},
                   headers=session, label="PUT response")
            if time.monotonic() - last_beat > 15:
                c.call("POST", f"/api/student/attempts/{attempt}/heartbeat",
                       {"visible": True, "focused": True, "question_key": key,
                        "client_ts": datetime.now(timezone.utc).isoformat()},
                       headers=session, label="POST heartbeat")
                last_beat = time.monotonic()
            if random.random() < 0.2:
                c.call("GET", f"/api/student/attempts/{attempt}/clock", label="GET clock")
        status, _ = c.call("POST", f"/api/student/attempts/{attempt}/submit", {"op_id": uuid.uuid4().hex},
                           headers=session, label="POST submit")
        if status != 200:
            raise RuntimeError(f"submit {status}")
    except Exception as exc:  # recorded, not raised: one failing user must not stop the run
        failures.append(f"{email}: {exc}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--base", default="http://127.0.0.1:8010")
    parser.add_argument("--admin-email", required=True)
    parser.add_argument("--admin-password", required=True)
    parser.add_argument("--students", type=int, default=10)
    parser.add_argument("--questions", type=int, default=20)
    parser.add_argument("--think", type=float, default=1.0, help="mean seconds between questions")
    parser.add_argument("--out", help="write the JSON report here")
    args = parser.parse_args()

    stats = Stats()
    admin = Client(args.base, stats)
    admin.login(args.admin_email, args.admin_password)
    exam_id = create_exam(admin, args.questions)
    run = uuid.uuid4().hex[:6]
    barrier = threading.Barrier(args.students)
    failures: list[str] = []
    threads = [
        threading.Thread(target=student_journey, args=(args.base, stats, exam_id,
                         f"load-{run}-{i}@example.invalid", f"Load-pass-{run}-{i}!", args.think, barrier, failures))
        for i in range(args.students)
    ]
    started = time.perf_counter()
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    elapsed = time.perf_counter() - started
    _, monitor = admin.call("GET", f"/api/admin/exams/{exam_id}/monitor", label="GET monitor")
    report = {
        "base": args.base, "students": args.students, "questions": args.questions, "think_s": args.think,
        "wall_seconds": round(elapsed, 1), "failed_journeys": failures, "endpoints": stats.report(),
        "monitor_counts": (monitor or {}).get("counts"),
    }
    text = json.dumps(report, indent=2)
    print(text)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(text)


if __name__ == "__main__":
    main()
