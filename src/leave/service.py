"""신청 접수와 승인의 입구. 웹훅과 승인 API가 이 두 함수를 부릅니다."""

import threading
import uuid
from datetime import datetime
from zoneinfo import ZoneInfo

from langgraph.types import Command

from leave.audit import NullAudit, mask, safe_error
from leave.extract import Extractor
from leave.graph import build_graph
from leave.state import LeaveState
from leave.store import RunStore
from leave.tools.base import ToolError, Tools


# 휴가가 잡혀 있거나 잡힐 수 있는 상태. 거절, 실패, 되돌림은 기간이 비어 있으므로 뺍니다.
ACTIVE = {
    "WAITING_APPROVAL": "승인 대기",
    "EXECUTING": "처리 중",
    "SUCCEEDED": "승인됨",
    "MANUAL_REQUIRED": "수동 확인 필요",
}


class NotWaitingError(Exception):
    """승인을 기다리는 신청이 아닙니다. 없는 번호이거나 이미 처리됐습니다."""


class LeaveService:
    def __init__(self, tools: Tools, extractor: Extractor, store: RunStore | None = None, audit=None):
        # store가 없으면 메모리에만 둡니다. 파일 저장소를 주면 서버를 껐다 켜도 승인 대기와 신청 기억이 남습니다 (store.py).
        # audit은 이름을 붙여 넘깁니다. 순서로 넘기면 감사로그가 store 자리에 들어갑니다.
        self.store = store or RunStore()
        self.tools = tools
        self.audit = audit or NullAudit()
        self._checkpointer = self.store.checkpointer()
        self.graph = build_graph(tools, extractor, self._checkpointer, self.audit)
        # invoke마다 durability="sync"를 줍니다. 단계마다 저장이 끝난 뒤 다음 단계로 넘어가야,
        # 프로그램이 갑자기 꺼져도 어디까지 했는지가 남아 recover가 이어 갈 수 있습니다.
        self._decide_lock = threading.Lock()
        # 같은 신청을 두 번 실행하지 않도록 event_id별 신청 번호를 store에 기억합니다.
        self._submit_lock = threading.Lock()
        self._submitted: dict[str, threading.Event] = {}  # 이 프로그램에서 진행 중인 신청 번호별, 승인 대기까지 끝났는지
        self._balances: dict[str, float] = {}  # 승인 대기 중에 다시 읽은 남은 연차, 신청 번호별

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

        if resume:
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
            return state if state else self.submit(payload)

        try:
            return self._run(run_id, payload)
        except BaseException:
            # 승인 전 단계는 외부를 바꾸지 않으므로, 예상하지 못한 오류면 기록을 모두 지워 다시 받을 수 있게 합니다.
            # 반쯤 남은 기록을 두면 다시 켤 때 recover가 되살려, 같은 신청이 두 건 승인 대기에 오를 수 있습니다.
            with self._submit_lock:
                self.store.remove(run_id)
                self._checkpointer.delete_thread(run_id)
            raise
        finally:
            self._submitted[run_id].set()

    def _stuck_before_approval(self, run_id: str) -> bool:
        """승인 대기 전 단계(입력 확인, AI 읽기)에서 멈춰 다음 단계가 남아 있는지."""
        snapshot = self.graph.get_state(self._config(run_id))
        before_approval = snapshot.values.get("status") in ("RECEIVED", "VALIDATED", "PLANNED")
        return bool(snapshot.next) and not snapshot.interrupts and before_approval

    def _run(self, run_id: str, payload: dict) -> LeaveState:
        self.store.add(run_id)  # 이미 있으면 그대로 둡니다
        # 새 신청일 때만 남깁니다. 같은 신청이 다시 오면 여기까지 오지 않아 접수가 두 번 찍히지 않습니다.
        self.audit.write(
            run_id=run_id,
            event_id=payload.get("event_id") if isinstance(payload, dict) else None,
            node="submit",
            to="RECEIVED",
            action="submit",
            target=mask(payload.get("employee") if isinstance(payload, dict) else None),
            ok=True,
        )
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
            state = self.get(run_id)
            if state["status"] in ("SUCCEEDED", "MANUAL_REQUIRED"):  # 연차가 줄었거나 줄었을 수 있음
                self._refresh_balances(state["payload"]["employee"])
            return state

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
            self._refresh_balances()
        return results

    def _refresh_balances(self, employee: str | None = None) -> None:
        """승인 대기 중인 신청에 보여 줄 남은 연차를 다시 읽습니다. employee가 없으면 모든 직원.

        화면은 3초마다 새로 고치므로 볼 때마다 읽지 않고, 연차가 줄었을 때와 서버를 켤 때만 읽습니다.
        읽지 못하면 전에 보이던 값을 둡니다. 승인하면 흐름이 어차피 다시 확인합니다.
        """
        waiting: dict[str, list[str]] = {}
        for run_id in self.run_ids:
            state = self.get(run_id)
            if state.get("status") == "WAITING_APPROVAL" and employee in (None, state["payload"]["employee"]):
                waiting.setdefault(state["payload"]["employee"], []).append(run_id)
        for name, run_ids in waiting.items():
            try:
                balance = self.tools.ledger.get_balance(name)
            except ToolError:
                continue
            self._balances.update(dict.fromkeys(run_ids, balance))

    def _log_recover(self, run_id: str, values: dict, step: str, to: str, ok: bool, error: str | None = None) -> None:
        """다시 켠 뒤 상태를 직접 바꾼 경우에도 한 줄 남깁니다. 흐름을 거치지 않아 로그가 비기 때문입니다."""
        employee = values.get("payload", {}).get("employee")
        self.audit.write(
            run_id=run_id,
            event_id=values.get("payload", {}).get("event_id"),
            node="recover",
            **{"from": values.get("status")},
            to=to,
            action=step,
            target=mask(employee),
            external_id=values.get("calendar_event_id"),
            ok=ok,
            error=safe_error(error, employee),
        )

    def _resume(self, run_id: str, step: str, values: dict) -> None:
        config = self._config(run_id)
        steps = values.get("completed_steps", [])
        try:
            if step == "add_calendar":
                event_id = self.tools.calendar.find_event(run_id)
                if event_id is not None:  # 등록은 됐는데 기록 전에 꺼짐: 다시 등록하지 않음
                    self.graph.update_state(
                        config, {"calendar_event_id": event_id, "completed_steps": steps + ["calendar"]}, as_node="add_calendar"
                    )
                    self._log_recover(run_id, values, step, values.get("status", ""), ok=True)
            elif step == "deduct_leave":
                if self.tools.ledger.is_deducted(run_id):  # 차감은 됐는데 기록 전에 꺼짐: 다시 차감하지 않음
                    self.graph.update_state(config, {"completed_steps": steps + ["ledger"]}, as_node="deduct_leave")
                    self._log_recover(run_id, values, step, values.get("status", ""), ok=True)
            elif step == "notify":
                # Slack은 보냈는지 조회할 수 없으므로 다시 보내지 않고 사람에게 넘깁니다 (docs/policy.md).
                self.graph.update_state(
                    config,
                    {
                        "status": "MANUAL_REQUIRED",
                        "error": f"notify: 알림을 보내는 중에 서버가 꺼져 보냈는지 모릅니다 / 남은 일: Slack 채널에서 신청 {run_id}의 승인 알림을 확인하고, 없으면 보내기",
                    },
                    as_node="notify",
                )
                self._log_recover(run_id, values, step, "MANUAL_REQUIRED", ok=False, error="알림 중 서버가 꺼져 보냈는지 모름")
                return
        except ToolError as e:
            # 조회가 안 되면 처리 여부를 모르므로 실패로 두고, 되돌리기 단계가 다시 조회해 정리하게 합니다.
            self.graph.update_state(config, {"status": "FAILED", "error": f"{step}: 다시 켠 뒤 확인 실패: {e}"}, as_node=step)
            self._log_recover(run_id, values, step, "FAILED", ok=False, error=f"{step}: 다시 켠 뒤 확인 실패: {e}")
        self.graph.invoke(None, config, durability="sync")

    def pending(self, run_id: str) -> dict | None:
        """승인자에게 보여줄 내용. 승인을 기다리지 않으면 None."""
        interrupts = self.graph.get_state(self._config(run_id)).interrupts
        if not interrupts:
            return None
        value = interrupts[0].value
        balance = self._balances.get(run_id, value["balance"])
        return {**value, "balance": balance, "risks": value["risks"] + self._warnings(run_id, balance)}

    def _warnings(self, run_id: str, balance: float) -> list[str]:
        """부족한 연차, 지난 날짜, 겹치는 신청. 막지 않고 승인자에게 알리기만 합니다 (docs/policy.md).

        먼저 온 신청에도 나중 신청이 보이도록, 저장해 두지 않고 볼 때마다 다시 확인합니다.
        """
        mine = self.get(run_id)
        warnings = []
        if balance < mine["days"]:
            warnings.append("남은 연차가 부족해 승인해도 처리되지 않습니다")
        if mine["start"] < datetime.now(ZoneInfo("Asia/Seoul")).date().isoformat():
            warnings.append("지난 날짜의 신청입니다")
        for other_id in self.run_ids:
            other = self.get(other_id)
            if (
                other_id == run_id
                or other.get("status") not in ACTIVE
                or other["payload"]["employee"] != mine["payload"]["employee"]
                or other["start"] > mine["end"]
                or other["end"] < mine["start"]
                or {mine["kind"], other["kind"]} == {"오전 반차", "오후 반차"}
            ):
                continue
            period = other["start"] if other["start"] == other["end"] else f"{other['start']} ~ {other['end']}"
            warnings.append(f"같은 기간에 다른 신청이 있습니다: {other['kind']} {period} ({ACTIVE[other['status']]})")
        return warnings

    def get(self, run_id: str) -> LeaveState:
        return self.graph.get_state(self._config(run_id)).values

    @staticmethod
    def _config(run_id: str) -> dict:
        return {"configurable": {"thread_id": run_id}}
