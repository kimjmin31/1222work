"""실행 도중 실패했을 때의 복구. 담당: C

캘린더 등록이나 연차 차감이 실패하면 흐름이 이 함수로 옵니다 (graph.py).
바꾼 순서의 반대로 연차를 먼저 복원하고 일정을 지운 뒤, 다시 조회해 정말 되돌려졌는지 확인합니다.

completed_steps만 믿지 않습니다. 응답이 끊긴 단계는 실제로 처리됐어도 completed_steps에 없기 때문에,
ledger.is_deducted와 calendar.find_event로 실제 상태를 먼저 확인합니다.

하나라도 되돌리지 못했거나 확인하지 못하면 MANUAL_REQUIRED로 멈추고,
승인자가 기록만 보고 정리할 수 있게 남은 일을 적습니다 (docs/policy.md '수동 처리 담당자').
"""

from leave.state import LeaveState
from leave.tools.base import ToolError, Tools


def compensate(state: LeaveState, tools: Tools) -> dict:
    run_id = state["run_id"]
    employee = state["payload"]["employee"]
    first_error = state.get("error", "알 수 없는 실패")

    done: list[str] = []  # 되돌린 것
    problems: list[str] = []  # 되돌리기 중 실패한 것
    todo: list[str] = []  # 사람이 해야 할 일

    # 1. 연차: 차감한 기록이 있을 때만 복원합니다. 없는데 restore를 부르면 연차가 늘어날 수 있습니다.
    try:
        deducted = tools.ledger.is_deducted(run_id)
    except ToolError as e:
        problems.append(f"연차 차감 여부 조회 실패({e})")
        todo.append(f"Airtable에서 신청 {run_id}로 {employee}의 연차가 차감됐는지 확인하고, 차감됐으면 {state.get('days')}일 복원")
    else:
        if deducted:
            try:
                tools.ledger.restore(run_id, employee, state["days"])
                if tools.ledger.is_deducted(run_id):
                    raise ToolError("복원 후 다시 조회해도 차감 기록이 남아 있습니다")
            except ToolError as e:
                problems.append(f"연차 복원 실패({e})")
                # 응답만 끊겼을 수도 있으니 바로 복원하지 말고 먼저 확인하게 적습니다.
                todo.append(f"Airtable에서 신청 {run_id}의 차감 기록이 남아 있는지 확인하고, 남아 있으면 {employee}의 연차 {state['days']}일 복원")
            else:
                done.append(f"연차 {state['days']}일 복원")

    # 2. 일정: 응답이 끊기면 상태에 일정 ID가 없으므로 find_event가 돌려준 ID로 지웁니다.
    period = f"{state.get('start')}~{state.get('end')}"
    try:
        event_id = tools.calendar.find_event(run_id)
    except ToolError as e:
        problems.append(f"일정 조회 실패({e})")
        todo.append(f"캘린더에서 {employee}의 {period} 일정(신청 {run_id})이 있는지 확인하고, 있으면 삭제")
    else:
        if event_id is not None:
            try:
                tools.calendar.delete_event(event_id)
                if tools.calendar.find_event(run_id) is not None:
                    raise ToolError("삭제 후 다시 조회해도 일정이 남아 있습니다")
            except ToolError as e:
                problems.append(f"일정 삭제 실패({e})")
                todo.append(f"캘린더에서 {employee}의 {period} 일정(일정 ID {event_id})이 남아 있는지 확인하고, 남아 있으면 삭제")
            else:
                done.append(f"일정 {event_id} 삭제")

    # 첫 실패 이유는 지우지 않고 뒤에 덧붙입니다.
    if problems:
        detail = f"{first_error} / 되돌리기 실패: {', '.join(problems)}"
        if done:
            detail += f" / 되돌린 것: {', '.join(done)}"
        return {"status": "MANUAL_REQUIRED", "error": f"{detail} / 남은 일: {'; '.join(todo)}"}

    summary = ", ".join(done) if done else "바뀐 것이 없어 되돌릴 것 없음"
    return {"status": "COMPENSATED", "error": f"{first_error} / 되돌림 완료: {summary}"}
