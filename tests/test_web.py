import json

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from leave.api import create_app
from leave.login import LOCK_SECONDS, MAX_FAILURES, EmployeeLogin, parse_codes
from leave.service import LeaveService
from leave.tools.fake import fake_extractor, fake_tools
from leave.web import _readable, add_page
from leave.webhook import add_webhook, sign

AUTH = {"Authorization": "Bearer right-token"}
CODES = {"kim": "kim-code", "lee": "lee-code"}
TEXT = "2027-01-04부터 2027-01-05까지"


@pytest.fixture
def web():
    service = LeaveService(fake_tools(), fake_extractor)
    app = create_app(service, "manager", "right-token")
    add_webhook(app, service, "hook-secret")
    add_page(app, service, "manager", "right-token", "hook-secret", EmployeeLogin(CODES), real=False)
    return TestClient(app)


def login(web, name="kim"):
    token = web.post("/web/login", json={"employee": name, "code": CODES[name]}).json()["token"]
    return {"Authorization": f"Bearer {token}"}


def submit(web, text=TEXT, name="kim"):
    signed = web.post("/web/sign", json={"text": text}, headers=login(web, name)).json()
    return web.post("/webhooks/leave", content=signed["body"], headers={"X-Signature": signed["signature"]}).json()


def requests(web):
    return web.get("/web/requests", headers=AUTH).json()


@pytest.mark.parametrize("path", ["/", "/approve", "/static/common.js", "/static/common.css"])
def test_pages_open_and_have_no_secret(web, path):
    page = web.get(path)
    assert page.status_code == 200
    assert not any(secret in page.text for secret in ("hook-secret", "right-token", *CODES.values()))


def test_full_list_needs_the_approver_token(web):
    submit(web)
    for headers in ({}, {"Authorization": "Bearer wrong"}):
        assert web.get("/web/requests", headers=headers).status_code == 401


def test_applicant_sees_own_result_but_not_approval_details(web):
    submit(web)
    [seen] = web.get("/web/my-requests", headers=login(web)).json()
    assert (seen["status"], seen["days"]) == ("WAITING_APPROVAL", 2)
    assert not {"approval", "approver", "completed_steps"} & seen.keys()


def test_applicant_does_not_see_other_employees_requests(web):
    mine, other = submit(web), submit(web, name="lee")
    assert [r["run_id"] for r in web.get("/web/my-requests", headers=login(web)).json()] == [mine["run_id"]]
    assert [r["run_id"] for r in web.get("/web/my-requests", headers=login(web, "lee")).json()] == [other["run_id"]]
    assert web.get(f"/web/requests/{other['run_id']}").status_code == 404  # 신청 번호만으로는 볼 수 없음


def test_name_in_the_form_is_ignored(web):
    signed = web.post("/web/sign", json={"employee": "lee", "text": TEXT}, headers=login(web)).json()
    assert json.loads(signed["body"])["employee"] == "kim"


def test_applying_needs_an_employee_login(web):
    for headers in ({}, {"Authorization": "Bearer wrong"}, AUTH):
        assert web.post("/web/sign", json={"text": TEXT}, headers=headers).status_code == 401
        assert web.get("/web/my-requests", headers=headers).status_code == 401


def test_employee_login_does_not_open_approver_pages(web):
    run_id, headers = submit(web)["run_id"], login(web)
    assert web.get("/web/requests", headers=headers).status_code == 401
    assert web.post(f"/requests/{run_id}/decision", json={"approved": True}, headers=headers).status_code == 401


def test_wrong_code_and_unknown_name_look_the_same(web):
    wrong = web.post("/web/login", json={"employee": "kim", "code": "lee-code"})
    unknown = web.post("/web/login", json={"employee": "nobody", "code": "x"})
    assert (wrong.status_code, wrong.json()) == (unknown.status_code, unknown.json()) == (401, wrong.json())


def test_too_many_wrong_codes_lock_only_that_name():
    now = [0.0]
    employees = EmployeeLogin(CODES, clock=lambda: now[0])

    def attempt(name, code):
        try:
            return 200 if employees.login(name, code) else None
        except HTTPException as e:
            return e.status_code

    assert [attempt("kim", "wrong") for _ in range(MAX_FAILURES)] == [401] * MAX_FAILURES
    assert attempt("kim", "kim-code") == 429  # 잠긴 동안에는 맞는 코드도 받지 않음
    assert attempt("lee", "lee-code") == 200
    now[0] = LOCK_SECONDS
    assert attempt("kim", "kim-code") == 200
    assert attempt("kim", "wrong") == 401  # 성공하면 처음부터 다시 셈


def test_employee_codes_setting():
    assert parse_codes("kim:a1, lee:b:2") == {"kim": "a1", "lee": "b:2"}
    for bad in ("", "kim", "kim:", ":a1", "kim:a1,kim:b2"):
        with pytest.raises(ValueError, match="EMPLOYEE_CODES"):
            parse_codes(bad)


def test_applicant_cannot_approve(web):
    run_id = submit(web)["run_id"]
    assert web.post(f"/requests/{run_id}/decision", json={"approved": True}).status_code == 401
    assert requests(web)[0]["status"] == "WAITING_APPROVAL"


def test_signed_form_passes_the_webhook_and_is_listed(web):
    created = submit(web)
    [item] = requests(web)
    assert item["run_id"] == created["run_id"]
    assert item["status"] == "WAITING_APPROVAL"
    assert (item["employee"], item["text"]) == ("kim", TEXT)
    assert item["approval"]["days"] == 2


def test_each_submission_is_a_new_event(web):
    submit(web)
    submit(web)
    assert len({item["run_id"] for item in requests(web)}) == 2


def test_result_is_listed_newest_first(web):
    first, second = submit(web), submit(web, "날짜 없음")
    web.post(f"/requests/{first['run_id']}/decision", json={"approved": True}, headers=AUTH)
    newest, oldest = requests(web)
    assert (newest["run_id"], newest["status"]) == (second["run_id"], "FAILED")
    assert newest["error"]
    assert (oldest["status"], oldest["approver"], oldest["days"]) == ("SUCCEEDED", "manager", 2)
    assert oldest["completed_steps"] == ["calendar", "ledger", "notify"]


def test_request_without_employee_does_not_break_the_list(web):
    body = b'{"event_id": "e-1"}'
    web.post("/webhooks/leave", content=body, headers={"X-Signature": sign("hook-secret", body)})
    assert requests(web)[0]["status"] == "FAILED"


def test_applicant_error_has_no_internal_words():
    assert _readable("llm: 신청 문장에서 휴가 기간을 찾지 못했습니다") == "신청 문장에서 휴가 기간을 찾지 못했습니다"
    assert _readable("employee: string_type, text: missing") == "신청 내용을 확인해 주세요: 직원 이름, 신청 문장"
    assert _readable("ledger: Airtable PATCH: 503") == "ledger: Airtable PATCH: 503"
    assert _readable(None) is None
