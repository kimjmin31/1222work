"""시험할 때만 일부러 실패를 내는 장치. 담당: A

설정을 켰을 때만 고른 곳에서 ToolError를 냅니다. 기본값은 꺼짐이라
아무것도 설정하지 않으면 평소와 똑같이 동작합니다. 코드를 고치지 않고
환경 변수 두 개로 실패할 곳과 횟수를 고릅니다.

    FAULT_AT=ledger_deduct,calendar_delete   쉼표로 여러 곳. 비어 있으면 꺼짐
    FAULT_MODE=once                          once(기본) 또는 always

실제 도구와 가짜 도구 모두에 씌울 수 있습니다. C의 재시도는 이 장치의
바깥을 감쌉니다. 반대로 감싸면 일부러 낸 실패에 재시도가 걸리지 않아 T6을
시험할 수 없습니다 (docs/decisions.md의 D5).
"""

import os
from dataclasses import dataclass, field

from leave.tools.base import ToolError, Tools

SPOTS = {
    "ledger_deduct": "연차 차감 실패 (T7)",
    "calendar_delete": "일정 삭제 실패 (T8)",
    "calendar_timeout": "일정은 등록됐는데 응답만 끊김 (T6)",
}
MODES = ("once", "always")


class FaultConfigError(Exception):
    """실패 장치 설정이 잘못됐습니다. 서버를 띄우기 전에 멈춥니다."""


@dataclass
class Faults:
    """어디서 몇 번 실패할지. 켜진 곳이 없으면 아무 일도 하지 않습니다."""

    spots: frozenset[str] = frozenset()
    mode: str = "once"
    fired: dict[str, int] = field(default_factory=dict)

    def __post_init__(self):
        unknown = sorted(self.spots - SPOTS.keys())
        if unknown:
            raise FaultConfigError(f"모르는 실패 지점: {', '.join(unknown)}. 쓸 수 있는 값: {', '.join(SPOTS)}")
        if self.mode not in MODES:
            raise FaultConfigError(f"모르는 실패 방식: {self.mode}. 쓸 수 있는 값: {', '.join(MODES)}")

    @classmethod
    def from_env(cls, environ: dict[str, str] | None = None) -> "Faults":
        environ = os.environ if environ is None else environ
        names = [name.strip() for name in environ.get("FAULT_AT", "").split(",") if name.strip()]
        return cls(frozenset(names), environ.get("FAULT_MODE", "").strip() or "once")

    @property
    def on(self) -> bool:
        return bool(self.spots)

    def hit(self, spot: str) -> bool:
        """이번 호출에서 실패를 낼지. 낸다고 답할 때만 횟수를 올립니다."""
        if spot not in self.spots:
            return False
        if self.mode == "once" and self.fired.get(spot):
            return False
        self.fired[spot] = self.fired.get(spot, 0) + 1
        return True

    def describe(self) -> str:
        """서버를 시작할 때 화면에 띄울 한 줄. 켜 둔 줄 모르고 시연하는 사고를 막습니다."""
        if not self.on:
            return "실패 장치: 꺼짐"
        how = "한 곳당 한 번만" if self.mode == "once" else "계속"
        where = ", ".join(f"{spot}({SPOTS[spot]})" for spot in sorted(self.spots))
        return f"[주의] 실패 장치가 켜져 있습니다. {how} 실패합니다 -> {where}"


def _fault(message: str, retryable: bool) -> ToolError:
    """일부러 낸 실패. C의 재시도가 문구 대신 retryable을 보고 판단합니다 (leave/retry.py의 classify).

    응답 끊김(T6)은 다시 시도할 수 있는 오류로, 차감·삭제 실패(T7, T8)는 다시 시도하지 않는 오류로 냅니다.
    차감 실패를 다시 시도할 수 있게 내면 once 방식에서는 두 번째 시도가 성공해 T7이 되돌리기까지 가지 않습니다.
    """
    error = ToolError(f"일부러 낸 실패: {message}")
    error.retryable = retryable
    return error


class FaultyCalendar:
    def __init__(self, inner, faults: Faults):
        self._inner, self._faults = inner, faults

    def find_event(self, run_id):
        return self._inner.find_event(run_id)

    def create_event(self, run_id, employee, kind, start, end, hours):
        # 등록을 실제로 끝낸 뒤에 응답만 끊습니다. 등록을 건너뛰고 오류만 내면
        # "처리됐는지 조회해서 이어 가기"를 시험할 수 없어 T6이 성립하지 않습니다.
        event_id = self._inner.create_event(run_id, employee, kind, start, end, hours)
        if self._faults.hit("calendar_timeout"):
            raise _fault("일정은 등록됐지만 응답이 끊겼습니다", retryable=True)
        return event_id

    def delete_event(self, event_id):
        if self._faults.hit("calendar_delete"):
            raise _fault("일정을 지우지 못했습니다", retryable=False)
        self._inner.delete_event(event_id)


class FaultyLedger:
    def __init__(self, inner, faults: Faults):
        self._inner, self._faults = inner, faults

    def get_balance(self, employee):
        return self._inner.get_balance(employee)

    def is_deducted(self, run_id):
        return self._inner.is_deducted(run_id)

    def deduct(self, run_id, employee, days):
        # 차감하기 전에 실패합니다. 차감한 뒤 실패하면 T7의 "연차가 그대로"가 성립하지 않습니다.
        if self._faults.hit("ledger_deduct"):
            raise _fault("연차를 차감하지 못했습니다", retryable=False)
        self._inner.deduct(run_id, employee, days)

    def restore(self, run_id, employee, days):
        self._inner.restore(run_id, employee, days)


def with_faults(tools: Tools, faults: Faults) -> Tools:
    """실패 장치를 씌운 도구. 꺼져 있으면 받은 도구를 그대로 돌려줍니다."""
    if not faults.on:
        return tools
    return Tools(FaultyCalendar(tools.calendar, faults), FaultyLedger(tools.ledger, faults), tools.notify)
