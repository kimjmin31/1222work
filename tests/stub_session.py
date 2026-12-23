"""실제 서비스 대신 정해 둔 응답을 돌려주는 연결. 연동 테스트 세 개가 함께 씁니다."""

from types import SimpleNamespace


class StubSession:
    """정해 둔 응답을 차례로 돌려줍니다. 예외를 넣으면 던집니다."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls = []

    def request(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        status, body = reply
        return SimpleNamespace(status_code=status, ok=status < 400, json=lambda: body)
