"""신청 문장에서 종류와 기간, 사유를 뽑고, 차감 일수를 계산합니다. 담당: A"""

from collections.abc import Callable
from datetime import date, timedelta
from typing import Literal

import holidays
from pydantic import BaseModel

MAX_ATTEMPTS = 3

# 반차 시간. 근무 09~18시, 점심 12~13시를 기준으로 4시간씩입니다.
HALF_DAY_HOURS = {"오전 반차": ("09:00", "14:00"), "오후 반차": ("14:00", "18:00")}


class LeaveRequest(BaseModel):
    """웹훅으로 받는 신청 형식."""

    event_id: str
    employee: str
    text: str


class Extraction(BaseModel):
    """LLM이 지켜야 할 출력 형식. 문장에서 알 수 없는 값은 지어내지 않고 null로 둡니다."""

    kind: Literal["휴가", "오전 반차", "오후 반차"] | None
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
        if found.kind is None:
            raise ExtractionFailed("신청 종류를 알 수 없습니다. 반차는 오전·오후를 적고, 휴가와 반차는 따로 신청하세요", attempt)
        if found.start is None or found.end is None:
            raise ExtractionFailed("신청 문장에서 휴가 기간을 찾지 못했습니다", attempt)
        if found.end < found.start:
            raise ExtractionFailed("종료일이 시작일보다 빠릅니다", attempt)
        if found.kind in HALF_DAY_HOURS and found.start != found.end:
            raise ExtractionFailed("반차는 하루씩 신청해야 합니다", attempt)
        return found, attempt
    raise ExtractionFailed(f"LLM 출력 형식이 {MAX_ATTEMPTS}번 모두 틀렸습니다: {error}", MAX_ATTEMPTS)


def count_days(kind: str, start: date, end: date) -> float:
    """차감할 연차 일수. 반차는 0.5일입니다. 주말과 한국 공휴일은 뺍니다 (임시 규칙, docs/problem.md)."""
    korean_holidays = holidays.KR()
    days = (start + timedelta(n) for n in range((end - start).days + 1))
    working_days = sum(day.weekday() < 5 and day not in korean_holidays for day in days)
    return working_days / 2 if kind in HALF_DAY_HOURS else working_days
