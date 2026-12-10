"""Question bank administrator routes (mounted under /api/admin/)."""

from django.urls import path

from . import views

urlpatterns = [
    path("questions", views.QuestionListView.as_view()),
    path("questions/validate", views.QuestionValidateView.as_view()),
    path("questions/bulk", views.QuestionBulkView.as_view()),
    path("questions/<uuid:pk>/verify", views.QuestionVerifyView.as_view()),
    path("questions/<uuid:pk>", views.QuestionDetailView.as_view()),
    path("questions/<uuid:pk>/duplicate", views.QuestionDuplicateView.as_view()),
    path("topics", views.TopicListView.as_view()),
    path("groups", views.GroupListView.as_view()),
    path("groups/<uuid:pk>", views.GroupDetailView.as_view()),
    path("assets", views.AssetUploadView.as_view()),
]
