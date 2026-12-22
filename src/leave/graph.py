"""휴가 신청의 전체 흐름. 담당: A"""

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from leave.compensate import compensate
from leave.extract import LeaveRequest, count_days, extract
from leave.state import LeaveState
from leave.tools.base import ToolError, Tools


def build_graph(tools: Tools, checkpointer: BaseCheckpointSaver):
    def validate(state: LeaveState):
        try:
            LeaveRequest.model_validate(state["payload"])
        except ValueError as e:
            return {"status": "FAILED", "error": str(e)}
        return {"status": "VALIDATED"}

    def plan(state: LeaveState):
        try:
            found = extract(state["payload"]["text"])
            balance = tools.ledger.get_balance(state["payload"]["employee"])
        except (ValueError, ToolError) as e:
            return {"status": "FAILED", "error": str(e)}
        return {
            "status": "PLANNED",
            "start": found.start.isoformat(),
            "end": found.end.isoformat(),
            "reason": found.reason,
            "days": count_days(found.start, found.end),
            "balance": balance,
        }

    def request_approval(state: LeaveState):
        return {"status": "WAITING_APPROVAL"}

    def wait_approval(state: LeaveState):
        # 재개하면 이 함수가 처음부터 다시 실행되므로 interrupt 앞에 외부 변경을 넣지 않습니다.
        decision = interrupt(
            {
                "employee": state["payload"]["employee"],
                "start": state["start"],
                "end": state["end"],
                "reason": state["reason"],
                "days": state["days"],
                "balance": state["balance"],
                "planned": ["캘린더 등록", "연차 차감", "Slack 알림"],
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
                state["run_id"], state["payload"]["employee"], state["start"], state["end"]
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

    def notify(state: LeaveState):
        text = f"{state['payload']['employee']} 휴가 승인: {state['start']} ~ {state['end']} ({state['days']}일)"
        try:
            tools.notify.send(state["run_id"], text)
        except ToolError as e:
            # 알림만 실패하면 휴가는 유지하고 알림만 사람이 보냅니다 (docs/policy.md).
            return {"status": "MANUAL_REQUIRED", "error": f"notify: {e}"}
        return {"status": "SUCCEEDED", "completed_steps": state["completed_steps"] + ["notify"]}

    def go(next_node: str, on_fail: str = END):
        return lambda state: on_fail if state["status"] == "FAILED" else next_node

    g = StateGraph(LeaveState)
    for node in (validate, plan, request_approval, wait_approval, recheck_balance, add_calendar, deduct_leave, notify):
        g.add_node(node.__name__, node)
    g.add_node("compensate", lambda state: compensate(state, tools))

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
    g.add_conditional_edges("deduct_leave", go("notify", "compensate"), ["notify", "compensate"])
    g.add_edge("notify", END)
    g.add_edge("compensate", END)
    return g.compile(checkpointer=checkpointer)
