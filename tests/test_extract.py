"""LLM 추출과 연차 계산. OpenAI 서버 대신 정해진 응답을 돌려줍니다."""

import json
from datetime import date

import httpx2
import pytest
from openai import OpenAI

from leave.extract import MAX_ATTEMPTS, ExtractionFailed, count_days, extract
from leave.llm import openai_extractor


def llm_answering(*answers):
    """answers를 차례로 돌려주는 추출 함수와 보낸 요청 목록. 숫자는 HTTP 오류 코드입니다."""
    sent = []

    def reply(request):
        answer = answers[len(sent)]
        sent.append(json.loads(request.content))
        if isinstance(answer, int):
            return httpx2.Response(answer, json={"error": {"message": "key sk-secret"}})
        message = {
            "id": "m",
            "type": "message",
            "role": "assistant",
            "status": "completed",
            "content": [{"type": "output_text", "text": json.dumps(answer), "annotations": []}],
        }
        return httpx2.Response(
            200,
            json={
                "id": "r",
                "object": "response",
                "created_at": 0,
                "model": "test",
                "status": "completed",
                "parallel_tool_calls": True,
                "tool_choice": "auto",
                "tools": [],
                "output": [message],
            },
        )

    client = OpenAI(api_key="test", max_retries=0, http_client=httpx2.Client(transport=httpx2.MockTransport(reply)))
    return openai_extractor(client, "test"), sent


GOOD = {"kind": "휴가", "start": "2027-01-04", "end": "2027-01-05", "reason": "여행"}
BAD = {"start": "다음 주 월요일"}


def test_reads_answer_and_sends_today():
    extractor, sent = llm_answering(GOOD)
    found, attempts = extract(extractor, "다음 주 월, 화 여행")
    assert (found.start, found.end, found.reason, attempts) == (date(2027, 1, 4), date(2027, 1, 5), "여행", 1)
    assert sent[0]["input"] == "다음 주 월, 화 여행"
    assert "오늘은 20" in sent[0]["instructions"]
    assert sent[0]["text"]["format"]["strict"] is True


def test_retries_bad_format_then_succeeds():
    extractor, _ = llm_answering(BAD, GOOD)
    assert extract(extractor, "신청")[1] == 2


@pytest.mark.parametrize(
    "answers, attempts",
    [
        ([BAD] * MAX_ATTEMPTS, MAX_ATTEMPTS),
        ([{"kind": "휴가", "start": None, "end": None, "reason": "쉬고 싶음"}], 1),
        ([{**GOOD, "kind": None}], 1),
        ([{**GOOD, "kind": "오전 반차"}], 1),
        ([{**GOOD, "end": "2027-01-03"}], 1),
        ([401], 1),
    ],
)
def test_stops_safely(answers, attempts):
    extractor, sent = llm_answering(*answers)
    with pytest.raises(ExtractionFailed) as failed:
        extract(extractor, "신청")
    assert failed.value.attempts == len(sent) == attempts
    assert "sk-secret" not in str(failed.value)


@pytest.mark.parametrize(
    "start, end, days",
    [
        (date(2027, 1, 4), date(2027, 1, 4), 1),
        (date(2027, 1, 8), date(2027, 1, 11), 2),  # 금요일부터 월요일
        (date(2027, 2, 5), date(2027, 2, 10), 2),  # 설 연휴와 대체 휴일
        (date(2026, 12, 31), date(2027, 1, 4), 2),  # 해를 넘기고 신정 포함
        (date(2027, 1, 9), date(2027, 1, 10), 0),  # 주말만
    ],
)
def test_count_days(start, end, days):
    assert count_days("휴가", start, end) == days


@pytest.mark.parametrize("kind", ["오전 반차", "오후 반차"])
@pytest.mark.parametrize("day, days", [(date(2027, 1, 8), 0.5), (date(2027, 1, 9), 0), (date(2027, 2, 9), 0)])
def test_count_half_day(kind, day, days):
    assert count_days(kind, day, day) == days
