"""#4060 — the reader is no longer told that a support is the only one.

Invented text only: opaque ids and neutral French sentences, no corpus
sentence, no person, no title.

Witnesses:
- a synthetic state with ONE recorded support for a claim: no rendered
  finding, no convergence line and no act prompt states an exclusive claim
  (« seul appui », « seule justification », « perdre tout soutien » or an
  equivalent); the recorded state fields stay readable;
- a passage with three recorded links is named with the dependents' text,
  without asserting their number (#4389);
- census: every finding builder and act prompt literal in the restitution
  modules is scanned for exclusive wording, so a new exclusive sentence turns
  it red.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List

from argumentation_analysis.reporting.restitution import lens_convergence as lc
from argumentation_analysis.reporting.restitution.act1_framing_plugin import (
    build_act1_evidence,
    build_act1_prompt,
)
from argumentation_analysis.reporting.restitution.act2_narrative_plugin import (
    build_act2_evidence,
    build_act2_prompt,
)
from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
    build_act3_evidence,
    build_act3_prompt,
)

REPO_ROOT = Path(__file__).resolve().parents[5]
RESTITUTION = REPO_ROOT / "argumentation_analysis" / "reporting" / "restitution"

# The exclusive claim and its equivalents, as the reader could receive them
# before #4060 (or from a future regression).
EXCLUSIVE_PATTERNS = (
    r"seul(?:e)?\s+(?:appui|soutien|justification)",
    r"perd(?:re|ent|rait)?\s+(?:tout\s+soutien|sa\s+(?:seule\s+)?justification"
    r"|leur\s+(?:seule\s+)?justification)",
    r"s'effondrer\s+(?:leur|son|le)\s+soutien",
    r"only\s+support|sole\s+support|only\s+justification",
    r"(?:dont\s+)?(?:un autre argument|le passage lui-même|\d+ autres arguments)"
    r"\s+dépend(?:ent)?",
    r"ils\s+en\s+dépendent",
    r"point\s+d'articulation",
    r"le\s+cas\s+de\s+[^,.;:!?()]{1,80}?\s+(?:dépend(?:ent)?|repose(?:nt)?)\b",
)
EXCLUSIVE_RE = re.compile("|".join(EXCLUSIVE_PATTERNS))

DOC = (
    "Le conseil examine le budget du pont. "
    "Le rapport d'inspection date d'un an et ne releve aucun defaut. "
    "Le pont n'a donc pas besoin de travaux cette annee. "
    "Le budget de reparation peut financer la bibliotheque. "
    "Les reserves de la commune sont saines."
)
PASSAGE = "Le rapport d'inspection date d'un an et ne releve aucun defaut."
CLAIM = "Le pont n'a donc pas besoin de travaux cette annee."
OTHER_A = "Le budget de reparation peut financer la bibliotheque."
OTHER_B = "Les reserves de la commune sont saines."

HUB_TEXT = "Le rapport ancien sert de base au conseil."
DEP_TEXTS = (
    "Le pont tient encore cette annee.",
    "La bibliotheque attend un budget.",
    "Les reserves communales suffisent.",
)


def _bag(state: Dict[str, Any]) -> SimpleNamespace:
    bag = SimpleNamespace(**state)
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


def _one_support_state() -> SimpleNamespace:
    """One recorded support (arg_1 -> arg_2), plus the old recorded fields."""
    labels = {
        "arg_1": PASSAGE,
        "arg_2": CLAIM,
        "arg_3": OTHER_A,
        "arg_4": OTHER_B,
    }
    return SimpleNamespace(
        raw_text=DOC,
        identified_arguments=dict(labels),
        argument_provenance={
            unit: {
                "producer": "llm_extract",
                "offset": DOC.index(text),
                "source_quote": text,
            }
            for unit, text in labels.items()
        },
        bipolar_results=[
            {
                "id": "b1",
                "arguments": list(labels),
                "supports": [["arg_1", "arg_2"]],
                "support_cycles": [],
                "articulation_points": [{"node": "arg_1", "dependents": ["arg_2"]}],
                "argument_labels": dict(labels),
            }
        ],
        jtms_counterfactual_withdrawals=[
            {
                "premise": "arg_1:passage",
                "premise_unit_id": "arg_1",
                "text": PASSAGE,
                "falls": [
                    {
                        "name": "arg_2:claim",
                        "unit_id": "arg_2",
                        "text": CLAIM,
                    }
                ],
                "rest_stands": True,
            }
        ],
        aspic_results=[
            {
                "id": "a1",
                "extensions": {},
                "attacks": [],
                "aspic_undercut_decisions": [
                    {
                        "counter_id": "c1",
                        "counter_atom": "une objection",
                        "target_unit": "arg_1",
                        "target_rule": "une regle",
                    }
                ],
            }
        ],
        identified_fallacies={},
        strategic_read={"players": []},
    )


def _routes() -> Dict[str, Any]:
    """A synthetic ledger: every lens discriminates, none is coverage."""
    row = {
        "present": 1,
        "discriminates": 1,
        "credited_passes": 0,
        "consistent_only": 0,
        "unread": 0,
    }
    return lc.credit_routes(
        {
            "about": "synthetic ledger for the #4060 witnesses",
            "tags": {
                "cXX": {
                    "lX": {
                        "documents": 1,
                        "lenses": {lens: row for lens in lc.LENS_ORDER},
                    }
                }
            },
        }
    )


def _act_prompts(state: SimpleNamespace) -> Dict[str, str]:
    bag = _bag(vars(state))
    return {
        "act1": build_act1_prompt(build_act1_evidence(bag)),
        "act2": build_act2_prompt(build_act2_evidence(bag)),
        "act3": build_act3_prompt(build_act3_evidence(bag)),
    }


def test_a_single_recorded_support_states_no_exclusive_claim() -> None:
    """Witness (born red on f2e325538): one recorded support for a claim —
    no rendered finding, no convergence line, no lens signal and no act
    prompt states an exclusive claim."""
    state = _one_support_state()
    evidence = build_act3_evidence(state)

    statements = [f.statement for f in evidence.structured_findings]
    assert statements, "the recorded pair is still described"
    for statement in statements:
        assert not EXCLUSIVE_RE.search(statement.lower()), statement
    assert not any(
        f.capability == "belief_maintenance" for f in evidence.structured_findings
    )
    bipolar = next(
        f
        for f in evidence.structured_findings
        if f.capability == "bipolar_argumentation"
    )
    # The fallback names the pair's texts, never bare ids.
    assert PASSAGE in bipolar.statement and CLAIM in bipolar.statement
    assert "arg_1" not in bipolar.statement and "arg_2" not in bipolar.statement

    # The recorded state fields stay readable; no reader sentence is produced.
    assert state.bipolar_results[0]["articulation_points"] == [
        {"node": "arg_1", "dependents": ["arg_2"]}
    ]
    assert state.jtms_counterfactual_withdrawals

    # No lens signal on the passage for one support: the bipolar lens needs
    # at least two dependents, and the JTMS withdrawals reader is gone.
    signals = lc.lens_signals(state)
    for unit, found in signals.items():
        for signal in found:
            assert not EXCLUSIVE_RE.search(signal.detail.lower()), signal.detail
            assert signal.lens not in (lc.LENS_BIPOLAR, lc.LENS_JTMS), (
                unit,
                signal.lens,
            )

    # With only the ASPIC+ signal left, no convergence forms on the passage.
    found_convergences = lc.resolve_convergences(state, _routes())
    assert found_convergences == []
    for convergence in found_convergences:
        sentence = lc.render_convergence_sentence(convergence, PASSAGE[:60])
        assert not EXCLUSIVE_RE.search(sentence.lower()), sentence

    for name, prompt in _act_prompts(state).items():
        assert not EXCLUSIVE_RE.search(prompt.lower()), name


def _multi_dependent_state(count: int = 3) -> SimpleNamespace:
    labels = {"arg_1": HUB_TEXT}
    supports: List[List[str]] = []
    for index in range(count):
        unit = f"arg_{index + 2}"
        labels[unit] = DEP_TEXTS[index]
        supports.append(["arg_1", unit])
    return SimpleNamespace(
        bipolar_results=[
            {
                "id": "b1",
                "arguments": list(labels),
                "supports": supports,
                "support_cycles": [],
                "articulation_points": [],
                "argument_labels": dict(labels),
            }
        ],
        strategic_read={"players": []},
        argument_provenance={},
    )


def test_a_passage_with_three_links_names_dependents_without_count() -> None:
    """The writer gets the listed texts, not an unsupported exact count."""
    state = _multi_dependent_state(3)
    evidence = build_act3_evidence(state)
    bipolar = next(
        f
        for f in evidence.structured_findings
        if f.capability == "bipolar_argumentation"
    )
    statement = bipolar.statement
    assert "au moins un argument parmi" in statement
    assert not re.search(r"\b\d+\s+arguments?\b", statement)
    assert HUB_TEXT in statement
    for text in DEP_TEXTS:
        assert text in statement, text
    assert "point d'articulation" not in statement
    assert not EXCLUSIVE_RE.search(statement.lower()), statement
    prompt = build_act3_prompt(evidence)
    assert "au moins un argument parmi" in prompt
    assert "3 arguments s'appuient sur ce passage" not in prompt
    assert not EXCLUSIVE_RE.search(prompt.lower())


def test_most_relied_on_passage_comes_first_and_the_cap_holds() -> None:
    """Ordering (most relied-on first) and the cap of two passages."""
    labels = {
        "arg_1": "Passage un",
        "arg_2": "Dépendance A",
        "arg_3": "Dépendance B",
        "arg_4": "Passage quatre",
        "arg_5": "Dépendance C",
        "arg_6": "Dépendance D",
        "arg_7": "Passage sept",
    }
    supports = [
        ["arg_1", "arg_2"],
        ["arg_1", "arg_3"],
        ["arg_4", "arg_2"],
        ["arg_4", "arg_5"],
        ["arg_4", "arg_6"],
        ["arg_7", "arg_2"],
        ["arg_7", "arg_5"],
    ]
    state = SimpleNamespace(
        bipolar_results=[
            {
                "id": "b1",
                "supports": supports,
                "support_cycles": [],
                "articulation_points": [],
                "argument_labels": labels,
            }
        ],
        strategic_read={"players": []},
        argument_provenance={},
    )
    finding = next(
        f
        for f in build_act3_evidence(state).structured_findings
        if f.capability == "bipolar_argumentation"
    )
    statement = finding.statement
    assert statement.index("Passage quatre") < statement.index("Passage un")
    assert statement.count("au moins un argument parmi") == 2
    assert not re.search(r"\b\d+\s+arguments?\b", statement)
    assert "Passage sept" not in statement
    assert statement.count("sur ce passage") == 2


# --- the census over finding builders and act prompts -----------------------

_CENSUS_MODULES = (
    "act1_framing_plugin.py",
    "act2_narrative_plugin.py",
    "act3_conclusion_plugin.py",
    "lens_convergence.py",
    "act3_render_contract.py",
    "movement_render_contract.py",
)


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("’", "'").lower()).strip()


def _string_literals(source: str) -> List[tuple[str, str]]:
    """Every string literal outside docstrings: (holder, text).

    An f-string is read as its constant parts joined, so a phrase split by a
    placeholder is still one readable literal for the census.
    """
    tree = ast.parse(source)
    doc_ids = set()
    for node in ast.walk(tree):
        body = getattr(node, "body", None)
        if (
            isinstance(body, list)
            and body
            and isinstance(body[0], ast.Expr)
            and isinstance(body[0].value, ast.Constant)
            and isinstance(body[0].value.value, str)
        ):
            doc_ids.add(id(body[0].value))

    def holders(node: ast.AST, prefix: str) -> List[tuple[str, str]]:
        out: List[tuple[str, str]] = []
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                out.extend(holders(child, prefix + child.name + ":"))
            elif isinstance(child, ast.ClassDef):
                out.extend(holders(child, prefix + child.name + ":"))
            elif isinstance(child, ast.JoinedStr):
                joined = " ".join(
                    part.value
                    for part in child.values
                    if isinstance(part, ast.Constant) and isinstance(part.value, str)
                )
                out.append((prefix or "<module>", joined))
            elif isinstance(child, ast.Constant) and isinstance(child.value, str):
                if id(child) not in doc_ids:
                    out.append((prefix or "<module>", child.value))
            else:
                out.extend(holders(child, prefix))
        return out

    return holders(tree, "")


def _scanned_strings() -> Dict[str, List[tuple[str, str]]]:
    out: Dict[str, List[tuple[str, str]]] = {}
    for name in _CENSUS_MODULES:
        source = (RESTITUTION / name).read_text(encoding="utf-8")
        out[name] = _string_literals(source)
    return out


def test_the_census_patterns_catch_the_old_exclusive_sentence() -> None:
    """Positive control: the old sentence and its variants are caught."""
    for old in (
        "« A » est le seul appui de « B » : le retirer lui ferait perdre tout soutien",
        "si « A » est retiré, « B » perd sa seule justification ; le reste tient",
        "le retirer ferait s'effondrer leur soutien",
        "voit un point d'articulation, dont un autre argument dépend",
        "1 argument(s) s'appuient sur ce passage ; ils en dépendent",
        "is the only support of B",
        "point d'articulation dont le cas de la conseillère Ada dépend",
        "le cas de la conseillère Ada repose sur ce passage",
    ):
        assert EXCLUSIVE_RE.search(_normalize(old)), old
    for current in (
        "« A » : 3 arguments s'appuient sur ce passage (« B », « C », « D »)",
        "« A » : 2 arguments s'appuient sur ce passage (« B », « C »), "
        "dans le cas de la conseillère Ada",
        "voit un passage sur lequel s'appuie un autre argument",
        "voit un passage sur lequel s'appuient 3 autres arguments",
    ):
        assert not EXCLUSIVE_RE.search(_normalize(current)), current


def test_no_finding_builder_or_act_prompt_states_exclusive_wording() -> None:
    """Census: every string literal of the finding builders and the act
    prompt modules (docstrings and comments excluded) is scanned; a new
    exclusive sentence turns this red."""
    offenders: List[tuple[str, str, str]] = []
    for module, literals in _scanned_strings().items():
        for holder, text in literals:
            if EXCLUSIVE_RE.search(_normalize(text)):
                offenders.append((module, holder, text[:120]))
    assert offenders == [], offenders


def test_the_census_reads_every_finding_builder_and_the_act_prompts() -> None:
    """Non-vacuity: the census covers all ``StructuredArgFinding`` builders
    and the three act prompt modules, and sees their literals."""
    scanned = _scanned_strings()
    source = (RESTITUTION / "act3_conclusion_plugin.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    builders = {
        node.name
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef)
        and any(
            isinstance(inner, ast.Call)
            and getattr(inner.func, "id", None) == "StructuredArgFinding"
            for inner in ast.walk(node)
        )
    }
    assert builders, "no finding builder found"
    seen_holders = {
        holder.split(":", 1)[0]
        for module, literals in scanned.items()
        for holder, _ in literals
    }
    assert builders <= seen_holders, sorted(builders - seen_holders)

    # The act prompt builders live in scanned modules whose literals carry
    # the prompt's own markers (so the scan is not over an empty set).
    # Act III's prompt text is assembled by ``_assemble_act3_prompt``.
    for fn_name in ("build_act1_prompt", "build_act2_prompt", "build_act3_prompt"):
        module = next(
            name
            for name in _CENSUS_MODULES
            if f"def {fn_name}(" in (RESTITUTION / name).read_text(encoding="utf-8")
        )
        module_text = " ".join(text for _, text in scanned[module])
        assert "CONSIGNE DE RÉDACTION" in module_text, fn_name
        assert "argument" in module_text, fn_name
    act3_holders = {
        holder.split(":", 1)[0] for holder, _ in scanned["act3_conclusion_plugin.py"]
    }
    assert (
        "build_act3_prompt" in act3_holders or "_assemble_act3_prompt" in act3_holders
    )
    act3_text = " ".join(text for _, text in scanned["act3_conclusion_plugin.py"])
    assert "CE QUE LES CADRES STRUCTURÉS" in act3_text
    assert "s'appuient" in act3_text
