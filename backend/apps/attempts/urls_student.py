"""Student attempt routes (mounted under /api/student/)."""

from django.urls import path

from apps.integrity import urls_student as integrity_urls

from . import views

urlpatterns = [
    path("exams", views.ExamListView.as_view()),
    path("exams/<uuid:pk>", views.ExamDetailView.as_view()),
    path("exams/<uuid:pk>/start", views.ExamStartView.as_view()),
    path("attempts/<uuid:pk>", views.AttemptDetailView.as_view()),
    path("attempts/<uuid:pk>/clock", views.AttemptClockView.as_view()),
    path("attempts/<uuid:pk>/takeover", views.TakeoverView.as_view()),
    path("attempts/<uuid:pk>/responses/<str:qkey>", views.ResponseView.as_view()),
    path("attempts/<uuid:pk>/navigate", views.NavigateView.as_view()),
    path("attempts/<uuid:pk>/finish-section", views.FinishSectionView.as_view()),
    path("attempts/<uuid:pk>/select-sections", views.SelectSectionsView.as_view()),
    path("attempts/<uuid:pk>/submit", views.SubmitView.as_view()),
    path("attempts/<uuid:pk>/receipt", views.ReceiptView.as_view()),
    # Telemetry (events, visibility) lives in the integrity module; it is mounted here
    # because the project URL map only includes the attempts module under /api/student/.
    *integrity_urls.urlpatterns,
]
