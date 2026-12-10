"""Administrator routes of the attempts module (mounted under /api/admin/).

Monitoring, close, force-submit and the event timeline live in the integrity
module; they are included here because the project URL map mounts only the
attempts and results URL modules."""

from django.urls import path

from apps.integrity import urls_admin as integrity_urls

from . import views_admin

urlpatterns = [
    path("attempts/<uuid:pk>/timing", views_admin.AttemptTimingView.as_view()),
    path("attempts/<uuid:pk>/pause", views_admin.PauseView.as_view()),
    path("attempts/<uuid:pk>/resume", views_admin.ResumeView.as_view()),
    path("attempts/<uuid:pk>/adjust-deadline", views_admin.AdjustDeadlineView.as_view()),
    path("exams/<uuid:pk>/force-submit", views_admin.BulkForceSubmitView.as_view()),
    *integrity_urls.urlpatterns,
]
