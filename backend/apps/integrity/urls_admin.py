"""Administrator monitoring routes (included from apps.attempts.urls_admin)."""

from django.urls import path

from . import views

urlpatterns = [
    path("exams/<uuid:pk>/monitor", views.MonitorView.as_view()),
    path("exams/<uuid:pk>/incidents", views.IncidentsView.as_view()),
    path("exams/<uuid:pk>/announcements", views.AdminAnnouncementsView.as_view()),
    path("exams/<uuid:pk>/close", views.CloseExamView.as_view()),
    path("attempts/<uuid:pk>/force-submit", views.ForceSubmitView.as_view()),
    path("attempts/<uuid:pk>/events", views.AttemptEventsView.as_view()),
]
