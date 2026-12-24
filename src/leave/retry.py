"""외부 도구를 다시 시도하는 층. 담당: C

규칙은 docs/policy.md '응답 대기와 재시도'를 따릅니다.
- 처음을 포함해 최대 3번 시도하고, 사이에 1초와 2초를 쉽니다. 한 번에 10초 제한은 각 도구에 이미 있습니다.
- 조회는 그냥 다시 시도합니다.
- 등록, 차감, 삭제, 복원은 응답이 없다고 처리되지 않은 것이 아니므로, run_id로 먼저 조회하고 처리되지 않았을 때만 다시 시도합니다.
- Slack은 조회할 수 없으므로 응답 지연이나 서버 오류면 다시 보내지 않습니다. 한도 초과(429)는 보내지 않은 것이므로 다시 보냅니다.

도구 파일(tools/)은 고치지 않고 ToolError의 문구와 원인 예외로 다시 시도할 수 있는지 판단합니다.
판단은 classify 한 곳에만 있으므로, ToolError에 정보를 담기로 B와 정하면 이 함수만 바꿉니다.

연결 순서: 실제 도구 → (A의 실패 장치) → 재시도. 재시도가 가장 바깥이어야 일부러 낸 실패에도 재시도가 동작합니다.
"""

import re
import time
from collections.abc import Callable
from dataclasses import dataclass

import requests

from leave.tools.base import ToolError, Tools

MAX_ATTEMPTS = 3
BACKOFF = (1, 2)  # 초. 첫 번째와 두 번째 실패 뒤에 쉬는 시간
AIRTABLE_RATE_LIMIT_WAIT = 30  # 초. Airtable은 한도 초과 뒤 30초 동안 막습니다

# 요청이 서버에 닿았는지 모르는 오류. 종류 이름은 tools/의 ToolError 문구에 남습니다.
TRANSIENT_NAMES = {"Timeout", "ReadTimeout", "ConnectTimeout", "ConnectionError", "ChunkedEncodingError"}


@dataclass
class Verdict:
    retry: bool
    wait: float | None = None  # None이면 BACKOFF를 따름
    reason: str = ""


def classify(error: ToolError, service: str) -> Verdict:
    """이 오류를 다시 시도해도 되는지 정합니다. service: "calendar", "ledger", "notify"."""
    # B가 나중에 ToolError에 직접 담아 주면 그 값을 먼저 씁니다.
    if isinstance(getattr(error, "retryable", None), bool):
        return Verdict(error.retryable, getattr(error, "retry_after", None), "도구가 알려 줌")

    cause = error.__cause__
    if isinstance(cause, (requests.Timeout, requests.ConnectionError)):
        return Verdict(True, reason=f"응답 없음({type(cause).__name__})")

    message = str(error)
    if message.rsplit(": ", 1)[-1] in TRANSIENT_NAMES:
        return Verdict(True, reason="응답 없음")

    status = re.search(r": (\d{3})$", message)
    code = int(status[1]) if status else None
    if service == "notify" and message.endswith(": ratelimited"):
        code = 429  # Slack은 한도 초과를 HTTP 200과 ok=false로 줄 때가 있습니다
    if code == 429:
        # Slack의 Retry-After는 지금 ToolError에 담기지 않아 1초, 2초로 쉽니다 (한계: docs/policy.md).
        wait = AIRTABLE_RATE_LIMIT_WAIT if service == "ledger" else None
        return Verdict(True, wait, "호출 한도 초과")
    if code is not None and code >= 500:
        return Verdict(True, reason=f"서버 오류({code})")
    # 그 밖의 4xx(Google 403 포함)와 알 수 없는 오류는 다시 시도하지 않습니다.
    # Google 403은 권한 오류인지 한도 초과인지 문구만으로 구분할 수 없어 안전한 쪽을 고릅니다.
    return Verdict(False, reason="다시 시도하지 않는 오류")


# (도구, 작업, 실패한 횟수, 오류, 다음 행동)에 키워드 run_id, external_id가 붙습니다.
OnRetry = Callable[..., None]


class _Retrier:
    def __init__(self, service: str, sleep: Callable[[float], None], on_retry: OnRetry | None):
        self._service = service
        self._sleep = sleep
        self._on_retry = on_retry or (lambda *args, **kwargs: None)

    def run(self, action: str, call: Callable, already_done: Callable[[], bool] | None = None, run_id=None, external_id=None):
        """call을 최대 3번 시도합니다.

        already_done이 있으면 변경 작업입니다. 다시 시도하기 전에 이미 처리됐는지 조회하고,
        처리됐으면 다시 부르지 않습니다. 조회도 실패하면 처리 여부를 모르는 채로 다시 부르지 않고 오류를 냅니다.
        """
        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                return call()
            except ToolError as error:
                verdict = classify(error, self._service)
                if not verdict.retry or attempt == MAX_ATTEMPTS:
                    self._on_retry(self._service, action, attempt, error, "중단", run_id=run_id, external_id=external_id)
                    raise
                self._sleep(verdict.wait if verdict.wait is not None else BACKOFF[attempt - 1])
                if already_done is not None:
                    try:
                        if already_done():
                            self._on_retry(self._service, action, attempt, error, "조회해 보니 이미 처리됨", run_id=run_id, external_id=external_id)
                            return None
                    except ToolError as check_error:
                        self._on_retry(self._service, action, attempt, error, f"처리 여부 조회 실패({check_error})", run_id=run_id, external_id=external_id)
                        raise ToolError(f"{error} / 처리 여부 조회 실패: {check_error}") from error
                self._on_retry(self._service, action, attempt, error, f"다시 시도({verdict.reason})", run_id=run_id, external_id=external_id)


class RetryingCalendar:
    def __init__(self, inner, retrier: _Retrier):
        self._inner, self._r = inner, retrier

    def find_event(self, run_id):
        return self._r.run("find_event", lambda: self._inner.find_event(run_id), run_id=run_id)

    def create_event(self, run_id, employee, kind, start, end, hours):
        found: list[str] = []

        def already_done():
            event_id = self._inner.find_event(run_id)
            if event_id is not None:
                found.append(event_id)
            return event_id is not None

        event_id = self._r.run(
            "create_event",
            lambda: self._inner.create_event(run_id, employee, kind, start, end, hours),
            already_done,
            run_id=run_id,
        )
        return found[-1] if event_id is None and found else event_id

    def delete_event(self, event_id):
        # 이미 지운 일정을 다시 지워도 오류가 아니므로(410) 그냥 다시 시도합니다.
        # 지워졌는지는 compensate가 find_event로 다시 확인합니다.
        return self._r.run("delete_event", lambda: self._inner.delete_event(event_id), external_id=event_id)


class RetryingLedger:
    def __init__(self, inner, retrier: _Retrier):
        self._inner, self._r = inner, retrier

    def get_balance(self, employee):
        return self._r.run("get_balance", lambda: self._inner.get_balance(employee))

    def is_deducted(self, run_id):
        return self._r.run("is_deducted", lambda: self._inner.is_deducted(run_id), run_id=run_id)

    def deduct(self, run_id, employee, days):
        self._r.run(
            "deduct", lambda: self._inner.deduct(run_id, employee, days), lambda: self._inner.is_deducted(run_id), run_id=run_id
        )

    def restore(self, run_id, employee, days):
        self._r.run(
            "restore",
            lambda: self._inner.restore(run_id, employee, days),
            lambda: not self._inner.is_deducted(run_id),
            run_id=run_id,
        )


class RetryingNotify:
    def __init__(self, inner, retrier: _Retrier):
        self._inner, self._r = inner, retrier

    def send(self, run_id, text):
        def call():
            try:
                return self._inner.send(run_id, text)
            except ToolError as error:
                # 한도 초과만 보내지 않은 것이 확실합니다. 나머지는 이미 보냈을 수 있어 다시 보내지 않습니다.
                if classify(error, "notify").reason != "호출 한도 초과":
                    raise _NoRetry(error) from error
                raise

        try:
            return self._r.run("send", call, run_id=run_id)
        except _NoRetry as stop:
            raise stop.error from stop.error.__cause__


class _NoRetry(ToolError):
    def __init__(self, error: ToolError):
        super().__init__(str(error))
        self.error = error
        self.retryable = False


def audit_retries(audit) -> OnRetry:
    """재시도와 중단을 감사로그(audit.py)에 한 줄씩 남기는 on_retry. 첫 시도에 성공하면 남기지 않습니다."""

    def on_retry(service, action, attempt, error, next_step, run_id=None, external_id=None):
        audit.write(
            run_id=run_id,
            node="retry",
            tool=service,
            action=action,
            external_id=external_id,
            ok=False,
            retries=attempt,
            error=f"{error} → {next_step}",
        )

    return on_retry


def with_retry(tools: Tools, sleep: Callable[[float], None] = time.sleep, on_retry: OnRetry | None = None) -> Tools:
    """세 도구를 재시도 층으로 감쌉니다. 시험에서는 sleep을 바꿔 끼워 실제로 기다리지 않습니다."""
    return Tools(
        RetryingCalendar(tools.calendar, _Retrier("calendar", sleep, on_retry)),
        RetryingLedger(tools.ledger, _Retrier("ledger", sleep, on_retry)),
        RetryingNotify(tools.notify, _Retrier("notify", sleep, on_retry)),
    )
