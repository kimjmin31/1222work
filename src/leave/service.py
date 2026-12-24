"""신청 접수와 승인의 입구. 웹훅과 승인 API가 이 두 함수를 부릅니다."""

import threading
import uuid

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from leave.audit import NullAudit, mask
from leave.extract import Extractor
from leave.graph import build_graph
from leave.state import LeaveState
from leave.tools.base import Tools


class NotWaitingError(Exception):
    """승인을 기다리는 신청이 아닙니다. 없는 번호이거나 이미 처리됐습니다."""


class LeaveService:
    def __init__(self, tools: Tools, extractor: Extractor, audit=None):
        # 메모리에만 저장하므로 프로그램을 끄면 승인 대기 중인 신청이 사라집니다.
        self.audit = audit or NullAudit()
        self.graph = build_graph(tools, extractor, InMemorySaver(), self.audit)
        self._decide_lock = threading.Lock()
        self.run_ids: list[str] = []  # 받은 순서. 화면의 목록에 씁니다.

    def submit(self, payload: dict) -> LeaveState:
        """신청을 받아 승인 대기까지 진행합니다."""
        # TODO(C): 같은 event_id가 이미 있으면 새로 실행하지 않고 기존 신청을 돌려줍니다.
        run_id = str(uuid.uuid4())
        self.run_ids.append(run_id)
        # 흐름이 시작되기 전에 접수부터 남깁니다. 뒤에서 무엇이 터지든 받은 기록은 남아 있어야 합니다.
        self.audit.write(
            run_id=run_id,
            event_id=payload.get("event_id"),
            node="submit",
            to="RECEIVED",
            action="submit",
            target=mask(payload.get("employee")),
            ok=True,
        )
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
            status = self.get(run_id).get("status")
            if status != "WAITING_APPROVAL":
                # 거부한 승인도 남깁니다. 누가 언제 눌렀는지가 감사로그의 핵심입니다.
                self.audit.write(
                    run_id=run_id,
                    node="decide",
                    **{"from": status},
                    to=status,
                    action="decide",
                    approver=approver,
                    decision="approved" if approved else "rejected",
                    ok=False,
                    error="승인을 기다리는 신청이 아닙니다",
                )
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
