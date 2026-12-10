"""Examination authoring routes (mounted under /api/admin/)."""

from django.urls import path

from . import views

urlpatterns = [
    path("exams/templates", views.TemplateListView.as_view()),
    path("exams", views.ExamListView.as_view()),
    path("exams/<uuid:pk>", views.ExamDetailView.as_view()),
    path("exams/<uuid:pk>/duplicate", views.ExamDuplicateView.as_view()),
    path("exams/<uuid:pk>/tree", views.ExamTreeView.as_view()),
    path("exams/<uuid:pk>/nodes", views.NodeCreateView.as_view()),
    path("exams/<uuid:pk>/nodes/<uuid:nid>", views.NodeDetailView.as_view()),
    path("exams/<uuid:pk>/layout", views.LayoutView.as_view()),
    path("exams/<uuid:pk>/items", views.ItemAddView.as_view()),
    path("exams/<uuid:pk>/items/bulk", views.ItemBulkView.as_view()),
    path("exams/<uuid:pk>/items/duplicate", views.ItemDuplicateView.as_view()),
    path("exams/<uuid:pk>/items/<uuid:iid>", views.ItemDetailView.as_view()),
    path("exams/<uuid:pk>/accommodations", views.AccommodationListView.as_view()),
    path("exams/<uuid:pk>/accommodations/<uuid:aid>", views.AccommodationDetailView.as_view()),
    path("exams/<uuid:pk>/save-as-template", views.SaveAsTemplateView.as_view()),
    path("exam-templates", views.UserTemplateListView.as_view()),
    path("exam-templates/<uuid:tid>", views.UserTemplateDetailView.as_view()),
    path("exams/<uuid:pk>/questions", views.ExamQuestionCreateView.as_view()),
    path("exams/<uuid:pk>/summary", views.SummaryView.as_view()),
    path("exams/<uuid:pk>/publish", views.PublishView.as_view()),
    path("exams/<uuid:pk>/unpublish", views.UnpublishView.as_view()),
    path("exams/<uuid:pk>/preview", views.PreviewView.as_view()),
    path("exams/<uuid:pk>/versions", views.VersionListView.as_view()),
    path("exams/<uuid:pk>/audit", views.AuditView.as_view()),
]
