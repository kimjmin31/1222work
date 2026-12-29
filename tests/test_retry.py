"""재시도 층(leave/retry.py) 단위 시험. 담당: C. 실제로 기다리지 않도록 sleep을 바꿔 끼웁니다."""

import pytest
import requests

from leave.retry import AIRTABLE_RATE_LIMIT_WAIT, classify, with_retry
from leave.tools.base import ToolError
from leave.tools.fake import fake_tools


def timeout(message="Google Calendar POST: ReadTimeout"):
    try:
        raise requests.ReadTimeout()
    except requests.ReadTimeout as e:
        return _chain(ToolError(message), e)


def _chain(error, cause):
    error.__cause__ = cause
    return error


@pytest.mark.parametrize(
    "error, service, retry, wait",
    [
        (timeout(), "calendar", True, None),
        (ToolError("Airtable PATCH: ConnectTimeout"), "ledger", True, None),
        (ToolError("Airtable PATCH: 500"), "ledger", True, None),
        (ToolError("Google Calendar GET: 503"), "calendar", True, None),
        (ToolError("Airtable GET: 429"), "ledger", True, AIRTABLE_RATE_LIMIT_WAIT),
        (ToolError("Slack: 429"), "notify", True, None),
        (ToolError("Slack: ratelimited"), "notify", True, None),
        (ToolError("Google Calendar POST: 400"), "calendar", False, None),
        (ToolError("Google Calendar POST: 403"), "calendar", False, None),
        (ToolError("Airtable GET: 401"), "ledger", False, None),
        (ToolError("연차 기록에 없는 직원: park"), "ledger", False, None),
        (ToolError("Slack: channel_not_found"), "notify", False, None),
    ],
)
def test_classify(error, service, retry, wait):
    verdict = classify(error, service)
    assert verdict.retry is retry
    assert verdict.wait == wait


def test_tool_can_say_retryable_itself():
    error = ToolError("새 형식")
    error.retryable, error.retry_after = True, 7
    assert (classify(error, "notify").retry, classify(error, "notify").wait) == (True, 7)


class Recorder:
    def __init__(self):
        self.sleeps, self.events = [], []

    def sleep(self, seconds):
        self.sleeps.append(seconds)

    def on_retry(self, service, action, attempt, error, next_step):
        self.events.append((service, action, attempt, next_step))


@pytest.fixture
def rec():
    return Recorder()


def failing(times, error_factory, then):
    """처음 times번은 실패하고 그 뒤에는 then을 부릅니다."""
    calls = []

    def call(*args):
        calls.append(args)
        if len(calls) <= times:
            raise error_factory()
        return then(*args)

    call.calls = calls
    return call


def test_read_is_retried_with_backoff(rec):
    tools = fake_tools()
    tools.ledger.get_balance = failing(2, lambda: ToolError("Airtable GET: 502"), tools.ledger.get_balance)
    wrapped = with_retry(tools, rec.sleep, rec.on_retry)
    assert wrapped.ledger.get_balance("kim") == 15
    assert rec.sleeps == [1, 2]
    assert len(tools.ledger.get_balance.calls) == 3


def test_gives_up_after_three_attempts(rec):
    tools = fake_tools()
    tools.ledger.get_balance = failing(9, lambda: ToolError("Airtable GET: 500"), tools.ledger.get_balance)
    with pytest.raises(ToolError, match="500"):
        with_retry(tools, rec.sleep, rec.on_retry).ledger.get_balance("kim")
    assert len(tools.ledger.get_balance.calls) == 3
    assert rec.events[-1][-1] == "중단"


def test_client_error_is_not_retried(rec):
    tools = fake_tools()
    tools.calendar.create_event = failing(1, lambda: ToolError("Google Calendar POST: 400"), tools.calendar.create_event)
    with pytest.raises(ToolError):
        with_retry(tools, rec.sleep).calendar.create_event("r-1", "kim", "휴가", "2027-01-04", "2027-01-05", None)
    assert rec.sleeps == []
    assert len(tools.calendar.create_event.calls) == 1


def test_lost_create_response_is_found_not_sent_again(rec):
    tools = fake_tools()
    real_create = tools.calendar.create_event
    calls = []

    def created_but_no_answer(*args):
        calls.append(args)
        real_create(*args)
        raise timeout()

    tools.calendar.create_event = created_but_no_answer
    event_id = with_retry(tools, rec.sleep, rec.on_retry).calendar.create_event(
        "r-1", "kim", "휴가", "2027-01-04", "2027-01-05", None
    )
    assert event_id == "event-r-1"
    assert len(calls) == 1  # 다시 등록하지 않음
    assert len(tools.calendar.events) == 1
    assert rec.events[-1][-1] == "조회해 보니 이미 처리됨"


def test_create_not_done_is_sent_again(rec):
    tools = fake_tools()
    tools.calendar.create_event = failing(1, timeout, tools.calendar.create_event)
    event_id = with_retry(tools, rec.sleep).calendar.create_event("r-1", "kim", "휴가", "2027-01-04", "2027-01-05", None)
    assert event_id == "event-r-1"
    assert len(tools.calendar.create_event.calls) == 2


def test_unknown_result_and_check_fails_is_not_sent_again(rec):
    tools = fake_tools()
    tools.ledger.deduct = failing(9, lambda: ToolError("Airtable PATCH: ReadTimeout"), tools.ledger.deduct)
    tools.ledger.is_deducted = failing(9, lambda: ToolError("Airtable GET: 503"), tools.ledger.is_deducted)
    with pytest.raises(ToolError, match="처리 여부 조회 실패"):
        with_retry(tools, rec.sleep).ledger.deduct("r-1", "kim", 2)
    assert len(tools.ledger.deduct.calls) == 1  # 모르는 채로 다시 차감하지 않음


def test_airtable_rate_limit_waits_30_seconds(rec):
    tools = fake_tools()
    tools.ledger.get_balance = failing(1, lambda: ToolError("Airtable GET: 429"), tools.ledger.get_balance)
    with_retry(tools, rec.sleep).ledger.get_balance("kim")
    assert rec.sleeps == [30]


def test_restore_timeout_checks_before_sending_again(rec):
    tools = fake_tools()
    tools.ledger.deduct("r-1", "kim", 2)
    real_restore = tools.ledger.restore
    calls = []

    def restored_but_no_answer(*args):
        calls.append(args)
        real_restore(*args)
        raise ToolError("Airtable DELETE: ReadTimeout")

    tools.ledger.restore = restored_but_no_answer
    with_retry(tools, rec.sleep).ledger.restore("r-1", "kim", 2)
    assert len(calls) == 1
    assert tools.ledger.balances["kim"] == 15  # 두 번 복원되지 않음


def test_slack_timeout_is_not_sent_again(rec):
    tools = fake_tools()
    tools.notify.send = failing(9, lambda: ToolError("Slack: ReadTimeout"), tools.notify.send)
    with pytest.raises(ToolError, match="Slack: ReadTimeout"):
        with_retry(tools, rec.sleep).notify.send("r-1", "안내")
    assert len(tools.notify.send.calls) == 1
    assert rec.sleeps == []


def test_slack_server_error_is_not_sent_again(rec):
    tools = fake_tools()
    tools.notify.send = failing(9, lambda: ToolError("Slack: 503"), tools.notify.send)
    with pytest.raises(ToolError):
        with_retry(tools, rec.sleep).notify.send("r-1", "안내")
    assert len(tools.notify.send.calls) == 1


def test_slack_rate_limit_is_sent_again(rec):
    tools = fake_tools()
    tools.notify.send = failing(1, lambda: ToolError("Slack: 429"), tools.notify.send)
    with_retry(tools, rec.sleep).notify.send("r-1", "안내")
    assert tools.notify.messages == ["안내"]
    assert rec.sleeps == [1]


def test_google_login_connection_failure_is_retried():
    assert classify(ToolError("Google Calendar POST: TransportError"), "calendar").retry
    assert not classify(ToolError("Google Calendar POST: RefreshError"), "calendar").retry  # 키가 잘못된 경우
