"""신청 한 건의 상태. 필드를 바꾸면 세 사람 코드에 모두 영향이 가므로 합의 후 수정합니다."""

from typing import Literal, TypedDict

Status = Literal[
    "RECEIVED",
    "VALIDATED",
    "PLANNED",
    "WAITING_APPROVAL",
    "EXECUTING",
    "SUCCEEDED",
    "REJECTED",
    "FAILED",
    "COMPENSATING",
    "COMPENSATED",
    "MANUAL_REQUIRED",
]


class LeaveState(TypedDict, total=False):
    run_id: str  # 내부 실행 번호. LangGraph thread_id로도 씁니다.
    payload: dict  # 받은 신청 원본 (event_id, employee, text)
    status: Status

    kind: str  # "휴가", "오전 반차", "오후 반차"
    start: str  # YYYY-MM-DD
    end: str  # YYYY-MM-DD, 이날까지 휴가
    reason: str
    days: float  # 차감할 일수. 반차는 0.5
    llm_attempts: int  # LLM에 물어본 횟수
    balance: float  # 승인 화면에 보여줄 신청 시점의 남은 연차

    approver: str
    completed_steps: list[str]  # 성공한 외부 변경: "calendar", "ledger", "notify"
    calendar_event_id: str
    error: str
