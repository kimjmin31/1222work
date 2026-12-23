"""Airtable 연차 기록 연동. 담당: B

차감은 Deductions에 한 줄 추가, 복원은 그 줄 삭제입니다. 남은 연차는 Airtable이 계산합니다.
다시 시도하는 일은 여기서 하지 않습니다 (담당: C).
"""

import os

import requests
from dotenv import load_dotenv

from leave.tools.base import ToolError

TIMEOUT = 10  # 초 (docs/policy.md)


class AirtableLedger:
    def __init__(self, session: requests.Session, base_id: str):
        self._session = session
        self._url = f"https://api.airtable.com/v0/{base_id}"

    def get_balance(self, employee):
        balance = self._employee(employee)["fields"].get("balance")
        if not isinstance(balance, (int, float)):
            raise ToolError(f"Airtable balance가 숫자가 아닙니다: {employee}")
        return balance

    def is_deducted(self, run_id):
        return bool(self._find("Deductions", "run_id", run_id))

    def deduct(self, run_id, employee, days):
        fields = {"run_id": run_id, "employee": [self._employee(employee)["id"]], "days": days}
        # 같은 run_id의 줄이 있으면 새로 만들지 않고 덮어써서, 두 번 불러도 한 번만 차감됩니다.
        body = {"performUpsert": {"fieldsToMergeOn": ["run_id"]}, "records": [{"fields": fields}]}
        self._call("PATCH", "Deductions", json=body)

    def restore(self, run_id, employee, days):
        for record in self._find("Deductions", "run_id", run_id):
            self._call("DELETE", f"Deductions/{record['id']}")

    def _employee(self, name):
        found = self._find("Employees", "name", name)
        if len(found) != 1:
            raise ToolError(f"연차 기록에서 직원을 한 명으로 찾지 못했습니다: {name} ({len(found)}명)")
        return found[0]

    def _find(self, table, field, value):
        # 신청서의 이름이 수식을 바꾸지 못하도록 따옴표를 막고, 받은 값도 다시 비교합니다.
        escaped = value.replace("\\", "\\\\").replace('"', '\\"')
        body = self._call("GET", table, params={"filterByFormula": f'{{{field}}}="{escaped}"'}).json()
        return [r for r in body["records"] if r["fields"].get(field) == value]

    def _call(self, method, path, **kwargs):
        try:
            response = self._session.request(method, f"{self._url}/{path}", timeout=TIMEOUT, **kwargs)
        except requests.RequestException as e:
            # 오류 문구에 주소가 섞일 수 있어 종류만 남깁니다.
            raise ToolError(f"Airtable {method}: {type(e).__name__}") from e
        if not response.ok:
            raise ToolError(f"Airtable {method}: {response.status_code}")
        return response


def ledger_from_env() -> AirtableLedger:
    load_dotenv(override=True)  # 컴퓨터에 남아 있는 예전 환경 변수보다 .env를 우선합니다
    session = requests.Session()
    session.headers["Authorization"] = f"Bearer {os.environ['AIRTABLE_TOKEN']}"
    return AirtableLedger(session, os.environ["AIRTABLE_BASE_ID"])
