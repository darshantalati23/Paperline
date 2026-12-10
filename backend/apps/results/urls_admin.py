"""Administrator results routes (mounted under /api/admin/)."""

from django.urls import path

from . import views

urlpatterns = [
    path("exams/<uuid:pk>/release", views.ReleaseView.as_view()),
    path("exams/<uuid:pk>/results", views.ExamResultsView.as_view()),
    path("exams/<uuid:pk>/results.csv", views.ExamResultsCsvView.as_view()),
    path("attempts/<uuid:pk>/result", views.AdminAttemptResultView.as_view()),
]
