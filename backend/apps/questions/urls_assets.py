"""Private asset delivery (mounted under /api/assets/)."""

from django.urls import path

from . import views

urlpatterns = [path("<uuid:pk>", views.AssetFileView.as_view())]
