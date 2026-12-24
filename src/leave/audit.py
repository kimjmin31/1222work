"""접수부터 알림, 복구까지 한 줄씩 남기는 감사로그. 담당: A

신청 번호(run_id) 하나로 처음부터 끝까지 따라갈 수 있게, 단계마다 한 줄을 추가합니다.
JSONL 파일에 **덧붙이기만** 합니다. 이미 쓴 줄은 고치지 않습니다. 실패한 줄도 그대로 두고
다음 줄을 추가합니다. 그래야 나중에 무슨 일이 있었는지 순서대로 읽을 수 있습니다.

남기지 않는 것: 토큰과 비밀값, 신청 문장과 사유. 신청 문장에는 이름이나 사정이 들어갈 수
있어 그대로 저장하지 않습니다. 직원 이름은 가립니다 (kim -> k**).

기록은 `logs/audit.jsonl`에 쌓입니다. `AUDIT_LOG_FILE`로 바꿀 수 있고, `logs/`는
Git에서 제외되어 있습니다. 제출 방법은 docs/decisions.md의 D3에서 정합니다.
"""

import json
import os
import sys
import threading
from datetime import datetime
from pathlib import Path

DEFAULT_PATH = "logs/audit.jsonl"

# 단계마다 어떤 외부 서비스를 건드리는지. 한 줄만 보고도 어디서 멈췄는지 알 수 있게 합니다.
NODE_CALLS = {
    "plan": ("llm", "extract"),
    "recheck_balance": ("ledger", "get_balance"),
    "add_calendar": ("calendar", "create_event"),
    "deduct_leave": ("ledger", "deduct"),
    "verify": ("", "verify"),
    "notify": ("notify", "send"),
    "compensate": ("", "compensate"),
}

FIELDS = (
    "at", "run_id", "event_id", "node", "from", "to", "tool", "action", "target",
    "external_id", "ok", "ms", "retries", "approver", "decision", "error", "compensation",
)


def mask(name: str | None) -> str | None:
    """이름을 가립니다. kim -> k**. 로그만 보고 누구인지 알 수 없게 하되, 줄끼리는 이어집니다."""
    # 신청서의 employee가 글자가 아닐 수 있습니다. 그런 값은 validate가 FAILED로 끝내므로 여기서는 남기지 않습니다.
    return name[0] + "**" if isinstance(name, str) and name else None


# 오류 문구를 그대로 남기면 이름과 신청 문장이 로그로 새어 나옵니다. 단계마다 안전한 요약만 남깁니다.
# 원문은 승인 화면과 API에만 남습니다. 로그는 제출물이고 저장소는 공개입니다.
SAFE_ERRORS = {
    # AI가 돌려준 글에는 신청 문장과 사유가 섞일 수 있어 원문을 쓰지 않습니다.
    "llm: ": "llm: 추출 실패",
}


def safe_error(error: str | None, employee: str | None = None) -> str | None:
    """로그에 남길 오류. 정해진 요약이 있으면 그것만 쓰고, 그 밖에는 직원 이름을 가립니다."""
    if not error:
        return None
    for prefix, summary in SAFE_ERRORS.items():
        if error.startswith(prefix):
            return summary
    # 외부 서비스가 돌려준 문구에 이름이 섞여 올 수 있습니다 (예: "연차 기록에 없는 직원: kim").
    return error.replace(employee, mask(employee)) if isinstance(employee, str) and employee else error


# 도구를 몇 번 다시 불렀는지. C의 with_retry(on_retry=...)가 부를 때마다 하나씩 셉니다.
# on_retry에는 run_id가 없어서, 단계가 시작할 때 0으로 두고 끝날 때 읽어 그 단계의 줄에 붙입니다.
# 한 단계가 도구 하나를 부르므로 이 방법으로 어느 신청의 재시도인지 어긋나지 않습니다 (스레드별로 셉니다).
_retries = threading.local()


def reset_retries() -> None:
    _retries.count = 0


def take_retries() -> int:
    return getattr(_retries, "count", 0)


def note_retry(service, action, attempt, error, next_step) -> None:
    """C의 on_retry에 그대로 꽂습니다. 실패한 뒤 이어 간 것만 세고, 포기한 마지막 실패는 세지 않습니다."""
    if next_step.startswith(("중단", "처리 여부 조회 실패")):
        return
    _retries.count = getattr(_retries, "count", 0) + 1


class NullAudit:
    """기록하지 않는 감사로그. 기록을 켜지 않은 곳에서 그대로 돌아가게 합니다."""

    def write(self, **fields) -> None:
        pass


class AuditLog:
    def __init__(self, path: str | os.PathLike = DEFAULT_PATH):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()  # 승인이 동시에 들어와도 줄이 섞이지 않게 합니다

    def write(self, **fields) -> None:
        line = {key: fields.get(key) for key in FIELDS}
        line["at"] = datetime.now().astimezone().isoformat(timespec="seconds")
        text = json.dumps(line, ensure_ascii=False)
        with self._lock:
            try:
                with self.path.open("a", encoding="utf-8") as f:  # 덧붙이기만 합니다
                    f.write(text + "\n")
            except OSError as e:
                # 로그 때문에 휴가 처리를 중간에 멈추지 않습니다. 못 쓴 줄은 서버 화면에 남겨 나중에 옮길 수 있게 합니다.
                print(f"[주의] 감사로그를 쓰지 못했습니다({type(e).__name__}): {text}", file=sys.stderr)

    def lines(self, run_id: str | None = None) -> list[dict]:
        """남긴 줄을 읽습니다. 시험과 제출 증빙에 씁니다."""
        if not self.path.exists():
            return []
        rows = [json.loads(line) for line in self.path.read_text(encoding="utf-8").splitlines() if line.strip()]
        return [row for row in rows if run_id is None or row["run_id"] == run_id]


def audit_from_env(environ: dict[str, str] | None = None) -> AuditLog:
    environ = os.environ if environ is None else environ
    return AuditLog(environ.get("AUDIT_LOG_FILE") or DEFAULT_PATH)
