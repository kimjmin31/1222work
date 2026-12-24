"""감사로그. 담당: A

신청 번호 하나로 접수부터 끝까지 따라갈 수 있는지, 그리고 남기면 안 되는 것이
섞여 들어가지 않는지를 봅니다.
"""

import json

import pytest
from fastapi.testclient import TestClient

from leave.api import create_app
from leave.audit import AuditLog, NullAudit, audit_from_env, mask
from leave.audit import note_retry
from leave.faults import Faults, with_faults
from leave.retry import with_retry
from leave.service import LeaveService, NotWaitingError
from leave.store import RunStore
from leave.tools.base import ToolError
from leave.tools.fake import fake_extractor, fake_tools


PAYLOAD = {"event_id": "e-1", "employee": "kim", "text": "2027-01-04부터 2027-01-05까지 개인 사정으로 쉬겠습니다"}


class Crash(Exception):
    """서버가 꺼진 것을 흉내 냅니다 (tests/test_restart.py와 같은 방법)."""


def crash_at(tools, target, method):
    """처리는 끝내고 기록하기 전에 꺼지게 합니다. 한 번만."""
    obj = getattr(tools, target)
    original = getattr(obj, method)

    def crashing(*args):
        setattr(obj, method, original)
        original(*args)
        raise Crash(f"{target}.{method} 중에 꺼짐")

    setattr(obj, method, crashing)


@pytest.fixture
def db(tmp_path):
    return str(tmp_path / "leave.sqlite")


@pytest.fixture
def audit(tmp_path):
    return AuditLog(tmp_path / "audit.jsonl")


@pytest.fixture
def tools():
    return fake_tools()


@pytest.fixture
def service(tools, audit):
    return LeaveService(tools, fake_extractor, audit=audit)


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
    service = LeaveService(with_faults(tools, Faults(frozenset({"ledger_deduct"}))), fake_extractor, audit=audit)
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
    service = LeaveService(fake_tools(), fake_extractor, audit=audit)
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


# ---- 로그에 이름과 신청 문장이 남지 않는다 (팀 리뷰에서 지적된 세 경우) ----

SECRETS = ("kim", "개인 사정", "가족 여행")


def written(tmp_path):
    return (tmp_path / "audit.jsonl").read_text(encoding="utf-8")


def assert_nothing_leaked(tmp_path, *extra):
    text = written(tmp_path)
    for secret in SECRETS + extra:
        assert secret not in text, f"감사로그에 {secret!r}가 남았습니다"


def test_missing_event_id_does_not_leak_the_request(tmp_path, audit):
    """받은 값을 그대로 적으면 pydantic 오류에 이름과 신청 문장이 통째로 들어갑니다."""
    service = LeaveService(fake_tools(), fake_extractor, audit=audit)
    state = service.submit({"employee": "kim", "text": "2027-01-04부터 개인 사정으로 쉬겠습니다"})

    assert state["status"] == "FAILED"
    assert_nothing_leaked(tmp_path)
    failed = [line for line in audit.lines() if line["node"] == "validate"][0]
    assert failed["error"] == "event_id: missing"  # 칸 이름과 오류 종류만


def test_unknown_employee_error_is_masked(tmp_path, audit):
    """외부 도구가 돌려준 문구에 직원 이름이 섞여 옵니다."""
    service = LeaveService(fake_tools(), fake_extractor, audit=audit)
    state = service.submit({"event_id": "e-2", "employee": "kimchi", "text": "2027-01-04부터 2027-01-05까지"})

    assert state["status"] == "FAILED"
    assert_nothing_leaked(tmp_path, "kimchi")
    failed = [line for line in audit.lines() if line["error"] and line["node"] == "plan"]
    assert failed and "k**" in failed[0]["error"]


def test_llm_output_is_never_logged(tmp_path, audit):
    """AI가 날짜 자리에 넣은 글에는 사유가 섞일 수 있습니다."""

    def broken(text):
        raise ValueError("start: '가족 여행 때문에 다음 주쯤'은 날짜가 아닙니다")

    service = LeaveService(fake_tools(), broken, audit=audit)
    state = service.submit({"event_id": "e-3", "employee": "kim", "text": "가족 여행으로 쉬겠습니다"})

    assert state["status"] == "FAILED"
    assert_nothing_leaked(tmp_path, "날짜가 아닙니다")
    plan = [line for line in audit.lines() if line["node"] == "plan"][0]
    assert plan["error"] == "llm: 추출 실패"
    assert state["error"] != plan["error"]  # 승인 화면에는 원문이 그대로 남습니다


# ---- 빠져 있던 기록 ----


def test_tool_retries_are_counted(tmp_path, audit):
    """C의 with_retry(on_retry=...)가 셉니다. AI 호출만이 아니라 도구 재시도도 줄에 남아야 합니다."""
    tools = fake_tools()
    wrapped = with_retry(with_faults(tools, Faults(frozenset({"calendar_timeout"}))), sleep=lambda _: None, on_retry=note_retry)
    service = LeaveService(wrapped, fake_extractor, audit=audit)
    run_id = service.submit(PAYLOAD)["run_id"]
    service.decide(run_id, approved=True, approver="manager")

    calendar = [line for line in audit.lines(run_id) if line["node"] == "add_calendar"][0]
    assert calendar["retries"] >= 1
    # 재시도가 없던 단계는 0으로 남습니다
    assert [line for line in audit.lines(run_id) if line["node"] == "deduct_leave"][0]["retries"] == 0


def test_recover_after_a_crash_while_notifying_leaves_a_line(tmp_path, audit, db):
    """알림 중에 꺼진 신청은 단계를 건너뛰고 상태만 바뀝니다. 그래도 한 줄은 남아야 합니다."""
    tools = fake_tools()
    crash_at(tools, "notify", "send")
    service = LeaveService(tools, fake_extractor, RunStore(db), audit=audit)
    run_id = service.submit(PAYLOAD)["run_id"]
    with pytest.raises(Crash):
        service.decide(run_id, approved=True, approver="manager")

    again = LeaveService(tools, fake_extractor, RunStore(db), audit=audit)  # 서버를 다시 켬
    assert again.recover() == [(run_id, "notify", "MANUAL_REQUIRED")]

    recovered = [line for line in audit.lines(run_id) if line["node"] == "recover"]
    assert len(recovered) == 1
    assert recovered[0]["action"] == "notify"
    assert recovered[0]["to"] == "MANUAL_REQUIRED"
    assert recovered[0]["ok"] is False
    assert_nothing_leaked(tmp_path)


@pytest.mark.parametrize(
    "errors, retries",
    [
        (["Airtable PATCH: 503"], 1),
        (["Airtable PATCH: 503"] * 3, 2),  # 세 번 부르고 포기: 다시 부른 것은 두 번
        (["Airtable PATCH: 422"], 0),  # 다시 시도하지 않는 오류
    ],
    ids=["한 번 뒤 성공", "끝까지 실패", "바로 중단"],
)
def test_giving_up_is_not_counted_as_a_retry(tools, audit, errors, retries):
    original, left = tools.ledger.deduct, list(errors)

    def deduct(*args):
        if left:
            raise ToolError(left.pop(0))
        original(*args)

    tools.ledger.deduct = deduct
    service = LeaveService(with_retry(tools, sleep=lambda _: None, on_retry=note_retry), fake_extractor, audit=audit)
    run_id = service.submit(PAYLOAD)["run_id"]
    service.decide(run_id, approved=True, approver="manager")
    assert [line["retries"] for line in audit.lines(run_id) if line["node"] == "deduct_leave"] == [retries]


@pytest.mark.parametrize("employee", [123, ["honggildong"], {"name": "honggildong"}], ids=["숫자", "목록", "객체"])
def test_employee_that_is_not_text_fails_without_leaking(tmp_path, service, audit, employee):
    state = service.submit({**PAYLOAD, "employee": employee})
    assert state["status"] == "FAILED"
    assert nodes(audit, state["run_id"]) == ["submit", "validate"]
    assert_nothing_leaked(tmp_path, "honggildong")


def test_wrong_token_approval_is_recorded(service, audit):
    client = TestClient(create_app(service, "manager", "right-token"))
    run_id = service.submit(PAYLOAD)["run_id"]
    headers = {"Authorization": "Bearer wrong-token"}
    assert client.post(f"/requests/{run_id}/decision", json={"approved": True}, headers=headers).status_code == 401
    assert client.post("/requests/none/decision", json={"approved": True}, headers=headers).status_code == 401

    (line,) = [line for line in audit.lines() if line["node"] == "decide"]  # 없는 신청 번호는 남기지 않습니다
    assert (line["run_id"], line["ok"], line["approver"]) == (run_id, False, None)
    assert "wrong-token" not in json.dumps(audit.lines())


def test_request_continues_when_the_log_cannot_be_written(service, audit, capsys, monkeypatch):
    # 파일이 잠겨도 이미 시작한 휴가 처리를 중간에 멈추지 않습니다. 못 쓴 줄은 서버 화면에 남깁니다.
    run_id = service.submit(PAYLOAD)["run_id"]

    def locked(*args, **kwargs):
        raise PermissionError("다른 프로그램이 사용 중")

    monkeypatch.setattr("pathlib.Path.open", locked)
    assert service.decide(run_id, approved=True, approver="manager")["status"] == "SUCCEEDED"
    shown = capsys.readouterr().err
    assert run_id in shown and "deduct_leave" in shown and "kim" not in shown
