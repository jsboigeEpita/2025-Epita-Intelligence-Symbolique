"""#3741 — a bracketed editorial annotation is nobody's move, and a framed
unit is not an argument with nothing behind it.

Two mechanisms were measured on the panel's kept states (counts and labels
only, no corpus text):

* Mechanism 1 — the per-argument walk is NOT context-blind: the frame it
  receives carries ``before`` (the sentence before the unit, verbatim) on
  279 to 286 of ~290 resolved findings per cycle. On the documented row the
  ``before`` line held the premise itself, and the finding still said the
  cited passage gave none. The defect is the SCOPE of that claim, not a
  missing context.
* Mechanism 2 — a unit whose span sits inside a bracketed editorial note
  receives the nearest speaker tag, which belongs to the apparatus: measured
  on cycle 22, where the tag rule fires and returns a translator's label for
  an editor's note.

The fix is evidence again, not a new call:

* the producer names the editorial span it found (``editorial_annotation``)
  and stops handing that unit a speaker tag — the nearest tag is the
  apparatus's, and an attributive finding built on it is false of the
  document;
* the frame's instruction gains two cases, appended ONLY when the part that
  motivates them rides (``before`` for the premise, ``editorial_annotation``
  for the note), so every other prompt stays byte-identical (#3416's rule,
  restated by #3428 and #3557).

Born red on ``main``: the ``document_frame`` argument and ``before`` exist
there, but no part names an editorial span, the bracketed unit still gets a
tag, and the prompt carries neither instruction.

Privacy: invented filler, invented speaker labels, opaque ids, no corpus
text. Deterministic: no JVM, no LLM call (the descent's dependency is
mocked, #1097), no network.
"""

import json
from types import SimpleNamespace
from unittest.mock import MagicMock, create_autospec

import pytest
from semantic_kernel import Kernel
from semantic_kernel.contents import FunctionCallContent

# --- fixtures: a bracketed editorial note between two marked turns -----------

TRANSLATOR = "LE TRADUCTEUR:"
DOC_EDITORIAL = (
    "[Le locuteur joint les mains et se tourne vers les députés.] "
    "LE TRADUCTEUR: Son excellence vient d'évoquer les combats de sa "
    "jeunesse et de ses deux compagnons fidèles. "
    "[Le passage qui suit est une paraphrase du discours original, et "
    "aucune transcription fiable de l'adresse n'existe: les reconstitutions "
    "publiées divergent entre elles sur ce point.] "
    "LE TRADUCTEUR: La suite du propos reprend la même accusation contre "
    "l'adversaire désigné."
)
UNIT_EDITORIAL = "Le passage qui suit est une paraphrase du discours original"

#: An ordinary turn, tag inside the sentence window (the #3557 shape).
DOC_DIALOGUE = (
    "PREMIER ORATEUR: La première phrase de la réplique ouvre le tour et "
    "annonce la couleur du débat. La deuxième phrase développe l'argument "
    "en l'étayant d'un exemple que personne ne conteste. La troisième "
    "phrase conclut la réplique en répétant l'accusation sans preuve. "
    "La quatrième phrase porte l'unité lue par la descente, collée au "
    "reste du tour. "
    "SECOND ORATEUR: La réplique qui répond refuse l'accusation et en "
    "nomme l'auteur par son titre dans la phrase même."
)
UNIT_DIALOGUE = "La quatrième phrase porte l'unité lue par la descente"

#: A unit that OPENS the document: no ``before`` part, so the premise case
#: cannot ride — the conditionality control.
DOC_OPENING = (
    "La phrase qui ouvre le document porte l'unité lue par la descente, "
    "et elle affirme sans étayer. La phrase suivante nuance pourtant ce "
    "qu'elle vient d'avancer. Une dernière phrase referme le propos."
)
UNIT_OPENING = "La phrase qui ouvre le document porte l'unité lue par la descente"

#: A unit that STARTS inside a bracketed note and ENDS outside it. The
#: producer must not name it: "entirely inside" is false of it, and a
#: ``source_quote`` shorter than the unit is exactly how the first draft
#: got that wrong (measured on the panel: a 520-character unit named
#: inside a 354-character note).
DOC_STRADDLE = (
    "PREMIER ORATEUR: Une phrase ouvre le tour et annonce le propos du "
    "jour. [Note de l'éditeur sur la transcription du passage et sur sa "
    "longueur, largement suffisante pour compter.] La suite du propos "
    "continue hors du crochet et développe l'argument annoncé."
)
UNIT_STRADDLE = "suffisante pour compter.] La suite du propos continue hors du crochet"
QUOTE_STRADDLE = "suffisante pour compter."

LEAF_PK = "431"


def _frame_for(doc: str, unit: str):
    """The REAL producer's frame — the witness reads the production code,
    never a copy of its output."""
    from argumentation_analysis.agents.core.reading.first_reading import (
        document_frame_for_unit,
    )

    return document_frame_for_unit(
        SimpleNamespace(raw_text=doc), unit_text=unit, offset=doc.index(unit)
    )


def _taxonomy():
    return [
        {
            "PK": pk,
            "path": path,
            "depth": str(depth),
            "text_fr": text_fr,
            "text_en": text_fr,
            "desc_fr": desc,
            "desc_en": desc,
            "Famille": "test",
            "Sous-Famille": text_fr,
            "nom_vulgarisé": text_fr,
            "example_fr": "",
            "example_en": "",
        }
        for depth, path, pk, text_fr, desc in [
            (1, "4", "4", "Erreur de raisonnement", "root"),
            (2, "4.3", "43", "Autorité", "sub"),
            (3, "4.3.1", LEAF_PK, "Appel à l'autorité", "Invoquer qui parle."),
        ]
    ]


def _plugin():
    from argumentation_analysis.plugins.fallacy_workflow_plugin import (
        FallacyWorkflowPlugin,
    )

    return FallacyWorkflowPlugin(
        master_kernel=create_autospec(Kernel, instance=True),
        llm_service=MagicMock(),
        taxonomy_data=_taxonomy(),
    )


def _slave_kernel_stub():
    class _FakePlugin:
        def __contains__(self, name):
            return True

        def __getitem__(self, name):
            return MagicMock()

    kernel = create_autospec(Kernel, instance=True)
    kernel.plugins = {"Exploration": _FakePlugin()}
    return kernel


def _capture_llm(seen):
    async def _call(chat_history=None, settings=None, kernel=None, **kwargs):
        seen.append("\n".join(m.content or "" for m in chat_history.messages))
        return [
            SimpleNamespace(
                items=[
                    FunctionCallContent(
                        name="conclude_no_fallacy",
                        arguments=json.dumps({"reason": "rien à confirmer"}),
                    )
                ]
            )
        ]

    return _call


async def _leaf_prompt(frame):
    plugin = _plugin()
    seen = []
    plugin.llm_service.get_chat_message_contents = _capture_llm(seen)
    await plugin._explore_single_branch(
        argument_text=UNIT_DIALOGUE,
        start_pk=LEAF_PK,
        slave_kernel=_slave_kernel_stub(),
        slave_settings=MagicMock(),
        document_frame=frame,
    )
    return seen[-1]


# --- the producer: the note is named, the tag is not handed over -------------


class TestAnEditorialSpanIsNamedAndNotAttributed:
    """``document_frame_for_unit`` on a unit inside a bracketed note."""

    def test_the_bracketed_unit_carries_no_speaker_tag(self):
        """Born red on ``main``: the nearest tag is the apparatus's, and the
        producer handed it over as the unit's speaker."""
        frame = _frame_for(DOC_EDITORIAL, UNIT_EDITORIAL)
        assert "speaker" not in frame, (
            "an editor's note was attributed to the nearest speaker tag: "
            "the assertion above is built on the apparatus's voice"
        )
        assert "next_speaker" not in frame

    def test_the_bracketed_unit_says_why(self):
        """The reader must be told what the unit is, not merely left without
        a tag: the part names the span and its length."""
        frame = _frame_for(DOC_EDITORIAL, UNIT_EDITORIAL)
        note = frame.get("editorial_annotation", "")
        assert note, "the editorial span was not named: the absence of a tag is silent"
        assert "bracketed" in note
        assert "not a participant" in note

    def test_the_frame_still_carries_before_and_after(self):
        """The fix removes the tag, not the context: #3428's window stands."""
        frame = _frame_for(DOC_EDITORIAL, UNIT_EDITORIAL)
        assert frame.get("before"), "the before part vanished with the tag"
        assert frame.get("after"), "the after part vanished with the tag"

    def test_an_ordinary_turn_keeps_its_tag(self):
        """No regression on the #3557 shape: a turn's own tag still rides."""
        frame = _frame_for(DOC_DIALOGUE, UNIT_DIALOGUE)
        assert frame.get("speaker") == "PREMIER ORATEUR:"
        assert "editorial_annotation" not in frame

    def test_a_unit_that_overruns_the_note_is_not_named(self):
        """A unit starting inside a bracketed note and ending outside it is
        NOT inside the note. Guards the first draft of this fix, which read
        "inside" on a ``source_quote`` shorter than the unit and named a
        520-character unit inside a 354-character note (panel, c21)."""
        from argumentation_analysis.agents.core.reading.first_reading import (
            document_frame_for_unit,
        )

        frame = document_frame_for_unit(
            SimpleNamespace(raw_text=DOC_STRADDLE),
            unit_text=UNIT_STRADDLE,
            offset=DOC_STRADDLE.index(UNIT_STRADDLE),
            source_quote=QUOTE_STRADDLE,
        )
        assert "editorial_annotation" not in frame, (
            "a unit that ends outside the bracketed note was named as if it "
            "sat entirely inside it: the prompt would then tell the reader "
            "the whole passage is the apparatus's voice"
        )


# --- the descent's prompt: two conditional cases, byte-identical elsewhere ---


class TestThePromptCarriesTheTwoNewCases:

    @pytest.mark.asyncio
    async def test_the_editorial_case_reaches_the_leaf_prompt(self):
        """Born red on ``main``: the clause does not exist, and the frame
        block still prints a speaker line for an editor's note."""
        prompt = await _leaf_prompt(_frame_for(DOC_EDITORIAL, UNIT_EDITORIAL))
        assert "EDITORIAL ANNOTATION" in prompt
        assert "the speaker tag of the turn" not in prompt

    @pytest.mark.asyncio
    async def test_the_premise_case_rides_when_a_before_part_exists(self):
        """Born red on ``main``: the premise clause does not exist, and the
        documented row is exactly this shape — a frame that carries the
        premise while the finding says it carries none."""
        prompt = await _leaf_prompt(_frame_for(DOC_DIALOGUE, UNIT_DIALOGUE))
        assert "PREMISE IN THE FRAME" in prompt

    @pytest.mark.asyncio
    async def test_no_before_part_means_no_premise_case(self):
        """The #3416 convention: a clause rides only on the part that
        motivates it. A unit opening the document has no ``before``, so the
        premise case cannot ride — the prompt is the pre-#3741 one."""
        prompt = await _leaf_prompt(_frame_for(DOC_OPENING, UNIT_OPENING))
        assert "PREMISE IN THE FRAME" not in prompt
        assert "AS-STATED JUDGMENT" in prompt  # the #3428 rule stands


class TestTheInstructionIsAQuestionNotAVeto:
    """Anti-pendulum (#3428's, restated by the issue): the clauses ask for a
    judgment, they do not refuse on the frame's behalf. A model that confirms
    through the editorial frame keeps its confirmation — the plumbing carries
    it, as it carried the #3557 refusal."""

    @pytest.mark.asyncio
    async def test_a_confirmation_stands_through_the_editorial_frame(self):
        plugin = _plugin()

        async def _call(chat_history=None, settings=None, kernel=None, **kwargs):
            return [
                SimpleNamespace(
                    items=[
                        FunctionCallContent(
                            name="confirm_fallacy",
                            arguments=json.dumps(
                                {
                                    "node_pk": LEAF_PK,
                                    "justification": "l'autorite est invoquee dans "
                                    "la note elle-meme, confirmation maintenue",
                                    "confidence": "high",
                                    "matches": True,
                                }
                            ),
                        )
                    ]
                )
            ]

        plugin.llm_service.get_chat_message_contents = _call
        result = await plugin._explore_single_branch(
            argument_text=UNIT_EDITORIAL,
            start_pk=LEAF_PK,
            slave_kernel=_slave_kernel_stub(),
            slave_settings=MagicMock(),
            document_frame=_frame_for(DOC_EDITORIAL, UNIT_EDITORIAL),
        )
        assert result is not None and result.taxonomy_pk == LEAF_PK
