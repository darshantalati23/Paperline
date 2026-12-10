"""
Administrator API for the question bank, passage groups and image uploads,
plus the permission-checked asset delivery endpoint used by everyone.

    GET    /api/admin/questions            search, filter and sort (see docs/api/authoring.md)
    POST   /api/admin/questions            create
    GET    /api/admin/questions/<id>
    PATCH  /api/admin/questions/<id>       autosave-friendly update (base_revision)
    DELETE /api/admin/questions/<id>       only when not placed in any exam
    POST   /api/admin/questions/<id>/duplicate
    POST   /api/admin/questions/<id>/verify  {status, note}
    POST   /api/admin/questions/bulk       {question_ids, action, value, atomic}
    POST   /api/admin/questions/validate   validate an unsaved question (issues, bounds, truth table)
    GET    /api/admin/topics
    GET/POST /api/admin/groups, GET/PATCH/DELETE /api/admin/groups/<id>
    POST   /api/admin/assets               multipart image upload
    GET    /api/assets/<id>                private image delivery (role-aware)
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from django.db import transaction
from django.db.models import Exists, OuterRef, Q
from django.http import FileResponse
from rest_framework import serializers, status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.attempts.models import Attempt
from apps.common.errors import ApiError, conflict, not_found, validation_error
from apps.common.models import audit
from apps.common.permissions import IsAdminRole
from apps.exams.models import ExamItem
from apps.grading import api as grading
from apps.grading.models import GradingPresetVersion

from .assets import serialize_asset, store_image
from . import bulk, verification
from .models import Asset, Difficulty, PassageGroup, Question, QuestionSource, QuestionType, Verification
from .services import grading_overview, question_issues, serialize_question


def resolve_preset_ref(ref: str | None) -> GradingPresetVersion | None:
    """Parse ``key@version`` (or ``key`` for the latest version)."""
    if not ref:
        return None
    key, _, version = str(ref).partition("@")
    qs = GradingPresetVersion.objects.select_related("preset").filter(preset__key=key)
    pv = qs.filter(version=int(version)).first() if version.isdigit() else qs.order_by("-version").first()
    if pv is None:
        raise validation_error(f"Unknown grading preset '{ref}'.", {"preset": ref})
    return pv


class QuestionInputSerializer(serializers.Serializer):
    """Fields an admin may write. Content shapes are validated by grading.api
    and reported as issues rather than rejected, so drafts can be autosaved."""

    type = serializers.ChoiceField(choices=QuestionType.choices, required=False)
    external_id = serializers.RegexField(r"^[A-Za-z0-9_.:-]{0,100}$", required=False, allow_blank=True)
    title = serializers.CharField(max_length=200, required=False, allow_blank=True)
    content_md = serializers.CharField(required=False, allow_blank=True, max_length=50_000)
    definition = serializers.JSONField(required=False)
    answer_key = serializers.JSONField(required=False)
    solution_md = serializers.CharField(required=False, allow_blank=True, max_length=50_000)
    preset = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    params_override = serializers.JSONField(required=False, allow_null=True)
    difficulty = serializers.ChoiceField(choices=Difficulty.choices, required=False, allow_blank=True)
    topics = serializers.ListField(
        child=serializers.CharField(max_length=60), required=False, max_length=20
    )
    estimated_time_seconds = serializers.IntegerField(required=False, allow_null=True, min_value=0, max_value=36_000)
    shuffle_options = serializers.BooleanField(required=False)
    group_id = serializers.UUIDField(required=False, allow_null=True)
    is_archived = serializers.BooleanField(required=False)
    base_revision = serializers.IntegerField(required=False)

    def validate_definition(self, value):
        if not isinstance(value, dict):
            raise serializers.ValidationError("Must be an object.")
        return value

    def validate_answer_key(self, value):
        if not isinstance(value, dict):
            raise serializers.ValidationError("Must be an object.")
        return value

    def validate_params_override(self, value):
        if value is not None and not isinstance(value, dict):
            raise serializers.ValidationError("Must be an object or null.")
        return value or None


def apply_question_input(question: Question, data: dict) -> Question:
    """Copy validated input onto a question instance (without saving)."""
    simple = [
        "type", "external_id", "title", "content_md", "definition", "answer_key", "solution_md",
        "params_override", "difficulty", "estimated_time_seconds", "shuffle_options", "is_archived",
    ]
    for field in simple:
        if field in data:
            setattr(question, field, data[field])
    if "topics" in data:
        # Normalise tags: trimmed, de-duplicated, original order kept.
        seen: dict[str, None] = {}
        for t in data["topics"]:
            t = t.strip()
            if t:
                seen.setdefault(t, None)
        question.topics = list(seen)
    if "preset" in data:
        question.preset_version = resolve_preset_ref(data["preset"])
    if "group_id" in data:
        gid = data["group_id"]
        if gid and not PassageGroup.objects.filter(pk=gid).exists():
            raise validation_error("Unknown passage group.")
        question.group_id = gid
    if question.external_id:
        clash = Question.objects.filter(external_id=question.external_id).exclude(pk=question.pk)
        if clash.exists():
            raise ApiError("duplicate_external_id", f"Another question already uses ID '{question.external_id}'.")
    return question


SORTS = {
    "updated": "updated_at",
    "created": "created_at",
    "title": "title",
    "type": "type",
    "difficulty": "difficulty",
    "verification": "verification_status",
    "external_id": "external_id",
}


def _parse_dt(value: str, name: str):
    from django.utils.dateparse import parse_date, parse_datetime

    parsed = parse_datetime(value)
    if parsed is None:
        d = parse_date(value)
        if d is None:
            raise validation_error(f"'{name}' must be an ISO 8601 date or datetime.")
        parsed = datetime.combine(d, datetime.min.time(), tzinfo=UTC)
    elif parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed


def _flag(params, key: str) -> bool | None:
    raw = params.get(key)
    if raw is None or raw == "":
        return None
    return str(raw).lower() in ("1", "true", "yes")


def filter_questions(qs, params):
    """Apply the bank's search filters (shared by the list view and tests)."""
    if params.get("archived") == "only":
        qs = qs.filter(is_archived=True)
    elif params.get("archived") != "1":
        qs = qs.filter(is_archived=False)
    if term := params.get("q", "").strip():
        qs = qs.filter(Q(title__icontains=term) | Q(content_md__icontains=term) | Q(external_id__icontains=term))
    if qtype := params.get("type"):
        qs = qs.filter(type=qtype)
    if diff := params.get("difficulty"):
        qs = qs.filter(difficulty=diff)
    if topic := params.get("topic"):
        qs = qs.filter(topics__contains=[topic])
    if preset := params.get("preset"):
        qs = qs.filter(preset_version__preset__key=preset)
    if exclude_exam := params.get("exclude_exam"):
        qs = qs.exclude(placements__exam_id=exclude_exam)
    if status_ := params.get("verification"):
        wanted = [v for v in status_.split(",") if v]
        bad = [v for v in wanted if v not in Verification.values]
        if bad:
            raise validation_error(f"Unknown verification status '{bad[0]}'.")
        qs = qs.filter(verification_status__in=wanted)
    if source := params.get("source"):
        wanted = [v for v in source.split(",") if v]
        bad = [v for v in wanted if v not in QuestionSource.values]
        if bad:
            raise validation_error(f"Unknown source '{bad[0]}'.")
        qs = qs.filter(source__in=wanted)
    if (flag := _flag(params, "has_image")) is not None:
        qs = qs.filter(has_image=flag)
    if (flag := _flag(params, "has_solution")) is not None:
        qs = qs.exclude(solution_md="") if flag else qs.filter(solution_md="")
    if (flag := _flag(params, "in_exam")) is not None:
        placed = ExamItem.objects.filter(question_id=OuterRef("pk"))
        qs = qs.annotate(_placed=Exists(placed)).filter(_placed=flag)
    if group := params.get("group"):
        if group == "none":
            qs = qs.filter(group__isnull=True)
        else:
            try:
                qs = qs.filter(group_id=uuid.UUID(group))
            except ValueError:
                raise validation_error("'group' must be a passage group id or 'none'.")
    if prefix := params.get("external_prefix", "").strip():
        qs = qs.filter(external_id__istartswith=prefix)
    if after := params.get("updated_after"):
        qs = qs.filter(updated_at__gte=_parse_dt(after, "updated_after"))
    if before := params.get("updated_before"):
        qs = qs.filter(updated_at__lt=_parse_dt(before, "updated_before"))
    if (flag := _flag(params, "duplicates")) is not None:
        qs = qs.filter(has_duplicates=flag)
    return qs


class QuestionListView(APIView):
    permission_classes = [IsAdminRole]

    def get(self, request):
        params = request.query_params
        others = Question.objects.filter(content_fingerprint=OuterRef("content_fingerprint")).exclude(pk=OuterRef("pk"))
        qs = Question.objects.select_related("preset_version__preset", "verified_by").annotate(
            has_duplicates=Exists(others.exclude(content_fingerprint=""))
        )
        qs = filter_questions(qs, params)
        sort = params.get("sort", "-updated")
        field = SORTS.get(sort.lstrip("-"))
        if field is None:
            raise validation_error(f"Unknown sort '{sort}'.", {"allowed": sorted(SORTS)})
        qs = qs.order_by(("-" if sort.startswith("-") else "") + field, "-updated_at", "id")
        total = qs.count()
        try:
            limit = max(1, min(int(params.get("limit", 50)), 200))
            offset = max(0, int(params.get("offset", 0)))
        except ValueError:
            raise validation_error("limit/offset must be integers.")
        rows = [serialize_question(q, brief=True) for q in qs[offset : offset + limit]]
        return Response({"count": total, "results": rows})

    @transaction.atomic
    def post(self, request):
        ser = QuestionInputSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        if "type" not in ser.validated_data:
            raise validation_error("type is required.")
        question = apply_question_input(Question(created_by=request.user), ser.validated_data)
        question.save()
        return Response(serialize_question(question), status=status.HTTP_201_CREATED)


def get_question(pk) -> Question:
    try:
        return Question.objects.select_related("preset_version__preset", "group", "verified_by").get(pk=pk)
    except (Question.DoesNotExist, ValueError):
        raise not_found("Question not found.")


class QuestionDetailView(APIView):
    permission_classes = [IsAdminRole]

    def get(self, request, pk):
        return Response(serialize_question(get_question(pk)))

    @transaction.atomic
    def patch(self, request, pk):
        question = Question.objects.select_for_update().filter(pk=pk).first()
        if question is None:
            raise not_found("Question not found.")
        ser = QuestionInputSerializer(data=request.data, partial=True)
        ser.is_valid(raise_exception=True)
        base = ser.validated_data.get("base_revision")
        if base is not None and base != question.revision:
            raise conflict(
                "stale_revision",
                "This question was changed elsewhere. Reload to see the latest version.",
                {"revision": question.revision},
            )
        apply_question_input(question, ser.validated_data)
        question.revision += 1
        question.save()
        if question.verification_was_reset:
            verification.record_reset(question, request.user)
        return Response(serialize_question(get_question(pk)))

    @transaction.atomic
    def delete(self, request, pk):
        question = get_question(pk)
        if question.placements.exists():
            raise conflict("question_in_use", "Remove the question from every examination draft first, or archive it.")
        question.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class QuestionVerifyView(APIView):
    """POST questions/<id>/verify {status, note} -> the updated question."""

    permission_classes = [IsAdminRole]

    @transaction.atomic
    def post(self, request, pk):
        question = Question.objects.select_for_update(of=("self",)).select_related("preset_version__preset", "group").filter(pk=pk).first()
        if question is None:
            raise not_found("Question not found.")
        data = request.data if isinstance(request.data, dict) else {}
        status_ = data.get("status")
        note = data.get("note", "")
        if status_ not in Verification.values:
            raise validation_error("status must be unverified, verified or needs_review.")
        if not isinstance(note, str) or len(note) > 2000:
            raise validation_error("note must be text of at most 2000 characters.")
        before = question.verification_status
        verification.set_verification(question, status_, note.strip(), request.user)
        audit(request.user, "question.verify", "question", question.id, status=status_, previous=before, note=note.strip()[:200])
        return Response(serialize_question(get_question(pk)))


class QuestionBulkView(APIView):
    """POST questions/bulk {question_ids, action, value, atomic=true} -> per-item results."""

    permission_classes = [IsAdminRole]

    def post(self, request):
        data = request.data if isinstance(request.data, dict) else {}
        atomic = data.get("atomic", True)
        if not isinstance(atomic, bool):
            raise validation_error("'atomic' must be true or false.")
        result = bulk.run_bulk(data.get("question_ids"), data.get("action"), data.get("value"), request.user, atomic=atomic)
        return Response(result, status=status.HTTP_200_OK)


class QuestionDuplicateView(APIView):
    permission_classes = [IsAdminRole]

    @transaction.atomic
    def post(self, request, pk):
        src = get_question(pk)
        copy = duplicate_question(src, request.user)
        return Response(serialize_question(copy), status=status.HTTP_201_CREATED)


def duplicate_question(src: Question, actor, *, title_suffix: str = " (copy)") -> Question:
    """Create an independent copy of a question (no external id, revision 1).

    The copy keeps the original's provenance: copies of imported/AI content stay
    unverified, copies of hand-written questions are attested by their author.
    """
    from .models import QuestionSource, Verification

    imported = src.source != QuestionSource.MANUAL
    return Question.objects.create(
        source=src.source,
        verification_status=Verification.UNVERIFIED if imported else Verification.VERIFIED,
        type=src.type,
        title=(src.title + title_suffix).strip() if src.title else "",
        content_md=src.content_md,
        definition=src.definition,
        answer_key=src.answer_key,
        solution_md=src.solution_md,
        preset_version=src.preset_version,
        params_override=src.params_override,
        difficulty=src.difficulty,
        topics=list(src.topics or []),
        estimated_time_seconds=src.estimated_time_seconds,
        shuffle_options=src.shuffle_options,
        group=src.group,
        created_by=actor,
    )


class QuestionValidateView(APIView):
    """Validate an unsaved question; returns issues, bounds, summary and an MSQ truth table."""

    permission_classes = [IsAdminRole]

    def post(self, request):
        ser = QuestionInputSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        question = Question(type=ser.validated_data.get("type", "mcq"))
        # Avoid uniqueness checks against the bank for this dry run.
        data = dict(ser.validated_data)
        data.pop("external_id", None)
        apply_question_input(question, data)
        issues = question_issues(question)
        payload = {"issues": [i.to_dict() for i in issues], "grading": None, "truth_table": None}
        if not any(i.level == "error" for i in issues):
            payload["grading"] = grading_overview(question)
            if question.type == "msq" and question.preset_version:
                params = grading.resolve_params(question.preset_version.params, question.params_override)
                payload["truth_table"] = grading.truth_table(
                    question.type, question.definition, question.answer_key, question.preset_version.strategy, params
                )
        return Response(payload)


class TopicListView(APIView):
    permission_classes = [IsAdminRole]

    def get(self, request):
        topics: set[str] = set()
        for row in Question.objects.exclude(topics=[]).values_list("topics", flat=True):
            topics.update(t for t in row if isinstance(t, str))
        return Response({"topics": sorted(topics, key=str.lower)})


# --- Passage groups -----------------------------------------------------------


class GroupInputSerializer(serializers.Serializer):
    title = serializers.CharField(max_length=200, required=False, allow_blank=True)
    content_md = serializers.CharField(required=False, allow_blank=True, max_length=100_000)
    external_id = serializers.CharField(max_length=100, required=False, allow_blank=True)


def serialize_group(group: PassageGroup) -> dict:
    return {
        "id": str(group.id),
        "external_id": group.external_id,
        "title": group.title,
        "content_md": group.content_md,
        "question_ids": [str(q) for q in group.questions.values_list("id", flat=True)],
        "updated_at": group.updated_at.isoformat(),
    }


class GroupListView(APIView):
    permission_classes = [IsAdminRole]

    def get(self, request):
        return Response({"results": [serialize_group(g) for g in PassageGroup.objects.order_by("-updated_at")[:200]]})

    def post(self, request):
        ser = GroupInputSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        group = PassageGroup.objects.create(created_by=request.user, **ser.validated_data)
        return Response(serialize_group(group), status=status.HTTP_201_CREATED)


class GroupDetailView(APIView):
    permission_classes = [IsAdminRole]

    def _get(self, pk) -> PassageGroup:
        group = PassageGroup.objects.filter(pk=pk).first()
        if group is None:
            raise not_found("Passage group not found.")
        return group

    def get(self, request, pk):
        return Response(serialize_group(self._get(pk)))

    def patch(self, request, pk):
        group = self._get(pk)
        ser = GroupInputSerializer(data=request.data, partial=True)
        ser.is_valid(raise_exception=True)
        for key, value in ser.validated_data.items():
            setattr(group, key, value)
        group.save()
        return Response(serialize_group(group))

    def delete(self, request, pk):
        group = self._get(pk)
        group.delete()  # member questions keep existing (group set to NULL)
        return Response(status=status.HTTP_204_NO_CONTENT)


# --- Assets ---------------------------------------------------------------------


class AssetUploadView(APIView):
    permission_classes = [IsAdminRole]

    def post(self, request):
        upload = request.FILES.get("file")
        if upload is None:
            raise validation_error("Attach an image as the 'file' field.")
        data = upload.read()
        asset = store_image(data, upload.name, request.user)
        return Response(serialize_asset(asset), status=status.HTTP_201_CREATED)


def student_may_view_asset(user, asset_id: str) -> bool:
    """A student may view an asset only through a published version they attempted.

    * ``content`` assets: question/option/passage images of that version.
    * ``solution`` assets: only once the examination's solutions are released.
    """
    attempts = Attempt.objects.filter(user=user, exam_version__snapshot__asset_index__has_key=asset_id).select_related(
        "exam", "exam_version"
    )
    for attempt in attempts:
        role = attempt.exam_version.snapshot.get("asset_index", {}).get(asset_id)
        if role == "content":
            return True
        if role == "solution" and attempt.exam.solutions_released_at and attempt.status == "submitted":
            return True
    return False


class AssetFileView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        asset = Asset.objects.filter(pk=pk).first()
        if asset is None:
            raise not_found("Image not found.")
        user = request.user
        if not user.is_admin_role and not student_may_view_asset(user, str(asset.id)):
            # Same response as a missing file: do not reveal that the asset exists.
            raise not_found("Image not found.")
        response = FileResponse(asset.file.open("rb"), content_type=asset.content_type)
        response["Cache-Control"] = "private, max-age=3600"
        response["X-Content-Type-Options"] = "nosniff"
        response["Content-Disposition"] = "inline"
        return response
