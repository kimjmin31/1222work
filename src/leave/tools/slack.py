"""Slack 알림 연동. 담당: B

보낸 메시지는 되돌리거나 조회할 수 없습니다. 결과를 알 수 없을 때 다시 보내지 않습니다 (docs/policy.md).
"""

import os

import requests
from dotenv import load_dotenv

from leave.tools.base import ToolError

URL = "https://slack.com/api/chat.postMessage"
TIMEOUT = 10  # 초 (docs/policy.md)


class SlackNotify:
    def __init__(self, session: requests.Session, channel_id: str):
        self._session = session
        self._channel_id = channel_id

    def send(self, run_id, text):
        # 이름에 <!channel> 같은 글자가 있어도 전체 호출이 되지 않게 바꿉니다.
        text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        body = {"channel": self._channel_id, "text": text, "mrkdwn": False}
        try:
            response = self._session.request("POST", URL, json=body, timeout=TIMEOUT)
        except requests.RequestException as e:
            raise ToolError(f"Slack: {type(e).__name__}") from e
        if not response.ok:
            raise ToolError(f"Slack: {response.status_code}")
        # Slack은 실패해도 HTTP 200을 줄 수 있어 ok 값을 따로 봅니다.
        result = response.json()
        if not result["ok"]:
            raise ToolError(f"Slack: {result['error']}")


def notify_from_env() -> SlackNotify:
    load_dotenv(override=True)  # 컴퓨터에 남아 있는 예전 환경 변수보다 .env를 우선합니다
    session = requests.Session()
    session.headers["Authorization"] = f"Bearer {os.environ['SLACK_BOT_TOKEN']}"
    return SlackNotify(session, os.environ["SLACK_CHANNEL_ID"])
