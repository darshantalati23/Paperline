"""Administrator results routes (mounted under /api/admin/)."""

from django.urls import path

from . import views

urlpatterns = [
    path("exams/<uuid:pk>/release", views.ReleaseView.as_view()),
    path("exams/<uuid:pk>/results", views.ExamResultsView.as_view()),
    path("exams/<uuid:pk>/results.csv", views.ExamResultsCsvView.as_view()),
    path("exams/<uuid:pk>/grading-issues", views.GradingIssuesView.as_view()),
    path("exams/<uuid:pk>/regrade-errors", views.RegradeErrorsView.as_view()),
    path("exams/<uuid:pk>/grade-runs", views.GradeRunsView.as_view()),
    path("exams/<uuid:pk>/regrade/preview", views.RegradePreviewView.as_view()),
    path("exams/<uuid:pk>/regrade/apply", views.RegradeApplyView.as_view()),
    path("exams/<uuid:pk>/appeals", views.AdminAppealsView.as_view()),
    path("appeals/<uuid:pk>", views.AdminAppealUpdateView.as_view()),
    path("attempts/<uuid:pk>/result", views.AdminAttemptResultView.as_view()),
    path("attempts/<uuid:pk>/grade-history", views.AttemptGradeHistoryView.as_view()),
    path("attempts/<uuid:pk>/retry-grading", views.RetryAttemptGradingView.as_view()),
]
