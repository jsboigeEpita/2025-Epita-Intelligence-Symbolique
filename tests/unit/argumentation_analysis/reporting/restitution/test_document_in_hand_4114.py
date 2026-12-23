"""#4114 — the whole document in front of the three act writers."""

import inspect
from types import SimpleNamespace

import pytest

from argumentation_analysis.orchestration import invoke_callables
from argumentation_analysis.orchestration.unified_pipeline import _resolve_acts_read
from argumentation_analysis.reporting.restitution.document_in_hand import (
    ACTS_READ_ENV_VAR,
    DOCUMENT_RULE,
    acts_read_state_value,
    parse_acts_read_value,
    with_document,
)

PROMPT = "Tu es l'auteur de l'ACTE I.\n  - règle {{gardée}} telle quelle\n"


def _state(armed="", raw_text="Le conseil s'ouvre. Fin."):
    return SimpleNamespace(acts_read_armed=armed, raw_text=raw_text)


def test_the_control_sends_the_prompt_as_built():
    assert with_document(_state(), PROMPT) is PROMPT
    assert with_document(SimpleNamespace(), PROMPT) is PROMPT


def test_the_arm_puts_the_document_first_and_keeps_the_prompt_whole():
    sent = with_document(_state("document"), PROMPT)
    assert sent.endswith(PROMPT)
    assert (
        sent.index("Le conseil s'ouvre.")
        < sent.index(DOCUMENT_RULE)
        < sent.index(PROMPT)
    )


def test_a_document_cannot_open_a_template_block():
    sent = with_document(_state("document", "avant {{$x}} après"), "p")
    assert "{{" not in sent


def test_an_armed_run_without_a_document_raises():
    with pytest.raises(ValueError, match="no document"):
        with_document(_state("document", "  "), PROMPT)


def test_the_arm_is_named_closed_and_read_at_setup(monkeypatch):
    monkeypatch.delenv(ACTS_READ_ENV_VAR, raising=False)
    assert _resolve_acts_read(None) == "records"
    monkeypatch.setenv(ACTS_READ_ENV_VAR, "document")
    assert _resolve_acts_read(None) == "document"
    assert _resolve_acts_read({"acts_read": "records"}) == "records"
    assert acts_read_state_value("records") == ""
    assert acts_read_state_value("document") == "document"
    with pytest.raises(ValueError, match=ACTS_READ_ENV_VAR):
        parse_acts_read_value("text")


@pytest.mark.parametrize(
    "invoker",
    ["_invoke_act1_framing", "_invoke_act2_narrative", "_invoke_act3_conclusion"],
)
def test_every_act_sends_its_prompt_through_the_seam(invoker):
    source = inspect.getsource(getattr(invoke_callables, invoker))
    assert source.count("prompt=with_document(state, prompt)") == 1
    assert "prompt=prompt" not in source
