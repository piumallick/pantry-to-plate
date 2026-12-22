from datetime import UTC, datetime, timedelta

import pytest

from pantry_agent.adapters.audit_report import audit_file, report
from pantry_agent.adapters.memory.audit import FileAuditLog, MemoryAuditLog
from pantry_agent.core import audit
from pantry_agent.core.audit import RETENTION, AuditEntry


def test_entries_are_kept_in_a_file_that_another_process_can_read(tmp_path):
    path = tmp_path / "audit.jsonl"
    FileAuditLog(path).record("a", audit.OVERRIDE_CONFIRMED, {"recipe": "rcp:x"})
    (entry,) = FileAuditLog(path).entries()
    assert (entry.customer_ref, entry.kind, entry.data) == (
        "a",
        audit.OVERRIDE_CONFIRMED,
        {"recipe": "rcp:x"},
    )


@pytest.mark.parametrize(
    "make", [lambda tmp: MemoryAuditLog(), lambda tmp: FileAuditLog(tmp / "a")]
)
def test_an_unknown_kind_is_refused(make, tmp_path):
    with pytest.raises(ValueError):
        make(tmp_path).record("a", "made_up", {})


@pytest.mark.parametrize(
    "make", [lambda tmp: MemoryAuditLog(), lambda tmp: FileAuditLog(tmp / "a")]
)
def test_unlinking_keeps_the_entries_under_an_anonymous_id(make, tmp_path):
    log = make(tmp_path)
    log.record("a", audit.OVERRIDE_CONFIRMED, {"recipe": "rcp:x"})
    log.record("a", audit.ADAPTED_PICKED, {"recipe": "rcp:y"})
    log.record("b", audit.OVERRIDE_DECLINED, {"recipe": "rcp:z"})
    log.unlink("a")
    assert log.entries(customer_ref="a") == []
    erased = [e for e in log.entries() if e.customer_ref.startswith("erased:")]
    assert [e.kind for e in erased] == [audit.OVERRIDE_CONFIRMED, audit.ADAPTED_PICKED]
    assert len({e.customer_ref for e in erased}) == 1  # one person, one anonymous id
    assert log.entries(customer_ref="b")


def test_each_erasure_gets_its_own_anonymous_id():
    log = MemoryAuditLog()
    log.record("a", audit.OVERRIDE_DECLINED, {})
    log.unlink("a")
    log.record("a", audit.OVERRIDE_DECLINED, {})  # the same person comes back
    log.unlink("a")
    assert len({e.customer_ref for e in log.entries()}) == 2


def test_entries_older_than_a_year_are_purged(tmp_path):
    path = tmp_path / "a"
    log = FileAuditLog(path)
    old = AuditEntry(
        at=datetime.now(UTC) - RETENTION - timedelta(days=1),
        customer_ref="a",
        kind=audit.OVERRIDE_DECLINED,
        data={},
    )
    path.write_text(old.model_dump_json() + "\n")
    log.record("a", audit.OVERRIDE_CONFIRMED, {})
    assert log.purge() == 1
    assert [e.kind for e in log.entries()] == [audit.OVERRIDE_CONFIRMED]


def test_the_report_lists_entries_and_shows_erased_people_as_such():
    log = MemoryAuditLog()
    log.record("customer-abcdefghij", audit.OVERRIDE_CONFIRMED, {"recipe": "rcp:x"})
    log.unlink("customer-abcdefghij")
    log.record("customer-zyxwvutsrq", audit.OVERRIDE_DECLINED, {"recipe": "rcp:y"})
    text = report(log.entries())
    assert (
        "erased:" in text and "customer-z" in text and "customer-zy" not in text.split("erased")[0]
    )
    assert "rcp:x" in text and "rcp:y" in text
    assert report([]) == "No entries."


def test_the_audit_file_can_be_moved():
    assert str(audit_file({})) == ".audit.jsonl"
    assert str(audit_file({"PANTRY_AUDIT_FILE": "/x/y"})) == "/x/y"
