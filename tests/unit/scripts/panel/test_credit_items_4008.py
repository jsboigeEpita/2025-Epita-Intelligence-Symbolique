"""#4008 (Epic #3882) — a finding the render prints is named by its lens.

The credit ledger credits a kept S item to the lens its ``pipeline_quote``
names through the stems of ``LENSES``. The DeLP lens's stems were the render's
axis label; its verdict statement — head « la dialectique défaisable a
tranché » — named nothing, so a verdict the judge credited on a document's
central thesis was counted as unnamed.

What the tests must not let through: a finding statement with no stem for its
lens. ``PRINTED_FINDINGS`` carries one head phrase per ``StructuredArgFinding``
the Act III plugin builds, read against the lens its capability is credited
to; a named gap is a row that says why. The census fails when a finding is
built without a row, when a phrase leaves its function, and when a gap closes
unobserved. The axis labels are read the same way, table by table.

The plugin is read as source, never imported: these tests run without the
pipeline's dependencies. Stub seat, no key, no network, no JVM, no corpus —
the state, the judge rows and the judged text are hand-written here, with the
producer's own phrases and synthetic atoms.

#4010 decides, per gap, how it closes: the four statement rows one producer
prints are named by a stem and witnessed below (each statement, and a credit
on it, red on ``main``); the support pairs stay deliberately unnamed (the
phrase is an ordinary verb); the six no-lens capabilities it accepted have a
lens since #3883; the silent stems are either claim markers kept by design or
stems dropped, and both classes are read back from the plugin's own tables.
"""

from __future__ import annotations

import ast
import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, NamedTuple, Optional, Set, Tuple

import pytest

REPO_ROOT = Path(__file__).resolve().parents[4]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.panel import credit_items as ci  # noqa: E402

PLUGIN = (
    REPO_ROOT
    / "argumentation_analysis"
    / "reporting"
    / "restitution"
    / "act3_conclusion_plugin.py"
)

# The render's capability keys, and the ledger lens each one's credits go to.
# --- the witness: the judge credits the verdict statement ---------------------


DOC = "docA"

# The verdict statement as ``_delp_verdicts_finding`` builds it: the head, the
# criterion qualifier, the warranted and defeated parts, the undecided
# remainder. The atoms are synthetic.
VERDICT = (
    "la dialectique défaisable a tranché selon un critère de spécificité, "
    "sur un programme de 12 lignes : 1 requête ressort garantie (« une_premisse ») "
    "et 2 requêtes sont renversées (« une_suite », « un_sous_produit ») ; "
    "« une_question » resterait indécise — aucun camp ne l'emporte (sur 4 requêtes)"
)


def _state() -> Dict[str, Any]:
    return {
        "dung_frameworks": {
            "delp": {
                "name": "delp_analysis",
                "extensions": {
                    "delp_query_results": [
                        {"query": "une_premisse", "answer": "YES"},
                        {"query": "une_suite", "answer": "NO"},
                    ]
                },
            }
        },
        "act1_framing": "Le cadrage du texte.",
        "act2_narrative": "Le récit des échanges.",
        "act3_conclusion": {"sections": [VERDICT]},
    }


@pytest.fixture()
def verdicts(tmp_path: Path) -> Dict[str, Any]:
    """One document whose Act III carries the verdict statement; three passes
    each keep one S item quoting it."""
    states = tmp_path / "states"
    states.mkdir()
    (states / f"state_full_{DOC}.json").write_text(
        json.dumps(_state()), encoding="utf-8"
    )
    passes = []
    for n in (1, 2, 3):
        directory = tmp_path / f"judge_panel_3375_cX_l6_p{n}"
        directory.mkdir()
        row = {"opaque_id": DOC, "state": "PIPELINE_SUPPLIES", "kept": []}
        row["kept"].append({"code": "S1", "pipeline_quote": VERDICT})
        (directory / f"{DOC}.json").write_text(json.dumps(row), encoding="utf-8")
        passes.append(directory)
    return {
        "states": states,
        "passes": passes,
        "judged": {DOC: " ".join(ci.act_texts(_state()).values())},
    }


def test_the_verdict_statement_names_the_delp_lens():
    assert ci.lenses_named(VERDICT) == ["delp"]


def test_a_credit_on_the_verdict_statement_is_credited_to_delp(verdicts):
    items, lens_rows, passes = ci.trace(
        verdicts["states"], verdicts["passes"], judged=verdicts["judged"]
    )
    s1 = [i for i in items if i["code"] == "S1"]
    assert len(s1) == 3
    # On main every row read ["unnamed:S1"].
    assert [i["lenses"] for i in s1] == [["delp"]] * 3
    assert {i["act"] for i in s1} == {"act3_conclusion"}

    row = {(r["doc"], r["lens"]): r for r in lens_rows}[(DOC, "delp")]
    assert row["verdict"] == ci.DISCRIMINATES
    assert row["rendered"] is True and row["in_acts"] is True
    assert row["credited_passes"] == {"l6": 3}

    block = ci.ledger(items, lens_rows, passes)["l6"]
    assert block["unnamed_by_code"] == {}
    delp = block["lenses"]["delp"]
    assert (delp["credited_docs"], delp["credited_passes"]) == (1, 3)
    # A verdict three passes credit is no latent output.
    assert (delp["latent"], delp["latent_discriminating"]) == (0, 0)


# --- the census: every finding the plugin builds ------------------------------

NO_STEM = "a lens, and no stem for what the statement says"
NO_LENS = "an axis of the render with no lens in the ledger"
UNNAMED_BY_DESIGN = (
    "deliberately unnamed: the phrase is ordinary prose, no stem reads it"
)


class PrintedFinding(NamedTuple):
    capability: str
    holder: str  # the plugin function whose code prints ``head``
    head: str  # the phrase every such statement opens with
    gap: str = ""  # why no stem reads ``head``; empty when the lens's stems do


PRINTED_FINDINGS: Tuple[PrintedFinding, ...] = (
    # — the lens's stems read the statement —
    PrintedFinding(
        "delp_reasoning",
        "_delp_contest_reader_sentence",
        "Aucune des deux raisons n'est plus précise que l'autre",
    ),
    PrintedFinding(
        "fol_reasoning",
        "_fol_entailment_finding",
        "la déduction du premier ordre a tranché",
    ),
    PrintedFinding(
        "aspic_plus_reasoning",
        "_aspic_attack_statement",
        "le cadre ASPIC+ qualifie des attaques",
    ),
    PrintedFinding(
        "bipolar_argumentation",
        "_multi_dependent_phrase",
        "s'appuie sur ce passage",
    ),
    # — the lens's statement stems read the finding (#4010) —
    PrintedFinding(
        "bipolar_argumentation",
        "_cycle_phrase",
        # #4408 — the phrase states the cycle and nothing more: the absence of
        # an external anchor is a claim the cycle alone cannot support, so it
        # left the statement. #4416 — the figure « autorité circulaire » is
        # left out when the record holds a support from outside the cycle,
        # so the words the tracer reads are the ones the phrase always
        # carries.
        "se soutiennent mutuellement",
    ),
    # #4060 — belief_maintenance has no printed finding any more: the JTMS
    # counterfactual finding is gone; its old stem stays for old cycles.
    PrintedFinding(
        "aspic_plus_reasoning",
        "_aspic_finding",
        "des enchaînements de raisonnement s'excluent mutuellement",
    ),
    PrintedFinding(
        "belief_revision",
        "_belief_revision_finding",
        "pas de rétractation minimale unique",
    ),
    # — deliberately unnamed: « appuie » is an ordinary verb —
    PrintedFinding(
        "bipolar_argumentation",
        "_bipolar_finding",
        "» appuie «",
        UNNAMED_BY_DESIGN,
    ),
    # #3883 — the lenses given to the six former gaps.
    PrintedFinding(
        "delp_fol_coverage",
        "_delp_fol_coverage_finding",
        "chaque ligne de règle et les unités qu'elle cite",
    ),
    PrintedFinding(
        "aba_reasoning",
        "_aba_finding",
        "le cadre ABA dérive des contraires écrits par l'analyse",
    ),
    PrintedFinding(
        "setaf_reasoning",
        "_setaf_finding",
        "le cadre SETAF qualifie des attaques collectives",
    ),
    PrintedFinding(
        "weighted_argumentation",
        "_weighted_finding",
        "le cadre pondéré gradue",
    ),
    PrintedFinding(
        "eaf_reasoning",
        "_eaf_finding",
        "les croyances épistémiques divergent entre agents",
    ),
    PrintedFinding(
        "adf_reasoning",
        "_adf_finding",
        "le cadre d'acceptation conditionnelle laisse des énoncés",
    ),
    PrintedFinding(
        "adf_reasoning",
        "_adf_finding",
        "le cadre d'acceptation conditionnelle n'arbitre pas à un monde unique",
    ),
)

# The axes the render labels whose credits the ledger cannot attribute.
AXES_WITHOUT_LENS = frozenset({"local_llm"})


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("’", "'").lower()).strip()


def _plugin() -> ast.Module:
    return ast.parse(PLUGIN.read_text(encoding="utf-8"))


def _module_constants(tree: ast.Module) -> Dict[str, str]:
    """Every ``NAME = "…"`` of the plugin's module level."""
    out: Dict[str, str] = {}
    for node in tree.body:
        if not isinstance(node, (ast.Assign, ast.AnnAssign)):
            continue
        value = getattr(node, "value", None)
        if not isinstance(value, ast.Constant) or not isinstance(value.value, str):
            continue
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        for target in targets:
            if isinstance(target, ast.Name):
                out[target.id] = value.value
    return out


def _literal_table(
    tree: ast.Module, name: str, constants: Dict[str, str]
) -> Dict[str, str]:
    """A module-level ``name: Dict[str, str] = {...}`` of the plugin, its keys
    literals or module constants."""
    for node in tree.body:
        if (
            not isinstance(node, ast.AnnAssign)
            or getattr(node.target, "id", None) != name
        ):
            continue
        assert isinstance(node.value, ast.Dict), name
        out: Dict[str, str] = {}
        for key, value in zip(node.value.keys, node.value.values):
            assert isinstance(key, (ast.Constant, ast.Name)), name
            assert isinstance(value, ast.Constant) and isinstance(
                value.value, str
            ), name
            label = key.value if isinstance(key, ast.Constant) else constants[key.id]
            assert isinstance(label, str), name
            out[label] = value.value
        return out
    raise AssertionError(f"{name} is no longer a module-level table of the plugin")


def _tuple_table(
    tree: ast.Module, name: str, constants: Dict[str, str]
) -> Dict[str, Tuple[str, ...]]:
    """A module-level ``name: Dict[str, Tuple[str, ...]] = {...}`` of the
    plugin, its keys literals or module constants."""
    for node in tree.body:
        if (
            not isinstance(node, ast.AnnAssign)
            or getattr(node.target, "id", None) != name
        ):
            continue
        assert isinstance(node.value, ast.Dict), name
        out: Dict[str, Tuple[str, ...]] = {}
        for key, value in zip(node.value.keys, node.value.values):
            assert isinstance(key, (ast.Constant, ast.Name)), name
            label = key.value if isinstance(key, ast.Constant) else constants[key.id]
            assert isinstance(label, str), name
            assert isinstance(value, (ast.Tuple, ast.List)), name
            out[label] = tuple(elt.value for elt in value.elts)
        return out
    raise AssertionError(f"{name} is no longer a module-level table of the plugin")


def _finding_capabilities(tree: ast.Module, constants: Dict[str, str]) -> List[str]:
    """The capability of every ``StructuredArgFinding(...)`` the plugin builds."""
    out: List[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or getattr(node.func, "id", None) != (
            "StructuredArgFinding"
        ):
            continue
        value = next(k.value for k in node.keywords if k.arg == "capability")
        if isinstance(value, ast.Name):
            out.append(constants[value.id])
        else:
            assert isinstance(value, ast.Constant) and isinstance(value.value, str)
            out.append(value.value)
    return out


def _printed(tree: ast.Module) -> Dict[str, List[str]]:
    """Per module-level function, the text of each string its code prints: a
    literal, or a literal's constant parts — a formatted value is a gap.
    Docstrings are left out: the DeLP producer's quotes the head it prints."""
    docstrings: Set[int] = set()
    for node in ast.walk(tree):
        body = getattr(node, "body", None)
        if (
            isinstance(body, list)
            and body
            and isinstance(body[0], ast.Expr)
            and isinstance(body[0].value, ast.Constant)
            and isinstance(body[0].value.value, str)
        ):
            docstrings.add(id(body[0].value))
    out: Dict[str, List[str]] = {}
    for node in tree.body:
        if not isinstance(node, ast.FunctionDef):
            continue
        texts: List[str] = []
        for inner in ast.walk(node):
            if isinstance(inner, ast.JoinedStr):
                texts.append(
                    " ".join(
                        v.value for v in inner.values if isinstance(v, ast.Constant)
                    )
                )
            elif (
                isinstance(inner, ast.Constant)
                and isinstance(inner.value, str)
                and id(inner) not in docstrings
            ):
                texts.append(inner.value)
        out[node.name] = [_norm(text) for text in texts]
    return out


def test_each_printed_finding_is_named_by_its_lens_or_its_gap_is_named():
    tree = _plugin()
    constants = _module_constants(tree)
    assert set(ci.LENS_OF_CAPABILITY.values()) <= set(ci.LENS_NAMES)
    built = Counter(_finding_capabilities(tree, constants))
    listed = Counter(row.capability for row in PRINTED_FINDINGS)
    assert listed == built, "a finding without a row, or a row without a finding"
    printed = _printed(tree)
    for row in PRINTED_FINDINGS:
        assert row.holder in printed and any(
            _norm(row.head) in text for text in printed[row.holder]
        ), f"{row.holder} no longer prints « {row.head} »"
        named = ci.lenses_named(row.head)
        lens = ci.LENS_OF_CAPABILITY.get(row.capability)
        if lens is None:
            assert (
                named == [] and row.gap == NO_LENS
            ), f"{row.capability}: « {row.head} » names {named}, gap « {row.gap} »"
        elif row.gap:
            assert row.gap in (NO_STEM, UNNAMED_BY_DESIGN) and lens not in named, (
                f"the gap of {row.capability} closed: « {row.head} » now names "
                f"{lens} — revisit the row's gap"
            )
        else:
            assert (
                lens in named
            ), f"« {row.head} » ({row.capability}) reads no stem of {lens}"


def test_each_axis_the_render_labels_is_named_by_its_lens_or_is_listed():
    tree = _plugin()
    constants = _module_constants(tree)
    labelled: Dict[str, str] = {}
    for table in ("_ABSENT_DIMENSION_LABELS", "_AXIS_LABELS_FR"):
        labelled.update(_literal_table(tree, table, constants))
    assert labelled
    for capability, label in sorted(labelled.items()):
        lens = ci.LENS_OF_CAPABILITY.get(capability)
        if lens is None:
            assert (
                capability in AXES_WITHOUT_LENS
            ), f"{capability}: « {label} » has no ledger lens and is not listed"
        else:
            assert lens in ci.lenses_named(
                label
            ), f"the render labels {capability} « {label} » and no stem of {lens} reads it"


def test_the_reporting_package_builds_no_finding_outside_the_plugin():
    elsewhere = sorted(
        path.relative_to(REPO_ROOT).as_posix()
        for path in (REPO_ROOT / "argumentation_analysis" / "reporting").rglob("*.py")
        if path != PLUGIN
        and re.search(r"\bStructuredArgFinding\(", path.read_text(encoding="utf-8"))
    )
    assert (
        elsewhere == []
    ), f"findings built where the census does not read: {elsewhere}"


# --- #4010: the decision on each gap -----------------------------------------

# The three statement stems the decision adds whose producer still prints
# its sentence. Each names the sentence its producer prints;
# ``test_each_added_stem_is_printed_by_one...`` reads that back from the
# plugin's source.
STATEMENT_STEMS = {
    "bipolar": "autorité circulaire",
    "aspic": "excluent mutuellement",
    "belief_revision": "rétractation minimale",
}

# #4060 — the JTMS counterfactual sentence left the render: the stem stays so
# the credit tracer still reads the recorded cycles' acts, and no current
# producer prints it.
LEGACY_STATEMENT_STEMS = {
    "jtms": "seule justification",
}

# Each witness is the statement as its producer builds it; the atoms are
# synthetic. On main every one of these read no lens of its own.
#
# #4408 — the bipolar witness keeps the OLD wording on purpose: the panel's
# recorded states carry it and the tracer must still name them. The stem
# (« autorité circulaire ») did not move when the producer's phrase did.
WITNESS_STATEMENTS = {
    "bipolar": (
        "« une_these » et « une_suite » se soutiennent mutuellement, "
        "sans ancrage externe (autorité circulaire)"
    ),
    "jtms": (
        "si « une_premisse » est retiré, « une_suite » perd sa seule "
        "justification ; le reste tient"
    ),
    "aspic": (
        "des enchaînements de raisonnement s'excluent mutuellement — "
        "le corpus ne permet pas de les tenir tous ensemble : "
        "une_these | une_suite"
    ),
    "belief_revision": (
        "pas de rétractation minimale unique — 4 retraits de cardinal 2 "
        "restaurent également la cohérence : plusieurs mondes consistants "
        "incompatibles, également minimaux ; le point de rupture porte sur : "
        "une_these | une_suite"
    ),
}

# The output key that makes each lens present: the credit rows count only
# documents where the lens produced something.
WITNESS_OUTPUT = {
    "bipolar": {
        "bipolar_results": [
            {
                "supports": [["une_these", "une_suite"]],
                "support_cycles": [["une_these", "une_suite"]],
            }
        ]
    },
    "jtms": {"jtms_beliefs": {"b1": {"name": "une_premisse", "valid": True}}},
    "aspic": {"aspic_results": [{"extensions": [["une_these"], ["une_suite"]]}]},
    "belief_revision": {
        "belief_revision_results": [
            {
                "minimal_retraction": {
                    "cardinality": 2,
                    "options": [["une_these", "une_suite"]],
                }
            }
        ]
    },
}
WITNESS_CODE = {"bipolar": "S2", "jtms": "S3", "aspic": "S2", "belief_revision": "S3"}


def _witness_dirs(
    tmp_path: Path, lens: str, statement: Optional[str] = None
) -> Tuple[Path, List[Path], Dict[str, str]]:
    """One document whose Act III carries the lens's statement; three passes
    each keep one S item quoting it. ``statement`` replaces the witness of
    ``lens`` when a second form of it is witnessed."""
    statement = WITNESS_STATEMENTS[lens] if statement is None else statement
    state = dict(WITNESS_OUTPUT[lens])
    state.update(
        {
            "act1_framing": "Le cadrage du texte.",
            "act2_narrative": "Le récit des échanges.",
            "act3_conclusion": {"sections": [statement]},
        }
    )
    states = tmp_path / "states"
    states.mkdir()
    (states / f"state_full_{DOC}.json").write_text(json.dumps(state), encoding="utf-8")
    passes = []
    for n in (1, 2, 3):
        directory = tmp_path / lens / f"judge_panel_3375_cX_l6_p{n}"
        directory.mkdir(parents=True)
        row = {
            "opaque_id": DOC,
            "state": "PIPELINE_SUPPLIES",
            "kept": [{"code": WITNESS_CODE[lens], "pipeline_quote": statement}],
        }
        (directory / f"{DOC}.json").write_text(json.dumps(row), encoding="utf-8")
        passes.append(directory)
    return states, passes, {DOC: " ".join(ci.act_texts(state).values())}


@pytest.mark.parametrize("lens", sorted(WITNESS_STATEMENTS))
def test_a_statement_stem_names_its_witness(lens):
    assert ci.lenses_named(WITNESS_STATEMENTS[lens]) == [lens]


@pytest.mark.parametrize("lens", sorted(WITNESS_STATEMENTS))
def test_a_credit_on_the_statement_is_credited_to_its_lens(tmp_path: Path, lens: str):
    states, passes, judged = _witness_dirs(tmp_path, lens)
    items, lens_rows, passes_n = ci.trace(states, passes, judged=judged)
    code = WITNESS_CODE[lens]
    kept = [i for i in items if i["code"] == code]
    # On main every row read ["unnamed:S2"] or ["unnamed:S3"].
    assert [i["lenses"] for i in kept] == [[lens]] * 3
    assert {i["act"] for i in kept} == {"act3_conclusion"}

    row = {(r["doc"], r["lens"]): r for r in lens_rows}[(DOC, lens)]
    assert row["verdict"] != ci.ABSENT
    assert row["rendered"] is True and row["in_acts"] is True

    block = ci.ledger(items, lens_rows, passes_n)["l6"]
    # On main: {"S2": 3} or {"S3": 3}.
    assert block["unnamed_by_code"] == {}
    assert block["lenses"][lens]["credited_docs"] == 1
    assert block["lenses"][lens]["credited_passes"] == 3


# --- review of #4416: the support cycle the record shows held -----------------
#
# A cycle an outside support reaches is stated without its figure: « A et B se
# soutiennent mutuellement — C soutient A ». The stem « autorité circulaire »
# does not read that form, and the lens would lose a credit it earned. Each
# stem is one form of ``_cycle_phrase`` with the figure left out.
HELD_CYCLE_STEMS = (
    "se soutient lui-même",
    "se soutiennent mutuellement",
    "forment un cycle de soutien",
)
HELD_CYCLE_STATEMENT = (
    "« une_these » et « une_suite » se soutiennent mutuellement — "
    "« un_appui » soutient « une_these »"
)


def test_a_held_cycle_statement_names_the_bipolar_lens_and_not_the_figure():
    assert "autorité circulaire" not in HELD_CYCLE_STATEMENT
    assert ci.lenses_named(HELD_CYCLE_STATEMENT) == ["bipolar"]
    # The clause that follows the cycle is ordinary prose, like « appuie »:
    # alone, it names no lens. The lens is named by the mutual support.
    assert ci.lenses_named("« une_source » soutient « une_these »") == []


@pytest.mark.parametrize("stem", HELD_CYCLE_STEMS)
def test_each_held_cycle_stem_is_printed_by_the_cycle_phrase_alone(stem: str):
    lens = "bipolar"
    assert stem in next(l.stems for l in ci.LENSES if l.name == lens)
    holders = {
        row.holder
        for row in PRINTED_FINDINGS
        if ci.LENS_OF_CAPABILITY.get(row.capability) == lens
    }
    pattern = ci._stem_pattern(stem)
    carriers = sorted(
        name
        for name, texts in _printed(_plugin()).items()
        if any(pattern.search(ci.c.normalized(text)[0]) for text in texts)
    )
    assert (
        carriers == ["_cycle_phrase"] and carriers[0] in holders
    ), f"« {stem} » is printed by {carriers}, not by the cycle phrase alone"


def test_a_credit_on_a_held_cycle_is_credited_to_the_bipolar_lens(tmp_path: Path):
    """Without the stems the three items read ["unnamed:S2"]."""
    states, passes, judged = _witness_dirs(
        tmp_path, "bipolar", statement=HELD_CYCLE_STATEMENT
    )
    items, lens_rows, passes_n = ci.trace(states, passes, judged=judged)
    kept = [i for i in items if i["code"] == "S2"]
    assert [i["lenses"] for i in kept] == [["bipolar"]] * 3

    block = ci.ledger(items, lens_rows, passes_n)["l6"]
    assert block["unnamed_by_code"] == {}
    assert block["lenses"]["bipolar"]["credited_docs"] == 1
    assert block["lenses"]["bipolar"]["credited_passes"] == 3


def test_the_new_bipolar_support_stems_are_printed_and_read():
    """#4060 — the reader's support-count sentence is named by the ledger's
    bipolar stems, singular and plural; the old stems stay for old cycles."""
    lens = next(l for l in ci.LENSES if l.name == "bipolar")
    assert "s'appuient sur ce passage" in lens.stems
    assert "s'appuie sur ce passage" in lens.stems
    assert "bipolar" in ci.lenses_named("2 arguments s'appuient sur ce passage")
    assert "bipolar" in ci.lenses_named("1 argument s'appuie sur ce passage")


def test_each_added_stem_is_printed_by_one_producer_of_its_lens():
    tree = _plugin()
    printed = _printed(tree)
    for lens, stem in STATEMENT_STEMS.items():
        assert stem in next(l.stems for l in ci.LENSES if l.name == lens), lens
        holders = {
            row.holder
            for row in PRINTED_FINDINGS
            if ci.LENS_OF_CAPABILITY.get(row.capability) == lens
        }
        pattern = ci._stem_pattern(stem)
        carriers = sorted(
            name
            for name, texts in printed.items()
            if any(pattern.search(ci.c.normalized(text)[0]) for text in texts)
        )
        assert len(carriers) == 1 and carriers[0] in holders, (
            f"« {stem} » is printed by {carriers}, not by one producer of {lens} "
            f"({sorted(holders)})"
        )


def test_the_legacy_statement_stems_stay_for_old_cycles_only():
    """#4060 — the tracer keeps reading the recorded cycles' old sentences,
    while no current producer prints them."""
    tree = _plugin()
    printed = _printed(tree)
    for lens, stem in LEGACY_STATEMENT_STEMS.items():
        assert stem in next(l.stems for l in ci.LENSES if l.name == lens), lens
        pattern = ci._stem_pattern(stem)
        carriers = sorted(
            name
            for name, texts in printed.items()
            if any(pattern.search(ci.c.normalized(text)[0]) for text in texts)
        )
        assert carriers == [], f"« {stem} » is printed again by {carriers}"


DROPPED_ABSENCE = ("règles strictes", "appui mutuel", "point de rupture minimal")
DROPPED_NO_PRODUCER = ("ranking", "maintien de la vérité")


def test_the_dropped_stems_are_gone_and_their_class_is_read_from_the_plugin():
    stems = {stem for lens in ci.LENSES for stem in lens.stems}
    assert not stems & set(DROPPED_ABSENCE + DROPPED_NO_PRODUCER)

    tree = _plugin()
    constants = _module_constants(tree)
    printed = _printed(tree)
    absence: List[str] = list(
        _literal_table(tree, "_ABSENT_DIMENSION_LABELS", constants).values()
    )
    for keywords in _tuple_table(tree, "_ABSENCE_KEYWORDS", constants).values():
        absence.extend(keywords)

    def carriers(stem: str) -> List[str]:
        pattern = ci._stem_pattern(stem)
        return sorted(
            name
            for name, texts in printed.items()
            if any(pattern.search(ci.c.normalized(text)[0]) for text in texts)
        )

    for stem in DROPPED_ABSENCE:
        pattern = ci._stem_pattern(stem)
        assert any(
            pattern.search(ci.c.normalized(text)[0]) for text in absence
        ), f"« {stem} » is no longer an entry of the render's absence tables"
    for stem in DROPPED_ABSENCE + DROPPED_NO_PRODUCER:
        assert carriers(stem) == [], f"« {stem} » is printed by {carriers(stem)}"


KEPT_CLAIM_MARKERS = (
    ("solveur sat", "_AXIS_FORMAL_PL"),
    ("eprover", "_AXIS_FORMAL_FOL"),
    ("prover9", "_AXIS_FORMAL_FOL"),
    ("paralogisme", "_AXIS_FALLACIES"),
)


def test_the_kept_silent_stems_are_the_claim_marker_lexicon():
    tree = _plugin()
    constants = _module_constants(tree)
    markers = _tuple_table(tree, "_AXIS_CLAIM_MARKERS", constants)
    printed = _printed(tree)
    for stem, axis in KEPT_CLAIM_MARKERS:
        axis_key = constants[axis]
        assert stem in markers[axis_key], (stem, axis_key)
        lens = ci.LENS_OF_CAPABILITY[axis_key]
        assert stem in next(l.stems for l in ci.LENSES if l.name == lens), (stem, lens)
        pattern = ci._stem_pattern(stem)
        carriers = [
            name
            for name, texts in printed.items()
            if any(pattern.search(ci.c.normalized(text)[0]) for text in texts)
        ]
        assert carriers == [], f"« {stem} » is printed by {carriers}"


def test_no_finding_is_left_without_a_lens():
    """#3883 — #4010's six accepted gaps have a lens now."""
    assert [row for row in PRINTED_FINDINGS if row.gap == NO_LENS] == []
