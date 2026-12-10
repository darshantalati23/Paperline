"""ZIP interchange routes (mounted at /api/admin/imports/)."""

from django.urls import path

from . import views

urlpatterns = [
    path("schemas", views.SchemasView.as_view()),
    path("spec", views.SpecView.as_view()),
    path("prompt", views.PromptView.as_view()),
    path("sample.zip", views.SampleView.as_view()),
    path("upload", views.UploadView.as_view()),
    path("jobs", views.JobListView.as_view()),
    path("jobs/<uuid:pk>", views.JobDetailView.as_view()),
    path("jobs/<uuid:pk>/commit", views.CommitView.as_view()),
    path("export/<uuid:exam_id>", views.ExportView.as_view()),
]
