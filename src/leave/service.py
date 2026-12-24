"""신청 접수와 승인의 입구. 웹훅과 승인 API가 이 두 함수를 부릅니다."""

import threading
import uuid

from langgraph.types import Command

from leave.audit import NullAudit, mask
from leave.extract import Extractor
from leave.graph import build_graph
from leave.state import LeaveState
from leave.store import RunStore
from leave.tools.base import ToolError, Tools


class NotWaitingError(Exception):
    """승인을 기다리는 신청이 아닙니다. 없는 번호이거나 이미 처리됐습니다."""


class LeaveService:
    def __init__(self, tools: Tools, extractor: Extractor, audit=None, store: RunStore | None = None):
        # audit: 감사로그 (audit.py, 담당 A). 없으면 남기지 않습니다.
        # store가 없으면 메모리에만 둡니다. 파일 저장소를 주면 서버를 껐다 켜도 승인 대기와 신청 기억이 남습니다 (store.py).
        self.audit = audit or NullAudit()
        self.store = store or RunStore()
        self.tools = tools
        self._checkpointer = self.store.checkpointer()
        self.graph = build_graph(tools, extractor, self._checkpointer, self.audit)
        # invoke마다 durability="sync"를 줍니다. 단계마다 저장이 끝난 뒤 다음 단계로 넘어가야,
        # 프로그램이 갑자기 꺼져도 어디까지 했는지가 남아 recover가 이어 갈 수 있습니다.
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
            run_id = str(uuid.uuid4())
            self._log_submit(run_id, payload, "submit", to="RECEIVED")
            return self._run(run_id, payload)

        with self._submit_lock:
            run_id = self.store.run_for(event_id)
            resume = False
            if run_id is None:
                run_id = str(uuid.uuid4())
                self.store.add(run_id, event_id)
                start = True
            else:
                running = self._submitted.get(run_id)
                idle = running is None or running.is_set()
                # 서버가 승인 대기 전에 꺼져 기록 없이 남은 신청이면 같은 번호로 다시 진행합니다.
                # 승인 전 단계는 외부를 바꾸지 않고, 승인 뒤 변경은 신청 번호로 중복이 막힙니다.
                start = idle and not self.get(run_id)
                # AI가 읽는 중에 꺼져 승인 대기 전 단계에 멈춘 신청이면 그 단계부터 이어 갑니다.
                # 서버를 켤 때 recover가 먼저 이어 가지만, recover를 거치지 않는 경우에도 멈춰 있지 않게 합니다.
                resume = idle and not start and self._stuck_before_approval(run_id)
            if start or resume:
                self._submitted[run_id] = threading.Event()

        if start:
            # 흐름이 시작되기 전에 접수부터 남깁니다. 뒤에서 무엇이 터지든 받은 기록은 남아 있어야 합니다.
            self._log_submit(run_id, payload, "submit", to="RECEIVED")
        if resume:
            self._log_submit(run_id, payload, "resume", status=self.get(run_id).get("status"))
            try:
                self.graph.invoke(None, self._config(run_id), durability="sync")
                return self.get(run_id)
            finally:
                self._submitted[run_id].set()

        if not start:
            # 처음 온 신청이 아직 진행 중이면 끝날 때까지 기다렸다가 같은 결과를 돌려줍니다.
            running = self._submitted.get(run_id)
            if running is not None:
                running.wait()
            state = self.get(run_id)
            # 처음 신청이 예상하지 못한 오류로 기록 없이 끝났다면 이번 신청을 새로 받습니다.
            if not state:
                return self.submit(payload)
            # 같은 신청을 다시 받은 것도 남깁니다. 새로 실행하지 않았다는 증빙입니다 (T4).
            self._log_submit(run_id, payload, "duplicate", status=state.get("status"))
            return state

        try:
            return self._run(run_id, payload)
        except BaseException as e:
            self._log_submit(run_id, payload, "submit", to="RECEIVED", ok=False, error=f"예상하지 못한 오류로 접수 취소: {type(e).__name__}")
            # 승인 전 단계는 외부를 바꾸지 않으므로, 예상하지 못한 오류면 기록을 모두 지워 다시 받을 수 있게 합니다.
            # 반쯤 남은 기록을 두면 다시 켤 때 recover가 되살려, 같은 신청이 두 건 승인 대기에 오를 수 있습니다.
            with self._submit_lock:
                self.store.remove(run_id)
                self._checkpointer.delete_thread(run_id)
            raise
        finally:
            self._submitted[run_id].set()

    def _log_submit(self, run_id, payload, action, to=None, status=None, ok=True, error=None):
        self.audit.write(
            run_id=run_id,
            event_id=payload.get("event_id") if isinstance(payload, dict) else None,
            node="submit",
            **{"from": status},
            to=to or status,
            action=action,
            target=mask(payload.get("employee")) if isinstance(payload, dict) else None,
            ok=ok,
            error=error,
        )

    def _stuck_before_approval(self, run_id: str) -> bool:
        """승인 대기 전 단계(입력 확인, AI 읽기)에서 멈춰 다음 단계가 남아 있는지."""
        snapshot = self.graph.get_state(self._config(run_id))
        before_approval = snapshot.values.get("status") in ("RECEIVED", "VALIDATED", "PLANNED")
        return bool(snapshot.next) and not snapshot.interrupts and before_approval

    def _run(self, run_id: str, payload: dict) -> LeaveState:
        self.store.add(run_id)  # 이미 있으면 그대로 둡니다
        self.graph.invoke(
            {"run_id": run_id, "payload": payload, "status": "RECEIVED", "completed_steps": []},
            self._config(run_id),
            durability="sync",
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
            self.graph.invoke(
                Command(resume={"approved": approved, "approver": approver}), self._config(run_id), durability="sync"
            )
            return self.get(run_id)

    def recover(self) -> list[tuple[str, str, str]]:
        """서버를 다시 켰을 때, 승인 대기도 아닌데 흐름이 중간에 멈춘 신청을 이어서 끝냅니다.

        멈춘 단계가 외부를 바꾸는 단계면 이어 가기 전에 신청 번호로 먼저 조회합니다.
        꺼지기 직전에 실제로는 처리됐을 수 있기 때문입니다 (재시도와 같은 원칙).
        돌려주는 값: (신청 번호, 멈춘 단계, 끝난 상태) 목록.
        """
        results = []
        with self._decide_lock:
            for run_id in self.run_ids:
                snapshot = self.graph.get_state(self._config(run_id))
                if not snapshot.next or snapshot.interrupts:
                    continue  # 끝났거나 승인을 기다리는 중
                step = snapshot.next[0]
                self._resume(run_id, step, snapshot.values)
                results.append((run_id, step, self.get(run_id).get("status", "")))
        return results

    def _resume(self, run_id: str, step: str, values: dict) -> None:
        config = self._config(run_id)
        steps = values.get("completed_steps", [])
        status = values.get("status")

        def log(action, ok=True, error=None, external_id=None, tool=None, to=None):
            # 건너뛰거나 사람에게 넘긴 단계는 흐름이 실행되지 않아 단계 기록이 남지 않으므로 여기서 남깁니다.
            self.audit.write(
                run_id=run_id,
                event_id=values.get("payload", {}).get("event_id"),
                node="recover",
                **{"from": status},
                to=to or status,
                tool=tool,
                action=f"{step}:{action}",
                target=mask(values.get("payload", {}).get("employee")),
                external_id=external_id,
                ok=ok,
                error=error,
            )

        try:
            if step == "add_calendar":
                event_id = self.tools.calendar.find_event(run_id)
                if event_id is not None:  # 등록은 됐는데 기록 전에 꺼짐: 다시 등록하지 않음
                    self.graph.update_state(
                        config, {"calendar_event_id": event_id, "completed_steps": steps + ["calendar"]}, as_node="add_calendar"
                    )
                    log("already_done", external_id=event_id, tool="calendar")
                else:
                    log("continue", tool="calendar")
            elif step == "deduct_leave":
                if self.tools.ledger.is_deducted(run_id):  # 차감은 됐는데 기록 전에 꺼짐: 다시 차감하지 않음
                    self.graph.update_state(config, {"completed_steps": steps + ["ledger"]}, as_node="deduct_leave")
                    log("already_done", tool="ledger")
                else:
                    log("continue", tool="ledger")
            elif step == "notify":
                # Slack은 보냈는지 조회할 수 없으므로 다시 보내지 않고 사람에게 넘깁니다 (docs/policy.md).
                error = f"notify: 알림을 보내는 중에 서버가 꺼져 보냈는지 모릅니다 / 남은 일: Slack 채널에서 신청 {run_id}의 승인 알림을 확인하고, 없으면 보내기"
                self.graph.update_state(config, {"status": "MANUAL_REQUIRED", "error": error}, as_node="notify")
                log("manual", ok=False, error=error, tool="notify", to="MANUAL_REQUIRED")
                return
            else:
                log("continue")
        except ToolError as e:
            # 조회가 안 되면 처리 여부를 모르므로 실패로 두고, 되돌리기 단계가 다시 조회해 정리하게 합니다.
            error = f"{step}: 다시 켠 뒤 확인 실패: {e}"
            self.graph.update_state(config, {"status": "FAILED", "error": error}, as_node=step)
            log("lookup_failed", ok=False, error=error, to="FAILED")
        self.graph.invoke(None, config, durability="sync")

    def pending(self, run_id: str) -> dict | None:
        """승인자에게 보여줄 내용. 승인을 기다리지 않으면 None."""
        interrupts = self.graph.get_state(self._config(run_id)).interrupts
        return interrupts[0].value if interrupts else None

    def get(self, run_id: str) -> LeaveState:
        return self.graph.get_state(self._config(run_id)).values

    @staticmethod
    def _config(run_id: str) -> dict:
        return {"configurable": {"thread_id": run_id}}
