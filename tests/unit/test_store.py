import json
import os

import pytest

from registrar_agent.audit.logger import AuditLog
from registrar_agent.database.store import JsonStore
from registrar_agent.shared.models import Role, User


def test_record_round_trips_with_schema_version(tmp_path):
    store = JsonStore(tmp_path)
    store.put("courses", "CS 101", {"code": "CS 101", "credits": 3})
    assert store.get("courses", "CS 101") == {"schema_version": 1, "code": "CS 101", "credits": 3}
    assert (tmp_path / "courses" / "CS_101.json").exists()
    assert store.all("courses") == [store.get("courses", "CS 101")]


@pytest.mark.parametrize("key", ["../etc/passwd", "a/b", "", "..", "S1001;rm"])
def test_unsafe_keys_are_rejected(tmp_path, key):
    store = JsonStore(tmp_path)
    assert store.get("students", key) is None
    with pytest.raises(KeyError):
        store.put("students", key, {})


def test_failed_write_leaves_old_file_intact(tmp_path, monkeypatch):
    store = JsonStore(tmp_path)
    store.put("students", "S1", {"name": "old"})

    def crash(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", crash)
    with pytest.raises(OSError):
        store.put("students", "S1", {"name": "new"})
    assert store.get("students", "S1")["name"] == "old"
    assert list((tmp_path / "students").glob("*.tmp")) == []


def test_audit_log_is_append_only_jsonl(tmp_path):
    store = JsonStore(tmp_path)
    audit = AuditLog(store)
    actor = User("A1", Role.ADMIN, "a")
    for n in range(3):
        audit.record(actor=actor, agent="x", tool=f"t{n}", student_id="S1", outcome="success",
                     basis="b", detail="d")
    lines = (tmp_path / "audit.jsonl").read_text().splitlines()
    assert [json.loads(line)["tool"] for line in lines] == ["t0", "t1", "t2"]
    assert [e["tool"] for e in audit.recent()] == ["t2", "t1", "t0"]
    assert not any(hasattr(audit, name) for name in ("update", "delete", "edit"))


def test_reseeding_clears_staff_tickets(tmp_path):
    from registrar_agent.database.seed import seed_database
    store = seed_database(tmp_path)
    store.put("handoffs", "help-old", {"id": "help-old"})
    seed_database(tmp_path)
    assert store.all("handoffs") == []
