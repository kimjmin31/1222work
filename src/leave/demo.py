"""가짜 도구로 신청부터 승인까지 실행합니다: python -m leave.demo [--reject]"""

import sys

from leave.service import LeaveService
from leave.tools.fake import fake_extractor, fake_tools


def show(title, state, tools):
    print(f"[{title}] {state['status']}")
    print(f"  캘린더 {len(tools.calendar.events)}건, 남은 연차 {tools.ledger.balances['kim']}일, 알림 {len(tools.notify.messages)}건")


if __name__ == "__main__":
    tools = fake_tools()
    service = LeaveService(tools, fake_extractor)
    state = service.submit(
        {"event_id": "demo-1", "employee": "kim", "text": "2027-01-04부터 2027-01-05까지 개인 사정으로 쉬겠습니다"}
    )
    show("신청 후", state, tools)
    approved = "--reject" not in sys.argv
    state = service.decide(state["run_id"], approved=approved, approver="manager")
    show("승인 후" if approved else "거절 후", state, tools)
