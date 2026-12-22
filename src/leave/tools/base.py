"""외부 도구의 함수 형식. 가짜 도구와 실제 도구가 똑같이 지킵니다.

변경 함수는 모두 run_id를 받습니다. 응답이 끊겼을 때 이 번호로 조회해
이미 처리됐는지 확인하기 위해서입니다.
"""

from dataclasses import dataclass
from typing import Protocol


class ToolError(Exception):
    """외부 도구 호출 실패. 실제 연동 코드는 각 서비스의 오류를 이것으로 바꿔 던집니다."""


class CalendarTool(Protocol):
    def find_event(self, run_id: str) -> str | None:
        """이 신청으로 만든 일정의 ID. 없으면 None."""

    def create_event(self, run_id: str, employee: str, start: str, end: str) -> str:
        """휴가 일정을 등록하고 일정 ID를 돌려줍니다. end 날짜도 휴가에 포함됩니다."""

    def delete_event(self, event_id: str) -> None: ...


class LedgerTool(Protocol):
    def get_balance(self, employee: str) -> int: ...

    def is_deducted(self, run_id: str) -> bool:
        """이 신청으로 이미 연차를 차감했는지."""

    def deduct(self, run_id: str, employee: str, days: int) -> None: ...

    def restore(self, run_id: str, employee: str, days: int) -> None:
        """이 신청이 차감한 일수를 되돌립니다."""


class NotifyTool(Protocol):
    def send(self, run_id: str, text: str) -> None: ...


@dataclass
class Tools:
    calendar: CalendarTool
    ledger: LedgerTool
    notify: NotifyTool
