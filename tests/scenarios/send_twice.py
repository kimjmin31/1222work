"""T4 실제 시험: 같은 신청을 다시 보냅니다. 담당: C

켜 둔 서버(python -m leave.serve --real)에 실행합니다.
신청 화면과 leave.webhook은 매번 새 event_id를 만들어 같은 신청이 되지 않으므로,
.env의 WEBHOOK_SECRET으로 본문에 한 번만 서명해 저장해 두고 그대로 다시 보냅니다.

1. 승인 전 두 번:  python tests/scenarios/send_twice.py kim "2027-01-04부터 2027-01-05까지 쉬겠습니다"
2. 승인한 뒤 한 번 더: python tests/scenarios/send_twice.py --again

통과: 세 응답의 run_id가 같고, 승인 뒤 캘린더 일정 1개, Airtable 차감 1줄, Slack 메시지 1건
보낸 본문과 서명은 logs/t4_signed.json에 저장합니다 (Git에 올라가지 않는 폴더).
"""

import json
import os
import sys
import uuid
from pathlib import Path

import requests
from dotenv import load_dotenv

from leave.webhook import sign

SERVER = "http://127.0.0.1:8000"
SAVED = Path("logs/t4_signed.json")


def send(signed: dict, label: str) -> dict:
    headers = {"X-Signature": signed["signature"], "Content-Type": "application/json"}
    # LLM이 다시 시도하면 오래 걸릴 수 있어 넉넉히 기다립니다.
    response = requests.post(f"{SERVER}/webhooks/leave", data=signed["body"].encode(), headers=headers, timeout=130)
    print(f"{label}: {response.status_code} {response.json()}")
    return response.json()


if __name__ == "__main__":
    if sys.argv[1:] == ["--again"]:
        signed = json.loads(SAVED.read_text(encoding="utf-8"))
        result = send(signed, "다시 보냄")
        same = result.get("run_id") == signed["run_id"]
        print("처음과 같은 신청 번호:", "예" if same else f"아니오 (처음: {signed['run_id']})")
        sys.exit(0 if same else 1)

    employee, text = sys.argv[1:]
    load_dotenv(override=True)  # serve.py처럼 .env를 우선합니다
    body = json.dumps({"event_id": str(uuid.uuid4()), "employee": employee, "text": text})
    signed = {"body": body, "signature": sign(os.environ["WEBHOOK_SECRET"], body.encode())}
    first, second = send(signed, "1번째"), send(signed, "2번째")
    SAVED.parent.mkdir(exist_ok=True)
    SAVED.write_text(json.dumps(signed | {"run_id": first["run_id"]}, ensure_ascii=False), encoding="utf-8")
    same = first["run_id"] == second["run_id"]
    print("같은 신청 번호:", "예" if same else "아니오 (실패)")
    print(f"승인한 뒤 'python {sys.argv[0]} --again'으로 한 번 더 보내세요.")
    sys.exit(0 if same else 1)
