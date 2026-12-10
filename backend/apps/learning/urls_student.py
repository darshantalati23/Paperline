"""Student learning routes (mounted under /api/student/learning/)."""

from django.urls import path

from . import views

urlpatterns = [
    path("notebook", views.NotebookView.as_view()),
    path("notebook/sync", views.NotebookSyncView.as_view()),
    path("notebook/<int:pk>", views.NotebookEntryView.as_view()),
    path("bookmarks", views.BookmarkView.as_view()),
    path("topics", views.TopicsView.as_view()),
    path("practice", views.PracticeListView.as_view()),
    path("practice/<int:pk>", views.PracticeDetailView.as_view()),
    path("practice/<int:pk>/answer", views.PracticeAnswerView.as_view()),
    path("practice/<int:pk>/complete", views.PracticeCompleteView.as_view()),
]
