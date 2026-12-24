"""T1~T8을 한 번에 실행하고 원본 결과를 남깁니다. 담당: C

    .venv\\Scripts\\python tests\\scenarios\\run.py            가짜 도구 (기본)
    .venv\\Scripts\\python tests\\scenarios\\run.py --real     실제 캘린더, Airtable, Slack, LLM (B의 .env 필요)
    .venv\\Scripts\\python tests\\scenarios\\run.py --only T4,T7

웹훅(서명 확인)과 승인 API를 거쳐 실행합니다. 서버를 따로 켜지 않고 같은 프로그램 안에서 부릅니다.
시나리오마다 요청과 응답 요약, run_id, 변경 전후 재조회(일정, 차감 기록, 남은 연차), 걸린 시간, 일부러 낸 실패,
실제 API와 Mock 구분을 tests/scenarios/results/에 JSON과 Markdown으로 남깁니다. 키와 서명은 남기지 않습니다.

실제 서비스로 돌리면 T1, T5-1, T6에서 일정과 차감이 실제로 생깁니다. T8은 일정을 일부러 남기므로
끝난 뒤 docs/runbook.md대로 캘린더에서 지웁니다. 같은 날짜로 다시 돌리면 일정이 겹쳐 보이니 --tag로 구분합니다.
"""

import argparse
import json
import os
import sys
import time
import uuid
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv
from fastapi.testclient import TestClient

from leave.api import create_app
from leave.audit import AuditLog
from leave.extract import MAX_ATTEMPTS, Extraction
from leave.faults import Faults, with_faults
from leave.retry import audit_retries, with_retry
from leave.service import LeaveService
from leave.tools.base import ToolError, Tools
from leave.tools.fake import fake_extractor, fake_tools
from leave.webhook import add_webhook, sign

RESULTS = Path(__file__).parent / "results"
EMPLOYEE = "kim"
# 시나리오마다 다른 날짜를 써서 캘린더에서 구분되게 합니다 (모두 평일 이틀).
DATES = {
    "T1": ("2027-03-08", "2027-03-09"),
    "T2": ("2027-03-15", "2027-03-16"),
    "T3": ("2027-03-22", "2027-03-23"),
    "T5-2": ("2027-03-29", "2027-03-30"),
    "T6": ("2027-04-05", "2027-04-06"),
    "T7": ("2027-04-12", "2027-04-13"),
    "T8": ("2027-04-19", "2027-04-20"),
}


class Runner:
    def __init__(self, real: bool, tag: str):
        self.real, self.tag = real, tag
        load_dotenv(override=True)
        self.secret = os.environ.get("WEBHOOK_SECRET") or "fake-webhook-secret"
        self.approver = os.environ.get("APPROVER_NAME") or "manager"
        self.token = os.environ.get("APPROVER_TOKEN") or "fake-approver-token"
        self.raw_tools = self._tools()
        self.extractor = self._extractor()
        self.results: list[dict] = []
        # 시험 하나가 끝날 때마다 같은 이름으로 덮어 저장합니다. 중간에 멈춰도 그때까지의 결과가 남습니다.
        self.name = f"{datetime.now().strftime('%Y%m%d-%H%M%S')}-{'real' if real else 'fake'}"
        # 감사로그도 결과 옆에 남깁니다. 신청 번호로 시험마다 어떤 단계를 거쳤는지 따라갈 수 있습니다.
        self.audit = AuditLog(RESULTS / f"{self.name}.audit.jsonl")
        # T1, T4, T5는 같은 서비스여야 같은 신청 기억과 승인 상태를 공유합니다.
        self.main = self._app(Faults())

    def _tools(self) -> Tools:
        if not self.real:
            return fake_tools()
        from leave.tools.airtable import ledger_from_env
        from leave.tools.google_calendar import calendar_from_env
        from leave.tools.slack import notify_from_env

        return Tools(calendar_from_env(), ledger_from_env(), notify_from_env())

    def _extractor(self):
        if not self.real:
            return fake_extractor
        from leave.llm import extractor_from_env

        return extractor_from_env()

    def _app(self, faults: Faults, extractor=None):
        # serve.py와 같은 순서: 도구 → 실패 장치 → 재시도
        tools = with_retry(with_faults(self.raw_tools, faults), on_retry=audit_retries(self.audit))
        service = LeaveService(tools, extractor or self.extractor, self.audit)
        app = create_app(service, self.approver, self.token)
        add_webhook(app, service, self.secret)
        return TestClient(app), service

    # ---- 요청 ----

    def signed(self, scenario: str, text: str | None = None, **extra) -> dict:
        start, end = DATES[scenario]
        payload = {"event_id": f"{self.tag}-{scenario}-{uuid.uuid4().hex[:8]}", "employee": EMPLOYEE}
        payload["text"] = text if text is not None else f"{start}부터 {end}까지 쉬겠습니다"
        payload.update(extra)
        payload = {k: v for k, v in payload.items() if v is not None}
        body = json.dumps(payload, ensure_ascii=False).encode()
        return {"body": body, "signature": sign(self.secret, body), "event_id": payload["event_id"]}

    def submit(self, client, signed, log):
        t0 = time.perf_counter()
        r = client.post("/webhooks/leave", content=signed["body"], headers={"X-Signature": signed["signature"]})
        took = time.perf_counter() - t0
        log.append({"요청": "POST /webhooks/leave", "응답": r.status_code, "본문": r.json(), "초": round(took, 2)})
        return r.json(), took

    def decide(self, client, run_id, approved, log, token=None):
        t0 = time.perf_counter()
        r = client.post(
            f"/requests/{run_id}/decision",
            json={"approved": approved},
            headers={"Authorization": f"Bearer {token or self.token}"},
        )
        took = time.perf_counter() - t0
        body = r.json()
        summary = {k: body.get(k) for k in ("status", "error")} if isinstance(body, dict) and "status" in body else body
        label = "승인" if approved else "거절"
        log.append({"요청": f"POST /requests/{{run_id}}/decision ({label})", "응답": r.status_code, "본문": summary, "초": round(took, 2)})
        return r.status_code, body, took

    # ---- 재조회 ----

    def snapshot(self, run_id: str | None) -> dict:
        tools = self.raw_tools  # 실패 장치와 재시도를 거치지 않고 실제 상태를 봅니다
        snap: dict = {}
        try:
            snap["남은 연차"] = tools.ledger.get_balance(EMPLOYEE)
        except ToolError as e:
            snap["남은 연차"] = f"조회 실패: {e}"
        if run_id:
            for name, call in (("일정 ID", lambda: tools.calendar.find_event(run_id)), ("차감 기록", lambda: tools.ledger.is_deducted(run_id))):
                try:
                    snap[name] = call()
                except ToolError as e:
                    snap[name] = f"조회 실패: {e}"
        if not self.real:
            snap["Slack 메시지 수"] = len(tools.notify.messages)
        return snap

    # ---- 기록 ----

    def record(self, sid, title, expected, actual, passed, log, before, after, run_id=None, faults=(), mock=(), notes=(), times=None):
        mode = "실제 API" if self.real else "Mock(가짜 도구)"
        if mock:
            mode += " + Mock: " + ", ".join(mock)
        self.results.append(
            {
                "ID": sid,
                "시험": title,
                "run_id": run_id,
                "예상": expected,
                "실제": actual,
                "통과": passed,
                "실제 API / Mock": mode,
                "일부러 낸 실패": list(faults) or None,
                "변경 전": before,
                "변경 후": after,
                "요청과 응답": log,
                "시간(초)": times,
                "메모": list(notes) or None,
                "감사로그 줄 수": len(self.audit.lines(run_id)) if run_id else None,
            }
        )
        print(f"{sid:5} {'통과' if passed else '실패'}  {actual}")

    # ---- 시나리오 ----

    def t1(self):
        client, _ = self.main
        log, s = [], self.signed("T1")
        before = self.snapshot(None)
        state, t_submit = self.submit(client, s, log)
        run_id = state["run_id"]
        waiting = self.snapshot(run_id)
        code, body, t_decide = self.decide(client, run_id, True, log)
        after = self.snapshot(run_id)
        no_change_before = waiting["남은 연차"] == before["남은 연차"] and not waiting.get("일정 ID") and not waiting.get("차감 기록")
        # 조회가 실패하면 남은 연차 자리에 글자가 들어 있으므로, 둘 다 숫자일 때만 비교합니다.
        b, a = _number(before["남은 연차"]), _number(after["남은 연차"])
        changed = bool(after.get("일정 ID")) and after.get("차감 기록") is True and b is not None and a is not None and a < b
        passed = state["status"] == "WAITING_APPROVAL" and body.get("status") == "SUCCEEDED" and no_change_before and changed
        self.t1_state = {"signed": s, "run_id": run_id, "after": after}
        self.record("T1", "정상 신청 → 승인 → 성공", "승인 전 변경 없음, 승인 후 SUCCEEDED, 일정·차감 재조회 확인", f"{state['status']} → {body.get('status')}", passed, log,
                    {"신청 전": before, "승인 대기 중": waiting}, after, run_id, times={"신청~승인 대기": round(t_submit, 2), "승인~완료": round(t_decide, 2)})

    def t2(self):
        client, _ = self.main
        log, s = [], self.signed("T2")
        before = self.snapshot(None)
        state, _ = self.submit(client, s, log)
        code, body, _ = self.decide(client, state["run_id"], False, log)
        after = self.snapshot(state["run_id"])
        passed = body.get("status") == "REJECTED" and after["남은 연차"] == before["남은 연차"] and not after.get("일정 ID") and not after.get("차감 기록")
        self.record("T2", "정상 신청 → 거절", "WAITING_APPROVAL → REJECTED, 외부 변경 없음", f"{state['status']} → {body.get('status')}", passed, log, before, after, state["run_id"])

    def t3(self):
        client, _ = self.main
        log = []
        missing = self.signed("T3")  # 문장(text)을 뺀 신청
        body = json.loads(missing["body"])
        body.pop("text")
        missing["body"] = json.dumps(body, ensure_ascii=False).encode()
        missing["signature"] = sign(self.secret, missing["body"])
        before = self.snapshot(None)
        state_a, _ = self.submit(client, missing, log)

        calls = []

        def broken_llm(text):
            calls.append(text)
            return Extraction.model_validate({"kind": "휴가", "start": "다음 주", "end": "2027-03-23", "reason": ""})

        broken_client, _ = self._app(Faults(), extractor=broken_llm)
        state_b, _ = self.submit(broken_client, self.signed("T3"), log)
        after = self.snapshot(None)
        passed = state_a["status"] == "FAILED" and state_b["status"] == "FAILED" and len(calls) == MAX_ATTEMPTS and after["남은 연차"] == before["남은 연차"]
        self.record("T3", "잘못된 입력, 잘못된 LLM 출력", f"둘 다 FAILED, LLM은 {MAX_ATTEMPTS}번까지만, 쓰기 없음",
                    f"입력 누락 {state_a['status']}, LLM 형식 오류 {state_b['status']} (LLM {len(calls)}번)", passed, log, before, after,
                    mock=["LLM 형식 오류"], notes=["잘못된 LLM 출력은 실제 LLM으로 만들 수 없어 가짜 추출기로 주입"])

    def t4(self):
        if not hasattr(self, "t1_state"):
            return self.record("T4", "같은 신청 재수신", "T1 먼저 실행 필요", "건너뜀", False, [], None, None)
        client, _ = self.main
        log, first = [], self.t1_state
        before = self.snapshot(first["run_id"])
        states = [self.submit(client, first["signed"], log)[0] for _ in range(2)]
        after = self.snapshot(first["run_id"])
        same = all(st["run_id"] == first["run_id"] for st in states)
        passed = same and all(st["status"] == "SUCCEEDED" for st in states) and after == before
        self.record("T4", "T1과 같은 신청을 두 번 더 받음", "T1과 같은 run_id·상태, 일정·차감·알림 늘지 않음",
                    f"run_id {'같음' if same else '다름'}, 상태 {[st['status'] for st in states]}", passed, log, before, after, first["run_id"],
                    notes=["T1에서 보낸 본문과 서명을 그대로 다시 보냄"])

    def t5(self):
        if not hasattr(self, "t1_state"):
            return self.record("T5", "승인 재전송·권한 없는 승인", "T1 먼저 실행 필요", "건너뜀", False, [], None, None)
        client, _ = self.main
        log, run_id = [], self.t1_state["run_id"]
        before = self.snapshot(run_id)
        code, _, _ = self.decide(client, run_id, True, log)
        after = self.snapshot(run_id)
        self.record("T5-1", "같은 승인 재전송", "409, 추가 변경 없음", f"응답 {code}", code == 409 and after == before, log, before, after, run_id)

        log, s = [], self.signed("T5-2")
        state, _ = self.submit(client, s, log)
        before = self.snapshot(state["run_id"])
        code, _, _ = self.decide(client, state["run_id"], True, log, token="wrong-token")
        status = client.get(f"/requests/{state['run_id']}", headers={"Authorization": f"Bearer {self.token}"}).json()["status"]
        after = self.snapshot(state["run_id"])
        self.decide(client, state["run_id"], False, log)  # 남겨 두지 않도록 거절로 정리
        self.record("T5-2", "권한 없는 승인", "401, WAITING_APPROVAL 유지, 변경 없음", f"응답 {code}, 상태 {status}",
                    code == 401 and status == "WAITING_APPROVAL" and after == before, log, before, after, state["run_id"],
                    notes=["시험 뒤 올바른 토큰으로 거절해 정리"])

    def _with_fault(self, sid, title, spots, expected_status, expected_text, check):
        client, _ = self._app(Faults(frozenset(spots), "once"))
        log, s = [], self.signed(sid)
        before = self.snapshot(None)
        state, _ = self.submit(client, s, log)
        code, body, took = self.decide(client, state["run_id"], True, log)
        after = self.snapshot(state["run_id"])
        passed = body.get("status") == expected_status and check(before, after)
        notes = []
        if sid == "T8" and self.real and after.get("일정 ID"):
            notes.append(f"캘린더에 일정 {after['일정 ID']}가 남아 있음. docs/runbook.md대로 지우고 판정표에 정리 시각을 적을 것")
        if body.get("error"):
            notes.append(f"error: {body['error']}")
        self.record(sid, title, expected_text, body.get("status"), passed, log, before, after, state["run_id"],
                    faults=spots, notes=notes, times={"승인~끝": round(took, 2)})

    def t6(self):
        def check(before, after):
            return bool(after.get("일정 ID")) and after.get("차감 기록") is True
        self._with_fault("T6", "일정 등록 뒤 응답 끊김", ["calendar_timeout"], "SUCCEEDED", "조회로 등록 확인 후 이어서 SUCCEEDED, 일정 1개", check)

    def t7(self):
        def check(before, after):
            return not after.get("일정 ID") and after.get("차감 기록") is False and after["남은 연차"] == before["남은 연차"]
        self._with_fault("T7", "일정 등록 후 연차 차감 실패 → 되돌리기", ["ledger_deduct"], "COMPENSATED", "일정 삭제·재조회 후 COMPENSATED, 연차 그대로", check)

    def t8(self):
        def check(before, after):
            return bool(after.get("일정 ID")) and after["남은 연차"] == before["남은 연차"]
        self._with_fault("T8", "되돌리기도 실패", ["ledger_deduct", "calendar_delete"], "MANUAL_REQUIRED", "MANUAL_REQUIRED, 일정이 남고 남은 일 기록", check)

    # ---- 저장 ----

    def run(self, sid: str) -> None:
        """시험 하나를 실행합니다. 예상하지 못한 오류가 나도 실패로 적고 다음 시험으로 넘어가며, 끝나면 바로 저장합니다."""
        try:
            getattr(self, sid.lower())()
        except Exception as e:  # 시험 하나의 오류로 나머지 증빙까지 잃지 않게 합니다
            notes = [f"{type(e).__name__}: {e}"]
            if self.real:
                notes.append("실제 서비스가 이미 바뀌었을 수 있음. 캘린더와 Airtable을 신청 번호로 확인하고 docs/runbook.md대로 정리할 것")
            self.record(sid, "(오류로 멈춤)", "-", "오류", False, [], None, None, notes=notes)
        finally:
            self.save()

    def save(self) -> Path:
        RESULTS.mkdir(exist_ok=True)
        name = self.name
        stamp = name.rsplit("-", 1)[0]
        (RESULTS / f"{name}.json").write_text(json.dumps(self.results, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        passed = sum(r["통과"] for r in self.results)
        lines = [
            f"# 시나리오 실행 결과 {stamp} ({'실제 API' if self.real else '가짜 도구'})",
            "",
            f"통과 {passed} / {len(self.results)}. 요청과 응답, 변경 전후 재조회 원본은 같은 이름의 `.json`, 단계별 감사로그는 `.audit.jsonl`에 있습니다.",
            "",
            "| ID | 시험 | run_id | 예상 | 실제 | 실제 API / Mock | 일부러 낸 실패 | 통과 |",
            "|---|---|---|---|---|---|---|---|",
        ]
        for r in self.results:
            faults = ", ".join(r["일부러 낸 실패"] or []) or "-"
            lines.append(f"| {r['ID']} | {r['시험']} | {r['run_id'] or '-'} | {r['예상']} | {r['실제']} | {r['실제 API / Mock']} | {faults} | {'통과' if r['통과'] else '실패'} |")
        notes = [f"- {r['ID']}: {n}" for r in self.results for n in (r["메모"] or [])]
        if notes:
            lines += ["", "## 메모", "", *notes]
        (RESULTS / f"{name}.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
        return RESULTS / f"{name}.md"


def _number(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


ORDER = ["T1", "T2", "T3", "T4", "T5", "T6", "T7", "T8"]

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="T1~T8 시나리오 실행")
    parser.add_argument("--real", action="store_true", help="실제 서비스로 실행 (승인하면 실제로 바뀝니다)")
    parser.add_argument("--only", help="쉼표로 고른 시험만. T4, T5는 T1이 필요해 T1을 함께 실행합니다")
    parser.add_argument("--tag", default=datetime.now().strftime("%m%d%H%M"), help="event_id 앞에 붙일 표시")
    args = parser.parse_args()
    chosen = ORDER if not args.only else [s.strip().upper() for s in args.only.split(",")]
    if {"T4", "T5"} & set(chosen) and "T1" not in chosen:
        chosen = ["T1", *chosen]
    if args.real:
        print("실제 서비스로 실행합니다. 캘린더, Airtable, Slack이 실제로 바뀝니다.")
    runner = Runner(args.real, args.tag)
    for sid in [s for s in ORDER if s in chosen]:
        runner.run(sid)
    path = runner.save()
    print(f"\n결과: {path}")
    sys.exit(0 if all(r["통과"] for r in runner.results) else 1)
