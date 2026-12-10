"""Student results routes (mounted under /api/student/)."""

from django.urls import path

from . import views

urlpatterns = [
    path("results", views.MyResultsView.as_view()),
    path("attempts/<uuid:pk>/result", views.StudentResultView.as_view()),
    path("attempts/<uuid:pk>/review", views.StudentReviewView.as_view()),
    path("attempts/<uuid:pk>/appeals", views.StudentAppealsView.as_view()),
]
