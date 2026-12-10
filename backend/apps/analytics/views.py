"""
Analytics API.

Student (mounted at /api/student/analytics/), own attempts only, release flags enforced:
    GET attempts/<id>/overview | time-strategy | sections-topics | compare | questions |
        review-flags | response-changes | recommendations
    GET history

Administrator (mounted at /api/admin/analytics/):
    GET exams/<id>/summary[?pass_mark=]
    GET exams/<id>/items
    GET exams/<id>/items.csv
"""

from __future__ import annotations

from fractions import Fraction

from django.http import HttpResponse
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.common.errors import validation_error
from apps.common.permissions import IsAdminRole, IsStudentRole

from . import cohort, item, student


class StudentAnalyticsView(APIView):
    permission_classes = [IsStudentRole]
    handler = None  # callable(ctx, request) -> dict

    def get(self, request, pk):
        ctx = student.Ctx(request.user, pk)
        return Response(self.run(ctx, request))

    def run(self, ctx, request):  # pragma: no cover - overridden
        raise NotImplementedError


class OverviewView(StudentAnalyticsView):
    def run(self, ctx, request):
        return student.overview(ctx)


class TimeStrategyView(StudentAnalyticsView):
    def run(self, ctx, request):
        return student.time_strategy(ctx)


class SectionsTopicsView(StudentAnalyticsView):
    def run(self, ctx, request):
        return student.sections_topics(ctx)


class CompareView(StudentAnalyticsView):
    def run(self, ctx, request):
        return cohort.compare(ctx)


class QuestionsView(StudentAnalyticsView):
    def run(self, ctx, request):
        raw = ",".join(request.query_params.getlist("filter"))
        filters = {f.strip() for f in raw.split(",") if f.strip()}
        return student.questions(
            ctx,
            filters=filters,
            time_class_filter=request.query_params.get("classification", ""),
            section=request.query_params.get("section", ""),
        )


class ReviewFlagsView(StudentAnalyticsView):
    def run(self, ctx, request):
        return student.review_flags(ctx)


class ResponseChangesView(StudentAnalyticsView):
    def run(self, ctx, request):
        return student.response_changes(ctx)


class RecommendationsView(StudentAnalyticsView):
    def run(self, ctx, request):
        return student.recommendations(ctx)


class HistoryView(APIView):
    permission_classes = [IsStudentRole]

    def get(self, request):
        return Response(student.history(request.user))


# --- administrator --------------------------------------------------------------------------------------


class AdminAnalyticsView(APIView):
    permission_classes = [IsAdminRole]


class ExamSummaryView(AdminAnalyticsView):
    def get(self, request, pk):
        raw = request.query_params.get("pass_mark")
        pass_mark = None
        if raw not in (None, ""):
            try:
                pass_mark = Fraction(raw)
            except (ValueError, ZeroDivisionError):
                raise validation_error("pass_mark must be a number.")
        return Response(item.exam_summary(pk, pass_mark=pass_mark))


class ItemAnalysisView(AdminAnalyticsView):
    def get(self, request, pk):
        return Response(item.item_analysis(pk))


class ItemCsvView(AdminAnalyticsView):
    def get(self, request, pk):
        response = HttpResponse(item.items_csv(pk), content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = f'attachment; filename="item-analysis-{pk}.csv"'
        return response
