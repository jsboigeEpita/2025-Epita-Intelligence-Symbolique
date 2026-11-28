"""The billable probe needs consent and identifies each requested payload."""

import runpy
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

PROBE = Path(__file__).resolve().parents[4] / "scripts" / "probe_anthropic_thinking.py"


def test_probe_refuses_without_confirmation(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", [str(PROBE), "--model", "claude-haiku-5-5"])
    with pytest.raises(SystemExit) as exc:
        runpy.run_path(str(PROBE), run_name="__main__")
    assert exc.value.code == 2
    assert "--confirm-spend" in capsys.readouterr().err


def test_probe_sends_five_payloads_only_to_fake_client(monkeypatch, capsys):
    calls = []

    class FakeClient:
        def __init__(self, **kwargs):
            self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

        def create(self, **kwargs):
            calls.append(kwargs)

    monkeypatch.setitem(
        sys.modules,
        "openai",
        SimpleNamespace(
            OpenAI=FakeClient, APIStatusError=type("APIStatusError", (Exception,), {})
        ),
    )
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-only")
    monkeypatch.setattr(
        sys, "argv", [str(PROBE), "--model", "claude-haiku-5-5", "--confirm-spend"]
    )
    runpy.run_path(str(PROBE), run_name="__main__")
    assert [call["extra_body"]["thinking"]["type"] for call in calls] == [
        "disabled",
        "enabled",
        "between_tools",
        "adaptive",
        "auto",
    ]
    assert calls[1]["extra_body"]["thinking"]["budget_tokens"] == 1024
    assert all(call["model"] == "claude-haiku-5-5" for call in calls)
    assert capsys.readouterr().out.count("accepted (billable)") == 5
