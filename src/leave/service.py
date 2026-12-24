"""신청 접수와 승인의 입구. 웹훅과 승인 API가 이 두 함수를 부릅니다."""

import threading
import uuid

from langgraph.types import Command

from leave.extract import Extractor
from leave.graph import build_graph
from leave.state import LeaveState
from leave.store import RunStore
from leave.tools.base import Tools


class NotWaitingError(Exception):
    """승인을 기다리는 신청이 아닙니다. 없는 번호이거나 이미 처리됐습니다."""


class LeaveService:
    def __init__(self, tools: Tools, extractor: Extractor, store: RunStore | None = None):
        # store가 없으면 메모리에만 둡니다. 파일 저장소를 주면 서버를 껐다 켜도 승인 대기와 신청 기억이 남습니다 (store.py).
        self.store = store or RunStore()
        self.graph = build_graph(tools, extractor, self.store.checkpointer())
        self._decide_lock = threading.Lock()
        # 같은 신청을 두 번 실행하지 않도록 event_id별 신청 번호를 store에 기억합니다.
        self._submit_lock = threading.Lock()
        self._submitted: dict[str, threading.Event] = {}  # 이 프로그램에서 진행 중인 신청 번호별, 승인 대기까지 끝났는지

    @property
    def run_ids(self) -> list[str]:
        """받은 순서. 화면의 목록에 씁니다."""
        return self.store.run_ids()

    def submit(self, payload: dict) -> LeaveState:
        """신청을 받아 승인 대기까지 진행합니다.

        같은 event_id가 다시 오면 새로 실행하지 않고 처음 받은 신청의 지금 상태를 돌려줍니다.
        내용이 달라도 처음 받은 신청을 돌려줍니다. 고친 신청은 새 event_id로 보내야 합니다.
        event_id가 없으면 막지 않고 그대로 실행해, 흐름의 validate가 FAILED로 끝냅니다.
        """
        event_id = payload.get("event_id") if isinstance(payload, dict) else None
        if not isinstance(event_id, str) or not event_id:
            return self._run(str(uuid.uuid4()), payload)

        with self._submit_lock:
            run_id = self.store.run_for(event_id)
            if run_id is None:
                run_id = str(uuid.uuid4())
                self.store.add(run_id, event_id)
                start = True
            else:
                running = self._submitted.get(run_id)
                # 서버가 승인 대기 전에 꺼져 기록 없이 남은 신청이면 같은 번호로 다시 진행합니다.
                # 승인 전 단계는 외부를 바꾸지 않고, 승인 뒤 변경은 신청 번호로 중복이 막힙니다.
                start = (running is None or running.is_set()) and not self.get(run_id)
            if start:
                self._submitted[run_id] = threading.Event()

        if not start:
            # 처음 온 신청이 아직 진행 중이면 끝날 때까지 기다렸다가 같은 결과를 돌려줍니다.
            running = self._submitted.get(run_id)
            if running is not None:
                running.wait()
            state = self.get(run_id)
            # 처음 신청이 예상하지 못한 오류로 기록 없이 끝났다면 이번 신청을 새로 받습니다.
            return state if state else self.submit(payload)

        try:
            return self._run(run_id, payload)
        except BaseException:
            # 승인 전 단계는 외부를 바꾸지 않으므로, 예상하지 못한 오류면 연결을 끊어 다시 받을 수 있게 합니다.
            with self._submit_lock:
                self.store.forget_event(event_id, run_id)
            raise
        finally:
            self._submitted[run_id].set()

    def _run(self, run_id: str, payload: dict) -> LeaveState:
        self.store.add(run_id)  # 이미 있으면 그대로 둡니다
        self.graph.invoke(
            {"run_id": run_id, "payload": payload, "status": "RECEIVED", "completed_steps": []},
            self._config(run_id),
        )
        return self.get(run_id)

    def decide(self, run_id: str, approved: bool, approver: str) -> LeaveState:
        """멈춰 있는 신청을 승인하거나 거절합니다.

        approver에는 요청에 적힌 이름이 아니라 서버가 인증한 이름을 넣습니다 (api.py).
        """
        # 승인을 한 번에 하나씩 처리해, 동시에 온 승인이 두 번 실행되지 않게 합니다.
        with self._decide_lock:
            if self.get(run_id).get("status") != "WAITING_APPROVAL":
                raise NotWaitingError(run_id)
            self.graph.invoke(Command(resume={"approved": approved, "approver": approver}), self._config(run_id))
            return self.get(run_id)

    def pending(self, run_id: str) -> dict | None:
        """승인자에게 보여줄 내용. 승인을 기다리지 않으면 None."""
        interrupts = self.graph.get_state(self._config(run_id)).interrupts
        return interrupts[0].value if interrupts else None

    def get(self, run_id: str) -> LeaveState:
        return self.graph.get_state(self._config(run_id)).values

    @staticmethod
    def _config(run_id: str) -> dict:
        return {"configurable": {"thread_id": run_id}}
