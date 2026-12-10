"""V2 admin API: private explanation, rule statistics, new presets, student-safe summaries."""

import pytest
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.grading import api
from apps.grading.builtin import BUILTIN_PRESETS

from .helpers import KEY_AC, OPTIONS_ABCD

pytestmark = [pytest.mark.django_db, pytest.mark.urls("apps.grading.tests.urls")]
BASE = "/api/admin/grading/"


@pytest.fixture
def admin_client():
    user = User.objects.create_user("setter", password="pw-12345-xyz", role="admin")
    client = APIClient()
    client.force_login(user)
    return client


def sample(definition=None, key=None, qtype="msq"):
    return {"type": qtype, "definition": definition or OPTIONS_ABCD, "answer_key": key or KEY_AC}


def test_validate_returns_private_explanation_next_to_the_student_summary(admin_client):
    params = {"tiers": [{"min_correct": 2, "score": "4"}, {"min_correct": 1, "score": "1"}], "default": "0", "any_wrong": "-1"}
    data = admin_client.post(BASE + "validate", {"strategy": "msq_threshold", "params": params, "sample": sample()}, format="json").json()
    assert data["summary"].startswith("Marks rise with the number of correct options")
    assert "at least 2 correct options selected: +4" in data["admin_explanation"]
    assert data["admin_explanation"] != data["summary"]
    assert len(data["truth_table"]["rows"]) == 16
    assert [i["fires"] for i in data["rule_stats"]["items"]] == [1, 2]
    assert data["rule_stats"]["total"] == 16


def test_validate_rules_reports_default_never_used_and_stats(admin_client):
    rules = {"rules": [
        {"label": "Blank", "when": {"type": "unanswered"}, "then": {"type": "score", "value": "0"}},
        {"label": "Exact", "when": {"type": "exact_match"}, "then": {"type": "score", "value": "4"}},
        {"label": "Any", "when": {"type": "compare", "var": "total_selected", "op": ">=", "value": "1"}, "then": {"type": "score", "value": "1"}},
    ], "default": {"type": "score", "value": "0"}, "min_score": "0", "max_score": "4"}  # fmt: skip
    data = admin_client.post(BASE + "validate", {"strategy": "msq_rules", "params": rules, "sample": sample()}, format="json").json()
    assert data["rule_stats"]["default_fires"] == 0
    assert any(i["code"] == "default_never_used" and i["level"] == "warning" for i in data["issues"])
    assert [(i["matches"], i["fires"]) for i in data["rule_stats"]["items"]] == [(1, 1), (1, 1), (15, 14)]
    assert data["rule_stats"]["items"][2]["shadowed_by"] == [1]


def test_validate_without_a_sample_still_returns_explanation(admin_client):
    data = admin_client.post(BASE + "validate", {"strategy": "fixed", "params": {"correct": "4", "incorrect": "-1"}}, format="json").json()
    assert data["admin_explanation"].startswith("A correct answer scores +4")
    assert data["rule_stats"] is None


def test_validate_numerical_sample_with_significant_figures(admin_client):
    key = {"accepted": [{"type": "significant_figures", "value": "0.004050", "figures": 3}]}
    data = admin_client.post(BASE + "validate", {"strategy": "fixed", "params": {"correct": "4"},
                                                 "sample": sample({}, key, "numerical")}, format="json").json()
    assert data["issues"] == [] and data["bounds"]["max"] == "4" and data["truth_table"] is None
    bad = {"accepted": [{"type": "significant_figures", "value": "1", "figures": 0}]}
    data = admin_client.post(BASE + "validate", {"strategy": "fixed", "params": {"correct": "4"},
                                                 "sample": sample({}, bad, "numerical")}, format="json").json()
    assert any(i["level"] == "error" for i in data["issues"])


def test_sample_with_selection_limits_changes_the_truth_table(admin_client):
    data = admin_client.post(BASE + "validate", {"strategy": "msq_exact", "params": {"correct": "4"},
                                                 "sample": sample({**OPTIONS_ABCD, "max_selections": 2})}, format="json").json()
    assert len(data["truth_table"]["rows"]) == 11 and data["truth_table"]["selection_limits"]["max"] == 2


def test_preset_detail_exposes_admin_explanation_only_in_admin_api(admin_client):
    detail = admin_client.get(BASE + "presets/msq-groups-example").json()
    version = detail["versions"][0]
    assert version["strategy"] == "msq_groups"
    assert '"Group 1" (a, b)' in version["admin_explanation"]
    assert "Group 1" not in version["summary"] and "(a" not in version["summary"]
    listing = admin_client.get(BASE + "presets").json()["presets"]
    assert all(v["admin_explanation"] for p in listing for v in p["versions"])


NEW_KEYS = ["numerical-sigfig-4-0", "numerical-decimals-4-1", "msq-pick-2-correct-minus-incorrect",
            "msq-threshold-example", "msq-groups-example"]  # fmt: skip


def test_new_builtin_presets_exist_with_expected_policies():
    by_key = {p[0]: p for p in BUILTIN_PRESETS}
    assert all(k in by_key for k in NEW_KEYS)
    pick2 = by_key["msq-pick-2-correct-minus-incorrect"]
    definition = {**OPTIONS_ABCD, "max_selections": 2}
    # a, c correct: both -> 4; one correct + one wrong -> 2 - 1 = 1; two wrong -> clamp at 0
    scores = {sel: str(api.grade("msq", definition, KEY_AC, pick2[3], pick2[4], {"selected": list(sel)}).score)
              for sel in ("ac", "ab", "bd", "a")}  # fmt: skip
    assert scores == {"ac": "4", "ab": "1", "bd": "0", "a": "2"}
    threshold = by_key["msq-threshold-example"]
    key3 = {"correct": ["a", "b", "c"]}
    got = {sel: str(api.grade("msq", OPTIONS_ABCD, key3, threshold[3], threshold[4], {"selected": list(sel)}).score)
           for sel in ("abc", "ab", "a", "abd", "d")}  # fmt: skip
    assert got == {"abc": "4", "ab": "2", "a": "1", "abd": "-1", "d": "-1"}
    groups = by_key["msq-groups-example"]
    assert str(api.grade("msq", OPTIONS_ABCD, KEY_AC, groups[3], groups[4], {"selected": ["a", "c"]}).score) == "3"
    sigfig = by_key["numerical-sigfig-4-0"]
    key = {"accepted": [{"type": "significant_figures", "value": "0.004050", "figures": 3}]}
    assert str(api.grade("numerical", {}, key, sigfig[3], sigfig[4], {"value": "0.00405"}).score) == "4"
    assert str(api.grade("numerical", {}, key, sigfig[3], sigfig[4], {"value": "0.004050"}).score) == "0"
