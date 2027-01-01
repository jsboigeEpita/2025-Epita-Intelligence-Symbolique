"""#3747 — the per-unit walk is told the unit's stated author, may disagree,
and the disagreement is said on the record and counted.

The extraction pass states, on every unit it extracts, whose move the unit is
(``argument_provenance[unit]["move_author"]``, #3754). The per-unit fallacy
walk — the producer that writes most of the fallacy records — was never told
it: the walk's attribution ask read the unit and the frame, and the two
readings diverged with nothing naming it. Measured on cycle 25 (the guard
read on the issue, 21 records by eye): the extractor is right on 20, and on
those 20 the walk stored another author — 14 with no third party named.

The lever, in the shape posted on the issue before the code:

1. **The ask.** ``run_guided_analysis`` takes ``stated_author``; the three
   per-unit asks (leaf confirmation, navigation, one-shot) carry one block
   and one instruction. Unset ⇒ every prompt byte-identical.
2. **The right to disagree.** Nothing forces the stored author: the
   extractor is a reading too (anti-pendule).
3. **Said in a field.** A fallacy record gains ``author_disagreement``:
   ``{"unit_stated": …, "answered": …}`` — derived by the gate from the
   walk's STATED answer and the unit's stated author, never model-written.
4. **Counted on the record.** The coverage entry gains
   ``author_disagreements``, by unit and pass, on the ``unmatched_citations``
   pattern (#3956): one function decides both the field and the count.
5. **Callers.** The three per-unit callers hand the unit's provenance author
   through one wrapper.
6. **Probe.** The paired probe hands the stated author in the arm whose
   production wrapper provides one (witnessed in the probe's own test file).

Born red on ``main`` ``7278b048a``: every « carries / hands / writes /
counts » witness below fails there, each at its own call. The byte-identity
companions are controls: green before and after.

Privacy: invented filler, opaque ids, no corpus text. Deterministic: no JVM,
no LLM, no network.
"""

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, create_autospec

import pytest
from semantic_kernel import Kernel
from semantic_kernel.contents import FunctionCallContent

from argumentation_analysis.core import fallacy_attribution as fa
from argumentation_analysis.core.shared_state import UnifiedAnalysisState
from argumentation_analysis.orchestration import walk_outcomes as wo


@pytest.fixture(autouse=True)
def _dummy_service_key(monkeypatch):
    """The callers build a service before the walk or plugin is stubbed."""
    monkeypatch.setenv("OPENAI_API_KEY", "sk-dummy-not-a-key")


SOURCE_TEXT = (
    "Le premier passage du témoin soutient une position vérifiable, avec "
    "assez de mots pour que la passe par argument le retienne. "
    "Le second passage du témoin soutient une position comparable, lui "
    "aussi assez long pour être retenu par la passe."
)
UNIT_1 = "Première unité synthétique portant un propos analysable."
UNIT_2 = "Seconde unité synthétique portant un propos analysable."

# --- the prompts' fixtures: one branch, one leaf ----------------------------

#: the unit the three asks read (invented filler)
UNIT = "le rapporteur concède lui-même que son chiffre vaut pour une seule année"
LEAF_PK = "411"
ROOT_WITH_CHILDREN_PK = "41"

#: the block's header and the instruction's opening — the two strings whose
#: presence says the ask carries the stated author.
STATED_HEADER = "THE UNIT'S STATED AUTHOR"
STATED_INSTRUCTION_HEAD = "STATED AUTHOR —"


def _taxonomy():
    """One root, one branch, one leaf — enough for a leaf and a navigation."""
    rows = [
        (1, "4", "4", "Erreur de raisonnement", "Une racine."),
        (2, "4.1", ROOT_WITH_CHILDREN_PK, "Association", "Une branche."),
        (3, "4.1.1", LEAF_PK, "Amalgame par association", "Une association suggérée."),
    ]
    data = []
    for depth, path, pk, text_fr, desc in rows:
        data.append(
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
        )
    return data


def _plugin(llm=None):
    from argumentation_analysis.plugins.fallacy_workflow_plugin import (
        FallacyWorkflowPlugin,
    )

    plugin = FallacyWorkflowPlugin(
        master_kernel=create_autospec(Kernel, instance=True),
        llm_service=llm if llm is not None else MagicMock(),
        taxonomy_data=_taxonomy(),
    )
    # One branch after the other: the witness reads prompts deterministically.
    plugin.descent_sequential = True
    return plugin


def _slave_kernel_stub():
    class _FakePlugin:
        def __contains__(self, name):
            return True

        def __getitem__(self, name):
            return MagicMock()

    kernel = create_autospec(Kernel, instance=True)
    kernel.plugins = {"Exploration": _FakePlugin()}
    return kernel


def _msg_with_items(*items):
    return [SimpleNamespace(items=list(items))]


def _confirm_call(node_pk):
    return FunctionCallContent(
        name="confirm_fallacy",
        arguments=json.dumps(
            {
                "node_pk": node_pk,
                "justification": "raison synthétique",
                "confidence": "high",
                "matches": True,
            }
        ),
    )


def _conclude_call():
    return FunctionCallContent(
        name="conclude_no_fallacy",
        arguments=json.dumps({"reason": "pas ce procédé"}),
    )


async def _leaf_prompt(frame):
    """The leaf confirmation's prompt, for the frame given."""
    plugin = _plugin()
    seen = []

    async def _call(chat_history=None, settings=None, kernel=None, **kwargs):
        seen.append(chat_history.messages[-1].content or "")
        return _msg_with_items(_confirm_call(LEAF_PK))

    plugin.llm_service.get_chat_message_contents = _call
    await plugin._explore_single_branch(
        argument_text=UNIT,
        start_pk=LEAF_PK,
        slave_kernel=_slave_kernel_stub(),
        slave_settings=MagicMock(),
        document_frame=frame,
    )
    return seen[0]


async def _navigation_prompt(frame):
    """The navigation prompt (a node WITH children), for the frame given."""
    plugin = _plugin()
    seen = []

    async def _call(chat_history=None, settings=None, kernel=None, **kwargs):
        seen.append(chat_history.messages[-1].content or "")
        return _msg_with_items(_conclude_call())

    plugin.llm_service.get_chat_message_contents = _call
    await plugin._explore_single_branch(
        argument_text=UNIT,
        start_pk=ROOT_WITH_CHILDREN_PK,
        slave_kernel=_slave_kernel_stub(),
        slave_settings=MagicMock(),
        document_frame=frame,
    )
    return seen[0]


async def _one_shot_prompt(frame):
    """The one-shot's prompt, for the frame given."""
    plugin = _plugin()
    seen = []

    async def _call_content(chat_history=None, settings=None, kernel=None, **kwargs):
        seen.append(chat_history.messages[-1].content or "")
        return json.dumps({"fallacy_name": ""}, ensure_ascii=False)

    plugin.llm_service.get_chat_message_content = _call_content
    await plugin._run_one_shot(UNIT, [], document_frame=frame)
    return seen[0]


_ASKS = (
    ("the leaf confirmation", _leaf_prompt),
    ("the navigation", _navigation_prompt),
    ("the one-shot", _one_shot_prompt),
)


def _assert_carries(prompt, author):
    assert STATED_HEADER in prompt, "the ask does not carry the stated author's block"
    assert f"move_author='{author}'" in prompt
    assert prompt.count(STATED_INSTRUCTION_HEAD) == 1


# --- 1. the ask: the three per-unit asks carry the stated author ------------


class TestTheThreeAsksCarryTheStatedAuthor:
    @pytest.mark.parametrize("ask", [_leaf_prompt, _navigation_prompt])
    async def test_descent_requests_short_french_justification(self, ask):
        prompt = await ask(None)
        assert "Rédige justification en français, en deux phrases au plus" in prompt
        assert "conserve les noms de la taxonomie" in prompt

    @pytest.mark.parametrize("ask", [_leaf_prompt, _navigation_prompt])
    async def test_descent_asks_a_reason_for_a_reader_who_sees_no_taxonomy(self, ask):
        """#4284 — the reason is printed in the report: it speaks of the passage."""
        prompt = await ask(None)
        assert prompt.count("Rédige justification") == 1
        assert "pour un lecteur qui n'a que le texte sous les yeux" in prompt
        assert "sans un mot des nœuds que tu écartes" in prompt

    async def test_one_shot_requests_short_french_explanation(self):
        prompt = await _one_shot_prompt(None)
        assert "Rédige explanation en français, en deux phrases au plus" in prompt
        assert "conserve les noms de la taxonomie" in prompt

    @pytest.mark.parametrize("ask_index", range(len(_ASKS)))
    async def test_each_ask_carries_the_block_and_the_instruction(self, ask_index):
        name, ask = _ASKS[ask_index]
        prompt = await ask({"stated_author": "speaker"})
        _assert_carries(prompt, "speaker")

    async def test_the_instruction_says_it_is_one_reading_not_a_ruling(self):
        """Anti-pendule, pinned: the block hands a reading; the walk keeps
        the right to answer another author, and the instruction says so."""
        prompt = await _leaf_prompt({"stated_author": "speaker"})
        assert "not a ruling" in prompt
        assert "disagreement" in prompt

    async def test_a_stated_author_rides_with_the_frame(self):
        prompt = await _leaf_prompt(
            {"before": "Une phrase d'ouverture banale.", "stated_author": "reported"}
        )
        assert "THE DOCUMENT AROUND THIS UNIT" in prompt
        assert "AS-STATED JUDGMENT" in prompt
        _assert_carries(prompt, "reported")

    @pytest.mark.parametrize("ask_index", range(len(_ASKS)))
    async def test_a_stated_author_alone_brings_no_frame_instruction(self, ask_index):
        """The as-stated instruction is the FRAME's: a unit stated without a
        window is not asked to judge a window it was not shown."""
        _name, ask = _ASKS[ask_index]
        prompt = await ask({"stated_author": "speaker"})
        assert "THE DOCUMENT AROUND THIS UNIT" not in prompt
        assert "AS-STATED JUDGMENT" not in prompt
        assert STATED_HEADER in prompt

    @pytest.mark.parametrize("ask_index", range(len(_ASKS)))
    async def test_without_a_stated_author_the_prompt_is_byte_identical(
        self, ask_index
    ):
        """The control, green before and after: None, an empty record and a
        value outside the vocabulary give the same prompt, and none of them
        carries the block or the instruction."""
        _name, ask = _ASKS[ask_index]
        plain = await ask(None)
        assert plain == await ask({})
        assert plain == await ask({"stated_author": "the-editor"})
        assert plain == await ask({"stated_author": "   "})
        assert STATED_HEADER not in plain
        assert STATED_INSTRUCTION_HEAD not in plain


class _FunnelLLM:
    """A fake model recording every prompt, on both surfaces the funnel uses:
    ``get_chat_message_content`` (the wide net, the one-shot) and
    ``get_chat_message_contents`` (the descent). The descent replies with no
    function call — the witness reads the prompt, not taxonomy plumbing."""

    service_id = "stated-author-fake-llm"

    def __init__(self, single_reply="[]"):
        self.single_reply = single_reply
        self.single_prompts = []
        self.descent_prompts = []

    async def get_chat_message_content(self, chat_history, settings=None, kernel=None):
        self.single_prompts.append(chat_history.messages[-1].content)
        return self.single_reply

    async def get_chat_message_contents(self, chat_history, settings=None, kernel=None):
        self.descent_prompts.append(chat_history.messages[-1].content)
        return []


_WIDE_NET_REPLY = json.dumps(
    [
        {
            "fallacy_name": "Amalgame par association",
            "root_category": "Erreur de raisonnement",
            "confidence": 0.9,
        }
    ]
)
_ONE_SHOT_REPLY = json.dumps({"fallacy_name": ""}, ensure_ascii=False)


class TestThePublicDoorTakesTheStatedAuthor:
    """``run_guided_analysis(stated_author=…)`` — the one door the callers
    reach the plugin by."""

    async def test_the_descent_prompt_carries_it(self):
        llm = _FunnelLLM(_WIDE_NET_REPLY)
        await _plugin(llm).run_guided_analysis(UNIT, stated_author="speaker")
        assert (
            llm.descent_prompts
        ), "the wide net produced no candidate: the witness cannot speak"
        for prompt in llm.descent_prompts:
            _assert_carries(prompt, "speaker")

    async def test_the_one_shot_prompt_carries_it(self):
        llm = _FunnelLLM(_ONE_SHOT_REPLY)
        await _plugin(llm).run_guided_analysis(
            UNIT, use_one_shot=True, stated_author="speaker"
        )
        (prompt,) = llm.single_prompts
        _assert_carries(prompt, "speaker")

    @pytest.mark.parametrize("use_one_shot", [False, True])
    async def test_unset_or_outside_the_vocabulary_is_byte_identical(
        self, use_one_shot
    ):
        """The document pass never states an author: its prompts must not
        move (a recorded replay key rides on them)."""
        reply = _ONE_SHOT_REPLY if use_one_shot else _WIDE_NET_REPLY
        llm = _FunnelLLM(reply)
        await _plugin(llm).run_guided_analysis(UNIT, use_one_shot=use_one_shot)
        reference = (llm.single_prompts, llm.descent_prompts)
        assert any(reference), "the funnel issued no prompt"
        for given in (None, "the-editor", "   ", 5):
            other = _FunnelLLM(reply)
            await _plugin(other).run_guided_analysis(
                UNIT, use_one_shot=use_one_shot, stated_author=given
            )
            assert (other.single_prompts, other.descent_prompts) == reference


# --- the walk: it hands the author to the plugin and says it on its answer --


def _ic():
    import argumentation_analysis.orchestration.invoke_callables as ic

    return ic


def _sw():
    import argumentation_analysis.orchestration.state_writers as sw

    return sw


def _taxonomy_path():
    return str(
        Path(__file__).resolve().parents[4]
        / "argumentation_analysis"
        / "data"
        / "argumentum_fallacies_taxonomy.csv"
    )


def _guided_double(monkeypatch, calls, retry_after_timeout=False):
    """Replace the plugin's door: record its keyword arguments, answer JSON."""
    from argumentation_analysis.plugins.fallacy_workflow_plugin import (
        FallacyWorkflowPlugin,
    )

    async def _guided(self, argument_text, **kwargs):
        calls.append(dict(kwargs))
        if retry_after_timeout and not kwargs.get("use_one_shot"):
            raise asyncio.TimeoutError
        return json.dumps({"fallacies": []})

    monkeypatch.setattr(FallacyWorkflowPlugin, "run_guided_analysis", _guided)


class TestTheWalkHandsTheAuthorAndStampsItsAnswer:
    async def test_the_guided_call_receives_it_and_the_answer_says_it(
        self, monkeypatch
    ):
        calls: list = []
        _guided_double(monkeypatch, calls)
        result = await _ic()._walk_single_fallacy_unit(
            UNIT, "arg_1", MagicMock(), _taxonomy_path(), stated_author="speaker"
        )
        assert [call.get("stated_author") for call in calls] == ["speaker"]
        assert result["stated_move_author"] == "speaker"

    async def test_the_one_shot_retry_after_a_timeout_receives_it_too(
        self, monkeypatch
    ):
        calls: list = []
        _guided_double(monkeypatch, calls, retry_after_timeout=True)
        result = await _ic()._walk_single_fallacy_unit(
            UNIT, "arg_1", MagicMock(), _taxonomy_path(), stated_author="speaker"
        )
        # The guided call asks it first (its ``use_one_shot`` unset), the
        # fallback asks it through the one-shot path.
        assert [bool(call.get("use_one_shot")) for call in calls] == [False, True]
        assert [call.get("stated_author") for call in calls] == ["speaker", "speaker"]
        assert result["stated_move_author"] == "speaker"

    async def test_a_walk_that_was_told_nothing_says_nothing(self, monkeypatch):
        calls: list = []
        _guided_double(monkeypatch, calls)
        result = await _ic()._walk_single_fallacy_unit(
            UNIT, "arg_1", MagicMock(), _taxonomy_path()
        )
        assert calls[0].get("stated_author") is None
        assert "stated_move_author" not in result


# --- 5. the wrapper: the unit's provenance author, or nothing ---------------


def _state_with_provenance(entry):
    return SimpleNamespace(argument_provenance={"arg_1": entry})


class TestTheWrapperReadsProvenance:
    def test_the_unit_provenance_author_is_handed(self):
        wrapper = _ic()._stated_author_for_unit
        state = _state_with_provenance(
            {"producer": "llm_extract", "offset": 3, "move_author": "speaker"}
        )
        assert wrapper(state, "arg_1") == "speaker"

    def test_nothing_stated_is_nothing(self):
        """No state, no entry, no author, a value outside the vocabulary:
        the walk is not told — never a default (#1019)."""
        wrapper = _ic()._stated_author_for_unit
        assert wrapper(None, "arg_1") is None
        assert wrapper(SimpleNamespace(), "arg_1") is None
        assert wrapper(SimpleNamespace(argument_provenance={}), "arg_1") is None
        assert wrapper(_state_with_provenance({"offset": 3}), "arg_1") is None
        for silent in ("", "  ", "the-editor", 5, None):
            assert (
                wrapper(_state_with_provenance({"move_author": silent}), "arg_1")
                is None
            )


# --- 4. the record: counted by unit and pass --------------------------------


def _answer(stated=None, *answered):
    """A walk's answer: it states the author it was told, and each of its
    findings states the author it answered."""
    answer = {
        "fallacies": [
            {"type": "synthetic", "move_author": author} for author in answered
        ],
        "extraction_method": "one_shot",
    }
    if stated is not None:
        answer["stated_move_author"] = stated
    return answer


def _entry(state):
    return state.analysis_coverage["fallacy_per_argument"]


def _walk_double(told, answer_for):
    """A walker double with the walk's real signature: it records the author
    each call was told and stamps it on its answer, as the walk does."""

    async def _walk(
        arg_text,
        arg_id,
        llm_service,
        taxonomy_path,
        document_statements=None,
        document_frame=None,
        stated_author=None,
    ):
        told[arg_id] = stated_author
        answer = dict(answer_for[arg_id])
        if stated_author is not None:
            answer["stated_move_author"] = stated_author
        return dict(answer, source_arg_id=arg_id)

    return _walk


def _finding(unit, author):
    return {
        "type": "appel_a_la_peur" if unit == "arg_1" else "pente_glissante",
        "explanation": "justification synthétique du témoin",
        "target_argument": unit,
        "confidence": 0.9,
        "move_author": author,
    }


class TestTheDisagreementIsCounted:
    def test_a_finding_answering_another_author_is_one_disagreement(self):
        record = wo.WalkRecord()
        record.fold("arg_1", wo.PASS_PER_ARGUMENT, _answer("speaker", "reported"))
        assert record.author_disagreements() == {"arg_1": {"per_argument": 1}}

    def test_every_disagreeing_finding_of_one_walk_counts(self):
        record = wo.WalkRecord()
        record.fold(
            "arg_1",
            wo.PASS_PER_ARGUMENT,
            _answer("speaker", "reported", "speaker", "character"),
        )
        assert record.author_disagreements() == {"arg_1": {"per_argument": 2}}

    def test_silence_agreement_and_an_unknown_value_count_nothing(self):
        """Silence is not a disagreement — the walk's or the unit's; the
        same author is an agreement; a value outside the vocabulary is an
        absence, never a measurement."""
        for answer in (
            _answer("speaker"),  # no finding
            _answer("speaker", None),  # the walk's finding states no author
            _answer("speaker", "speaker"),  # the same reading
            _answer("speaker", "the-editor"),  # outside the vocabulary
            _answer(None, "reported"),  # the walk was told nothing
            _answer("", "reported"),
        ):
            record = wo.WalkRecord()
            record.fold("arg_1", wo.PASS_PER_ARGUMENT, answer)
            assert record.author_disagreements() == {}

    def test_the_counts_add_by_unit_and_by_pass(self):
        record = wo.WalkRecord()
        record.fold("arg_1", wo.PASS_PER_ARGUMENT, _answer("speaker", "reported"))
        record.fold("arg_1", wo.PASS_WINNER_READING, _answer("speaker", "character"))
        record.fold("arg_2", wo.PASS_PER_ARGUMENT, _answer("reported", "speaker"))
        assert record.author_disagreements() == {
            "arg_1": {"per_argument": 1, "winner_reading": 1},
            "arg_2": {"per_argument": 1},
        }

    def test_the_field_rides_the_record_and_is_read_back(self):
        record = wo.WalkRecord()
        record.fold("arg_1", wo.PASS_PER_ARGUMENT, _answer("speaker", "reported"))
        fields = record.fields()
        assert fields["author_disagreements"] == {"arg_1": {"per_argument": 1}}
        assert wo.WalkRecord.from_mapping(fields).author_disagreements() == {
            "arg_1": {"per_argument": 1}
        }

    def test_a_malformed_count_is_skipped_not_repaired(self):
        held = {
            "author_disagreements": {
                "arg_1": {"per_argument": 2, "winner_reading": 0},
                "arg_2": {"per_argument": -1},
                "arg_3": {"per_argument": True},
                "arg_4": {"per_argument": "3"},
                "arg_5": "beaucoup",
                7: {"per_argument": 4},
            }
        }
        assert wo.WalkRecord.from_mapping(held).author_disagreements() == {
            "arg_1": {"per_argument": 2}
        }

    def test_a_pass_that_runs_again_replaces_its_own_measure(self):
        record = wo.WalkRecord()
        record.fold("arg_1", wo.PASS_PER_ARGUMENT, _answer("speaker", "reported"))
        record.fold("arg_1", wo.PASS_WINNER_READING, _answer("speaker", "reported"))
        kept = record.without_pass(wo.PASS_PER_ARGUMENT)
        assert kept.author_disagreements() == {"arg_1": {"winner_reading": 1}}

    def test_merge_adds_the_other_records_disagreements(self):
        mine = wo.WalkRecord()
        mine.fold("arg_1", wo.PASS_PER_ARGUMENT, _answer("speaker", "reported"))
        other = wo.WalkRecord()
        other.fold("arg_1", wo.PASS_WINNER_READING, _answer("speaker", "character"))
        other.fold("arg_2", wo.PASS_WINNER_READING, _answer("speaker", "reported"))
        mine.merge(other)
        assert mine.author_disagreements() == {
            "arg_1": {"per_argument": 1, "winner_reading": 1},
            "arg_2": {"winner_reading": 1},
        }

    def test_a_disagreement_alone_makes_a_record_and_writes_only_its_key(self):
        """A walk can disagree and name no branch outcome (the direct
        one-shot does): the disagreement must not die on an empty record."""
        record = wo.WalkRecord()
        record.fold("arg_1", wo.PASS_PER_ARGUMENT, _answer("speaker", "reported"))
        assert bool(record) is True
        assert list(record.fields()) == ["author_disagreements"]

    def test_a_record_with_no_disagreement_writes_no_key(self):
        record = wo.WalkRecord()
        record.fold("arg_1", wo.PASS_PER_ARGUMENT, _answer("speaker", "speaker"))
        record.fold("arg_2", wo.PASS_PER_ARGUMENT, {"fallacies": []})
        assert "author_disagreements" not in record.fields()

    def test_the_census_counts_them(self):
        state = SimpleNamespace(
            analysis_coverage={
                "fallacy_per_argument": {
                    "author_disagreements": {"arg_1": {"per_argument": 1}}
                }
            }
        )
        assert wo.walk_outcome_census(state)["author_disagreements"] == {
            "arg_1": {"per_argument": 1}
        }
        bare = SimpleNamespace(analysis_coverage={"fallacy_per_argument": {}})
        assert wo.walk_outcome_census(bare)["author_disagreements"] == {}


# --- 3. the field: the door says the disagreement on the record -------------

_PLAIN_UNIT = "le rapporteur concède que son chiffre vaut pour une année"
_PLAIN = "L'orateur s'avance vers la tribune.\n\n" "ORATEUR : " + _PLAIN_UNIT + ".\n"
_NOTE_UNIT = "ce passage reprend une objection déjà soulevée"
_NOTE = (
    "ORATEUR : première réplique.\n\n"
    "[Le traducteur signale que " + _NOTE_UNIT + " dans la première édition.]\n"
)


def _door_state(raw=_PLAIN, unit=_PLAIN_UNIT, move_author="speaker"):
    state = UnifiedAnalysisState(raw)
    arg_id = state.add_argument(
        unit, producer="llm_extract", offset=raw.find(unit), move_author=move_author
    )
    return state, arg_id


def _add(state, arg_id, **author):
    return state.add_fallacy(
        "Appel à la personne",
        "Une justification synthétique du geste.",
        target_arg_id=arg_id,
        **author,
    )


class TestTheDoorSaysTheDisagreementOnTheRecord:
    def test_a_record_answering_another_author_says_it(self):
        state, arg_id = _door_state()
        fallacy_id = _add(
            state, arg_id, move_author="reported", move_author_label="le tiers"
        )
        record = state.identified_fallacies[fallacy_id]
        assert record["move_author"] == "reported"
        assert record["author_disagreement"] == {
            "unit_stated": "speaker",
            "answered": "reported",
        }

    def test_the_field_is_derived_never_taken_from_the_caller(self):
        """The control: no parameter of the door writes it. A caller handing
        a dict under that name is refused as any unknown keyword."""
        state, arg_id = _door_state()
        with pytest.raises(TypeError):
            _add(
                state,
                arg_id,
                move_author="speaker",
                author_disagreement={"unit_stated": "speaker", "answered": "reported"},
            )

    @pytest.mark.parametrize(
        "unit_author, answered",
        [
            ("speaker", "speaker"),  # agreement
            ("speaker", None),  # the walk states no author
            (None, "reported"),  # the unit states no author
            ("speaker", "the-editor"),  # outside the vocabulary
        ],
    )
    def test_agreement_silence_and_an_unknown_value_write_no_field(
        self, unit_author, answered
    ):
        state, arg_id = _door_state(move_author=unit_author)
        record = state.identified_fallacies[_add(state, arg_id, move_author=answered)]
        assert "author_disagreement" not in record, (unit_author, answered)

    def test_the_3919_corner_names_the_walks_answer_not_the_stored_author(self):
        """Off a note, a stated ``editorial`` gives way to the unit's author
        (#3919): the stored author then AGREES with the unit while the walk
        disagreed. The field says what the walk answered."""
        state, arg_id = _door_state()
        fallacy_id = _add(state, arg_id, move_author="editorial")
        record = state.identified_fallacies[fallacy_id]
        assert record["move_author"] == "speaker"
        assert record["move_author_refusal"] == "editorial_refused_provenance_kept"
        assert record["author_disagreement"] == {
            "unit_stated": "speaker",
            "answered": "editorial",
        }

    def test_on_a_note_a_silent_walk_is_still_no_disagreement(self):
        """On a note the door stores ``editorial`` where the extraction said
        ``speaker`` (#3741) — that is the FRAME's doing, not the walk's: the
        walk said nothing, and the field stays absent (green before and
        after: silence was never a disagreement)."""
        state, arg_id = _door_state(_NOTE, _NOTE_UNIT)
        fallacy_id = _add(state, arg_id)
        record = state.identified_fallacies[fallacy_id]
        assert record["move_author"] == "editorial"
        assert "author_disagreement" not in record

    def test_on_a_note_a_stated_third_party_is_a_disagreement(self):
        state, arg_id = _door_state(_NOTE, _NOTE_UNIT)
        fallacy_id = _add(
            state, arg_id, move_author="reported", move_author_label="le tiers"
        )
        record = state.identified_fallacies[fallacy_id]
        assert record["move_author"] == "reported"
        assert record["author_disagreement"] == {
            "unit_stated": "speaker",
            "answered": "reported",
        }

    def test_the_state_round_trips_the_field(self):
        state, arg_id = _door_state()
        _add(state, arg_id, move_author="reported")
        _add(state, arg_id, move_author="speaker")
        back = json.loads(state.to_json(indent=None))
        fields = [
            record.get("author_disagreement")
            for record in back["identified_fallacies"].values()
        ]
        assert fields.count({"unit_stated": "speaker", "answered": "reported"}) == 1
        assert fields.count(None) == 1


# --- the one function: the field and the count read the same rule -----------


class TestTheOneFunction:
    def test_two_stated_authors_that_differ_are_a_disagreement(self):
        assert fa.move_author_disagreement("reported", "speaker") == (
            "speaker",
            "reported",
        )
        assert fa.move_author_disagreement(" speaker ", "reported") == (
            "reported",
            "speaker",
        )

    def test_the_same_author_is_none(self):
        for author in fa.MOVE_AUTHORS:
            assert fa.move_author_disagreement(author, author) is None

    def test_silence_and_an_unknown_value_are_none_on_either_side(self):
        for silent in (
            None,
            "",
            "  ",
            "the-editor",
            "Reported",
            5,
            {"a": 1},
            ["reported"],
        ):
            assert fa.move_author_disagreement(silent, "speaker") is None
            assert fa.move_author_disagreement("speaker", silent) is None

    def test_the_record_reader_reads_the_field_and_nothing_else(self):
        field = {
            "author_disagreement": {"unit_stated": "speaker", "answered": "reported"}
        }
        assert fa.move_author_disagreement_of(field) == ("speaker", "reported")
        assert fa.move_author_disagreement_of({"move_author": "reported"}) is None
        assert fa.move_author_disagreement_of({}) is None
        assert fa.move_author_disagreement_of(None) is None
        for malformed in (
            "reported",
            ["speaker", "reported"],
            {"unit_stated": "speaker", "answered": "speaker"},
            {"unit_stated": "the-editor", "answered": "reported"},
            {"unit_stated": "speaker"},
        ):
            assert (
                fa.move_author_disagreement_of({"author_disagreement": malformed})
                is None
            )

    def test_the_vocabulary_gate_reads_the_closed_vocabulary_only(self):
        for author in fa.MOVE_AUTHORS:
            assert fa.normalize_move_author(f" {author} ") == author
        for other in (None, "", "  ", "the-editor", "Speaker", 5):
            assert fa.normalize_move_author(other) == ""


# --- 5. the callers: each hands its unit's author ---------------------------


def _two_unit_state(move_authors=("speaker", "speaker")):
    """Two offset-carrying units; each one's extraction states an author."""
    state = UnifiedAnalysisState(SOURCE_TEXT)
    for index, (unit, author) in enumerate(zip((UNIT_1, UNIT_2), move_authors)):
        state.add_argument(
            unit,
            producer="llm_extract",
            offset=300 * index,
            move_author=author,
        )
    return state


def _vote(state, winner):
    state.governance_decisions.append(
        {"method": "social_choice", "winner": winner, "winners": []}
    )


def _arg_1_in_the_sample(state):
    state.record_analysis_coverage(
        "fallacy_per_argument",
        1,
        2,
        3,
        3,
        span=(0.05, 0.5),
        largest_uncovered_stretch=0.5,
        unit_ids=["arg_1"],
    )


class TestTheCallersHandEachUnitItsAuthor:
    async def test_the_per_argument_pass_hands_each_walked_unit_its_own(
        self, monkeypatch
    ):
        """End to end through the REAL walk: the wrapper reads the unit's
        author, the walk hands it to the plugin and stamps its answer, the
        pass folds the disagreement, the gate writes the field."""
        from argumentation_analysis.plugins.fallacy_workflow_plugin import (
            FallacyWorkflowPlugin,
        )

        state = _two_unit_state(("speaker", "reported"))
        units = {text: unit for unit, text in state.identified_arguments.items()}
        told = {}

        async def _guided(self, argument_text, **kwargs):
            unit = units[argument_text]
            told[unit] = kwargs.get("stated_author")
            return json.dumps(
                {
                    "fallacies": [_finding(unit, "reported")],
                    "extraction_method": "guided",
                }
            )

        monkeypatch.setattr(FallacyWorkflowPlugin, "run_guided_analysis", _guided)

        output = await _ic()._invoke_hierarchical_fallacy_per_argument(
            SOURCE_TEXT, {"_state_object": state}
        )
        assert told == {"arg_1": "speaker", "arg_2": "reported"}
        # arg_1's walk answered another author than its unit states: one;
        # arg_2's answered the author its unit states: none. The walks named
        # no branch outcome: the disagreement is the whole record.
        assert _entry(state)["author_disagreements"] == {"arg_1": {"per_argument": 1}}
        assert "branch_outcomes" not in _entry(state)

        _sw()._write_hierarchical_fallacy_to_state(
            {"fallacies": output.get("fallacies", [])}, state, {}
        )
        by_unit = {
            record["target_argument_id"]: record
            for record in state.identified_fallacies.values()
        }
        assert set(by_unit) == {"arg_1", "arg_2"}
        assert by_unit["arg_1"]["author_disagreement"] == {
            "unit_stated": "speaker",
            "answered": "reported",
        }
        assert "author_disagreement" not in by_unit["arg_2"]
        assert wo.walk_outcome_census(state)["author_disagreements"] == {
            "arg_1": {"per_argument": 1}
        }

    async def test_the_winner_reading_hands_the_winner_its_own(self, monkeypatch):
        state = _two_unit_state()
        _arg_1_in_the_sample(state)
        _vote(state, "arg_2")
        told = {}
        monkeypatch.setattr(
            _ic(),
            "_walk_single_fallacy_unit",
            _walk_double(
                told, {"arg_2": {"fallacies": [_finding("arg_2", "reported")]}}
            ),
        )

        output = await _ic()._invoke_fallacy_winner_reading(
            SOURCE_TEXT, {"_state_object": state}
        )
        assert told == {"arg_2": "speaker"}
        assert output["author_disagreements"] == {"arg_2": {"winner_reading": 1}}
        # A disagreement alone: no empty branch count rides along.
        assert "branch_outcomes" not in output

        _sw()._write_fallacy_winner_reading_to_state(output, state, {})
        assert _entry(state)["author_disagreements"] == {"arg_2": {"winner_reading": 1}}
        assert "branch_outcomes" not in _entry(state)
        (record,) = state.identified_fallacies.values()
        assert record["author_disagreement"] == {
            "unit_stated": "speaker",
            "answered": "reported",
        }

    async def test_the_coverage_route_hands_the_passage_unit_its_own(self, monkeypatch):
        import argumentation_analysis.core.llm_service as llm_service_module

        told = {}
        monkeypatch.setattr(
            _ic(),
            "_walk_single_fallacy_unit",
            _walk_double(told, {"arg_2": {"fallacies": []}}),
        )
        monkeypatch.setattr(
            llm_service_module, "create_llm_service", lambda **kwargs: object()
        )
        state = _two_unit_state(("speaker", "reported"))
        item = SimpleNamespace(lens="fallacy_descent", unit_id="arg_2", quote=UNIT_2)

        out = await _ic()._coverage_route_to_lens(item, state)

        assert out["status"] == "answered"
        assert told == {"arg_2": "reported"}
