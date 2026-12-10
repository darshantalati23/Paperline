"""Content validation: errors must be actionable and located at the right file/question."""

import json

import pytest

from .helpers import CHOICE_DIR, Q_DIR, codes, dump, load, sample_files, upload_files

pytestmark = pytest.mark.django_db


def run(client, files):
    resp = upload_files(client, files)
    assert resp.status_code == 201
    return resp.json()


def errors_for(body, code):
    return [e for e in body["report"]["errors"] if e["code"] == code]


def test_malformed_json_reports_position(admin_client):
    files = sample_files()
    files[f"{Q_DIR}/question.json"] = '{"id": "x", "order": 1,'
    body = run(admin_client, files)
    err = errors_for(body, "invalid_json")[0]
    assert err["path"] == f"{Q_DIR}/question.json"
    assert "line" in err["message"]


def test_duplicate_json_keys_rejected(admin_client):
    files = sample_files()
    files[f"{Q_DIR}/question.json"] = files[f"{Q_DIR}/question.json"].replace('"order": 1,', '"order": 1, "order": 2,', 1)
    assert errors_for(run(admin_client, files), "invalid_json")


def test_missing_question_md(admin_client):
    files = sample_files()
    del files[f"{Q_DIR}/question.md"]
    err = errors_for(run(admin_client, files), "missing_file")[0]
    assert err["path"] == f"{Q_DIR}/question.md"
    assert err["question_id"] == "phys-vt-graph"


def test_missing_solution_is_a_warning(admin_client):
    files = sample_files()
    del files[f"{Q_DIR}/solution.md"]
    del files[f"{Q_DIR}/assets/vt-graph-areas.png"]
    body = run(admin_client, files)
    assert body["status"] == "valid"
    assert any(w["code"] == "missing_solution" and w["question_id"] == "phys-vt-graph" for w in body["report"]["warnings"])


def test_unknown_preset(admin_client):
    files = sample_files()
    doc = load(files, f"{Q_DIR}/question.json")
    doc["preset"] = "no-such-preset@1"
    dump(files, f"{Q_DIR}/question.json", doc)
    err = errors_for(run(admin_client, files), "unknown_preset")[0]
    assert err["question_id"] == "phys-vt-graph"
    assert "no-such-preset@1" in err["message"]


def test_bad_answer_key_is_located_at_the_question(admin_client):
    files = sample_files()
    doc = load(files, f"{Q_DIR}/question.json")
    doc["answer_key"] = {"correct": ["e"]}
    dump(files, f"{Q_DIR}/question.json", doc)
    body = run(admin_client, files)
    assert body["status"] == "invalid"
    err = next(e for e in body["report"]["errors"] if e.get("question_id") == "phys-vt-graph")
    assert err["path"] == f"{Q_DIR}/question.json"
    assert err["field"].startswith("answer_key")
    assert "e" in err["message"]


def test_unknown_field_and_wrong_type_are_reported(admin_client):
    files = sample_files()
    doc = load(files, f"{CHOICE_DIR}/001-energy/question.json")
    doc["anwser_key"] = {}
    doc["difficulty"] = "impossible"
    dump(files, f"{CHOICE_DIR}/001-energy/question.json", doc)
    body = run(admin_client, files)
    fields = {e["field"] for e in errors_for(body, "schema_invalid")}
    assert {"anwser_key", "difficulty"} <= fields


def test_unknown_question_type(admin_client):
    files = sample_files()
    doc = load(files, f"{Q_DIR}/question.json")
    doc["type"] = "essay"
    dump(files, f"{Q_DIR}/question.json", doc)
    assert any(e["field"] == "type" for e in errors_for(run(admin_client, files), "schema_invalid"))


def test_duplicate_question_ids(admin_client):
    files = sample_files()
    doc = load(files, f"{CHOICE_DIR}/001-energy/question.json")
    doc["id"] = "phys-vt-graph"
    dump(files, f"{CHOICE_DIR}/001-energy/question.json", doc)
    err = errors_for(run(admin_client, files), "duplicate_id")[0]
    assert "phys-vt-graph" in err["message"]


def test_duplicate_orders(admin_client):
    files = sample_files()
    doc = load(files, f"{CHOICE_DIR}/002-circular-motion/question.json")
    doc["order"] = 1
    dump(files, f"{CHOICE_DIR}/002-circular-motion/question.json", doc)
    assert errors_for(run(admin_client, files), "duplicate_order")


def test_folder_number_disagreeing_with_order_warns(admin_client):
    files = sample_files()
    doc = load(files, f"{CHOICE_DIR}/003-volt/question.json")
    doc["order"] = 7
    dump(files, f"{CHOICE_DIR}/003-volt/question.json", doc)
    body = run(admin_client, files)
    assert body["status"] == "valid"
    assert "folder_order_mismatch" in codes(body["report"]["warnings"])


def test_missing_and_external_images(admin_client):
    files = sample_files()
    files[f"{Q_DIR}/question.md"] += "\n![gone](assets/nope.png)\n![web](https://example.com/x.png)\n![inline](data:image/png;base64,AAAA)\n"
    body = run(admin_client, files)
    assert errors_for(body, "missing_asset")
    assert len(errors_for(body, "external_image")) == 2


def test_unused_asset_is_a_warning(admin_client):
    files = sample_files()
    files[f"{CHOICE_DIR}/001-energy/assets/spare.png"] = files[f"{Q_DIR}/assets/vt-graph.png"]
    body = run(admin_client, files)
    assert body["status"] == "valid"
    assert any(w["code"] == "unused_asset" and w["path"].endswith("spare.png") for w in body["report"]["warnings"])


def test_images_in_option_markdown_are_resolved(admin_client):
    files = sample_files()
    d = f"{CHOICE_DIR}/001-energy"
    doc = load(files, f"{d}/question.json")
    doc["definition"]["options"][0]["content_md"] = "![a](assets/opt.png)"
    dump(files, f"{d}/question.json", doc)
    files[f"{d}/assets/opt.png"] = files[f"{Q_DIR}/assets/vt-graph.png"]
    assert upload_files(admin_client, files).json()["status"] == "valid"


def test_bad_layout(admin_client):
    files = sample_files()
    files["question.md"] = "stray"
    files["09-empty/readme.md"] = "x"
    body = run(admin_client, files)
    assert errors_for(body, "misplaced_file")
    assert errors_for(body, "file_not_allowed") or errors_for(body, "missing_marker")


def test_question_cannot_contain_question(admin_client):
    files = sample_files()
    inner = f"{Q_DIR}/001-inner"
    files[f"{inner}/question.json"] = files[f"{Q_DIR}/question.json"]
    files[f"{inner}/question.md"] = "x"
    assert errors_for(run(admin_client, files), "invalid_nesting")


def test_missing_exam_json(admin_client):
    files = sample_files()
    del files["exam.json"]
    assert errors_for(run(admin_client, files), "missing_file")[0]["path"] == "exam.json"


def test_unsupported_format_version(admin_client):
    files = sample_files()
    doc = load(files, "exam.json")
    doc["format_version"] = "2.0"
    dump(files, "exam.json", doc)
    assert errors_for(run(admin_client, files), "unsupported_version")


def test_invalid_policies(admin_client):
    files = sample_files()
    doc = load(files, "exam.json")
    doc["policies"] = {"navigation": {"mode": "teleport"}}
    dump(files, "exam.json", doc)
    assert any(e["field"].startswith("policies") for e in errors_for(run(admin_client, files), "schema_invalid"))


def test_incomplete_timing_is_only_a_warning(admin_client):
    files = sample_files()
    doc = load(files, "exam.json")
    doc["timing"] = {"mode": "window"}
    dump(files, "exam.json", doc)
    body = run(admin_client, files)
    assert body["status"] == "valid"
    assert any(w["code"].startswith("timing_") for w in body["report"]["warnings"])


def test_preset_defined_in_archive_is_validated(admin_client):
    files = sample_files()
    doc = json.loads(files["presets.json"])
    doc["presets"][0]["params"] = {"correct": "not a number"}
    files["presets.json"] = json.dumps(doc)
    body = run(admin_client, files)
    assert any(e["path"] == "presets.json" for e in body["report"]["errors"])
    assert errors_for(body, "unknown_preset")  # its questions can no longer resolve it


def test_summary_counts(admin_client):
    summary = run(admin_client, sample_files())["summary"]
    assert summary["questions"] == 21 and summary["groups"] == 1
    assert summary["sections"] == 4 and summary["subsections"] == 4
    assert set(summary["by_type"]) == {"mcq", "msq", "true_false", "numerical", "text", "matching", "ordering", "multi_numerical"}
    assert summary["presets_new"] == 1 and summary["presets_conflicting"] == 0
