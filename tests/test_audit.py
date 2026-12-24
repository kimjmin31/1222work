"""감사로그. 담당: A

신청 번호 하나로 접수부터 끝까지 따라갈 수 있는지, 그리고 남기면 안 되는 것이
섞여 들어가지 않는지를 봅니다.
"""

import json

import pytest

from leave.audit import AuditLog, NullAudit, audit_from_env, mask
from leave.faults import Faults, with_faults
from leave.service import LeaveService, NotWaitingError
from leave.tools.fake import fake_extractor, fake_tools

PAYLOAD = {"event_id": "e-1", "employee": "kim", "text": "2027-01-04부터 2027-01-05까지 개인 사정으로 쉬겠습니다"}


@pytest.fixture
def audit(tmp_path):
    return AuditLog(tmp_path / "audit.jsonl")


@pytest.fixture
def tools():
    return fake_tools()


@pytest.fixture
def service(tools, audit):
    return LeaveService(tools, fake_extractor, audit)


def nodes(audit, run_id):
    return [line["node"] for line in audit.lines(run_id)]


# 한 신청을 끝까지 따라갈 수 있다

def test_one_run_id_covers_receipt_to_notify(service, audit):
    run_id = service.submit(PAYLOAD)["run_id"]
    state = service.decide(run_id, approved=True, approver="manager")

    assert nodes(audit, run_id) == [
        "submit", "validate", "plan", "request_approval",
        "wait_approval", "recheck_balance", "add_calendar", "deduct_leave", "verify", "notify",
    ]
    lines = {line["node"]: line for line in audit.lines(run_id)}
    assert lines["submit"]["event_id"] == "e-1"
    assert lines["wait_approval"]["approver"] == "manager"
    assert lines["wait_approval"]["decision"] == "approved"
    assert lines["add_calendar"]["external_id"] == state["calendar_event_id"]
    assert lines["notify"]["to"] == "SUCCEEDED"
    assert all(line["at"] for line in audit.lines(run_id))


def test_every_line_records_how_long_it_took(service, audit):
    run_id = service.submit(PAYLOAD)["run_id"]
    service.decide(run_id, approved=True, approver="manager")
    assert all(isinstance(line["ms"], int) for line in audit.lines(run_id) if line["node"] != "submit")


def test_rejection_is_recorded(service, audit):
    run_id = service.submit(PAYLOAD)["run_id"]
    service.decide(run_id, approved=False, approver="manager")
    wait = [line for line in audit.lines(run_id) if line["node"] == "wait_approval"][0]
    assert wait["decision"] == "rejected"
    assert wait["to"] == "REJECTED"


# 실패도 고쳐 쓰지 않고 새 줄로 쌓인다

def test_failure_adds_a_line_and_keeps_the_earlier_ones(tools, audit):
    service = LeaveService(with_faults(tools, Faults(frozenset({"ledger_deduct"}))), fake_extractor, audit)
    run_id = service.submit(PAYLOAD)["run_id"]
    service.decide(run_id, approved=True, approver="manager")

    lines = audit.lines(run_id)
    assert [line["node"] for line in lines][-2:] == ["deduct_leave", "compensate"]
    failed = [line for line in lines if line["node"] == "deduct_leave"][0]
    assert failed["ok"] is False and "ledger" in failed["error"]
    # 성공한 앞 단계는 그대로 남아 있어야 합니다
    assert [line for line in lines if line["node"] == "add_calendar"][0]["ok"] is True
    assert [line for line in lines if line["node"] == "compensate"][0]["compensation"]


def test_refused_approval_is_recorded(service, audit):
    run_id = service.submit(PAYLOAD)["run_id"]
    service.decide(run_id, approved=True, approver="manager")
    with pytest.raises(NotWaitingError):
        service.decide(run_id, approved=True, approver="manager")

    refused = [line for line in audit.lines(run_id) if line["node"] == "decide"]
    assert len(refused) == 1
    assert refused[0]["ok"] is False
    assert refused[0]["approver"] == "manager"


def test_resuming_does_not_duplicate_the_approval_line(service, audit):
    """wait_approval은 재개하면 처음부터 다시 실행됩니다. 줄은 한 번만 남아야 합니다."""
    run_id = service.submit(PAYLOAD)["run_id"]
    assert nodes(audit, run_id).count("wait_approval") == 0  # 멈춰 있는 동안에는 없고
    service.decide(run_id, approved=True, approver="manager")
    assert nodes(audit, run_id).count("wait_approval") == 1  # 재개한 뒤에 한 줄


# 남기면 안 되는 것

def test_name_is_masked_and_request_text_is_not_stored(service, audit, tmp_path):
    run_id = service.submit(PAYLOAD)["run_id"]
    service.decide(run_id, approved=True, approver="manager")

    written = (tmp_path / "audit.jsonl").read_text(encoding="utf-8")
    assert "kim" not in written
    assert "개인 사정" not in written  # 신청 문장과 사유는 남기지 않습니다
    assert all(line["target"] == "k**" for line in audit.lines(run_id) if line["target"])


def test_mask_hides_everything_after_the_first_letter():
    assert mask("kim") == "k**"
    assert mask("서종찬") == "서**"
    assert mask(None) is None and mask("") is None


def test_only_known_fields_are_written(service, tmp_path):
    audit = AuditLog(tmp_path / "audit.jsonl")
    service = LeaveService(fake_tools(), fake_extractor, audit)
    run_id = service.submit(PAYLOAD)["run_id"]
    service.decide(run_id, approved=True, approver="manager")
    for raw in (tmp_path / "audit.jsonl").read_text(encoding="utf-8").splitlines():
        assert set(json.loads(raw)) == set(
            "at run_id event_id node from to tool action target external_id ok ms retries "
            "approver decision error compensation".split()
        )


# 켜지 않았을 때

def test_without_a_log_nothing_breaks(tools):
    service = LeaveService(tools, fake_extractor)
    run_id = service.submit(PAYLOAD)["run_id"]
    assert service.decide(run_id, approved=True, approver="manager")["status"] == "SUCCEEDED"
    assert isinstance(service.audit, NullAudit)


def test_env_picks_the_file(tmp_path):
    assert audit_from_env({"AUDIT_LOG_FILE": str(tmp_path / "x.jsonl")}).path == tmp_path / "x.jsonl"
    assert audit_from_env({}).path.name == "audit.jsonl"
