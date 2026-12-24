"""서버를 껐다 켰을 때 (store.py). 담당: C

같은 SQLite 파일로 LeaveService를 새로 만들어 '다시 켠 서버'를 흉내 냅니다.
가짜 도구는 그대로 넘겨, 외부 서비스는 서버와 상관없이 남아 있는 것처럼 둡니다.
"""

import pytest

from leave.service import LeaveService, NotWaitingError
from leave.store import RunStore, StoreModeError
from leave.tools.base import ToolError
from leave.tools.fake import fake_extractor, fake_tools

PAYLOAD = {"event_id": "e-restart", "employee": "kim", "text": "2027-01-04부터 2027-01-05까지 쉬겠습니다"}


@pytest.fixture
def db(tmp_path):
    return tmp_path / "leave.sqlite"


def restart(tools, db):
    return LeaveService(tools, fake_extractor, store=RunStore(db))


def test_waiting_request_can_be_approved_after_restart(db):
    tools = fake_tools()
    first = restart(tools, db).submit(PAYLOAD)
    assert first["status"] == "WAITING_APPROVAL"

    service = restart(tools, db)  # 서버를 다시 켬
    assert service.get(first["run_id"])["status"] == "WAITING_APPROVAL"
    assert service.pending(first["run_id"]) is not None

    done = service.decide(first["run_id"], True, "manager")
    assert done["status"] == "SUCCEEDED"
    assert len(tools.calendar.events) == 1
    assert tools.ledger.get_balance("kim") == 13


def test_same_event_after_restart_is_not_run_again(db):
    tools = fake_tools()
    service = restart(tools, db)
    first = service.submit(PAYLOAD)
    service.decide(first["run_id"], True, "manager")

    again = restart(tools, db).submit(PAYLOAD)
    assert again["run_id"] == first["run_id"]
    assert again["status"] == "SUCCEEDED"
    assert len(tools.calendar.events) == 1
    assert tools.ledger.get_balance("kim") == 13
    assert len(tools.notify.messages) == 1


def test_list_keeps_order_after_restart(db):
    tools = fake_tools()
    service = restart(tools, db)
    ids = [service.submit({**PAYLOAD, "event_id": f"e-{n}"})["run_id"] for n in range(3)]
    assert restart(tools, db).run_ids == ids


def test_request_cut_before_waiting_is_resumed_with_the_same_number(db):
    # 신청 번호를 기억한 직후 서버가 꺼져 실행 기록이 없는 경우
    RunStore(db).add("cut-run", "e-cut")
    state = restart(fake_tools(), db).submit({**PAYLOAD, "event_id": "e-cut"})
    assert state["run_id"] == "cut-run"
    assert state["status"] == "WAITING_APPROVAL"


def test_decided_request_cannot_be_decided_again_after_restart(db):
    tools = fake_tools()
    service = restart(tools, db)
    run_id = service.submit(PAYLOAD)["run_id"]
    service.decide(run_id, False, "manager")

    with pytest.raises(NotWaitingError):
        restart(tools, db).decide(run_id, True, "manager")
    assert len(tools.calendar.events) == 0


def test_fake_store_is_not_opened_for_real_services(db):
    RunStore(db, mode="fake")
    with pytest.raises(StoreModeError):
        RunStore(db, mode="real")


def test_without_a_file_nothing_is_kept():
    tools = fake_tools()
    first = LeaveService(tools, fake_extractor).submit(PAYLOAD)
    service = LeaveService(tools, fake_extractor)
    assert service.get(first["run_id"]) == {}
    assert service.run_ids == []


# ---- 실행 중에 꺼진 신청 (LeaveService.recover) ----


class Crash(Exception):
    """서버가 꺼진 것을 흉내 냅니다. ToolError가 아니라 흐름이 잡지 못하고 그대로 멈춥니다."""


def crash_at(tools, target, method, after_call):
    """target.method를 부르는 중에 꺼지게 합니다. after_call이면 실제로 처리한 뒤 꺼집니다."""
    obj = getattr(tools, target)
    original = getattr(obj, method)

    def crashing(*args):
        setattr(obj, method, original)  # 한 번만
        if after_call:
            original(*args)
        raise Crash(f"{target}.{method} 중에 꺼짐")

    setattr(obj, method, crashing)


def approve_until_crash(tools, db):
    service = restart(tools, db)
    run_id = service.submit(PAYLOAD)["run_id"]
    with pytest.raises(Crash):
        service.decide(run_id, True, "manager")
    return run_id


@pytest.mark.parametrize("after_call", [True, False], ids=["등록하고 꺼짐", "등록 전에 꺼짐"])
def test_cut_while_adding_calendar_is_finished_once(db, after_call):
    tools = fake_tools()
    crash_at(tools, "calendar", "create_event", after_call)
    run_id = approve_until_crash(tools, db)
    assert restart(tools, db).get(run_id)["status"] == "EXECUTING"

    results = restart(tools, db).recover()
    assert results == [(run_id, "add_calendar", "SUCCEEDED")]
    assert len(tools.calendar.events) == 1
    assert tools.ledger.get_balance("kim") == 13
    assert len(tools.notify.messages) == 1


def test_cut_after_deducting_does_not_deduct_twice(db):
    tools = fake_tools()
    crash_at(tools, "ledger", "deduct", after_call=True)
    run_id = approve_until_crash(tools, db)

    assert restart(tools, db).recover() == [(run_id, "deduct_leave", "SUCCEEDED")]
    assert tools.ledger.get_balance("kim") == 13  # 15 - 2, 두 번 빼면 11
    assert len(tools.notify.messages) == 1


def test_cut_while_notifying_is_not_sent_again(db):
    tools = fake_tools()
    crash_at(tools, "notify", "send", after_call=True)
    run_id = approve_until_crash(tools, db)

    service = restart(tools, db)
    assert service.recover() == [(run_id, "notify", "MANUAL_REQUIRED")]
    assert len(tools.notify.messages) == 1
    state = service.get(run_id)
    assert "Slack" in state["error"] and "남은 일" in state["error"]
    assert tools.ledger.get_balance("kim") == 13  # 휴가는 유지


def test_cut_and_lookup_fails_goes_to_compensation(db):
    tools = fake_tools()
    crash_at(tools, "calendar", "create_event", after_call=True)
    run_id = approve_until_crash(tools, db)

    def broken_find(run_id):
        raise ToolError("Google Calendar GET: 503")

    tools.calendar.find_event = broken_find
    (result,) = restart(tools, db).recover()
    # 일정을 확인할 수 없으니 성공으로 두지 않고, 되돌리기도 확인을 못 해 사람에게 넘깁니다.
    assert result == (run_id, "add_calendar", "MANUAL_REQUIRED")
    assert tools.ledger.get_balance("kim") == 15


def test_cut_before_waiting_is_brought_to_waiting(db):
    # 신청 번호를 기억하고 LLM을 부르는 중에 서버가 꺼진 경우. 프로그램이 통째로 꺼지면 오류 처리 코드도 돌지 않습니다.
    tools = fake_tools()

    def crashing_llm(text):
        raise Crash("LLM 호출 중에 꺼짐")

    cut = LeaveService(tools, crashing_llm, store=RunStore(db))
    cut.store.add("cut-run", PAYLOAD["event_id"])
    with pytest.raises(Crash):
        cut._run("cut-run", PAYLOAD)

    service = restart(tools, db)
    assert service.recover() == [("cut-run", "plan", "WAITING_APPROVAL")]
    assert service.submit(PAYLOAD)["run_id"] == "cut-run"  # 같은 신청이 다시 와도 한 건
    assert service.decide("cut-run", True, "manager")["status"] == "SUCCEEDED"


def test_unexpected_error_leaves_nothing_to_revive(db):
    # 프로그램은 살아 있고 예상하지 못한 오류만 난 경우: 기록을 지워, 다시 켤 때 되살아나 두 건이 되지 않게 합니다.
    tools = fake_tools()

    def crashing_llm(text):
        raise Crash("예상하지 못한 오류")

    with pytest.raises(Crash):
        LeaveService(tools, crashing_llm, store=RunStore(db)).submit(PAYLOAD)

    service = restart(tools, db)
    assert service.recover() == []
    assert service.run_ids == []
    assert service.submit(PAYLOAD)["status"] == "WAITING_APPROVAL"
    assert len(service.run_ids) == 1


def test_nothing_to_recover_when_all_finished_or_waiting(db):
    tools = fake_tools()
    service = restart(tools, db)
    service.submit(PAYLOAD)
    done = service.submit({**PAYLOAD, "event_id": "e-2"})
    service.decide(done["run_id"], True, "manager")
    assert restart(tools, db).recover() == []


def test_resend_continues_a_request_cut_while_ai_reads(db):
    # AI가 읽는 중에 꺼져 VALIDATED에 멈춘 신청. 다시 켤 때 recover를 거치지 않아도, 같은 신청이 다시 오면 이어 갑니다.
    tools = fake_tools()

    def crashing_llm(text):
        raise Crash("AI가 읽는 중에 꺼짐")

    cut = LeaveService(tools, crashing_llm, store=RunStore(db))
    cut.store.add("cut-run", PAYLOAD["event_id"])
    with pytest.raises(Crash):
        cut._run("cut-run", PAYLOAD)
    assert restart(tools, db).get("cut-run")["status"] == "VALIDATED"

    state = restart(tools, db).submit(PAYLOAD)
    assert (state["run_id"], state["status"]) == ("cut-run", "WAITING_APPROVAL")


def test_resend_does_not_start_a_request_stuck_while_executing(db):
    # 승인 뒤 처리 중에 멈춘 신청은 같은 신청이 다시 와도 실행하지 않습니다. 서버를 켤 때 recover가 조회부터 해서 이어 갑니다.
    tools = fake_tools()
    crash_at(tools, "ledger", "deduct", after_call=True)
    approve_until_crash(tools, db)

    state = restart(tools, db).submit(PAYLOAD)
    assert state["status"] == "EXECUTING"
    assert tools.ledger.get_balance("kim") == 13
    assert len(tools.notify.messages) == 0
