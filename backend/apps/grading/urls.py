"""Administrator grading API (mounted at /api/admin/grading/)."""

from django.urls import path

from . import views

urlpatterns = [
    path("strategies", views.StrategyListView.as_view()),
    path("presets", views.PresetListView.as_view()),
    path("presets/<slug:key>", views.PresetDetailView.as_view()),
    path("presets/<slug:key>/versions", views.PresetVersionCreateView.as_view()),
    path("validate", views.ValidateView.as_view()),
]
