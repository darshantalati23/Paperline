"""
Administrator REST API for grading presets (mounted at ``/api/admin/grading/``).

Numbers are always strings (exact fractions such as "1/3" plus display
strings). Presets are only ever *added to*: a version, once created, is never
changed, because published examinations reference versions by identity.
"""

from __future__ import annotations

import re
from typing import Any

from django.apps import apps as django_apps
from django.core.exceptions import FieldError
from django.db import transaction
from django.db.models import Count
from rest_framework import status
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.common.errors import ApiError, not_found, validation_error
from apps.common.models import audit
from apps.common.permissions import IsAdminRole

from . import api
from .models import GradingPreset, GradingPresetVersion
from .numbers import display_score, fraction_to_str
from .response_types import validate_answer_key, validate_definition
from .schema import GradingConfigError
from .strategies import REGISTRY, get_strategy

_KEY_RE = re.compile(r"^[a-z0-9]+(?:[-_][a-z0-9]+)*$")
_REF_RE = re.compile(r"^([a-z0-9_-]+)@(\d+)$")

# Samples the preset editor falls back to when it has no real question.
_DEFAULT_SAMPLES: dict[str, dict] = {
    "mcq": {"definition": {"options": [{"id": i, "content_md": i.upper()} for i in "abcd"]},
            "answer_key": {"correct": ["b"]}},
    "msq": {"definition": {"options": [{"id": i, "content_md": i.upper()} for i in "abcd"]},
            "answer_key": {"correct": ["a", "c"]}},
    "true_false": {"definition": {}, "answer_key": {"correct": True}},
    "numerical": {"definition": {}, "answer_key": {"accepted": [{"type": "exact", "value": "1"}]}},
    "text": {"definition": {"max_length": 100}, "answer_key": {"accepted": ["answer"]}},
    "matching": {"definition": {"left": [{"id": "l1", "content_md": "1"}, {"id": "l2", "content_md": "2"}],
                                "right": [{"id": "r1", "content_md": "A"}, {"id": "r2", "content_md": "B"}]},
                 "answer_key": {"pairs": {"l1": "r1", "l2": "r2"}}},
    "ordering": {"definition": {"items": [{"id": i, "content_md": i} for i in ("i1", "i2", "i3")]},
                 "answer_key": {"order": ["i1", "i2", "i3"]}},
    "multi_numerical": {"definition": {"fields": [{"id": "f1", "label": "x"}, {"id": "f2", "label": "y"}]},
                        "answer_key": {"fields": {"f1": {"accepted": [{"type": "exact", "value": "1"}]},
                                                  "f2": {"accepted": [{"type": "exact", "value": "2"}]}}}},
}  # fmt: skip


# --- helpers ----------------------------------------------------------------


def _body(request: Request) -> dict:
    if not isinstance(request.data, dict):
        raise validation_error("The request body must be a JSON object.")
    return request.data


def _text(body: dict, key: str, *, required: bool = False, max_len: int = 200) -> str | None:
    value = body.get(key)
    if value is None:
        if required:
            raise validation_error(f'"{key}" is required.', {"field": key})
        return None
    if not isinstance(value, str) or (required and not value.strip()) or len(value) > max_len:
        raise validation_error(f'"{key}" must be text of at most {max_len} characters.', {"field": key})
    return value.strip()


def _usage_counts() -> dict[int, int]:
    """Questions per preset-version id. Zero everywhere if the question bank isn't installed."""
    try:
        question = django_apps.get_model("questions", "Question")
        rows = question.objects.values("preset_version").annotate(n=Count("pk"))
        return {r["preset_version"]: r["n"] for r in rows if r["preset_version"] is not None}
    except (LookupError, FieldError):
        return {}


def _summary(strategy: str, params: dict) -> str:
    try:
        return api.marking_summary(get_strategy(strategy).types[0], strategy, params)
    except (GradingConfigError, ValueError):
        return ""


def _explanation(strategy: str, params: dict) -> str:
    try:
        return api.admin_explanation(get_strategy(strategy).types[0], strategy, params)
    except (GradingConfigError, ValueError):
        return ""


def version_json(v: GradingPresetVersion, usage: dict[int, int]) -> dict:
    return {
        "id": v.pk,
        "version": v.version,
        "ref": f"{v.preset.key}@{v.version}",
        "strategy": v.strategy,
        "params": v.params,
        "notes": v.notes,
        "summary": _summary(v.strategy, v.params),
        "admin_explanation": _explanation(v.strategy, v.params),  # private: staff only
        "created_at": v.created_at.isoformat(),
        "usage_count": usage.get(v.pk, 0),
    }


def preset_json(preset: GradingPreset, usage: dict[int, int]) -> dict:
    versions = sorted(preset.versions.all(), key=lambda v: v.version)
    return {
        "key": preset.key,
        "name": preset.name,
        "description": preset.description,
        "is_builtin": preset.is_builtin,
        "archived": preset.archived,
        "created_at": preset.created_at.isoformat(),
        "latest_version": versions[-1].version if versions else None,
        "usage_count": sum(usage.get(v.pk, 0) for v in versions),
        "versions": [version_json(v, usage) for v in versions],
    }


def _presets():
    return GradingPreset.objects.prefetch_related("versions")


def _get_preset(key: str) -> GradingPreset:
    try:
        return _presets().get(key=key)
    except GradingPreset.DoesNotExist:
        raise not_found("Grading preset not found.") from None


def _require_valid_policy(strategy: Any, params: Any) -> None:
    if not isinstance(strategy, str) or not strategy:
        raise validation_error('"strategy" is required.', {"field": "strategy"})
    if not isinstance(params, dict):
        raise validation_error('"params" must be an object.', {"field": "params"})
    issues = api.validate_strategy_params(strategy, params)
    if any(i.level == "error" for i in issues):
        raise validation_error("The grading policy is invalid.", {"issues": [i.to_dict() for i in issues]})


def _resolve_clone(ref: Any) -> GradingPresetVersion:
    match = _REF_RE.match(ref) if isinstance(ref, str) else None
    if not match:
        raise validation_error('"clone_from" must look like "key@version".', {"field": "clone_from"})
    try:
        return GradingPresetVersion.objects.select_related("preset").get(
            preset__key=match.group(1), version=int(match.group(2))
        )
    except GradingPresetVersion.DoesNotExist:
        raise validation_error(f'Cannot clone "{ref}": no such preset version.', {"field": "clone_from"}) from None


# --- views ------------------------------------------------------------------


class AdminView(APIView):
    permission_classes = [IsAdminRole]


class StrategyListView(AdminView):
    def get(self, request: Request) -> Response:
        return Response({"strategies": api.strategy_catalogue()})


class PresetListView(AdminView):
    def get(self, request: Request) -> Response:
        usage = _usage_counts()
        return Response({"presets": [preset_json(p, usage) for p in _presets()]})

    @transaction.atomic
    def post(self, request: Request) -> Response:
        body = _body(request)
        key = _text(body, "key", required=True, max_len=64)
        if not _KEY_RE.match(key):
            raise validation_error('"key" may contain lowercase letters, digits, "-" and "_".', {"field": "key"})
        name = _text(body, "name", required=True, max_len=120)
        description = _text(body, "description", max_len=2000) or ""
        notes = _text(body, "notes", max_len=2000) or ""
        strategy, params = body.get("strategy"), body.get("params")
        if body.get("clone_from") is not None:
            source = _resolve_clone(body["clone_from"])
            strategy = strategy if strategy is not None else source.strategy
            params = params if params is not None else source.params
        _require_valid_policy(strategy, params)
        if GradingPreset.objects.filter(key=key).exists():
            raise ApiError("preset_exists", f'A preset with key "{key}" already exists.', status.HTTP_409_CONFLICT)
        preset = GradingPreset.objects.create(key=key, name=name, description=description, created_by=request.user)
        GradingPresetVersion.objects.create(
            preset=preset, version=1, strategy=strategy, params=params, notes=notes, created_by=request.user
        )
        audit(request.user, "grading.preset_create", "grading_preset", key, strategy=strategy)
        return Response(preset_json(_get_preset(key), _usage_counts()), status=status.HTTP_201_CREATED)


class PresetDetailView(AdminView):
    def get(self, request: Request, key: str) -> Response:
        return Response(preset_json(_get_preset(key), _usage_counts()))

    @transaction.atomic
    def patch(self, request: Request, key: str) -> Response:
        body = _body(request)
        unknown = set(body) - {"name", "description", "archived"}
        if unknown:
            raise validation_error(
                "Only name, description and archived can be changed; create a new version to change grading.",
                {"fields": sorted(unknown)},
            )
        preset = GradingPreset.objects.select_for_update().filter(key=key).first()
        if preset is None:
            raise not_found("Grading preset not found.")
        if "name" in body:
            preset.name = _text(body, "name", required=True, max_len=120)
        if "description" in body:
            preset.description = _text(body, "description", max_len=2000) or ""
        if "archived" in body:
            if not isinstance(body["archived"], bool):
                raise validation_error('"archived" must be true or false.', {"field": "archived"})
            preset.archived = body["archived"]
        preset.save()
        audit(request.user, "grading.preset_update", "grading_preset", key, fields=sorted(body))
        return Response(preset_json(_get_preset(key), _usage_counts()))


class PresetVersionCreateView(AdminView):
    @transaction.atomic
    def post(self, request: Request, key: str) -> Response:
        body = _body(request)
        preset = GradingPreset.objects.select_for_update().filter(key=key).first()
        if preset is None:
            raise not_found("Grading preset not found.")
        if preset.archived:
            raise ApiError("preset_archived", "This preset is archived; restore it first.", status.HTTP_409_CONFLICT)
        latest = preset.latest_version()
        strategy = body.get("strategy", latest.strategy if latest else None)
        _require_valid_policy(strategy, body.get("params"))
        number = (latest.version if latest else 0) + 1
        GradingPresetVersion.objects.create(
            preset=preset,
            version=number,
            strategy=strategy,
            params=body["params"],
            notes=_text(body, "notes", max_len=2000) or "",
            created_by=request.user,
        )
        audit(request.user, "grading.preset_version", "grading_preset", key, version=number, strategy=strategy)
        return Response(preset_json(_get_preset(key), _usage_counts()), status=status.HTTP_201_CREATED)


class ValidateView(AdminView):
    """Dry run for the preset editor: issues, score bounds, marking line and truth table."""

    def post(self, request: Request) -> Response:
        body = _body(request)
        strategy, params = body.get("strategy"), body.get("params")
        if not isinstance(strategy, str) or strategy not in REGISTRY:
            return Response({"issues": [api.Issue("error", "unknown_strategy", "Unknown strategy.", "strategy").to_dict()],
                             "bounds": None, "summary": "", "truth_table": None, "admin_explanation": "", "rule_stats": None})  # fmt: skip
        if not isinstance(params, dict):
            raise validation_error('"params" must be an object.', {"field": "params"})
        strat = get_strategy(strategy)

        sample = body.get("sample")
        is_default = sample is None
        if is_default:
            qtype = "msq" if "msq" in strat.types else strat.types[0]
            sample = {"type": qtype, **_DEFAULT_SAMPLES[qtype]}
        elif not isinstance(sample, dict) or not all(k in sample for k in ("type", "definition", "answer_key")):
            raise validation_error('"sample" needs type, definition and answer_key.', {"field": "sample"})
        qtype, definition, answer_key = sample["type"], sample["definition"], sample["answer_key"]

        issues = list(api.validate_strategy_params(strategy, params))
        if qtype not in api.QUESTION_TYPES:
            issues.append(api.Issue("error", "unknown_type", f'Unknown question type "{qtype}".', "sample.type"))
        else:
            structural = validate_definition(qtype, definition) + validate_answer_key(qtype, definition, answer_key)
            issues += [api.Issue(i.level, i.code, i.message, f"sample.{i.path}") for i in structural]
            if not structural:
                seen = {(i.code, i.path) for i in issues}
                for i in api.validate_question_grading(qtype, definition, answer_key, strategy, params):
                    if (i.code, i.path) in seen:
                        continue
                    if is_default and i.code in ("unknown_option_ref", "option_without_weight"):
                        # The built-in sample only has options a-d; don't block on that.
                        i = api.Issue("warning", i.code, i.message + " (checked against the sample options a-d.)", i.path)
                    issues.append(i)

        result: dict[str, Any] = {"issues": [i.to_dict() for i in issues], "bounds": None, "summary": "", "truth_table": None,
                                  "admin_explanation": "", "rule_stats": None}
        if any(i.level == "error" for i in issues):
            return Response(result)
        low, high = api.score_bounds(qtype, definition, answer_key, strategy, params)
        result["bounds"] = {
            "min": fraction_to_str(low), "max": fraction_to_str(high),
            "display_min": display_score(low), "display_max": display_score(high),
        }  # fmt: skip
        result["summary"] = api.marking_summary(qtype, strategy, params)  # what students see
        result["admin_explanation"] = api.admin_explanation(qtype, strategy, params)  # staff only
        if qtype in ("mcq", "msq"):
            result["truth_table"] = api.truth_table(qtype, definition, answer_key, strategy, params)
        stats = api.rule_stats(qtype, definition, answer_key, strategy, params) if qtype == "msq" else None
        result["rule_stats"] = stats
        if stats is not None and stats["default_fires"] == 0 and strategy == "msq_rules":
            result["issues"].append(api.Issue(
                "warning", "default_never_used",
                "The default is never used for this sample: every selection is decided by a rule. "
                "It remains a safety net for other questions.", "params.default").to_dict())
        return Response(result)
