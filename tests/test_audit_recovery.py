"""C의 재시도, 같은 신청, 복구가 감사로그(audit.py, 담당 A)에 남는지. 담당: C"""

import pytest

from leave.audit import AuditLog
from leave.faults import Faults, with_faults
from leave.retry import audit_retries, with_retry
from leave.service import LeaveService
from leave.store import RunStore
from leave.tools.base import ToolError
from leave.tools.fake import fake_extractor, fake_tools

PAYLOAD = {"event_id": "e-audit", "employee": "kim", "text": "2027-01-04부터 2027-01-05까지 쉬겠습니다"}


@pytest.fixture
def audit(tmp_path):
    return AuditLog(tmp_path / "audit.jsonl")


def service_with(tools, audit, store=None, faults=Faults()):
    wrapped = with_retry(with_faults(tools, faults), sleep=lambda s: None, on_retry=audit_retries(audit))
    return LeaveService(wrapped, fake_extractor, audit, store)


def test_same_event_again_is_recorded_as_duplicate(audit):
    service = service_with(fake_tools(), audit)
    run_id = service.submit(PAYLOAD)["run_id"]
    service.submit(PAYLOAD)
    actions = [row["action"] for row in audit.lines(run_id) if row["node"] == "submit"]
    assert actions == ["submit", "duplicate"]


def test_retry_after_lost_response_is_recorded_with_the_run_id(audit):
    service = service_with(fake_tools(), audit, faults=Faults(frozenset({"calendar_timeout"})))
    run_id = service.submit(PAYLOAD)["run_id"]
    assert service.decide(run_id, True, "manager")["status"] == "SUCCEEDED"
    (retry,) = [row for row in audit.lines(run_id) if row["node"] == "retry"]
    assert (retry["tool"], retry["action"], retry["retries"], retry["ok"]) == ("calendar", "create_event", 1, False)
    assert "조회해 보니 이미 처리됨" in retry["error"]


def test_slack_not_resent_is_recorded_as_stopped(audit):
    tools = fake_tools()

    def lost(run_id, text):
        raise ToolError("Slack: ReadTimeout")

    tools.notify.send = lost
    service = service_with(tools, audit)
    run_id = service.submit(PAYLOAD)["run_id"]
    service.decide(run_id, True, "manager")
    (retry,) = [row for row in audit.lines(run_id) if row["node"] == "retry"]
    assert retry["tool"] == "notify" and retry["error"].endswith("중단")


def test_recovery_after_crash_is_recorded(audit, tmp_path):
    tools = fake_tools()
    db = tmp_path / "leave.sqlite"
    original = tools.ledger.deduct

    def deduct_then_crash(*args):
        tools.ledger.deduct = original
        original(*args)
        raise RuntimeError("서버 꺼짐")

    tools.ledger.deduct = deduct_then_crash
    first = service_with(tools, audit, RunStore(db))
    run_id = first.submit(PAYLOAD)["run_id"]
    with pytest.raises(RuntimeError):
        first.decide(run_id, True, "manager")

    assert service_with(tools, audit, RunStore(db)).recover() == [(run_id, "deduct_leave", "SUCCEEDED")]
    rows = audit.lines(run_id)
    (recover,) = [row for row in rows if row["node"] == "recover"]
    assert (recover["action"], recover["tool"], recover["ok"]) == ("deduct_leave:already_done", "ledger", True)
    assert rows[-1]["node"] == "notify" and rows[-1]["to"] == "SUCCEEDED"
    assert tools.ledger.get_balance("kim") == 13
