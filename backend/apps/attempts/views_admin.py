"""
Administrator routes for running attempts (mounted under /api/admin/ by
``urls_admin``):

    GET  attempts/<id>/timing             deadline, pause, extra time, adjustment history
    POST attempts/<id>/pause              {reason?}
    POST attempts/<id>/resume             {reason?}
    POST attempts/<id>/adjust-deadline    {extra_seconds | deadline_at, reason?}
    POST exams/<id>/force-submit          {attempt_ids: [...]}   bulk
"""

from __future__ import annotations

from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.common.permissions import IsAdminRole

from . import admin_ops


class AdminView(APIView):
    permission_classes = [IsAdminRole]


class ReasonSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=500, required=False, allow_blank=True, default="")


class AdjustSerializer(ReasonSerializer):
    extra_seconds = serializers.IntegerField(required=False)
    deadline_at = serializers.DateTimeField(required=False)


class BulkSubmitSerializer(serializers.Serializer):
    attempt_ids = serializers.ListField(child=serializers.CharField(max_length=64), allow_empty=False, max_length=admin_ops.MAX_BULK)


def _data(serializer_class, request) -> dict:
    s = serializer_class(data=request.data)
    s.is_valid(raise_exception=True)
    return dict(s.validated_data)


class AttemptTimingView(AdminView):
    def get(self, request, pk):
        return Response(admin_ops.get_timing(pk))


class PauseView(AdminView):
    def post(self, request, pk):
        return Response(admin_ops.pause_attempt(pk, request.user, _data(ReasonSerializer, request)["reason"]))


class ResumeView(AdminView):
    def post(self, request, pk):
        return Response(admin_ops.resume_attempt(pk, request.user, _data(ReasonSerializer, request)["reason"]))


class AdjustDeadlineView(AdminView):
    def post(self, request, pk):
        data = _data(AdjustSerializer, request)
        return Response(
            admin_ops.adjust_deadline(
                pk, request.user, extra_seconds=data.get("extra_seconds"), deadline_at=data.get("deadline_at"), reason=data["reason"]
            )
        )


class BulkForceSubmitView(AdminView):
    def post(self, request, pk):
        data = _data(BulkSubmitSerializer, request)
        return Response(admin_ops.bulk_force_submit(pk, data["attempt_ids"], request.user))
