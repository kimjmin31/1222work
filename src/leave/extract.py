"""신청 문장에서 기간과 사유를 뽑고, 차감 일수를 계산합니다. 담당: A"""

import re
from datetime import date

from pydantic import BaseModel, model_validator


class LeaveRequest(BaseModel):
    """웹훅으로 받는 신청 형식."""

    event_id: str
    employee: str
    text: str


class Extraction(BaseModel):
    """LLM이 지켜야 할 출력 형식."""

    start: date
    end: date
    reason: str

    @model_validator(mode="after")
    def check_order(self):
        if self.end < self.start:
            raise ValueError("종료일이 시작일보다 빠릅니다")
        return self


def extract(text: str) -> Extraction:
    # TODO(A): LLM 호출로 교체. 형식이 틀리면 정해진 횟수만 재시도합니다.
    # 지금은 문장에 적힌 YYYY-MM-DD 날짜만 읽습니다.
    dates = re.findall(r"\d{4}-\d{2}-\d{2}", text)
    if not dates:
        raise ValueError("신청 문장에서 날짜를 찾지 못했습니다")
    return Extraction(start=dates[0], end=dates[-1], reason=text)


def count_days(start: date, end: date) -> int:
    # TODO(A): 팀이 정한 휴가 규칙 적용 (주말, 공휴일 제외 여부). 지금은 달력 날짜를 모두 셉니다.
    return (end - start).days + 1
