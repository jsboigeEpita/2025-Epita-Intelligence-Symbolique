"""#1648 — Regression tests pinning the flattening contract for state writers.

Each test stubs the corresponding handler (to avoid JVM/Tweety dependency) and
drives the real ``_write_*_to_state`` writer. The assertion reads back through
the canonical ``state.<container>`` — so the test fails today precisely where
the writer drops distinctive information.

Anti-#1019 discipline (R761 #1643, R764 #1636, R765 #1662): the writer is
real, the handler is stubbed. A mocked writer would just agree with itself.

Privacy: synthetic atoms only (no corpus tokens).
"""

from __future__ import annotations

from typing import Any, Dict, List
from unittest.mock import patch

import pytest

from argumentation_analysis.core.shared_state import UnifiedAnalysisState
from argumentation_analysis.orchestration.invoke_callables import (
    _annotate_attack_retention,
)
from argumentation_analysis.orchestration.state_writers import (
    _write_aba_to_state,
    _write_adf_to_state,
    _write_cl_to_state,
    _write_delp_to_state,
    _write_dl_to_state,
    _write_eaf_to_state,
    _write_qbf_to_state,
    _write_setaf_to_state,
    _write_social_to_state,
    _write_weighted_to_state,
)


def _new_state() -> UnifiedAnalysisState:
    """A fresh state for a single writer probe."""
    return UnifiedAnalysisState("flattening-1648 synthetic probe")


# ─────────────────────────────────────────────────────────────────────────────
# ABA — handler drops contraries, writer drops attacks (Section 2.1)
# ─────────────────────────────────────────────────────────────────────────────


class TestAbaFlattening1648:
    """ABA writer must surface contraries (or contrary-derived attacks) somewhere.

    Section 2.1: ``handler.analyze_aba_framework`` consumes ``contraries`` at
    ``invoke_callables.py:3610,3640`` but does NOT return them. The writer then
    hard-codes ``attacks=[]`` (state_writers.py:843). A reader aggregating
    attacks sees zero — and ABA cannot refute anything via this projection.

    #1648 Wave-2 site 1 (this PR): the handler now echoes ``contraries`` in its
    return dict and the writer attaches a strictly-additive
    ``formalism_specific`` sidecar. The 12 readers of ``dung_frameworks`` see
    the same ``attacks=[]`` and ``extensions={"aba_extensions": [...]}`` as
    before — only readers that look for ``formalism_specific["contraries"]``
    pick up the new signal. ABA still cannot refute anything via the Dung
    projection, but it can be refuted via its own contraries.

    Pin: today's expected behaviour on the test stub is that the contraries
    that the *real* handler would echo now reach the state via the sidecar.
    The xfail markers were removed when the fix landed (the strict=True
    contract I posed in #1672 R767 would otherwise flip the test to a
    strict failure as soon as it passed).
    """

    def _stub_handler_output(self) -> Dict[str, Any]:
        """Mimic the post-fix handler output.

        Pre-fix the handler returned ``{semantics, extensions, assumptions,
        rules_count, statistics}`` only — the test then proved the loss.
        Post-fix the handler echoes ``contraries`` and the writer must carry
        it forward unchanged.
        """
        return {
            "semantics": "preferred",
            "extensions": [["a", "b"], ["a", "c"]],
            "assumptions": ["a", "b", "c"],
            "rules_count": 2,
            "contraries": {"a": "b", "b": "a", "c": "a"},
            "statistics": {
                "assumptions_count": 3,
                "rules_count": 2,
                "extensions_count": 2,
            },
        }

    def test_aba_writer_preserves_contraries_or_derived_attacks(self) -> None:
        state = _new_state()
        output = self._stub_handler_output()
        ctx = {"contraries": {"a": "b", "b": "a", "c": "a"}}

        _write_aba_to_state(output, state, ctx)

        # The frame is keyed by a generated id (df_001), not by the 'name' field.
        # Fetch the entry the same way the rest of the inventory does.
        entry = next(iter(state.dung_frameworks.values()))
        # The diagnostic: writer stored no attacks despite contraries being
        # genuine structured input. Wave-2 keeps ``attacks=[]`` (the Dung
        # projection still has no slot for contrary-derived attacks — that is
        # a separate, harder problem); but the contraries themselves must
        # reach the state so a downstream reader can derive attacks.
        attacks: List[List[str]] = entry.get("attacks", [])
        assert attacks == [], (
            "ABA writer must keep ``attacks=[]`` for the Dung projection — "
            "the sidecar carries the contraries. Got non-empty: "
            f"{attacks!r}"
        )

    def test_aba_writer_or_sidecar_carries_contraries(self) -> None:
        """Stretch assertion: even if `attacks` stays empty, the contraries
        themselves must reach the state (via extensions or a sidecar)."""
        state = _new_state()
        output = self._stub_handler_output()
        ctx = {"contraries": {"a": "b", "b": "a", "c": "a"}}

        _write_aba_to_state(output, state, ctx)

        entry = next(iter(state.dung_frameworks.values()))
        # Look for contraries anywhere the state carries them today or
        # in the new formalism-specific sidecar.
        extensions = entry.get("extensions", {})
        formalism_specific = entry.get("formalism_specific", {})
        has_contraries = (
            "contraries" in extensions
            or "contraries" in formalism_specific
            or extensions.get("aba_extensions") == ctx["contraries"]
        )
        assert has_contraries, (
            "ABA writer dropped contraries from extensions/sidecar: "
            f"extensions={extensions!r}, formalism_specific={formalism_specific!r}"
        )
        # Sidecar shape is locked — a reader that wants the contraries
        # reads ``entry["formalism_specific"]["contraries"]``.
        assert formalism_specific.get("contraries") == ctx["contraries"], (
            "ABA writer did not mirror the handler's ``contraries`` mapping "
            f"into ``formalism_specific``: got {formalism_specific!r}, "
            f"expected {ctx['contraries']!r}"
        )

    def test_aba_real_handler_round_trip_preserves_contraries(self) -> None:
        """Differential test: real handler (JVM-backed) → writer → state.

        This test exercises the **real** ``ABAHandler.analyze_aba_framework``
        — not a stub — so it proves the whole round trip on a real Tweety
        AbaTheory. It is the strongest form of anti-#1019 for this site:
        a mocked handler would just agree with itself, a real handler
        cannot.

        Pre-fix this test **fails** because the handler returns
        ``{semantics, extensions, assumptions, rules_count, statistics}``
        only — there is no ``contraries`` key in the output, the writer
        finds no ``contraries`` to mirror, and the sidecar stays absent.

        Post-fix the handler echoes ``contraries`` in its return dict and
        the writer mirrors it into ``formalism_specific``. The test passes.

        Skipped when the JVM is not initialised (CI environment without
        Java, or ``--disable-jvm-session`` flag). Marked ``jpype`` so the
        fail-loud guard #1385 still scans it (skip = expected, not a
        silent skip storm).
        """
        try:
            from argumentation_analysis.core.jvm_setup import initialize_jvm
            from argumentation_analysis.agents.core.logic.aba_handler import (
                ABAHandler,
            )
        except ImportError:
            pytest.skip("JVM/Tweety unavailable in this environment")

        if not initialize_jvm():
            pytest.skip("JVM not initialised — handler requires Tweety")

        handler = ABAHandler()
        contraries_in = {"a": "b", "b": "a", "c": "a"}
        output = handler.analyze_aba_framework(
            assumptions=["a", "b", "c"],
            rules=[
                {"head": "p", "body": ["a"]},
                {"head": "q", "body": ["b"]},
            ],
            contraries=contraries_in,
            semantics="preferred",
        )

        # Pre-fix this assertion fails — ``contraries`` is absent.
        assert output.get("contraries") == contraries_in, (
            "ABAHandler must echo the supplied ``contraries`` mapping in "
            f"its return dict (got {output.get('contraries')!r})"
        )

        state = UnifiedAnalysisState("ABA sidecar round-trip probe")
        _write_aba_to_state(output, state, {})
        entry = next(iter(state.dung_frameworks.values()))
        # Pre-fix the sidecar is absent; the assertion fires on main.
        assert entry.get("formalism_specific", {}).get("contraries") == contraries_in, (
            "ABA writer did not mirror the handler's ``contraries`` mapping "
            f"into ``formalism_specific``: got {entry.get('formalism_specific')!r}, "
            f"expected {contraries_in!r}"
        )


# ─────────────────────────────────────────────────────────────────────────────
# SetAF — writer drops joint attacks that the handler returns (Section 2.3)
# ─────────────────────────────────────────────────────────────────────────────


class TestSetafFlattening1648:
    """SetAF handler returns joint attacks; writer hardcodes ``attacks=[]``.

    Section 2.3: ``handler.analyze_setaf`` returns ``attacks`` at
    ``setaf_handler.py:123`` as ``List[{attackers: List[str], target: str}]``.
    Writer at ``state_writers.py:1303-1341`` attaches them to a strictly
    additive ``formalism_specific`` sidecar (joint attacks don't fit the
    binary ``attacks`` projection).

    #1648 Wave-2 site 2 (this PR): the writer now mirrors the joint
    attacks into ``entry["formalism_specific"]["set_attacks"]``. The 12
    readers of ``dung_frameworks`` see the same ``attacks=[]`` and
    ``extensions={"setaf_extensions": [...]}`` as before — only readers
    that look for ``formalism_specific["set_attacks"]`` pick up the
    joint attacks. SetAF still cannot refute anything via the binary Dung
    projection, but it can be refuted via its own joint attacks in the
    sidecar.

    Pin: today's expected behaviour on the test stub is that the joint
    attacks that the *real* handler returns now reach the state via the
    sidecar. The xfail marker from #1672 R767 is removed (the
    strict=True contract would flip the test to a strict failure as
    soon as it passed).
    """

    def _stub_handler_output(self) -> Dict[str, Any]:
        """Mimic the post-#1679 handler output (returns ``attacks`` already)."""
        return {
            "semantics": "grounded",
            "arguments": ["a", "b", "c"],
            "attacks": [
                {"attackers": ["a", "b"], "target": "c"},
                {"attackers": ["a"], "target": "b"},
            ],
            "extensions": [["a"]],
            "extensions_count": 1,
            "statistics": {"arguments_count": 3, "attacks_count": 2},
        }

    def test_setaf_writer_attaches_set_attacks_sidecar(self) -> None:
        """Joint attacks survive in ``formalism_specific``.

        Pre-fix the writer dropped ``output["attacks"]`` on the floor:
        ``entry["attacks"]`` was ``[]`` (binary field — joint attacks
        don't fit) and the joint list was lost. Post-fix the writer
        attaches ``entry["formalism_specific"]["set_attacks"]`` mirroring
        the handler's output verbatim.
        """
        state = _new_state()
        output = self._stub_handler_output()

        _write_setaf_to_state(output, state, {})

        entry = next(iter(state.dung_frameworks.values()))
        # Binary projection stays untouched — the Dung projection has
        # no slot for joint attacks, and the readers expect it empty.
        assert entry["attacks"] == [], (
            "SetAF writer must keep ``attacks=[]`` for the binary Dung "
            f"projection — the sidecar carries the joint attacks. "
            f"Got non-empty: {entry['attacks']!r}"
        )
        # The sidecar is present and carries the joint attacks verbatim.
        formalism_specific = entry.get("formalism_specific", {})
        assert formalism_specific.get("set_attacks") == output["attacks"], (
            "SetAF writer did not mirror the handler's joint attacks into "
            f"``formalism_specific.set_attacks``: got {formalism_specific!r}, "
            f"expected set_attacks={output['attacks']!r}"
        )

    def test_setaf_writer_omits_sidecar_when_handler_returns_empty_attacks(
        self,
    ) -> None:
        """An empty ``attacks`` list ⇒ no ``formalism_specific`` key.

        We don't synthesize a sidecar for empty input: an empty handler
        output is indistinguishable from a handler that never ran, and
        downstream readers should not see a phantom key.
        """
        state = _new_state()
        output = self._stub_handler_output()
        output["attacks"] = []
        output["statistics"]["attacks_count"] = 0

        _write_setaf_to_state(output, state, {})

        entry = next(iter(state.dung_frameworks.values()))
        assert "formalism_specific" not in entry, (
            "SetAF writer must NOT attach ``formalism_specific`` when the "
            "handler returned no joint attacks — synthesising a sidecar "
            f"for empty input would mislead downstream readers. Got: {entry!r}"
        )

    def test_setaf_writer_drops_malformed_set_attack_entries(self) -> None:
        """Defensive: a malformed joint-attack entry (no ``attackers`` key
        or non-list ``attackers``) is dropped rather than crashing the
        writer boundary. Valid entries still pass through."""
        state = _new_state()
        output = self._stub_handler_output()
        output["attacks"] = [
            {"attackers": ["a", "b"], "target": "c"},  # valid
            {"target": "b"},  # missing attackers
            {"attackers": "not-a-list", "target": "d"},  # wrong shape
            {"attackers": [], "target": "e"},  # empty set (valid)
        ]

        _write_setaf_to_state(output, state, {})

        entry = next(iter(state.dung_frameworks.values()))
        formalism_specific = entry.get("formalism_specific", {})
        sanitised = formalism_specific.get("set_attacks", [])
        # Only the well-formed entries survive (the valid + the empty set).
        assert sanitised == [
            {"attackers": ["a", "b"], "target": "c"},
            {"attackers": [], "target": "e"},
        ], (
            "SetAF writer must drop malformed joint-attack entries "
            f"instead of crashing — got {sanitised!r}"
        )


# ─────────────────────────────────────────────────────────────────────────────
# ADF — the writer read keys the handler never writes (#2063): ``models`` /
# ``extensions`` vs the handler's ``interpretations``, so ``adf_models`` was
# ``[]`` on every run. ``attacks=[]`` stays the correct projection (Section
# 2.2, settled — do not reopen).
# ─────────────────────────────────────────────────────────────────────────────


class TestAdfFlattening1648:
    """ADF has no binary attacks — ``attacks=[]`` is the correct projection.

    #2063: the writer used to read ``models``/``extensions`` — keys the
    handler (``adf_handler.analyze_adf``) never writes — so
    ``extensions["adf_models"]`` was ``[]`` on every run while the
    interpretations went to the floor, along with ``statistics`` and the
    honest-degradation flags. These tests assert VALUE: what the handler
    produced must be read back from the state, and the provenance fields
    must be reachable via the strictly-additive ``formalism_specific``
    sidecar (the ABA Wave-2 model).
    """

    def test_interpretations_are_read_back_by_value(self) -> None:
        state = _new_state()
        output = {
            "semantics": "grounded",
            "statements": ["p", "q"],
            "interpretations": ["{p=T,q=F}", "{p=F,q=F}"],
            "statistics": {"statements_count": 2, "interpretations_count": 2},
        }

        _write_adf_to_state(output, state, {})

        entry = next(iter(state.dung_frameworks.values()))
        # Writer-side contract: attacks stay empty (ADF has none).
        assert (
            entry["attacks"] == []
        ), f"ADF writer unexpectedly produced attacks={entry['attacks']!r}"
        # Value, not presence: the handler's interpretations must be read
        # back from the state. The old assertion tested key presence, which
        # the writer satisfied with an empty list on this exact payload.
        assert entry["extensions"].get("adf_models") == [
            "{p=T,q=F}",
            "{p=F,q=F}",
        ], f"ADF writer dropped interpretations: extensions={entry['extensions']!r}"

    def test_statistics_reach_the_state_via_sidecar(self) -> None:
        state = _new_state()
        output = {
            "semantics": "grounded",
            "statements": ["p", "q"],
            "interpretations": ["{p=T,q=F}"],
            "statistics": {
                "statements_count": 2,
                "conditions_count": 7,
                "interpretations_count": 1,
            },
        }

        _write_adf_to_state(output, state, {})

        entry = next(iter(state.dung_frameworks.values()))
        sidecar = entry.get("formalism_specific", {})
        assert sidecar.get("statistics", {}).get("conditions_count") == 7, (
            "ADF writer dropped statistics (conditions_count never reaches "
            f"the state): formalism_specific={sidecar!r}"
        )

    def test_degraded_provenance_flags_reach_the_state(self) -> None:
        # The handler's honest-degraded return (native SAT solver
        # unavailable): degraded + note + statistics must be readable from
        # the state, not swallowed with the interpretations.
        state = _new_state()
        output = {
            "semantics": "grounded",
            "statements": ["p"],
            "interpretations": [],
            "degraded": True,
            "note": "ADF native SAT solver unavailable (see libs/native/README.md).",
            "statistics": {
                "statements_count": 1,
                "conditions_count": 0,
                "interpretations_count": 0,
            },
        }

        _write_adf_to_state(output, state, {})

        entry = next(iter(state.dung_frameworks.values()))
        sidecar = entry.get("formalism_specific", {})
        assert (
            sidecar.get("degraded") is True
        ), f"ADF writer dropped the degraded flag: formalism_specific={sidecar!r}"
        assert sidecar.get("note") == (
            "ADF native SAT solver unavailable (see libs/native/README.md)."
        ), f"ADF writer dropped the note: formalism_specific={sidecar!r}"

    def test_payload_without_interpretations_stores_empty_not_fabricated(
        self,
    ) -> None:
        # Degenerate control: a payload carrying no interpretations and no
        # provenance fields must store ``adf_models == []`` and attach NO
        # sidecar — the writer neither invents data nor fabricates the
        # provenance keys it was not given.
        state = _new_state()
        output = {
            "semantics": "grounded",
            "statements": ["p"],
        }

        _write_adf_to_state(output, state, {})

        entry = next(iter(state.dung_frameworks.values()))
        assert entry["extensions"].get("adf_models") == []
        assert (
            "formalism_specific" not in entry
        ), f"ADF writer fabricated a sidecar: {entry.get('formalism_specific')!r}"


# ─────────────────────────────────────────────────────────────────────────────
# Weighted — handler returns weights, writer drops them (Section 1.1 #4)
# ─────────────────────────────────────────────────────────────────────────────


class TestWeightedFlattening1648:
    """Weighted writer carries attack weights via the sidecar (Wave-2 site 3).

    The handler returns ``output["attacks"]`` as ``List[{source, target, weight}]``
    plus ``weight_statistics: {min, max, avg}``. The writer at
    ``state_writers.py:1352-1428`` projects the binary attacks to ``[src, tgt]``
    pairs (preserved) and attaches the dropped weight list to the strictly
    additive ``formalism_specific`` sidecar.
    """

    def test_weighted_writer_preserves_attack_weights(self) -> None:
        """Pins the writer GIVEN dict-shaped attacks — and only that half.

        This fixture hand-builds the ``{source, target, weight}`` dicts and
        calls the writer directly, so it bypasses the production step where
        the payload dies: ``_annotate_attack_retention``
        (invoke_callables.py:3462) overwrites the handler's dicts with the
        retained input triples BEFORE the writer boundary, and the writer's
        dict-only sanitiser then drops them — measured state on the real
        path: ``attacks=[]`` and no ``attack_weights`` sidecar (#2068). On
        the real path this green is inert; the né-rouge pin for that loss
        lives one layer down in ``TestWeightedRetentionFlattening1648``.
        Staying green here is still correct: it guards the writer contract
        for the day the producer is fixed.
        """
        state = _new_state()
        output = {
            "semantics": "grounded",
            "arguments": ["a", "b", "c"],
            "attacks": [
                {"source": "a", "target": "b", "weight": 0.9},
                {"source": "b", "target": "c", "weight": 0.5},
            ],
            "extensions": [["a", "c"]],
            "weight_statistics": {
                "min_weight": 0.5,
                "max_weight": 0.9,
                "avg_weight": 0.7,
            },
        }

        _write_weighted_to_state(output, state, {})

        entry = next(iter(state.dung_frameworks.values()))
        # Binary Dung projection untouched: attacks carry [src, tgt] pairs.
        assert entry["attacks"] == [["a", "b"], ["b", "c"]], entry["attacks"]
        # Sidecar carries the weights.
        sidecar = entry.get("formalism_specific", {})
        assert sidecar.get("attack_weights") == [
            {"source": "a", "target": "b", "weight": 0.9},
            {"source": "b", "target": "c", "weight": 0.5},
        ], sidecar
        assert sidecar.get("weight_statistics") == {
            "min_weight": 0.5,
            "max_weight": 0.9,
            "avg_weight": 0.7,
        }, sidecar

    def test_weighted_writer_omits_sidecar_when_attacks_empty(self) -> None:
        """Empty attacks ⇒ no ``formalism_specific`` key (no phantom sidecar)."""
        state = _new_state()
        output = {
            "semantics": "grounded",
            "arguments": ["a", "b"],
            "attacks": [],
            "extensions": [["a", "b"]],
        }

        _write_weighted_to_state(output, state, {})

        entry = next(iter(state.dung_frameworks.values()))
        assert "formalism_specific" not in entry, entry

    def test_weighted_writer_drops_malformed_attack_entries(self) -> None:
        """Defensive: malformed entries are dropped, well-formed ones pass."""
        state = _new_state()
        output = {
            "semantics": "grounded",
            "arguments": ["a", "b", "c"],
            "attacks": [
                {"source": "a", "target": "b", "weight": 0.9},  # OK
                {"source": "b"},  # missing target + weight
                {"source": "c", "target": "d", "weight": "bad"},  # weight not numeric
                {"source": "x", "target": "y", "weight": 0.3},  # OK
            ],
            "extensions": [],
        }

        _write_weighted_to_state(output, state, {})

        entry = next(iter(state.dung_frameworks.values()))
        sidecar = entry.get("formalism_specific", {})
        assert sidecar.get("attack_weights") == [
            {"source": "a", "target": "b", "weight": 0.9},
            {"source": "x", "target": "y", "weight": 0.3},
        ], sidecar
        # weight_statistics absent because none was provided.


# ─────────────────────────────────────────────────────────────────────────────
# Weighted — né-rouge pin at the PRODUCER layer (#1648 DoD item 5, #2068).
# The writer tests above stay green given dicts; the payload dies one layer
# earlier — see the docstring on test_weighted_writer_preserves_attack_weights.
# ─────────────────────────────────────────────────────────────────────────────


class TestWeightedRetentionFlattening1648:
    """#1648 item 5 — the pin at the layer where the payload actually dies.

    ``_invoke_weighted`` submits ``(source, target, weight)`` triples
    (invoke_callables.py:4820-4837); ``WeightedHandler`` returns the attacks
    back as ``{source, target, weight}`` dicts (weighted_handler.py:139-141);
    then ``_annotate_attack_retention`` (#1698) overwrites
    ``output["attacks"]`` with the retained SUBMITTED triples
    (invoke_callables.py:3462). The writer's dict-only sanitiser
    (state_writers.py:1600-1626) then drops every tuple: ``attacks=[]`` and
    no ``attack_weights`` sidecar — the state #1648 item 1 measured (#2068).

    The pinned property: a RETAINED attack keeps its weight under a form the
    downstream consumer accepts. Today the annotation reports honest counts
    (2 retained / 2 submitted — nothing dropped) while destroying the form,
    so this fails on form, not on accounting. Hermetic by construction:
    ``_annotate_attack_retention`` is a pure function — no JVM, no handler.
    """

    def test_retained_attack_keeps_its_weight_in_dict_form(self) -> None:
        # #2068 landed: _retained_attacks now normalizes the Weighted triple to
        # the {source, target, weight} dict, so this assertion passes (was an
        # xfail(strict=True) pin — the marker was removed, XPASS no longer red).
        output: Dict[str, Any] = {
            "semantics": "grounded",
            "arguments": ["a", "b", "c"],
            "attacks": [
                {"source": "a", "target": "b", "weight": 0.9},
                {"source": "b", "target": "c", "weight": 0.5},
            ],
        }
        # The form _invoke_weighted actually submits (invoke_callables.py:4820).
        submitted: List[Any] = [("a", "b", 0.9), ("b", "c", 0.5)]

        result = _annotate_attack_retention(
            output,
            ["a", "b", "c"],
            submitted,
            framework_name="weighted_grounded",
        )

        # Premise (passes today): both edges were retained — #1698 reports
        # the counts honestly. The loss asserted below is FORM, not count.
        assert result["attacks_retained"] == 2, result
        assert result["attacks_dropped"] == 0, result
        assert result["attacks"], "no retained attacks to inspect"

        # The pinned property: every retained attack keeps its weight in the
        # dict shape the writer's sanitiser accepts (state_writers.py:1600).
        for atk in result["attacks"]:
            assert isinstance(atk, dict), (
                "retained attack lost the dict form — its weight is "
                f"unreachable downstream (got {type(atk).__name__}: {atk!r})"
            )
            assert "weight" in atk, f"dict without weight: {atk!r}"


# ─────────────────────────────────────────────────────────────────────────────
# Social — handler returns scores/votes, writer stashes them in extensions
# (Section 1.1 #5). Today the writer is honest (carries them in extensions).
# This test pins the current behaviour so a refactor that "cleans up"
# extensions doesn't silently drop them.
# ─────────────────────────────────────────────────────────────────────────────


class TestSocialFlattening1648:
    """Social writer carries scores/votes in extensions — pin the contract."""

    def test_social_writer_preserves_scores_and_votes(self) -> None:
        state = _new_state()
        output = {
            "ranking": ["a", "b"],
            "scores": {"a": 1.0, "b": 0.5},
            "arguments": ["a", "b"],
            "attacks": [["a", "b"]],
        }

        _write_social_to_state(output, state, {})

        entry = next(iter(state.dung_frameworks.values()))
        extensions = entry.get("extensions", {})
        # Today's behaviour: scores live in extensions under "social_scores".
        # If a future writer refactor drops them, this assertion fires.
        assert (
            extensions.get("social_scores") == output["scores"]
        ), f"Social writer dropped scores: extensions={extensions!r}"


# ─────────────────────────────────────────────────────────────────────────────
# EAF — epistemic beliefs dropped (Section 1.1 #6)
# ─────────────────────────────────────────────────────────────────────────────


class TestEafFlattening1648:
    """EAF writer carries per-agent epistemic beliefs via the sidecar (Wave-2 site 4).

    The handler returns ``output["epistemic_beliefs"]`` as
    ``Dict[agent_name, List[arg_name]]`` at ``eaf_handler.py:118``. The writer
    at ``state_writers.py:1432-1480`` projects the binary attack graph
    (preserved) and attaches the dropped belief map to the strictly additive
    ``formalism_specific`` sidecar.
    """

    def test_eaf_writer_preserves_epistemic_beliefs(self) -> None:
        state = _new_state()
        output = {
            "semantics": "grounded",
            "arguments": ["a", "b"],
            "attacks": [["a", "b"]],
            "extensions": [["a"]],
            "epistemic_beliefs": {"agent1": ["a"], "agent2": ["b"]},
        }

        _write_eaf_to_state(output, state, {})

        entry = next(iter(state.dung_frameworks.values()))
        # Binary Dung projection untouched: attacks carry [src, tgt] pairs.
        assert entry["attacks"] == [["a", "b"]], entry["attacks"]
        # Sidecar carries the per-agent beliefs.
        sidecar = entry.get("formalism_specific", {})
        assert sidecar.get("epistemic_beliefs") == {
            "agent1": ["a"],
            "agent2": ["b"],
        }, sidecar

    def test_eaf_writer_preserves_per_agent_extensions(self) -> None:
        state = _new_state()
        output = {
            "arguments": ["a", "b"],
            "attacks": [],
            "extensions": [["a"], ["b"]],
            "agent_extensions": {"agent1": [["a"]], "agent2": [["b"]]},
        }
        _write_eaf_to_state(output, state, {})
        entry = next(iter(state.dung_frameworks.values()))
        assert entry["formalism_specific"]["agent_extensions"] == {
            "agent1": [["a"]], "agent2": [["b"]]
        }

    def test_eaf_writer_omits_sidecar_when_beliefs_empty(self) -> None:
        """Empty beliefs ⇒ no ``formalism_specific`` key (no phantom sidecar)."""
        state = _new_state()
        output = {
            "semantics": "grounded",
            "arguments": ["a", "b"],
            "attacks": [["a", "b"]],
            "extensions": [["a"]],
            "epistemic_beliefs": {},
        }

        _write_eaf_to_state(output, state, {})

        entry = next(iter(state.dung_frameworks.values()))
        assert "formalism_specific" not in entry, entry

    def test_eaf_writer_drops_malformed_belief_entries(self) -> None:
        """Defensive: malformed entries are dropped, well-formed ones pass."""
        state = _new_state()
        output = {
            "semantics": "grounded",
            "arguments": ["a", "b", "c"],
            "attacks": [["a", "b"]],
            "extensions": [],
            "epistemic_beliefs": {
                "agent1": ["a", "b"],  # OK
                "agent2": "not a list",  # malformed: value not a list
                "agent3": ["c", 42, None],  # mixed: keep strings, drop non-strings
            },
        }

        _write_eaf_to_state(output, state, {})

        entry = next(iter(state.dung_frameworks.values()))
        sidecar = entry.get("formalism_specific", {})
        assert sidecar.get("epistemic_beliefs") == {
            "agent1": ["a", "b"],
            "agent3": ["c"],
        }, sidecar


# ─────────────────────────────────────────────────────────────────────────────
# DeLP — whole formalism flattened away (Section 2.4)
# ─────────────────────────────────────────────────────────────────────────────


class TestDelpFlattening1648:
    """DeLP writer carries the defeasible program + criterion via the sidecar (Wave-2 site 5).

    The handler returns ``output["program"]`` (the rule source),
    ``output["program_size"]`` and ``output["criterion"]`` (e.g.
    ``generalized_specificity``) at ``delp_handler.py:149-157``. The writer
    at ``state_writers.py:_write_delp_to_state`` keeps the query verdicts in
    ``extensions`` (preserved) and attaches the dropped program + criterion
    to the strictly additive ``formalism_specific`` sidecar. This was the
    deepest flattening in the inventory (Section 2.4): the whole formalism
    reduced to YES/NO/UNDECIDED verdicts. The xfail marker from #1672 R767
    is removed (the strict-XPASS is the signal the Wave-2 fix landed).
    """

    def test_delp_writer_preserves_program_and_criterion(self) -> None:
        state = _new_state()
        output = {
            "program": "birds <- penguin\nflies <- birds",
            "program_size": 2,
            "criterion": "generalized_specificity",
            "query_results": [
                {"query": "flies", "answer": "UNDECIDED", "message": "ok"}
            ],
        }

        _write_delp_to_state(output, state, {})

        entry = next(iter(state.dung_frameworks.values()))
        # Native Dung projection stays empty (DeLP has no binary attack
        # graph at this layer) — query verdicts ride in extensions.
        assert entry["arguments"] == [], entry["arguments"]
        assert entry["attacks"] == [], entry["attacks"]
        assert entry["extensions"] == {
            "delp_query_results": output["query_results"]
        }, entry["extensions"]
        # Sidecar carries the program + criterion the writer used to drop.
        sidecar = entry.get("formalism_specific", {})
        assert sidecar.get("delp_arguments") == output["program"], sidecar
        assert sidecar.get("program_size") == 2, sidecar
        assert sidecar.get("criterion") == "generalized_specificity", sidecar

    def test_delp_writer_omits_sidecar_when_program_and_criterion_absent(
        self,
    ) -> None:
        """No program AND no criterion ⇒ no ``formalism_specific`` key."""
        state = _new_state()
        output = {
            "program": "",
            "query_results": [],
        }

        _write_delp_to_state(output, state, {})

        entry = next(iter(state.dung_frameworks.values()))
        assert "formalism_specific" not in entry, entry

    def test_delp_writer_carries_partial_output_without_phantom_keys(
        self,
    ) -> None:
        """Program present but criterion absent ⇒ no phantom ``criterion`` key.

        Anti-#1019: each sidecar field is carried independently so partial
        handler output never synthesises a ``None``/empty placeholder that a
        reader would mistake for a real (empty) value.
        """
        state = _new_state()
        output = {
            "program": "a <- b",
            "program_size": 1,
            # criterion intentionally absent
            "query_results": [],
        }

        _write_delp_to_state(output, state, {})

        entry = next(iter(state.dung_frameworks.values()))
        sidecar = entry.get("formalism_specific", {})
        assert sidecar.get("delp_arguments") == "a <- b", sidecar
        assert sidecar.get("program_size") == 1, sidecar
        # No phantom criterion key synthesised from absence.
        assert "criterion" not in sidecar, sidecar


# ─────────────────────────────────────────────────────────────────────────────
# DL — ontology provenance now carried via the invoke layer (#1693, was
# producer-side loss out of #1648 writer-scope). The writer attaches the
# input ontology as a strictly-additive ``formalism_specific`` sidecar.
# ─────────────────────────────────────────────────────────────────────────────


class TestDlFlattening1648:
    """DL ontology provenance: the invoke now carries it, the writer sidecars it.

    Pre-#1693 ``_invoke_dl`` rebuilt its output with counts only and dropped
    the TBox/ABox lists before the writer boundary — so no writer-side change
    could recover them. #1693 makes ``_invoke_dl`` carry the lists as
    ``input_ontology`` (named provenance — context entries, not reasoner
    output), and ``_write_dl_to_state`` attaches them as a
    ``formalism_specific`` sidecar on the FOL entry. Native projection
    (formulas/consistent/confidence) untouched; the sidecar is absent when
    the invoke produced no ontology, so it never fabricates an empty TBox
    (the anti-#1019 guard the retired version of this test pinned).
    """

    def test_dl_writer_carries_ontology_sidecar_when_invoke_provides_it_1693(
        self,
    ) -> None:
        """Writer attaches ``formalism_specific.tbox/abox_*`` when the invoke
        carried the input ontology (#1693)."""
        state = _new_state()
        output = {
            "consistent": True,
            "message": "Knowledge base is consistent.",
            "tbox_size": 2,
            "abox_size": 2,
            "input_ontology": {
                "tbox": ["synthetic_axiom_1", "synthetic_axiom_2"],
                "abox_concepts": ["synthetic_concept_a"],
                "abox_roles": ["synthetic_role_r"],
            },
            "statistics": {"handler": "DLHandler", "reasoner": "NaiveDlReasoner"},
        }

        _write_dl_to_state(output, state, {})

        entry = state.fol_analysis_results[0]
        assert entry["consistent"] is True, entry
        sidecar = entry["formalism_specific"]
        assert sidecar["tbox"] == ["synthetic_axiom_1", "synthetic_axiom_2"], sidecar
        assert sidecar["abox_concepts"] == ["synthetic_concept_a"], sidecar
        assert sidecar["abox_roles"] == ["synthetic_role_r"], sidecar

    def test_dl_writer_omits_sidecar_when_invoke_produced_no_ontology(self) -> None:
        """Pre-#1693 invoke output (no ``input_ontology``) ⇒ no sidecar, and
        the native projection still carries the verdict. No fabrication."""
        state = _new_state()
        output = {
            "consistent": False,
            "message": "inconsistent",
            "tbox_size": 0,
            "abox_size": 0,
        }

        _write_dl_to_state(output, state, {})

        entry = state.fol_analysis_results[0]
        assert entry["consistent"] is False, entry
        assert "formalism_specific" not in entry, entry


# ─────────────────────────────────────────────────────────────────────────────
# CL — conditionals provenance now carried via the invoke layer (#1693).
# ─────────────────────────────────────────────────────────────────────────────


class TestClFlattening1648:
    """CL conditionals provenance: the invoke now carries them, the writer sidecars them.

    Same #1693 pattern as DL: ``_invoke_cl`` carries the input conditionals as
    ``input_conditionals``, and ``_write_cl_to_state`` attaches them as a
    ``formalism_specific`` sidecar on the PL entry. Absent ⇒ no sidecar (no
    fabrication from the count).
    """

    def test_cl_writer_carries_conditionals_sidecar_when_invoke_provides_it_1693(
        self,
    ) -> None:
        """Writer attaches ``formalism_specific.conditionals`` when the invoke
        carried the input conditionals (#1693)."""
        state = _new_state()
        output = {
            "entailed": True,
            "message": "ok",
            "num_conditionals": 2,
            "input_conditionals": ["synthetic_cond_1 => synthetic_cond_2"],
            "statistics": {"handler": "CLHandler", "reasoner": "SimpleCReasoner"},
        }

        _write_cl_to_state(output, state, {})

        entry = state.propositional_analysis_results[0]
        assert entry["satisfiable"] is True, entry
        sidecar = entry["formalism_specific"]
        assert sidecar["conditionals"] == [
            "synthetic_cond_1 => synthetic_cond_2"
        ], sidecar

    def test_cl_writer_omits_sidecar_when_invoke_produced_no_conditionals(self) -> None:
        """Pre-#1693 invoke output (no ``input_conditionals``) ⇒ no sidecar."""
        state = _new_state()
        output = {
            "entailed": True,
            "message": "ok",
            "num_conditionals": 2,
        }

        _write_cl_to_state(output, state, {})

        entry = state.propositional_analysis_results[0]
        assert "formalism_specific" not in entry, entry


# ─────────────────────────────────────────────────────────────────────────────
# QBF — quantifiers dropped (Section 1.3 #13)
# ─────────────────────────────────────────────────────────────────────────────


class TestQbfFlattening1648:
    """QBF writer carries the alternating quantifier prefix via the sidecar (Wave-2 site 8).

    The handler returns ``output["quantifiers"]`` as
    ``List[{"type": "forall"|"exists", "vars": [...]}]`` at
    ``qbf_handler.py:167-174``, and ``_invoke_qbf`` passes it through
    unchanged (``invoke_callables.py:4536``). The writer at
    ``state_writers.py:_write_qbf_to_state`` keeps the formula + validity
    boolean in the propositional projection (preserved) and attaches the
    dropped quantifier prefix to the strictly additive ``formalism_specific``
    sidecar. The xfail marker from #1672 R767 is removed (the strict-XPASS
    is the signal the Wave-2 fix landed).
    """

    def test_qbf_writer_preserves_quantifiers(self) -> None:
        state = _new_state()
        output = {
            "valid": True,
            "formula": "exists x. forall y. P(x,y)",
            "quantifiers": [
                {"type": "exists", "vars": ["x"]},
                {"type": "forall", "vars": ["y"]},
            ],
        }

        _write_qbf_to_state(output, state, {})

        pl = state.propositional_analysis_results
        assert pl, "QBF writer produced no entry"
        entry = pl[0]
        # Native propositional projection untouched: formula rides in
        # formulas, validity boolean in satisfiable.
        assert entry["formulas"] == ["QBF: exists x. forall y. P(x,y)"], entry
        assert entry["satisfiable"] is True, entry
        # Sidecar carries the alternating quantifier prefix.
        sidecar = entry.get("formalism_specific", {})
        assert sidecar.get("qbf_quantifiers") == output["quantifiers"], sidecar

    def test_qbf_writer_omits_sidecar_when_quantifiers_absent(self) -> None:
        """No quantifiers ⇒ no ``formalism_specific`` key (no phantom sidecar)."""
        state = _new_state()
        output = {
            "valid": False,
            "formula": "P(x)",
            "quantifiers": [],
        }

        _write_qbf_to_state(output, state, {})

        entry = state.propositional_analysis_results[0]
        assert "formalism_specific" not in entry, entry

    def test_qbf_writer_drops_malformed_quantifier_entries(self) -> None:
        """Defensive: malformed quantifier dicts are dropped, well-formed pass."""
        state = _new_state()
        output = {
            "valid": True,
            "formula": "P(x)",
            "quantifiers": [
                {"type": "exists", "vars": ["x", "y"]},  # OK
                {"type": "forall"},  # missing vars
                {"vars": ["z"]},  # missing type
                {"type": 42, "vars": ["w"]},  # non-str type
                {"type": "exists", "vars": "not-a-list"},  # vars not a list
                "not-a-dict",  # not a dict at all
            ],
        }

        _write_qbf_to_state(output, state, {})

        entry = state.propositional_analysis_results[0]
        sidecar = entry.get("formalism_specific", {})
        # Only the first, well-formed entry survives.
        assert sidecar.get("qbf_quantifiers") == [
            {"type": "exists", "vars": ["x", "y"]},
        ], sidecar
