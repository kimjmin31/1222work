"""메모리에만 저장하는 가짜 도구. 외부 서비스에 연결하지 않습니다."""

import re

from leave.extract import Extraction
from leave.tools.base import ToolError, Tools
# TODO(B): 이 형식대로 Google Calendar, Airtable, Slack 연동을 같은 폴더의 새 파일에 만듭니다.


class FakeCalendar:
    def __init__(self):
        self.events: dict[str, dict] = {}

    def find_event(self, run_id):
        return next((i for i, e in self.events.items() if e["run_id"] == run_id), None)

    def create_event(self, run_id, employee, kind, start, end, hours):
        event_id = f"event-{run_id}"
        self.events[event_id] = {
            "run_id": run_id,
            "employee": employee,
            "kind": kind,
            "start": start,
            "end": end,
            "hours": hours,
        }
        return event_id

    def delete_event(self, event_id):
        self.events.pop(event_id, None)


class FakeLedger:
    def __init__(self, balances: dict[str, float]):
        self.balances = dict(balances)
        self.deductions: dict[str, float] = {}

    def get_balance(self, employee):
        if employee not in self.balances:
            raise ToolError(f"연차 기록에 없는 직원: {employee}")
        return self.balances[employee]

    def is_deducted(self, run_id):
        return run_id in self.deductions

    def deduct(self, run_id, employee, days):
        self.balances[employee] -= days
        self.deductions[run_id] = days

    def restore(self, run_id, employee, days):
        self.balances[employee] += days
        del self.deductions[run_id]


class FakeNotify:
    def __init__(self):
        self.messages: list[str] = []

    def send(self, run_id, text):
        self.messages.append(text)


def fake_extractor(text: str) -> Extraction:
    """LLM 대신 문장에 적힌 YYYY-MM-DD 날짜와 "오전 반차", "오후 반차"만 읽습니다."""
    half = re.search("(오전|오후) 반차", text)
    kind = half[0] if half else None if "반차" in text else "휴가"
    dates = re.findall(r"\d{4}-\d{2}-\d{2}", text)
    return Extraction(kind=kind, start=dates[0] if dates else None, end=dates[-1] if dates else None, reason=text)


def fake_tools() -> Tools:
    return Tools(FakeCalendar(), FakeLedger({"kim": 15, "lee": 1}), FakeNotify())
