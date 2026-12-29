"""Airtable 연동. 실제로 호출하지 않고, 보내는 내용과 응답 처리를 확인합니다."""

import pytest
import requests

from leave.tools.airtable import AirtableLedger
from leave.tools.base import ToolError
from stub_session import StubSession

RUN_ID = "0b9f6c1e-1111-4222-8333-444455556666"
URL = "https://api.airtable.com/v0/appTest"


def ledger(*replies):
    session = StubSession(*replies)
    return AirtableLedger(session, "appTest"), session


def rows(*fields):
    return 200, {"records": [{"id": f"rec{i}", "fields": f} for i, f in enumerate(fields)]}


KIM = {"name": "kim", "balance": 14.5}
DEDUCTION = {"run_id": RUN_ID, "days": 0.5}


def test_get_balance():
    book, session = ledger(rows(KIM))
    assert book.get_balance("kim") == 14.5
    method, url, kwargs = session.calls[0]
    assert (method, url) == ("GET", f"{URL}/Employees")
    assert kwargs["params"] == {"filterByFormula": '{name}="kim"'}
    assert kwargs["timeout"] == 10


@pytest.mark.parametrize("reply", [rows(), rows(KIM, KIM), rows({"name": "lee", "balance": 1})])
def test_balance_needs_exactly_one_matching_employee(reply):
    book, _ = ledger(reply)
    with pytest.raises(ToolError, match="kim"):
        book.get_balance("kim")


def test_balance_that_is_not_a_number_fails():
    book, _ = ledger(rows({"name": "kim", "balance": {"error": "#ERROR!"}}))
    with pytest.raises(ToolError, match="balance"):
        book.get_balance("kim")


def test_employee_name_cannot_change_the_formula():
    book, session = ledger(rows(KIM))
    with pytest.raises(ToolError):
        book.get_balance('x" & "\\')
    assert session.calls[0][2]["params"]["filterByFormula"] == r'{name}="x\" & \"\\"'


@pytest.mark.parametrize(("reply", "expected"), [(rows(DEDUCTION), True), (rows(), False)])
def test_is_deducted(reply, expected):
    book, session = ledger(reply)
    assert book.is_deducted(RUN_ID) is expected
    assert session.calls[0][1] == f"{URL}/Deductions"


def test_deduct_writes_one_row_per_run_id():
    book, session = ledger(rows(KIM), (200, {"records": []}))
    book.deduct(RUN_ID, "kim", 0.5)
    method, url, kwargs = session.calls[1]
    assert (method, url) == ("PATCH", f"{URL}/Deductions")
    assert kwargs["json"] == {
        "performUpsert": {"fieldsToMergeOn": ["run_id"]},
        "records": [{"fields": {"run_id": RUN_ID, "employee": ["rec0"], "days": 0.5}}],
    }


def test_deduct_for_unknown_employee_writes_nothing():
    book, session = ledger(rows())
    with pytest.raises(ToolError):
        book.deduct(RUN_ID, "kim", 0.5)
    assert len(session.calls) == 1


def test_restore_deletes_the_row():
    book, session = ledger(rows(DEDUCTION), (200, {"deleted": True}))
    book.restore(RUN_ID, "kim", 0.5)
    assert session.calls[1][:2] == ("DELETE", f"{URL}/Deductions/rec0")


def test_restore_when_already_restored_does_nothing():
    book, session = ledger(rows())
    book.restore(RUN_ID, "kim", 0.5)
    assert len(session.calls) == 1


@pytest.mark.parametrize("status", [401, 403, 422, 429, 500])
def test_http_error_becomes_tool_error(status):
    book, _ = ledger(*[(status, {})] * 4)
    for call in (
        lambda: book.get_balance("kim"),
        lambda: book.is_deducted(RUN_ID),
        lambda: book.deduct(RUN_ID, "kim", 1),
        lambda: book.restore(RUN_ID, "kim", 1),
    ):
        with pytest.raises(ToolError, match=str(status)):
            call()


def test_connection_error_becomes_tool_error_without_details():
    book, _ = ledger(requests.Timeout("secret"))
    with pytest.raises(ToolError, match="Timeout") as caught:
        book.get_balance("kim")
    assert "secret" not in str(caught.value)
