"""#3544 — the bipolar solver's call leaves the phase; the support relation stays.

**Why.** The phase built 204 attacks between the frame's arguments on the
recorded states of cycle c30 and 0 of them reached the solver — 0 document of
10 received one, at or below the bar of 3 the issue set (the instrument:
``scripts/panel/bipolar_attacks_census_3544.py``, #4345). The solver had
nothing to decide on any document. The extension it returned was never kept
either: ``_write_bipolar_to_state`` writes no ``extensions`` field, so no
field received it, on any run (measured 29/12).

What the reader takes from this lens — the support between two passages, and
the two structural properties of that relation — never came from the solver:
it is computed JVM-free over the recorded ``supports`` edges. So the call
leaves the phase (the coordinator's decision of 30/12), and with it the two
branches it needed: the JVM-absent honest-absent dict (#1670/#1677) and the
fail-loud dict (#1645). There is nothing left to be absent and nothing left
to fail.

**What this file freezes.**

1. The solver is not called, and the payload carries **no** ``extensions``
   key. That is not a detail: the honest-absence ledger counts the members
   of ``extensions`` and falls back to ``supports`` only when the key is
   ABSENT. An empty list reads as "the framework ran and arbitrated
   nothing", which files the axis degraded — and a degraded axis loses its
   sentence in the act (#1671, #2844). No list at all is the right record.
2. The axis is therefore filed ``evaluated`` and the act keeps the bipolar
   sentence — the end-to-end chain, phase → writer → ledger → act.
3. The support relation the translator established still reaches the writer
   (carried over from #1645's witness, which froze exactly that).
4. The phase needs no JVM: the jpype-less probe of #1677 — carried over
   here — now proves the phase **answers** in an environment without jpype
   instead of degrading.

The two files this one replaces — ``test_bipolar_honest_degraded_1645.py``
and ``test_bipolar_jvm_guard_1677.py`` — froze contracts that no longer
exist (the honest-absent dict and the fail-loud dict, both of which the
solver's call needed). Their instruments and their surviving assertions are
carried here; the deletion is justified in the pull request body.

Privacy: synthetic sentences only — no corpus content.
"""

from __future__ import annotations

import asyncio
import subprocess
import sys
import textwrap
from unittest.mock import AsyncMock, MagicMock, patch

from argumentation_analysis.core.shared_state import UnifiedAnalysisState
from argumentation_analysis.orchestration.invoke_callables import _invoke_bipolar
from argumentation_analysis.orchestration.state_writers import (
    _write_bipolar_to_state,
)
from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
    _collect_structured_arg_findings,
)

# The handler class the phase used to instantiate. Patching it proves the
# phase does not reach for it any more.
_BRIDGE_BIPOLAR = (
    "argumentation_analysis.agents.core.logic.bipolar_handler.BipolarHandler"
)

# The translator the phase calls when the context carries no supports.
_TRANSLATOR_SRC = (
    "argumentation_analysis.orchestration.structured_arg_translator"
    ".translate_to_bipolar_supports"
)

# Three synthetic passages. The middle one carries the other two: it is the
# passage several arguments rest on (#4060).
_BRIDGE_TEXT = "Le rapport d'inspection est ancien."
_LEFT_TEXT = "Le pont ne tiendra pas l'hiver."
_RIGHT_TEXT = "La bibliothèque doit être financée."


def _ctx() -> dict:
    """A context whose supports name the caller's own texts.

    The frame mints the positional unit ids over the caller's list (#3014):
    ``arg_1`` = the left passage, ``arg_2`` = the bridge, ``arg_3`` = the
    right one. The support pairs name the texts, so the join has to resolve
    them to those ids.
    """
    return {
        "arguments": [_LEFT_TEXT, _BRIDGE_TEXT, _RIGHT_TEXT],
        "supports": [
            [_BRIDGE_TEXT, _LEFT_TEXT],
            [_BRIDGE_TEXT, _RIGHT_TEXT],
        ],
    }


def _run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


def _state_with_the_phase_output(output: dict, ctx: dict) -> UnifiedAnalysisState:
    """A state written by the production writer, from the phase's payload."""
    state = UnifiedAnalysisState("synthetic bipolar probe")
    state.raw_text = " ".join([_LEFT_TEXT, _BRIDGE_TEXT, _RIGHT_TEXT])
    state.identified_arguments = {
        "arg_1": _LEFT_TEXT,
        "arg_2": _BRIDGE_TEXT,
        "arg_3": _RIGHT_TEXT,
    }
    _write_bipolar_to_state(output, state, ctx)
    return state


class TestTheSolverIsNotCalled:
    """The phase stopped calling the solver — nothing reaches it any more."""

    def test_the_handler_is_never_instantiated(self):
        handler = MagicMock()
        handler.analyze_bipolar_framework.side_effect = AssertionError(
            "the bipolar solver must not be called any more (#3544)"
        )
        with patch(_BRIDGE_BIPOLAR, return_value=handler):
            output = _run(_invoke_bipolar("synthetic text", _ctx()))
        handler.analyze_bipolar_framework.assert_not_called()

    def test_the_payload_says_the_solver_did_not_run(self):
        output = _run(_invoke_bipolar("synthetic text", _ctx()))
        statistics = output.get("statistics") or {}
        assert statistics.get("solver") == "not_called"
        assert statistics.get("backend") == "not-called"
        assert "0" in str(statistics.get("solver_reason"))


class TestThePayloadCarriesNoExtensionList:
    """The trap of the change: an empty list would file the axis degraded."""

    def test_the_payload_has_no_extensions_key(self):
        output = _run(_invoke_bipolar("synthetic text", _ctx()))
        assert "extensions" not in output
        assert output.get("extensions") is None

    def test_the_payload_is_not_degraded(self):
        # A degraded payload files the axis degraded whatever it carries; the
        # axis is evaluated on its supports, not on a solver's verdict.
        output = _run(_invoke_bipolar("synthetic text", _ctx()))
        assert "degraded" not in output
        assert output.get("absent_reason") is None

    def test_the_ledger_files_the_axis_evaluated(self):
        ctx = _ctx()
        output = _run(_invoke_bipolar("synthetic text", ctx))
        state = _state_with_the_phase_output(output, ctx)
        entry = state.structured_arg_status["bipolar_argumentation"]
        assert entry["status"] == "evaluated"
        assert entry["degraded"] is False

    def test_an_empty_extensions_list_would_file_the_axis_degraded(self):
        """The control for the test above: the same payload with the list the
        change refuses to write is filed degraded, and loses its sentence.

        It is what an empty list MEANS to the ledger, stated as a test rather
        than as a comment — so the reason for the absent key is pinned.
        """
        ctx = _ctx()
        output = _run(_invoke_bipolar("synthetic text", ctx))
        payload = dict(output)
        payload["extensions"] = []
        state = _state_with_the_phase_output(payload, ctx)
        entry = state.structured_arg_status["bipolar_argumentation"]
        assert entry["status"] == "evaluated_empty"
        assert entry["degraded"] is True


class TestTheActKeepsTheSentence:
    """The end-to-end consequence: the support relation reaches the reader."""

    def test_the_act_still_projects_the_bipolar_axis(self):
        ctx = _ctx()
        output = _run(_invoke_bipolar("synthetic text", ctx))
        state = _state_with_the_phase_output(output, ctx)
        capabilities = {
            finding.capability for finding in _collect_structured_arg_findings(state)
        }
        assert "bipolar_argumentation" in capabilities

    def test_the_sentence_names_the_passage_and_its_dependents(self):
        ctx = _ctx()
        output = _run(_invoke_bipolar("synthetic text", ctx))
        state = _state_with_the_phase_output(output, ctx)
        findings = [
            finding
            for finding in _collect_structured_arg_findings(state)
            if finding.capability == "bipolar_argumentation"
        ]
        assert len(findings) == 1
        statement = findings[0].statement
        # The passage in the document's words — the ids give the writer
        # nothing to describe (#3156, #3544).
        assert _BRIDGE_TEXT in statement
        assert _LEFT_TEXT in statement
        assert _RIGHT_TEXT in statement

    def test_a_degraded_axis_loses_its_sentence(self):
        """The control: with the axis filed degraded, the act drops it — the
        sentence the supports earn is exactly what an empty list would cost.
        """
        ctx = _ctx()
        output = _run(_invoke_bipolar("synthetic text", ctx))
        payload = dict(output)
        payload["extensions"] = []
        state = _state_with_the_phase_output(payload, ctx)
        capabilities = {
            finding.capability for finding in _collect_structured_arg_findings(state)
        }
        assert "bipolar_argumentation" not in capabilities


class TestTheSupportRelationSurvives:
    """Carried over from #1645: the translator's work reaches the writer."""

    def test_the_writer_persists_the_translator_supports(self):
        translator_outcome = MagicMock()
        translator_outcome.relations = [
            ("corpus_A", "corpus_B"),
            ("corpus_B", "corpus_A"),
        ]
        translator_outcome.cause = "ok"
        translator_outcome.error = ""

        # ctx WITHOUT supports ⇒ the phase calls the translator itself.
        ctx = {"arguments": ["corpus_A", "corpus_B"]}

        with patch(_TRANSLATOR_SRC, new=AsyncMock(return_value=translator_outcome)):
            output = _run(_invoke_bipolar("opaque text", ctx))

        # The supports are echoed as 2 id-keyed pairs — NOT zeroed to [].
        assert output["supports"] == [
            ["arg_1", "arg_2"],
            ["arg_2", "arg_1"],
        ]

        state = MagicMock()
        _write_bipolar_to_state(output, state, ctx)

        state.add_bipolar_result.assert_called_once()
        call_args = state.add_bipolar_result.call_args.args
        # signature: add_bipolar_result(fw_type, arguments, supports, …)
        assert call_args[2] == [
            ["arg_1", "arg_2"],
            ["arg_2", "arg_1"],
        ], "writer must persist the translator's supports, not []"


# ---------------------------------------------------------------------------
# The phase needs no JVM — the #1677 probe, carried over
# ---------------------------------------------------------------------------

# A self-contained probe that simulates a jpype-less environment: a
# ``sys.meta_path`` finder refusing ``jpype`` is installed BEFORE anything of
# the project is imported, then ``_invoke_bipolar`` is called with one
# synthetic support pair. ``RETURNED <json>`` on the payload, ``RAISED`` if
# the phase could not answer. The main session asserts on that marker.
#
# A subprocess, not a ``sys.modules`` fixture: the only faithful way to
# simulate "jpype not importable" is a finder that refuses the module, and
# doing that inside the main pytest session corrupts the shared
# ``agents.core.logic`` / ``jvm_setup`` module objects. The subprocess
# isolates the manipulation completely.
_PROBE = textwrap.dedent("""
    import asyncio, json, sys


    class _Blocker:
        def find_spec(self, name, path=None, target=None):
            if name == "jpype" or name.startswith("jpype."):
                raise ModuleNotFoundError("No module named '%s' (simulated jpype-less env, #1677)" % name)
            return None


    sys.meta_path.insert(0, _Blocker())

    import argumentation_analysis.orchestration.invoke_callables as mod

    ctx = {
        "arguments": ["prop_1", "prop_2"],
        "supports": [["prop_1", "prop_2"]],
        "attacks": [],
    }
    try:
        out = asyncio.new_event_loop().run_until_complete(
            mod._invoke_bipolar("synthetic probe text", ctx)
        )
        print("RETURNED " + json.dumps({
            "degraded": out.get("degraded"),
            "absent_reason": out.get("absent_reason"),
            "extensions": out.get("extensions"),
            "has_extensions_key": "extensions" in out,
            "supports": out.get("supports"),
            "backend": out.get("statistics", {}).get("backend"),
        }))
    except Exception as e:
        print("RAISED %s: %s" % (type(e).__name__, e))
    """)


def _run_probe() -> str:
    """Run the jpype-less probe in a clean subprocess; return its last stdout line."""
    result = subprocess.run(
        [sys.executable, "-c", _PROBE],
        capture_output=True,
        text=True,
        timeout=180,
    )
    lines = [ln.strip() for ln in result.stdout.splitlines() if ln.strip()]
    if not lines:
        # No marker line means the probe crashed before printing one.
        raise AssertionError(
            "probe produced no marker line.\\nstderr:\\n" + result.stderr[-2000:]
        )
    return lines[-1]


def test_the_phase_answers_without_jpype() -> None:
    """Without jpype the phase answers — it does not degrade, and does not raise.

    #1677 froze the opposite contract (the JVM-absent honest-absent dict),
    which existed only because the phase called a JVM solver. With the call
    gone, the phase needs no JVM: the same probe proves it answers, and the
    payload it returns is the normal one.
    """
    marker = _run_probe()
    assert marker.startswith("RETURNED "), (
        "expected the phase's payload, but the probe " + marker
    )
    import json

    payload = json.loads(marker[len("RETURNED ") :])
    # No degradation: the axis is evaluated on its supports.
    assert payload["degraded"] is None
    assert payload["absent_reason"] is None
    # No extension list at all — not even an empty one.
    assert payload["has_extensions_key"] is False
    assert payload["extensions"] is None
    # The support relation is echoed, not zeroed. #3014: the echo is keyed by
    # the frame's nodes — the positional unit ids the caller's texts minted
    # (prop_1=arg_1, prop_2=arg_2).
    assert payload["supports"] == [["arg_1", "arg_2"]]
    assert payload["backend"] == "not-called"
