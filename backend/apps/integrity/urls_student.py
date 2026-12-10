"""Student telemetry routes (included from apps.attempts.urls_student)."""

from django.urls import path

from . import views

urlpatterns = [
    path("attempts/<uuid:pk>/events", views.EventsView.as_view()),
    path("attempts/<uuid:pk>/visibility", views.VisibilityView.as_view()),
    path("attempts/<uuid:pk>/heartbeat", views.HeartbeatView.as_view()),
    path("attempts/<uuid:pk>/announcements", views.StudentAnnouncementsView.as_view()),
]
