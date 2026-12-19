import json

import requests
from click.testing import CliRunner

from oncall_agent.cli import main


class _FakeOllamaResponse:
    def __init__(self, payload: dict):
        self.status_code = 200
        self._payload = payload

    def json(self):
        return self._payload


_ALWAYS_DIAGNOSE_DECISION = json.dumps(
    {
        "action": "diagnose",
        "diagnosis": {
            "root_cause": "stubbed diagnosis",
            "confidence": 0.5,
            "proposed_fix": "escalate",
        },
    }
)


def test_simulate_list_shows_every_scenario(monkeypatch):
    monkeypatch.setenv("COLUMNS", "200")
    result = CliRunner().invoke(main, ["simulate", "list"])
    assert result.exit_code == 0
    for name in ("bad-deploy", "oom-crash-loop", "dependency-outage", "network-partition", "disk-pressure", "config-drift"):
        assert name in result.output


def test_simulate_run_bad_deploy(tmp_path):
    log_path = tmp_path / "sim.jsonl"
    result = CliRunner().invoke(
        main, ["simulate", "run", "bad-deploy", "--audit-log", str(log_path)]
    )
    assert result.exit_code == 0
    assert "Diagnosis" in result.output
    assert "rollback" in result.output.lower()
    assert log_path.exists()


def test_simulate_run_unknown_scenario_fails():
    result = CliRunner().invoke(main, ["simulate", "run", "does-not-exist"])
    assert result.exit_code != 0
    assert "Unknown scenario" in result.output


def test_simulate_run_all_prints_a_row_per_scenario(tmp_path, monkeypatch):
    monkeypatch.setenv("COLUMNS", "200")
    log_path = tmp_path / "sim.jsonl"
    result = CliRunner().invoke(
        main, ["simulate", "run-all", "--audit-log", str(log_path)]
    )
    assert result.exit_code == 0
    for name in ("bad-deploy", "oom-crash-loop", "dependency-outage"):
        assert name in result.output
    assert log_path.exists()


def test_simulate_scorecard_prints_accuracy_summary(monkeypatch):
    monkeypatch.setenv("COLUMNS", "200")
    result = CliRunner().invoke(main, ["simulate", "scorecard"])
    assert result.exit_code == 0
    assert "Root-cause accuracy" in result.output
    assert "Action accuracy" in result.output
    for name in ("bad-deploy", "oom-crash-loop", "network-partition"):
        assert name in result.output


def test_simulate_scorecard_writes_a_report(tmp_path, monkeypatch):
    monkeypatch.setenv("COLUMNS", "200")
    report_path = tmp_path / "scorecard.md"
    result = CliRunner().invoke(main, ["simulate", "scorecard", "--report", str(report_path)])
    assert result.exit_code == 0
    assert report_path.exists()
    assert "scorecard" in report_path.read_text().lower()


def test_simulate_scorecard_rejects_unknown_provider():
    result = CliRunner().invoke(main, ["simulate", "scorecard", "--provider", "bogus"])
    assert result.exit_code != 0


def test_simulate_compare_falls_back_to_scripted_only_when_ollama_unreachable(monkeypatch):
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setenv("ONCALL_AGENT_OLLAMA_URL", "http://localhost:1")
    result = CliRunner().invoke(main, ["simulate", "compare"])
    assert result.exit_code == 0
    assert "scripted" in result.output
    assert "unavailable" in result.output.lower()


def test_simulate_compare_writes_a_report(tmp_path, monkeypatch):
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setenv("ONCALL_AGENT_OLLAMA_URL", "http://localhost:1")
    report_path = tmp_path / "comparison.md"
    result = CliRunner().invoke(main, ["simulate", "compare", "--report", str(report_path)])
    assert result.exit_code == 0
    assert report_path.exists()
    assert "scripted" in report_path.read_text().lower()


def test_simulate_scorecard_with_ollama_provider_unreachable_exits_nonzero(monkeypatch):
    monkeypatch.setenv("COLUMNS", "200")

    def raise_connection_error(*args, **kwargs):
        raise requests.ConnectionError("refused")

    monkeypatch.setattr(requests, "post", raise_connection_error)
    result = CliRunner().invoke(main, ["simulate", "scorecard", "--provider", "ollama"])
    assert result.exit_code != 0
    assert "Could not reach Ollama" in result.output


def test_simulate_scorecard_with_a_reachable_ollama_provider(monkeypatch):
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setattr(
        requests, "post", lambda *a, **k: _FakeOllamaResponse({"response": _ALWAYS_DIAGNOSE_DECISION})
    )
    result = CliRunner().invoke(main, ["simulate", "scorecard", "--provider", "ollama"])
    assert result.exit_code == 0
    assert "ollama" in result.output.lower()


def test_simulate_compare_includes_ollama_when_reachable(monkeypatch):
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setattr(
        requests, "post", lambda *a, **k: _FakeOllamaResponse({"response": _ALWAYS_DIAGNOSE_DECISION})
    )
    result = CliRunner().invoke(main, ["simulate", "compare"])
    assert result.exit_code == 0
    assert "scripted" in result.output.lower()
    assert "ollama" in result.output.lower()
    assert "unavailable" not in result.output.lower()


_UNKNOWN_TOOL_DECISION = json.dumps(
    {
        "action": "call_tool",
        "rationale": "checking an unregistered tool",
        "tool_name": "get_weather",
        "tool_arguments": {"service": "checkout-service"},
    }
)


def test_simulate_scorecard_with_ollama_unknown_tool_name_fails_cleanly(monkeypatch):
    """An unrecognized tool_name from the model must not crash with a raw traceback.

    Regression for issue #12: `simulate scorecard --provider ollama` only caught
    OllamaProviderError around run_all_scenarios, so a model naming an unregistered
    tool raised InvestigationError (wrapping a KeyError from ToolRegistry.get) and
    the CLI printed a raw traceback instead of a clean, handled error like `demo`
    already does for this exact failure.
    """
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setattr(
        requests, "post", lambda *a, **k: _FakeOllamaResponse({"response": _UNKNOWN_TOOL_DECISION})
    )
    result = CliRunner().invoke(main, ["simulate", "scorecard", "--provider", "ollama"])
    assert result.exit_code != 0
    assert "unknown tool" in result.output.lower(), (
        "the CLI must print a clean error message for an unrecognized tool_name "
        "(like `demo` already does) instead of letting InvestigationError propagate "
        "uncaught as a raw traceback"
    )


def test_simulate_compare_with_ollama_unknown_tool_name_fails_cleanly(monkeypatch):
    """`simulate compare` must not crash with a raw traceback either.

    Regression for issue #12: the try/except around the Ollama run in
    `simulate compare` only caught OllamaProviderError, not InvestigationError,
    so an unrecognized tool_name from a reachable Ollama model crashed the
    command instead of being reported cleanly (as `demo` already does).
    """
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setattr(
        requests, "post", lambda *a, **k: _FakeOllamaResponse({"response": _UNKNOWN_TOOL_DECISION})
    )
    result = CliRunner().invoke(main, ["simulate", "compare"])
    assert result.exit_code != 0
    assert "unknown tool" in result.output.lower(), (
        "the CLI must print a clean error message for an unrecognized tool_name "
        "(like `demo` already does) instead of letting InvestigationError propagate "
        "uncaught as a raw traceback"
    )


_UNKNOWN_ACTION_DECISION = json.dumps(
    {
        "action": "restart",
        "rationale": "To investigate whether the issue is the root cause",
        "hypothesis": {
            "statement": "checkout-service is failing health checks",
            "confidence": 0.4,
            "evidence": [],
        },
        "proposed_fix": "restart the service",
        "requires_approval": True,
        "category": "High error rate on checkout-service",
    }
)


def test_simulate_compare_with_reachable_ollama_malformed_decision_does_not_say_unavailable(monkeypatch):
    """A reachable Ollama server whose output can't be parsed is not "unavailable".

    Regression for issue #22: the server responded with HTTP 200 (reachable),
    but the model's JSON used an action value ("restart") that isn't one of
    the three LLMAction shapes the provider understands, so OllamaProvider
    raises OllamaProviderError from _parse_response, not from the
    connectivity branch in _generate. `simulate compare` caught every
    OllamaProviderError identically and printed "Ollama provider unavailable,
    comparing against scripted only: ...", which is false here: the server
    was reachable and answered, the response just didn't parse. The CLI
    must report the real parse/validation error without claiming the
    provider is unavailable, while still falling back to scripted-only.
    """
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setattr(
        requests, "post", lambda *a, **k: _FakeOllamaResponse({"response": _UNKNOWN_ACTION_DECISION})
    )
    result = CliRunner().invoke(main, ["simulate", "compare"])
    assert result.exit_code == 0
    assert "scripted" in result.output.lower()
    assert "unavailable" not in result.output.lower(), (
        "the Ollama server responded (HTTP 200) and the model answered; a parse/"
        "validation failure on that answer is not the same as the server being "
        "unavailable, and the CLI must not claim it is"
    )
    assert "unknown action" in result.output.lower(), (
        "the CLI should still surface the real error (that the model returned an "
        "unknown action) even though it isn't phrased as an availability problem"
    )


def test_simulate_compare_still_reports_unavailable_when_ollama_is_unreachable(monkeypatch):
    """Genuine connectivity failures must keep the existing "unavailable" wording.

    Companion to the malformed-decision regression above: a real connection
    failure (OllamaProviderError raised from the requests.RequestException
    branch in _generate) must still produce the "unavailable" fallback
    message unchanged.
    """
    monkeypatch.setenv("COLUMNS", "200")

    def raise_connection_error(*args, **kwargs):
        raise requests.ConnectionError("refused")

    monkeypatch.setattr(requests, "post", raise_connection_error)
    result = CliRunner().invoke(main, ["simulate", "compare"])
    assert result.exit_code == 0
    assert "scripted" in result.output.lower()
    assert "unavailable" in result.output.lower()
