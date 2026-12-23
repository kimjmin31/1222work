"""T4 실제 시험: 같은 신청을 두 번 보냅니다. 담당: C

켜 둔 서버(python -m leave.serve --real)에 실행합니다.
신청 화면과 leave.webhook은 매번 새 event_id를 만들어 같은 신청이 되지 않으므로,
/web/sign에서 본문과 서명을 한 번만 받아 /webhooks/leave에 그대로 두 번 보냅니다.

실행: python tests/scenarios/send_twice.py kim "2027-01-04부터 2027-01-05까지 쉬겠습니다"
통과: 두 응답의 run_id가 같고, 승인 뒤 캘린더 일정 1개, Airtable 차감 1줄, Slack 메시지 1건
"""

import sys

import requests

SERVER = "http://127.0.0.1:8000"

if __name__ == "__main__":
    employee, text = sys.argv[1:]
    signed = requests.post(f"{SERVER}/web/sign", json={"employee": employee, "text": text}, timeout=10).json()
    headers = {"X-Signature": signed["signature"], "Content-Type": "application/json"}
    results = []
    for attempt in (1, 2):
        # LLM이 다시 시도하면 오래 걸릴 수 있어 넉넉히 기다립니다.
        response = requests.post(f"{SERVER}/webhooks/leave", data=signed["body"].encode(), headers=headers, timeout=130)
        results.append(response.json())
        print(f"{attempt}번째: {response.status_code} {response.json()}")
    same = results[0]["run_id"] == results[1]["run_id"]
    print("같은 신청 번호:", "예 (통과 후보, 승인 뒤 외부 상태도 확인하세요)" if same else "아니오 (실패)")
