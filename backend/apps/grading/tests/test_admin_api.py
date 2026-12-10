"""Administrator preset API: permissions, creation, versioning, validation endpoint."""

import pytest
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.grading.models import GradingPreset, GradingPresetVersion

pytestmark = [pytest.mark.django_db, pytest.mark.urls("apps.grading.tests.urls")]

BASE = "/api/admin/grading/"
FIXED = {"correct": "4", "incorrect": "-1", "unanswered": "0"}


@pytest.fixture
def admin_client():
    user = User.objects.create_user("setter", password="pw-12345-xyz", role="admin")
    client = APIClient()
    client.force_login(user)
    return client


@pytest.fixture
def student_client():
    user = User.objects.create_user("learner", password="pw-12345-xyz", role="student")
    client = APIClient()
    client.force_login(user)
    return client


@pytest.mark.parametrize("path", ["strategies", "presets", "presets/mcq-4-1"])
def test_endpoints_require_admin(path, student_client):
    assert APIClient().get(BASE + path).status_code == 401
    response = student_client.get(BASE + path)
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "forbidden"


def test_write_endpoints_require_admin(student_client):
    assert student_client.post(BASE + "presets", {"key": "x"}, format="json").status_code == 403
    assert student_client.post(BASE + "validate", {}, format="json").status_code == 403
    assert APIClient().post(BASE + "presets/mcq-4-1/versions", {}, format="json").status_code == 401
    assert student_client.patch(BASE + "presets/mcq-4-1", {"name": "x"}, format="json").status_code == 403


def test_strategy_catalogue(admin_client):
    data = admin_client.get(BASE + "strategies").json()["strategies"]
    assert len(data) == 12
    fixed = next(s for s in data if s["key"] == "fixed")
    assert fixed["types"] == ["mcq", "true_false", "numerical", "text"]
    assert fixed["params_schema"]["properties"]["correct"] and fixed["defaults"]["correct"] == "4"


def test_list_and_get_presets(admin_client):
    presets = admin_client.get(BASE + "presets").json()["presets"]
    assert len(presets) == 27
    mcq = next(p for p in presets if p["key"] == "mcq-4-1")
    assert mcq["latest_version"] == 1 and mcq["usage_count"] == 0 and mcq["is_builtin"] is True
    version = mcq["versions"][0]
    assert version["strategy"] == "fixed" and version["params"]["correct"] == "4"
    assert version["summary"] == "+4 correct, −1 incorrect, 0 unanswered" and version["created_at"]
    assert admin_client.get(BASE + "presets/mcq-4-1").json()["key"] == "mcq-4-1"
    assert admin_client.get(BASE + "presets/nope").status_code == 404


def test_create_preset_and_duplicate_key(admin_client):
    body = {"key": "my-mcq", "name": "My MCQ", "description": "d", "strategy": "fixed", "params": FIXED, "notes": "first"}
    response = admin_client.post(BASE + "presets", body, format="json")
    assert response.status_code == 201
    data = response.json()
    assert data["latest_version"] == 1 and data["is_builtin"] is False and data["versions"][0]["notes"] == "first"
    again = admin_client.post(BASE + "presets", body, format="json")
    assert again.status_code == 409 and again.json()["error"]["code"] == "preset_exists"


def test_create_rejects_invalid_policy_with_issue_list(admin_client):
    body = {"key": "bad", "name": "Bad", "strategy": "fixed", "params": {"correct": "x"}}
    response = admin_client.post(BASE + "presets", body, format="json")
    assert response.status_code == 400
    error = response.json()["error"]
    assert error["code"] == "validation_error"
    assert error["details"]["issues"][0]["path"] == "params.correct"
    assert not GradingPreset.objects.filter(key="bad").exists()
    bad_key = admin_client.post(BASE + "presets", {"key": "Bad Key!", "name": "n", "strategy": "fixed", "params": FIXED}, format="json")
    assert bad_key.status_code == 400
    unknown = admin_client.post(BASE + "presets", {"key": "u", "name": "n", "strategy": "zzz", "params": {}}, format="json")
    assert unknown.json()["error"]["details"]["issues"][0]["code"] == "unknown_strategy"


def test_clone_from_copies_strategy_and_params(admin_client):
    response = admin_client.post(BASE + "presets", {"key": "jee-copy", "name": "JEE copy", "clone_from": "msq-jee-advanced@1"}, format="json")
    assert response.status_code == 201
    version = response.json()["versions"][0]
    assert version["strategy"] == "msq_subset_partial" and version["params"]["incorrect"] == "-2"
    missing = admin_client.post(BASE + "presets", {"key": "z", "name": "z", "clone_from": "nope@9"}, format="json")
    assert missing.status_code == 400


def test_new_version_never_changes_old_versions(admin_client):
    first = GradingPresetVersion.objects.get(preset__key="mcq-4-1", version=1)
    params = {"correct": "4", "incorrect": "-2", "unanswered": "0"}
    response = admin_client.post(BASE + "presets/mcq-4-1/versions", {"params": params, "notes": "harsher"}, format="json")
    assert response.status_code == 201  # built-in presets can be versioned too
    data = response.json()
    assert data["latest_version"] == 2
    assert [v["version"] for v in data["versions"]] == [1, 2]
    assert data["versions"][0]["params"]["incorrect"] == "-1"
    assert data["versions"][1]["params"]["incorrect"] == "-2" and data["versions"][1]["strategy"] == "fixed"
    first.refresh_from_db()
    assert first.params["incorrect"] == "-1"
    third = admin_client.post(BASE + "presets/mcq-4-1/versions", {"params": FIXED}, format="json").json()
    assert third["latest_version"] == 3


def test_new_version_validates_and_can_switch_strategy(admin_client):
    bad = admin_client.post(BASE + "presets/mcq-4-1/versions", {"params": {"correct": "oops"}}, format="json")
    assert bad.status_code == 400 and bad.json()["error"]["details"]["issues"]
    switched = admin_client.post(
        BASE + "presets/mcq-4-1/versions", {"strategy": "fractional_negative", "params": {"marks": "1", "negative_fraction": "1/3"}}, format="json"
    )
    assert switched.status_code == 201 and switched.json()["versions"][-1]["strategy"] == "fractional_negative"
    assert admin_client.post(BASE + "presets/nope/versions", {"params": FIXED}, format="json").status_code == 404


def test_patch_only_name_description_archived(admin_client):
    response = admin_client.patch(BASE + "presets/mcq-3-1", {"name": "Renamed", "archived": True}, format="json")
    assert response.status_code == 200 and response.json()["name"] == "Renamed" and response.json()["archived"] is True
    forbidden = admin_client.patch(BASE + "presets/mcq-3-1", {"params": {"correct": "9"}}, format="json")
    assert forbidden.status_code == 400
    archived_version = admin_client.post(BASE + "presets/mcq-3-1/versions", {"params": FIXED}, format="json")
    assert archived_version.status_code == 409 and archived_version.json()["error"]["code"] == "preset_archived"
    assert GradingPresetVersion.objects.filter(preset__key="mcq-3-1").count() == 1


def test_validate_defaults_to_four_option_msq_sample_with_16_row_truth_table(admin_client):
    body = {"strategy": "msq_subset_partial", "params": {"full": "4", "per_correct": "1", "incorrect": "-2"}}
    data = admin_client.post(BASE + "validate", body, format="json").json()
    assert data["issues"] == []
    assert data["bounds"] == {"min": "-2", "max": "4", "display_min": "-2", "display_max": "4"}
    assert data["summary"].startswith("+4 for all correct options")
    table = data["truth_table"]
    assert table["exhaustive"] is True and len(table["rows"]) == 16
    row = next(r for r in table["rows"] if r["selected"] == ["a", "c"])
    assert row["score"] == "4" and row["classification"] == "correct"


def test_validate_with_explicit_sample_and_fractions(admin_client):
    sample = {
        "type": "msq",
        "definition": {"options": [{"id": i, "content_md": i} for i in ("p", "q", "r")]},
        "answer_key": {"correct": ["p", "q"]},
    }
    body = {"strategy": "msq_proportional", "params": {"full": "1", "incorrect": "0"}, "sample": sample}
    data = admin_client.post(BASE + "validate", body, format="json").json()
    assert len(data["truth_table"]["rows"]) == 8
    row = next(r for r in data["truth_table"]["rows"] if r["selected"] == ["p"])
    assert row["score"] == "1/2" and row["display_score"] == "0.5"


def test_validate_reports_issues_and_withholds_results(admin_client):
    bad = {"strategy": "msq_rules", "params": {"rules": [], "min_score": "0", "max_score": "1"}}
    data = admin_client.post(BASE + "validate", bad, format="json").json()
    assert any(i["path"] == "params.default" for i in data["issues"])
    assert data["bounds"] is None and data["truth_table"] is None
    mismatch = {"strategy": "fixed", "params": FIXED, "sample": {"type": "msq", **{
        "definition": {"options": [{"id": "a", "content_md": "x"}, {"id": "b", "content_md": "y"}]}, "answer_key": {"correct": ["a"]}}}}
    data = admin_client.post(BASE + "validate", mismatch, format="json").json()
    assert any(i["code"] == "strategy_type_mismatch" for i in data["issues"])
    broken_sample = {"strategy": "msq_exact", "params": {"correct": "1"}, "sample": {"type": "msq", "definition": {"options": []}, "answer_key": {}}}
    data = admin_client.post(BASE + "validate", broken_sample, format="json").json()
    assert any(i["path"].startswith("sample.definition") for i in data["issues"])
    unknown = admin_client.post(BASE + "validate", {"strategy": "nope", "params": {}}, format="json").json()
    assert unknown["issues"][0]["code"] == "unknown_strategy"


def test_validate_non_msq_strategy_uses_matching_default_sample(admin_client):
    data = admin_client.post(BASE + "validate", {"strategy": "component", "params": {"mode": "per_component", "per_component": "1"}}, format="json").json()
    assert data["issues"] == [] and data["bounds"]["max"] == "2" and data["truth_table"] is None
    data = admin_client.post(BASE + "validate", {"strategy": "fractional_negative", "params": {"marks": "2", "negative_fraction": "1/3"}}, format="json").json()
    assert data["bounds"]["min"] == "-2/3" and data["bounds"]["display_min"] == "-0.67"
    assert len(data["truth_table"]["rows"]) == 5  # blank + 4 options
