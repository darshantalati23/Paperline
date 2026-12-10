"""
Results API.

Student (/api/student/):
    GET  results                      my attempts and their release state
    GET  attempts/<id>/result         released scores and analytics (flag-filtered)
    GET  attempts/<id>/review         question-wise review (flag-filtered)
    GET/POST attempts/<id>/appeals    my issue reports for this attempt

Administrator (/api/admin/):
    GET/POST exams/<id>/release       release policy (V1 {scores, solutions} still accepted)
    GET  exams/<id>/results           table, summary, distribution, grading_issues
    GET  exams/<id>/results.csv       CSV download
    GET  attempts/<id>/result         per-attempt analytics with per-question detail
    GET  attempts/<id>/grade-history  immutable revisions of one attempt
    GET  exams/<id>/grading-issues    attempts in grading error / pending
    POST exams/<id>/regrade-errors    retry them (also attempts/<id>/retry-grading)
    GET  exams/<id>/grade-runs        run history and effective adjustments
    POST exams/<id>/regrade/preview   compute, never write
    POST exams/<id>/regrade/apply     atomic apply (needs preview_token)
    GET  exams/<id>/appeals, PATCH appeals/<id>
"""

from __future__ import annotations

import csv

from django.http import HttpResponse
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.attempts.models import Attempt, AttemptStatus
from apps.common.errors import conflict, not_found
from apps.common.permissions import IsAdminRole, IsStudentRole
from apps.exams.models import Exam

from . import analytics, appeals, regrade, release, services, student_api
from .models import AttemptGradeRevision, GradeRun, QuestionResultRevision


class MyResultsView(APIView):
    permission_classes = [IsStudentRole]

    def get(self, request):
        return Response(student_api.my_results(request.user))


class StudentResultView(APIView):
    permission_classes = [IsStudentRole]

    def get(self, request, pk):
        return Response(student_api.attempt_result(request.user, pk))


class StudentReviewView(APIView):
    permission_classes = [IsStudentRole]

    def get(self, request, pk):
        return Response(student_api.attempt_review(request.user, pk))


# --- Administrator ---------------------------------------------------------------------------------


class ReleaseSerializer(serializers.Serializer):
    scores = serializers.BooleanField(required=False)
    solutions = serializers.BooleanField(required=False)
    flags = serializers.DictField(child=serializers.BooleanField(), required=False)
    mode = serializers.ChoiceField(choices=["manual", "after_close", "scheduled"], required=False)
    release_at = serializers.DateTimeField(required=False, allow_null=True)


class ReleaseView(APIView):
    permission_classes = [IsAdminRole]

    def get(self, request, pk):
        exam = Exam.objects.select_related("published_version").filter(pk=pk).first()
        if exam is None:
            raise not_found("Examination not found.")
        release.evaluate_release(exam)
        return Response(release.release_state(exam))

    def post(self, request, pk):
        s = ReleaseSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        return Response(
            release.set_release(
                pk,
                request.user,
                scores=d.get("scores"),
                solutions=d.get("solutions"),
                flags=d.get("flags"),
                mode=d.get("mode"),
                release_at=d.get("release_at"),
                clear_release_at=("release_at" in d and d["release_at"] is None),
            )
        )


def _published_exam(pk) -> Exam:
    exam = Exam.objects.select_related("published_version").filter(pk=pk).first()
    if exam is None or exam.published_version is None:
        raise not_found("Examination not found.")
    return exam


class ExamResultsView(APIView):
    permission_classes = [IsAdminRole]

    def get(self, request, pk):
        exam = _published_exam(pk)
        services.heal_stale(exam)
        return Response(analytics.exam_results(exam))


class ExamResultsCsvView(APIView):
    permission_classes = [IsAdminRole]

    def get(self, request, pk):
        exam = _published_exam(pk)
        response = HttpResponse(content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = f'attachment; filename="results-{exam.pk}.csv"'
        csv.writer(response).writerows(analytics.csv_rows(exam))
        return response


class AdminAttemptResultView(APIView):
    permission_classes = [IsAdminRole]

    def get(self, request, pk):
        attempt = Attempt.objects.select_related("exam_version", "user", "exam").filter(pk=pk).first()
        if attempt is None:
            raise not_found("Attempt not found.")
        if attempt.status != AttemptStatus.SUBMITTED:
            raise conflict("not_submitted", "This attempt has not been submitted yet.")
        results = analytics.load_results(attempt)
        if attempt.graded_at is None:  # grading error / pending: no total to summarise
            return Response(
                {
                    "attempt": {"id": str(attempt.pk), "exam_id": str(attempt.exam_id)},
                    "student": {"id": attempt.user_id, "username": attempt.user.username, "display_name": attempt.user.public_name},
                    "grading_status": services.grading_status(attempt),
                    "grading_errors": getattr(getattr(attempt, "grading_record", None), "errors", []),
                    "questions": analytics.question_details(attempt, results),
                }
            )
        payload = analytics.attempt_summary(attempt, results)
        payload["student"] = {"id": attempt.user_id, "username": attempt.user.username, "display_name": attempt.user.public_name}
        payload["violation_count"] = attempt.violation_count
        payload["questions"] = analytics.question_details(attempt, results)
        payload["grading_status"] = services.grading_status(attempt)
        payload["grading_errors"] = getattr(getattr(attempt, "grading_record", None), "errors", [])
        return Response(payload)


# --- Grading problems, retry, regrade, history ---------------------------------------------------------------


def _exam(pk) -> Exam:
    exam = Exam.objects.select_related("published_version").filter(pk=pk).first()
    if exam is None:
        raise not_found("Examination not found.")
    return exam


class GradingIssuesView(APIView):
    permission_classes = [IsAdminRole]

    def get(self, request, pk):
        return Response(services.grading_issues(_exam(pk)))


class RetryGradingSerializer(serializers.Serializer):
    reason = serializers.CharField(required=False, allow_blank=True, max_length=500)


class RegradeErrorsView(APIView):
    permission_classes = [IsAdminRole]

    def post(self, request, pk):
        s = RetryGradingSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        return Response(services.retry_errors(_exam(pk), request.user, reason=s.validated_data.get("reason", "")))


class RetryAttemptGradingView(APIView):
    permission_classes = [IsAdminRole]

    def post(self, request, pk):
        attempt = Attempt.objects.select_related("exam").filter(pk=pk, status=AttemptStatus.SUBMITTED).first()
        if attempt is None:
            raise not_found("Submitted attempt not found.")
        s = RetryGradingSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        return Response(services.retry_errors(attempt.exam, request.user, attempt=attempt, reason=s.validated_data.get("reason", "")))


class RegradeSerializer(serializers.Serializer):
    adjustments = serializers.ListField(child=serializers.DictField())
    reason = serializers.CharField(required=False, allow_blank=True, max_length=1000)
    preview_token = serializers.CharField(required=False, allow_blank=True)


class RegradePreviewView(APIView):
    permission_classes = [IsAdminRole]

    def post(self, request, pk):
        s = RegradeSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        return Response(regrade.preview(_exam(pk), s.validated_data["adjustments"]))


class RegradeApplyView(APIView):
    permission_classes = [IsAdminRole]

    def post(self, request, pk):
        s = RegradeSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        return Response(
            regrade.apply(_exam(pk), request.user, d["adjustments"], d.get("reason", ""), d.get("preview_token", ""))
        )


class GradeRunsView(APIView):
    permission_classes = [IsAdminRole]

    def get(self, request, pk):
        exam = _exam(pk)
        runs = GradeRun.objects.filter(exam=exam).select_related("actor").prefetch_related("adjustments").order_by("number")
        items = []
        for r in runs:
            items.append(
                {
                    **services.run_payload(r),
                    "adjustments": [{"question_key": a.question_key, "kind": a.kind, **a.payload} for a in r.adjustments.all()],
                    "summary": r.parameters.get("summary"),
                    "attempts": r.parameters.get("attempts"),
                }
            )
        return Response({**regrade.current_state(exam), "runs": items})


class AttemptGradeHistoryView(APIView):
    permission_classes = [IsAdminRole]

    def get(self, request, pk):
        attempt = Attempt.objects.filter(pk=pk).first()
        if attempt is None:
            raise not_found("Attempt not found.")
        revisions = []
        for rev in AttemptGradeRevision.objects.filter(attempt=attempt).select_related("run").order_by("run__number"):
            rows = QuestionResultRevision.objects.filter(attempt=attempt, run=rev.run).order_by("position")
            revisions.append(
                {
                    "run": rev.run.number,
                    "kind": rev.run.kind,
                    "reason": rev.run.reason,
                    "created_at": rev.created_at.isoformat(),
                    "status": rev.status,
                    "total": rev.total_score_exact,
                    "max": rev.max_score_exact,
                    "questions": [
                        {
                            "question_key": q.question_key, "status": q.status, "counted": q.counted,
                            "score": q.score_exact, "max": q.details.get("max_exact"), "classification": q.classification,
                        }
                        for q in rows
                    ],
                }
            )
        return Response({"attempt_id": str(attempt.pk), "current_run": services.grade_revision(attempt), "revisions": revisions})


# --- Appeals ----------------------------------------------------------------------------------------------------


class AppealCreateSerializer(serializers.Serializer):
    question_key = serializers.CharField(max_length=64)
    category = serializers.CharField(max_length=16)
    message = serializers.CharField(max_length=2000, trim_whitespace=True)


class StudentAppealsView(APIView):
    permission_classes = [IsStudentRole]

    def get(self, request, pk):
        return Response(appeals.list_for_attempt(request.user, pk))

    def post(self, request, pk):
        s = AppealCreateSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        return Response(
            appeals.create_appeal(request.user, pk, question_key=d["question_key"], category=d["category"], message=d["message"]),
            status=201,
        )


class AdminAppealsView(APIView):
    permission_classes = [IsAdminRole]

    def get(self, request, pk):
        return Response(appeals.list_for_exam(_exam(pk), request.query_params.get("status")))


class AppealUpdateSerializer(serializers.Serializer):
    status = serializers.CharField(required=False, max_length=14)
    admin_response = serializers.CharField(required=False, allow_blank=True, max_length=4000)
    regrade_run_id = serializers.UUIDField(required=False, allow_null=True)


class AdminAppealUpdateView(APIView):
    permission_classes = [IsAdminRole]

    def patch(self, request, pk):
        s = AppealUpdateSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        return Response(
            appeals.update_appeal(
                pk, request.user, status=d.get("status"), admin_response=d.get("admin_response"), regrade_run_id=d.get("regrade_run_id")
            )
        )
