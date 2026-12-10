"""
Administrator API for ZIP import/export (mounted at ``/api/admin/imports/``).

Every view is admin-only. Business logic lives in ``staging.py`` (jobs),
``commit.py`` (merge/commit), ``export.py``, ``sample.py`` and ``prompt.py``;
the views only translate HTTP.
"""

from __future__ import annotations

from django.conf import settings
from django.http import HttpResponse
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.common.errors import not_found, validation_error
from apps.common.models import audit
from apps.common.permissions import IsAdminRole
from apps.exams.models import Exam

from . import commit, export, prompt, sample, staging
from .models import ImportJob, ImportStatus
from .schemas import FORMAT_VERSION, SUPPORTED_VERSIONS, json_schemas

MAX_TITLE = 200
MAX_NOTES = 4000


class AdminView(APIView):
    permission_classes = [IsAdminRole]


def _spec_path():
    for base in (settings.BASE_DIR.parent / "docs", settings.BASE_DIR / "docs"):
        candidate = base / "ZIP-FORMAT.md"
        if candidate.is_file():
            return candidate
    return None


class SchemasView(AdminView):
    """GET schemas -> {"exam": {...JSON Schema}, "presets": ..., "section": ..., "commit-request": ...}"""

    def get(self, request):
        return Response({"format_version": FORMAT_VERSION, "supported_versions": list(SUPPORTED_VERSIONS), "schemas": json_schemas()})


class SpecView(AdminView):
    """GET spec -> the ZIP format specification (docs/ZIP-FORMAT.md) as text/markdown."""

    def get(self, request):
        path = _spec_path()
        if path is None:
            raise not_found("The specification file is not installed.")
        return HttpResponse(path.read_text(encoding="utf-8"), content_type="text/markdown; charset=utf-8")


class PromptView(AdminView):
    """GET prompt -> Markdown prompt for an external LLM.

    Query: ``mode`` (complete_paper | selected_sections | solve_supplied), ``sections`` (text, selected_sections),
    ``verify_solutions`` (0|1), ``preserve_diagrams`` (default 1), ``report_issues`` (default 1), ``exam_title``, ``notes``.
    """

    def get(self, request):
        params = request.query_params

        def flag(name: str, default: bool) -> bool:
            raw = params.get(name)
            return default if raw is None else raw.lower() in ("1", "true", "yes")

        title = params.get("exam_title", "")
        notes = params.get("notes", "")
        sections = params.get("sections", "")
        mode = params.get("mode", "complete_paper")
        if mode not in prompt.PROMPT_MODES:
            raise validation_error(f"mode must be one of {', '.join(prompt.PROMPT_MODES)}.")
        if len(title) > MAX_TITLE or len(notes) > MAX_NOTES or len(sections) > MAX_NOTES:
            raise validation_error(f"exam_title is limited to {MAX_TITLE} and notes/sections to {MAX_NOTES} characters.")
        if mode == "selected_sections" and not sections.strip():
            raise validation_error("List the sections to convert in 'sections' for the selected_sections mode.")
        text = prompt.build_prompt(
            mode=mode,
            sections=sections,
            verify_solutions=flag("verify_solutions", False),
            preserve_diagrams=flag("preserve_diagrams", True),
            report_issues=flag("report_issues", True),
            exam_title=title,
            notes=notes,
        )
        return HttpResponse(text, content_type="text/markdown; charset=utf-8")


class SampleView(AdminView):
    """GET sample.zip -> a generated, valid sample archive."""

    def get(self, request):
        response = HttpResponse(sample.build_sample_zip(), content_type="application/zip")
        response["Content-Disposition"] = 'attachment; filename="paperline-sample-exam.zip"'
        return response


class UploadView(AdminView):
    """POST upload (multipart, field ``file``) -> 201 with the job, its report and workspace tree."""

    def post(self, request):
        uploaded = request.FILES.get("file")
        if uploaded is None:
            raise validation_error('Upload the archive as multipart form data in the field "file".')
        job = staging.create_job(uploaded, request.user)
        return Response(staging.serialize_job(job, detail=True), status=status.HTTP_201_CREATED)


def _get_job(pk) -> ImportJob:
    job = ImportJob.objects.select_related("created_by").filter(pk=pk).first()
    if job is None:
        raise not_found("Import not found.")
    return job


class JobListView(AdminView):
    """GET jobs[?status=valid|invalid|committed|discarded|expired] (discarded and expired jobs hidden unless asked for)."""

    def get(self, request):
        qs = ImportJob.objects.select_related("created_by")
        wanted = request.query_params.get("status")
        qs = qs.filter(status=wanted) if wanted else qs.exclude(status__in=[ImportStatus.DISCARDED, ImportStatus.EXPIRED])
        return Response({"results": [staging.serialize_job(j) for j in qs[:100]]})


class JobDetailView(AdminView):
    """GET jobs/<id> -> report, workspace tree and conflicts. DELETE jobs/<id> -> discard."""

    def get(self, request, pk):
        return Response(staging.serialize_job(_get_job(pk), detail=True))

    def delete(self, request, pk):
        _get_job(pk)
        staging.discard_job(pk, request.user)
        return Response(status=status.HTTP_204_NO_CONTENT)


class CommitView(AdminView):
    """POST jobs/<id>/commit -> create/merge everything atomically (see docs/api/imports.md)."""

    def post(self, request, pk):
        result = commit.commit_job(pk, request.data, request.user)
        code = status.HTTP_201_CREATED if result["created_exam"] else status.HTTP_200_OK
        return Response(result, status=code)


class ExportView(AdminView):
    """GET export/<exam_id> -> the examination as a ZIP."""

    def get(self, request, exam_id):
        exam = Exam.objects.filter(pk=exam_id).first()
        if exam is None:
            raise not_found("Examination not found.")
        data = export.export_exam(exam)
        audit(request.user, "import.export", "exam", exam.id, bytes=len(data))
        response = HttpResponse(data, content_type="application/zip")
        response["Content-Disposition"] = f'attachment; filename="{export.export_filename(exam)}"'
        return response
