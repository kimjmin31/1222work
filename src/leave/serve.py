"""승인 API를 내 컴퓨터에서 실행합니다: python -m leave.serve

도구는 가짜이고, 시험해 볼 신청 한 건을 넣어 둡니다. .env의 APPROVER_NAME과 APPROVER_TOKEN을 읽습니다.
"""

import os

import uvicorn
from dotenv import load_dotenv

from leave.api import create_app
from leave.service import LeaveService
from leave.tools.fake import fake_extractor, fake_tools

if __name__ == "__main__":
    load_dotenv(override=True)  # 컴퓨터에 남아 있는 예전 환경 변수보다 .env를 우선합니다
    # TODO(B): 실제 도구와 신청 웹훅을 여기에 연결합니다. LLM은 leave.llm의 extractor_from_env()로 바꿉니다.
    service = LeaveService(fake_tools(), fake_extractor)
    app = create_app(service, os.environ["APPROVER_NAME"], os.environ["APPROVER_TOKEN"])
    state = service.submit({"event_id": "sample-1", "employee": "kim", "text": "2027-01-04부터 2027-01-05까지 쉬겠습니다"})
    print(f"시험용 신청 번호: {state['run_id']}")
    print("승인 화면: http://127.0.0.1:8000/docs")
    uvicorn.run(app, host="127.0.0.1", port=8000)
