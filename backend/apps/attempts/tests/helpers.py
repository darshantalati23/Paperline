"""Helpers for the V2 engine tests."""

from __future__ import annotations

from datetime import timedelta

from apps.exams import services as exam_services
from apps.exams.models import ExamItem, SectionNode

from .fixtures import Built, make_exam, make_mcq


def v2_exam(admin, clk, **kw) -> Built:
    """``make_exam`` with a sane individual-mode start window unless one is given."""
    if kw.get("mode", "individual") == "individual":
        kw.setdefault("latest_start", clk.now() + timedelta(hours=2))
    return make_exam(admin, **kw)


def build_draft(admin, clk, *, node_settings: dict | None = None, **kw) -> Built:
    """Create an unpublished exam, apply ``node_settings`` {section index or (section, sub) -> dict}, return it."""
    built = v2_exam(admin, clk, publish=False, **kw)
    for index, settings in (node_settings or {}).items():
        SectionNode.objects.filter(pk=built.sections[index]["id"]).update(settings=settings)
    return built


def publish(admin, built: Built) -> Built:
    exam_services.publish(built.exam.id, admin)
    built.exam.refresh_from_db()
    return built


def add_subsection(built: Built, section: int, title: str, count: int, settings: dict | None = None, factory=make_mcq):
    """Add a subsection with ``count`` new questions to ``built.sections[section]`` (draft only)."""
    exam = built.exam
    parent = SectionNode.objects.get(pk=built.sections[section]["id"])
    sub = exam_services.add_node(exam, kind="subsection", title=title, parent=parent, settings=settings or {})
    questions = [factory() for _ in range(count)]
    exam_services.add_items(exam, sub, [q.id for q in questions])
    built.sections[section].setdefault("subs", []).append({"id": str(sub.id), "questions": questions})
    return sub, questions


def set_item(built: Built, question, **fields) -> None:
    ExamItem.objects.filter(exam=built.exam, question=question).update(**fields)
