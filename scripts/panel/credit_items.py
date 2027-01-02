"""Free tracer of the judge's credits: which lens produced each surplus, and
which lens outputs no judge pass credits (#3883, Epic #3882).

    python scripts/panel/credit_items.py \\
        --states-dir <results>/panel_cycles/<tag>/states \\
        --pass-dir <results>/judge_panel_3375_<tag>_l6_p1 [... _p6] \\
                   [<results>/judge_panel_3375_<tag>_z1_p1 ...] \\
        --out <results>/panel_cycles/<tag>/credit.jsonl \\
        [--ledger argumentation_analysis/evaluation/lens_credit_ledger.json --tag <tag>]

No model call, no network. ``trace_items.py`` follows the judge's LOSSES
(M1, M2) back to the stage that lost them; this script follows the GAINS.
The judge grid's surplus codes are lens-typed (S1 formal, S2 structural, S3
convergence of named methods, S4 declared coverage, S5 virtue), so a
credited item can be attributed to the lens its sentence names.

For each document and lens it records three things:

  verdict   what the lens's recorded output says, read by a closed rule:
            ``discriminates`` (an inconsistency, a non-valid modal base, an
            excluded or eliminated argument, an attack, a decided DeLP query,
            a JTMS belief out or withdrawn — the ATMS nodes stored beside them
            are not JTMS beliefs, #4007), ``consistent_only`` (it ran and
            found nothing that tells arguments apart), ``undecided`` (it ran
            and decided nothing), ``unread`` (present, no rule yet), or
            ``absent`` (no output)
  rendered  the text the judge read (the fiche's full-text section, rebuilt
            by the judge's own producer) names the lens; ``in_acts`` says
            whether one of the three acts does
  credited  per family, the passes in which a kept S item names the lens

**Latent** means present and credited by no pass of the family. Whether a
latent output discriminates is what an act writer needs before routing it.

Read every PASS directory, not only the consensus: a lens credited in 3 of 6
passes is the signal the consensus erases. The per-item jsonl carries the
judge's quotes and stays under a gitignored path. The ledger carries counts
per lens and act, no document identifier and no quote, so it can be tracked
for a resolver to read (#3884).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import (
    Any,
    Callable,
    Dict,
    Iterable,
    List,
    Optional,
    Sequence,
    Set,
    Tuple,
)

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.panel import _common as c  # noqa: E402
from argumentation_analysis.agents.core.logic.bipolar_insight import (  # noqa: E402
    detect_multi_dependent_supports,
)
from argumentation_analysis.orchestration.delp_derivation import (  # noqa: E402
    KIND_RULE,
    read_delp_record,
)
from argumentation_analysis.reporting.restitution.lens_convergence import (  # noqa: E402
    _aspic_signals,
    _identified_units,
    _jtms_signals,
    unit_passages,
)

DISCRIMINATES = "discriminates"
CONSISTENT_ONLY = "consistent_only"
UNDECIDED = "undecided"
UNREAD = "unread"
ABSENT = "absent"
VERDICTS = (DISCRIMINATES, CONSISTENT_ONLY, UNDECIDED, UNREAD, ABSENT)

SURPLUS_CODES = ("S1", "S2", "S3", "S4", "S5")
UNNAMED = "unnamed"

# ``_write_atms_to_state`` (orchestration/state_writers.py) stores each ATMS
# node as a belief named ``ATMS:{node}`` "for compatibility" (#292); its
# ``valid`` means "has at least one consistent environment", not that a JTMS
# belief holds. ``add_jtms_belief`` keys ``jtms_beliefs`` by a generated id and
# keeps that name inside the entry (#4007).
ATMS_PREFIX = "ATMS:"

PASS_DIR = re.compile(
    r"^judge_panel_(?P<seed>\d+)_(?P<tag>.+)_(?P<family>[a-z0-9]+)_p(?P<n>\d+)$"
)


# ---------------------------------------------------------------------------
# Lens verdicts — one closed rule per lens, on the recorded output only
# ---------------------------------------------------------------------------


def _verdict_of(flags: Iterable[Optional[bool]], bad: bool = False) -> str:
    """``discriminates`` when one entry is ``bad``, ``consistent_only`` when
    every decided entry is the other value, ``undecided`` when none decided."""
    seen = [f for f in flags]
    if not seen:
        return ABSENT
    if any(f is bad for f in seen):
        return DISCRIMINATES
    if any(f is (not bad) for f in seen):
        return CONSISTENT_ONLY
    return UNDECIDED


def _propositional(state: Dict[str, Any]) -> str:
    rows = [
        r
        for r in state.get("propositional_analysis_results") or []
        if isinstance(r, dict)
    ]
    return _verdict_of(r.get("satisfiable") for r in rows)


def _fol(state: Dict[str, Any]) -> str:
    rows = [r for r in state.get("fol_analysis_results") or [] if isinstance(r, dict)]
    if not rows:
        return ABSENT
    verdict = _verdict_of(r.get("consistent") for r in rows)
    if verdict != DISCRIMINATES and any(r.get("inferences") for r in rows):
        return DISCRIMINATES
    return verdict


def _modal(state: Dict[str, Any]) -> str:
    rows = [r for r in state.get("modal_analysis_results") or [] if isinstance(r, dict)]
    return _verdict_of(r.get("valid") for r in rows)


def _dung_frames(state: Dict[str, Any]) -> List[Dict[str, Any]]:
    frames = state.get("dung_frameworks") or {}
    return [
        f
        for f in frames.values()
        if isinstance(f, dict) and f.get("name") != "delp_analysis"
    ]


def _dung(state: Dict[str, Any]) -> str:
    frames = _dung_frames(state)
    if not frames:
        return ABSENT
    decided = False
    for frame in frames:
        ext = frame.get("extensions") or {}
        if not isinstance(ext, dict):
            continue
        if ext.get("eliminated_ids"):
            return DISCRIMINATES
        if "surviving_ids" in ext:
            decided = True
        members = ext.get("all_members")
        arguments = frame.get("arguments") or []
        if (
            isinstance(members, list)
            and not ext.get("error")
            and not ext.get("refused")
        ):
            decided = True
            if set(map(str, arguments)) - set(map(str, members)):
                return DISCRIMINATES
    return CONSISTENT_ONLY if decided else UNDECIDED


def _delp(state: Dict[str, Any]) -> str:
    frames = state.get("dung_frameworks") or {}
    answers = [
        str(q.get("answer", "")).upper()
        for f in frames.values()
        if isinstance(f, dict) and f.get("name") == "delp_analysis"
        for q in (f.get("extensions") or {}).get("delp_query_results") or []
        if isinstance(q, dict)
    ]
    if not answers:
        return ABSENT
    return (
        DISCRIMINATES
        if any(a not in ("UNDECIDED", "UNKNOWN", "") for a in answers)
        else UNDECIDED
    )


def _aspic(state: Dict[str, Any]) -> str:
    rows = [r for r in state.get("aspic_results") or [] if isinstance(r, dict)]
    if not rows:
        return ABSENT
    if _aspic_signals(state, _identified_units(state)):
        return DISCRIMINATES
    if any(r.get("attacks") or r.get("aspic_undercut_emitted") for r in rows):
        return UNDECIDED
    return CONSISTENT_ONLY if any(r.get("extensions") for r in rows) else UNDECIDED


def _bipolar(state: Dict[str, Any]) -> str:
    rows = [r for r in state.get("bipolar_results") or [] if isinstance(r, dict)]
    if not rows:
        return ABSENT
    for row in rows:
        supports = row.get("supports")
        multi = isinstance(supports, (list, tuple)) and bool(
            detect_multi_dependent_supports(supports, unit_passages(state))
        )
        if row.get("support_cycles") or multi:
            return DISCRIMINATES
    return CONSISTENT_ONLY if any(row.get("supports") for row in rows) else UNDECIDED


def _jtms(state: Dict[str, Any]) -> str:
    # The ATMS writer's nodes ride ``jtms_beliefs`` (#292) but are not the JTMS
    # phase's beliefs: a node without a consistent environment is not a
    # withdrawn or killed JTMS unit. An entry without a name is read as before.
    beliefs = [
        b
        for b in (state.get("jtms_beliefs") or {}).values()
        if isinstance(b, dict) and not str(b.get("name") or "").startswith(ATMS_PREFIX)
    ]
    withdrawals = state.get("jtms_counterfactual_withdrawals") or []
    if not beliefs and not withdrawals:
        return ABSENT
    if _jtms_signals(state, _identified_units(state)):
        return DISCRIMINATES
    if withdrawals or any(b.get("valid") is False for b in beliefs):
        return UNDECIDED
    return _verdict_of(b.get("valid") for b in beliefs)


def _fallacy(state: Dict[str, Any]) -> str:
    return DISCRIMINATES if state.get("identified_fallacies") else ABSENT


def _present(key: str) -> Callable[[Dict[str, Any]], str]:
    def read(state: Dict[str, Any]) -> str:
        return UNREAD if state.get(key) else ABSENT

    return read


def _in_frames(leaf_of: str, leaf: str) -> Callable[[Dict[str, Any]], str]:
    """Present when a recorded framework carries ``leaf`` under ``leaf_of``:
    ``formalism_specific`` (the #1648 sidecar) or ``extensions`` (the native
    reasoner leaves), the two channels the act's projectors read."""

    def read(state: Dict[str, Any]) -> str:
        for frame in (state.get("dung_frameworks") or {}).values():
            holder = frame.get(leaf_of) if isinstance(frame, dict) else None
            if isinstance(holder, dict) and holder.get(leaf):
                return UNREAD
        return ABSENT

    return read


def _delp_fol_coverage(state: Dict[str, Any]) -> str:
    """Present when the recorded DeLP program holds a rule line (#3545): the
    projector's own condition for handing the coverage line."""
    rules = [d for d in read_delp_record(state).derivations if d.kind == KIND_RULE]
    return UNREAD if rules else ABSENT


@dataclass(frozen=True)
class Lens:
    name: str
    code: str  # the grid code the lens's surplus falls under
    stems: Tuple[str, ...]  # normalised word stems an act sentence names it by
    verdict: Callable[[Dict[str, Any]], str]


# The stems follow the names the render itself gives each axis
# (``act3_conclusion_plugin``: ``_AXIS_LABELS_FR``, ``_AXIS_CLAIM_MARKERS``,
# ``_ABSENT_DIMENSION_LABELS``, and the finding phrases of the structured
# readers, e.g. « s'appuient sur ce passage » for the bipolar one; the old
# « point d'articulation » stem stays for old cycles). A stem the
# render never prints makes a lens look unrendered: the census on c23b's
# judged texts is the positive control (``tests/unit/scripts/panel``). The
# reverse holds too (#4008): a finding the render prints without a stem makes
# a credit look unnamed — ``PRINTED_FINDINGS`` in
# ``tests/unit/scripts/panel/test_credit_items_4008.py`` reads each finding
# statement against its lens and names the ones no stem names.
#
# #4010, the rules on the stems:
# - A statement stem names a phrase one producer prints, never ordinary prose:
#   « autorité circulaire » (the support cycle), « seule justification » (the
#   JTMS counterfactual), « excluent mutuellement » (the ASPIC+ contested
#   sets) and « rétractation minimale » (the minimal retraction) were added
#   that way. The support pairs (« A » appuie « B ») stay deliberately
#   unnamed — the census says so — because « appuie » is an ordinary verb,
#   which the plugin's own prompt also uses.
# - « solveur sat », « eprover », « prover9 » and « paralogisme » are kept by
#   design: they are ``_AXIS_CLAIM_MARKERS``, the lexicon by which a
#   conclusion ASSERTS an axis, so a credit quoting that assertion is
#   attributed. No producer prints them.
# - Dropped: the three stems of the render's absence tables (no producer
#   prints them), « ranking » (it only ever names identifiers) and « maintien
#   de la vérité » (no producer at all).
#
# #3883 — every collector an act writer runs is followed by a lens here, or is
# listed with its reason in ``tests/unit/scripts/panel/test_credit_census_3883.py``.
# « premier ordre » names ``fol`` too, so a credit quoting the DeLP coverage
# line counts for both. The act writers also see ``local_llm``, which has no
# lens: it is a tier of model, not a method.
LENSES: Tuple[Lens, ...] = (
    Lens(
        "propositional",
        "S1",
        ("propositionnel", "satisfiab", "insatisfiab", "solveur sat"),
        _propositional,
    ),
    Lens(
        "fol",
        "S1",
        ("premier ordre", "fol", "eprover", "prover9", "quantificateur"),
        _fol,
    ),
    Lens("modal", "S1", ("modal",), _modal),
    Lens(
        "dung",
        "S2",
        ("dung", "argumentation abstraite", "extension", "préféré", "preferred"),
        _dung,
    ),
    Lens(
        "delp",
        "S2",
        # The axis label, then the verdict statement's head (#4008).
        (
            "delp",
            "décision dialectique",
            "requêtes défaisables",
            "dialectique défaisable",
            # What the act prints since #4377: the label, then the closing.
            "dans les deux sens",
            "est plus précise",
            "est la plus précise",
        ),
        _delp,
    ),
    Lens(
        "aspic",
        "S2",
        # The axis label, then the contested-sets statement (#4010).
        ("aspic", "argumentation défaisable", "excluent mutuellement"),
        _aspic,
    ),
    Lens(
        "bipolar",
        "S2",
        (
            "bipolaire",
            "relations de soutien",
            "point d'articulation",
            "perdre tout soutien",
            "s'appuient sur ce passage",
            "s'appuie sur ce passage",
            "appuie au moins un autre argument sur le passage qui dit",
            # The support cycle's named figure (#4010).
            "autorité circulaire",
            # A cycle the record shows held by an outside support is stated
            # WITHOUT that figure (#4408, review of #4416): the three forms of
            # ``_cycle_phrase``, which would otherwise read no lens.
            "se soutient lui-même",
            "se soutiennent mutuellement",
            "forment un cycle de soutien",
        ),
        _bipolar,
    ),
    Lens(
        "jtms",
        "S3",
        # « seule justification » is the counterfactual statement (#4010).
        ("jtms", "maintenance des croyances", "seule justification"),
        _jtms,
    ),
    Lens(
        "fallacy", "S3", ("sophisme", "fallacieu", "paralogisme", "taxonomi"), _fallacy
    ),
    Lens(
        "quality",
        "S5",
        (
            "vertu",
            "qualité argumentative",
            "score de qualité",
            "scores de qualité",
            "notation de qualité",
        ),
        _present("argument_quality_scores"),
    ),
    Lens("ranking", "S3", ("classement",), _present("ranking_results")),
    Lens("probabilistic", "S3", ("probabilis",), _present("probabilistic_results")),
    # « rétractation minimale » is the minimal-retraction statement (#4010).
    Lens(
        "belief_revision",
        "S3",
        ("révision des croyances", "belief revision", "rétractation minimale"),
        _present("belief_revision_results"),
    ),
    # #3883 — the axis label, then the finding's own phrase.
    Lens(
        "aba",
        "S2",
        ("aba", "hypothèses et contraires", "dérive des contraires"),
        _in_frames("formalism_specific", "contraries"),
    ),
    Lens(
        "setaf",
        "S2",
        ("setaf", "attaques collectives"),
        _in_frames("formalism_specific", "set_attacks"),
    ),
    Lens(
        "weighted",
        "S2",
        ("cadre pondéré", "force pondérée"),
        _in_frames("formalism_specific", "attack_weights"),
    ),
    Lens(
        "eaf",
        "S2",
        ("croyances épistémiques",),
        _in_frames("formalism_specific", "epistemic_beliefs"),
    ),
    Lens(
        "adf",
        "S2",
        ("acceptation à trois valeurs", "acceptation conditionnelle"),
        _in_frames("extensions", "adf_models"),
    ),
    Lens(
        "delp_fol_coverage",
        "S4",
        ("couverture du premier ordre", "ligne de règle"),
        _delp_fol_coverage,
    ),
    # The vote's origin label and the support band (``cited_units``); not
    # « gouvernance », which is ordinary political prose.
    Lens(
        "governance",
        "S3",
        (
            "vote de la délibération",
            "scrutins",
            "méthode de vote",
            "méthodes de vote",
        ),
        _present("governance_decisions"),
    ),
    # The reading record's coverage label for the debate phase, then the words
    # the third act is told to attribute an exchange with (#4431), and those the
    # older prompts asked for. « dans le débat » alone is ordinary prose.
    Lens(
        "debate",
        "S3",
        (
            "débat contradictoire",
            "dans le débat, l'objection",
            "dans le débat, la réplique",
            "échange de débat",
            "échange du débat",
        ),
        _present("debate_transcripts"),
    ),
    # The claim markers by which a conclusion asserts the axis.
    Lens(
        "counter_arguments",
        "S3",
        ("contre-argument", "contre-argumentation"),
        _present("counter_arguments"),
    ),
)
LENS_NAMES = tuple(lens.name for lens in LENSES)

# The lens each capability of an Act III finding line feeds; ``lens_answers``
# reads it, and ``test_credit_items_4008`` checks every capability is here.
LENS_OF_CAPABILITY = {
    "aba_reasoning": "aba",
    "adf_reasoning": "adf",
    "aspic_plus_reasoning": "aspic",
    "belief_maintenance": "jtms",
    "belief_revision": "belief_revision",
    "bipolar_argumentation": "bipolar",
    "counter_arguments": "counter_arguments",
    "delp_fol_coverage": "delp_fol_coverage",
    "delp_reasoning": "delp",
    "dung": "dung",
    "eaf_reasoning": "eaf",
    "fallacies": "fallacy",
    "fol_reasoning": "fol",
    "formal_fol": "fol",
    "formal_pl": "propositional",
    "quality": "quality",
    "setaf_reasoning": "setaf",
    "weighted_argumentation": "weighted",
}


def _stem_pattern(stem: str) -> "re.Pattern[str]":
    """A stem matches at a word start; a stem of four letters or fewer is a
    whole word (« fol » must not match « folie »), a longer one a prefix
    (« modal » matches « modales »)."""
    norm = c.normalized(stem)[0].strip()
    tail = r"(?![0-9a-zà-ÿ])" if len(norm) <= 4 else ""
    return re.compile(r"(?<![0-9a-zà-ÿ])" + re.escape(norm) + tail)


_PATTERNS = {lens.name: [_stem_pattern(s) for s in lens.stems] for lens in LENSES}


def lenses_named(text: Optional[str]) -> List[str]:
    """The lenses a sentence names, in ``LENSES`` order."""
    norm = c.normalized(text or "")[0]
    return [name for name in LENS_NAMES if any(p.search(norm) for p in _PATTERNS[name])]


# ---------------------------------------------------------------------------
# Recorded artifacts
# ---------------------------------------------------------------------------


def _strings(value: Any) -> Iterable[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)


def act_texts(state: Dict[str, Any]) -> Dict[str, str]:
    """Each act's text: the string itself, or every string leaf joined."""
    return {act: "\n".join(_strings(state.get(act))) for act in c.ACTS}


def pass_identity(directory: Path) -> Tuple[str, int]:
    """``(family, pass number)`` from a judge pass directory's name."""
    match = PASS_DIR.match(Path(directory).name)
    if not match:
        return Path(directory).name, 1
    return match.group("family"), int(match.group("n"))


def iter_surplus_items(
    dirs: Sequence[Path],
) -> Iterable[Tuple[str, int, str, Dict[str, Any]]]:
    """``(family, pass, doc, item)`` for every kept S item of every pass."""
    for directory in dirs:
        family, number = pass_identity(directory)
        for path in sorted(Path(directory).glob("*.json")):
            if path.name == "META.json":
                continue
            row = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(row, dict):
                continue
            doc = str(row.get("opaque_id") or path.stem)
            for item in row.get("kept") or []:
                if isinstance(item, dict) and item.get("code") in SURPLUS_CODES:
                    yield family, number, doc, item


JUDGED_OTHER = "judged_text_outside_acts"


def locate_act(
    acts: Dict[str, str], judged: str, quote: Optional[str]
) -> Optional[str]:
    """The first act whose text carries the quote (``_common.locate``'s rule);
    ``JUDGED_OTHER`` when only the judged text outside the acts carries it."""
    for act in c.ACTS:
        norm, idx = c.normalized(acts.get(act, ""))
        if c.locate(norm, idx, quote) is not None:
            return act
    norm, idx = c.normalized(judged)
    if c.locate(norm, idx, quote) is not None:
        return JUDGED_OTHER
    return None


def judged_text(states_dir: Path, signatures_dir: Path, doc: str) -> str:
    """The text the judge read: the fiche's full-text section, from the same
    producer and the same inputs ``judge_panel.py`` passes (raw state dump and
    signature)."""
    from scripts.dataset.render_campaign_reading_folder import arm_text_from_state

    raw = json.loads(c.state_path(states_dir, doc).read_text(encoding="utf-8"))
    sig_path = Path(signatures_dir) / f"signature_{doc}.json"
    signature = (
        json.loads(sig_path.read_text(encoding="utf-8")) if sig_path.exists() else {}
    )
    return arm_text_from_state(raw, signature)


# ---------------------------------------------------------------------------
# The trace
# ---------------------------------------------------------------------------


def trace(
    states_dir: Path,
    pass_dirs: Sequence[Path],
    signatures_dir: Optional[Path] = None,
    judged: Optional[Dict[str, str]] = None,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, int]]:
    """Item rows, (document, lens) rows, and the passes counted per family.

    ``judged`` maps a document to the text the judge read; by default it is
    rebuilt from the states and ``signatures_dir`` (the cycle's
    ``signatures/`` beside ``states/``)."""
    docs = c.docs_in(states_dir)
    states = {doc: c.load_state(states_dir, doc) for doc in docs}
    acts = {doc: act_texts(state) for doc, state in states.items()}
    if judged is None:
        sig_dir = (
            Path(signatures_dir)
            if signatures_dir
            else Path(states_dir).parent / "signatures"
        )
        judged = {doc: judged_text(states_dir, sig_dir, doc) for doc in docs}

    passes: Dict[str, Set[int]] = defaultdict(set)
    for directory in pass_dirs:
        family, number = pass_identity(directory)
        passes[family].add(number)

    items: List[Dict[str, Any]] = []
    credited: Dict[Tuple[str, str, str], Set[int]] = defaultdict(set)
    for family, number, doc, item in iter_surplus_items(pass_dirs):
        quote = item.get("pipeline_quote")
        named = lenses_named(quote)
        act = locate_act(acts[doc], judged.get(doc, ""), quote) if doc in acts else None
        items.append(
            {
                "kind": "item",
                "family": family,
                "pass": number,
                "doc": doc,
                "code": item.get("code"),
                "lenses": named or [f"{UNNAMED}:{item.get('code')}"],
                "act": act,
                "in_states": doc in acts,
                "pipeline_quote": quote,
            }
        )
        for name in named:
            credited[(family, doc, name)].add(number)

    lens_rows: List[Dict[str, Any]] = []
    for doc in docs:
        state = states[doc]
        named_in_acts = set(lenses_named("\n".join(acts[doc].values())))
        named_in_judged = set(lenses_named(judged.get(doc, "")))
        for lens in LENSES:
            lens_rows.append(
                {
                    "kind": "lens",
                    "doc": doc,
                    "lens": lens.name,
                    "verdict": lens.verdict(state),
                    "rendered": lens.name in named_in_judged,
                    "in_acts": lens.name in named_in_acts,
                    "credited_passes": {
                        family: len(credited.get((family, doc, lens.name), ()))
                        for family in sorted(passes)
                    },
                }
            )
    return (
        items,
        lens_rows,
        {family: len(numbers) for family, numbers in passes.items()},
    )


def ledger(
    items: Sequence[Dict[str, Any]],
    lens_rows: Sequence[Dict[str, Any]],
    passes: Dict[str, int],
) -> Dict[str, Any]:
    """Counts per family and lens, no document identifier, no quote."""
    out: Dict[str, Any] = {}
    docs = sorted({row["doc"] for row in lens_rows})
    for family in sorted(passes):
        lenses: Dict[str, Dict[str, int]] = {}
        for lens in LENS_NAMES:
            rows = [r for r in lens_rows if r["lens"] == lens]
            present = [r for r in rows if r["verdict"] != ABSENT]
            credited = [r for r in present if r["credited_passes"].get(family)]
            latent = [r for r in present if not r["credited_passes"].get(family)]
            counts = Counter(r["verdict"] for r in rows)
            lenses[lens] = {
                "present": len(present),
                **{v: counts.get(v, 0) for v in VERDICTS if v != ABSENT},
                "rendered": sum(1 for r in present if r["rendered"]),
                "in_acts": sum(1 for r in present if r["in_acts"]),
                "credited_docs": len(credited),
                "credited_passes": sum(
                    r["credited_passes"].get(family, 0) for r in rows
                ),
                "latent": len(latent),
                "latent_discriminating": sum(
                    1 for r in latent if r["verdict"] == DISCRIMINATES
                ),
                "latent_rendered": sum(1 for r in latent if r["rendered"]),
            }
        fam_items = [i for i in items if i["family"] == family]
        out[family] = {
            "passes": passes[family],
            "documents": len(docs),
            "surplus_items": len(fam_items),
            "items_by_code": dict(
                sorted(Counter(i["code"] for i in fam_items).items())
            ),
            "items_by_act": dict(
                sorted(
                    Counter(str(i["act"] or "not_located") for i in fam_items).items()
                )
            ),
            "unnamed_by_code": dict(
                sorted(
                    Counter(
                        i["code"]
                        for i in fam_items
                        if i["lenses"][0].startswith(UNNAMED)
                    ).items()
                )
            ),
            "lenses": lenses,
        }
    blob = json.dumps(out, ensure_ascii=False)
    leaked = [doc for doc in docs if doc and doc in blob]
    if leaked:
        raise c.OutputRefused(f"the ledger would carry {len(leaked)} document id(s)")
    return out


def write_ledger(path: Path, tag: str, family_counts: Dict[str, Any]) -> None:
    """Merge one tag's counts into the ledger file, family by family.

    Other tags are kept, and so are the tag's other families: a cycle is
    judged by two families, and the runbook traces them one run each. A run
    replaces only the families it traced (#3882)."""
    data: Dict[str, Any] = {}
    if path.exists():
        data = json.loads(path.read_text(encoding="utf-8"))
    data.setdefault(
        "about",
        "Counts per lens of the judge's surplus credits (#3883); "
        "regenerate with scripts/panel/credit_items.py, see its docstring.",
    )
    data.setdefault("tags", {}).setdefault(tag, {}).update(family_counts)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__.split("\n\n", 1)[0],
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--states-dir", type=Path, required=True)
    parser.add_argument(
        "--signatures-dir",
        type=Path,
        help="the cycle's signatures (default: beside --states-dir)",
    )
    parser.add_argument(
        "--pass-dir",
        type=Path,
        nargs="+",
        required=True,
        help="judge PASS directories, any family, any number",
    )
    parser.add_argument(
        "--out",
        type=Path,
        required=True,
        help="jsonl of the item and lens rows (gitignored: it carries quotes)",
    )
    parser.add_argument("--ledger", type=Path, help="tracked counts file to merge into")
    parser.add_argument("--tag", help="cycle tag the ledger entry is filed under")
    args = parser.parse_args(argv)
    if args.ledger and not args.tag:
        parser.error("--ledger needs --tag")
    if not c.docs_in(args.states_dir):
        print(f"no recorded state under {args.states_dir}", file=sys.stderr)
        return 2
    missing = [str(d) for d in args.pass_dir if not Path(d).is_dir()]
    if missing:
        print(f"pass directory absent: {missing}", file=sys.stderr)
        return 2
    c.ensure_gitignored(args.out)

    items, lens_rows, passes = trace(
        args.states_dir, args.pass_dir, args.signatures_dir
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        "\n".join(json.dumps(row, ensure_ascii=False) for row in [*items, *lens_rows]),
        encoding="utf-8",
    )
    counts = ledger(items, lens_rows, passes)
    print(f"surplus items: {len(items)} over {len(passes)} family(ies) -> {args.out}")
    for family, block in counts.items():
        print(
            f"[{family}] passes={block['passes']} documents={block['documents']} "
            f"by_code={block['items_by_code']} by_act={block['items_by_act']} "
            f"unnamed={block['unnamed_by_code']}"
        )
        print(
            "  lens            present disc cons undec rendered in_acts credited_docs passes latent latent_disc"
        )
        for lens, row in block["lenses"].items():
            if not row["present"]:
                continue
            print(
                f"  {lens:<15} {row['present']:>7} {row[DISCRIMINATES]:>4} "
                f"{row[CONSISTENT_ONLY]:>4} {row[UNDECIDED]:>5} {row['rendered']:>8} {row['in_acts']:>7} "
                f"{row['credited_docs']:>13} {row['credited_passes']:>6} {row['latent']:>6} "
                f"{row['latent_discriminating']:>11}"
            )
    if args.ledger:
        write_ledger(args.ledger, args.tag, counts)
        print(f"ledger: {args.tag} -> {args.ledger}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
