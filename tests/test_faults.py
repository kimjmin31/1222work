"""시험용 실패 장치. 담당: A

C가 T6~T8을 시험할 때 쓰는 장치라, 켜지 않았을 때 아무 일도 하지 않는 것과
실패 뒤 외부 상태가 어떻게 남는지를 함께 확인합니다.
"""

import pytest

from leave.faults import SPOTS, FaultConfigError, Faults, with_faults
from leave.service import LeaveService
from leave.tools.base import ToolError
from leave.tools.fake import fake_extractor, fake_tools

PAYLOAD = {"event_id": "e-1", "employee": "kim", "text": "2027-01-04부터 2027-01-05까지 쉬겠습니다"}


def faults_at(*spots, mode="once"):
    return Faults(frozenset(spots), mode)


def approved_with(faults):
    """실패 장치를 씌운 도구로 신청하고 승인까지 갑니다."""
    tools = fake_tools()
    service = LeaveService(with_faults(tools, faults), fake_extractor)
    state = service.submit(PAYLOAD)
    return service.decide(state["run_id"], approved=True, approver="manager"), tools


# 꺼져 있을 때

def test_default_is_off():
    faults = Faults()
    assert not faults.on
    assert faults.describe() == "실패 장치: 꺼짐"


@pytest.mark.parametrize("environ", [{}, {"FAULT_AT": ""}, {"FAULT_AT": " , "}, {"FAULT_AT": "", "FAULT_MODE": ""}])
def test_env_without_spots_is_off(environ):
    assert not Faults.from_env(environ).on


def test_off_returns_the_same_tools():
    tools = fake_tools()
    assert with_faults(tools, Faults()) is tools


def test_off_changes_nothing(monkeypatch):
    monkeypatch.delenv("FAULT_AT", raising=False)
    state, tools = approved_with(Faults.from_env({}))
    assert state["status"] == "SUCCEEDED"
    assert tools.ledger.get_balance("kim") == 13
    assert len(tools.calendar.events) == 1


# 설정 읽기

def test_env_reads_spots_and_mode():
    faults = Faults.from_env({"FAULT_AT": " ledger_deduct , calendar_delete ", "FAULT_MODE": " always "})
    assert faults.spots == frozenset({"ledger_deduct", "calendar_delete"})
    assert faults.mode == "always"


@pytest.mark.parametrize(
    "environ", [{"FAULT_AT": "없는_지점"}, {"FAULT_AT": "ledger_deduct", "FAULT_MODE": "twice"}]
)
def test_wrong_setting_stops_before_starting(environ):
    with pytest.raises(FaultConfigError):
        Faults.from_env(environ)


def test_describe_names_every_spot_that_is_on():
    described = faults_at(*SPOTS).describe()
    assert all(spot in described for spot in SPOTS)


# 고른 곳에서만 실패

def test_deduct_fails_without_deducting():
    state, tools = approved_with(faults_at("ledger_deduct"))
    assert state["completed_steps"] == ["calendar"]
    assert "ledger" in state["error"]
    assert tools.ledger.get_balance("kim") == 15  # 차감 전에 실패해야 T7이 성립합니다
    assert not tools.ledger.is_deducted(state["run_id"])
    assert tools.notify.messages == []


def test_calendar_timeout_leaves_the_event_behind():
    # 흐름 전체로 보면 C의 되돌리기가 이 일정을 지우므로(재시도 없이는 COMPENSATED), 실패 장치만 따로 확인합니다.
    # 흐름 전체 결과는 tests/test_faults_retry.py의 T6에 있습니다.
    tools = fake_tools()
    calendar = with_faults(tools, faults_at("calendar_timeout")).calendar
    with pytest.raises(ToolError):
        calendar.create_event("r-1", "kim", "휴가", "2027-01-04", "2027-01-05", None)
    # 응답만 끊겼을 뿐 일정은 실제로 등록되어 있어야 T6을 시험할 수 있습니다.
    assert tools.calendar.find_event("r-1") is not None


def test_calendar_delete_fails_and_keeps_the_event():
    tools = fake_tools()
    calendar = with_faults(tools, faults_at("calendar_delete")).calendar
    event_id = calendar.create_event("r-1", "kim", "휴가", "2027-01-04", "2027-01-05", None)
    with pytest.raises(ToolError):
        calendar.delete_event(event_id)
    assert tools.calendar.find_event("r-1") == event_id


def test_other_spots_stay_quiet():
    tools = with_faults(fake_tools(), faults_at("ledger_deduct"))
    tools.calendar.create_event("r-1", "kim", "휴가", "2027-01-04", "2027-01-05", None)
    tools.notify.send("r-1", "알림")
    assert tools.calendar.find_event("r-1") is not None


# 한 번만 / 계속

def test_once_fails_only_the_first_call():
    tools = fake_tools()
    ledger = with_faults(tools, faults_at("ledger_deduct", mode="once")).ledger
    with pytest.raises(ToolError):
        ledger.deduct("r-1", "kim", 2)
    ledger.deduct("r-2", "kim", 2)
    assert tools.ledger.get_balance("kim") == 13


def test_always_keeps_failing():
    tools = fake_tools()
    ledger = with_faults(tools, faults_at("ledger_deduct", mode="always")).ledger
    for run_id in ("r-1", "r-2", "r-3"):
        with pytest.raises(ToolError):
            ledger.deduct(run_id, "kim", 2)
    assert tools.ledger.get_balance("kim") == 15


def test_example_env_does_not_switch_off_a_fault_set_in_the_terminal(monkeypatch):
    # .env가 환경 변수를 덮어쓰므로, 예시 파일에 빈 줄이 있으면 README의 명령이 듣지 않습니다.
    from pathlib import Path

    from dotenv import dotenv_values

    values = dotenv_values(Path(__file__).parent.parent / ".env.example")
    assert not {"FAULT_AT", "FAULT_MODE", "LEAVE_DB", "AUDIT_LOG_FILE"} & set(values)
