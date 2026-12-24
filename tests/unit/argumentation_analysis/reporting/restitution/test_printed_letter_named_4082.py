# -*- coding: utf-8 -*-
"""#4082 — a letter left in an act is replaced by its passage's first words.

The writer names units by the letters of its prompt (#3296), the retry asks
for a rewrite when it prints one (#3367), and some acts still come out with
letters: 16 of 36 second acts and 3 of 36 last acts on the c28 panel cycle.
The table of the prompt resolves each letter, so the act can say which passage
it means.

Synthetic vocabularies only — no corpus text, opaque ids only.
"""

import asyncio
from types import SimpleNamespace

import pytest

from argumentation_analysis.reporting.restitution import (
    act2_narrative_plugin,
    act3_conclusion_plugin,
    appendix,
    pipeline_adapter,
)
from argumentation_analysis.reporting.restitution.printed_letters import (
    LETTER_NAME_CAP,
    name_printed_letters,
)
from argumentation_analysis.reporting.restitution.readability_gate import (
    _find_greek_labels,
)
from argumentation_analysis.reporting.restitution.unit_labels import (
    label_writer_prompt,
    unit_letters,
)

HARBOUR = "The harbour must stay open all winter for the fishing boats."
LEVY = (
    "Nobody ever explained where the levy on the salt went after the second "
    "harvest, and the council kept the ledger closed to every visitor."
)
DOCUMENT = f"Opening remarks. {HARBOUR} {LEVY} Closing remarks."
#: ``arg_7`` first: the letter follows the prompt's order, not the id's.
PROMPT = "Unités : arg_7, puis arg_2, puis arg_9."


def _state(**fields: object) -> SimpleNamespace:
    base = dict(
        raw_text=DOCUMENT,
        identified_arguments={
            "arg_7": f'The speaker wants open waters. [quote: "{HARBOUR}"]',
            "arg_2": LEVY,
            "arg_9": "A statement in words the document never uses anywhere.",
        },
        identified_fallacies={},
        argument_quality_scores={},
        counter_arguments=[],
        dung_frameworks={},
        fol_analysis_results=[],
        propositional_analysis_results=[],
        modal_analysis_results=[],
        narrative_synthesis="",
        governance_decisions=[],
        debate_transcripts=[],
    )
    base.update(fields)
    return SimpleNamespace(**base)


def _named(text: str, prompt: str = PROMPT, **fields: object):
    return name_printed_letters(text, prompt, _state(**fields), "Acte II")


class TestTheLetterIsResolved:
    def test_a_paraphrased_unit_is_named_by_its_quote(self):
        text, motif = _named("L'unité α tient mieux que les autres.")
        assert text == (
            "L'unité « The harbour must stay open all winter for the fishing "
            "boats » tient mieux que les autres."
        )
        assert "1 lettre de désignation remplacée" in motif

    def test_a_verbatim_unit_is_named_by_its_own_words_and_the_cut_is_marked(self):
        text, _ = _named("Le vote a désigné β.")
        name = text[text.index("« ") + 2 : text.index(" »")]
        assert name.endswith("[…]")
        opening = name[: -len("[…]")].rstrip()
        assert LEVY.startswith(opening) and len(opening) <= LETTER_NAME_CAP

    def test_the_table_is_the_one_the_writer_read(self):
        """The label seam and the resolution share one function: if they ever
        disagreed, every name printed here would be somebody else's passage."""
        labelled = label_writer_prompt("arg_7 / arg_2 / arg_9", {})
        letters = unit_letters("arg_7 / arg_2 / arg_9")
        assert labelled.startswith(" / ".join(letters.values()))
        assert letters == {"arg_7": "α", "arg_2": "β", "arg_9": "γ"}

    def test_a_doubled_handle_is_one_letter(self):
        ids = " ".join(f"arg_{i}" for i in range(100, 126))
        text, _ = _named(
            "Le repli (ββ) suit.",
            prompt=ids,
            identified_arguments={"arg_125": HARBOUR, "arg_101": LEVY},
        )
        assert "The harbour must stay open" in text

    def test_two_units_of_one_passage_are_named_once(self):
        units = {"arg_7": HARBOUR, "arg_2": HARBOUR, "arg_9": LEVY}
        text, motif = _named("Le renoncement (α, β) pèse.", identified_arguments=units)
        assert text.count("The harbour must stay open") == 1
        assert text.endswith("boats ») pèse.")
        assert "2 lettres de désignation remplacées" in motif
        kept, _ = _named("Le renoncement (α, γ) pèse.", identified_arguments=units)
        assert kept.count("«") == 2


class TestWhatIsLeftAlone:
    def test_no_letter_no_change_no_motif(self):
        prose = "La réponse est bêta et la comparaison suit."
        assert _named(prose) == (prose, "")

    def test_a_letter_inside_a_quotation_is_the_quotations(self):
        prose = "Le texte écrit « α » comme une donnée."
        assert _named(prose) == (prose, "")
        mixed, motif = _named("Le texte écrit « α » là où α conclut.")
        assert mixed.startswith("Le texte écrit « α » là où « The harbour")
        assert "1 lettre de désignation remplacée" in motif

    @pytest.mark.parametrize(
        "letter, why",
        [("γ", "its words are not the document's"), ("ω", "outside the table")],
    )
    def test_an_unresolved_letter_stays_and_is_counted(self, letter, why):
        text, motif = _named(f"L'unité {letter} suit.")
        assert text == f"L'unité {letter} suit.", why
        assert "1 lettre laissée" in motif

    def test_without_the_document_nothing_is_quoted(self):
        text, motif = _named("L'unité α suit.", raw_text="")
        assert _find_greek_labels(text) == ["α"]
        assert "1 lettre laissée" in motif

    def test_the_motif_counts_and_never_quotes(self):
        _, motif = _named("Entre α et γ.")
        assert "harbour" not in motif and "«" not in motif


def test_act_three_retry_table_extends_the_first_one():
    """The virtue block adds units after the assembled text, so a kept second
    draft can print a letter the first prompt never gave, and no letter of the
    first prompt changes its unit."""
    evidence = act3_conclusion_plugin.build_act3_evidence(_state())
    first = unit_letters(act3_conclusion_plugin._assemble_act3_prompt(evidence))
    second = unit_letters(
        act3_conclusion_plugin._assemble_act3_retry_prompt(
            evidence, [], ["Une phrase."], "clarté : arg_404"
        )
    )
    assert "arg_404" not in first and "arg_404" in second
    assert list(second.items())[: len(first)] == list(first.items())


ACTS = {
    "Acte II": (act2_narrative_plugin, "build_act2_narrative", "act2"),
    "Acte III": (act3_conclusion_plugin, "build_act3_conclusion", "act3"),
}


@pytest.mark.parametrize("act", sorted(ACTS))
class TestThroughTheRealBuilder:
    def _build(self, act, second):
        module, builder, _ = ACTS[act]
        drafts = [
            f"Le propos repose sur α. {second}",
            f"Le propos repose sur α. {second}",
        ]
        prompts = []

        async def writer(prompt: str) -> str:
            prompts.append(prompt)
            return drafts[min(len(prompts), 2) - 1]

        state = _state()
        result = asyncio.get_event_loop().run_until_complete(
            getattr(module, builder)(state, llm_callable=writer)
        )
        return result, prompts, state

    def test_the_letter_the_retry_left_is_named(self, act):
        """Red without the wiring: the act keeps « α »."""
        result, prompts, state = self._build(act, "Le reste suit.")
        assert len(prompts) == 2, "the retry still opens, and only once"
        assert _find_greek_labels(result.narrative) == []
        prefix = ACTS[act][2]
        assert f"{prefix}_designation_letter_named" in result.degraded

        # The passage named is the one the prompt's own legend gives for α.
        legend = prompts[0].split("LÉGENDE DES DÉSIGNATIONS", 1)[1]
        referent = legend.split("• α : ", 1)[1].split("\n", 1)[0]
        unit = next(
            text
            for text in state.identified_arguments.values()
            if text.startswith(referent[:40])
        )
        name = result.narrative.split("repose sur « ", 1)[1].split(" »", 1)[0]
        assert name.removesuffix("[…]").rstrip() in unit

    def test_the_motif_is_archived_never_rendered(self, act):
        key = f"{ACTS[act][2]}_designation_letter_named"
        assert key in appendix._FABRICATION_NOTE_KEYS
        assert key in pipeline_adapter._FABRICATION_NOTE_KEYS
