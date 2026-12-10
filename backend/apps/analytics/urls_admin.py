"""Administrator analytics routes (mounted at /api/admin/analytics/)."""

from django.urls import path

from . import views

urlpatterns = [
    path("exams/<uuid:pk>/summary", views.ExamSummaryView.as_view()),
    path("exams/<uuid:pk>/items", views.ItemAnalysisView.as_view()),
    path("exams/<uuid:pk>/items.csv", views.ItemCsvView.as_view()),
]
