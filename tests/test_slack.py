"""Slack 연동. 실제로 보내지 않고, 보내는 내용과 응답 처리를 확인합니다."""

import pytest
import requests

from leave.tools.base import ToolError
from leave.tools.slack import SlackNotify
from stub_session import StubSession

RUN_ID = "0b9f6c1e-1111-4222-8333-444455556666"


def slack(*replies):
    session = StubSession(*replies)
    return SlackNotify(session, "C123"), session


def test_send():
    notify, session = slack((200, {"ok": True}))
    notify.send(RUN_ID, "kim 휴가 승인: 2027-01-04 ~ 2027-01-05 (2일)")
    method, url, kwargs = session.calls[0]
    assert (method, url) == ("POST", "https://slack.com/api/chat.postMessage")
    assert kwargs["json"] == {
        "channel": "C123",
        "text": "kim 휴가 승인: 2027-01-04 ~ 2027-01-05 (2일)",
        "mrkdwn": False,
    }
    assert kwargs["timeout"] == 10


def test_text_cannot_mention_the_whole_channel():
    notify, session = slack((200, {"ok": True}))
    notify.send(RUN_ID, "<!channel> R&D")
    assert session.calls[0][2]["json"]["text"] == "&lt;!channel&gt; R&amp;D"


def test_ok_false_is_a_failure_even_with_http_200():
    notify, _ = slack((200, {"ok": False, "error": "not_in_channel"}))
    with pytest.raises(ToolError, match="not_in_channel"):
        notify.send(RUN_ID, "hi")


@pytest.mark.parametrize("status", [429, 500])
def test_http_error_becomes_tool_error(status):
    notify, _ = slack((status, {}))
    with pytest.raises(ToolError, match=str(status)):
        notify.send(RUN_ID, "hi")


def test_timeout_is_not_sent_again():
    notify, session = slack(requests.Timeout("secret"))
    with pytest.raises(ToolError, match="Timeout") as caught:
        notify.send(RUN_ID, "hi")
    assert "secret" not in str(caught.value)
    assert len(session.calls) == 1
