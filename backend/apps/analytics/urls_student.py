"""Student analytics routes (mounted at /api/student/analytics/)."""

from django.urls import path

from . import views

urlpatterns = [
    path("attempts/<uuid:pk>/overview", views.OverviewView.as_view()),
    path("attempts/<uuid:pk>/time-strategy", views.TimeStrategyView.as_view()),
    path("attempts/<uuid:pk>/sections-topics", views.SectionsTopicsView.as_view()),
    path("attempts/<uuid:pk>/compare", views.CompareView.as_view()),
    path("attempts/<uuid:pk>/questions", views.QuestionsView.as_view()),
    path("attempts/<uuid:pk>/review-flags", views.ReviewFlagsView.as_view()),
    path("attempts/<uuid:pk>/response-changes", views.ResponseChangesView.as_view()),
    path("attempts/<uuid:pk>/recommendations", views.RecommendationsView.as_view()),
    path("history", views.HistoryView.as_view()),
]
