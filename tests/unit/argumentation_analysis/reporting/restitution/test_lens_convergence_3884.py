# -*- coding: utf-8 -*-
"""The named convergence of the discriminating lenses (#3884).

The witnesses here are born-red on the pre-#3884 code. The consumer's
witnesses drive the ASSEMBLED Act II with a stub writer that IGNORES its
prompt: on that code the act named no lens and no figure, and the witnesses
red on their own assertion — they do not even need the new module to exist.

Three contracts are held:

* a passage three lenses discriminate on reaches the READER with each lens
  named and the figure named, whatever the writer does — the convergence is
  written by the code after him (measured: the block in the prompt moved
  nothing over 3 of 3 draws);
* a passage two lenses see carries nothing — the control, so the sentence
  never inflates a coincidence of instruments into a convergence;
* the passage is designated by its own words, taken from the document, and
  only where the reading guards let the sentence through.

The content of every passage here is invented: the witnesses carry no
corpus text.

The ledger is read through the loader the plugin calls, so the witnesses do
not depend on a tracked file: they hand the plugin their own table.
"""

from __future__ import annotations

import json
from typing import Any, Dict

import pytest

from argumentation_analysis.reporting.restitution import act2_narrative_plugin as act2
from argumentation_analysis.reporting.restitution.act2_narrative_plugin import (
    build_act2_evidence,
    build_act2_narrative,
    build_act2_prompt,
)
from argumentation_analysis.reporting.restitution.readability_gate import (
    GateVerdict,
    ReadabilityGate,
)
from argumentation_analysis.reporting.restitution.reader_vocabulary_check import (
    check_reader_vocabulary,
)

LEDGER = {
    "about": "synthetic ledger for the witnesses",
    "tags": {
        "cXX": {
            "lX": {
                "documents": 3,
                "items_by_act": {"act2": 1},
                "items_by_code": {"S3": 1},
                "lenses": {
                    "bipolar": {
                        "present": 3,
                        "discriminates": 2,
                        "credited_passes": 0,
                        "consistent_only": 0,
                        "unread": 0,
                    },
                    "jtms": {
                        "present": 3,
                        "discriminates": 1,
                        "credited_passes": 0,
                        "consistent_only": 0,
                        "unread": 0,
                    },
                    "aspic": {
                        "present": 3,
                        "discriminates": 1,
                        "credited_passes": 0,
                        "consistent_only": 0,
                        "unread": 0,
                    },
                    "dung": {
                        "present": 3,
                        "discriminates": 2,
                        "credited_passes": 4,
                        "consistent_only": 0,
                        "unread": 0,
                    },
                    "fallacy": {
                        "present": 3,
                        "discriminates": 3,
                        "credited_passes": 6,
                        "consistent_only": 0,
                        "unread": 0,
                    },
                    # Uncredited here, so the coverage witnesses read the
                    # coverage route; the credited case is its own witness.
                    "modal": {
                        "present": 3,
                        "discriminates": 0,
                        "credited_passes": 0,
                        "consistent_only": 3,
                        "unread": 0,
                    },
                },
                "passes": 4,
                "surplus_items": 9,
                "unnamed_by_code": {"S3": 1},
            }
        }
    },
}


@pytest.fixture()
def lc() -> Any:
    """The resolver module — imported here so the file collects on the
    pre-#3884 code and its witnesses red on their own assertion."""
    from argumentation_analysis.reporting.restitution import lens_convergence

    return lens_convergence


@pytest.fixture()
def synthetic_ledger(monkeypatch: pytest.MonkeyPatch) -> Dict[str, Any]:
    """The plugin reads the witnesses' own table, not a tracked file."""
    monkeypatch.setattr(
        act2, "load_credit_ledger", lambda *args, **kwargs: LEDGER, raising=False
    )
    return LEDGER


def _state(**extra: Any) -> Dict[str, Any]:
    """A minimal state: three units, and no lens but the ones a case adds."""
    state: Dict[str, Any] = {
        "identified_arguments": {
            "arg_1": "une affirmation",
            "arg_2": "une autre",
            "arg_3": "une troisième",
        },
        "identified_fallacies": {},
    }
    state.update(extra)
    return state


def _bipolar(node: str = "arg_1") -> Dict[str, Any]:
    """Two distinct dependents for ``node`` — the #4060 multi-support unit."""
    return {
        "bipolar_results": [
            {
                "id": "b1",
                "arguments": ["arg_1", "arg_2", "arg_3"],
                "supports": [[node, "arg_2"], [node, "arg_3"]],
                "support_cycles": [],
                "articulation_points": [],
            }
        ]
    }


def _aspic(target: str = "arg_1") -> Dict[str, Any]:
    from argumentation_analysis.orchestration.invoke_callables import _pl_atom

    counter_text = "une objection inventée"
    return {
        "counter_arguments": [
            {
                "id": "c1",
                "target_arg_id": target,
                "original_argument": "une affirmation inventée",
                "counter_content": counter_text,
            }
        ],
        "aspic_results": [
            {
                "id": "a1",
                "extensions": {},
                "attacks": [],
                "aspic_undercut_decisions": [
                    {
                        "counter_id": "c1",
                        "counter_atom": _pl_atom(counter_text, prefix="wk_ca"),
                        "target_unit": target,
                        "target_rule": "une regle",
                    }
                ],
            }
        ],
    }


def _fallacy(target: str = "arg_1", author: str = "speaker") -> Dict[str, Any]:
    return {
        "identified_fallacies": {
            "fallacy_1": {
                "type": "Ad hominem",
                "justification": "une justification",
                "family": "Attaque",
                "detection_paths": ["path"],
                "move_author": author,
                "target_argument_id": target,
            }
        }
    }


def _dung(target: str = "arg_1", attacker: str = "arg_2") -> Dict[str, Any]:
    """A native Dung frame whose grounded extension rejects ``target``."""
    return {
        "dung_frameworks": {
            "dung_1": {
                "name": "verification_grounded",
                "arguments": [target, attacker],
                "attacks": [[attacker, target]],
                "extensions": {"all_members": [attacker]},
            }
        }
    }


def test_undercut_is_attributed_to_the_report(lc: Any) -> None:
    signals = lc._aspic_signals(_state(**_aspic()), {"arg_1", "arg_2", "arg_3"})
    assert signals["arg_1"][0].detail == (
        "une objection formulée par ce rapport attaque l'inférence qui part de ce passage"
    )


# --- the routes the ledger gives -------------------------------------------


def test_a_never_credited_lens_travels_in_the_convergence(lc: Any) -> None:
    routes = lc.credit_routes(LEDGER)
    assert routes["bipolar"].route == lc.ROUTE_CONVERGENCE
    assert routes["jtms"].route == lc.ROUTE_CONVERGENCE
    assert routes["aspic"].route == lc.ROUTE_CONVERGENCE


def test_a_credited_lens_keeps_its_own_form(lc: Any) -> None:
    routes = lc.credit_routes(LEDGER)
    assert routes["dung"].route == lc.ROUTE_OWN_FORM
    assert routes["fallacy"].route == lc.ROUTE_OWN_FORM


def test_a_lens_that_never_discriminates_is_coverage(lc: Any) -> None:
    routes = lc.credit_routes(LEDGER)
    assert routes["modal"].route == lc.ROUTE_COVERAGE


def test_a_lens_the_panel_never_read_is_coverage(lc: Any) -> None:
    ledger = json.loads(json.dumps(LEDGER))
    ledger["tags"]["cXX"]["lX"]["lenses"]["bipolar"]["unread"] = 3
    routes = lc.credit_routes(ledger)
    assert routes["bipolar"].route == lc.ROUTE_COVERAGE


def test_the_last_cycle_is_read(lc: Any) -> None:
    ledger = json.loads(json.dumps(LEDGER))
    ledger["tags"]["cYY"] = ledger["tags"]["cXX"]
    routes = lc.credit_routes(ledger)
    assert set(routes) >= {"bipolar", "jtms", "aspic", "dung", "fallacy", "modal"}


def _credited(ledger: Dict[str, Any], lens: str, passes: int) -> Dict[str, Any]:
    """A copy of ``ledger`` whose one family credits ``lens`` in ``passes``."""
    copy = json.loads(json.dumps(ledger))
    copy["tags"]["cXX"]["lX"]["lenses"][lens]["credited_passes"] = passes
    return copy


def test_a_credited_lens_that_discriminates_nothing_keeps_its_own_form(
    lc: Any,
) -> None:
    """Measured on c23b: the modal lens discriminates on no document and the
    judge still credits its Act II sentence as a formal surplus — moving it to
    the coverage statement would spend that credit."""
    routes = lc.credit_routes(_credited(LEDGER, "modal", 3))
    assert routes["modal"].route == lc.ROUTE_OWN_FORM


def _two_families(second_credits_bipolar: bool) -> Dict[str, Any]:
    ledger = json.loads(json.dumps(LEDGER))
    second = json.loads(json.dumps(ledger["tags"]["cXX"]["lX"]))
    second["lenses"]["bipolar"]["credited_passes"] = 2 if second_credits_bipolar else 0
    ledger["tags"]["cXX"]["lY"] = second
    return ledger


def test_the_cycle_s_families_are_read_together(lc: Any) -> None:
    """#3882: a lens one family credits is credited; a lens every family
    leaves latent travels in the convergence."""
    routes = lc.credit_routes(_two_families(second_credits_bipolar=True))
    assert routes["bipolar"].route == lc.ROUTE_OWN_FORM
    assert routes["bipolar"].credited_passes == 2
    assert routes["jtms"].route == lc.ROUTE_CONVERGENCE
    assert routes["dung"].credited_passes == 8


def test_the_order_the_families_were_written_in_decides_nothing(lc: Any) -> None:
    ledger = _two_families(second_credits_bipolar=True)
    families = ledger["tags"]["cXX"]
    reversed_ledger = json.loads(json.dumps(ledger))
    reversed_ledger["tags"]["cXX"] = {"lY": families["lY"], "lX": families["lX"]}
    assert lc.credit_routes(ledger) == lc.credit_routes(reversed_ledger)


def test_one_family_can_be_named(lc: Any) -> None:
    ledger = _two_families(second_credits_bipolar=True)
    assert lc.credit_routes(ledger, judge="lX")["bipolar"].route == (
        lc.ROUTE_CONVERGENCE
    )
    assert lc.credit_routes(ledger, judge="lY")["bipolar"].route == lc.ROUTE_OWN_FORM


# --- the resolver ------------------------------------------------------------


def test_three_lenses_on_one_passage_are_a_convergence(lc: Any) -> None:
    routes = lc.credit_routes(LEDGER)
    state = _state(**_bipolar(), **_fallacy(), **_aspic())
    found = lc.resolve_convergences(state, routes)
    assert [item.unit_id for item in found] == ["arg_1"]
    assert set(found[0].lenses) == {"bipolar", "fallacy", "aspic"}


def test_two_lenses_carry_no_convergence(lc: Any) -> None:
    """The control: two instruments agreeing is not a convergence."""
    routes = lc.credit_routes(LEDGER)
    state = _state(**_bipolar(), **_fallacy())
    assert lc.resolve_convergences(state, routes) == []


def test_a_coverage_lens_never_counts(lc: Any) -> None:
    routes = lc.credit_routes(LEDGER)
    state = _state(**_bipolar(), **_fallacy(), **_aspic())
    routes = dict(routes)
    routes["aspic"] = lc.LensRoute(
        lens="aspic",
        route=lc.ROUTE_COVERAGE,
        discriminates=0,
        credited_passes=0,
    )
    assert lc.resolve_convergences(state, routes) == []


def test_a_credited_lens_that_discriminates_nothing_never_counts(lc: Any) -> None:
    """Its own form is kept, and that is all: a lens that never told two
    arguments apart is no part of a convergence on one."""
    routes = dict(lc.credit_routes(LEDGER))
    routes["aspic"] = lc.LensRoute(
        lens="aspic",
        route=lc.ROUTE_OWN_FORM,
        discriminates=0,
        credited_passes=2,
    )
    state = _state(**_bipolar(), **_fallacy(), **_aspic())
    assert lc.resolve_convergences(state, routes) == []


def test_a_signal_on_an_unknown_unit_is_not_told(lc: Any) -> None:
    routes = lc.credit_routes(LEDGER)
    state = _state(**_bipolar(node="arg_99"), **_fallacy(target="arg_99"), **_aspic())
    assert lc.resolve_convergences(state, routes) == []


def test_a_reported_sophisme_is_not_the_speaker_s_crack(lc: Any) -> None:
    """A figure the text reports is not a crack in the text's own reasoning."""
    routes = lc.credit_routes(LEDGER)
    state = _state(
        **_bipolar(),
        **_aspic(),
        **_fallacy(author="reported"),
    )
    assert lc.resolve_convergences(state, routes) == []


def test_the_figure_says_what_the_passage_is(lc: Any) -> None:
    routes = lc.credit_routes(LEDGER)
    state = _state(**_bipolar(), **_fallacy(), **_aspic())
    found = lc.resolve_convergences(state, routes)
    assert found[0].load_bearing is True
    assert found[0].fragile is True
    assert found[0].figure == lc.FIGURE_KEYSTONE


def test_a_passage_nothing_leans_on_is_not_a_keystone(lc: Any) -> None:
    """Three fragile lenses, no support: a cracked point, not a keystone."""
    routes = lc.credit_routes(LEDGER)
    state = _state(**_aspic(), **_fallacy(), **_dung())
    found = lc.resolve_convergences(state, routes)
    assert [item.unit_id for item in found] == ["arg_1"]
    assert found[0].load_bearing is False
    assert found[0].fragile is True
    assert found[0].figure == lc.FIGURE_CRACKED


# --- the sentence the code writes -------------------------------------------
#
# Invented document and passage: a herd crosses a clearing, a keeper counts,
# the villagers dispute the count. Nothing here comes from the corpus.

DOC = (
    "La harde traverse la clairière au petit matin, et le garde note chaque "
    "empreinte sur le registre communal avant que la cloche ne sonne. "
    "Les villageois contestent le compte du garde.\n\n"
    "Un second paragraphe parle de la fontaine et de son eau tiède."
)
PASSAGE = (
    "La harde traverse la clairière au petit matin, et le garde note chaque "
    "empreinte sur le registre communal avant que la cloche ne sonne. "
    "Les villageois contestent le compte du garde."
)
# The extractor bounds its quote at one hundred characters and can stop
# inside a word (measured on the panel: « … against the adm »).
PARAPHRASE_WITH_QUOTE = (
    "Le garde compte des traces sans que personne ne le vérifie. "
    '[quote: "Les villageois contestent le compte du ga"]'
)
PARAPHRASE_ONLY = "L'auteur affirme sans preuve que le registre est complet."

WRITER_IGNORES_THE_BLOCK = (
    "Le mouvement soutiens : ce qui tient. Le texte pose une base, et le "
    "reste du propos s'y appuie sans qu'aucune vérification ne vienne.\n\n"
    "Le mouvement erreurs : ce qui flanche. Une affirmation reste sans "
    "preuve, et le récit le dit sans en faire un procès.\n"
)

BEAT = (
    "## Le mouvement soutiens\n\n"
    "Ici le texte pose une base : la harde traverse la clairière au petit "
    "matin, et le garde note chaque empreinte, et tout s'y appuie.\n\n"
    "## Le mouvement erreurs\n\n"
    "Un second battement parle d'autre chose.\n\n"
    "(Compte du récit : 2 mouvements traités sur 2.)\n"
)
NO_BEAT = (
    "## Le mouvement soutiens\n\n"
    "Un battement qui ne désigne rien de ce passage.\n\n"
    "(Compte du récit : 1 mouvement traité sur 1.)\n"
)


def _passage_state(**extra: Any) -> Dict[str, Any]:
    """A state whose arg_1 is a passage of the invented document."""
    state = _state(raw_text=DOC, **extra)
    arguments = dict(state["identified_arguments"])
    arguments["arg_1"] = PASSAGE
    state["identified_arguments"] = arguments
    return state


class _Bag:
    """Attribute bag — every restitution reader goes through ``getattr``."""


def _bag(state: Dict[str, Any]) -> _Bag:
    bag = _Bag()
    for key, value in state.items():
        setattr(bag, key, value)
    for key, value in (
        ("argument_quality_scores", {}),
        ("counter_arguments", []),
        ("dung_frameworks", None),
        ("deanonymized", True),
        ("workflow_results", None),
        ("identified_fallacies_families", None),
    ):
        if not hasattr(bag, key):
            setattr(bag, key, value)
    return bag


class _Evidence:
    def __init__(self, convergences: Any) -> None:
        self.lens_convergences = convergences


async def _write(prompts: list[str], _prompt: str) -> str:
    prompts.append(_prompt)
    return WRITER_IGNORES_THE_BLOCK


def test_a_writer_that_ignores_the_block_still_names_the_lenses(
    synthetic_ledger: Dict[str, Any],
) -> None:
    """The DoD's witness: a stub writer carries none of the convergence, and
    the reader receives it anyway — names, figure, and the passage's words."""
    import asyncio

    prompts: list[str] = []
    state = _passage_state(**_bipolar(), **_fallacy(), **_aspic())

    async def llm(prompt: str) -> str:
        return await _write(prompts, prompt)

    result = asyncio.run(build_act2_narrative(_bag(state), llm_callable=llm))
    act = result.narrative
    assert "argumentation bipolaire" in act
    assert "détection de sophismes" in act
    assert "argumentation défaisable (ASPIC+)" in act
    assert "clef de voûte fissurée" in act
    assert "La harde traverse la clairière au petit matin" in act
    # the writer is not asked: the prompt carries no convergence at all
    assert prompts and all("CONVERGENCE NOMMÉE" not in p for p in prompts)
    assert "act2_lens_convergence" in result.degraded


def test_two_lenses_add_nothing_to_the_act(
    synthetic_ledger: Dict[str, Any],
) -> None:
    """The control: two instruments agreeing is not a convergence."""
    import asyncio

    prompts: list[str] = []
    state = _passage_state(**_bipolar(), **_fallacy())

    async def llm(prompt: str) -> str:
        return await _write(prompts, prompt)

    result = asyncio.run(build_act2_narrative(_bag(state), llm_callable=llm))
    assert "argumentation bipolaire" not in result.narrative
    assert "Lectures convergentes" not in result.narrative
    assert "act2_lens_convergence" not in result.degraded


def test_the_prompt_no_longer_asks_the_writer_to_name_the_convergence(
    synthetic_ledger: Dict[str, Any],
) -> None:
    """The retrait is pure: no block, no consigne, and the JARGON rule keeps
    its bytes — the exception is gone, not counterweighed."""
    state = _passage_state(**_bipolar(), **_fallacy(), **_aspic())
    evidence = build_act2_evidence(state)
    prompt = build_act2_prompt(evidence)
    assert "CONVERGENCE NOMMÉE" not in prompt
    assert "Une seule exception" not in prompt
    assert "« la méthode de vote employée »). L'opacité des sources" in prompt
    # the passages are resolved all the same — the code, not the prompt,
    # is what carries them
    assert [item.unit_id for item in evidence.lens_convergences] == ["arg_1"]


def test_the_bipolar_reading_agrees_in_number(lc: Any) -> None:
    """#4060 — singular one, plural several, and the documented no-other case."""
    convergence = lc.NamedConvergence(
        unit_id="arg_1", signals=(), load_bearing=True, fragile=False, figure=""
    )

    def reading(related: tuple[str, ...]) -> str:
        signal = lc.LensSignal(
            lens=lc.LENS_BIPOLAR,
            roles=(lc.ROLE_PORTEUR,),
            detail="",
            related=related,
        )
        return lc._reading(convergence, signal, name_kind=False)

    assert (
        reading(("arg_2",)) == "voit un passage sur lequel s'appuie un autre argument"
    )
    assert (
        reading(("arg_2", "arg_3"))
        == "voit un passage sur lequel s'appuient 2 autres arguments"
    )
    assert reading(()) == "voit un passage sur lequel d'autres arguments s'appuient"


def test_the_bipolar_signal_detail_gives_the_count(lc: Any) -> None:
    state = _state(**_bipolar())
    signal = next(
        s for s in lc.lens_signals(state)["arg_1"] if s.lens == lc.LENS_BIPOLAR
    )
    assert signal.detail == "2 arguments s'appuient sur ce passage"
    assert "point d'articulation" not in signal.detail


def test_the_sentence_alone_passes_the_reading_guards(lc: Any) -> None:
    routes = lc.credit_routes(LEDGER)
    convergence = lc.resolve_convergences(
        _passage_state(**_bipolar(), **_fallacy(), **_aspic()), routes
    )[0]
    anchor = lc.verbatim_anchor(PASSAGE, DOC)
    sentence = lc.render_convergence_sentence(convergence, anchor)
    assert ReadabilityGate().check_body(sentence).band == "PASS"
    assert check_reader_vocabulary(sentence).band == "PASS"
    # the passage is designated by its words only (#3296)
    assert convergence.unit_id not in sentence
    assert "arg_1" not in sentence


def test_the_anchor_is_the_document_s_words_on_word_edges(lc: Any) -> None:
    anchor = lc.verbatim_anchor(PASSAGE, DOC)
    assert anchor
    assert anchor in DOC
    start, end = lc._located_on_word_edges(DOC, anchor)
    before = DOC[start - 1] if start else ""
    after = DOC[end] if end < len(DOC) else ""
    assert not lc._continues_a_word(before)
    assert not lc._continues_a_word(after)
    # both ends of the passage text are word edges
    assert DOC[start:end] == anchor


def test_a_quote_cut_inside_a_word_costs_one_word_and_not_the_passage(
    lc: Any,
) -> None:
    anchor = lc.verbatim_anchor(PARAPHRASE_WITH_QUOTE, DOC)
    # #4115 — the document runs on inside the clause: the quote says it stops.
    assert anchor.endswith(lc.CUT_MARKER)
    anchor = anchor[: -len(lc.CUT_MARKER)]
    assert anchor in DOC
    assert anchor.startswith("Les villageois contestent le compte")
    assert not anchor.endswith("ga")


def test_a_paraphrase_the_document_does_not_carry_designates_nothing(
    lc: Any,
) -> None:
    assert lc.verbatim_anchor(PARAPHRASE_ONLY, DOC) == ""
    routes = lc.credit_routes(LEDGER)
    convergence = lc.resolve_convergences(
        _passage_state(**_bipolar(), **_fallacy(), **_aspic()), routes
    )[0]
    state = _passage_state(**_bipolar(), **_fallacy(), **_aspic())
    state["identified_arguments"]["arg_1"] = PARAPHRASE_ONLY
    out, motif = lc.apply_convergence_sentences(
        NO_BEAT, _Evidence([convergence]), state
    )
    assert out == NO_BEAT
    assert "aucune phrase" in motif


def test_dung_convergence_requires_an_attacking_quote(lc: Any) -> None:
    import re

    state = _passage_state(**_bipolar(), **_fallacy(), **_dung())
    state["raw_text"] += " Un témoin conteste ce compte."
    routes = lc.credit_routes(LEDGER)
    convergences = lc.resolve_convergences(state, routes)
    dung = [c for c in convergences if any(s.lens == lc.LENS_DUNG for s in c.signals)]
    assert dung
    out, _ = lc.apply_convergence_sentences(NO_BEAT, _Evidence(dung), state)
    assert out == NO_BEAT
    state["argument_provenance"] = {
        "arg_2": {"source_quote": "Un témoin conteste ce compte."}
    }
    out, _ = lc.apply_convergence_sentences(NO_BEAT, _Evidence(dung), state)
    assert out == NO_BEAT
    state["argument_provenance"]["arg_1"] = {"source_quote": PASSAGE}
    out, _ = lc.apply_convergence_sentences(NO_BEAT, _Evidence(dung), state)
    assert "Un témoin conteste ce compte." in out
    assert "l'analyse met ces deux passages en opposition" in out
    assert not re.search(r"[\u0370-\u03ff]", out)
    state["argument_provenance"]["arg_2"]["source_quote"] = "Une citation absente."
    out, _ = lc.apply_convergence_sentences(NO_BEAT, _Evidence(dung), state)
    assert out == NO_BEAT


def test_the_beat_that_designates_the_passage_receives_the_sentence(
    lc: Any,
) -> None:
    """The passage's own words place the sentence: no closing paragraph, and
    the sentence closes the beat, never a heading."""
    routes = lc.credit_routes(LEDGER)
    convergences = lc.resolve_convergences(
        _passage_state(**_bipolar(), **_fallacy(), **_aspic()), routes
    )
    out, motif = lc.apply_convergence_sentences(
        BEAT,
        _Evidence(convergences),
        _passage_state(**_bipolar(), **_fallacy(), **_aspic()),
    )
    assert "Lectures convergentes" not in out
    assert "Trois lectures convergent" in out
    assert "dans le battement" in motif
    paragraph = out.split("\n\n")[1]
    assert "Trois lectures convergent" in paragraph
    assert not paragraph.startswith("#")


def test_the_closing_paragraph_comes_after_the_count_line(
    synthetic_ledger: Dict[str, Any],
) -> None:
    """The placement is named: one closing paragraph, after the render
    contract's count line (the #3858 precedent)."""
    import asyncio

    prompts: list[str] = []
    state = _passage_state(**_bipolar(), **_fallacy(), **_aspic())

    async def llm(prompt: str) -> str:
        return await _write(prompts, prompt)

    act = asyncio.run(build_act2_narrative(_bag(state), llm_callable=llm)).narrative
    count_at = act.rfind("(Compte du récit")
    heading_at = act.find("### Lectures convergentes")
    assert count_at >= 0
    assert heading_at > count_at


def test_the_graft_is_idempotent(lc: Any) -> None:
    routes = lc.credit_routes(LEDGER)
    convergences = lc.resolve_convergences(
        _passage_state(**_bipolar(), **_fallacy(), **_aspic()), routes
    )
    state = _passage_state(**_bipolar(), **_fallacy(), **_aspic())
    once, motif = lc.apply_convergence_sentences(
        NO_BEAT, _Evidence(convergences), state
    )
    twice, motif_twice = lc.apply_convergence_sentences(
        once, _Evidence(convergences), state
    )
    assert twice == once
    assert motif_twice == motif
    assert twice.count("Trois lectures convergent") == 1


def test_a_sentence_the_act_would_not_read_the_same_without_is_refused(
    lc: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The act's reading is the arbiter: a sentence that moves it is not
    written, and the motif counts it under its class."""

    class _Gate:
        def check_body(self, text: str) -> GateVerdict:
            if "Trois lectures convergent" in text and "Le mouvement" in text:
                return GateVerdict(band="WARN", reasons=["la lecture change"])
            return GateVerdict(band="PASS", reasons=[])

    monkeypatch.setattr(lc, "ReadabilityGate", _Gate)
    routes = lc.credit_routes(LEDGER)
    convergences = lc.resolve_convergences(
        _passage_state(**_bipolar(), **_fallacy(), **_aspic()), routes
    )
    out, motif = lc.apply_convergence_sentences(
        NO_BEAT,
        _Evidence(convergences),
        _passage_state(**_bipolar(), **_fallacy(), **_aspic()),
    )
    assert out == NO_BEAT
    assert "phrase refusée" in motif
    assert "garde de l'acte" in motif


def test_the_motif_carries_counts_and_never_the_passage(lc: Any) -> None:
    routes = lc.credit_routes(LEDGER)
    convergences = lc.resolve_convergences(
        _passage_state(**_bipolar(), **_fallacy(), **_aspic()), routes
    )
    _out, motif = lc.apply_convergence_sentences(
        NO_BEAT,
        _Evidence(convergences),
        _passage_state(**_bipolar(), **_fallacy(), **_aspic()),
    )
    assert "phrase de convergence écrite par le code" in motif
    assert "clairière" not in motif
    assert "harde" not in motif


def test_the_new_motif_is_archived_with_the_fabrication_notes() -> None:
    """A prose repair tells the reader nothing about the run (#2046): the
    key is in both twins, file-disjoint by design."""
    from argumentation_analysis.reporting.restitution import appendix
    from argumentation_analysis.reporting.restitution import pipeline_adapter

    assert "act2_lens_convergence" in pipeline_adapter._FABRICATION_NOTE_KEYS
    assert "act2_lens_convergence" in appendix._FABRICATION_NOTE_KEYS


def test_the_coverage_of_a_discriminating_nothing_lens_is_not_a_finding(
    synthetic_ledger: Dict[str, Any],
) -> None:
    state = _state(
        # #4301 — a modal base holds a modal operator: without one the
        # entry was never a modal question, and no axis speaks of it.
        modal_analysis_results=[{"valid": True, "message": "ok", "formulas": ["<>p"]}],
    )
    evidence = build_act2_evidence(state)
    kinds = [finding.kind for finding in evidence.formal_findings]
    assert "modal" not in kinds
    assert [finding.kind for finding in evidence.lens_coverage] == ["modal"]
    prompt = build_act2_prompt(evidence)
    assert "COUVERTURE DES AXES" in prompt


def test_the_coverage_line_says_what_the_axis_examined(
    synthetic_ledger: Dict[str, Any],
) -> None:
    """A coverage is not a bare verdict: it carries the derivation, or its
    honest absence — the reader must know WHAT was examined."""
    state = _state(
        # #4301 — a modal base holds a modal operator: without one the
        # entry was never a modal question, and no axis speaks of it.
        modal_analysis_results=[{"valid": True, "message": "ok", "formulas": ["<>p"]}],
    )
    evidence = build_act2_evidence(state)
    prompt = build_act2_prompt(evidence)
    coverage = prompt.split("COUVERTURE DES AXES")[1]
    assert "logique modale" in coverage
    assert "testé" in coverage
    assert "consistante" in coverage


def test_a_discriminating_finding_stays_a_finding(
    synthetic_ledger: Dict[str, Any],
) -> None:
    state = _state(
        raw_text="une affirmation une autre",
        argument_provenance={
            "arg_1": {"source_quote": "une affirmation"},
            "arg_2": {"source_quote": "une autre"},
        },
        dung_frameworks={
            "fw": {
                "name": "verification_grounded",
                "arguments": ["arg_1", "arg_2"],
                "attacks": [["arg_2", "arg_1"]],
                "extensions": {"all_members": ["arg_2"]},
            }
        },
    )
    evidence = build_act2_evidence(state)
    kinds = [finding.kind for finding in evidence.formal_findings]
    assert "dung" in kinds
    assert "une affirmation" in build_act2_prompt(evidence)
    assert "une autre" in build_act2_prompt(evidence)
    assert evidence.lens_coverage == []


def test_a_credited_consistent_finding_stays_a_finding(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The judge credits the modal sentence: the act keeps it where it is,
    and the prompt carries no coverage statement."""
    ledger = _credited(LEDGER, "modal", 3)
    monkeypatch.setattr(
        act2, "load_credit_ledger", lambda *args, **kwargs: ledger, raising=False
    )
    # #4301 — a modal base holds a modal operator: without one the entry
    # was never a modal question, and no axis speaks of it.
    state = _state(
        modal_analysis_results=[{"valid": True, "message": "ok", "formulas": ["<>p"]}]
    )
    evidence = build_act2_evidence(state)
    assert "modal" in [finding.kind for finding in evidence.formal_findings]
    assert evidence.lens_coverage == []
    assert "COUVERTURE DES AXES" not in build_act2_prompt(evidence)


# --- the tracked ledger -----------------------------------------------------


def test_the_tracked_ledger_is_readable_and_reads_its_five_lenses(lc: Any) -> None:
    """The tracked ledger (Track A, #3885) is what the resolver reads."""
    ledger = lc.load_credit_ledger()
    routes = lc.credit_routes(ledger)
    lenses = (
        lc.LENS_BIPOLAR,
        lc.LENS_JTMS,
        lc.LENS_ASPIC,
        lc.LENS_DUNG,
        lc.LENS_FALLACY,
    )
    for lens in lenses:
        assert lens in routes, lens
        # A lens that told two arguments apart, or that a family credits, is
        # never coverage. JTMS at c28 is neither: its « seule justification »
        # sentence left the acts (#4061).
        route = routes[lens]
        if route.discriminates or route.credited_passes:
            assert route.route != lc.ROUTE_COVERAGE, lens
    assert any(routes[lens].route != lc.ROUTE_COVERAGE for lens in lenses)


def test_on_the_tracked_ledger_no_credited_lens_is_coverage(lc: Any) -> None:
    """Whatever the last cycle holds: a lens some family credits is never
    routed to the coverage statement."""
    ledger = lc.load_credit_ledger()
    last = next(reversed(list(ledger["tags"])))
    credited = {
        name
        for payload in ledger["tags"][last].values()
        for name, row in payload["lenses"].items()
        if int(row.get("credited_passes") or 0)
    }
    assert credited, "the tracked ledger credits no lens: no measure at all"
    routes = lc.credit_routes(ledger)
    assert {
        name for name in credited if routes[name].route != lc.ROUTE_OWN_FORM
    } == set()


def test_every_lens_name_carries_a_stem_the_credit_tracer_reads(lc: Any) -> None:
    """The names the sentence prints are the names the judge credits (#3885):
    the article the sentence adds changes nothing to the stem."""
    from scripts.panel import _common as panel_common
    from scripts.panel.credit_items import LENSES, _PATTERNS

    for lens in lc.LENS_ORDER:
        for name in (lc.LENS_NAMES_FR[lens], lc.LENS_WITH_ARTICLE_FR[lens]):
            normalised = panel_common.normalized(name)[0]
            assert any(pattern.search(normalised) for pattern in _PATTERNS[lens]), (
                lens,
                name,
            )
    assert {lens.name for lens in LENSES} >= set(lc.LENS_ORDER)
