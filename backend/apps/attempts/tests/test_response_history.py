"""Response history (V2 contract §3): every actual change is an event carrying the new payload."""

import pytest

from apps.integrity.models import AttemptEvent

from .fixtures import Console
from .helpers import v2_exam

pytestmark = pytest.mark.django_db


def events(c, *kinds):
    return list(AttemptEvent.objects.filter(attempt_id=c.attempt_id, kind__in=kinds or ["response_changed", "response_cleared"]).order_by("server_ts", "id"))


def test_each_change_records_payload_marked_flag_and_revision(admin, alice, clk):
    c = Console(alice, v2_exam(admin, clk))
    c.start()
    k = c  # noqa: F841
    key = c.state().data["paper"]["sequence"][0]
    assert c.answer(key, {"selected": "a"}).status_code == 200
    assert c.answer(key, {"selected": "b"}, base_revision=1, marked_for_review=True).status_code == 200
    assert c.answer(key, None, base_revision=2).status_code == 200
    changed = events(c)
    assert [e.kind for e in changed] == ["response_changed", "response_changed", "response_cleared"]
    assert [e.payload for e in changed] == [
        {"payload": {"selected": "a"}, "marked_for_review": False, "revision": 1},
        {"payload": {"selected": "b"}, "marked_for_review": True, "revision": 2},
        {"payload": None, "marked_for_review": True, "revision": 3},
    ]
    assert all(e.question_key == key for e in changed)


def test_unchanged_saves_and_review_only_changes_write_no_history(admin, alice, clk):
    c = Console(alice, v2_exam(admin, clk))
    c.start()
    key = c.state().data["paper"]["sequence"][0]
    c.answer(key, {"selected": "a"})
    assert c.answer(key, {"selected": "a"}, base_revision=1).status_code == 200  # same value, nothing changes
    flag = c.client.put(c.url(f"/responses/{key}"), {"marked_for_review": True, "base_revision": 1, "op_id": c.op()}, format="json", **c.headers())
    assert flag.status_code == 200 and flag.data["revision"] == 2  # review flag only (payload absent = unchanged)
    assert len(events(c)) == 1
    assert len(events(c, "review_changed")) == 1
    # a retried request (same op id) does not duplicate anything
    c.answer(key, {"selected": "b"}, base_revision=2, op_id="same-op")
    c.answer(key, {"selected": "b"}, base_revision=2, op_id="same-op")
    assert len(events(c)) == 2
