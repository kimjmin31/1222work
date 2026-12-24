"""신청·승인 화면과 웹훅을 내 컴퓨터에서 실행합니다: python -m leave.serve [--real]

그냥 실행하면 도구와 LLM이 가짜이고, 시험해 볼 신청 한 건을 넣어 둡니다.
--real을 붙이면 실제 LLM, 캘린더, Airtable, Slack을 씁니다. 승인하면 실제로 바뀝니다.
.env의 APPROVER_NAME, APPROVER_TOKEN, WEBHOOK_SECRET을 읽고, --real이면 나머지 값도 읽습니다.
"""

import os
import sys

import uvicorn
from dotenv import load_dotenv

from leave.api import create_app
from leave.audit import audit_from_env
from leave.faults import Faults, with_faults
from leave.llm import extractor_from_env
from leave.service import LeaveService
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
        service = LeaveService(with_faults(tools, faults), extractor_from_env(), audit)
    else:
        service = LeaveService(with_faults(fake_tools(), faults), fake_extractor, audit)
    name, token, secret = (os.environ[key] for key in ("APPROVER_NAME", "APPROVER_TOKEN", "WEBHOOK_SECRET"))
    app = create_app(service, name, token)
    add_webhook(app, service, secret)
    add_page(app, service, name, token, secret, real)
    if real:
        print("실제 서비스에 연결했습니다. 승인하면 캘린더, Airtable, Slack이 실제로 바뀝니다.")
    else:
        state = service.submit({"event_id": "sample-1", "employee": "kim", "text": "2027-01-04부터 2027-01-05까지 쉬겠습니다"})
        print(f"시험용 신청 번호: {state['run_id']}")
    if faults.on:
        print(faults.describe())
    print(f"감사로그: {audit.path}")
    print("신청 화면: http://127.0.0.1:8000")
    print("승인 화면: http://127.0.0.1:8000/approve")
    uvicorn.run(app, host="127.0.0.1", port=8000)
