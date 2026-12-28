"""브라우저 화면. 신청은 /, 승인은 /approve. 담당: B

화면의 신청도 웹훅을 거칩니다. 웹훅 비밀은 브라우저에 보내지 않고 서버가 서명만 만들어 줍니다.
신청 화면은 직원 로그인(login.py)으로 누구인지 확인하고, 그 직원의 신청만 보여 줍니다.
"""

import json
import re
import uuid
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from leave.api import require_approver
from leave.login import EmployeeLogin
from leave.service import LeaveService
from leave.state import LeaveState
from leave.webhook import sign

STATIC = Path(__file__).with_name("static")


class Login(BaseModel):
    employee: str
    code: str


class Form(BaseModel):
    text: str


def add_page(
    app: FastAPI,
    service: LeaveService,
    approver_name: str,
    approver_token: str,
    secret: str,
    employees: EmployeeLogin,
    real: bool,
):
    app.mount("/static", StaticFiles(directory=STATIC))
    Employee = Annotated[str, Depends(employees.employee)]

    @app.get("/", include_in_schema=False)
    def apply_page() -> FileResponse:
        return FileResponse(STATIC / "apply.html")

    @app.get("/approve", include_in_schema=False)
    def approve_page() -> FileResponse:
        return FileResponse(STATIC / "approve.html")

    @app.get("/web/mode")
    def mode() -> dict:
        return {"real": real}

    @app.post("/web/login")
    def login(form: Login) -> dict:
        return {"token": employees.login(form.employee, form.code)}

    @app.post("/web/sign")
    def sign_form(form: Form, employee: Employee) -> dict:
        body = json.dumps({"event_id": str(uuid.uuid4()), "employee": employee, "text": form.text})
        return {"body": body, "signature": sign(secret, body.encode())}

    @app.get("/web/my-requests")
    def my_requests(employee: Employee) -> list[dict]:
        """신청자가 보는 결과. 로그인한 직원의 신청만, 승인용 정보는 빼고 줍니다."""
        states = [service.get(run_id) for run_id in reversed(service.run_ids)]
        return [_summary(state) for state in states if state and state["payload"].get("employee") == employee]

    @app.get("/web/requests", dependencies=[Depends(require_approver(approver_name, approver_token))])
    def all_requests() -> list[dict]:
        states = [service.get(run_id) for run_id in reversed(service.run_ids)]
        return [
            {
                **_summary(state),
                "approval": service.pending(state["run_id"]),
                "approver": state.get("approver"),
                "completed_steps": state["completed_steps"],
            }
            for state in states
            if state  # 방금 받아 아직 저장되지 않은 신청은 다음 조회에 나옵니다
        ]


def _summary(state: LeaveState) -> dict:
    fields = ("run_id", "status", "kind", "start", "end", "days")
    return {
        "employee": state["payload"].get("employee"),
        "text": state["payload"].get("text"),
        **{field: state.get(field) for field in fields},
        "error": _readable(state.get("error")),
    }


def _readable(error: str | None) -> str | None:
    """흐름이 남긴 오류에서 개발용 표현을 뺍니다. 형식은 graph.py의 validate와 plan이 정합니다."""
    if not error:
        return error
    labels = {"event_id": "신청 번호", "employee": "직원 이름", "text": "신청 문장"}
    if re.fullmatch(r"(event_id|employee|text): \w+(, (event_id|employee|text): \w+)*", error):
        return "신청 내용을 확인해 주세요: " + ", ".join(labels[item.split(":")[0]] for item in error.split(", "))
    return error.removeprefix("llm: ")
