"""신청 화면의 직원 로그인. 담당: B

직원마다 코드가 하나씩 있고, 누구의 신청인지는 화면에 적은 이름이 아니라 로그인으로 정합니다.
"""

import secrets
import threading
import time
from typing import Annotated

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

MAX_FAILURES = 5
LOCK_SECONDS = 600


def parse_codes(text: str) -> dict[str, str]:
    """.env의 EMPLOYEE_CODES를 읽습니다. 형식: 이름:코드,이름:코드"""
    codes = {}
    for item in text.split(","):
        name, _, code = (part.strip() for part in item.partition(":"))
        if not name or not code or name in codes:
            raise ValueError("EMPLOYEE_CODES를 '이름:코드,이름:코드'로 적어 주세요 (빈 값과 같은 이름은 안 됨)")
        codes[name] = code
    return codes


class EmployeeLogin:
    """로그인 상태는 메모리에만 둡니다. 서버를 껐다 켜면 다시 로그인합니다."""

    def __init__(self, codes: dict[str, str], clock=time.monotonic):
        self._codes, self._clock = codes, clock
        self._sessions: dict[str, str] = {}  # 로그인 토큰 → 직원 이름
        self._failures: dict[str, int] = {}
        self._locked_until: dict[str, float] = {}
        self._lock = threading.Lock()  # 동시에 여러 번 보내 횟수 제한을 넘지 못하게 합니다

    def login(self, name: str, code: str) -> str:
        with self._lock:
            if self._clock() < self._locked_until.get(name, 0):
                raise HTTPException(429, f"여러 번 틀려 잠겼습니다. {LOCK_SECONDS // 60}분 뒤에 다시 시도하세요")
            expected = self._codes.get(name)
            if expected is None or not secrets.compare_digest(code.encode(), expected.encode()):
                self._failures[name] = self._failures.get(name, 0) + 1
                if self._failures[name] >= MAX_FAILURES:
                    self._locked_until[name] = self._clock() + LOCK_SECONDS
                    del self._failures[name]
                raise HTTPException(401, "이름이나 코드가 맞지 않습니다")
            self._failures.pop(name, None)
            token = secrets.token_urlsafe(32)
            self._sessions[token] = name
            return token

    def employee(self, credentials: Annotated[HTTPAuthorizationCredentials, Depends(HTTPBearer())]) -> str:
        """로그인한 직원 이름을 돌려줍니다. 요청에 적힌 이름은 쓰지 않습니다."""
        name = self._sessions.get(credentials.credentials)
        if name is None:
            raise HTTPException(401, "다시 로그인해 주세요")
        return name
