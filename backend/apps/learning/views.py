"""
Student learning API (mounted under /api/student/learning/).

    GET    notebook?status=&reason=&topic=&exam=&tag=   entries (answers shown: already released)
    POST   notebook/sync                                 collect new mistakes from released attempts
    PATCH  notebook/<id>                                 {note, tags, status, bookmarked}
    DELETE notebook/<id>                                 remove an entry from the notebook
    POST   bookmarks                                     {attempt_id, question_key}
    GET    topics                                        open entries per topic
    GET    practice                                      my practice sessions
    POST   practice                                      {entry_ids? | topics?, count?}
    GET    practice/<id>
    POST   practice/<id>/answer                          {ref, payload} → immediate formative feedback
    POST   practice/<id>/complete
"""

from __future__ import annotations

from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.common.errors import validation_error
from apps.common.permissions import IsStudentRole

from . import services
from .models import PracticeSession


class StudentView(APIView):
    permission_classes = [IsStudentRole]


class NotebookView(StudentView):
    def get(self, request):
        params = request.query_params
        counts = services.recurrence_counts(request.user)
        rows = []
        for entry in services.visible_entries(request.user):
            if (s := params.get("status")) and entry.status != s:
                continue
            if (r := params.get("reason")) and entry.reason != r:
                continue
            if (e := params.get("exam")) and str(entry.attempt.exam_id) != e:
                continue
            if (t := params.get("tag")) and t not in entry.tags:
                continue
            data = services.serialize_entry(entry, recurrence=counts)
            if (topic := params.get("topic")) and topic not in data["topics"]:
                continue
            rows.append(data)
            if len(rows) >= 200:
                break
        return Response({"results": rows, "count": len(rows)})


class NotebookSyncView(StudentView):
    def post(self, request):
        return Response({"added": services.sync_notebook(request.user)})


class NotebookEntryView(StudentView):
    def patch(self, request, pk):
        entry = services.update_entry(services.get_entry(request.user, pk), request.data)
        return Response(services.serialize_entry(entry, recurrence=services.recurrence_counts(request.user)))

    def delete(self, request, pk):
        services.get_entry(request.user, pk).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class BookmarkView(StudentView):
    def post(self, request):
        attempt_id, key = request.data.get("attempt_id"), request.data.get("question_key")
        if not attempt_id or not key:
            raise validation_error("attempt_id and question_key are required.")
        entry = services.bookmark(request.user, attempt_id, str(key))
        return Response(services.serialize_entry(entry), status=status.HTTP_201_CREATED)


class TopicsView(StudentView):
    def get(self, request):
        return Response({"topics": services.weak_topics(request.user)})


class PracticeListView(StudentView):
    def get(self, request):
        sessions = PracticeSession.objects.filter(user=request.user)[:50]
        return Response({"results": [
            {"id": s.id, "title": s.title, "source": s.source, "questions": len(s.items),
             "answered": len(s.answers), "created_at": s.created_at.isoformat(),
             "completed_at": s.completed_at.isoformat() if s.completed_at else None}
            for s in sessions
        ]})

    def post(self, request):
        data = request.data
        session = services.create_practice(
            request.user,
            entry_ids=data.get("entry_ids") or None,
            topics=data.get("topics") or None,
            count=data.get("count") or 10,
        )
        return Response(services.serialize_session(request.user, session), status=status.HTTP_201_CREATED)


class PracticeDetailView(StudentView):
    def get(self, request, pk):
        return Response(services.serialize_session(request.user, services.get_session(request.user, pk)))


class PracticeAnswerView(StudentView):
    def post(self, request, pk):
        ref = request.data.get("ref")
        if not ref:
            raise validation_error("ref is required.")
        return Response(services.answer_practice(request.user, pk, str(ref), request.data.get("payload")))


class PracticeCompleteView(StudentView):
    def post(self, request, pk):
        session = services.complete_practice(request.user, pk)
        return Response(services.serialize_session(request.user, session))
