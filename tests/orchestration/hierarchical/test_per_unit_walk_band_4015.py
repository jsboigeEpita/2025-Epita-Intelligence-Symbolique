# -*- coding: utf-8 -*-
"""#4015 — the replay band walks the per-unit fallacy descent on real units.

Measured on ``main`` at ``121ac0012`` (2026-12-14, the band's own selection
replayed locally on the committed cassettes): ONE ``requires_api`` test
reaches the per-argument fallacy pass, and on an input that yields no unit
— the pass answers ``per_argument_skipped_no_args`` and
``_walk_single_fallacy_unit`` is called 0 times. The band replayed no
per-unit request: a change in what a walk is handed — the document's frame
around its unit (#3428, #3741), its stated author (#3747), the writer's
quote tail (#3978, #3741) — could not redden it.

This module sits on the band's argv with no marker of its own and no
deselect: ``tests/orchestration/`` is one of the band's roots, and the
module carries ``requires_api`` and not ``llm_light``, which is the band's
lane.

The pass runs on a real ``UnifiedAnalysisState`` holding TWO units, each
written the way the state writer writes an extracted unit
(``orchestration/state_writers.py``): a producer, the document's quote, the
``[quote: "…"]`` tail and a stated author. A unit's frame is then read from
ITS provenance offset: state-dependent, and different for the two units.

What is asserted is the walk's INPUT — what the pass handed each walk, and
what the requests made about that unit carried — which the recorded
responses cannot move:

* both units are walked, each with its own frame and its own stated author;
* each unit's frame and stated author reach the requests made about it;
* the writer's tail rides no request;
* both walks answered: no run is filed unanswered.

What the responses SAID is not asserted: that is the model's, and the
cassette replays it.

Cassettes: none until the coordinator records them (manual workflow
``record-llm-cassettes.yml``). Until then the band reddens on this test by
design — every per-unit request is an ``LLMCacheMiss``, both walks answer
their error payload, and the pass raises ``FallacyDetectionFailed``.

Privacy: invented filler, no corpus text, opaque ids.
"""

from typing import Any, Dict, List

import pytest

from argumentation_analysis.core.shared_state import UnifiedAnalysisState
from argumentation_analysis.orchestration import invoke_callables

# ``requires_api``: the walk makes real LLM requests (replayed from the
# band's cassettes); not ``llm_light`` — the band's lane.
# ``no_jvm_session``: the walk reads no logic library, and the session's JVM
# guard SKIPS an unmarked test whenever the JVM did not start — a skipped
# walk would leave the band green with one test fewer.
pytestmark = [pytest.mark.requires_api, pytest.mark.no_jvm_session]


#: An invented village meeting. Nothing here is corpus text.
_OPENING = "La fontaine du hameau a été refaite sans emprunt."
_QUOTE_1 = (
    "Puisque tout le hameau le demande, la fontaine doit rester ouverte "
    "toute la nuit."
)
_REPLY = "Le gardien réplique que la nuit appartient au repos de chacun."
_QUOTE_2 = (
    "Il ajoute que ceux qui veulent une fontaine fermée la nuit méprisent "
    "le bien commun."
)
_CLOSING = "La réunion s'est achevée sans vote."
SOURCE_TEXT = " ".join((_OPENING, _QUOTE_1, _REPLY, _QUOTE_2, _CLOSING))

#: What the extraction states for each unit: a restatement of the quote,
#: in words the document does not use — a request carries one of these only
#: when it was made about that unit.
_TEXT_1 = "Tout le hameau veut la fontaine ouverte la nuit, donc elle doit l'être."
_TEXT_2 = "Les partisans d'une fermeture nocturne méprisent le bien commun."

#: The writer's tail, as ``state_writers`` appends it to every extracted unit.
_TAIL_1 = f' [quote: "{_QUOTE_1}"]'
_TAIL_2 = f' [quote: "{_QUOTE_2}"]'

#: The two heads of the per-unit asks' blocks. Present only when a request
#: carries the frame / the stated author.
_FRAME_HEAD = "THE DOCUMENT AROUND THIS UNIT"
_AUTHOR_HEAD = "THE UNIT'S STATED AUTHOR"


def _state() -> UnifiedAnalysisState:
    """Two extracted units, written as the state writer writes them."""
    state = UnifiedAnalysisState(SOURCE_TEXT)
    state.add_argument(
        _TEXT_1 + _TAIL_1,
        producer="llm_extract",
        source_quote=_QUOTE_1,
        move_author="speaker",
    )
    state.add_argument(
        _TEXT_2 + _TAIL_2,
        producer="llm_extract",
        source_quote=_QUOTE_2,
        move_author="reported",
    )
    return state


def _text_of(message: Any) -> str:
    """One request message as text (a plain string, or a list of parts)."""
    content = message.content
    if isinstance(content, str):
        return content
    return "\n".join(str(getattr(part, "text", "") or "") for part in content or ())


class _Observer:
    """What the pass handed each walk, and the text of every request."""

    def __init__(self) -> None:
        self.walks: Dict[str, Dict[str, Any]] = {}
        self.requests: List[str] = []


def _observe(monkeypatch: pytest.MonkeyPatch) -> _Observer:
    """Wrap the walk and the service's one seam; change nothing else."""
    from argumentation_analysis.services.llm_cache import CachedChatCompletion

    seen = _Observer()
    answer = CachedChatCompletion.get_chat_message_contents
    walk = invoke_callables._walk_single_fallacy_unit

    async def _observed_answer(
        self: Any, chat_history: Any, settings: Any = None, **kwargs: Any
    ) -> Any:
        # The seam the cassette key is computed on: what is read here is
        # what the band replays.
        seen.requests.append("\n".join(_text_of(m) for m in chat_history))
        return await answer(self, chat_history, settings=settings, **kwargs)

    async def _observed_walk(
        arg_text: str,
        arg_id: str,
        shared_llm_service: Any,
        taxonomy_path: str,
        document_statements: Any = None,
        document_frame: Any = None,
        stated_author: Any = None,
    ) -> Dict[str, Any]:
        seen.walks[arg_id] = {
            "arg_text": arg_text,
            "document_frame": dict(document_frame or {}),
            "stated_author": stated_author,
        }
        return await walk(
            arg_text,
            arg_id,
            shared_llm_service,
            taxonomy_path,
            document_statements=document_statements,
            document_frame=document_frame,
            stated_author=stated_author,
        )

    monkeypatch.setattr(
        CachedChatCompletion, "get_chat_message_contents", _observed_answer
    )
    monkeypatch.setattr(invoke_callables, "_walk_single_fallacy_unit", _observed_walk)
    return seen


class TestTheBandWalksTheUnits:
    async def test_two_units_are_walked_with_their_own_frame(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Both units are walked; each walk is handed the frame read at ITS
        offset and ITS stated author; both reach the requests; both walks
        answer."""
        # #2324: the descent runs sequentially — a pure function of the
        # recorded responses, so one record session covers the whole walk.
        # The pass builds its plugin inside the walk: the variable is read
        # before the pass runs.
        monkeypatch.setenv("FALLACY_DESCENT_SEQUENTIAL", "1")
        state = _state()
        # The fixture's own control: each unit is placed in the document.
        for arg_id, quote in (("arg_1", _QUOTE_1), ("arg_2", _QUOTE_2)):
            provenance = state.argument_provenance[arg_id]
            assert provenance["offset"] == SOURCE_TEXT.index(quote)
        seen = _observe(monkeypatch)

        output = await invoke_callables._invoke_hierarchical_fallacy_per_argument(
            SOURCE_TEXT, {"_state_object": state}
        )

        # --- both units were walked, each with the frame at its offset ----
        assert sorted(seen.walks) == ["arg_1", "arg_2"]
        frame_1 = seen.walks["arg_1"]["document_frame"]
        frame_2 = seen.walks["arg_2"]["document_frame"]
        assert frame_1["before"] == _OPENING
        assert frame_1["after"].startswith(_REPLY)
        assert frame_1["source_quote"] == _QUOTE_1
        assert frame_2["before"] == " ".join((_OPENING, _QUOTE_1, _REPLY))
        assert frame_2["after"] == _CLOSING
        assert frame_2["source_quote"] == _QUOTE_2
        assert seen.walks["arg_1"]["stated_author"] == "speaker"
        assert seen.walks["arg_2"]["stated_author"] == "reported"

        # --- each unit's frame and author reached its own requests ------
        for text, frame_mark, author in (
            (_TEXT_1, _REPLY, "speaker"),
            (_TEXT_2, _CLOSING, "reported"),
        ):
            about = [r for r in seen.requests if text in r]
            assert about, f"no request was made about {text!r}"
            assert any(_FRAME_HEAD in r and frame_mark in r for r in about), (
                f"{len(about)} request(s) about {text!r}, none carrying the "
                f"document's frame"
            )
            assert any(
                _AUTHOR_HEAD in r and f"move_author='{author}'" in r for r in about
            ), f"no request about {text!r} carries its stated author"

        # --- the writer's tail rides no request --------------------------
        assert not any(
            '[quote: "' in r for r in seen.requests
        ), "a request carries the writer's quote tail"

        # --- both walks answered -----------------------------------------
        assert not output.get("degraded"), output.get("last_error")
        assert output["per_argument_count"] == 2
        assert output["parallel_executed"] is True
        assert "per_argument_skipped" not in output
