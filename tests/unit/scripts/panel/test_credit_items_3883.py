"""#3883 (Epic #3882) — the free credit tracer.

The tracer attributes each surplus item a judge pass credits (S1..S5) to the
lens its sentence names, reads each lens's recorded verdict by a closed rule,
and counts the lens outputs no pass credits (latent). What it must not do:
miss a lens the render does name (the bipolar reader prints « s'appuient sur
ce passage », never « bipolaire »), match a lens inside an unrelated word
(« fol » in « folie »), or let a document identifier reach the tracked ledger.

Stub seat, no key, no network, no JVM, no corpus: the states, the judge rows
and the judged texts are hand-written here.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict

import pytest

REPO_ROOT = Path(__file__).resolve().parents[4]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.panel import credit_items as ci  # noqa: E402

# --- lens names --------------------------------------------------------------


def test_short_stem_is_a_whole_word():
    assert "fol" in ci.lenses_named("la traduction FOL a produit 28 formules")
    assert "fol" not in ci.lenses_named("une folie collective")


def test_long_stem_is_a_prefix():
    assert "modal" in ci.lenses_named(
        "les théories modales se sont révélées consistantes"
    )


def test_render_phrases_name_their_lens():
    # The structured readers print these phrases (act3_conclusion_plugin):
    # a lexicon without them reports the lens as never rendered.
    assert "bipolar" in ci.lenses_named("le retirer lui ferait perdre tout soutien")
    assert "bipolar" in ci.lenses_named(
        "cet argument est un point d'articulation du texte"
    )
    assert "bipolar" in ci.lenses_named("2 arguments s'appuient sur ce passage")
    assert "bipolar" in ci.lenses_named("1 argument s'appuie sur ce passage")
    assert "bipolar" in ci.lenses_named(
        "Le texte appuie au moins un autre argument sur le passage qui dit « A »."
    )
    assert "aspic" in ci.lenses_named(
        "l'argumentation défaisable qualifie des attaques"
    )
    assert "jtms" in ci.lenses_named(
        "la maintenance des croyances (ce qui tomberait sans une prémisse)"
    )
    assert "dung" in ci.lenses_named("il figure hors de toutes les extensions admises")


def test_generic_support_word_names_no_lens():
    assert ci.lenses_named("le soutien populaire reste l'enjeu central") == []


# --- verdict rules -----------------------------------------------------------


def test_propositional_verdicts():
    assert ci._propositional({}) == ci.ABSENT
    assert (
        ci._propositional({"propositional_analysis_results": [{"satisfiable": None}]})
        == ci.UNDECIDED
    )
    assert (
        ci._propositional({"propositional_analysis_results": [{"satisfiable": True}]})
        == ci.CONSISTENT_ONLY
    )
    assert (
        ci._propositional(
            {
                "propositional_analysis_results": [
                    {"satisfiable": True},
                    {"satisfiable": False},
                ]
            }
        )
        == ci.DISCRIMINATES
    )


def test_dung_exclusion_discriminates_and_full_acceptance_does_not():
    excluded = {
        "dung_frameworks": {
            "d": {
                "name": "verification_preferred",
                "arguments": ["arg_1", "arg_2"],
                "extensions": {"all_members": ["arg_2"], "extensions": [["arg_2"]]},
            }
        }
    }
    accepted = {
        "dung_frameworks": {
            "d": {
                "name": "verification_preferred",
                "arguments": ["arg_1"],
                "extensions": {"all_members": ["arg_1"], "extensions": [["arg_1"]]},
            }
        }
    }
    assert ci._dung(excluded) == ci.DISCRIMINATES
    assert ci._dung(accepted) == ci.CONSISTENT_ONLY


def test_delp_framework_is_not_read_as_dung():
    state = {
        "dung_frameworks": {
            "delp": {
                "name": "delp_analysis",
                "arguments": [],
                "attacks": [],
                "extensions": {"delp_query_results": [{"answer": "UNDECIDED"}]},
            }
        }
    }
    assert ci._dung(state) == ci.ABSENT
    assert ci._delp(state) == ci.UNDECIDED
    state["dung_frameworks"]["delp"]["extensions"]["delp_query_results"].append(
        {"answer": "YES"}
    )
    assert ci._delp(state) == ci.DISCRIMINATES


def test_bipolar_multi_dependence_and_jtms_structure_discriminate():
    assert (
        ci._bipolar({"bipolar_results": [{"articulation_points": [{"node": "arg_2"}]}]})
        == ci.UNDECIDED
    )
    assert (
        ci._bipolar({"bipolar_results": [{"supports": [["arg_1", "arg_2"]]}]})
        == ci.CONSISTENT_ONLY
    )
    assert (
        ci._bipolar(
            {
                "bipolar_results": [
                    {"supports": [["arg_1", "arg_2"], ["arg_1", "arg_3"]]}
                ]
            }
        )
        == ci.DISCRIMINATES
    )
    assert (
        ci._jtms({"jtms_counterfactual_withdrawals": [{"premise_unit_id": "arg_3"}]})
        == ci.UNDECIDED
    )
    assert ci._jtms({"jtms_beliefs": {"b": {"valid": True}}}) == ci.CONSISTENT_ONLY


# --- the trace on a hand-written cycle ---------------------------------------

DOC_A = "docA_ext0"
DOC_B = "docB"


def _state(prop_sat: Any, bipolar: bool) -> Dict[str, Any]:
    return {
        "propositional_analysis_results": [{"satisfiable": prop_sat}],
        "bipolar_results": (
            [{"supports": [["arg_1", "arg_2"], ["arg_1", "arg_3"]]}] if bipolar else []
        ),
        "act1_framing": "Le cadrage du texte.",
        "act2_narrative": "La logique propositionnelle signale une inconsistance sur l'ensemble testé.",
        "act3_conclusion": {"sections": ["2 arguments s'appuient sur ce passage."]},
    }


def _row(doc: str, kept: Any) -> Dict[str, Any]:
    return {"opaque_id": doc, "state": "PIPELINE_SUPPLIES", "kept": kept}


@pytest.fixture()
def cycle(tmp_path: Path) -> Dict[str, Any]:
    states = tmp_path / "states"
    states.mkdir()
    (states / f"state_full_{DOC_A}.json").write_text(
        json.dumps(_state(False, True)), encoding="utf-8"
    )
    (states / f"state_full_{DOC_B}.json").write_text(
        json.dumps(_state(True, False)), encoding="utf-8"
    )
    passes = []
    for n in (1, 2):
        d = tmp_path / f"judge_panel_3375_cX_l6_p{n}"
        d.mkdir()
        kept_a = [
            {
                "code": "S1",
                "pipeline_quote": "la logique propositionnelle signale une inconsistance",
            },
            {"code": "M1", "zeroshot_quote": "an observation"},
        ]
        if n == 2:
            kept_a.append(
                {"code": "S4", "pipeline_quote": "une phrase qui n'est nulle part"}
            )
        (d / f"{DOC_A}.json").write_text(
            json.dumps(_row(DOC_A, kept_a)), encoding="utf-8"
        )
        (d / f"{DOC_B}.json").write_text(json.dumps(_row(DOC_B, [])), encoding="utf-8")
        (d / "META.json").write_text("{}", encoding="utf-8")
        passes.append(d)
    # The judged text is the whole fiche: the acts, then what follows them.
    acts_a = " ".join(ci.act_texts(_state(False, True)).values())
    judged = {
        DOC_A: acts_a + " Annexe : le cadre ASPIC qualifie deux attaques.",
        DOC_B: " ".join(ci.act_texts(_state(True, False)).values()),
    }
    return {"states": states, "passes": passes, "judged": judged}


def test_pass_identity_reads_family_and_number():
    assert ci.pass_identity(Path("judge_panel_3375_c23b_l6_p4")) == ("l6", 4)
    assert ci.pass_identity(Path("judge_panel_3375_c23b_z1_p1")) == ("z1", 1)


def test_trace_locates_credits_and_counts_latent(cycle):
    items, lens_rows, passes = ci.trace(
        cycle["states"], cycle["passes"], judged=cycle["judged"]
    )
    assert passes == {"l6": 2}
    s1 = [i for i in items if i["code"] == "S1"]
    assert len(s1) == 2 and all(i["act"] == "act2_narrative" for i in s1)
    assert all(i["lenses"] == ["propositional"] for i in s1)
    s4 = [i for i in items if i["code"] == "S4"]
    assert s4 and s4[0]["act"] is None and s4[0]["lenses"] == ["unnamed:S4"]
    assert not [i for i in items if i["code"] == "M1"]

    by = {(r["doc"], r["lens"]): r for r in lens_rows}
    assert by[(DOC_A, "propositional")]["verdict"] == ci.DISCRIMINATES
    assert by[(DOC_A, "propositional")]["credited_passes"] == {"l6": 2}
    assert by[(DOC_B, "propositional")]["verdict"] == ci.CONSISTENT_ONLY
    # The bipolar phrase sits in Act III, which is a dict: still read.
    assert by[(DOC_A, "bipolar")]["in_acts"] is True
    assert by[(DOC_A, "bipolar")]["credited_passes"] == {"l6": 0}
    # Named in the judged text outside the acts, absent from them.
    assert by[(DOC_A, "aspic")]["verdict"] == ci.ABSENT


def test_ledger_counts_without_document_ids(cycle):
    items, lens_rows, passes = ci.trace(
        cycle["states"], cycle["passes"], judged=cycle["judged"]
    )
    counts = ci.ledger(items, lens_rows, passes)
    block = counts["l6"]
    assert block["passes"] == 2 and block["documents"] == 2
    prop = block["lenses"]["propositional"]
    assert (
        prop["present"] == 2
        and prop["discriminates"] == 1
        and prop["consistent_only"] == 1
    )
    assert (
        prop["credited_docs"] == 1
        and prop["credited_passes"] == 2
        and prop["latent"] == 1
    )
    bip = block["lenses"]["bipolar"]
    assert (
        bip["latent"] == 1
        and bip["latent_discriminating"] == 1
        and bip["latent_rendered"] == 1
    )
    blob = json.dumps(counts)
    assert DOC_A not in blob and DOC_B not in blob


def test_write_ledger_keeps_other_tags(tmp_path: Path):
    path = tmp_path / "ledger.json"
    ci.write_ledger(path, "c1", {"l6": {"passes": 6}})
    ci.write_ledger(path, "c2", {"l6": {"passes": 3}})
    data = json.loads(path.read_text(encoding="utf-8"))
    assert set(data["tags"]) == {"c1", "c2"}


def test_write_ledger_keeps_the_tag_s_other_family(tmp_path: Path):
    """#3882: the second family's run must not erase the first's counts."""
    path = tmp_path / "ledger.json"
    ci.write_ledger(path, "c1", {"l6": {"passes": 6}})
    ci.write_ledger(path, "c1", {"z2": {"passes": 6}})
    ci.write_ledger(path, "c1", {"l6": {"passes": 5}})
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["tags"]["c1"] == {"l6": {"passes": 5}, "z2": {"passes": 6}}


def test_main_refuses_an_empty_states_dir(tmp_path: Path, capsys):
    empty = tmp_path / "states"
    empty.mkdir()
    pass_dir = tmp_path / "judge_panel_3375_cX_l6_p1"
    pass_dir.mkdir()
    out = tmp_path / "out.jsonl"
    assert (
        ci.main(
            ["--states-dir", str(empty), "--pass-dir", str(pass_dir), "--out", str(out)]
        )
        == 2
    )
    assert "no recorded state" in capsys.readouterr().err
