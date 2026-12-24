"""tests/scenarios/run.py가 가짜 도구로 T1~T8을 모두 통과하는지. 담당: C

러너가 코드 변경으로 조용히 깨지면 실제 서비스로 시험하는 날 증빙을 만들 수 없으므로 자동 테스트에 넣습니다.
"""

import importlib.util
import json
from pathlib import Path

import pytest

RUN = Path(__file__).parent / "scenarios" / "run.py"


@pytest.fixture
def run_module(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("scenario_run", RUN)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "RESULTS", tmp_path)  # 저장소의 결과 파일을 건드리지 않음
    monkeypatch.setattr(module, "LOGS", tmp_path / "logs", raising=False)
    monkeypatch.setattr(module, "load_dotenv", lambda **kwargs: None)
    for key in ("WEBHOOK_SECRET", "APPROVER_NAME", "APPROVER_TOKEN", "FAULT_AT", "FAULT_MODE"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr("leave.retry.time.sleep", lambda seconds: None)
    return module


def test_all_scenarios_pass_with_fake_tools(run_module, tmp_path):
    runner = run_module.Runner(real=False, tag="pytest")
    for sid in run_module.ORDER:
        getattr(runner, sid.lower())()
    failed = [r["ID"] for r in runner.results if not r["통과"]]
    assert failed == []
    assert [r["ID"] for r in runner.results] == ["T1", "T2", "T3", "T4", "T5-1", "T5-2", "T6", "T7", "T8"]

    saved = runner.save()
    assert saved.exists() and saved.with_suffix(".json").exists()
    text = saved.read_text(encoding="utf-8") + saved.with_suffix(".json").read_text(encoding="utf-8")
    assert "fake-webhook-secret" not in text and "fake-approver-token" not in text and "sha256=" not in text


def test_runner_catches_a_compensation_that_lies(run_module, monkeypatch):
    # 되돌리지 않고 COMPENSATED라고만 답하면, 재조회로 실패를 잡아야 합니다.
    monkeypatch.setattr("leave.graph.compensate", lambda state, tools: {"status": "COMPENSATED"})
    runner = run_module.Runner(real=False, tag="pytest")
    runner.t7()
    assert runner.results[-1]["통과"] is False


def test_failed_lookup_at_start_does_not_stop_the_run(run_module, tmp_path):
    # 실제 시험 중 남은 연차 조회가 한 번 실패해도 멈추지 않고, 다른 시험과 결과 파일이 남아야 합니다.
    from leave.tools.base import ToolError

    runner = run_module.Runner(real=False, tag="pytest")
    original, calls = runner.raw_tools.ledger.get_balance, []

    def flaky(employee):
        calls.append(employee)
        if len(calls) == 1:
            raise ToolError("Airtable GET: 503")
        return original(employee)

    runner.raw_tools.ledger.get_balance = flaky
    for sid in run_module.ORDER:
        runner.run(sid)
    by_id = {r["ID"]: r for r in runner.results}
    assert by_id["T1"]["통과"] is False  # 신청 전 연차를 확인하지 못했으니 통과로 두지 않음
    assert all(by_id[sid]["통과"] for sid in ("T2", "T3", "T6", "T7", "T8"))
    assert len(list(tmp_path.glob("*.json"))) == 1 and len(list(tmp_path.glob("*.md"))) == 1


def test_error_in_one_scenario_is_recorded_and_saved_at_once(run_module, tmp_path):
    runner = run_module.Runner(real=False, tag="pytest")

    def broken():
        raise RuntimeError("웹훅 응답에 run_id가 없음")

    runner.t2 = broken
    runner.run("T2")
    (saved,) = tmp_path.glob("*.json")  # 시험 하나가 끝나자마자 저장됨
    assert "오류" in saved.read_text(encoding="utf-8")
    assert runner.results[-1]["ID"] == "T2" and runner.results[-1]["통과"] is False
    runner.run("T7")
    assert runner.results[-1]["통과"] is True


def test_runner_leaves_an_audit_log_for_every_run(run_module, tmp_path):
    # 실제 서비스로 한 번 돌린 뒤 감사로그가 비어 있으면 증빙을 위해 다시 돌려야 합니다.
    runner = run_module.Runner(real=False, tag="pytest")
    for sid in run_module.ORDER:
        runner.run(sid)
    (log,) = (tmp_path / "logs").glob("*.jsonl")
    lines = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
    logged = {line["run_id"] for line in lines}
    assert {r["run_id"] for r in runner.results if r["run_id"]} <= logged
    assert "kim" not in {line["target"] for line in lines}
    t6 = next(r["run_id"] for r in runner.results if r["ID"] == "T6")
    assert [line["retries"] for line in lines if line["run_id"] == t6 and line["node"] == "add_calendar"] == [1]
