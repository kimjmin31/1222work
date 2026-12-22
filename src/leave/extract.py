"""신청 문장에서 기간과 사유를 뽑고, 차감 일수를 계산합니다. 담당: A"""

from collections.abc import Callable
from datetime import date, timedelta

import holidays
from pydantic import BaseModel

MAX_ATTEMPTS = 3


class LeaveRequest(BaseModel):
    """웹훅으로 받는 신청 형식."""

    event_id: str
    employee: str
    text: str


class Extraction(BaseModel):
    """LLM이 지켜야 할 출력 형식. 문장에 날짜가 없으면 지어내지 않고 null로 둡니다."""

    start: date | None
    end: date | None
    reason: str


# 문장을 받아 Extraction을 돌려주는 함수. 형식이 틀리면 ValueError, 호출 자체가 실패하면 ExtractorUnavailable을 던집니다.
Extractor = Callable[[str], Extraction]


class ExtractorUnavailable(Exception):
    """LLM 호출 실패 (인증, 네트워크, 응답 지연)."""


class ExtractionFailed(Exception):
    def __init__(self, message: str, attempts: int):
        super().__init__(message)
        self.attempts = attempts


def extract(extractor: Extractor, text: str) -> tuple[Extraction, int]:
    """추출 결과와 시도 횟수. 형식이 틀린 출력만 다시 시도합니다."""
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            found = extractor(text)
        except ExtractorUnavailable as e:
            raise ExtractionFailed(f"LLM을 호출하지 못했습니다: {e}", attempt) from e
        except ValueError as e:
            error = e
            continue
        # 여기부터는 신청 내용의 문제라 다시 물어보지 않습니다.
        if found.start is None or found.end is None:
            raise ExtractionFailed("신청 문장에서 휴가 기간을 찾지 못했습니다", attempt)
        if found.end < found.start:
            raise ExtractionFailed("종료일이 시작일보다 빠릅니다", attempt)
        return found, attempt
    raise ExtractionFailed(f"LLM 출력 형식이 {MAX_ATTEMPTS}번 모두 틀렸습니다: {error}", MAX_ATTEMPTS)


def count_days(start: date, end: date) -> int:
    """차감할 연차 일수. 주말과 한국 공휴일은 뺍니다 (임시 규칙, docs/problem.md)."""
    korean_holidays = holidays.KR()
    days = (start + timedelta(n) for n in range((end - start).days + 1))
    return sum(day.weekday() < 5 and day not in korean_holidays for day in days)
