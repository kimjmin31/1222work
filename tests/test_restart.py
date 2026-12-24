"""서버를 껐다 켰을 때 (store.py). 담당: C

같은 SQLite 파일로 LeaveService를 새로 만들어 '다시 켠 서버'를 흉내 냅니다.
가짜 도구는 그대로 넘겨, 외부 서비스는 서버와 상관없이 남아 있는 것처럼 둡니다.
"""

import pytest

from leave.service import LeaveService, NotWaitingError
from leave.store import RunStore, StoreModeError
from leave.tools.fake import fake_extractor, fake_tools

PAYLOAD = {"event_id": "e-restart", "employee": "kim", "text": "2027-01-04부터 2027-01-05까지 쉬겠습니다"}


@pytest.fixture
def db(tmp_path):
    return tmp_path / "leave.sqlite"


def restart(tools, db):
    return LeaveService(tools, fake_extractor, RunStore(db))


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
