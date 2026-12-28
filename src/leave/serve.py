"""신청·승인 화면과 웹훅을 내 컴퓨터에서 실행합니다: python -m leave.serve [--real]

그냥 실행하면 도구와 LLM이 가짜이고, 시험해 볼 신청 한 건을 넣어 둡니다.
--real을 붙이면 실제 LLM, 캘린더, Airtable, Slack을 씁니다. 승인하면 실제로 바뀝니다.
.env의 APPROVER_NAME, APPROVER_TOKEN, WEBHOOK_SECRET, EMPLOYEE_CODES를 읽고, --real이면 나머지 값도 읽습니다.
--real이면 승인 대기와 신청 기억을 data/leave-real.sqlite에 저장해, 서버를 껐다 켜도 이어집니다 (LEAVE_DB로 바꿈).
가짜 도구는 메모리에만 두고, LEAVE_DB를 적으면 그 파일에 저장합니다.
"""

import os
import sys

import uvicorn
from dotenv import load_dotenv

from leave.api import create_app
from leave.audit import audit_from_env, note_retry
from leave.faults import Faults, with_faults
from leave.llm import extractor_from_env
from leave.login import EmployeeLogin, parse_codes
from leave.retry import with_retry
from leave.service import LeaveService
from leave.store import RunStore
from leave.tools.airtable import ledger_from_env
from leave.tools.base import Tools
from leave.tools.fake import fake_extractor, fake_tools
from leave.tools.google_calendar import calendar_from_env
from leave.tools.slack import notify_from_env
from leave.web import add_page
from leave.webhook import add_webhook

if __name__ == "__main__":
    load_dotenv(override=True)  # 컴퓨터에 남아 있는 예전 환경 변수보다 .env를 우선합니다
    real = "--real" in sys.argv
    # 실패 장치가 실제 도구를 감쌉니다. C의 재시도는 이 바깥을 감쌉니다 (docs/decisions.md의 D5).
    faults = Faults.from_env()
    audit = audit_from_env()
    if real:
        tools = Tools(calendar_from_env(), ledger_from_env(), notify_from_env())
        extractor = extractor_from_env()
    else:
        tools, extractor = fake_tools(), fake_extractor
    # 순서: 도구 → 실패 장치 → 재시도 (docs/decisions.md의 D5). 가짜 도구에도 재시도를 씌워
    # 실패 장치를 켜고 T6~T8을 화면에서 그대로 시연할 수 있게 합니다.
    # on_retry는 도구를 다시 부를 때마다 세어 그 단계의 감사로그 줄에 붙입니다 (audit.py).
    db = os.environ.get("LEAVE_DB") or ("data/leave-real.sqlite" if real else None)
    store = RunStore(db, mode="real" if real else "fake")
    tools = with_retry(with_faults(tools, faults), on_retry=note_retry)
    service = LeaveService(tools, extractor, store, audit=audit)
    name, token, secret = (os.environ[key] for key in ("APPROVER_NAME", "APPROVER_TOKEN", "WEBHOOK_SECRET"))
    employees = EmployeeLogin(parse_codes(os.environ.get("EMPLOYEE_CODES", "")))
    app = create_app(service, name, token)
    add_webhook(app, service, secret)
    add_page(app, service, name, token, secret, employees, real)
    if real:
        print("실제 서비스에 연결했습니다. 승인하면 캘린더, Airtable, Slack이 실제로 바뀝니다.")
    else:
        state = service.submit({"event_id": "sample-1", "employee": "kim", "text": "2027-01-04부터 2027-01-05까지 쉬겠습니다"})
        print(f"시험용 신청 번호: {state['run_id']}")
    if db:
        print(f"저장 파일: {db} (서버를 껐다 켜도 승인 대기와 신청 기억이 남습니다)")
        for run_id, step, status in service.recover():
            print(f"중간에 멈춘 신청 이어서 처리: {run_id} ({step}부터) → {status}")
    if faults.on:
        print(faults.describe())
    print(f"감사로그: {audit.path}")
    print("신청 화면: http://127.0.0.1:8000")
    print("승인 화면: http://127.0.0.1:8000/approve")
    uvicorn.run(app, host="127.0.0.1", port=8000)
