"""tests/scenarios/run.py가 가짜 도구로 T1~T8을 모두 통과하는지. 담당: C

러너가 코드 변경으로 조용히 깨지면 실제 서비스로 시험하는 날 증빙을 만들 수 없으므로 자동 테스트에 넣습니다.
"""

import importlib.util
from pathlib import Path

import pytest

RUN = Path(__file__).parent / "scenarios" / "run.py"


@pytest.fixture
def run_module(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("scenario_run", RUN)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "RESULTS", tmp_path)  # 저장소의 결과 파일을 건드리지 않음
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
