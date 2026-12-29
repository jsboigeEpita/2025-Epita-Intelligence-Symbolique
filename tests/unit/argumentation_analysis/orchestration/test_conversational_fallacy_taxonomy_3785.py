"""Born-red witnesses for #3785 — the conversational lane keeps what the detection carries.

``_run_parent_harness_fallback`` registered every fallacy of the conversational
analysis without ``family``, ``taxonomy_path`` or ``detection_paths``.
``add_fallacy`` stores those three only when they are given, so each record of
that route reached Act II without them, and the reader resolved the family from
the label and the CSV vendored at read time — the dependency #3773 removes for
the pipeline route stayed whole on this one.

The pipeline writer (``_write_hierarchical_fallacy_to_state``) passes what the
detection carries. These witnesses read the canonical ``identified_fallacies``
surface on a real ``UnifiedAnalysisState``. The sentences are synthetic
French; the taxonomy values are those of one real node of the vendored CSV.
"""

from unittest.mock import AsyncMock, patch

import pytest

from argumentation_analysis.core.shared_state import UnifiedAnalysisState
from argumentation_analysis.orchestration.conversational_orchestrator import (
    _run_parent_harness_fallback,
)
from argumentation_analysis.orchestration.state_writers import (
    _write_hierarchical_fallacy_to_state,
)

# Short synthetic text (< 500 chars): the wide-net whole-text pass never
# fires, so only the per-argument invocation needs patching.
_SHORT_TEXT = "Texte synthétique pour le harnais parent, sans phrase de corpus."

# A descent's confirmation, as ``IdentifiedFallacy`` serialises it: the node
# the label names, with its family and its path.
_DESCENT_DETECTION = {
    "fallacy_type": "Argument d’autorité",
    "taxonomy_pk": "71",
    "taxonomy_path": "1.2.1",
    "family": "Insuffisance",
    "explanation": "Aucune source vérifiée n'étaye l'affirmation.",
}

# The same detection, tagged with the path that produced it (#3105).
_TAGGED_DETECTION = dict(
    _DESCENT_DETECTION, detection_paths=["fallacy_per_argument"]
)

# A one-shot reply whose label names no node: the model fills the two
# taxonomy strings with their empty default (#1019 — nothing is invented).
_UNRESOLVED_DETECTION = {
    "fallacy_type": "Argument d’autorité",
    "taxonomy_pk": "",
    "taxonomy_path": "",
    "family": "",
    "explanation": "Aucune source vérifiée n'étaye l'affirmation.",
}

_TAXONOMY_KEYS = ("family", "taxonomy_path", "detection_paths")


def _per_argument(detections):
    """Make the per-argument harness return ``detections``."""
    return patch(
        "argumentation_analysis.orchestration.invoke_callables."
        "_invoke_hierarchical_fallacy_per_argument",
        new_callable=AsyncMock,
        return_value={
            "fallacies": detections,
            "exploration_method": "per_argument_parallel",
        },
    )


def _whole_text(detections):
    """Make the wide-net whole-text pass return ``detections``."""
    return patch(
        "argumentation_analysis.orchestration.invoke_callables."
        "_invoke_hierarchical_fallacy",
        new_callable=AsyncMock,
        return_value={"fallacies": detections, "exploration_method": "wide_net"},
    )


def _no_target():
    """Pin the placement ladder to no target — the witnesses measure what
    the registration passes, not #1633's resolution. #4284: the lane now
    reads the PLACEMENT (target, passage, reason), not the target alone."""
    from argumentation_analysis.core.detection_placement import JustifiedPlacement

    return patch(
        "argumentation_analysis.orchestration.state_writers."
        "resolve_fallacy_placement",
        return_value=JustifiedPlacement(target_arg_id=None),
    )


def _single_entry(state: UnifiedAnalysisState):
    assert len(state.identified_fallacies) == 1
    return next(iter(state.identified_fallacies.values()))


class TestTaxonomyFieldsReachTheState:
    async def test_family_and_taxonomy_path_are_stored(self):
        """Born red on main: neither value is passed to ``add_fallacy``."""
        state = UnifiedAnalysisState(initial_text="x")
        with _per_argument([dict(_DESCENT_DETECTION)]), _no_target():
            result = await _run_parent_harness_fallback(_SHORT_TEXT, state)
        assert result is not None
        entry = _single_entry(state)
        assert entry["family"] == "Insuffisance"
        assert entry["taxonomy_path"] == "1.2.1"

    async def test_detection_paths_are_stored_as_given(self):
        """Born red on main: the provenance tag stayed in the detection."""
        state = UnifiedAnalysisState(initial_text="x")
        with _per_argument([dict(_TAGGED_DETECTION)]), _no_target():
            result = await _run_parent_harness_fallback(_SHORT_TEXT, state)
        assert result is not None
        entry = _single_entry(state)
        assert entry["detection_paths"] == ["fallacy_per_argument"]

    async def test_whole_text_detection_keeps_its_taxonomy_values(self):
        """The whole-text findings join the same registration loop: a
        confirmation of the wide-net pass keeps its family and its path."""
        long_text = (
            "Premier paragraphe synthétique, assez long pour déclencher la "
            "passe globale du harnais parent. "
        ) * 6
        assert len(long_text) > 500
        state = UnifiedAnalysisState(initial_text="x")
        with _per_argument([]), _whole_text([dict(_DESCENT_DETECTION)]), _no_target():
            result = await _run_parent_harness_fallback(long_text, state)
        assert result is not None
        entry = _single_entry(state)
        assert entry["family"] == "Insuffisance"
        assert entry["taxonomy_path"] == "1.2.1"


class TestNothingIsInvented:
    @pytest.mark.parametrize(
        "detection",
        [
            pytest.param(_UNRESOLVED_DETECTION, id="empty-strings"),
            pytest.param(
                {k: v for k, v in _DESCENT_DETECTION.items() if k not in _TAXONOMY_KEYS},
                id="keys-absent",
            ),
        ],
    )
    async def test_an_unresolved_detection_stores_no_taxonomy_key(self, detection):
        """#1019 guard, green before and after the fix: a detection that
        carries no family, no path and no tag stores none of the three — an
        absence is never filled by the writer."""
        state = UnifiedAnalysisState(initial_text="x")
        with _per_argument([dict(detection)]), _no_target():
            result = await _run_parent_harness_fallback(_SHORT_TEXT, state)
        assert result is not None
        entry = _single_entry(state)
        assert entry["type"] == "Argument d’autorité"
        for key in _TAXONOMY_KEYS:
            assert key not in entry


class TestBothLanesAgree:
    async def test_conversational_and_pipeline_writers_store_the_same_fields(self):
        """One detection, two writers: the two lanes store the same family,
        the same path and the same tag on the real state."""
        conversational = UnifiedAnalysisState(initial_text="x")
        with _per_argument([dict(_TAGGED_DETECTION)]), _no_target():
            result = await _run_parent_harness_fallback(_SHORT_TEXT, conversational)
        assert result is not None
        pipeline = UnifiedAnalysisState(initial_text="x")
        _write_hierarchical_fallacy_to_state(
            {"fallacies": [dict(_TAGGED_DETECTION)]}, pipeline, {}
        )
        left = _single_entry(conversational)
        right = _single_entry(pipeline)
        for key in _TAXONOMY_KEYS:
            assert key in left, f"the conversational writer dropped {key!r}"
            assert left[key] == right[key]
