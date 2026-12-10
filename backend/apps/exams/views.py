"""
Administrator API for examination authoring (mounted under /api/admin/).

    GET    exams/templates
    GET    exams                       list
    POST   exams                       {title, template}
    GET    exams/<id>                  settings
    PATCH  exams/<id>                  settings & policies (base_revision for autosave)
    DELETE exams/<id>                  only without attempts
    POST   exams/<id>/duplicate
    GET    exams/<id>/tree             sections → subsections → items (brief questions)
    POST   exams/<id>/nodes            add section/subsection
    PATCH  exams/<id>/nodes/<nid>      rename / instructions / duration / settings
    DELETE exams/<id>/nodes/<nid>
    POST   exams/<id>/layout           reorder & move (whole tree, transactional)
    POST   exams/<id>/items            add existing bank questions {node_id, question_ids}
    PATCH  exams/<id>/items/<iid>      {pin_position}
    DELETE exams/<id>/items/<iid>      remove from paper (question stays in bank)
    POST   exams/<id>/questions        create a new question and place it {node_id, ...question fields}
    GET    exams/<id>/summary          paper summary + validation report
    POST   exams/<id>/publish | unpublish
    GET    exams/<id>/preview          student renderer payload built from the draft (admin preview mode)
    GET    exams/<id>/versions
    GET    exams/<id>/audit
    POST   exams/<id>/items/bulk       {item_ids, action: move|remove|pin|unpin|set_variant, node_id?, variant_key?}
    POST   exams/<id>/items/duplicate  {item_ids}
    GET|POST        exams/<id>/accommodations
    PATCH|DELETE    exams/<id>/accommodations/<aid>
    POST   exams/<id>/save-as-template {name, description?}
    GET    exam-templates              user-defined templates
    DELETE exam-templates/<id>
"""

from __future__ import annotations

from datetime import timedelta

from django.db import transaction
from django.db.models import Count, Q
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.common.errors import conflict, not_found, validation_error
from apps.common.models import AuditLog
from apps.common.permissions import IsAdminRole
from apps.questions.models import Question
from apps.questions.services import serialize_question
from apps.questions.views import QuestionInputSerializer, apply_question_input

from . import services
from .models import Accommodation, Exam, ExamItem, ExamStatus, ExamTemplate, NodeKind, SectionNode, TimingMode
from .snapshot import build_paper, build_snapshot, default_ordering, student_view
from .templates import template_catalogue


def _iso(v):
    return v.isoformat() if v else None


def serialize_exam(exam: Exam, counts: dict | None = None) -> dict:
    pv = exam.published_version
    return {
        "id": str(exam.id),
        "title": exam.title,
        "description": exam.description,
        "instructions_md": exam.instructions_md,
        "template_key": exam.template_key,
        "status": exam.status,
        "timing_mode": exam.timing_mode,
        "duration_seconds": exam.duration_seconds,
        "opens_at": _iso(exam.opens_at),
        "closes_at": _iso(exam.closes_at),
        "late_entry_seconds": exam.late_entry_seconds,
        "latest_start_at": _iso(exam.latest_start_at),
        "allow_shortened_attempts": exam.allow_shortened_attempts,
        "sectional_timing": exam.sectional_timing,
        "hard_close": exam.hard_close,
        "policies": exam.policies,
        "published_version": (
            {"id": str(pv.id), "version": pv.version, "published_at": _iso(pv.published_at),
             "question_count": pv.snapshot.get("totals", {}).get("question_count"),
             "max_score": pv.snapshot.get("totals", {}).get("max_score"),
             "schedule": {k: pv.snapshot["timing"].get(k) for k in ("start_from", "start_until", "ends_at")}}
            if pv else None
        ),
        "published_at": _iso(exam.published_at),
        "closed_at": _iso(exam.closed_at),
        "scores_released_at": _iso(exam.scores_released_at),
        "solutions_released_at": _iso(exam.solutions_released_at),
        "draft_revision": exam.draft_revision,
        "created_at": _iso(exam.created_at),
        "updated_at": _iso(exam.updated_at),
        "counts": counts or {},
    }


def get_exam(pk, *, lock: bool = False) -> Exam:
    qs = Exam.objects.select_related("published_version")
    if lock:
        # Lock only the exam row; the nullable published_version join cannot be locked.
        qs = qs.select_for_update(of=("self",))
    exam = qs.filter(pk=pk).first()
    if exam is None:
        raise not_found("Examination not found.")
    return exam


def ensure_editable(exam: Exam) -> None:
    if exam.status == ExamStatus.CLOSED:
        raise conflict("exam_closed", "This examination is closed. Duplicate it to make changes.")


class TemplateListView(APIView):
    permission_classes = [IsAdminRole]

    def get(self, request):
        return Response({"templates": template_catalogue()})


class ExamCreateSerializer(serializers.Serializer):
    title = serializers.CharField(max_length=200)
    # built-in key ("jee", "gate", "cat", "custom") or "user:<uuid>" (a saved template)
    template = serializers.CharField(max_length=64, default="custom")


class ExamListView(APIView):
    permission_classes = [IsAdminRole]

    def get(self, request):
        exams = (
            Exam.objects.select_related("published_version")
            .annotate(
                n_questions=Count("items", distinct=True),
                n_attempts=Count("attempts", distinct=True),
                n_submitted=Count("attempts", filter=Q(attempts__status="submitted"), distinct=True),
            )
            .order_by("-updated_at")
        )
        if st := request.query_params.get("status"):
            exams = exams.filter(status=st)
        rows = [
            serialize_exam(
                e, {"questions": e.n_questions, "attempts": e.n_attempts, "submitted": e.n_submitted,
                    "in_progress": e.n_attempts - e.n_submitted}
            )
            for e in exams
        ]
        return Response({"results": rows})

    def post(self, request):
        ser = ExamCreateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        exam = services.create_exam(
            title=ser.validated_data["title"], template_key=ser.validated_data["template"], actor=request.user
        )
        return Response(serialize_exam(exam), status=status.HTTP_201_CREATED)


class ExamSettingsSerializer(serializers.Serializer):
    title = serializers.CharField(max_length=200, required=False)
    description = serializers.CharField(required=False, allow_blank=True, max_length=5000)
    instructions_md = serializers.CharField(required=False, allow_blank=True, max_length=50_000)
    timing_mode = serializers.ChoiceField(choices=TimingMode.choices, required=False)
    duration_seconds = serializers.IntegerField(required=False, allow_null=True, min_value=0, max_value=86_400)
    opens_at = serializers.DateTimeField(required=False, allow_null=True)
    closes_at = serializers.DateTimeField(required=False, allow_null=True)
    late_entry_seconds = serializers.IntegerField(required=False, allow_null=True, min_value=0, max_value=86_400)
    latest_start_at = serializers.DateTimeField(required=False, allow_null=True)
    allow_shortened_attempts = serializers.BooleanField(required=False)
    sectional_timing = serializers.BooleanField(required=False)
    hard_close = serializers.BooleanField(required=False)
    policies = serializers.JSONField(required=False)
    base_revision = serializers.IntegerField(required=False)


class ExamDetailView(APIView):
    permission_classes = [IsAdminRole]

    def get(self, request, pk):
        exam = get_exam(pk)
        attempts = exam.attempts.aggregate(
            total=Count("id"), submitted=Count("id", filter=Q(status="submitted"))
        )
        counts = {"questions": exam.items.count(), "attempts": attempts["total"], "submitted": attempts["submitted"],
                  "in_progress": attempts["total"] - attempts["submitted"]}
        return Response(serialize_exam(exam, counts))

    @transaction.atomic
    def patch(self, request, pk):
        exam = get_exam(pk, lock=True)
        ensure_editable(exam)
        ser = ExamSettingsSerializer(data=request.data, partial=True)
        ser.is_valid(raise_exception=True)
        data = dict(ser.validated_data)
        base = data.pop("base_revision", None)
        if base is not None and base != exam.draft_revision:
            raise conflict("stale_revision", "The examination was changed in another tab. Reload to continue.",
                           {"draft_revision": exam.draft_revision})
        services.apply_settings(exam, data)
        exam.draft_revision += 1
        exam.save()
        return Response(serialize_exam(exam))

    @transaction.atomic
    def delete(self, request, pk):
        exam = get_exam(pk, lock=True)
        if exam.attempts.exists():
            raise conflict("attempts_exist", "Examinations with attempts cannot be deleted. Close it instead.")
        exam.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class ExamDuplicateView(APIView):
    permission_classes = [IsAdminRole]

    def post(self, request, pk):
        copy = services.duplicate_exam(get_exam(pk), request.user)
        return Response(serialize_exam(copy), status=status.HTTP_201_CREATED)


def serialize_tree(exam: Exam) -> dict:
    nodes = list(exam.nodes.all().order_by("order", "title"))
    items = list(exam.items.select_related("question__preset_version__preset").order_by("order"))
    items_by_node: dict = {}
    for item in items:
        items_by_node.setdefault(item.node_id, []).append(item)

    def node_dict(node: SectionNode) -> dict:
        return {
            "id": str(node.id),
            "kind": node.kind,
            "title": node.title,
            "instructions_md": node.instructions_md,
            "order": node.order,
            "duration_seconds": node.duration_seconds,
            "settings": node.settings or {},
            "items": [
                {"item_id": str(i.id), "pin_position": i.pin_position, "variant_key": i.variant_key,
                 "question": serialize_question(i.question, brief=True)}
                for i in items_by_node.get(node.id, [])
            ],
        }

    sections = []
    for s in nodes:
        if s.parent_id is not None:
            continue
        entry = node_dict(s)
        entry["subsections"] = [node_dict(c) for c in nodes if c.parent_id == s.id]
        sections.append(entry)
    return {"exam_id": str(exam.id), "draft_revision": Exam.objects.get(pk=exam.pk).draft_revision,
            "status": exam.status, "sections": sections}


class ExamTreeView(APIView):
    permission_classes = [IsAdminRole]

    def get(self, request, pk):
        return Response(serialize_tree(get_exam(pk)))


class NodeSerializer(serializers.Serializer):
    kind = serializers.ChoiceField(choices=NodeKind.choices, required=False)
    parent_id = serializers.UUIDField(required=False, allow_null=True)
    title = serializers.CharField(max_length=200, required=False, allow_blank=True)
    instructions_md = serializers.CharField(required=False, allow_blank=True, max_length=50_000)
    duration_seconds = serializers.IntegerField(required=False, allow_null=True, min_value=0, max_value=86_400)
    settings = serializers.JSONField(required=False)


class NodeCreateView(APIView):
    permission_classes = [IsAdminRole]

    def post(self, request, pk):
        exam = get_exam(pk)
        ensure_editable(exam)
        ser = NodeSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        data = ser.validated_data
        parent = None
        if data.get("parent_id"):
            parent = exam.nodes.filter(pk=data["parent_id"]).first()
            if parent is None:
                raise validation_error("Unknown parent section.")
        node = services.add_node(
            exam,
            kind=data.get("kind", NodeKind.SUBSECTION if parent else NodeKind.SECTION),
            title=data.get("title", ""),
            parent=parent,
            instructions_md=data.get("instructions_md", ""),
            duration_seconds=data.get("duration_seconds"),
            settings=data.get("settings") or {},
        )
        return Response(serialize_tree(exam) | {"created_id": str(node.id)}, status=status.HTTP_201_CREATED)


class NodeDetailView(APIView):
    permission_classes = [IsAdminRole]

    def _node(self, exam: Exam, nid) -> SectionNode:
        node = exam.nodes.filter(pk=nid).first()
        if node is None:
            raise not_found("Section not found.")
        return node

    def patch(self, request, pk, nid):
        exam = get_exam(pk)
        ensure_editable(exam)
        node = self._node(exam, nid)
        ser = NodeSerializer(data=request.data, partial=True)
        ser.is_valid(raise_exception=True)
        for field in ("title", "instructions_md", "duration_seconds", "settings"):
            if field in ser.validated_data:
                value = ser.validated_data[field]
                setattr(node, field, services.validate_node_settings(value or {}) if field == "settings" else value)
        node.save()
        services.bump_revision(exam)
        return Response(serialize_tree(exam))

    def delete(self, request, pk, nid):
        exam = get_exam(pk)
        ensure_editable(exam)
        services.delete_node(self._node(exam, nid))
        return Response(serialize_tree(exam))


class LayoutView(APIView):
    permission_classes = [IsAdminRole]

    def post(self, request, pk):
        exam = get_exam(pk)
        ensure_editable(exam)
        layout = request.data.get("sections")
        if not isinstance(layout, list):
            raise validation_error("Expected {\"sections\": [...]}.")
        services.apply_structure(exam, layout)
        return Response(serialize_tree(exam))


class ItemAddView(APIView):
    permission_classes = [IsAdminRole]

    def post(self, request, pk):
        exam = get_exam(pk)
        ensure_editable(exam)
        node = exam.nodes.filter(pk=request.data.get("node_id")).first()
        ids = request.data.get("question_ids")
        if node is None or not isinstance(ids, list) or not ids:
            raise validation_error("Provide node_id and a non-empty question_ids list.")
        services.add_items(exam, node, ids)
        return Response(serialize_tree(exam), status=status.HTTP_201_CREATED)


class ItemDetailView(APIView):
    permission_classes = [IsAdminRole]

    def _item(self, exam: Exam, iid) -> ExamItem:
        item = exam.items.filter(pk=iid).first()
        if item is None:
            raise not_found("Question placement not found.")
        return item

    def patch(self, request, pk, iid):
        exam = get_exam(pk)
        ensure_editable(exam)
        item = self._item(exam, iid)
        if "pin_position" in request.data:
            item.pin_position = bool(request.data["pin_position"])
        if "variant_key" in request.data:
            key = str(request.data["variant_key"] or "").strip()
            if len(key) > 64:
                raise validation_error("variant_key is at most 64 characters.")
            item.variant_key = key
        item.save()
        services.bump_revision(exam)
        return Response(serialize_tree(exam))

    def delete(self, request, pk, iid):
        exam = get_exam(pk)
        ensure_editable(exam)
        self._item(exam, iid).delete()
        services.bump_revision(exam)
        return Response(serialize_tree(exam))


class ItemBulkView(APIView):
    """One action on many placements, all or nothing."""

    permission_classes = [IsAdminRole]

    def post(self, request, pk):
        exam = get_exam(pk)
        ensure_editable(exam)
        result = services.bulk_items(
            exam, item_ids=request.data.get("item_ids"), action=request.data.get("action"),
            node_id=request.data.get("node_id"), variant_key=request.data.get("variant_key"), actor=request.user,
        )
        return Response({**result, "tree": serialize_tree(exam)})


class ItemDuplicateView(APIView):
    permission_classes = [IsAdminRole]

    def post(self, request, pk):
        exam = get_exam(pk)
        ensure_editable(exam)
        created = services.duplicate_items(exam, item_ids=request.data.get("item_ids"), actor=request.user)
        return Response({"created_item_ids": [str(i.id) for i in created], "tree": serialize_tree(exam)}, status=status.HTTP_201_CREATED)


class AccommodationSerializer(serializers.Serializer):
    user_id = serializers.IntegerField(required=False)
    email = serializers.CharField(required=False, max_length=254)
    username = serializers.CharField(required=False, max_length=150)
    extra_seconds = serializers.IntegerField(min_value=1, max_value=services.MAX_ACCOMMODATION_SECONDS)
    note = serializers.CharField(required=False, allow_blank=True, max_length=500)


class AccommodationPatchSerializer(serializers.Serializer):
    extra_seconds = serializers.IntegerField(required=False, min_value=1, max_value=services.MAX_ACCOMMODATION_SECONDS)
    note = serializers.CharField(required=False, allow_blank=True, max_length=500)


class AccommodationListView(APIView):
    permission_classes = [IsAdminRole]

    def get(self, request, pk):
        exam = get_exam(pk)
        rows = exam.accommodations.select_related("user")
        return Response({"results": [services.serialize_accommodation(r) for r in rows]})

    @transaction.atomic
    def post(self, request, pk):
        exam = get_exam(pk, lock=True)
        ser = AccommodationSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        row = services.create_accommodation(exam, dict(ser.validated_data), request.user)
        return Response(services.serialize_accommodation(row), status=status.HTTP_201_CREATED)


class AccommodationDetailView(APIView):
    permission_classes = [IsAdminRole]

    def _row(self, pk, aid) -> Accommodation:
        row = Accommodation.objects.select_related("user").filter(pk=aid, exam_id=pk).first()
        if row is None:
            raise not_found("Accommodation not found.")
        return row

    def patch(self, request, pk, aid):
        ser = AccommodationPatchSerializer(data=request.data, partial=True)
        ser.is_valid(raise_exception=True)
        row = services.update_accommodation(self._row(pk, aid), dict(ser.validated_data), request.user)
        return Response(services.serialize_accommodation(row))

    def delete(self, request, pk, aid):
        services.delete_accommodation(self._row(pk, aid), request.user)
        return Response(status=status.HTTP_204_NO_CONTENT)


class SaveAsTemplateView(APIView):
    permission_classes = [IsAdminRole]

    def post(self, request, pk):
        exam = get_exam(pk)
        row = services.save_as_template(
            exam, name=str(request.data.get("name") or ""), description=str(request.data.get("description") or ""), actor=request.user
        )
        return Response(services.serialize_user_template(row), status=status.HTTP_201_CREATED)


class UserTemplateListView(APIView):
    permission_classes = [IsAdminRole]

    def get(self, request):
        rows = ExamTemplate.objects.select_related("created_by")
        return Response({"templates": [services.serialize_user_template(r) for r in rows]})


class UserTemplateDetailView(APIView):
    permission_classes = [IsAdminRole]

    def delete(self, request, tid):
        services.delete_template(tid, request.user)
        return Response(status=status.HTTP_204_NO_CONTENT)


class ExamQuestionCreateView(APIView):
    """Create a new bank question and place it in a node in one step (builder 'Add question')."""

    permission_classes = [IsAdminRole]

    @transaction.atomic
    def post(self, request, pk):
        exam = get_exam(pk)
        ensure_editable(exam)
        node = exam.nodes.filter(pk=request.data.get("node_id")).first()
        if node is None:
            raise validation_error("Unknown section.")
        ser = QuestionInputSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        if "type" not in ser.validated_data:
            raise validation_error("type is required.")
        question = apply_question_input(Question(created_by=request.user), ser.validated_data)
        question.save()
        services.add_items(exam, node, [question.id])
        return Response(
            {"question": serialize_question(question), "tree": serialize_tree(exam)}, status=status.HTTP_201_CREATED
        )


class SummaryView(APIView):
    permission_classes = [IsAdminRole]

    def get(self, request, pk):
        return Response(services.paper_report(get_exam(pk)))


class PublishView(APIView):
    permission_classes = [IsAdminRole]

    def post(self, request, pk):
        get_exam(pk)
        version = services.publish(pk, request.user)
        return Response({"exam": serialize_exam(get_exam(pk)), "version": version.version})


class UnpublishView(APIView):
    permission_classes = [IsAdminRole]

    def post(self, request, pk):
        get_exam(pk)
        services.unpublish(pk, request.user)
        return Response({"exam": serialize_exam(get_exam(pk))})


class PreviewView(APIView):
    """The exact student console payload, built from the *draft* and never persisted.

    The admin console renders it in preview mode: nothing is saved, the timer
    is local only and answers are never revealed.
    """

    permission_classes = [IsAdminRole]

    def get(self, request, pk):
        exam = get_exam(pk)
        snapshot = build_snapshot(exam, strict=False)
        view = student_view(snapshot)
        paper = build_paper(view, default_ordering(snapshot))
        now = timezone.now()
        duration = snapshot["timing"]["duration_seconds"]
        return Response(
            {
                "preview": True,
                "server_now": now.isoformat(),
                "attempt": {
                    "id": "preview", "status": "in_progress", "started_at": now.isoformat(),
                    "deadline_at": (now + timedelta(seconds=duration)).isoformat() if duration else None,
                    "submitted_at": None, "submit_reason": "", "receipt_code": "", "violation_count": 0,
                },
                "exam": {
                    "id": str(exam.id), "title": exam.title, "instructions_md": exam.instructions_md,
                    "policies": snapshot["policies"], "timing": snapshot["timing"],
                },
                "paper": paper,
                "responses": {},
                "nav": {
                    "current_question": paper["sequence"][0] if paper["sequence"] else None,
                    "furthest_index": 0,
                    "finished_sections": [],
                    "accessible_question_keys": paper["sequence"],
                },
            }
        )


class VersionListView(APIView):
    permission_classes = [IsAdminRole]

    def get(self, request, pk):
        exam = get_exam(pk)
        rows = [
            {"id": str(v.id), "version": v.version, "published_at": _iso(v.published_at),
             "content_hash": v.content_hash, "question_count": v.snapshot.get("totals", {}).get("question_count"),
             "max_score": v.snapshot.get("totals", {}).get("max_score"),
             "attempts": v.attempts.count(), "is_current": exam.published_version_id == v.id}
            for v in exam.versions.order_by("-version")
        ]
        return Response({"results": rows})


class AuditView(APIView):
    permission_classes = [IsAdminRole]

    def get(self, request, pk):
        exam = get_exam(pk)
        rows = AuditLog.objects.filter(
            Q(target_type="exam", target_id=str(exam.id)) | Q(payload__exam_id=str(exam.id))
        ).select_related("actor")[:500]
        return Response(
            {"results": [
                {"id": r.id, "action": r.action, "target_type": r.target_type, "target_id": r.target_id,
                 "actor": r.actor.username if r.actor else None, "payload": r.payload, "created_at": _iso(r.created_at)}
                for r in rows
            ]}
        )
