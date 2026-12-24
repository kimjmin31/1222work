"""휴가 신청의 전체 흐름. 담당: A"""

import functools
import time

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt
from pydantic import ValidationError

from leave.audit import NODE_CALLS, NullAudit, mask, reset_retries, safe_error, take_retries
from leave.compensate import compensate
from leave.extract import HALF_DAY_HOURS, ExtractionFailed, Extractor, LeaveRequest, count_days, extract
from leave.state import LeaveState
from leave.tools.base import ToolError, Tools


def build_graph(tools: Tools, extractor: Extractor, checkpointer: BaseCheckpointSaver, audit=None):
    audit = audit or NullAudit()

    def logged(node):
        """단계가 끝난 뒤에 한 줄을 남깁니다.

        끝난 뒤에 남기는 이유: wait_approval은 재개하면 처음부터 다시 실행됩니다.
        interrupt 앞에서 기록하면 같은 줄이 두 번 남습니다.
        """

        @functools.wraps(node)
        def run(state: LeaveState):
            reset_retries()  # 이 단계에서 도구를 몇 번 다시 불렀는지 셉니다
            started = time.perf_counter()
            result = node(state)  # interrupt로 멈추면 여기서 빠져나가므로 줄이 남지 않습니다
            tool, action = NODE_CALLS.get(node.__name__, ("", ""))
            # plan은 AI에 다시 물어본 횟수를, 나머지는 도구를 다시 부른 횟수를 적습니다.
            retried = max(result.get("llm_attempts", 1) - 1, 0) if node.__name__ == "plan" else take_retries()
            audit.write(
                run_id=state["run_id"],
                event_id=state.get("payload", {}).get("event_id"),
                node=node.__name__,
                **{"from": state.get("status")},
                to=result.get("status", state.get("status")),
                tool=tool or None,
                action=action or None,
                target=mask(state.get("payload", {}).get("employee")),
                external_id=result.get("calendar_event_id") or state.get("calendar_event_id"),
                ok="error" not in result,
                ms=round((time.perf_counter() - started) * 1000),
                retries=retried if tool else None,
                approver=result.get("approver"),
                decision=("approved" if result.get("status") == "EXECUTING" else "rejected")
                if node.__name__ == "wait_approval"
                else None,
                error=safe_error(result.get("error"), state.get("payload", {}).get("employee")),
                compensation=result.get("status") if node.__name__ == "compensate" else None,
            )
            return result

        return run

    def validate(state: LeaveState):
        try:
            LeaveRequest.model_validate(state["payload"])
        except ValidationError as e:
            # 받은 값은 적지 않습니다. 신청 문장과 이름이 그대로 들어가기 때문입니다.
            wrong = ", ".join(f"{'.'.join(str(part) for part in item['loc'])}: {item['type']}" for item in e.errors())
            return {"status": "FAILED", "error": wrong or "입력 형식이 맞지 않습니다"}
        return {"status": "VALIDATED"}

    def plan(state: LeaveState):
        try:
            found, attempts = extract(extractor, state["payload"]["text"])
        except ExtractionFailed as e:
            # llm: 을 붙여 두면 감사로그가 원문 대신 안전한 요약만 남깁니다 (audit.py의 SAFE_ERRORS).
            return {"status": "FAILED", "error": f"llm: {e}", "llm_attempts": e.attempts}
        days = count_days(found.kind, found.start, found.end)
        if days == 0:
            return {"status": "FAILED", "error": "주말과 공휴일뿐이라 차감할 날이 없습니다", "llm_attempts": attempts}
        try:
            balance = tools.ledger.get_balance(state["payload"]["employee"])
        except ToolError as e:
            return {"status": "FAILED", "error": str(e), "llm_attempts": attempts}
        return {
            "status": "PLANNED",
            "llm_attempts": attempts,
            "kind": found.kind,
            "start": found.start.isoformat(),
            "end": found.end.isoformat(),
            "reason": found.reason,
            "days": days,
            "balance": balance,
        }

    def request_approval(state: LeaveState):
        return {"status": "WAITING_APPROVAL"}

    def wait_approval(state: LeaveState):
        # 재개하면 이 함수가 처음부터 다시 실행되므로 interrupt 앞에 외부 변경을 넣지 않습니다.
        risks = ["Slack 알림은 보낸 뒤 되돌릴 수 없습니다"]
        if state["balance"] < state["days"]:
            risks.append("남은 연차가 부족해 승인해도 처리되지 않습니다")
        decision = interrupt(
            {
                "employee": state["payload"]["employee"],
                "kind": state["kind"],
                "hours": HALF_DAY_HOURS.get(state["kind"]),
                "start": state["start"],
                "end": state["end"],
                "reason": state["reason"],
                "days": state["days"],
                "balance": state["balance"],
                "planned": ["캘린더 등록", "연차 차감", "Slack 알림"],
                "risks": risks,
            }
        )
        status = "EXECUTING" if decision["approved"] else "REJECTED"
        return {"status": status, "approver": decision["approver"]}

    def recheck_balance(state: LeaveState):
        try:
            balance = tools.ledger.get_balance(state["payload"]["employee"])
        except ToolError as e:
            return {"status": "FAILED", "error": str(e)}
        if balance < state["days"]:
            return {"status": "FAILED", "error": f"남은 연차 {balance}일, 필요한 연차 {state['days']}일"}
        return {}

    def add_calendar(state: LeaveState):
        try:
            event_id = tools.calendar.create_event(
                state["run_id"],
                state["payload"]["employee"],
                state["kind"],
                state["start"],
                state["end"],
                HALF_DAY_HOURS.get(state["kind"]),
            )
        except ToolError as e:
            return {"status": "FAILED", "error": f"calendar: {e}"}
        return {"calendar_event_id": event_id, "completed_steps": state["completed_steps"] + ["calendar"]}

    def deduct_leave(state: LeaveState):
        try:
            tools.ledger.deduct(state["run_id"], state["payload"]["employee"], state["days"])
        except ToolError as e:
            return {"status": "FAILED", "error": f"ledger: {e}"}
        return {"completed_steps": state["completed_steps"] + ["ledger"]}

    def verify(state: LeaveState):
        """되돌릴 수 없는 Slack을 보내기 전에, 캘린더와 연차가 실제로 바뀌었는지 다시 조회합니다."""
        try:
            if tools.calendar.find_event(state["run_id"]) != state["calendar_event_id"]:
                return {"status": "MANUAL_REQUIRED", "error": "verify: calendar에서 등록한 일정을 찾지 못했습니다"}
        except ToolError as e:
            return {"status": "MANUAL_REQUIRED", "error": f"verify: calendar: {e}"}
        try:
            if not tools.ledger.is_deducted(state["run_id"]):
                return {"status": "MANUAL_REQUIRED", "error": "verify: ledger에서 차감 기록을 찾지 못했습니다"}
        except ToolError as e:
            return {"status": "MANUAL_REQUIRED", "error": f"verify: ledger: {e}"}
        return {}

    def notify(state: LeaveState):
        hours = HALF_DAY_HOURS.get(state["kind"])
        when = f"{state['start']} {hours[0]}~{hours[1]}" if hours else f"{state['start']} ~ {state['end']}"
        text = f"{state['payload']['employee']} {state['kind']} 승인: {when} ({state['days']}일)"
        try:
            tools.notify.send(state["run_id"], text)
        except ToolError as e:
            # 알림만 실패하면 휴가는 유지하고 알림만 사람이 보냅니다 (docs/policy.md).
            return {"status": "MANUAL_REQUIRED", "error": f"notify: {e}"}
        return {"status": "SUCCEEDED", "completed_steps": state["completed_steps"] + ["notify"]}

    def go(next_node: str, on_fail: str = END):
        return lambda state: on_fail if state["status"] == "FAILED" else next_node

    g = StateGraph(LeaveState)
    for node in (
        validate,
        plan,
        request_approval,
        wait_approval,
        recheck_balance,
        add_calendar,
        deduct_leave,
        verify,
        notify,
    ):
        g.add_node(node.__name__, logged(node))
    def compensate_node(state: LeaveState):
        return compensate(state, tools)

    compensate_node.__name__ = "compensate"
    g.add_node("compensate", logged(compensate_node))

    g.add_edge(START, "validate")
    g.add_conditional_edges("validate", go("plan"), ["plan", END])
    g.add_conditional_edges("plan", go("request_approval"), ["request_approval", END])
    g.add_edge("request_approval", "wait_approval")
    g.add_conditional_edges(
        "wait_approval",
        lambda state: END if state["status"] == "REJECTED" else "recheck_balance",
        ["recheck_balance", END],
    )
    g.add_conditional_edges("recheck_balance", go("add_calendar"), ["add_calendar", END])
    g.add_conditional_edges("add_calendar", go("deduct_leave", "compensate"), ["deduct_leave", "compensate"])
    g.add_conditional_edges("deduct_leave", go("verify", "compensate"), ["verify", "compensate"])
    g.add_conditional_edges(
        "verify", lambda state: END if state["status"] == "MANUAL_REQUIRED" else "notify", ["notify", END]
    )
    g.add_edge("notify", END)
    g.add_edge("compensate", END)
    return g.compile(checkpointer=checkpointer)
