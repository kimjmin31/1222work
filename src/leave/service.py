"""신청 접수와 승인의 입구. 웹훅과 승인 API가 이 두 함수를 부릅니다."""

import uuid

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from leave.graph import build_graph
from leave.state import LeaveState
from leave.tools.base import Tools


class NotWaitingError(Exception):
    """승인을 기다리는 신청이 아닙니다. 없는 번호이거나 이미 처리됐습니다."""


class LeaveService:
    def __init__(self, tools: Tools):
        # 메모리에만 저장하므로 프로그램을 끄면 승인 대기 중인 신청이 사라집니다.
        self.graph = build_graph(tools, InMemorySaver())

    def submit(self, payload: dict) -> LeaveState:
        """신청을 받아 승인 대기까지 진행합니다."""
        # TODO(B): 이 함수를 부르기 전에 웹훅 서명을 검증합니다.
        # TODO(C): 같은 event_id가 이미 있으면 새로 실행하지 않고 기존 신청을 돌려줍니다.
        run_id = str(uuid.uuid4())
        self.graph.invoke(
            {"run_id": run_id, "payload": payload, "status": "RECEIVED", "completed_steps": []},
            self._config(run_id),
        )
        return self.get(run_id)

    def decide(self, run_id: str, approved: bool, approver: str) -> LeaveState:
        """멈춰 있는 신청을 승인하거나 거절합니다."""
        # TODO(A): approver는 요청에 적힌 이름이 아니라 서버가 인증한 값이어야 합니다.
        # TODO(A): 두 승인이 동시에 들어오는 경우를 막습니다. 지금은 차례로 온 경우만 막습니다.
        if self.get(run_id).get("status") != "WAITING_APPROVAL":
            raise NotWaitingError(run_id)
        self.graph.invoke(Command(resume={"approved": approved, "approver": approver}), self._config(run_id))
        return self.get(run_id)

    def get(self, run_id: str) -> LeaveState:
        return self.graph.get_state(self._config(run_id)).values

    @staticmethod
    def _config(run_id: str) -> dict:
        return {"configurable": {"thread_id": run_id}}
