"""실행 도중 실패했을 때의 복구. 담당: C"""

from leave.state import LeaveState
from leave.tools.base import Tools


def compensate(state: LeaveState, tools: Tools) -> dict:
    # TODO(C): completed_steps를 거꾸로 되돌리고 다시 조회해 COMPENSATED로 끝냅니다.
    # 응답이 끊긴 단계는 completed_steps에 없어도 처리됐을 수 있으니
    # calendar.find_event, ledger.is_deducted로 먼저 확인합니다.
    # 지금은 아무것도 되돌리지 않고 사람에게 넘깁니다.
    return {"status": "MANUAL_REQUIRED"}
