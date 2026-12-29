"""휴가 신청을 받는 웹훅. 담당: B

보내는 쪽과 서버만 아는 비밀로 본문에 서명해, 정해진 곳에서 온 신청만 받습니다.

켜 둔 서버로 신청 보내기: python -m leave.webhook kim "2027-01-04부터 2027-01-05까지 쉬겠습니다"
"""

import hashlib
import hmac
import json
import os
import sys
import uuid
from typing import Annotated

import requests
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Header, HTTPException, Request

from leave.service import LeaveService


def sign(secret: str, body: bytes) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def add_webhook(app: FastAPI, service: LeaveService, secret: str) -> None:
    if not secret:
        raise ValueError("WEBHOOK_SECRET이 비어 있습니다")

    async def signed_body(request: Request, x_signature: Annotated[str, Header()] = "") -> bytes:
        body = await request.body()
        if not hmac.compare_digest(x_signature.encode(), sign(secret, body).encode()):
            raise HTTPException(401, "서명이 맞지 않습니다")
        return body

    @app.post("/webhooks/leave")
    def receive(body: Annotated[bytes, Depends(signed_body)]) -> dict:
        try:
            payload = json.loads(body)
        except ValueError:
            payload = None
        if not isinstance(payload, dict):
            raise HTTPException(400, "JSON 객체가 아닙니다")
        # 빠진 값은 흐름의 validate가 확인하고 FAILED로 기록합니다.
        state = service.submit(payload)
        return {"run_id": state["run_id"], "status": state["status"]}


if __name__ == "__main__":
    load_dotenv(override=True)  # 컴퓨터에 남아 있는 예전 환경 변수보다 .env를 우선합니다
    employee, text = sys.argv[1:]
    body = json.dumps({"event_id": str(uuid.uuid4()), "employee": employee, "text": text}).encode()
    headers = {"X-Signature": sign(os.environ["WEBHOOK_SECRET"], body), "Content-Type": "application/json"}
    # LLM이 다시 시도하면 오래 걸릴 수 있어 넉넉히 기다립니다.
    response = requests.post("http://127.0.0.1:8000/webhooks/leave", data=body, headers=headers, timeout=130)
    print(response.status_code, response.json())
