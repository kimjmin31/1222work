"""서버를 껐다 켜도 이어지게 하는 저장소. 담당: C

두 가지를 같은 SQLite 파일에 둡니다.
- 실행 상태(Checkpointer): 승인 대기 중인 신청이 서버를 다시 켠 뒤에도 남아, 그대로 승인할 수 있습니다.
- 신청 기억(runs 표): event_id별 신청 번호와 받은 순서. 다시 켠 뒤 같은 신청이 와도 새로 실행하지 않습니다.

path가 없으면 둘 다 메모리에만 두며, 테스트와 가짜 도구 시연은 이 방식을 씁니다.
가짜 도구로 만든 기록을 실제 서비스로 이어 실행하면 위험하므로, 파일마다 처음 연 방식(mode)을 적어 두고 다른 방식으로 열면 멈춥니다.
"""

import sqlite3
import threading
from pathlib import Path

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver


class StoreModeError(Exception):
    """다른 방식(가짜 도구/실제 서비스)으로 만든 저장 파일을 열었습니다."""


class RunStore:
    def __init__(self, path: str | Path | None = None, mode: str = "fake"):
        self.path = None if path is None else Path(path)
        if self.path is not None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        target = ":memory:" if self.path is None else str(self.path)
        self._lock = threading.Lock()
        self._db = sqlite3.connect(target, check_same_thread=False, isolation_level=None)
        with self._lock:
            if self.path is not None:
                self._db.execute("PRAGMA journal_mode=WAL")  # 두 연결이 같은 파일을 함께 읽고 씁니다
            self._db.execute(
                "CREATE TABLE IF NOT EXISTS runs ("
                " seq INTEGER PRIMARY KEY AUTOINCREMENT,"
                " run_id TEXT NOT NULL UNIQUE,"
                " event_id TEXT UNIQUE)"
            )
            self._db.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
            self._db.execute("INSERT OR IGNORE INTO meta VALUES ('mode', ?)", (mode,))
            saved = self._db.execute("SELECT value FROM meta WHERE key = 'mode'").fetchone()[0]
        if saved != mode:
            raise StoreModeError(f"{self.path}은(는) {saved} 방식으로 만든 저장 파일이라 {mode} 방식으로 열지 않습니다. 다른 파일을 쓰세요.")

    def checkpointer(self) -> BaseCheckpointSaver:
        if self.path is None:
            return InMemorySaver()
        from langgraph.checkpoint.sqlite import SqliteSaver

        # 실행 상태는 따로 연결해, 신청 기억을 쓰는 동안에도 서로 막히지 않게 합니다.
        return SqliteSaver(sqlite3.connect(str(self.path), check_same_thread=False))

    def run_ids(self) -> list[str]:
        with self._lock:
            return [row[0] for row in self._db.execute("SELECT run_id FROM runs ORDER BY seq")]

    def run_for(self, event_id: str) -> str | None:
        with self._lock:
            row = self._db.execute("SELECT run_id FROM runs WHERE event_id = ?", (event_id,)).fetchone()
        return row[0] if row else None

    def add(self, run_id: str, event_id: str | None = None) -> None:
        with self._lock:
            self._db.execute("INSERT OR IGNORE INTO runs (run_id, event_id) VALUES (?, ?)", (run_id, event_id))

    def forget_event(self, event_id: str, run_id: str) -> None:
        """그 신청 번호와 event_id의 연결만 끊습니다. 목록에는 남깁니다."""
        with self._lock:
            self._db.execute("UPDATE runs SET event_id = NULL WHERE event_id = ? AND run_id = ?", (event_id, run_id))
