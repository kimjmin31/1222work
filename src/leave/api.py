"""관리자가 신청을 확인하고 승인하거나 거절하는 API. 담당: A"""

import secrets
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel

from leave.service import LeaveService, NotWaitingError


class Decision(BaseModel):
    approved: bool


def require_approver(approver_name: str, approver_token: str):
    """승인자만 통과시키는 확인 함수를 만듭니다. 승인 API와 화면(web.py)이 함께 씁니다."""
    if not approver_token:
        raise ValueError("APPROVER_TOKEN이 비어 있습니다")

    def approver(credentials: Annotated[HTTPAuthorizationCredentials, Depends(HTTPBearer())]) -> str:
        """토큰이 맞을 때만 승인자 이름을 돌려줍니다. 요청에 적힌 이름은 쓰지 않습니다."""
        if not secrets.compare_digest(credentials.credentials.encode(), approver_token.encode()):
            raise HTTPException(401, "승인 권한이 없습니다")
        return approver_name

    return approver


def create_app(service: LeaveService, approver_name: str, approver_token: str) -> FastAPI:
    approver = require_approver(approver_name, approver_token)

    def view(run_id: str) -> dict:
        state = service.get(run_id)
        if not state:
            raise HTTPException(404, "없는 신청입니다")
        return {
            "run_id": run_id,
            "status": state["status"],
            "error": state.get("error"),
            "approval": service.pending(run_id),
        }

    def decider(run_id: str, credentials: Annotated[HTTPAuthorizationCredentials, Depends(HTTPBearer())]) -> str:
        """승인·거절할 때의 확인. 토큰이 틀린 시도도 감사로그에 남깁니다. 보낸 토큰은 적지 않습니다."""
        try:
            return approver(credentials)
        except HTTPException:
            status = service.get(run_id).get("status")
            if status:  # 없는 신청 번호로 로그를 채우지 못하게 합니다
                service.audit.write(
                    run_id=run_id,
                    node="decide",
                    **{"from": status},
                    to=status,
                    action="decide",
                    ok=False,
                    error="승인 권한이 없습니다",
                )
            raise

    app = FastAPI(title="휴가 승인")

    @app.get("/requests/{run_id}", dependencies=[Depends(approver)])
    def read(run_id: str) -> dict:
        return view(run_id)

    @app.post("/requests/{run_id}/decision")
    def decide(run_id: str, decision: Decision, name: Annotated[str, Depends(decider)]) -> dict:
        view(run_id)
        try:
            service.decide(run_id, decision.approved, name)
        except NotWaitingError:
            raise HTTPException(409, f"승인을 기다리는 신청이 아닙니다: {service.get(run_id)['status']}") from None
        return view(run_id)

    return app
