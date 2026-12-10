"""
Shared test helpers for the live-exam modules (attempts, integrity, results).

Builds *real* data through the same services the application uses: users,
bank questions, an examination (``create_exam`` / ``add_items``) and a
published snapshot (``publish``). Time is controlled with the ``clk``
fixture, which monkeypatches ``apps.common.clock.now``.
"""

from __future__ import annotations

import itertools
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.common import clock as clock_module
from apps.exams import services as exam_services
from apps.exams.models import Exam, SectionNode
from apps.exams.policies import normalise_policies
from apps.grading.models import GradingPreset, GradingPresetVersion
from apps.questions.models import Question

SOLUTION_MARKER = "SOLUTION-SECRET"
_counter = itertools.count(1)


class Clock:
    """A movable 'now' for deterministic timing tests."""

    def __init__(self) -> None:
        self.current = timezone.now().replace(microsecond=0)

    def now(self) -> datetime:
        return self.current

    def set(self, value: datetime) -> None:
        self.current = value

    def advance(self, seconds: float) -> None:
        self.current += timedelta(seconds=seconds)


@pytest.fixture
def clk(monkeypatch) -> Clock:
    c = Clock()
    monkeypatch.setattr(clock_module, "now", c.now)
    return c


@pytest.fixture
def admin(db) -> User:
    return User.objects.create_user(username="admin1", password="pw-admin-1", role="admin", display_name="Ada Admin")


@pytest.fixture
def alice(db) -> User:
    return User.objects.create_user(username="alice", password="pw-alice-1", role="student", display_name="Alice")


@pytest.fixture
def bob(db) -> User:
    return User.objects.create_user(username="bob", password="pw-bob-1", role="student", display_name="Bob")


def api(user: User | None = None) -> APIClient:
    client = APIClient()
    if user is not None:
        client.force_login(user)
    return client


def preset(key: str, strategy: str, params: dict) -> GradingPresetVersion:
    p, _ = GradingPreset.objects.get_or_create(key=key, defaults={"name": key})
    v, _ = GradingPresetVersion.objects.get_or_create(preset=p, version=1, defaults={"strategy": strategy, "params": params})
    return v


def mcq_preset() -> GradingPresetVersion:
    return preset("t-mcq-4-1", "fixed", {"correct": "4", "incorrect": "-1", "unanswered": "0"})


def msq_preset() -> GradingPresetVersion:
    return preset("t-msq-exact", "msq_exact", {"correct": "4", "incorrect": "-2", "unanswered": "0"})


def make_mcq(topics=("kinematics",), correct="b", **extra) -> Question:
    n = next(_counter)
    return Question.objects.create(
        type="mcq",
        title=f"Q{n}",
        content_md=f"What is {n} + {n}?",
        definition={"options": [{"id": i, "content_md": f"Option {i} of {n}"} for i in "abcd"]},
        answer_key={"correct": [correct]},
        solution_md=f"{SOLUTION_MARKER}-{n}: the answer is {correct}.",
        preset_version=mcq_preset(),
        topics=list(topics),
        **extra,
    )


def make_gate_mcq(topics=("kinematics",), **extra) -> Question:
    """1 mark, a wrong answer loses 1/3 (exact fractions end up in the totals)."""
    q = make_mcq(topics=topics, **extra)
    q.preset_version = preset("t-gate-1", "fractional_negative", {"marks": "1", "negative_fraction": "1/3", "unanswered": "0"})
    q.save()
    return q


def make_msq() -> Question:
    n = next(_counter)
    return Question.objects.create(
        type="msq",
        title=f"M{n}",
        content_md=f"Select all that apply ({n}).",
        definition={"options": [{"id": i, "content_md": f"Choice {i} of {n}"} for i in "abcd"]},
        answer_key={"correct": ["a", "c"]},
        solution_md=f"{SOLUTION_MARKER}-M{n}",
        preset_version=msq_preset(),
        topics=["sets"],
    )


@dataclass
class Built:
    exam: Exam
    sections: list[dict] = field(default_factory=list)  # [{"id", "questions": [Question]}]

    @property
    def questions(self) -> list[Question]:
        return [q for s in self.sections for q in s["questions"]]

    def keys(self, section: int = 0) -> list[str]:
        return [str(q.id) for q in self.sections[section]["questions"]]


def make_exam(
    admin: User,
    *,
    title: str = "Mock exam",
    mode: str = "individual",
    duration: int | None = 3600,
    opens_at: datetime | None = None,
    closes_at: datetime | None = None,
    late_entry: int | None = None,
    latest_start: datetime | None = None,
    shortened: bool = False,
    sectional: bool = False,
    policies: dict | None = None,
    sections: list[tuple] | None = None,
    n: int = 3,
    publish: bool = True,
    question_factory=make_mcq,
) -> Built:
    """``sections`` = [(title, question_count, duration_seconds_or_None), ...]."""
    specs = sections or [("Section 1", n, None)]
    exam = exam_services.create_exam(title=title, template_key="custom", actor=admin)
    first = exam.nodes.get(parent__isnull=True)
    built = Built(exam)
    for index, (s_title, count, s_duration) in enumerate(specs):
        node = first if index == 0 else exam_services.add_node(exam, kind="section", title=s_title, parent=None)
        node.title, node.duration_seconds = s_title, s_duration
        node.save()
        questions = [question_factory() for _ in range(count)]
        exam_services.add_items(exam, node, [q.id for q in questions])
        built.sections.append({"id": str(node.id), "questions": questions})
    exam.refresh_from_db()
    exam.timing_mode, exam.duration_seconds = mode, duration
    exam.opens_at, exam.closes_at, exam.late_entry_seconds = opens_at, closes_at, late_entry
    exam.latest_start_at, exam.allow_shortened_attempts, exam.sectional_timing = latest_start, shortened, sectional
    exam.policies = normalise_policies(policies or {})
    exam.save()
    if publish:
        exam_services.publish(exam.id, admin)
        exam.refresh_from_db()
    return built


class Console:
    """A student's browser: wraps the API client, the attempt id and the session token."""

    def __init__(self, user: User, exam: Exam | Built):
        self.user = user
        self.exam = exam.exam if isinstance(exam, Built) else exam
        self.client = api(user)
        self.attempt_id: str | None = None
        self.token: str | None = None
        self._op = itertools.count(1)

    def op(self) -> str:
        return f"op-{uuid.uuid4().hex[:10]}-{next(self._op)}"

    def headers(self, token: str | None = "__own__") -> dict:
        token = self.token if token == "__own__" else token
        return {"HTTP_X_ATTEMPT_SESSION": token} if token else {}

    def start(self, **body):
        r = self.client.post(f"/api/student/exams/{self.exam.id}/start", {"acknowledged": True, **body}, format="json")
        if r.status_code == 200:
            self.attempt_id = r.data["attempt_id"]
            if r.data.get("session_token"):
                self.token = r.data["session_token"]
        return r

    def url(self, suffix: str = "") -> str:
        return f"/api/student/attempts/{self.attempt_id}{suffix}"

    def state(self, token="__own__"):
        return self.client.get(self.url(), **self.headers(token))

    def clock(self):
        return self.client.get(self.url("/clock"))

    def answer(self, qkey, payload, base_revision=0, op_id=None, token="__own__", **extra):
        body = {"payload": payload, "base_revision": base_revision, "op_id": op_id or self.op(), **extra}
        return self.client.put(self.url(f"/responses/{qkey}"), body, format="json", **self.headers(token))

    def navigate(self, qkey, token="__own__", op_id=None):
        return self.client.post(self.url("/navigate"), {"question_key": qkey, "op_id": op_id or self.op()}, format="json", **self.headers(token))

    def finish_section(self, section_id, token="__own__"):
        return self.client.post(self.url("/finish-section"), {"section_id": section_id}, format="json", **self.headers(token))

    def submit(self, token="__own__"):
        return self.client.post(self.url("/submit"), {"op_id": self.op()}, format="json", **self.headers(token))

    def takeover(self):
        r = self.client.post(self.url("/takeover"), {}, format="json")
        if r.status_code == 200:
            self.token = r.data["session_token"]
        return r

    def hidden(self, period_id, duration_ms=5000, token="__own__"):
        now = timezone.now()
        body = {
            "period_id": period_id,
            "hidden_at": (now - timedelta(seconds=10)).isoformat(),
            "visible_at": now.isoformat(),
            "duration_ms": duration_ms,
        }
        return self.client.post(self.url("/visibility"), body, format="json", **self.headers(token))


def correct_payload(question: Question):
    if question.type == "mcq":
        return {"selected": question.answer_key["correct"][0]}
    return {"selected": question.answer_key["correct"]}


@pytest.fixture(autouse=True)
def fast_password_hashing(settings):
    """create_user() hashes passwords; the default PBKDF2 is needlessly slow for tests."""
    settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
