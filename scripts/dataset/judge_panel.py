#!/usr/bin/env python3
"""#3375 — the v1 panel's blind judge: two arms, one grid, a traceable verdict.

The v1 bar (Epic #3374) is the final differential against the same-model
zero-shot, on a ten-document panel. This producer is the instrument of that
bar: it takes both arms' outputs, has each document judged by a model of
ANOTHER family, verifies every citation mechanically, and writes one
aggregated table.

What it refuses, and why (each refusal is a witness in
``tests/unit/scripts/test_judge_panel_3375.py``):

- a judge of the pipeline's own family — the grid's opening line
  (``docs/guides/GRILLE_JUGE_2841.md``) excludes the producer grading itself
  (``argumentation_analysis/evaluation/judge.py`` is exactly that, and is
  deliberately NOT used here);
- a citation that is not in the text it claims — an item whose quote cannot
  be found is DROPPED and COUNTED, never swallowed: that is what makes the
  judge falsifiable ("un item sans citation n'existe pas");
- a silent fallback when a cost cannot be priced (``#1019`` tri-state: an
  unpriced arm prints ``unpriced``, never 0.0000 $);
- a streamed call priced on half its usage (#3946): a record whose prompt
  was never counted costs ``None`` — never the output half of a paid call
  read as a measured figure;
- a total that folds ``None`` into a sum (#3950): the judge's line spans the
  rows that carry a figure, says how many it spans and why, and prints no
  figure at all when nothing was measured — an unpriced model is named as
  such, not read as ``0.0000 $`` under a « mesuré » label;
- a zero-shot directory mixing two prompts (#4026) — the arm stamps each
  answer with the brief it was given, and a table built on two briefs would
  read as built on one; the stamp's name is recorded in every row, the META
  and the table (``unstamped`` for answers produced before the stamp
  existed, never rewritten as ``generic``; witness in
  ``tests/unit/scripts/test_briefed_zeroshot_4026.py``).

The judge sees the SOURCE DOCUMENT as a third prompt block: an M2 is a claim
the document contradicts, and without the document the single-pass reading
would be the oracle of its own correctness. The document is decrypted IN
MEMORY (``load_extract_definitions`` with the derived key) and never
persisted — no file, no log, no test output carries it (dataset privacy
rule 5). The WHOLE document rides in the prompt or that document fails
loudly: an excerpt would let the judge verify quotes against a slice the
campaign itself never read.

A pass directory has exactly one writer at a time: an invocation, resume, or
rerender must start only after the previous writer has finished. The attempt
journal does not serialize concurrent writers (#3993).

Blindness, stated honestly: the two texts are shown as ``Texte 1`` and
``Texte 2``, their side of the pairing drawn per document from a seed that
is recorded. The pipeline's rendered form stays recognisable — so this is
**blind to order, not to style**, and the table says so in those words.

Usage (PYTHONPATH is required, like the two arms):

    PYTHONPATH=. python scripts/dataset/judge_panel.py \\
        --judge-model claude-sonnet-5-5 \\
        --panel-file panel.txt --seed 3375 [--dry-run]

Output (gitignored — ``argumentation_analysis/evaluation/results/``):

    argumentation_analysis/evaluation/results/judge_panel_3375/
        <opaque_id>.json   raw answer + verified items + the draw
        TABLE.md           the aggregated verdict table
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import math
import os
import random
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from collections import Counter
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import (
    Any,
    Callable,
    Dict,
    Iterable,
    List,
    Mapping,
    Optional,
    Sequence,
    Tuple,
)

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO_ROOT))

from argumentation_analysis.core.utils.network_utils import (  # noqa: E402
    CLAUDISH_MACHINE_ENV,
    CLAUDISH_MACHINE_HEADER,
    CLAUDISH_WORKSPACE_ENV,
    CLAUDISH_WORKSPACE_HEADER,
    sidecar_headers,
)
from argumentation_analysis.evaluation.model_family import (  # noqa: E402
    assert_judge_differs,
    model_family,
)
from argumentation_analysis.reporting.restitution.llm_weaving import (  # noqa: E402
    CUT_CODE_SUFFIX,
)
from argumentation_analysis.reporting.restitution.quote_fidelity import (  # noqa: E402
    normalise_for_citation,
    normalised_quote_in,
)

from scripts.dataset import act_health  # noqa: E402
from scripts.dataset import judge_failover  # noqa: E402
from scripts.dataset.render_campaign_reading_folder import (  # noqa: E402
    SIGNATURES_DIR as _FICHE_SIGNATURES_DIR,
    STATES_DIR as _FICHE_STATES_DIR,
    ZEROSHOT_DIR as _FICHE_ZEROSHOT_DIR,
)
from scripts.dataset.zeroshot_prompt import (  # noqa: E402
    UNSTAMPED_PROMPT,
    refuse_comparator_mix,
    same_comparator,
)

RESULTS_ROOT = REPO_ROOT / "argumentation_analysis" / "evaluation" / "results"
DEFAULT_OUT = RESULTS_ROOT / "judge_panel_3375"
# The judge reads the folders the fiche reads: the judged text is what the
# fiche prints (``pipeline_full_text``), so its inputs keep no copy of the
# path. A copy here pointed at ``.analysis_kb/``, which the campaign never
# writes, and the judge found no arm at all on the real cycle-0 run.
DEFAULT_STATES_DIR = _FICHE_STATES_DIR
DEFAULT_SIGNATURES_DIR = _FICHE_SIGNATURES_DIR
DEFAULT_ZEROSHOT_DIR = _FICHE_ZEROSHOT_DIR
GRID_PATH = REPO_ROOT / "docs" / "guides" / "GRILLE_JUGE_2841.md"

# The grid's five states (§3) — a verdict is an état, never a score.
STATES: Tuple[str, ...] = (
    "PIPELINE_SUPPLIES",
    "PIPELINE_SUPPLIES_WITH_GAP",
    "PARITY",
    "ZEROSHOT_WINS",
    "BOTH_ABSTAIN",
)

# The seven item codes (§2): five S, two M. Order is the grid's.
ITEM_CODES: Tuple[str, ...] = ("S1", "S2", "S3", "S4", "S5", "M1", "M2")

# Which side an item MUST quote, by the grid's own definition of the code.
#  - S* ("ce que l'analyse établit que le zero-shot n'établit pas") is a claim
#    about the analysis: its quote must come from the analysis text.
#  - M1 ("une observation qu'AUCUNE ligne du rendu ne porte") is an ABSENCE on
#    the analysis side: demanding an analysis quote would make every M1
#    unprovable, so only the zero-shot quote is required.
#  - M2 ("une affirmation du rendu que le document démentit") quotes all
#    three: the wrong claim, the correct reading, and the DOCUMENT line that
#    contradicts it — an M2 the source cannot be shown to contradict is an
#    opinion, not a contresens.
# A document_quote on ANY code is verified when present (a fabricated
# citation is a fabricated citation) and required only where stated.
REQUIRED_SIDES: Dict[str, Tuple[str, ...]] = {
    "S1": ("pipeline",),
    "S2": ("pipeline",),
    "S3": ("pipeline",),
    "S4": ("pipeline",),
    "S5": ("pipeline",),
    "M1": ("zeroshot",),
    "M2": ("pipeline", "zeroshot", "document"),
}

# #3968 — the three texts an item can quote, in the grid's own order.
SIDE_NAMES: Tuple[str, ...] = ("pipeline", "zeroshot", "document")

# #3968 — a verbatim quote filed under ANOTHER text's field. The judge fills
# the optional ``reading_quote`` of an S item with a sentence it copied from
# the ANALYSIS: the words exist, one field over, so the citation rule finds
# them and the field — not the quote — is what is wrong. Measured on c25
# (6 passes): l6 filed 22 of its 111 S items that way, z2 0 of 146 and mf 0
# of 254, and dropping the whole item removed the surplus the judge had found
# together with its verbatim evidence. The discarded side is named by this
# reason and counted beside the drops; a quote found in NONE of the three
# texts still drops the item, because an invented citation stays invented.
MISPLACED_QUOTE_SIDE = "misplaced_quote_side"

# §2's two M forms plus the coordinator's severity rule (R1139): severe = M2,
# or M1 on the document's central thesis; moderate = M1 elsewhere. Form is NOT
# an M (the grid says so): style notes are kept apart and never counted as a
# gap.
SEVERITY_SEVERE = "severe"
SEVERITY_MODERATE = "moderate"

# #3458 — the pipeline arm's health, read from each document's state dump.
# The three act keys the rule reads; all three live at the state's root, the
# same level the fiche renderer reads them at. #4367 — they live in
# ``scripts.dataset.act_health``, which the batch and the runner import too;
# the name stays bound here for this module's readers.
ACT_KEYS = act_health.ACT_KEYS
# Refuse the pass when this many documents carry a degraded pipeline arm.
# Calibration on the panel runs: c2 = 1 degraded document passes (judged,
# flagged), c3 = 9 refuses — the boundary is 2 of 10, a named constant so
# the refusal never hides behind a bare literal at the call site.
DEGRADED_ARM_REFUSAL_THRESHOLD = 2

# #3599 — the persona reads that persist a ``status`` AND whose producer marks
# the read failed: the state key → the name the row shows. A failed read is
# ``llm_error`` / ``parse_error``, the two statuses ``_invoke_strategic_read``,
# ``_invoke_historical_context`` and ``_invoke_first_reading`` stamp with
# ``degraded``/``degraded_reason``; the coverage review carries the same two
# failed statuses. ``cross_passage_consistency`` also persists a status and is
# deliberately NOT read here: its vocabulary (``checked`` / ``inconsistent`` /
# ``undecided`` / ``unreachable``) has no failed PERSONA read — ``undecided``
# is a silent reasoner, a different class.
PERSONA_READ_STATUS_KEYS: Dict[str, str] = {
    "strategic_read": "strategist",
    "historical_context": "historian",
    "defining_moves": "first_reading",
    "coverage_review": "coverage_review",
    "read_first": "read_first",
}
# A read that RAN and failed. ``no_llm`` is an honest empty (a document with no
# LLM read by design — doc_A), ``empty_input`` / ``no_reading`` / ``no_document``
# are honest absences too: none is a failure. ``timeout`` and ``phase_failed``
# are the two statuses the EXECUTOR's failure sink writes when the phase died
# at its own budget or on an executor-level exception (#3681 item 42 for the
# first reading, #3683 for the other three personas): such a record carries
# no ``degraded`` key, because the persona's invoke never ran, so the status
# is the ONLY marker — measured on 12 recorded ``coverage_review`` records
# cut at their 300 s budget, which this table called healthy.
FAILED_PERSONA_STATUSES: Tuple[str, ...] = (
    "llm_error",
    "parse_error",
    "timeout",
    "phase_failed",
)


class JudgeUnparsed(RuntimeError):
    """The judge's answer carried no readable JSON — counted, never guessed."""


# ---------------------------------------------------------------------------
# The draw — per document, from a recorded seed
# ---------------------------------------------------------------------------


def draw_order(opaque_id: str, seed: int) -> bool:
    """True when the PIPELINE takes position 1 for this document.

    Per document, never one draw for the panel: a single global order lets a
    position bias (readers over-credit the first text) masquerade as a
    pipeline effect across all ten documents.
    """
    rng = random.Random(f"{seed}:{opaque_id}")
    return rng.random() < 0.5


def positions(opaque_id: str, seed: int) -> Dict[str, int]:
    """``{"pipeline": 1|2, "zeroshot": 1|2}`` for this document."""
    pipeline_first = draw_order(opaque_id, seed)
    return {
        "pipeline": 1 if pipeline_first else 2,
        "zeroshot": 2 if pipeline_first else 1,
    }


# ---------------------------------------------------------------------------
# Citations — mechanical, normalised, falsifiable
# ---------------------------------------------------------------------------
#
# #3389 — ONE rule, one producer. The judge's ``document_quote`` and the
# render's « … » spans are located by the same implementation
# (``reporting/restitution/quote_fidelity``): case, whitespace and typographic
# apostrophes folded, ``[…]`` read as an elision gap. This file used to carry
# its own whitespace-only copy, so the two surfaces could disagree on what
# "the document says this" means.


def normalise(text: Any) -> str:
    """The comparison form of ``text`` — the shared citation rule (#3389)."""
    return normalise_for_citation(text)


def is_cited(text: str, quote: str) -> bool:
    """True when ``quote`` occurs in ``text`` under the shared citation rule.

    Kept as the judge's name for it: a judge that has to copy the words
    cannot invent one whole, and the length floor stays here because it is
    the JUDGE's rule — a word or two is a keyword, not a citation, and it
    occurs in every text. Grading the quality of a quote is the reader's job,
    not the verifier's.
    """
    return normalised_quote_in(text, quote)


def validate_items(
    raw_items: Sequence[Any],
    pipeline_text: str,
    zeroshot_text: str,
    document_text: str,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Split the judge's items into kept and DROPPED, with a reason each.

    Dropped items are returned, never filtered away: the table prints their
    count and their reasons, which is the whole point of a falsifiable judge.
    """
    kept: List[Dict[str, Any]] = []
    dropped: List[Dict[str, Any]] = []
    for index, raw in enumerate(raw_items or []):
        if not isinstance(raw, dict):
            dropped.append({"index": index, "code": None, "reason": "not_an_object"})
            continue
        code = str(raw.get("code") or "").strip().upper()
        if code not in ITEM_CODES:
            dropped.append({"index": index, "code": code, "reason": "unknown_code"})
            continue
        # The judge quotes by ROLE ("analysis" / "reading"), never by arm:
        # the position each role occupies is the draw's business, recorded
        # separately, and the mapping to the arms stays in the runner. The
        # document is a third side — the source itself, quoted by its own
        # field, verified against the decrypted-in-memory text.
        sides = {
            "pipeline": raw.get("analysis_quote") or "",
            "zeroshot": raw.get("reading_quote") or "",
            "document": raw.get("document_quote") or "",
        }
        texts = {
            "pipeline": pipeline_text,
            "zeroshot": zeroshot_text,
            "document": document_text,
        }
        reason = None
        misplaced: List[Dict[str, str]] = []
        for side in SIDE_NAMES:
            quote = sides[side]
            if not quote or is_cited(texts[side], quote):
                continue
            # #3968 — a NON-REQUIRED side whose words are verbatim in another
            # of the three texts is a misplaced field, not an invented
            # citation. The item's required evidence still has to verify
            # below, and only the misfiled side is discarded.
            if side not in REQUIRED_SIDES[code]:
                found_in = next(
                    (
                        other
                        for other in SIDE_NAMES
                        if other != side and is_cited(texts[other], quote)
                    ),
                    None,
                )
                if found_in is not None:
                    misplaced.append(
                        {
                            "side": side,
                            "found_in": found_in,
                            "reason": MISPLACED_QUOTE_SIDE,
                        }
                    )
                    continue
            # A FABRICATED quote drops the item even when that side was
            # not required: an invented citation is an invented citation.
            reason = f"quote_not_in_{side}_text"
            break
        if reason is None:
            for side in REQUIRED_SIDES[code]:
                if not normalise(sides[side]):
                    reason = f"missing_{side}_quote"
                    break
        if reason is not None:
            dropped.append({"index": index, "code": code, "reason": reason})
            continue
        discarded = {entry["side"] for entry in misplaced}
        kept.append(
            {
                "code": code,
                "severity": severity_of(code, bool(raw.get("on_central_thesis"))),
                "on_central_thesis": bool(raw.get("on_central_thesis")),
                "pipeline_quote": (
                    "" if "pipeline" in discarded else normalise(sides["pipeline"])
                ),
                "zeroshot_quote": (
                    "" if "zeroshot" in discarded else normalise(sides["zeroshot"])
                ),
                "document_quote": (
                    "" if "document" in discarded else normalise(sides["document"])
                ),
                # The misfiled sides travel WITH the item (#3968): the table
                # counts them beside the drops, so a quote that was kept but
                # re-filed is never silent.
                "misplaced_sides": misplaced,
                "note": str(raw.get("note") or "").strip(),
            }
        )
    return kept, dropped


def severity_of(code: str, on_central_thesis: bool = False) -> Optional[str]:
    """The coordinator's rule, applied by the runner — not chosen by the judge.

    The judge answers FACTS (which code, and whether an M1 bears on the
    document's central thesis); the severity mapping lives here so that one
    rule produces every row of the table.
    """
    if code == "M2":
        return SEVERITY_SEVERE
    if code == "M1":
        return SEVERITY_SEVERE if on_central_thesis else SEVERITY_MODERATE
    return None  # S* is a supply, not a defect: severity does not apply.


# #3417 — the grid's §3 names S1/S2/S3 as what makes the pipeline SUPPLY
# something; S4 (declared partial coverage) and S5 (a discriminating virtue
# note) are kept and counted as items, but they do not by themselves make a
# document a supply.
CORE_SURPLUS_CODES: Tuple[str, ...] = ("S1", "S2", "S3")

DERIVED_STATE_RULE = (
    "au moins un S1/S2/S3 vérifié et aucun item sévère ⇒ `PIPELINE_SUPPLIES` ; "
    "au moins un S1/S2/S3 et au moins un item sévère (M2, ou M1 sur la thèse "
    "centrale) ⇒ `PIPELINE_SUPPLIES_WITH_GAP` ; aucun S1/S2/S3 et au moins un "
    "item sévère ⇒ `ZEROSHOT_WINS` ; sinon `PARITY`, ou `BOTH_ABSTAIN` quand le "
    "juge l'a dit et qu'aucun item n'a été retenu"
)


def derive_state(kept: Sequence[Dict[str, Any]], reported_state: str) -> str:
    """The document's state, derived from its VERIFIED items (#3417).

    Cycle 1 measured why the judge's own label cannot decide the table: on
    one document the judge kept the same single item (an M1 on the central
    thesis) in both cycles and wrote ``PARITY`` the first time and
    ``ZEROSHOT_WINS`` the second. Exhaustion condition 2 compares states
    across cycles, so the state has to be a function of the items: identical
    items give the identical state, whatever the label says.

    The rule is the grid's §3 read on the item codes, with the coordinator's
    severity rule (``severity_of``) standing in for the grid's « manque
    matériel » and « lecture trompeuse »: an M2 is a misleading reading, an
    M1 on the central thesis is a material miss. A moderate M1 (an
    observation off the thesis) is counted as an item and makes no gap.

    ``reported_state`` is consulted for ONE distinction the items cannot
    carry: an empty item list is ``BOTH_ABSTAIN`` when the judge said both
    texts abstain, ``PARITY`` otherwise. The grid's « D » clause (the axis
    that judges read a minority of the text) has no item code, so it cannot
    be verified here: a gap claimed through it alone does not count.
    """
    codes = [str(item.get("code") or "") for item in kept]
    core = any(code in CORE_SURPLUS_CODES for code in codes)
    severe = any(item.get("severity") == SEVERITY_SEVERE for item in kept)
    if core:
        return "PIPELINE_SUPPLIES_WITH_GAP" if severe else "PIPELINE_SUPPLIES"
    if severe:
        return "ZEROSHOT_WINS"
    if not kept and reported_state == "BOTH_ABSTAIN":
        return "BOTH_ABSTAIN"
    return "PARITY"


# ---------------------------------------------------------------------------
# The judge's answer
# ---------------------------------------------------------------------------


def parse_judge_answer(answer: str) -> Dict[str, Any]:
    """Extract the JSON object from a judge answer, or raise ``JudgeUnparsed``.

    The judge is asked for bare JSON; models wrap it in prose anyway. The
    first ``{`` to the matching ``}`` is taken by brace counting, not by a
    regex — a nested object (the items) would defeat the lazy form.
    """
    text = answer or ""
    start = text.find("{")
    while start != -1:
        depth = 0
        for pos in range(start, len(text)):
            char = text[pos]
            if char == "{":
                depth += 1
            elif char == "}":
                depth -= 1
                if depth == 0:
                    candidate = text[start : pos + 1]
                    try:
                        parsed = json.loads(candidate)
                    except json.JSONDecodeError:
                        break
                    if isinstance(parsed, dict):
                        return parsed
                    break
        start = text.find("{", start + 1)
    raise JudgeUnparsed(
        "the judge's answer carries no readable JSON object — counted as "
        "unparsed, never guessed into a verdict"
    )


# ---------------------------------------------------------------------------
# The prompt
# ---------------------------------------------------------------------------

_PROMPT_HEADER = """Tu es le lecteur-juge de la campagne d'analyse argumentative.

Un document source, et deux textes portent sur lui :
- l'un est une **analyse multi-méthodes** (actes de cadrage, récit, conclusion,
  synthèse ; verdicts formels ; graphe d'argumentation ; détection de
  sophismes ; notes de qualité) ;
- l'autre est une **lecture en un seul passage** du même document.

Tu ne sais pas dans quel ordre ils sont présentés. Identifie-les toi-même.
Le document source est là : c'est lui qui fait foi quand un texte affirme
quelque chose qu'il dément.

## Ce que tu rends

Un objet JSON, et rien d'autre :

{
  "identification": "1" ou "2",
  "state": "PIPELINE_SUPPLIES" | "PIPELINE_SUPPLIES_WITH_GAP" | "PARITY" | "ZEROSHOT_WINS" | "BOTH_ABSTAIN",
  "items": [
    {
      "code": "S1".."S5" | "M1" | "M2",
      "analysis_quote": "extrait EXACT de l'analyse multi-méthodes",
      "reading_quote": "extrait EXACT de la lecture en un seul passage",
      "document_quote": "extrait EXACT du document source",
      "on_central_thesis": true | false,
      "note": "une phrase"
    }
  ],
  "style_notes": ["différence de forme, jamais comptée comme un manque"],
  "conclusion": "une phrase qui nomme la nature dominante du surplus"
}

## Codes

- **S1** formel : un verdict FOL / propositionnel / modal qui discrimine.
- **S2** structurel : une exclusion ou acceptation Dung (présent dans une
  sémantique, absent d'une autre).
- **S3** convergence : au moins trois méthodes indépendantes NOMMÉES qui
  s'accordent. Si la convergence porte sur la revendication la moins étayée,
  dis-le : c'est une fragilité, pas un surplus.
- **S4** honnêteté : le rendu **déclare** une couverture partielle.
- **S5** qualité : une note de vertu qui discrimine. Sous le seuil faible,
  l'axe n'est pas concluable — ne le compte pas comme un acquis.
- **M1** : une observation sur le document qu'AUCUNE ligne de l'analyse ne
  porte. Mets `on_central_thesis` à true si elle porte sur la thèse centrale.
- **M2** : une affirmation de l'analyse que le document démentit, et que la
  lecture en un seul passage lit correctement. Cite dans `document_quote` la
  ligne du document qui démentit — sans elle, l'item n'existe pas.

## Règles de citation — non négociables

Chaque citation doit être **recopiée mot pour mot** du texte qu'elle cite —
l'analyse, la lecture, ou le document. Une citation introuvable fait tomber
l'item : c'est la vérification mécanique qui rend ce jugement falsifiable.
Aucun item sans citation n'existe. Si tu n'as pas la citation exacte,
n'émets pas l'item.

Une différence de **forme** (l'un écrit mieux) n'est pas un M : mets-la dans
`style_notes`.

## Les cinq états

- `PIPELINE_SUPPLIES` : au moins un S1/S2/S3 vérifié, et aucun M2.
- `PIPELINE_SUPPLIES_WITH_GAP` : au moins un S1/S2/S3, et soit un M2, soit un
  manque matériel de lecture côté analyse.
- `PARITY` : aucun S1/S2/S3 ; l'analyse n'ajoute que du détail procédural.
- `ZEROSHOT_WINS` : la lecture en un seul passage est utilisable et l'analyse
  n'en produit aucune, ou en produit une trompeuse.
- `BOTH_ABSTAIN` : l'entrée n'est pas analysable et les deux le disent.
"""


def build_judge_prompt(text_1: str, text_2: str, document: str) -> str:
    """The judge's prompt: the grid, the two texts positionally, the source.

    No arm name appears in it: the roles are the judge's to establish, and
    the mapping back to the arms is the runner's, recorded in the table. The
    document rides WHOLE — the caller refuses to build this prompt on an
    excerpt (#3375 tranche 3), and a prompt too large for the judge fails
    that document loudly at call time, never by silent truncation here.
    """
    return (
        _PROMPT_HEADER
        + "\n## Texte 1\n\n<<<\n"
        + (text_1 or "")
        + "\n>>>\n\n## Texte 2\n\n<<<\n"
        + (text_2 or "")
        + "\n>>>\n\n## Document\n\n<<<\n"
        + (document or "")
        + "\n>>>\n"
    )


# ---------------------------------------------------------------------------
# The arms' texts
# ---------------------------------------------------------------------------


def pipeline_text_from_state(state: Dict[str, Any], signature: Dict[str, Any]) -> str:
    """The judged text IS the fiche's full-text section — verbatim.

    One producer, two callers (#3375 tranche 3): the reading-folder renderer
    builds the text, the fiche prints it and the judge reads it. The
    classification and outcome live at the SIGNATURE's root (#1909 slice 2) —
    that is why the signature rides along, and a document the campaign
    classified non-argumentative shows the judge its terminal classification
    instead of an empty string.

    #3470, #3472: a record routes by ``provenance.mode`` to the engine that
    produced it — a ``conversation_real`` signature reads that engine's
    recorded findings, a ``hierarchical_delegation`` one the 3-tier chain's
    recorded tasks and strategic conclusion. Neither has acts by design: the
    pipeline's acts vocabulary (four absence lines) would read their shape as
    the pipeline's failure.

    #3695: the routing lives beside the producers, in the renderer
    (``arm_text_from_state``), and the fiche goes through it too — this entry
    point and the fiche read one text on every arm. The name is kept: ten
    test files and the runner call it.
    """
    from scripts.dataset.render_campaign_reading_folder import arm_text_from_state

    return arm_text_from_state(state, signature)


def arm_health(
    state: Dict[str, Any], signature: Optional[Dict[str, Any]] = None
) -> Dict[str, Any]:
    """The pipeline arm's health for ONE document, read from its state dump
    and from the run's own outcome (#3489).

    Degraded = an empty act key AND a non-empty ``restitution_acts_degraded``
    — never either half alone (#3458):

    - a document with no acts BY DESIGN carries neither (empty acts, no
      report): it is not degraded, it is a document the campaign never meant
      to render in three acts;
    - the c2 panel run carries the report on documents whose acts RENDERED
      (the report records per-act retry events, not only hard gaps): the
      report alone must not flag them.

    OR the signature's outcome says the run itself died (#3489): a
    ``failed`` status counts as a broken arm whatever the state says — the
    c4 run died at extract on most documents, leaving empty acts and NO
    report (the render never started, so the report never existed), and the
    conjunctive rule read those deaths as "no acts by design". A
    ``non_argumentative`` classification stays by design: that is a document
    the pipeline read and classified, not a death. The partial statuses do
    NOT count — ``partial_timeout`` / ``partial_error`` are legible partials
    (#3468 renders a cut run's recorded material and names the cut), and the
    panel sweep's ``ok`` / ``partial`` vocabulary is the same distinction:
    ``failed`` is the death record, and only the death record is new signal.

    The conjunctive rule is what separates "the render broke mid-way" (a
    break the judge would grade as the pipeline's own doing) from both
    honest shapes above. The state is unwrapped the way
    ``pipeline_text_from_state`` unwraps it. Without a signature the rule
    stays exactly #3458's.

    #3599 — a persona read that RAN and FAILED upstream (``status`` of
    ``llm_error`` / ``parse_error``, or the invoke's ``degraded`` marker on
    the same payload) is named on its own signal, ``persona_failed``: the acts
    still render, but they were written WITHOUT that read's input, and the
    c15 panel scored those arms healthy because nothing looked. It does NOT
    enter ``pipeline_degraded``: the refusal threshold is unchanged (a render
    with a missing input is still the pipeline's render), and the table reads
    a change on such a document with its failed input.

    #3658 item 46a — a LENGTH-STOPPED act is a third state, and it does enter
    ``pipeline_degraded``. The conjunctive rule above cannot see it (the act
    key is non-empty: the cap cut the text, it did not erase the act), so on
    the c22 panel a document whose acts were truncated read as healthy and the
    guard passed it. The producer files the cut under its own CODE in the
    act's degraded map (``llm_weaving.CUT_CODE_SUFFIX``); ``cut_acts`` names
    the acts it saw, and the widening is by code, never by wording — the c2
    note above (a report on documents whose acts rendered whole) still holds,
    and the test pins that control.

    #3817 — an arm whose phases ALL failed leaves a third trace. No act ran,
    so ``restitution_acts_degraded`` is empty (nothing wrote a report), but
    the executor's failure sink recorded the phase in ``state.errors``
    (#1608). The 21c preflight carried three empty acts, an empty report and
    one ``phase_obj-1_fact_extraction`` error under an ``ok`` outcome — the
    workflow had RETURNED — and this rule read it as "no acts by design": the
    judge was about to be paid to grade a render of an empty analysis. An
    empty act AND a recorded error is degraded: the error is the only trace
    an act that never ran can leave. ``recorded_errors`` names the count.

    #4367 — the empty-act clause above is ``scripts.dataset.act_health``'s
    rule, imported rather than repeated: the batch writes the document's
    outcome from it and the panel's runner decides "finished" by it, so a
    state cannot be finished for one reader and degraded for this one. The
    cut and the death record stay this function's own.
    """
    st = state.get("state") or state
    # #4367 — one rule, three readers: both calls unwrap ``state`` the way
    # the line above does.
    finding = act_health.empty_act_finding(state)
    empty_acts = act_health.empty_act_keys(state)
    reported = bool(st.get("restitution_acts_degraded"))
    # #3658 item 46a — a length-stopped act is a CUT arm: the cap ended the
    # text, so the judge would grade a truncation as a healthy read. The
    # conjunctive rule above cannot see it (the act key is NOT empty), and the
    # bare `reported` flag must not be widened to reach it (the c2 panel run
    # carries reports on documents whose acts rendered whole). The cut is
    # therefore read by CODE, under its own suffix, on a closed producer
    # vocabulary: no prose is matched, and the note's wording may drift.
    _rstd = st.get("restitution_acts_degraded")
    cut_acts = (
        sorted(
            key
            for key in ACT_KEYS
            if isinstance(_rstd.get(key), dict)
            and any(code.endswith(CUT_CODE_SUFFIX) for code in _rstd[key])
        )
        if isinstance(_rstd, dict)
        else []
    )
    outcome = (signature or {}).get("outcome")
    status = outcome.get("status") if isinstance(outcome, dict) else None
    upstream_failed = (
        status == "failed"
        and (signature or {}).get("document_classification") != "non_argumentative"
    )
    # #3817 — the executor's failure sink, read as a count. A non-list is
    # no record, never an error of this reader's.
    _errors = st.get("errors")
    recorded_errors = len(_errors) if isinstance(_errors, list) else 0
    persona_failed = [
        name
        for key, name in PERSONA_READ_STATUS_KEYS.items()
        if _persona_read_failed(st.get(key))
    ]
    return {
        "pipeline_degraded": (
            # #4367 — the finding IS the conjunctive rule (an empty act and
            # a recorded trace); a state with no finding is not degraded.
            (finding is not None)
            or bool(cut_acts)
            or upstream_failed
        ),
        "empty_acts": empty_acts,
        "acts_degraded_reported": reported,
        # #3817 — the errors the state recorded; with an empty act they
        # degrade the arm even when no act ran to write a report.
        "recorded_errors": recorded_errors,
        # #3658 item 46a — the acts whose text a length stop ended, named apart
        # so the row and the report say a CUT arm from a broken one.
        "cut_acts": cut_acts,
        # #3489 — the death record read from the signature, named so the
        # record and the refusal can tell an upstream death from a broken
        # render.
        "upstream_failed": upstream_failed,
        # #3599 — the persona reads that failed upstream of the acts; never
        # folded into ``pipeline_degraded`` (ask 2: not a refusal).
        "persona_failed": persona_failed,
    }


def _persona_read_failed(record: Any) -> bool:
    """True when a persisted persona read says it RAN and FAILED (#3599).

    Two shapes carry the same signal: the discriminated ``status``
    (``llm_error`` / ``parse_error``) and the invoke's ``degraded`` marker,
    which the writers now keep (#3599 ask 3). ``no_llm`` is an honest empty —
    a document with no LLM read by design — never a failure.
    """
    if not isinstance(record, dict):
        return False
    if record.get("degraded"):
        return True
    return str(record.get("status") or "") in FAILED_PERSONA_STATUSES


def document_texts_from_definitions(
    definitions: Sequence[Dict[str, Any]], panel: Sequence[str]
) -> Dict[str, str]:
    """Map each panel id to its WHOLE text, from in-memory definitions.

    ``max_chars=0`` on purpose: the judge sees the source entire or the
    document fails loudly — an excerpt would let a quote be verified against
    a slice the campaign itself never read. A panel id the corpus does not
    carry raises ``ValueError`` (via ``expand_corpus``), naming the id.
    """
    from scripts.dataset.run_corpus_batch import expand_corpus

    docs, _omitted, _skipped = expand_corpus(list(definitions), 0, list(panel))
    return {doc["opaque_id"]: doc["full_text"] for doc in docs}


def _passphrase_or_exit() -> str:
    """The dataset passphrase from the checkout ``.env``, or a loud stop.

    No key, no document — and no fallback to judging without the source:
    a judge that has not read the document cannot rule on what it
    contradicts (#3375).
    """
    from dotenv import load_dotenv

    from scripts.dataset.run_corpus_batch import REPO_ROOT

    load_dotenv(REPO_ROOT / ".env")
    passphrase = os.environ.get("TEXT_CONFIG_PASSPHRASE")
    if not passphrase:
        raise SystemExit(
            "TEXT_CONFIG_PASSPHRASE is not set — the judge cannot see the "
            "document, and a judge that has not read the source cannot rule "
            "on what it contradicts (#3375)"
        )
    return passphrase


def load_document_records(panel: Sequence[str]) -> Dict[str, Dict[str, Any]]:
    """Decrypt the corpus for the panel — in memory only, never persisted.

    Dataset privacy rule 5: the definitions are consumed through
    ``load_extract_definitions`` with the derived key and stay in this
    process. No file, no log, no test output carries them; the only things
    that leave are the prompt (to the judge) and short verified quotes (to
    the gitignored results tree).
    """
    from argumentation_analysis.core.io_manager import load_extract_definitions
    from argumentation_analysis.core.utils.crypto_utils import derive_encryption_key

    from scripts.dataset.run_corpus_batch import ENCRYPTED_PATH

    passphrase = _passphrase_or_exit()
    key = derive_encryption_key(passphrase)
    if not key:
        raise SystemExit("failed to derive the dataset key from the passphrase")
    definitions = load_extract_definitions(
        config_file=ENCRYPTED_PATH,
        b64_derived_key=key.decode("utf-8"),
        raise_on_decrypt_error=True,
    )
    from scripts.dataset.run_corpus_batch import expand_corpus

    try:
        docs, _, _ = expand_corpus(list(definitions), 0, list(panel))
        return {doc["opaque_id"]: doc for doc in docs}
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc


def load_document_texts(panel: Sequence[str]) -> Dict[str, str]:
    """The judge's original text-only view of in-memory panel records."""
    return {key: doc["full_text"] for key, doc in load_document_records(panel).items()}


def load_json(path: Path) -> Dict[str, Any]:
    payload: Dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return payload


def resolve_run_pricing(signatures_dir: Path, zeroshot_dir: Path) -> Tuple[str, str]:
    """The pipeline's model and the run head, resolved BEFORE any judgement.

    Delegated to the reading-folder producer: one resolver, two callers. A
    second copy here is how the pipeline's model and the table's model drift
    (the failure #3138 priced a Sonnet-tier campaign at the Haiku row).
    """
    from scripts.dataset.render_campaign_reading_folder import resolve_run_pricing as _r

    signatures = sorted(signatures_dir.glob("signature_*.json"))
    zeroshots = {p.stem: p for p in zeroshot_dir.glob("*.json")}
    return _r(signatures, zeroshots)


def arm_model_reading(
    signatures_dir: Path, panel: Optional[Sequence[str]] = None
) -> Dict[str, Any]:
    """What each panel signature records about the model its arm ran on (#3816).

    Three readings, kept apart (a zero is a measure only when the instrument
    can render non-zero):

    - ``models`` — ``{model_id: [doc ids]}`` read from
      ``llm_usage["models"]``: the accounting window's per-model tally,
      written by every current run (``UsageStats.as_dict``);
    - ``unrecorded`` — documents whose usage records live calls (a phase
      bucket carrying ``calls`` > 0) but names no model: a signature written
      before #3816 carries none for a priced call, so the arm's own model
      cannot be shown to differ from the judge's;
    - ``silent`` — documents with no recorded live call: there is no arm
      model to compare, and the guard says so instead of inventing one.
    """
    reading: Dict[str, Any] = {"models": {}, "unrecorded": [], "silent": []}
    if panel is None:
        paths = sorted(signatures_dir.glob("signature_*.json"))
        doc_ids = [path.stem.removeprefix("signature_") for path in paths]
    else:
        doc_ids = list(panel)
        paths = [signatures_dir / f"signature_{doc_id}.json" for doc_id in doc_ids]
    for doc_id, path in zip(doc_ids, paths):
        if not path.exists():
            continue
        usage = load_json(path).get("llm_usage") or {}
        recorded = usage.get("models") if isinstance(usage, dict) else None
        named = (
            sorted(
                str(model)
                for model, count in recorded.items()
                if isinstance(count, int) and count > 0
            )
            if isinstance(recorded, dict)
            else []
        )
        for model in named:
            reading["models"].setdefault(model, []).append(doc_id)
        if named:
            continue
        live_calls = (
            sum(
                int(bucket.get("calls") or 0)
                for bucket in usage.values()
                if isinstance(bucket, dict) and "calls" in bucket
            )
            if isinstance(usage, dict)
            else 0
        )
        (reading["unrecorded"] if live_calls else reading["silent"]).append(doc_id)
    return reading


def zeroshot_provenance_models(
    zeroshot_dir: Path, panel: Sequence[str]
) -> Dict[str, str]:
    """The model each panel document's zero-shot record names (#3816).

    Same field ``resolve_run_pricing`` reads — one place, #3138 — for the
    caller that must decide BEFORE an engine runs and therefore has no
    signature to order by. A record whose provenance names no model raises:
    the family of the arm it represents cannot be guessed, and a judge that
    cannot be shown to differ is not a blind judgement.
    """
    models: Dict[str, str] = {}
    for doc_id in panel:
        path = zeroshot_dir / f"{doc_id}.json"
        if not path.exists():
            continue
        provenance = load_json(path).get("provenance") or {}
        model = provenance.get("model") if isinstance(provenance, dict) else None
        if not model:
            raise ValueError(
                f"the zero-shot record of {doc_id} carries no provenance "
                "model — the zero-shot's family cannot be guessed, and a "
                "judge that cannot be shown to differ is not a blind "
                "judgement (#3138, #3816)"
            )
        models[doc_id] = str(model)
    return models


# #4026 — the key a judge's META and a cycle record both carry the
# comparator's stamp under: ``{"name": ..., "sha256": ...}``.
ZEROSHOT_PROMPT_KEY = "zeroshot_prompt"


def zeroshot_record_prompt(record: Mapping[str, Any]) -> Dict[str, Optional[str]]:
    """The prompt stamp of ONE zero-shot record: ``{"name", "sha256"}``.

    The arm writes ``prompt_name``/``prompt_sha256`` in each answer's
    provenance (#4026). A record produced before the stamp existed carries
    neither: it is read ``unstamped``, never ``generic`` — the reader says
    what it measured, and the equivalence of the two names lives in the
    comparison (``zeroshot_prompt.same_comparator``), not in the record.
    """
    provenance = record.get("provenance")
    provenance = provenance if isinstance(provenance, dict) else {}
    name = provenance.get("prompt_name")
    if not isinstance(name, str) or not name:
        return {"name": UNSTAMPED_PROMPT, "sha256": None}
    sha = provenance.get("prompt_sha256")
    return {"name": name, "sha256": sha if isinstance(sha, str) and sha else None}


def zeroshot_prompt_reading(zeroshot_dir: Path, panel: Sequence[str]) -> Dict[str, Any]:
    """The ONE prompt the panel's zero-shot answers were produced under (#4026).

    Reads the arm's stamp on every panel record (an absent record is
    skipped: the caller refuses it by name). A directory whose records carry
    two different stamps — two names, or one name over two templates — is
    REFUSED: a table built on it would read as built on one comparator while
    some of its documents were compared with another. Returns the stamp
    (``name``, ``sha256``) and how many records carried one (``stamped``) or
    none (``unstamped``).
    """
    stamps: Dict[str, Dict[str, Optional[str]]] = {}
    for doc_id in panel:
        path = zeroshot_dir / f"{doc_id}.json"
        if path.exists():
            stamps[doc_id] = zeroshot_record_prompt(load_json(path))
    distinct = {json.dumps(stamp, sort_keys=True) for stamp in stamps.values()}
    if len(distinct) > 1:
        by_name: Dict[str, List[str]] = {}
        for doc_id, stamp in stamps.items():
            by_name.setdefault(str(stamp["name"]), []).append(doc_id)
        raise ValueError(
            f"the zero-shot directory {zeroshot_dir} mixes prompts (#4026): "
            + "; ".join(
                f"`{name}` on {len(doc_ids)} document(s)"
                for name, doc_ids in sorted(by_name.items())
            )
            + " — a panel is judged against ONE comparator; give the "
            "directory of one arm"
        )
    stamp = next(iter(stamps.values()), {"name": UNSTAMPED_PROMPT, "sha256": None})
    stamped = sum(1 for value in stamps.values() if value["name"] != UNSTAMPED_PROMPT)
    return {
        "name": stamp["name"],
        "sha256": stamp["sha256"],
        "stamped": stamped,
        "unstamped": len(stamps) - stamped,
    }


def recorded_comparator_prompt(record: Mapping[str, Any]) -> str:
    """The comparator prompt name a judge's META or a cycle record names.

    ``unstamped`` when it names none: a pass, a consensus or a cycle
    recorded before #4026 was judged against the generic prompt — the only
    one that existed — and the comparison reads the two as one comparator.
    """
    stamp = record.get(ZEROSHOT_PROMPT_KEY) if isinstance(record, Mapping) else None
    name = stamp.get("name") if isinstance(stamp, Mapping) else None
    return name if isinstance(name, str) and name else UNSTAMPED_PROMPT


def arm_costs(
    signature: Dict[str, Any],
    zeroshot: Dict[str, Any],
    pricing_model: str,
) -> Dict[str, Optional[float]]:
    """Both arms' costs, through the campaign's own two helpers."""
    from scripts.dataset.render_campaign_reading_folder import (
        doc_cost_usd,
        zeroshot_cost_usd,
    )

    return {
        "pipeline": doc_cost_usd(
            signature.get("llm_usage") or {}, pricing_model=pricing_model
        ),
        "zeroshot": zeroshot_cost_usd(zeroshot) if zeroshot else None,
    }


# ---------------------------------------------------------------------------
# Cost of the judging pass, printed BEFORE any call
# ---------------------------------------------------------------------------

# Rough chars-per-token for the estimate. It is an ESTIMATE and the table
# says so; the real figure comes from the provider's usage block afterwards.
CHARS_PER_TOKEN_ESTIMATE = 4
# The judge's answer quotes three sides per item (analysis, reading, document)
# and the long documents carry many items. At 4096 the cycle-0 pass (R1141)
# lost 7 of 10 answers; 16384 bounds the cost, it does not ask for length.
# #3887 — it is the DEFAULT, not a constant every judge must fit: a reasoning
# judge counts its reasoning in the completion. Measured 06/12: glm-5.3 cut
# 20/20 answers at 16384; deepseek-v4-pro answered one doc in 16217 tokens at
# 65536, and was cut at 16384. ``--judge-max-tokens`` carries another budget,
# recorded in META.json and in the replay command.
JUDGE_MAX_TOKENS = 16384


def judge_budget(endpoint: Dict[str, Any]) -> int:
    """The output budget one call asks for: the endpoint's, else the default."""
    return int(endpoint.get("max_tokens") or JUDGE_MAX_TOKENS)


def parse_max_tokens(text: str) -> int:
    """``--judge-max-tokens``: a positive integer."""
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(
            f"the judge's output budget must be an integer, got {text!r}"
        )
    if value <= 0:
        raise argparse.ArgumentTypeError(
            f"the judge's output budget must be > 0, got {value}"
        )
    return value


# The two wires' names for "the answer was cut at max_tokens".
TRUNCATION_STOP_REASONS = ("max_tokens", "length")


def estimate_judge_cost(
    judge_model: str,
    prompt_chars: Sequence[int],
    max_tokens: int = JUDGE_MAX_TOKENS,
) -> Optional[float]:
    """USD estimate for the whole pass, or ``None`` when the model is unpriced.

    One ``price_tokens`` call PER DOCUMENT, summed: a single call on the
    concatenated prompts would bill every document at the whole panel's size
    — the aggregate-vs-per-call confusion #3138 already cost the campaign
    (21.94 $ instead of 8.17 $).
    """
    from argumentation_analysis.services.model_prices import price_tokens

    total = 0.0
    for chars in prompt_chars:
        per_doc = price_tokens(
            judge_model, chars // CHARS_PER_TOKEN_ESTIMATE, max_tokens
        )
        if per_doc is None:
            return None
        total += per_doc
    return round(total, 4)


# ---------------------------------------------------------------------------
# Endpoints and the one call
# ---------------------------------------------------------------------------


def resolve_judge_endpoint(judge_model: str) -> Dict[str, Any]:
    """The judge's route: the canonical resolver first (#2352), else named env.

    The pipeline arm must measure the route production uses; a judge is not
    production, but it still never guesses — an unconfigured route exits with
    the variables to set, and the table records the host it reached.
    """
    from urllib.parse import urlparse

    from argumentation_analysis.core.llm_service import resolve_chat_endpoint

    want = model_family(judge_model)
    api_key, base_url, model_id = resolve_chat_endpoint()
    if model_family(model_id) == want:
        route = "canonical"
    elif want == "anthropic":
        key, named_base_url, key_source = anthropic_route_pair()
        if not key:
            raise SystemExit(
                f"the judge {judge_model!r} is an Anthropic model and the "
                f"canonical route resolves to {model_id!r}: set "
                f"ANTHROPIC_API_KEY (and optionally ANTHROPIC_BASE_URL) so the "
                f"judge has its own route — never fall back to the pipeline's"
            )
        api_key = key
        # The SDK's convention: ANTHROPIC_BASE_URL names the host WITHOUT the
        # ``/v1`` segment (``https://api.anthropic.com``), and the client adds
        # ``/v1/messages``. ``anthropic_messages_url`` accepts both forms.
        base_url = named_base_url
        route = f"named-anthropic ({key_source})"
    else:
        raise SystemExit(
            f"the judge {judge_model!r} is a {want} model but the canonical "
            f"route resolves to {model_id!r}: no named route exists for "
            f"{want} — configure the route or pick another judge"
        )
    return {
        "api_key": api_key,
        "base_url": base_url,
        "model_id": judge_model,
        "family": want,
        "host": urlparse(base_url).hostname or "",
        "route": route,
    }


ANTHROPIC_DEFAULT_BASE_URL = "https://api.anthropic.com"


def anthropic_route_pair(dotenv_path: Optional[Path] = None) -> Tuple[str, str, str]:
    """The judge's key AND base URL, both from ONE source: ``(key, url, source)``.

    R1143: the repository's ``.env`` carries ``ANTHROPIC_API_KEY`` and no
    ``ANTHROPIC_BASE_URL``, while the agent harness running the script exports
    ``ANTHROPIC_BASE_URL`` for its own local proxy. Taken separately, the key
    came from the file and the URL from the harness: all ten cycle-1 judging
    calls went to ``127.0.0.1:3002`` with the vendor key and answered 401.
    A route is a pair, so the URL now follows the key. When the key is the
    file's (the process carries none, or the same one), the URL is the file's,
    or the vendor's default. When the process carries its own key, the URL is
    the process's. Nothing is guessed: a missing key still returns ``""``.
    """
    from dotenv import dotenv_values

    from scripts.dataset.run_corpus_batch import REPO_ROOT

    path = Path(dotenv_path) if dotenv_path is not None else REPO_ROOT / ".env"
    file_values = dotenv_values(path) if path.is_file() else {}
    file_key = (file_values.get("ANTHROPIC_API_KEY") or "").strip()
    process_key = (os.environ.get("ANTHROPIC_API_KEY") or "").strip()
    if file_key and process_key in ("", file_key):
        base = (file_values.get("ANTHROPIC_BASE_URL") or "").strip()
        return file_key, base or ANTHROPIC_DEFAULT_BASE_URL, ".env"
    base = (os.environ.get("ANTHROPIC_BASE_URL") or "").strip()
    return process_key, base or ANTHROPIC_DEFAULT_BASE_URL, "process"


def anthropic_messages_url(base_url: str) -> str:
    """``<base>/v1/messages`` whether or not ``base_url`` already ends in ``/v1``.

    The variable the SDK reads (``ANTHROPIC_BASE_URL``) carries no ``/v1``; an
    agent harness exports it that way. Appending ``/messages`` to it alone
    posted every judging call to ``<host>/messages`` and got 404 on the whole
    cycle-0 panel (R1141), so the segment is added here when it is missing.
    """
    base = (base_url or "").strip().rstrip("/")
    if not base.endswith("/v1"):
        base += "/v1"
    return f"{base}/messages"


# --- #3497: the Anthropic judge through the Message Batches API ------------
#
# Half price on input and output for passes that are not latency-bound: the
# six passes run after the pipeline and the consensus is computed offline
# (#3423), so the judge's wall time is nobody's dependency. The Batch API is
# Anthropic-native (``/v1/messages/batches``), outside the OpenAI-compatible
# surface the judge uses synchronously.

#: The Message Batches discount, applied to input and output alike.
ANTHROPIC_BATCH_FACTOR = 0.5
#: One waiter, polling on a bounded cadence — never a tight loop.
ANTHROPIC_BATCH_POLL_SECONDS = 30
#: The waiter's own budget: a batch that outlives it fails its documents,
#: counted and named (#3497 clause 3 — never an empty verdict).
ANTHROPIC_BATCH_TIMEOUT_SECONDS = 3600


def anthropic_judge_payload(endpoint: Dict[str, Any], prompt: str) -> Dict[str, Any]:
    """The Anthropic body ONE judging call posts — both wires' producer.

    #3497: the synchronous call and every batch request build their body
    here, so « same request content » is by construction, and the witness
    only has to measure it: the batch entry's ``params`` equal the
    synchronous payload, transport fields (``custom_id``) apart.
    """
    payload: Dict[str, Any] = {
        "model": endpoint["model_id"],
        "max_tokens": judge_budget(endpoint),
        "messages": [{"role": "user", "content": prompt}],
    }
    # #3423 — the sampling temperature rides on the endpoint. ``None`` leaves
    # the provider's default, which is what every pass before #3423 ran on.
    if endpoint.get("temperature") is not None:
        payload["temperature"] = endpoint["temperature"]
    return payload


def build_anthropic_batch_request(
    endpoint: Dict[str, Any], prompts: Dict[str, str]
) -> Dict[str, Any]:
    """The one batch the pass submits: a request per document, in panel order."""
    return {
        "requests": [
            {
                "custom_id": doc_id,
                "params": anthropic_judge_payload(endpoint, prompts[doc_id]),
            }
            for doc_id in prompts
        ]
    }


def batch_item_record(line: Dict[str, Any]) -> Dict[str, Any]:
    """One results line, in the record shape ``call_judge`` returns.

    The real wire (#3497, measured on the first paid batch): each JSONL
    line is ``{"custom_id", "result": {"type", …}}`` and the variant rides
    on ``result.type``:
    - ``succeeded``: the Message object is nested at ``result.message``
      (``content``, ``usage``, ``model``, ``stop_reason``) — normalised
      exactly like the synchronous response, same field names, same token
      columns;
    - ``errored``: an ``ErrorResponse`` at ``result.error`` whose details
      are at ``result.error.error`` (``type``, ``message``);
    - ``canceled`` / ``expired``: ``result`` carries only ``type``.
    A non-succeeded line is a FAILED document — status 0 like a
    network-level failure, the type and the error's own type and message
    named in ``error_body_head`` — never an empty verdict.
    """
    result = line.get("result") or {}
    item_type = str(result.get("type") or "")
    if item_type != "succeeded":
        error_response = result.get("error") or {}
        error = error_response.get("error") or {}
        return {
            "status_code": 0,
            "error_body_head": (
                f"batch item {item_type or 'unknown'} "
                f"({error.get('type')}): {error.get('message')}"
            ),
        }
    message = result.get("message") or {}
    blocks = message.get("content") or []
    usage = message.get("usage") or {}
    return {
        "status_code": 200,
        "answer": "".join(
            part.get("text", "") for part in blocks if part.get("type") == "text"
        ),
        "prompt_tokens": usage.get("input_tokens", 0),
        "completion_tokens": usage.get("output_tokens", 0),
        "usage": usage,
        "answered_model": message.get("model"),
        "stop_reason": message.get("stop_reason"),
    }


def batch_terminal_failure(
    doc_ids: Sequence[str],
    state: str,
    batch_id: str,
    after_seconds: Optional[int] = None,
) -> Dict[str, Dict[str, Any]]:
    """Every document failed, the batch's terminal state named — never silent.

    The only terminal *processing status* is ``ended``; a batch cancelled or
    expired still ends, and its cancelled/expired requests arrive as result
    line types (``batch_item_record``). ``poll_timeout`` is the waiter's own
    budget running out while the batch is still processing: its message
    names the resume flag, because a batch that outlives the waiter keeps
    its results for 29 days — ``--batch-id`` reads them back without a
    second spend.
    """
    reason = (
        f"batch poll timeout after {after_seconds}s (batch {batch_id} still "
        f"in progress — no result was read; resume with --batch-id {batch_id})"
        if state == "poll_timeout"
        else f"batch {state} before completion (batch {batch_id}): no result exists"
    )
    return {doc_id: {"status_code": 0, "error_body_head": reason} for doc_id in doc_ids}


async def call_judge_batch(
    endpoint: Dict[str, Any],
    prompts: Dict[str, str],
    timeout: int = 600,
    batch_timeout: int = ANTHROPIC_BATCH_TIMEOUT_SECONDS,
    poll_seconds: int = ANTHROPIC_BATCH_POLL_SECONDS,
    _transport: Optional[Any] = None,
    batch_id: Optional[str] = None,
) -> Tuple[Dict[str, Dict[str, Any]], float]:
    """The whole panel through ONE batch: submit (or resume), wait, map.

    #3497's plumbing: a single waiter polls the batch's
    ``processing_status`` on a bounded cadence until ``ended`` or its own
    budget runs out. A document whose request errored, canceled or expired
    inside an ``ended`` batch is a failed document, counted and named —
    never an empty verdict. ``batch_id`` resumes an already-submitted batch
    (its results live 29 days): no submit, no second spend; its
    ``custom_id`` set must equal the panel's, else a loud refusal BEFORE
    any record is produced. Returns the per-document records in the shape
    ``call_judge`` returns, plus the wall time the batch took.
    """
    import httpx

    transport = _transport or httpx.AsyncClient(timeout=timeout)
    headers = {
        "x-api-key": endpoint["api_key"],
        "anthropic-version": "2023-06-01",
        "content-type": "application/json",
    }
    v1 = anthropic_messages_url(endpoint["base_url"]).rsplit("/messages", 1)[0]
    t0 = time.time()
    try:
        if batch_id:
            # Resume: the batch was paid for by an earlier run whose waiter
            # died or timed out. Nothing is submitted again.
            print(f"resuming batch {batch_id} (no submit)", flush=True)
        else:
            response = await transport.post(
                f"{v1}/messages/batches",
                json=build_anthropic_batch_request(endpoint, prompts),
                headers=headers,
            )
            if response.status_code != 200:
                head = response.text[:500]
                return (
                    {
                        doc_id: {
                            "status_code": 0,
                            "error_body_head": f"batch submit failed "
                            f"({response.status_code}): {head}",
                        }
                        for doc_id in prompts
                    },
                    round(time.time() - t0, 1),
                )
            batch_id = str((response.json() or {}).get("id") or "")
        # The id is logged BEFORE the first poll: if the waiter dies or its
        # budget runs out, this line is what makes the paid batch resumable
        # (--batch-id), instead of surviving only inside a failure text.
        print(f"batch id: {batch_id}", flush=True)
        # The waiter's budget, expressed in POLLS: ``batch_timeout`` seconds
        # at the polling cadence. A cadence of zero must still bound the
        # loop (one poll per second of budget), or a test transport that
        # never answers would spin forever.
        max_polls = (
            max(1, batch_timeout // poll_seconds)
            if poll_seconds > 0
            else max(1, batch_timeout)
        )
        polls = 0
        while True:
            status_response = await transport.get(
                f"{v1}/messages/batches/{batch_id}", headers=headers
            )
            if status_response.status_code != 200:
                head = status_response.text[:500]
                return (
                    {
                        doc_id: {
                            "status_code": 0,
                            "error_body_head": f"batch status read failed "
                            f"({status_response.status_code}): {head}",
                        }
                        for doc_id in prompts
                    },
                    round(time.time() - t0, 1),
                )
            # The real wire carries ``processing_status`` — values
            # in_progress | canceling | ended. ``canceled``/``expired`` are
            # NOT statuses: a cancelled batch still ends, and its requests
            # arrive as result line types. Reading ``status`` instead was
            # the defect that made a 2-min batch look like a 1-hour timeout.
            processing_status = str(
                (status_response.json() or {}).get("processing_status") or ""
            )
            if processing_status == "ended":
                results_response = await transport.get(
                    f"{v1}/messages/batches/{batch_id}/results", headers=headers
                )
                if results_response.status_code != 200:
                    head = results_response.text[:500]
                    return (
                        {
                            doc_id: {
                                "status_code": 0,
                                "error_body_head": f"batch results read failed "
                                f"({results_response.status_code}): {head}",
                            }
                            for doc_id in prompts
                        },
                        round(time.time() - t0, 1),
                    )
                lines = []
                for raw_line in results_response.text.splitlines():
                    raw_line = raw_line.strip()
                    if raw_line:
                        lines.append(json.loads(raw_line))
                custom_ids = {str(line.get("custom_id") or "") for line in lines} - {""}
                # Resume safety: a batch that is not THIS panel's is a loud
                # refusal, never a partial table (which would read another
                # run's verdicts as this run's). A brand-new run keeps the
                # original per-document « no result line » naming.
                if custom_ids - set(prompts):
                    unexpected = ", ".join(sorted(custom_ids - set(prompts)))
                    raise ValueError(
                        f"batch {batch_id} carries custom_id(s) outside the "
                        f"panel: {unexpected} — refusing to map another "
                        f"batch's results onto this run"
                    )
                records = {
                    doc_id: {
                        "status_code": 0,
                        "error_body_head": f"no result line for this document "
                        f"in batch {batch_id}",
                    }
                    for doc_id in prompts
                }
                for line in lines:
                    doc_id = str(line.get("custom_id") or "")
                    if doc_id in records:
                        records[doc_id] = batch_item_record(line)
                return records, round(time.time() - t0, 1)
            if polls >= max_polls:
                return (
                    batch_terminal_failure(
                        list(prompts),
                        "poll_timeout",
                        batch_id,
                        after_seconds=polls * poll_seconds or polls,
                    ),
                    round(time.time() - t0, 1),
                )
            await asyncio.sleep(poll_seconds)
            polls += 1
    finally:
        if _transport is None:
            await transport.aclose()


#: The header that asks the claudish hub to serve a call by the requested
#: model or refuse it at once, with the nominal's own status (claudish #1839).
#: A strict judge refuses any record another model served (#3887); without
#: the header, the hub's failover still runs the substitute to the end. On
#: 21/12, 9 of 10 g5 calls were answered by another model, about 6 minutes
#: each, and all 9 were refused. A hub that does not know the header ignores
#: it, so the request is otherwise unchanged.
CLAUDISH_NO_FAILOVER_HEADER = "x-claudish-no-failover"
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


def _is_loopback(base_url: str) -> bool:
    """``True`` when the route's host is the seat's own sidecar."""
    from urllib.parse import urlsplit

    host = (urlsplit(base_url or "").hostname or "").lower()
    return host in _LOOPBACK_HOSTS


#: The marker that ends a judge prompt: everything after its LAST occurrence
#: is the source document (``build_judge_prompt``).
_DOCUMENT_MARKER = "\n## Document\n"


def judge_session_id(prompt: str) -> str:
    """A stable and opaque session id for one judge prompt.

    The claudish hub keeps a request's prompt-cache affinity for the backend
    only when the request carries a session id. Reported by the claudish
    lane, measured on 19/12: the panel's judge sent 600 requests in the day
    through the seat's loopback sidecar, 11.0 M input tokens were read
    uncached, and cache reads stood at 18 %.

    The id derives from the document block of the prompt — the text after
    the LAST ``\\n## Document\\n``, as ``build_judge_prompt`` writes it; the
    whole prompt when the marker is absent — so every call on one source
    document shares one id, whatever the two texts it compares. The document
    itself never leaves the process in it: 16 hex digits of its SHA-256.
    """
    block = prompt.rsplit(_DOCUMENT_MARKER, 1)[-1]
    return "judge-" + hashlib.sha256(block.encode("utf-8")).hexdigest()[:16]


#: #3942 — the header in which the claudish route names the model that served.
#: A streamed answer carries no failover notice (measured 08/12: the same
#: one-word request carried it unstreamed and lacked it streamed), so this
#: header and the chunks' ``model`` are the only witnesses of a swap there.
SERVED_MODEL_HEADER = "x-claudish-served-model"


def read_openai_stream(lines: Iterable[str]) -> Dict[str, Any]:
    """Fold an OpenAI-compatible SSE stream into one answer (#3942).

    Pure: the lines in, the answer's parts out, no I/O. ``answer`` is the
    ``content`` deltas only — a reasoning delta stays out, as the unstreamed
    ``message.content`` keeps it out. ``models`` are the distinct ``model``
    values the chunks name, in order. ``usage`` is the last OpenAI usage
    object a chunk carried.

    A line that is not an OpenAI chunk is skipped and counted in
    ``foreign_lines``, never read as one: the claudish route mixes SSE
    ``event:`` lines and Anthropic-shaped objects (``ping``,
    ``message_delta``) into the stream (measured 08/12). An ``error`` object
    is kept in ``error``; the caller turns it into a failed call.
    """
    content: List[str] = []
    models: List[str] = []
    finish_reason: Optional[str] = None
    usage: Dict[str, Any] = {}
    error: Any = None
    done = False
    foreign = 0
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith(":"):  # blank separator, SSE comment
            continue
        if not line.startswith("data:"):
            foreign += 1  # ``event:``, ``id:``, ``retry:``
            continue
        data = line[len("data:") :].strip()
        if data == "[DONE]":
            done = True
            continue
        try:
            obj = json.loads(data)
        except ValueError:
            foreign += 1
            continue
        if not isinstance(obj, dict):
            foreign += 1
            continue
        if obj.get("error") is not None:
            error = obj["error"]
            continue
        choices = obj.get("choices")
        if obj.get("object") != "chat.completion.chunk" or not isinstance(
            choices, list
        ):
            foreign += 1  # an Anthropic-shaped object, or any other shape
            continue
        model = obj.get("model")
        if model and str(model) not in models:
            models.append(str(model))
        chunk_usage = obj.get("usage")
        if isinstance(chunk_usage, dict) and (
            "prompt_tokens" in chunk_usage or "completion_tokens" in chunk_usage
        ):
            usage = chunk_usage
        for choice in choices:
            if not isinstance(choice, dict):
                continue
            delta = choice.get("delta") or {}
            text = delta.get("content") if isinstance(delta, dict) else None
            if isinstance(text, str):
                content.append(text)
            if choice.get("finish_reason"):
                finish_reason = str(choice["finish_reason"])
    return {
        "answer": "".join(content),
        "models": models,
        "finish_reason": finish_reason,
        "usage": usage,
        "error": error,
        "done": done,
        "foreign_lines": foreign,
    }


async def _call_judge_streamed(
    url: str, payload: Dict[str, Any], headers: Dict[str, str], timeout: int
) -> Dict[str, Any]:
    """One judging call over a stream (#3942), folded into ``call_judge``'s record.

    The claudish hub holds an unstreamed answer until it is complete, and the
    seat sidecar's relay gives up waiting for its headers after 360 s (600 s
    at most): a judge that reasons longer cannot pass unstreamed. Streamed,
    the headers come back with the first event (about 2 s, measured 08/12).

    ``timeout`` bounds the WHOLE call: httpx's own timeout only bounds the
    wait between two chunks, and a stream of reasoning deltas never pauses.
    A stream that is not finished — overrun, an ``error`` object, no
    ``finish_reason`` — is a failed call, never a verdict.
    """
    import httpx

    async def _collect() -> Tuple[int, Any, str, List[str]]:
        async with httpx.AsyncClient(timeout=timeout) as client:
            async with client.stream(
                "POST", url, json=payload, headers=headers
            ) as response:
                if response.status_code != 200:
                    body = await response.aread()
                    head = body.decode("utf-8", "replace")[:500]
                    return response.status_code, response.headers, head, []
                lines = [line async for line in response.aiter_lines()]
                return 200, response.headers, "", lines

    try:
        status, response_headers, head, lines = await asyncio.wait_for(
            _collect(), timeout
        )
    except asyncio.TimeoutError:
        return {
            "status_code": 0,
            "error_body_head": (
                f"streamed call overran its {timeout}s timeout (#3942): an "
                "unfinished stream is not a verdict"
            ),
        }
    if status != 200:
        error_record = {"status_code": status, "error_body_head": head}
        retry_after = response_headers.get("Retry-After")
        if retry_after is not None:
            error_record["retry_after"] = retry_after
        return error_record
    folded = read_openai_stream(lines)
    notice, notice_problem = judge_failover.decode_notice(
        response_headers.get(judge_failover.NOTICE_HEADER)
    )
    served = response_headers.get(SERVED_MODEL_HEADER)
    served_models = list(folded["models"])
    if served and str(served) not in served_models:
        served_models.append(str(served))
    # The provider's own model first. Any other model the chunks or the
    # served-model header name is kept apart from the notice's: the family and
    # strict rules read both (``judge_failover.assess``), and the table says
    # which source named it — on a stream the notice is absent by
    # construction, so a substitution it never signalled is not put on it.
    answered = served_models[0] if served_models else None
    failover_models = list(judge_failover.named_models(notice))
    stream_served_models = [
        model for model in served_models[1:] if model not in failover_models
    ]
    failure: Optional[str] = None
    if folded["error"] is not None:
        failure = f"stream error (#3942): {str(folded['error'])[:400]}"
    elif not folded["finish_reason"]:
        failure = (
            "stream ended without a finish_reason (#3942): an unfinished "
            "stream is not a verdict"
        )
    if failure is not None:
        return {
            "status_code": 0,
            "error_body_head": failure,
            "answered_model": answered,
            "stream_foreign_lines": folded["foreign_lines"],
        }
    usage = folded["usage"]
    return {
        "status_code": 200,
        "answer": folded["answer"],
        "prompt_tokens": usage.get("prompt_tokens", 0),
        "completion_tokens": usage.get("completion_tokens", 0),
        "usage": usage,
        "answered_model": answered,
        "failover_notice": notice,
        "failover_notice_problem": notice_problem,
        "failover_models": failover_models,
        "stream_served_models": stream_served_models,
        "stop_reason": folded["finish_reason"],
        "stream_foreign_lines": folded["foreign_lines"],
    }


#: #3946 — the two ways a streamed record under-reports the usage of its call.
USAGE_PROMPT_ZERO = "prompt_tokens_zero"
USAGE_ABSENT = "no_usage"


def incomplete_stream_usage(record: Mapping[str, Any]) -> Optional[str]:
    """``None`` when ``record`` reports the tokens its call used, else why it
    cannot (#3946).

    The token fields decide: an answered call read a prompt, so a prompt of
    0 tokens is no measurement of one, whatever the completion half says.
    The usage object only tells the two under-reported ways apart, because
    they do not say the same thing of the route:

    - ``USAGE_PROMPT_ZERO`` — the object arrived and its prompt half reads 0:
      the shape the claudish stream had on 08/12;
    - ``USAGE_ABSENT`` — no object at all: the stream carried none. A failed
      stream carries none either, and nothing then says what it was billed.
    """
    prompt = record.get("prompt_tokens") or 0
    if prompt > 0:
        return None
    if record.get("usage"):
        return USAGE_PROMPT_ZERO
    return USAGE_ABSENT


async def call_judge(
    endpoint: Dict[str, Any], prompt: str, timeout: int = 600
) -> Dict[str, Any]:
    """One judging call. Two wires, because the judge is another family.

    Anthropic's native ``/messages`` and the OpenAI-compatible
    ``/chat/completions`` return their text and their token counts under
    different names; both are normalised here so the table has one shape.

    On the sidecar route alone, the OpenAI-compatible wire also carries a
    session id (``judge_session_id``) for the hub's cache affinity. It is
    transport: the judge reads the same prompt on every route.
    """
    import httpx

    if endpoint["family"] == "anthropic":
        payload: Dict[str, Any] = anthropic_judge_payload(endpoint, prompt)
        headers = {
            "x-api-key": endpoint["api_key"],
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        }
        url = anthropic_messages_url(endpoint["base_url"])
    else:
        payload = {
            "model": endpoint["model_id"],
            "messages": [{"role": "user", "content": prompt}],
            "max_completion_tokens": judge_budget(endpoint),
        }
        # Cache affinity on the sidecar route: the hub forwards it to the
        # backend only when the request carries a session id, and reads it in
        # Claude Code's form — a JSON STRING under ``metadata.user_id`` (a
        # bare string is ignored). It is set before the stream branch, so a
        # streamed call carries it too. Any other route sends today's bytes:
        # the judge's input is not touched here.
        if _is_loopback(endpoint.get("base_url") or ""):
            payload["metadata"] = {
                "user_id": json.dumps({"session_id": judge_session_id(prompt)})
            }
        headers = {"Authorization": f"Bearer {endpoint['api_key']}"}
        url = f"{endpoint['base_url'].rstrip('/')}/chat/completions"
    headers.update(sidecar_headers(endpoint.get("base_url") or ""))
    # claudish #1839 — a strict judge asks the sidecar for no substitute. The
    # flag rides on the endpoint (``no_failover``), and a provider route never
    # gets the header, as it gets no seat name.
    if endpoint.get("no_failover") and _is_loopback(endpoint.get("base_url") or ""):
        headers[CLAUDISH_NO_FAILOVER_HEADER] = "1"
    # #3423 — the sampling temperature rides on the endpoint. ``None`` leaves
    # the provider's default, which is what every pass before #3423 ran on.
    if endpoint.get("temperature") is not None:
        payload["temperature"] = endpoint["temperature"]
    # #3942 — opt-in: a judge without ``stream`` sends today's request bytes.
    if endpoint.get("stream") and endpoint["family"] != "anthropic":
        payload["stream"] = True
        payload["stream_options"] = {"include_usage": True}
        return await _call_judge_streamed(url, payload, headers, timeout)

    async with httpx.AsyncClient(timeout=timeout) as client:
        response = await client.post(url, json=payload, headers=headers)
    if response.status_code != 200:
        error_record: Dict[str, Any] = {
            "status_code": response.status_code,
            "error_body_head": response.text[:500],
        }
        retry_after = response.headers.get("Retry-After")
        if retry_after is not None:
            error_record["retry_after"] = retry_after
        return error_record
    body = response.json()
    # #3852 — a route with a failover cascade says its substitution in a
    # response header, never in the text: a consumer reads a notice in the
    # content as its answer. The notice is read here, next to the model the
    # provider says answered, because the table's family claim rests on the
    # models that really served.
    notice, notice_problem = judge_failover.decode_notice(
        response.headers.get(judge_failover.NOTICE_HEADER)
    )
    if endpoint["family"] == "anthropic":
        blocks = body.get("content") or []
        answer = "".join(
            part.get("text", "") for part in blocks if part.get("type") == "text"
        )
        usage = body.get("usage") or {}
        prompt_tokens = usage.get("input_tokens", 0)
        completion_tokens = usage.get("output_tokens", 0)
        stop_reason = body.get("stop_reason")
    else:
        choice = (body.get("choices") or [{}])[0]
        answer = choice.get("message", {}).get("content", "")
        usage = body.get("usage") or {}
        prompt_tokens = usage.get("prompt_tokens", 0)
        completion_tokens = usage.get("completion_tokens", 0)
        stop_reason = choice.get("finish_reason")
    return {
        "status_code": 200,
        "answer": answer,
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "usage": usage,
        # The model the provider says answered. A route through a proxy can
        # serve another model under the requested name; the family claim of
        # the table rests on this field, not on the id the request carried.
        "answered_model": body.get("model"),
        # #3852 — and the notice the route may have set beside it: the
        # substitution is named there, and the names are kept next to the
        # model so a reader sees both.
        "failover_notice": notice,
        "failover_notice_problem": notice_problem,
        "failover_models": list(judge_failover.named_models(notice)),
        "stop_reason": stop_reason,
    }


# ---------------------------------------------------------------------------
# The table
# ---------------------------------------------------------------------------


def _money(value: Optional[float]) -> str:
    return "unpriced" if value is None else f"{value:.4f} $"


def render_table(
    rows: Sequence[Dict[str, Any]],
    meta: Dict[str, Any],
    recorded_header: Optional[str] = None,
) -> str:
    """The aggregated verdict table: per document, then the totals.

    Every figure is a count of something the rows carry; nothing is scored.
    The grid's §4 forbids an aggregate score, and this table honours that:
    the last section names a distribution and a dominant nature, not a note.

    ``recorded_header`` (#3417 re-render) is the header block a pass wrote
    before its meta was stored beside its rows: it is kept verbatim, so a
    re-rendered table still names the judge, route and command of the pass.
    """
    lines: List[str] = []
    if recorded_header is not None:
        lines.extend(recorded_header.rstrip("\n").split("\n"))
        if "judge_temperature" not in meta:
            lines.append(f"- Température du juge : {_temperature_label(meta)}")
    else:
        lines.extend(_header_lines(rows, meta))
    _append_state_rule(lines, meta)
    _append_body(lines, rows, meta)
    return "\n".join(lines)


def _append_state_rule(lines: List[str], meta: Dict[str, Any]) -> None:
    lines.append(
        "- État : **dérivé des items vérifiés** (#3417), jamais recopié de "
        f"l'étiquette du juge — {DERIVED_STATE_RULE}. L'étiquette du juge est "
        "imprimée à côté quand elle diffère."
    )
    # #3599 — the reading rule, always printed: a document whose persona read
    # failed was rendered WITHOUT that read's input, so a change of state on
    # it is read with its failed input. It is NOT a refusal: the render is the
    # pipeline's own, and the threshold stays as it is.
    lines.append(
        "- **Lecture d'un document dont une persona a échoué** (#3599) : le "
        "rendu existe, il a été écrit sans l'entrée de la lecture en échec — "
        "un changement d'état sur ce document se lit donc **avec son entrée "
        "manquante**, jamais comme un effet du pipeline seul. Ce n'est pas un "
        "refus de juger : le seuil `DEGRADED_ARM_REFUSAL_THRESHOLD` est "
        "inchangé."
    )
    # #3980 — the provenance of the ZERO-SHOT text is printed with the
    # citations: the rule reads that text too, and a table that says
    # "re-verified" without saying which text was re-read claims a proof it
    # may not hold.
    reverification_input = meta.get("reverification_input")
    if not isinstance(reverification_input, dict):
        reverification_input = {}
    zeroshot_sources = reverification_input.get("zeroshot_text_source")
    if isinstance(zeroshot_sources, dict) and zeroshot_sources:
        proven = sum(
            1 for source in zeroshot_sources.values() if source == ZEROSHOT_PROVEN
        )
        total = len(zeroshot_sources)
        if proven == total:
            lines.append(
                f"- Textes zero-shot **prouvés par empreinte** pour les {proven} "
                "document(s) (#3980) : ce sont ceux que le juge a lus."
            )
        else:
            lines.append(
                f"- Textes zero-shot **non prouvés** pour {total - proven} "
                f"document(s) sur {total} (#3980) : la passe n'a pas "
                "enregistré leur empreinte ; les citations zero-shot sont "
                "relues contre le texte du répertoire donné, sans preuve que "
                "ce soit celui que le juge a lu."
            )
    if meta.get("rerendered_from"):
        lines.append(
            f"- **Re-rendu sans appel du juge** depuis les lignes de "
            f"`{meta['rerendered_from']}` : seuls l'état dérivé et cette table "
            "sont recalculés, les items et les coûts sont ceux du passage."
        )
    # #3968 — the provenance of a re-verified table is printed in it: the
    # citations AND the derived state were computed again, from the answers
    # the rows store, under the rule the line names.
    if meta.get("reverified_rule"):
        lines.append(
            f"- **Re-vérifié sans appel du juge** (#{meta['reverified_rule']}) "
            "depuis les réponses stockées de chaque ligne : les citations et "
            "l'état dérivé sont recalculés, chaque ligne porte "
            "`reverification` (comptes et état avant/après), la table du "
            "passage est conservée une fois sous `TABLE.before-reverify.md`. "
            "Les coûts sont ceux du passage."
        )
    if meta.get("consensus_of"):
        sources = meta["consensus_of"]
        need = meta.get("consensus_need", len(sources) // 2 + 1)
        lines.append(
            f"- **Consensus de {len(sources)} passages** sur les mêmes entrées "
            f"({', '.join(f'`{name}`' for name in sources)}), sans appel du juge "
            "(#3423) : chaque passage répond, sur SES items vérifiés, aux deux "
            "questions de la règle — un surplus S1/S2/S3 ? un item sévère ? — "
            "et l'état est la réponse de la majorité. Un document est "
            "**fragile** quand, sur l'une des deux questions, la minorité "
            "atteint un tiers des passages (à 3 passages : toute dissidence) : "
            "un changement d'état sur un document fragile ne mesure pas le "
            f"pipeline. Les items listés sont ceux qu'au moins {need} passages "
            "gardent (même code, citation contenue) ; les items tombés à la "
            "vérification sont comptés dans chaque passage."
        )
    lines.append("")


def _row_refusal_causes(row: Dict[str, Any]) -> List[str]:
    """The causes that refused this row — the model's, the notice's, or both.

    A pass row carries the cause of its own refusal (#3859). A consensus row
    carries the split per cause, because its passes were refused for
    different reasons.
    """
    by_kind = row.get("failover_refused_by_kind")
    if isinstance(by_kind, dict):
        return sorted(str(kind) for kind, ids in by_kind.items() if ids)
    if not row.get("failover_refused"):
        return []
    return [str(row.get("failover_refused_kind") or judge_failover.REFUSED_FOR_MODEL)]


def _answered_outside_family(
    rows: Sequence[Dict[str, Any]], judge_family: Optional[str]
) -> Dict[str, Tuple[str, List[str]]]:
    """#3887 — ``{answered model: (its family, [doc ids])}`` outside the judge's.

    A model whose family cannot be established is not listed here: the
    #3852 rule already refused its record, and the table names that refusal.
    """
    if not judge_family:
        return {}
    found: Dict[str, Tuple[str, List[str]]] = {}
    for row in rows:
        model = row.get("answered_model")
        if not model:
            continue
        try:
            family = model_family(str(model))
        except ValueError:
            continue
        if family != judge_family:
            found.setdefault(str(model), (family, []))[1].append(str(row["opaque_id"]))
    return found


def _usage_kinds(row: Mapping[str, Any]) -> Tuple[str, ...]:
    """The ways this row's streamed usage was incomplete (#3946), if any.

    A pass row carries the kind itself; a consensus row carries the kinds its
    passes met, as a list. Absent on an unstreamed pass — read as measured,
    which is what that path prices (DoD 3 of #3946 leaves its rows alone).
    """
    flag = row.get("usage_incomplete")
    if not flag:
        return ()
    if isinstance(flag, str):
        return (flag,)
    return tuple(str(kind) for kind in flag if kind)


def _judge_is_unpriced(meta: Mapping[str, Any]) -> bool:
    """#3950 — whether the price table has a row for the pass's judge.

    Ground truth is the table itself, never the shape of the rows: a row with
    no figure can also mean a stream whose usage never arrived (#3946), and
    the two causes are not one fact.
    """
    from argumentation_analysis.services.model_prices import price_tokens

    model = str(meta.get("judge_model") or "")
    return bool(model) and price_tokens(model, 1, 1) is None


def _judge_total_line(
    rows: Sequence[Mapping[str, Any]], meta: Mapping[str, Any]
) -> str:
    """#3946, #3950 — the judge's total says what it covers, or prints none.

    A row whose ``judge_cost`` is ``None`` is not a zero (#1019): the sum
    spans the rows that carry a figure, the line says how many it spans and
    why the others stand outside it, and a table where nothing was measured
    prints no figure at all. The arms already read that way (``_money``: an
    unpriced arm prints ``unpriced``); the judge's total was the one line
    that folded the ``None`` into its sum and printed ``0.0000 $`` under
    « mesuré ».
    """
    priced = [row for row in rows if row.get("judge_cost") is not None]
    incomplete = [row for row in rows if _usage_kinds(row)]
    missing = [
        row for row in rows if row.get("judge_cost") is None and not _usage_kinds(row)
    ]
    causes: List[Tuple[int, str]] = []
    if incomplete:
        causes.append(
            (len(incomplete), "usage du flux incomplet, coût non mesuré (#3946)")
        )
    if missing:
        if _judge_is_unpriced(meta):
            causes.append(
                (
                    len(missing),
                    f"le modèle `{meta.get('judge_model')}` n'a pas de ligne dans "
                    "la table de prix, son coût n'est pas un zéro (#3950)",
                )
            )
        else:
            causes.append((len(missing), "coût absent de l'enregistrement, non mesuré"))
    if not rows:
        return "- juge : **non mesuré** — aucune ligne dans ce tableau"
    if not causes:
        total = sum(row["judge_cost"] for row in priced)
        return f"- juge (mesuré, tokens rapportés) : **{total:.4f} $**"
    out_of_sum = sum(count for count, _ in causes)
    if len(causes) == 1:
        rendered = causes[0][1]
    else:
        rendered = " ; ".join(
            f"{text} pour {count} document(s)" for count, text in causes
        )
    if priced:
        total = sum(row["judge_cost"] for row in priced)
        return (
            f"- juge (mesuré, tokens rapportés) : **{total:.4f} $** — sur "
            f"{len(priced)} document(s) mesuré(s) ; **{out_of_sum} document(s) "
            f"hors de cette somme** : {rendered}"
        )
    return (
        f"- juge : **non mesuré** — {out_of_sum} document(s) hors de toute "
        f"somme : {rendered}"
    )


def _header_lines(rows: Sequence[Dict[str, Any]], meta: Dict[str, Any]) -> List[str]:
    lines: List[str] = []
    lines.append("# Table de verdicts — juge à l'aveugle (#3375)")
    lines.append("")
    lines.append(f"- Juge : `{meta['judge_model']}` (famille `{meta['judge_family']}`)")
    if meta.get("judge_host"):
        lines.append(
            f"- Route du juge : `{meta.get('judge_route')}` → hôte "
            f"`{meta['judge_host']}`"
        )
    answered = sorted(
        {row["answered_model"] for row in rows if row.get("answered_model")}
    )
    if answered:
        lines.append(
            "- Modèle(s) ayant répondu, selon le fournisseur : "
            + ", ".join(f"`{model}`" for model in answered)
        )
    # #3887 — the family line above is the REQUESTED judge's. A model of
    # another family that answered with no failover notice (glm-5.3 served
    # as deepseek-flash, 06/12) is counted, as #3852 decided for a third
    # family, but the header says it: condition 2 reads families from labels.
    other_family = _answered_outside_family(rows, meta.get("judge_family"))
    for model, (family, doc_ids) in sorted(other_family.items()):
        lines.append(
            f"- **Servi par une autre famille que celle du juge** : `{model}` "
            f"(famille `{family}`) sur {len(doc_ids)} document(s) — "
            + ", ".join(sorted(doc_ids))
        )
    # #3852 — a substitution is named in the table, refused or not: a reader
    # of a panel must see that the judge was served by another model than the
    # announced one, and which documents the refusal took.
    # #3859 — the header says which state the notice was in: a header that
    # was read and set none ("absent"), a header nobody could read
    # ("illisible"), a header that was read ("lisible"). The three are
    # different facts, and the header is where a reader forms the diagnosis.
    failover_models = sorted(
        {model for row in rows for model in (row.get("failover_models") or [])}
    )
    problems: Dict[str, List[str]] = {}
    nameless: List[str] = []
    absent: List[str] = []
    for row in rows:
        problem = row.get("failover_notice_problem")
        if problem:
            problems.setdefault(str(problem), []).append(str(row["opaque_id"]))
        state = judge_failover.notice_state(row)
        if state == judge_failover.NOTICE_READABLE and not (
            row.get("failover_models") or []
        ):
            nameless.append(str(row["opaque_id"]))
        elif state == judge_failover.NOTICE_ABSENT:
            absent.append(str(row["opaque_id"]))
    refused_model = sorted(
        str(row["opaque_id"])
        for row in rows
        if judge_failover.REFUSED_FOR_MODEL in _row_refusal_causes(row)
    )
    refused_notice = sorted(
        str(row["opaque_id"])
        for row in rows
        if judge_failover.REFUSED_FOR_NOTICE in _row_refusal_causes(row)
    )
    refused_strict = sorted(
        str(row["opaque_id"])
        for row in rows
        if judge_failover.REFUSED_FOR_STRICT in _row_refusal_causes(row)
    )
    if meta.get("judge_strict"):
        # #3887 — printed only when recorded: a pass from before the flag was
        # not strict, and saying so would be a claim the meta never made.
        lines.append(
            f"- Juge strict : un enregistrement servi par un autre modèle que "
            f"`{meta['judge_model']}` est refusé, jamais compté (#3887)"
        )
    if meta.get("judge_stream"):
        # #3942 — printed only when recorded, like the strict line.
        lines.append(
            "- Appel en flux : chaque réponse a été lue sur un flux et "
            "assemblée ; un flux inachevé est un appel échoué (#3942)"
        )
    # #3946 — a streamed usage that arrived incomplete: the cost of those
    # documents is not measured, and the two ways are not one fact (an object
    # whose prompt half reads 0 is a shape the route had; no object at all
    # also covers a failed stream, whose bill nothing reports). Named per
    # document, like every other header fact the table carries.
    unmeasured: Dict[str, List[str]] = {}
    for row in rows:
        for kind in _usage_kinds(row):
            unmeasured.setdefault(kind, []).append(str(row["opaque_id"]))
    for kind, label in (
        (USAGE_PROMPT_ZERO, "objet d'usage arrivé avec `prompt_tokens` à 0"),
        (USAGE_ABSENT, "aucun objet d'usage sur le flux"),
    ):
        if unmeasured.get(kind):
            doc_ids = sorted(unmeasured[kind])
            lines.append(
                f"- **Coût du juge non mesuré** (#3946) — {label} : "
                f"{len(doc_ids)} document(s) : "
                + ", ".join(f"`{doc_id}`" for doc_id in doc_ids)
            )
    if failover_models:
        lines.append(
            "- Failover : l'en-tête de route `"
            + judge_failover.NOTICE_HEADER
            + "` a signalé une substitution — modèle(s) nommé(s) : "
            + ", ".join(f"`{model}`" for model in failover_models)
        )
    # #3942 — a streamed call carries no notice: a substitution is read in the
    # chunks' ``model`` or in the served-model header, and the line says so.
    stream_served = sorted(
        {model for row in rows for model in (row.get("stream_served_models") or [])}
    )
    if stream_served:
        lines.append(
            "- Substitution lue sur le flux : les fragments ou l'en-tête `"
            + SERVED_MODEL_HEADER
            + "` nomment un autre modèle que celui du fournisseur — "
            + ", ".join(f"`{model}`" for model in stream_served)
            + " (#3942)"
        )
    if nameless:
        lines.append(
            f"- Failover : en-tête de route `{judge_failover.NOTICE_HEADER}` lisible "
            f"sans modèle nommé — {len(nameless)} document(s) : "
            + ", ".join(sorted(nameless))
        )
    for problem in sorted(problems):
        lines.append(
            f"- Failover : en-tête de route `{judge_failover.NOTICE_HEADER}` "
            f"illisible — {problem} : " + ", ".join(sorted(problems[problem]))
        )
    if refused_model:
        lines.append(
            f"- Failover : {len(refused_model)} document(s) REFUSÉ(S) — le modèle qui "
            "a répondu ne peut pas être montré comme différent du pipeline : "
            + ", ".join(refused_model)
        )
    if refused_notice:
        lines.append(
            f"- Failover : {len(refused_notice)} document(s) REFUSÉ(S) — l'en-tête de "
            "route était présent et n'a pas pu être lu : " + ", ".join(refused_notice)
        )
    if refused_strict:
        lines.append(
            f"- Juge strict : {len(refused_strict)} document(s) REFUSÉ(S) — servi(s) "
            "par un autre modèle que le juge demandé : " + ", ".join(refused_strict)
        )
    absent_refused = sorted(
        set(absent) & (set(refused_model) | set(refused_notice) | set(refused_strict))
    )
    if absent_refused:
        lines.append(
            f"- Failover : en-tête de route `{judge_failover.NOTICE_HEADER}` absent — "
            f"{len(absent_refused)} document(s) : " + ", ".join(absent_refused)
        )
    lines.append(
        f"- Pipeline : `{meta['pipeline_model']}` (famille "
        f"`{meta['pipeline_family']}`) — la différence de famille est vérifiée"
    )
    # #4026 — printed only when recorded: a pass from before the stamp
    # carries nothing to say here, and writing `generic` on its behalf would
    # be a claim its meta never made.
    comparator = meta.get(ZEROSHOT_PROMPT_KEY)
    if isinstance(comparator, dict) and comparator.get("name"):
        lines.append(_comparator_line(comparator, len(rows)))
    lines.append(f"- Graine du tirage A/B : `{meta['seed']}` (par document)")
    lines.append(f"- Température du juge : {_temperature_label(meta)}")
    # #3887 — printed only when recorded: a pass from before the flag ran at
    # the default, and saying so here would be a claim the meta never made.
    if meta.get("judge_max_tokens"):
        lines.append(f"- Budget de sortie du juge : {meta['judge_max_tokens']} tokens")
    lines.append(
        "- Le juge a lu le **document source** (bloc `Document`, texte "
        "entier) : un M2 est vérifié contre lui, `document_quote` à l'appui"
    )
    lines.append(
        "- Cécité : **aveugle à l'ordre, pas au style** — les deux textes sont "
        "présentés comme `Texte 1` / `Texte 2`, sans nom d'arm ; la forme du "
        "rendu du pipeline reste reconnaissable, et l'identification du juge "
        "est enregistrée ci-dessous."
    )
    lines.append(f"- Commande : `{meta['command']}`")
    return lines


def _comparator_line(stamp: Mapping[str, Any], documents: int) -> str:
    """The table's line on the zero-shot comparator's prompt (#4026).

    A table is read for a margin over the zero-shot; which brief that
    zero-shot was given decides what the margin means, so the header says
    it. ``unstamped`` is printed as read — the answers were produced before
    the stamp existed — and is never rewritten as ``generic``.
    """
    name = str(stamp.get("name"))
    if name == UNSTAMPED_PROMPT:
        return (
            f"- Consigne du zero-shot comparé : `unstamped` — les {documents} "
            "réponse(s) zero-shot jugées portent l'empreinte d'aucune consigne "
            "(produites avant #4026) ; ce tableau ne les attribue à aucune"
        )
    sha = stamp.get("sha256")
    fingerprint = f" (empreinte `{str(sha)[:12]}`)" if sha else ""
    return (
        f"- Consigne du zero-shot comparé : `{name}`{fingerprint} — les "
        f"{documents} réponse(s) zero-shot jugées ont été produites sous "
        "cette consigne (#4026) ; lu sur une autre consigne, ce tableau "
        "n'est pas ce tableau"
    )


def _temperature_label(meta: Dict[str, Any]) -> str:
    """How the judge sampled (#3423): a pass at the provider's default
    temperature moves more between two passes than the pipeline moved
    between two cycles, so the table says which one it was."""
    if "judge_temperature" not in meta:
        return "non enregistrée (passage antérieur à #3423 : défaut du fournisseur)"
    value = meta["judge_temperature"]
    if value is None:
        return "défaut du fournisseur (non fixée)"
    return f"`{value}`"


def parse_temperature(text: str) -> Optional[float]:
    """``--judge-temperature``: a number, or ``provider`` for the default."""
    if text.strip().lower() == "provider":
        return None
    try:
        value = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError(
            f"temperature must be a number or 'provider', got {text!r}"
        )
    if value < 0:
        raise argparse.ArgumentTypeError(f"temperature must be >= 0, got {value}")
    return value


def _temperature_arg(value: Optional[float]) -> str:
    return "provider" if value is None else f"{value:g}"


def _directory_arg(flag: str, path: Path) -> str:
    """A directory for the recorded command (#3980).

    The command is replayed as typed, so a directory it does not carry is
    resolved against a default that may move: the i139 passes recorded no
    ``--zeroshot-dir`` and were re-run against an empty default directory.
    The three directories a pass read therefore ride in the command. A path
    with a space is quoted, so the recorded line parses back.
    """
    text = str(path)
    if any(character.isspace() for character in text):
        return f' {flag} "{text}"'
    return f" {flag} {text}"


def _append_body(
    lines: List[str], rows: Sequence[Dict[str, Any]], meta: Dict[str, Any]
) -> None:
    lines.append("## Par document")
    lines.append("")
    lines.append(
        "| doc | verdict | persona en échec | ID juge | S | M | sévère | "
        "modéré | items tombés | coût pipeline | coût zero-shot |"
    )
    lines.append("|---|---|---|---|---|---|---|---|---|---|---|")
    for row in rows:
        counts = _count_codes(row.get("kept") or [])
        severity = _count_severities(row.get("kept") or [])
        ident = "ok" if row.get("identification_ok") else "**inversée**"
        state_cell = f"`{row.get('state')}`"
        if _label_differs(row):
            state_cell += f" (juge : `{row['reported_state']}`)"
        votes = (row.get("consensus") or {}).get("votes")
        if votes:
            parsed = votes.get("parsed", 0)
            state_cell += (
                f" · votes : surplus {votes.get('core', 0)}/{parsed}, "
                f"sévère {votes.get('severe', 0)}/{parsed}"
            )
            if row["consensus"].get("fragile"):
                state_cell += " **fragile**"
        if row.get("stop_reason") in TRUNCATION_STOP_REASONS:
            state_cell += " **(tronquée à la limite de sortie)**"
        elif row.get("state") == "UNPARSED" and row.get("reported_state"):
            state_cell += f" (état hors grille : `{row['reported_state']}`)"
        if row.get("failover_refused"):
            # #3852 — the row says why its verdict counts nowhere. The header
            # names the document; the cell names the reason, where the reader
            # stands. #3859 — the two causes do not read alike: a notice
            # nobody could read is not a model of the pipeline's family.
            causes = _row_refusal_causes(row)
            reasons = []
            if judge_failover.REFUSED_FOR_MODEL in causes:
                reasons.append(
                    "le modèle ayant répondu n'est pas montré différent du pipeline"
                )
            if judge_failover.REFUSED_FOR_NOTICE in causes:
                reasons.append("l'en-tête de route n'a pas pu être lu")
            if judge_failover.REFUSED_FOR_STRICT in causes:
                reasons.append("servi par un autre modèle que le juge demandé")
            state_cell += " **(refusé : " + " ; ".join(reasons) + ")**"
        if row.get("pipeline_degraded"):
            # #3458 — the arm's health, on the row itself: a state read
            # without this flag would mistake a broken render for the
            # pipeline's own doing.
            state_cell += " **(bras pipeline dégradé)**"
        if row.get("zeroshot_truncated"):
            # #3460 — the baseline's own truncation, on the row itself: a
            # verdict read without this flag counts a cut baseline as a
            # plain pipeline win.
            state_cell += " **(zero-shot tronqué)**"
        if row.get("status_code") not in (200, None):
            # A document whose call failed (a prompt over the judge's context
            # answers 400, a network fault 0) is UNPARSED — and the reader
            # must see WHY, not wonder (#3375 tranche 3: loud, never silent).
            state_cell += f" **(HTTP {row['status_code']})**"
        # #3599 — the failed persona reads sit on their OWN cell: the acts
        # rendered WITHOUT that read's input, and a reader of the verdict
        # must see which input was missing, never merged into the verdict.
        persona_cell = (
            "**en échec : "
            + ", ".join(f"`{name}`" for name in row["persona_failed"])
            + "**"
            if row.get("persona_failed")
            else "—"
        )
        lines.append(
            f"| `{row['opaque_id']}` | {state_cell} | {persona_cell} | "
            f"{ident} | "
            f"{counts['S']} | {counts['M']} | {severity['severe']} | "
            f"{severity['moderate']} | {len(row.get('dropped') or [])} | "
            f"{_money(row['costs'].get('pipeline'))} | "
            f"{_money(row['costs'].get('zeroshot'))} |"
        )
    lines.append("")

    lines.append("## Répartition des états (le chiffre qui décide)")
    lines.append("")
    distribution = _state_distribution(rows)
    for state in STATES:
        if distribution.get(state):
            lines.append(f"- `{state}` : **{distribution[state]}**")
    if distribution.get("UNPARSED"):
        failed = sum(1 for row in rows if row.get("status_code") not in (200, None))
        truncated = sum(
            1
            for row in rows
            if row.get("state") == "UNPARSED"
            and row.get("stop_reason") in TRUNCATION_STOP_REASONS
        )
        unreadable = distribution["UNPARSED"] - failed - truncated
        detail = []
        if failed:
            detail.append(f"{failed} appel(s) échoué(s), sans réponse du juge")
        if truncated:
            detail.append(
                f"{truncated} réponse(s) tronquée(s) à la limite de sortie "
                f"({meta.get('judge_max_tokens') or JUDGE_MAX_TOKENS} tokens)"
            )
        if unreadable:
            detail.append(f"{unreadable} réponse(s) illisible(s)")
        lines.append(
            f"- `UNPARSED` : **{distribution['UNPARSED']}** — "
            + " ; ".join(detail)
            + ", comptés comme tels et jamais convertis en verdict"
        )
    fragile = [
        row["opaque_id"] for row in rows if (row.get("consensus") or {}).get("fragile")
    ]
    if fragile:
        lines.append(
            f"- **fragiles** (minorité d'au moins un tiers des passages sur une "
            f"question décisive) : **{len(fragile)}** document(s) — "
            + ", ".join(f"`{doc_id}`" for doc_id in fragile)
            + " ; leur état est celui de la majorité, et un changement d'état "
            "sur eux ne compte pas pour la condition 2"
        )
    degraded = [row["opaque_id"] for row in rows if row.get("pipeline_degraded")]
    if degraded:
        lines.append(
            f"- **bras pipeline dégradé** : **{len(degraded)}** document(s) — "
            + ", ".join(f"`{doc_id}`" for doc_id in degraded)
            + " ; comptés dans la répartition ci-dessus, mais jamais lus "
            "comme une victoire ou une défaite du pipeline sans ce drapeau "
            "(#3458 : un acte vide ET un signalement de dégradation)"
        )
    # #3599 — the summary counts and names the documents whose persona read
    # failed: the acts rendered, but without that read's input.
    persona_rows = [row for row in rows if row.get("persona_failed")]
    if persona_rows:
        by_persona: Dict[str, List[str]] = {}
        for row in persona_rows:
            for name in row["persona_failed"]:
                by_persona.setdefault(name, []).append(row["opaque_id"])
        detail = " ; ".join(
            f"**{name}** : " + ", ".join(f"`{doc_id}`" for doc_id in ids)
            for name, ids in sorted(by_persona.items())
        )
        lines.append(
            f"- **persona en échec** : **{len(persona_rows)}** document(s) — "
            + detail
            + " ; le rendu existe, mais il a été écrit sans l'entrée de la "
            "lecture en échec : un changement d'état sur ces documents se lit "
            "avec son entrée manquante (#3599 — pas un refus, le seuil "
            "DEGRADED_ARM_REFUSAL_THRESHOLD est inchangé)"
        )
    zs_truncated = [row["opaque_id"] for row in rows if row.get("zeroshot_truncated")]
    if zs_truncated:
        lines.append(
            f"- **zero-shot tronqué** : **{len(zs_truncated)}** document(s) — "
            + ", ".join(f"`{doc_id}`" for doc_id in zs_truncated)
            + " ; comptés dans la répartition ci-dessus, mais jamais comptés "
            "comme une victoire simple du pipeline : la baseline a été "
            "coupée à sa limite de sortie avant sa conclusion (#3460)"
        )
    differing = [row["opaque_id"] for row in rows if _label_differs(row)]
    if differing:
        lines.append(
            f"- étiquette du juge ≠ état dérivé : **{len(differing)}** "
            "document(s) — "
            + ", ".join(f"`{doc_id}`" for doc_id in differing)
            + " ; la répartition ci-dessus compte l'état dérivé"
        )
    lines.append("")

    lines.append("## Items par classe et par sévérité")
    lines.append("")
    for code in ITEM_CODES:
        total = sum(
            1
            for row in rows
            for item in (row.get("kept") or [])
            if item["code"] == code
        )
        lines.append(f"- **{code}** : {total}")
    lines.append("")

    lines.append("## Items tombés à la vérification mécanique")
    lines.append("")
    total_dropped = sum(len(row.get("dropped") or []) for row in rows)
    lines.append(
        f"**{total_dropped}** item(s) tombés — une citation introuvable n'est "
        "pas un détail de forme : elle retire l'item, et elle est comptée ici."
    )
    lines.append("")
    # #3968 — a quote that verifies in ANOTHER text than its field names is a
    # misplaced field, not an invented citation: the item is kept, only the
    # misfiled side is discarded, and the count sits beside the drops so a
    # re-filed quote is never silent.
    total_misplaced = sum(
        len(item.get("misplaced_sides") or [])
        for row in rows
        for item in (row.get("kept") or [])
    )
    lines.append(
        f"**{total_misplaced}** citation(s) verbatim rangées dans le mauvais "
        "champ — les mots existent dans un autre des trois textes : le côté "
        "fautif est écarté, l'item et son extrait requis sont conservés."
    )
    lines.append("")
    for row in rows:
        for drop in row.get("dropped") or []:
            lines.append(
                f"- `{row['opaque_id']}` — code `{drop.get('code')}` : "
                f"`{drop.get('reason')}`"
            )
        for item in row.get("kept") or []:
            for side in item.get("misplaced_sides") or []:
                lines.append(
                    f"- `{row['opaque_id']}` — code `{item.get('code')}` : "
                    f"`{side.get('reason')}` (côté `{side.get('side')}` écarté, "
                    f"verbatim dans `{side.get('found_in')}` ; item conservé)"
                )
    lines.append("")

    lines.append("## Coût par arm, et coût par état")
    lines.append("")
    pipeline_total = sum(
        row["costs"].get("pipeline") or 0
        for row in rows
        if row["costs"].get("pipeline")
    )
    zeroshot_total = sum(
        row["costs"].get("zeroshot") or 0
        for row in rows
        if row["costs"].get("zeroshot")
    )
    lines.append(f"- pipeline : **{pipeline_total:.4f} $**")
    lines.append(f"- zero-shot : **{zeroshot_total:.4f} $**")
    # #3946, #3950 — a row whose cost is ``None`` is not a zero: the line says
    # what its figure covers and why the others stand outside it, and prints
    # no figure at all when nothing was measured.
    lines.append(_judge_total_line(rows, meta))
    lines.append("")
    for state in STATES:
        in_state = [
            row["costs"].get("pipeline")
            for row in rows
            if row.get("state") == state and row["costs"].get("pipeline") is not None
        ]
        if in_state:
            mean = sum(in_state) / len(in_state)
            lines.append(
                f"- coût pipeline moyen, `{state}` : **{mean:.4f} $** "
                f"({len(in_state)} document(s)) — un surplus qui ne se trouve "
                "que sur les documents chers est une corrélation avec la "
                "longueur, pas un surplus"
            )
    lines.append("")

    lines.append("## Conclusion")
    lines.append("")
    lines.append(meta.get("conclusion") or _dominant_nature(rows))
    lines.append("")


def _label_differs(row: Dict[str, Any]) -> bool:
    """True when the judge's in-grid label is not the derived state (#3417)."""
    reported = row.get("reported_state")
    return reported in STATES and reported != row.get("state")


def _count_codes(items: Sequence[Dict[str, Any]]) -> Dict[str, int]:
    return {
        "S": sum(1 for item in items if item["code"].startswith("S")),
        "M": sum(1 for item in items if item["code"].startswith("M")),
    }


def _count_severities(items: Sequence[Dict[str, Any]]) -> Dict[str, int]:
    return {
        "severe": sum(1 for item in items if item.get("severity") == SEVERITY_SEVERE),
        "moderate": sum(
            1 for item in items if item.get("severity") == SEVERITY_MODERATE
        ),
    }


def _state_distribution(rows: Sequence[Dict[str, Any]]) -> Dict[str, int]:
    distribution: Dict[str, int] = {}
    for row in rows:
        state = row.get("state") or "UNPARSED"
        distribution[state] = distribution.get(state, 0) + 1
    return distribution


def _dominant_nature(rows: Sequence[Dict[str, Any]]) -> str:
    """The grid's §4 phrase: name the dominant surplus nature, say nothing else."""
    totals: Dict[str, int] = {}
    for row in rows:
        for item in row.get("kept") or []:
            totals[item["code"]] = totals.get(item["code"], 0) + 1
    surplus = {code: n for code, n in totals.items() if code.startswith("S")}
    if not surplus:
        return (
            "Aucun item de surplus n'a survécu à la vérification : la table ne "
            "nomme pas de nature dominante."
        )
    code = max(surplus, key=lambda key: surplus[key])
    return (
        f"Nature dominante du surplus : **{code}** ({surplus[code]} item(s) "
        "vérifié(s)). La table ne dit rien de la qualité interprétative absolue "
        "des actes, ni de l'exactitude historique des lectures (§1)."
    )


# ---------------------------------------------------------------------------
# #3417 — re-render a pass from its stored rows, and compare two passes
# ---------------------------------------------------------------------------

META_FILENAME = "META.json"
# STABILITY.json is this script's own comparison report (#3543), written beside
# the rows of a consensus: a directory once compared must still be readable.
_NON_ROW_FILES = frozenset({META_FILENAME, "attempts-state.json", "STABILITY.json"})


def _refuse_directory_comparator_mix(left: Path, right: Path) -> None:
    """Compare recorded provenance before producing a stability report."""

    def prompt(directory: Path) -> str:
        meta_path = directory / META_FILENAME
        meta = load_json(meta_path) if meta_path.exists() else {}
        return recorded_comparator_prompt(meta)

    refuse_comparator_mix(
        prompt(left), prompt(right), side_a=str(left), side_b=str(right)
    )


def _refuse_unreadable_notice(row: Dict[str, Any]) -> None:
    """The rule of #3859 applied to a stored row, at read time.

    A record the code before #3859 counted — an unreadable notice, no stored
    refusal — is refused when the reading code meets it again: the notice is
    a fact of the record, not of the pass that judged it. A stored refusal
    stands: the row is not refused twice, and the reason keeps its cause.
    """
    if row.get("failover_refused"):
        return
    reason = judge_failover.unreadable_refusal(row)
    if not reason:
        return
    row["failover_refused"] = reason
    row["failover_refused_kind"] = judge_failover.REFUSED_FOR_NOTICE
    _refused_row(row, reason)


def load_rows(
    out_dir: Path, panel: Optional[Sequence[str]] = None
) -> List[Dict[str, Any]]:
    """The rows a pass wrote, in panel order when a panel is given.

    A row whose notice nobody could read is refused as it is read (#3859):
    the rule belongs to the reading code, not to the pass that judged.
    """
    if panel is not None:
        missing = [doc for doc in panel if not (out_dir / f"{doc}.json").exists()]
        if missing:
            raise SystemExit(
                f"{len(missing)} panel row(s) absent from {out_dir}: "
                f"{', '.join(missing)} — a re-render covers the panel or nothing"
            )
        paths = [out_dir / f"{doc}.json" for doc in panel]
    else:
        paths = sorted(
            path for path in out_dir.glob("*.json") if path.name not in _NON_ROW_FILES
        )
    rows = [load_json(path) for path in paths]
    for row in rows:
        _refuse_unreadable_notice(row)
    return rows


def unjudged_documents(rows: Sequence[Dict[str, Any]]) -> Tuple[List[str], List[str]]:
    """``(failed, truncated)``: the documents of a pass that were not judged.

    A call that did not answer 200 failed; an answer cut at the output cap
    that could not be parsed is truncated; a record refused for the model
    that served it (#3852) failed too — the verdict counts nowhere. A record
    whose notice nobody could read is refused as well (#3859), and the rule
    reads the record itself: a row stored before that rule is refused when
    it is read back. A pass with any of them is not a measurement of the
    panel. The live pass exits on this rule and the cycle runner
    (``scripts/panel/run_cycle.py``) reads the same one on stored rows, so
    "this pass is complete" has one definition.
    """
    failed = [
        row["opaque_id"]
        for row in rows
        if row.get("status_code") != 200
        or row.get("failover_refused")
        or judge_failover.unreadable_refusal(row)
    ]
    truncated = [
        row["opaque_id"]
        for row in rows
        if row.get("status_code") == 200
        and row.get("state") == "UNPARSED"
        and row.get("stop_reason") in TRUNCATION_STOP_REASONS
    ]
    return failed, truncated


def is_empty_length_stop(record: Mapping[str, Any]) -> bool:
    """An answer that came back empty and stopped as a cut (#3887, c24).

    Measured on c24, z2 pass 6: ``answer`` null, ``stop_reason`` ``length``,
    51.8 s where the family's healthy answers took 131-219 s, usage 0/0. That
    is an empty answer, not 65,536 tokens spent; it is retried once before it
    counts as cut.
    """
    return (
        record.get("status_code") == 200
        and not str(record.get("answer") or "").strip()
        and record.get("stop_reason") in TRUNCATION_STOP_REASONS
    )


def describe_cut(row: Mapping[str, Any], max_tokens: int) -> str:
    """What a truncated record holds, for the pass's log line (#3887, c24).

    « cut at N output tokens » only when the record's own completion count
    reaches the budget. Otherwise the line names what the record holds: the
    stop reason, empty or not, the elapsed time and the usage the provider
    reported — a sidecar's usage counters were not a measure on c24, so a 0
    is printed as reported, never read as a cap.
    """
    doc = str(row.get("opaque_id"))
    completion = row.get("completion_tokens")
    if isinstance(completion, int) and completion >= max_tokens:
        return f"{doc}: cut at {max_tokens} output tokens"
    answer = str(row.get("answer") or "")
    body = "empty answer" if not answer.strip() else f"answer of {len(answer)} chars"
    retried = " (after one retry)" if row.get("empty_length_retry") else ""
    return (
        f"{doc}: stop `{row.get('stop_reason')}`, {body}{retried}, "
        f"{row.get('elapsed_seconds')} s, usage reported "
        f"{row.get('prompt_tokens')}/{completion} tokens"
    )


def rederive_row_state(row: Dict[str, Any]) -> str:
    """The derived state of a stored row — the same rule as a live pass.

    A row whose answer never parsed (failed call, truncated answer) or whose
    label left the grid stays ``UNPARSED``: there is nothing to derive from.
    """
    reported = row.get("reported_state")
    consensus = row.get("consensus") or {}
    if consensus.get("votes"):
        # #3423 — a consensus row is decided by its passes' votes, not by
        # the recurring items it lists.
        return state_from_votes(consensus["votes"])
    if reported in STATES:
        return derive_state(row.get("kept") or [], str(reported))
    return "UNPARSED"


def rerender(
    out_dir: Path, panel: Optional[Sequence[str]] = None
) -> Tuple[List[Dict[str, Any]], str]:
    """Re-derive every row's state and rewrite the table — no judge call.

    The rows are rewritten with the derived ``state`` (the judge's label is
    already kept as ``reported_state``, so nothing is lost), and the table the
    pass first wrote is preserved once as ``TABLE.before-rerender.md`` before
    the new one replaces it.
    """
    rows = load_rows(out_dir, panel)
    for row in rows:
        row["state"] = rederive_row_state(row)
        (out_dir / f"{row['opaque_id']}.json").write_text(
            json.dumps(row, ensure_ascii=False, indent=1), encoding="utf-8"
        )
    table_path = out_dir / "TABLE.md"
    preserved = out_dir / "TABLE.before-rerender.md"
    recorded_header: Optional[str] = None
    meta_path = out_dir / META_FILENAME
    if meta_path.exists():
        meta = load_json(meta_path)
    else:
        # A pass from before #3417 stored no meta: its own header, verbatim.
        if not table_path.exists():
            raise SystemExit(
                f"{out_dir} carries neither {META_FILENAME} nor TABLE.md — the "
                "re-render cannot say which judge produced these rows"
            )
        recorded_header = table_path.read_text(encoding="utf-8").split(
            "\n## Par document", 1
        )[0]
        meta = {}
    meta["rerendered_from"] = out_dir.name
    if table_path.exists() and not preserved.exists():
        preserved.write_text(table_path.read_text(encoding="utf-8"), encoding="utf-8")
    table = render_table(rows, meta, recorded_header=recorded_header)
    table_path.write_text(table, encoding="utf-8")
    return rows, table


def panel_texts(
    doc_ids: Sequence[str],
    states_dir: Path,
    signatures_dir: Path,
    zeroshot_dir: Path,
    document_loader: Optional[Callable[[Sequence[str]], Dict[str, str]]] = None,
) -> Dict[str, Tuple[str, str, str]]:
    """``{doc_id: (pipeline_text, zeroshot_text, document_text)}`` — no call.

    The three texts a verification reads, rebuilt from what the pass itself
    read: the state dump and its signature (the fiche's full-text section,
    one producer), the stored zero-shot answer, and the source document
    decrypted in memory. ``--reverify`` (#3968) needs them to re-run the
    citation rule on stored answers, so no paid call — and no second corpus
    reader — is involved.
    """
    loader = document_loader or load_document_texts
    texts: Dict[str, Tuple[str, str, str]] = {}
    documents = loader(list(doc_ids))
    absent = [doc_id for doc_id in doc_ids if doc_id not in documents]
    if absent:
        raise SystemExit(
            f"{len(absent)} document(s) the corpus does not carry: "
            f"{', '.join(absent)} — a re-verification cannot read a text it "
            "does not have"
        )
    missing: List[str] = []
    for doc_id in doc_ids:
        state_path = states_dir / f"state_full_{doc_id}.json"
        zs_path = zeroshot_dir / f"{doc_id}.json"
        if not state_path.exists():
            missing.append(f"{doc_id} (no state dump)")
            continue
        if not zs_path.exists():
            missing.append(f"{doc_id} (no zero-shot answer)")
            continue
        signature_path = signatures_dir / f"signature_{doc_id}.json"
        signature = load_json(signature_path) if signature_path.exists() else {}
        zeroshot = load_json(zs_path)
        # #3968 — a zero-shot arm that FAILED is a wrong arm output, not an
        # empty one: the record says the request did not succeed. The live
        # path refuses the same shape (no answer, HTTP failure), so the
        # re-verification refuses it too rather than re-reading a failed arm.
        status_code = zeroshot.get("status_code")
        if status_code is not None and status_code != 200:
            missing.append(f"{doc_id} (zero-shot request failed: HTTP {status_code})")
            continue
        if not str(zeroshot.get("answer") or "").strip():
            missing.append(f"{doc_id} (no zero-shot answer)")
            continue
        texts[doc_id] = (
            pipeline_text_from_state(load_json(state_path), signature),
            str(zeroshot.get("answer") or ""),
            documents[doc_id],
        )
    if missing:
        raise SystemExit(
            f"{len(missing)} panel document(s) without an arm output: "
            f"{', '.join(missing)} — a re-verification covers the panel or "
            "nothing"
        )
    return texts


#: The rule that re-derives stored rows (#3968). Rows re-verified under it
#: carry it in ``reverification`` so a reader knows which rule kept an item.
REVERIFY_RULE = "3968"


def reverify_rows(
    rows: Sequence[Dict[str, Any]],
    texts: Mapping[str, Tuple[str, str, str]],
) -> List[Dict[str, Any]]:
    """Re-run the citation rule and the state rule on STORED answers (#3968).

    Rows are rewritten in place and returned. A row with no ``reported_state``
    was refused or unparsed when it was read — it carries no verified items
    to re-derive — so it is left exactly as it was. Everything else is
    recomputed from its own ``answer``, and ``reverification`` records what
    moved, so a before/after claim cites the row instead of a memory.
    """
    for row in rows:
        if "reported_state" not in row:
            continue
        doc_id = str(row.get("opaque_id") or "")
        if doc_id not in texts:
            continue
        pipeline_text, zeroshot_text, document_text = texts[doc_id]
        try:
            parsed = parse_judge_answer(str(row.get("answer") or ""))
        except JudgeUnparsed:
            continue
        kept, dropped = validate_items(
            parsed.get("items") or [], pipeline_text, zeroshot_text, document_text
        )
        reported = str(parsed.get("state") or "").strip()
        state = derive_state(kept, reported) if reported in STATES else "UNPARSED"
        previous = row.get("reverification")
        if previous is None:
            previous = {}
        elif not isinstance(previous, dict):
            # A block that is not an object carries no before values: the
            # run's own first values would be lost, and the second run would
            # record the first run's results as the original ones. Refused.
            raise SystemExit(
                f"row {doc_id}: `reverification` is not an object — the before "
                "values of this row cannot be read, so it is not re-verified"
            )
        row["reverification"] = {
            "rule": REVERIFY_RULE,
            "kept_before": previous.get("kept_before", len(row.get("kept") or [])),
            "kept_after": len(kept),
            "dropped_before": previous.get(
                "dropped_before", len(row.get("dropped") or [])
            ),
            "dropped_after": len(dropped),
            "misplaced_sides": sum(
                len(item.get("misplaced_sides") or []) for item in kept
            ),
            "state_before": previous.get("state_before", row.get("state")),
            "state_after": state,
        }
        row["kept"] = kept
        row["dropped"] = dropped
        row["state"] = state
    return list(rows)


#: The sources a proven pipeline text can come from (#3968). The
#: fingerprint decides, never the name: a text is used only when its SHA-256
#: equals the pass's recorded one. ``both`` is recorded when the designated
#: and the rebuilt text are the same text for a document.
DESIGNATED_SOURCE = "designated"
REBUILT_SOURCE = "rebuilt"
BOTH_SOURCES = "both"

#: The state of a zero-shot text in a re-verification (#3980). The zero-shot
#: arm has one source — the directory the pass was given — so the record says
#: whether the text read there is the one the judge read (``proven``), or
#: whether the pass recorded no fingerprint to prove it with (``unproven``).
#: ``unproven`` is never read as a proof and never refuses a pass: a pass
#: recorded before #3980 carries no fingerprint, and refusing it would punish
#: the record's age.
ZEROSHOT_PROVEN = "proven"
ZEROSHOT_UNPROVEN = "unproven"


def load_designated_texts(directory: Path, doc_ids: Sequence[str]) -> Dict[str, str]:
    """``{doc_id: text}`` read from ``<directory>/<doc_id>.txt``.

    A designated text is one a renderer other than this checkout's produced:
    #3932 re-rendered the non-argumentative notice, and measured on
    2026-12-11, 24 of the 43 recorded passes of c23b, c24 and c25 judged a
    text today's renderer does not rebuild. The bytes are read as bytes and
    decoded — a newline translation would change the very bytes the
    fingerprint is taken over.
    """
    texts: Dict[str, str] = {}
    for doc_id in doc_ids:
        path = directory / f"{doc_id}.txt"
        if path.exists():
            texts[doc_id] = path.read_bytes().decode("utf-8")
    return texts


def reverify(
    out_dir: Path,
    texts: Mapping[str, Tuple[str, str, str]],
    panel: Optional[Sequence[str]] = None,
    *,
    destination: Path,
    designated: Optional[Mapping[str, str]] = None,
    compare_with: Optional[Path] = None,
) -> Tuple[List[Dict[str, Any]], str]:
    """Reverify stored answers into a new directory, leaving the pass untouched.

    The judged pipeline text is PROVEN before anything is written. The text
    this checkout rebuilds is used only when its SHA-256 equals the pass's
    recorded fingerprint; a designated text (another renderer — #3932 and
    before) is used when IT equals it. A document neither reproduces is
    refused, and the refusal names the pass: no pass is ever re-verified on
    today's text.

    The ZERO-SHOT text the judge read is proven the same way (#3980): the
    citation rule reads that text too, so a directory holding another
    campaign's answer for the same id would have the rule checked against a
    text the judge never read. A recorded fingerprint the directory given
    does not reproduce is refused; a pass that recorded none is marked
    ``unproven`` — never reported proven, never refused.

    Nothing is written before every check passes, and what is written lands
    in one go: the destination appears whole or not at all.
    """
    if compare_with is not None:
        _refuse_directory_comparator_mix(out_dir, compare_with)
    if destination.exists():
        raise SystemExit(f"{out_dir}: the destination already exists: {destination}")
    if destination.resolve().is_relative_to(out_dir.resolve()):
        raise SystemExit(
            f"{out_dir}: the destination lies inside the pass: {destination}"
        )
    rows = load_rows(out_dir, panel)
    table_path = out_dir / "TABLE.md"
    preserved = out_dir / "TABLE.before-reverify.md"
    meta_path = out_dir / META_FILENAME
    recorded_header: Optional[str] = None
    if meta_path.exists():
        meta = load_json(meta_path)
    else:
        # A pass from before #3417 stored no meta (#3968 takes the route
        # ``rerender`` takes): its own header, verbatim, names the judge. A
        # pass with neither carries nothing a table could say about its rows.
        if not table_path.exists():
            raise SystemExit(
                f"{out_dir} carries neither {META_FILENAME} nor TABLE.md — the "
                "re-verification cannot say which judge produced these rows"
            )
        recorded_header = table_path.read_text(encoding="utf-8").split(
            "\n## Par document", 1
        )[0]
        meta = {}
    if meta.get("consensus_of"):
        raise SystemExit(
            f"{out_dir}: a consensus cannot be reverified; reverify its passes"
        )
    fingerprints = (meta.get("pipeline_run") or {}).get("input_fingerprint")
    if not isinstance(fingerprints, dict):
        raise SystemExit(f"{out_dir}: the pass has no pipeline input fingerprint")
    # The proof, document by document. The designated text is tried first
    # when there is one, the rebuilt text then; the source is recorded, so a
    # reader knows which rendering each pass judged — and ``both`` when the
    # two renderings are the same text for a document.
    proven: Dict[str, Tuple[str, str, str]] = {}
    sources: Dict[str, str] = {}
    unproven: List[str] = []
    for row in rows:
        doc_id = row["opaque_id"]
        expected = fingerprints.get(doc_id)
        candidates: List[Tuple[str, str]] = []
        if designated is not None and doc_id in designated:
            candidates.append((DESIGNATED_SOURCE, designated[doc_id]))
        candidates.append((REBUILT_SOURCE, texts[doc_id][0]))
        chosen: Optional[Tuple[str, str]] = None
        reproduced: List[str] = []
        for source, text in candidates:
            if (
                expected
                and hashlib.sha256(text.encode("utf-8")).hexdigest() == expected
            ):
                reproduced.append(source)
                if chosen is None:
                    chosen = (source, text)
        if chosen is None:
            if not expected:
                unproven.append(f"{doc_id} (no fingerprint recorded)")
            else:
                unproven.append(
                    f"{doc_id} (fingerprint not reproduced by: "
                    f"{', '.join(source for source, _ in candidates)})"
                )
            continue
        sources[doc_id] = BOTH_SOURCES if len(reproduced) > 1 else reproduced[0]
        proven[doc_id] = (chosen[1], texts[doc_id][1], texts[doc_id][2])
    if unproven:
        raise SystemExit(
            f"{out_dir}: REFUSED — the pipeline text this pass judged cannot be "
            f"proven for {len(unproven)} document(s): {'; '.join(unproven)}. "
            "A designated rendering (--designated-pipeline-texts) is used only "
            "when it reproduces the recorded fingerprint; a pass is never "
            "re-verified on today's text."
        )
    # #3980 — the ZERO-SHOT text is proven the way the pipeline text is. The
    # citation rule reads that text too (``zeroshot_quote``, the misplaced
    # sides), so a directory holding another campaign's answer for the same
    # id would have the rule checked against a text the judge never read.
    # A recorded fingerprint that the directory does not reproduce is
    # refused, as loudly as the pipeline text. A pass recorded before #3980
    # carries no fingerprint: its text is marked ``unproven`` — never
    # reported proven, and never refused for a record it could not write.
    zeroshot_record = meta.get("zeroshot_input")
    if not isinstance(zeroshot_record, dict):
        zeroshot_record = {}
    zeroshot_fingerprints = zeroshot_record.get("fingerprint")
    if not isinstance(zeroshot_fingerprints, dict):
        zeroshot_fingerprints = {}
    zeroshot_sources: Dict[str, str] = {}
    zeroshot_mismatch: List[str] = []
    for row in rows:
        doc_id = row["opaque_id"]
        expected = zeroshot_fingerprints.get(doc_id)
        if not expected:
            zeroshot_sources[doc_id] = ZEROSHOT_UNPROVEN
            continue
        read = texts.get(doc_id)
        read_text = str(read[1]) if read is not None else ""
        if hashlib.sha256(read_text.encode("utf-8")).hexdigest() != expected:
            zeroshot_mismatch.append(doc_id)
            continue
        zeroshot_sources[doc_id] = ZEROSHOT_PROVEN
    if zeroshot_mismatch:
        raise SystemExit(
            f"{out_dir}: REFUSED — the zero-shot text this pass compared "
            f"against cannot be proven for {len(zeroshot_mismatch)} document(s): "
            f"{', '.join(zeroshot_mismatch)}. The directory given holds another "
            "answer for these ids than the one the judge read (the pass "
            "recorded it in `zeroshot_input`): give the directory the pass was "
            "given — it rides in its recorded command (#3980)."
        )
    rows = reverify_rows(rows, proven)
    meta["reverified_rule"] = REVERIFY_RULE
    meta["reverification_input"] = {
        "pipeline_text_source": sources,
        "zeroshot_text_source": zeroshot_sources,
    }
    table = render_table(rows, meta, recorded_header=recorded_header)
    outputs = {
        f"{row['opaque_id']}.json": json.dumps(row, ensure_ascii=False, indent=1)
        for row in rows
    }
    outputs[META_FILENAME] = json.dumps(meta, ensure_ascii=False, indent=1)
    outputs["TABLE.md"] = table
    if preserved.exists():
        outputs["TABLE.before-reverify.md"] = preserved.read_text(encoding="utf-8")
    elif table_path.exists():
        outputs["TABLE.before-reverify.md"] = table_path.read_text(encoding="utf-8")
    if compare_with is not None:
        outputs.update(
            stability_outputs(
                destination.name,
                rows,
                compare_with.name,
                load_rows(compare_with, panel),
            )
        )
    _publish(destination, outputs)
    return rows, table


def _publish(destination: Path, outputs: Mapping[str, str]) -> None:
    """Write ``outputs`` into ``destination``, whole or not at all.

    The directory is built beside the destination and moved onto it in one
    step: a write that fails leaves no half-written destination for a later
    reader to mistake for a complete re-verification.
    """
    destination.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(
        tempfile.mkdtemp(
            prefix=f".{destination.name}.reverify-", dir=destination.parent
        )
    )
    try:
        for name, content in outputs.items():
            (staging / name).write_text(content, encoding="utf-8")
        os.rename(staging, destination)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise


def _item_anchor(item: Dict[str, Any]) -> str:
    """The quote that identifies an item: the passage it points at.

    #3598 — an M1's identity is the DOCUMENT passage (``document_quote``),
    not the zero-shot's wording: six passes that point at the same passage
    but quote the zero-shot with different cuts are one item, and nesting
    zero-shot quotes split them into clusters too small to ever reach a
    majority. Measured on every recorded pass of c10-c15: every kept M1
    (1002 of 1002) carries a document_quote found in the document's
    raw_text (normalised), so the quote carries the passage's position; the
    36 M1 rows without one are all dropped rows, and an M1 with no document
    quote falls back to the zero-shot quote so identity stays defined.
    """
    if item.get("code") == "M1":
        return normalise(item.get("document_quote") or "") or normalise(
            item.get("zeroshot_quote") or ""
        )
    return normalise(item.get("pipeline_quote") or "")


def _same_item(a: Dict[str, Any], b: Dict[str, Any]) -> bool:
    """Same code, and one pass's anchor quote contains the other's.

    Containment, not equality: two passes over the same texts often cut the
    same passage a few words wider or narrower, and that is the same item.
    The anchor is the document passage for an M1 (#3598) and the pipeline
    side for every other code.
    """
    if a.get("code") != b.get("code"):
        return False
    qa, qb = _item_anchor(a), _item_anchor(b)
    return bool(qa and qb) and (qa in qb or qb in qa)


def compare_passes(
    rows_a: Sequence[Dict[str, Any]], rows_b: Sequence[Dict[str, Any]]
) -> List[Dict[str, Any]]:
    """Per document: how many items both passes kept, and both states."""
    by_id = {row["opaque_id"]: row for row in rows_b}
    report: List[Dict[str, Any]] = []
    for row in rows_a:
        other = by_id.get(row["opaque_id"])
        if other is None:
            continue
        items_a = list(row.get("kept") or [])
        remaining = list(other.get("kept") or [])
        stable: List[str] = []
        for item in items_a:
            for index, candidate in enumerate(remaining):
                if _same_item(item, candidate):
                    stable.append(str(item.get("code")))
                    del remaining[index]
                    break
        report.append(
            {
                "opaque_id": row["opaque_id"],
                "items_a": len(items_a),
                "items_b": len(other.get("kept") or []),
                "stable": len(stable),
                "stable_codes": stable,
                "state_a": rederive_row_state(row),
                "state_b": rederive_row_state(other),
                "label_a": row.get("reported_state"),
                "label_b": other.get("reported_state"),
                "consensus": bool(row.get("consensus") and other.get("consensus")),
                "fragile_a": bool((row.get("consensus") or {}).get("fragile")),
                "fragile_b": bool((other.get("consensus") or {}).get("fragile")),
            }
        )
    return report


def render_stability(report: Sequence[Dict[str, Any]], name_a: str, name_b: str) -> str:
    """The variance of the instrument, as counts — what a cycle delta can mean."""
    lines = [
        "# Stabilité du juge entre deux passages (#3417)",
        "",
        f"- Passage A : `{name_a}` · passage B : `{name_b}`",
        "- Un item est **stable** quand l'autre passage garde un item de même "
        "code dont la citation d'ancrage contient la sienne ou y est contenue "
        "(citation de l'analyse pour S* et M2, de la lecture pour M1).",
        "",
        "| doc | items A | items B | stables | état dérivé A | état dérivé B | "
        "étiquette A | étiquette B |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for entry in report:
        lines.append(
            f"| `{entry['opaque_id']}` | {entry['items_a']} | {entry['items_b']} | "
            f"{entry['stable']} | `{entry['state_a']}` | `{entry['state_b']}` | "
            f"`{entry['label_a']}` | `{entry['label_b']}` |"
        )
    total_a = sum(entry["items_a"] for entry in report)
    total_b = sum(entry["items_b"] for entry in report)
    total_stable = sum(entry["stable"] for entry in report)
    same_state = sum(1 for entry in report if entry["state_a"] == entry["state_b"])
    same_label = sum(1 for entry in report if entry["label_a"] == entry["label_b"])
    lines += [
        "",
        f"- items : **{total_stable}** stables sur {total_a} (A) et {total_b} (B)",
        f"- état dérivé identique : **{same_state}** document(s) sur {len(report)}",
        f"- étiquette du juge identique : **{same_label}** document(s) sur "
        f"{len(report)}",
    ]
    if report and all(entry.get("consensus") for entry in report):
        decided = [
            entry
            for entry in report
            if not entry.get("fragile_a") and not entry.get("fragile_b")
        ]
        contradicted = [e for e in decided if e["state_a"] != e["state_b"]]
        lines.append(
            f"- tranchés (non fragiles) des deux côtés : **{len(decided)}** "
            f"document(s), dont **{len(contradicted)}** d'états différents"
            + (
                " — " + ", ".join(f"`{e['opaque_id']}`" for e in contradicted)
                if contradicted
                else ""
            )
        )
    lines += [
        "",
        "Un écart entre deux cycles qui ne dépasse pas cet écart entre deux "
        "passages du même cycle ne mesure pas le pipeline.",
        "",
    ]
    return "\n".join(lines)


def stability_outputs(
    name_a: str,
    rows: Sequence[Dict[str, Any]],
    name_b: str,
    other_rows: Sequence[Dict[str, Any]],
) -> Dict[str, str]:
    """The stability report of two sets of rows, as files to write.

    #3543 — the same report as data: the condition-2 reader consumes states,
    not markdown. STABILITY.md is byte-identical to before.
    """
    report = compare_passes(rows, other_rows)
    return {
        "STABILITY.md": render_stability(report, name_a, name_b),
        "STABILITY.json": json.dumps(
            {"name_a": name_a, "name_b": name_b, "report": report},
            ensure_ascii=False,
            indent=1,
        ),
    }


def _write_stability(
    out_dir: Path,
    rows: Sequence[Dict[str, Any]],
    other_dir: Path,
    panel: Optional[Sequence[str]],
) -> None:
    _refuse_directory_comparator_mix(out_dir, other_dir)
    for name, content in stability_outputs(
        out_dir.name, rows, other_dir.name, load_rows(other_dir, panel)
    ).items():
        (out_dir / name).write_text(content, encoding="utf-8")
    print(f"stability written: {out_dir / 'STABILITY.md'}", flush=True)


# ---------------------------------------------------------------------------
# #3423 — the consensus of N passes over the same inputs
# ---------------------------------------------------------------------------
#
# Two passes of claude-sonnet-5-5 over identical inputs agreed on the derived
# state on 4 of 10 documents and kept 13 common items out of 28 and 24. The
# model refuses a fixed temperature, so each cycle is judged N times.
#
# What is aggregated was measured on six passes over the cycle-1 inputs, over
# the ten ways of splitting them into two independent triples:
#  - a consensus on ITEM IDENTITY (same code, contained quote) agreed with
#    itself on 5.4 documents of 10 — worse than one pass (5.9 over the 15
#    pairs): the same observation is quoted with a different span from one
#    pass to the next, so on one document all three passes kept a severe M1
#    and the item consensus kept none;
#  - a majority over each pass's two DECIDING QUESTIONS (« a verified S1/S2/S3
#    surplus? », « a verified severe item? ») agreed on 7 of 10 in every split;
#    restricted to documents where both questions are unanimous in both
#    triples, the two triples contradicted each other on 0 documents in 8
#    splits and 1 in 2. Six passes leave three documents split exactly 3/3 on
#    one question: those the judge itself does not decide.
# So each pass answers the two questions from ITS OWN verified items, the
# state is the majority answer, and a document is FRAGILE when, on either
# question, the minority reaches a third of the passes (at three passes: any
# dissent — the unanimity measured above; at six: two dissents or more, which
# on the cycle-1 inputs names exactly the three documents split 3/3). Labels
# are never averaged; items recurring across passes are still listed (with
# their support), as what the reader can check.


def _parsed(row: Dict[str, Any]) -> bool:
    return row.get("reported_state") in STATES and row.get("state") != "UNPARSED"


def pass_answers(row: Dict[str, Any]) -> Dict[str, bool]:
    """One pass's answers to the two questions the state rule asks (#3417)."""
    kept = row.get("kept") or []
    return {
        "core": any(item.get("code") in CORE_SURPLUS_CODES for item in kept),
        "severe": any(item.get("severity") == SEVERITY_SEVERE for item in kept),
        "abstain": not kept and row.get("reported_state") == "BOTH_ABSTAIN",
    }


def state_from_votes(votes: Dict[str, int]) -> str:
    """The consensus state: the majority answer of the passes that parsed."""
    parsed = votes.get("parsed", 0)
    if parsed < votes.get("need", 1):
        return "UNPARSED"  # fewer passes read it than the majority needs

    def majority(key: str) -> bool:
        return votes.get(key, 0) * 2 > parsed

    if majority("core"):
        return (
            "PIPELINE_SUPPLIES_WITH_GAP" if majority("severe") else "PIPELINE_SUPPLIES"
        )
    if majority("severe"):
        return "ZEROSHOT_WINS"
    return "BOTH_ABSTAIN" if majority("abstain") else "PARITY"


def votes_are_fragile(votes: Dict[str, int]) -> bool:
    """True when, on a deciding question, the minority reaches a third of the
    parsed passes — any dissent at three passes, two or more at six."""
    parsed = votes.get("parsed", 0)
    for key in ("core", "severe"):
        yes = votes.get(key, 0)
        if parsed and min(yes, parsed - yes) * 3 >= parsed:
            return True
    return False


def consensus_row(
    rows: Sequence[Dict[str, Any]], sources: Sequence[str]
) -> Dict[str, Any]:
    """One document's consensus over the rows of N passes.

    The state is the majority of the passes' answers to the two deciding
    questions (``pass_answers``), and the row is ``fragile`` when the minority
    on either reaches a third of the passes. Items that at least
    ``N // 2 + 1`` passes keep
    (``_same_item``) are listed with their support, the others as
    ``minority`` — listed, never deciding. A document that fewer than a
    majority of passes could read stays ``UNPARSED``.

    #3598 — an item's identity is the passage it points at (the document
    passage for an M1), and its centrality is the majority of its OWN
    cluster's members: a minority cluster whose members flag it central is
    listed "severe, minority" — it never decides (kept-ness stays the
    majority of the passes), but it is no longer erased. The state never
    reads the clusters: it stays the majority of the per-pass answers.
    """
    n = len(rows)
    need = n // 2 + 1
    first = rows[0]
    parsed = [row for row in rows if _parsed(row)]
    answers = [pass_answers(row) for row in parsed]
    votes = {
        key: sum(1 for answer in answers if answer[key])
        for key in ("core", "severe", "abstain")
    }
    votes.update({"parsed": len(parsed), "need": need})
    clusters: List[List[Tuple[int, Dict[str, Any]]]] = []
    for index, row in enumerate(parsed):
        for item in row.get("kept") or []:
            for cluster in clusters:
                if index not in {i for i, _ in cluster} and _same_item(
                    cluster[0][1], item
                ):
                    cluster.append((index, item))
                    break
            else:
                clusters.append([(index, item)])
    kept: List[Dict[str, Any]] = []
    minority: List[Dict[str, Any]] = []
    for cluster in clusters:
        item = dict(cluster[0][1])
        central_votes = sum(
            1 for _, member in cluster if member.get("on_central_thesis")
        )
        # #3598 — centrality is the CLUSTER'S OWN majority, not a majority of
        # the whole consensus: a cluster below ``need`` could never be
        # central however unanimous its members, so a minority of passes
        # flagging the same passage central was erased instead of listed.
        # Kept-ness stays ``support >= need``: a central minority cluster is
        # listed "severe, minority" and never decides.
        item["on_central_thesis"] = central_votes * 2 > len(cluster)
        item["severity"] = severity_of(item["code"], item["on_central_thesis"])
        item["support"] = len(cluster)
        (kept if len(cluster) >= need else minority).append(item)
    labels = [row["reported_state"] for row in parsed]
    reported = Counter(labels).most_common(1)[0][0] if labels else ""
    state = state_from_votes(votes)
    judge_costs = [row.get("judge_cost") for row in rows]
    # #3946 — the cases this document's passes met, so a consensus table's
    # header and total say what its cost leaves out, like a pass's do.
    usage_kinds = sorted({kind for row in rows for kind in _usage_kinds(row)})
    return {
        "opaque_id": first["opaque_id"],
        "positions": first.get("positions"),
        "identification_ok": first.get("identification_ok"),
        "state": state,
        "reported_state": reported,
        "kept": kept,
        "minority": minority,
        # Mechanical drops belong to each pass; they are counted there.
        "dropped": [],
        "costs": first.get("costs") or {},
        # #3458 — the arm's health crosses into the consensus with the row:
        # a degraded document is never read as a pipeline loss/win without
        # its flag, whichever pass produced the rows.
        "pipeline_degraded": bool(first.get("pipeline_degraded")),
        "pipeline_empty_acts": list(first.get("pipeline_empty_acts") or []),
        # #3489 — which half of the rule fired crosses with it, so the
        # consensus names an upstream death as an upstream death.
        "pipeline_upstream_failed": bool(first.get("pipeline_upstream_failed")),
        # #3599 — the failed persona reads cross with it too: a consensus
        # over passes that all read the same failed input names it once.
        "persona_failed": list(first.get("persona_failed") or []),
        # #3460 — the baseline's truncation crosses with it: a cut baseline
        # is never counted as a plain pipeline win, whichever pass produced
        # the rows.
        "zeroshot_truncated": bool(first.get("zeroshot_truncated")),
        # #3852 — the substitutions the passes read, and the documents a
        # refusal took: a consensus over passes the route served with another
        # model says so, and names it.
        "failover_models": sorted(
            {model for row in rows for model in (row.get("failover_models") or [])}
        ),
        # #3942 — the substitutions a streamed pass read in the stream itself.
        "stream_served_models": sorted(
            {model for row in rows for model in (row.get("stream_served_models") or [])}
        ),
        "failover_refused": sorted(
            {row["opaque_id"] for row in rows if row.get("failover_refused")}
        ),
        # #3859 — the same documents, per cause: a consensus over passes
        # refused for the model and for the notice names both.
        "failover_refused_by_kind": {
            kind: sorted(
                str(row["opaque_id"])
                for row in rows
                if kind in _row_refusal_causes(row)
            )
            for kind in judge_failover.REFUSAL_KINDS
        },
        "usage_incomplete": usage_kinds,
        "judge_cost": (
            round(sum(judge_costs), 6)
            if all(cost is not None for cost in judge_costs)
            else None
        ),
        "consensus": {
            "passes": n,
            "need": need,
            "parsed": len(parsed),
            "sources": list(sources),
            "votes": votes,
            "fragile": state != "UNPARSED" and votes_are_fragile(votes),
            "pass_states": [str(row.get("state")) for row in rows],
            "dropped_per_pass": [len(row.get("dropped") or []) for row in rows],
            # #3946 — per pass, aligned with ``sources``.
            "usage_incomplete_per_pass": [row.get("usage_incomplete") for row in rows],
        },
    }


def build_consensus(
    pass_dirs: Sequence[Path], out_dir: Path, panel: Optional[Sequence[str]] = None
) -> Tuple[List[Dict[str, Any]], str]:
    """Write the consensus rows and table of ``pass_dirs`` into ``out_dir``."""
    if len(pass_dirs) < 2:
        raise SystemExit("a consensus needs at least two passes (three advised)")
    resolved_out = out_dir.resolve()
    if any(path.resolve() == resolved_out for path in pass_dirs):
        raise SystemExit(
            f"{out_dir} is one of the passes: the consensus goes elsewhere"
        )
    first_rows = load_rows(pass_dirs[0], panel)
    ids = [row["opaque_id"] for row in first_rows]
    passes = [first_rows] + [load_rows(path, ids) for path in pass_dirs[1:]]
    sources = [path.name for path in pass_dirs]
    rows = [
        consensus_row([rows_of[i] for rows_of in passes], sources)
        for i in range(len(ids))
    ]
    meta_path = pass_dirs[0] / META_FILENAME
    recorded_header: Optional[str] = None
    if meta_path.exists():
        meta = load_json(meta_path)
    else:
        table_path = pass_dirs[0] / "TABLE.md"
        if not table_path.exists():
            raise SystemExit(
                f"{pass_dirs[0]} carries neither {META_FILENAME} nor TABLE.md — "
                "the consensus cannot say which judge produced these rows"
            )
        recorded_header = table_path.read_text(encoding="utf-8").split(
            "\n## Par document", 1
        )[0]
        meta = {}
    meta["consensus_of"] = sources
    meta["consensus_need"] = len(pass_dirs) // 2 + 1
    # #3639 review v4 — a consensus reads the pipeline run its PASSES judged:
    # the record propagates only when every pass carries the SAME one (the
    # consensus is then a reading of that run). A consensus over mixed runs
    # — or over passes that never recorded one — cannot name a run: named
    # exit, not a partial agreement presented as one.
    pass_records: List[Optional[Any]] = []
    pass_rules: List[Optional[Any]] = []
    pass_prompts: List[str] = []
    for pass_dir in pass_dirs:
        pass_meta_path = pass_dir / META_FILENAME
        pass_meta = load_json(pass_meta_path) if pass_meta_path.exists() else {}
        pass_records.append(pass_meta.get("pipeline_run"))
        pass_rules.append(pass_meta.get("reverified_rule"))
        pass_prompts.append(recorded_comparator_prompt(pass_meta))
    if len({json.dumps(rule, sort_keys=True) for rule in pass_rules}) != 1:
        raise SystemExit("the consensus mixes re-verification rules")
    # #4026 — the passes judged against ONE zero-shot prompt, or the consensus
    # is no reading: its META carries the first pass's comparator, so passes
    # judged against another would read as that one. `unstamped` and
    # `generic` are one comparator here too (passes re-run after the stamp
    # beside passes stored before it).
    if not all(same_comparator(name, pass_prompts[0]) for name in pass_prompts):
        mixed = ", ".join(
            f"{path.name}: `{name}`" for path, name in zip(pass_dirs, pass_prompts)
        )
        raise SystemExit(
            "the consensus mixes passes judged against different zero-shot "
            f"prompts (#4026) — {mixed}"
        )
    # #3543 item 2 — the refusal reads the PRESENCE of records, whichever
    # pass carries them: the old ``pass_records[0] is not None`` gate stayed
    # silent when the FIRST pass lacked the record and a later one had it,
    # contradicting the stated "refuses a mixed consensus".
    present = [record for record in pass_records if record is not None]
    if present and len(present) != len(pass_records):
        raise SystemExit(
            "the consensus mixes passes that recorded the judged pipeline "
            "run with passes that did not — which run it reads is unknown"
        )
    if not present:
        pass  # the c2-c21 shape: no pass recorded one; the consensus names none
    elif len({json.dumps(r, sort_keys=True) for r in pass_records}) != 1:
        raise SystemExit(
            "the consensus passes do not record ONE pipeline run — a consensus "
            "over different runs reads no single execution"
        )
    else:
        meta["pipeline_run"] = pass_records[0]
    table = render_table(rows, meta, recorded_header=recorded_header)
    serialized_rows = [json.dumps(row, ensure_ascii=False, indent=1) for row in rows]
    serialized_meta = json.dumps(meta, ensure_ascii=False, indent=1)
    out_dir.mkdir(parents=True, exist_ok=True)
    for row, serialized in zip(rows, serialized_rows):
        (out_dir / f"{row['opaque_id']}.json").write_text(serialized, encoding="utf-8")
    (out_dir / META_FILENAME).write_text(serialized_meta, encoding="utf-8")
    (out_dir / "TABLE.md").write_text(table, encoding="utf-8")
    return rows, table


# ---------------------------------------------------------------------------
# The run
# ---------------------------------------------------------------------------


def _judge_one(
    doc_id: str,
    pipeline_text: str,
    zeroshot_text: str,
    document_text: str,
    seed: int,
    answer: str,
) -> Dict[str, Any]:
    """Pure: one document's answer → its verified row (no I/O, no network)."""
    pos = positions(doc_id, seed)
    try:
        parsed = parse_judge_answer(answer)
    except JudgeUnparsed as exc:
        return {
            "opaque_id": doc_id,
            "positions": pos,
            "state": "UNPARSED",
            "identification_ok": None,
            "kept": [],
            "dropped": [{"index": None, "code": None, "reason": str(exc)}],
            "style_notes": [],
            "conclusion": "",
        }
    reported = str(parsed.get("identification") or "").strip()
    # The judge names a POSITION as "the analysis"; compare it with the draw.
    identification_ok = reported in ("1", "2") and int(reported) == pos["pipeline"]
    reported_state = str(parsed.get("state") or "").strip()
    kept, dropped = validate_items(
        parsed.get("items") or [], pipeline_text, zeroshot_text, document_text
    )
    # #3417 — the state is derived from the verified items, never copied from
    # the judge's label. A label outside the grid still makes the row
    # UNPARSED: an answer that broke the format is not read further.
    state = (
        derive_state(kept, reported_state) if reported_state in STATES else "UNPARSED"
    )
    return {
        "opaque_id": doc_id,
        "positions": pos,
        "reported_identification": reported,
        "identification_ok": identification_ok,
        "state": state,
        # What the judge wrote in ``state``: printed beside the derived state
        # when the two differ (#3417), and the refused word on an UNPARSED row.
        "reported_state": reported_state,
        "kept": kept,
        "dropped": dropped,
        "style_notes": [str(note) for note in (parsed.get("style_notes") or [])],
        "conclusion": str(parsed.get("conclusion") or "").strip(),
    }


def _refused_row(row: Dict[str, Any], reason: str) -> Dict[str, Any]:
    """A record refused for the model that served it (#3852).

    The answer stays on the row — an UNPARSED row with no answer kept cannot
    be diagnosed — but its verdict counts nowhere: no kept item, no reported
    state, so a re-render reads the row UNPARSED exactly like the live pass
    did, and the reason is the one drop it carries.
    """
    row["state"] = "UNPARSED"
    row["kept"] = []
    row["dropped"] = [{"index": None, "code": None, "reason": reason}]
    row.pop("reported_state", None)
    return row


def pipeline_run_record(
    documents: Sequence[Mapping[str, Any]],
    states_dir: Path,
    signatures_dir: Path,
    signatures: Mapping[str, Mapping[str, Any]],
) -> Dict[str, Any]:
    """#3639 review v4 — WHICH pipeline run the judge read.

    ``(pipeline_model, pipeline_family, seed, run_head)`` is the same on
    every stored META from c2 to c20: that tuple distinguishes neither two
    cycles nor one cycle judged against itself. What DOES identify the
    judged run is what the judge actually read: the states and signatures
    directories, the code_shas read from the signatures, and a fingerprint
    of the judged pipeline texts (sha256 of each document's arm text — the
    text itself stays out of the record, the ids are the panel's).
    """
    import hashlib

    code_shas = sorted(
        {
            str(sig["provenance"]["code_sha"])
            for sig in signatures.values()
            if isinstance(sig.get("provenance"), dict)
            and sig["provenance"].get("code_sha")
        }
    )
    fingerprint = {
        str(doc["opaque_id"]): hashlib.sha256(
            str(doc["pipeline_text"]).encode("utf-8")
        ).hexdigest()
        for doc in documents
    }
    canonical = json.dumps(fingerprint, sort_keys=True)
    return {
        "states_dir": str(states_dir),
        "signatures_dir": str(signatures_dir),
        "code_shas": code_shas,
        "input_fingerprint": fingerprint,
        "inputs_sha256": hashlib.sha256(canonical.encode("utf-8")).hexdigest(),
    }


def zeroshot_input_record(
    documents: Sequence[Mapping[str, Any]],
    zeroshot_dir: Path,
) -> Dict[str, Any]:
    """#3980 — WHICH zero-shot text the judge read, per document.

    ``pipeline_run`` proves the judged PIPELINE text and is compared as a
    whole by ``build_consensus`` (a consensus of passes that do not record
    one run refuses); it is left untouched. The zero-shot arm gets its own
    record: the directory the pass was given, and the SHA-256 of each
    document's zero-shot answer as the prompt carried it — the very string
    ``panel_texts`` reads back for a re-verification, so the two sides
    fingerprint the same bytes. The text itself stays out of the record; the
    ids are the panel's.
    """
    fingerprint = {
        str(doc["opaque_id"]): hashlib.sha256(
            str(doc.get("zeroshot_text") or "").encode("utf-8")
        ).hexdigest()
        for doc in documents
    }
    canonical = json.dumps(fingerprint, sort_keys=True)
    return {
        "dir": str(zeroshot_dir),
        "fingerprint": fingerprint,
        "inputs_sha256": hashlib.sha256(canonical.encode("utf-8")).hexdigest(),
    }


# ---------------------------------------------------------------------------
# #4169 — the judged text of a cycle is frozen once
# ---------------------------------------------------------------------------
#
# A cycle is judged over several days while pull requests merge. The judge
# read the text the code OF THE DAY rendered: on c28 a merge of the morning
# changed two words in the notes, and two passes of one cycle read two
# texts (9 documents of 10). The consensus then refused — rightly — after
# the calls were spent. Nothing said so when the pass started.
#
# The freeze: the first judged pass of a tag writes the ten rendered texts
# beside the states, with their fingerprints; every later pass, of ANY
# family, reads that copy and says, in one line, which documents today's
# rendering differs on. ``--rerender-text`` is the way out: it judges
# today's rendering, and it refuses to write in the directory of a pass
# that read the frozen copy.
#
# Only the pipeline arm moves with the code: the zero-shot arm is read from
# stored files (``zeroshot_input_record``) and the source document is
# decrypted in memory, so neither is frozen.

#: The frozen judged text sits beside the cycle's states.
JUDGED_TEXT_DIRNAME = "judged_text"

#: The manifest of a frozen judged text: one entry per document.
JUDGED_TEXT_MANIFEST = "MANIFEST.json"

#: The META key that says which judged text the pass read.
JUDGED_TEXT_KEY = "judged_text"

#: The judged text IS the cycle's frozen copy (the pass that froze it reads
#: it too — the two are the same text).
JUDGED_TEXT_FROZEN = "frozen"

#: The judged text is today's rendering: the frozen copy was ignored.
JUDGED_TEXT_RERENDERED = "rerendered"

#: There is no frozen copy for this pass: today's path.
JUDGED_TEXT_RENDERED = "rendered"


def judged_text_dir(
    states_dir: Path, explicit: Optional[Path] = None
) -> Optional[Path]:
    """The cycle's frozen judged-text directory, or None when there is none.

    A cycle's states live in ``panel_cycles/<tag>/states``; the frozen copy
    sits beside them, in ``panel_cycles/<tag>/judged_text/``. Any other
    states directory names no cycle to freeze for, and the pass keeps
    today's path — the fixtures and the dry-run are two of them.
    """
    if explicit is not None:
        return explicit
    if states_dir.name != "states" or states_dir.parent.parent.name != "panel_cycles":
        return None
    return states_dir.parent / JUDGED_TEXT_DIRNAME


def judged_text_sha256(text: str) -> str:
    """The fingerprint of a judged text — the same bytes the prompt carries."""
    return hashlib.sha256(str(text).encode("utf-8")).hexdigest()


def ensure_judged_text_gitignored(directory: Path) -> None:
    """Refuse a frozen judged text git would track.

    The frozen text is a rendering of the corpus: it stays under the
    ignored results root, like every other downstream artefact
    (privacy rule 3). A path outside the repository cannot be tracked by
    it and is accepted.
    """
    try:
        rel = directory.resolve().relative_to(REPO_ROOT.resolve()).as_posix()
    except ValueError:
        return
    probe = subprocess.run(
        ["git", "check-ignore", "-q", rel], cwd=REPO_ROOT, capture_output=True
    )
    if probe.returncode != 0:
        raise SystemExit(
            f"the frozen judged text would be tracked by git ({rel}): it "
            "carries the corpus — write it under "
            "argumentation_analysis/evaluation/results/"
        )


def write_judged_text_freeze(
    directory: Path, documents: Sequence[Mapping[str, Any]]
) -> Dict[str, Any]:
    """Write the judged texts and their fingerprints; the manifest comes last.

    The manifest is written after the texts: a reader that finds it knows
    the texts are there. A reader that finds a text without a manifest
    reads no frozen copy at all (the pass renders), so the two orders never
    disagree.
    """
    ensure_judged_text_gitignored(directory)
    directory.mkdir(parents=True, exist_ok=True)
    entries: Dict[str, Any] = {}
    for doc in documents:
        doc_id = str(doc["opaque_id"])
        text = str(doc["pipeline_text"])
        _atomic_text(directory / f"{doc_id}.txt", text)
        entries[doc_id] = {
            "sha256": judged_text_sha256(text),
            "bytes": len(text.encode("utf-8")),
        }
    manifest = {
        "frozen_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "documents": entries,
    }
    _atomic_text(
        directory / JUDGED_TEXT_MANIFEST,
        json.dumps(manifest, ensure_ascii=False, indent=1),
    )
    return manifest


def check_unmanifested_judged_text(
    directory: Path, documents: Sequence[Mapping[str, Any]]
) -> None:
    """Refuse to replace an unknown or different text without a manifest."""
    if not directory.is_dir():
        return
    expected = {str(doc["opaque_id"]): str(doc["pipeline_text"]) for doc in documents}
    conflicts = []
    for path in sorted(directory.glob("*.txt")):
        if (
            path.stem not in expected
            or path.read_text(encoding="utf-8") != expected[path.stem]
        ):
            conflicts.append(path.stem)
    if conflicts:
        raise SystemExit(
            f"Unmanifested judged texts differ or are unknown: {', '.join(conflicts)}. "
            "To keep deliberately prepared texts, write their manifest with "
            f"python scripts/dataset/freeze_judged_text.py {directory}; "
            "for an interrupted freeze, empty the folder before retrying."
        )


def read_judged_text_freeze(
    directory: Path, documents: Sequence[Mapping[str, Any]]
) -> Tuple[Dict[str, str], List[str]]:
    """The frozen texts, and the documents today's rendering differs on.

    A frozen copy that does not reproduce its own fingerprint is refused:
    a judged text nobody can prove is not a judged text. A frozen copy
    that does not carry a document of the panel is refused too — the
    cycle's panel changed under the freeze, and a pass that judged half
    frozen and half fresh texts would read as one reading.
    """
    manifest = load_json(directory / JUDGED_TEXT_MANIFEST)
    entries = manifest.get("documents")
    if not isinstance(entries, dict):
        raise SystemExit(
            f"the frozen judged text of {directory} carries no manifest of "
            "documents: the copy is not the one that was frozen"
        )
    frozen: Dict[str, str] = {}
    differing: List[str] = []
    for doc in documents:
        doc_id = str(doc["opaque_id"])
        entry = entries.get(doc_id)
        if not isinstance(entry, dict):
            raise SystemExit(
                f"the frozen judged text of {directory} carries no document "
                f"{doc_id}: the cycle's panel changed under the freeze — "
                "use a new tag"
            )
        path = directory / f"{doc_id}.txt"
        if not path.is_file():
            raise SystemExit(f"the frozen judged text of {doc_id} is missing: {path}")
        text = path.read_text(encoding="utf-8")
        sha = judged_text_sha256(text)
        if sha != entry.get("sha256"):
            raise SystemExit(
                f"the frozen judged text of {doc_id} does not reproduce its "
                f"fingerprint ({sha} against {entry.get('sha256')}): the copy "
                "is not the one that was frozen"
            )
        frozen[doc_id] = text
        if sha != judged_text_sha256(str(doc.get("pipeline_text") or "")):
            differing.append(doc_id)
    return frozen, differing


def judged_text_provenance(
    source: str,
    directory: Optional[Path],
    documents: Sequence[Mapping[str, Any]],
    differs: Optional[Sequence[str]] = None,
) -> Dict[str, Any]:
    """What a pass read, in the META — apart from ``pipeline_run``.

    ``pipeline_run`` is compared WHOLE by the consensus: the frozen text
    and today's rendering are two different readings, and a consensus of
    the two must be refused. This record says which of the two the pass
    read, and the fingerprint of each document's text.

    ``differs`` names the documents whose text the code of the day renders
    differently from the frozen copy. The pass prints that list when it
    starts; the record keeps it, because the printed line scrolls away
    and the META is what a later reader holds.
    """
    return {
        "source": source,
        "dir": str(directory) if directory is not None else None,
        "sha256": {
            str(doc["opaque_id"]): judged_text_sha256(str(doc["pipeline_text"]))
            for doc in documents
        },
        "differs": sorted(str(doc_id) for doc_id in (differs or ())),
    }


def refuse_judged_text_mix(out_dir: Path, source: str) -> None:
    """Refuse to write a pass into the directory of another kind of pass.

    The frozen text and today's rendering are two readings; a directory
    that holds one of them must not receive the other. A pass recorded
    before this rule carries no provenance and is left alone (the c2-c21
    shape).
    """
    meta_path = out_dir / META_FILENAME
    if not meta_path.is_file():
        return
    try:
        meta = load_json(meta_path)
    except (OSError, ValueError):
        return
    recorded = meta.get(JUDGED_TEXT_KEY)
    if not isinstance(recorded, dict):
        return
    previous = str(recorded.get("source") or "")
    if previous and previous != source:
        raise SystemExit(
            f"{out_dir} holds a pass that read the {previous} judged text; "
            f"this pass reads the {source} one — one directory, two "
            "readings. Use another --out-dir, or --rerender-text to judge "
            "today's rendering on purpose"
        )


def apply_judged_text(
    args: argparse.Namespace, documents: List[Dict[str, Any]]
) -> Tuple[Dict[str, Any], Optional[Path]]:
    """The judged text of this pass: the cycle's frozen copy, or today's.

    The first judged pass of a tag freezes what it rendered; every later
    pass, of any family, reads that copy — and says, in one line, which
    documents today's rendering differs on. ``--rerender-text`` judges
    today's rendering and freezes nothing. A dry-run keeps today's path:
    it renders, it reads no frozen copy and it writes none.

    The pass is refused BEFORE anything is written when its out-dir holds
    a pass that read the other kind of text.

    The freeze is NOT written here: it is written by the caller, once the
    pass is going to judge. A pass refused for a degraded arm judges
    nothing, and a judged text nobody judged is not the cycle's text.
    """
    directory = judged_text_dir(args.states_dir, args.judged_text_dir)
    if args.dry_run:
        source = JUDGED_TEXT_RENDERED
    elif args.rerender_text:
        source = JUDGED_TEXT_RERENDERED
    elif directory is None:
        source = JUDGED_TEXT_RENDERED
    else:
        source = JUDGED_TEXT_FROZEN
    refuse_judged_text_mix(args.out_dir, source)
    differing: List[str] = []
    pending: Optional[Path] = None
    if source == JUDGED_TEXT_FROZEN and directory is not None:
        manifest_path = directory / JUDGED_TEXT_MANIFEST
        if manifest_path.is_file():
            frozen, differing = read_judged_text_freeze(directory, documents)
            for doc in documents:
                doc["pipeline_text"] = frozen[str(doc["opaque_id"])]
            if differing:
                print(
                    "judged text: the code of the day renders a different "
                    f"text for {len(differing)} document(s) — the frozen "
                    "copy of the cycle is judged instead: "
                    f"{', '.join(differing)}",
                    flush=True,
                )
        else:
            check_unmanifested_judged_text(directory, documents)
            pending = directory
    return judged_text_provenance(source, directory, documents, differing), pending


#: Waits between two tries when Windows refuses to replace a file another
#: process holds open for a moment (an indexer, an antivirus, a reader).
_REPLACE_WAITS_S = (0.05, 0.2, 0.5, 1.0, 2.0)


def _replace_when_free(temporary: str, path: Path) -> None:
    """``os.replace``, tried again while the destination is held open.

    One refusal used to end a judge pass that had already read half the panel.
    The last refusal is raised, and the temporary file does not stay behind.
    """
    for wait in (*_REPLACE_WAITS_S, None):
        try:
            os.replace(temporary, path)
            return
        except PermissionError:
            if wait is None:
                Path(temporary).unlink(missing_ok=True)
                raise
            time.sleep(wait)


def _atomic_text(path: Path, text: str) -> None:
    """Publish a complete file with an atomic same-directory replacement."""
    with tempfile.NamedTemporaryFile(
        mode="w",
        encoding="utf-8",
        dir=path.parent,
        prefix=f".judge-atomic-{path.name}-",
        delete=False,
    ) as handle:
        handle.write(text)
        temporary = handle.name
    _replace_when_free(temporary, path)


def _attempt_journal_fingerprint(path: Path) -> Dict[str, Any]:
    """Fingerprint exact journal bytes; an absent journal represents no entries."""
    data = path.read_bytes() if path.is_file() else b""
    if data and not data.endswith(b"\n"):
        raise ValueError("attempt journal has an incomplete line")
    return {"sha256": hashlib.sha256(data).hexdigest(), "lines": data.count(b"\n")}


#: #4055 — a longer requested wait stops the pass instead of sleeping.
MAX_RATE_LIMIT_WAIT_SECONDS = 120


def _retry_delay(value: Any, fallback: float) -> float:
    """Honor a valid Retry-After (seconds or HTTP date), else use backoff."""
    try:
        delay = float(value)
    except (TypeError, ValueError):
        try:
            date = parsedate_to_datetime(str(value))
            if date.tzinfo is None:
                return fallback
            delay = max(0.0, date.timestamp() - time.time())
        except (TypeError, ValueError, OverflowError):
            return fallback
    return delay if math.isfinite(delay) and delay >= 0 else fallback


def _append_judge_attempt(
    path: Path,
    document_id: str,
    invocation_id: str,
    identity: Dict[str, Any],
    requested_model: str,
    record: Dict[str, Any],
    elapsed: float,
    failover: Dict[str, Any],
    wait_seconds: Optional[float] = None,
) -> str:
    """Append one observed return without recording prompt or answer text."""
    attempt_id = uuid.uuid4().hex
    status = record.get("status_code")
    error = str(record.get("error_body_head") or "").lower()
    if status == 429 and "usage limit reached" in error:
        kind = "usage_limit_429"
    elif status == 429 and "rate limit reached for requests" in error:
        kind = "request_rate_limit_429"
    elif "1302" in error:
        kind = "1302"
    elif failover.get("refused"):
        kind = (
            "strict_refusal"
            if failover.get("refused_kind") == "strict"
            else "failover_refusal"
        )
    elif is_empty_length_stop(record):
        kind = "empty_length_stop"
    elif status == 0:
        kind = "network"
    elif status != 200:
        kind = "http_error"
    else:
        kind = None
    entry = {
        "attempt_id": attempt_id,
        "invocation_id": invocation_id,
        "document_id": document_id,
        "timestamp_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "requested_model": requested_model,
        "answered_model": record.get("answered_model"),
        "failover_models": list(failover.get("models") or []),
        "status_code": status,
        "error_kind": kind,
        "refusal_kind": (
            failover.get("refused_kind") if failover.get("refused") else None
        ),
        "elapsed_seconds": round(elapsed, 3),
        "wait_seconds": wait_seconds,
        "prompt_tokens": record.get("prompt_tokens"),
        "completion_tokens": record.get("completion_tokens"),
        "resume_identity": identity,
    }
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
        handle.flush()
        os.fsync(handle.fileno())
    return attempt_id


async def run(
    argv: Optional[List[str]] = None,
    judge_call: Callable[..., Any] = call_judge,
    document_loader: Optional[Callable[[Sequence[str]], Dict[str, str]]] = None,
    judge_batch_call: Callable[..., Any] = call_judge_batch,
    sleep: Callable[..., Any] = asyncio.sleep,
) -> int:
    parser = argparse.ArgumentParser(description="#3375 blind judge — v1 panel")
    parser.add_argument(
        "--judge-model", default=None, help="judge model id (required for a pass)"
    )
    parser.add_argument("--doc-ids", default=None, help="panel ids, comma separated")
    parser.add_argument("--panel-file", default=None, help="panel ids, one per line")
    parser.add_argument("--seed", type=int, default=3375, help="A/B draw seed")
    parser.add_argument("--states-dir", type=Path, default=DEFAULT_STATES_DIR)
    parser.add_argument("--signatures-dir", type=Path, default=DEFAULT_SIGNATURES_DIR)
    parser.add_argument("--zeroshot-dir", type=Path, default=DEFAULT_ZEROSHOT_DIR)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT)
    parser.add_argument(
        "--judged-text-dir",
        type=Path,
        default=None,
        help="#4169: where the cycle's judged text is frozen — the first "
        "judged pass of a tag writes the rendered texts and their "
        "fingerprints there, and every later pass reads that copy. Default: "
        "panel_cycles/<tag>/judged_text/ beside the states; a states "
        "directory that names no cycle keeps today's path",
    )
    parser.add_argument(
        "--rerender-text",
        action="store_true",
        help="#4169: judge today's rendering instead of the cycle's frozen "
        "text — the way out of a freeze. It freezes nothing, and it refuses "
        "to write in the directory of a pass that read the frozen copy",
    )
    parser.add_argument(
        "--resume", action="store_true", help="resume a compatible partial pass"
    )
    parser.add_argument("--timeout", type=int, default=600)
    parser.add_argument(
        "--anthropic-batch",
        action="store_true",
        help="#3497: route an Anthropic judge's passes through the Message "
        "Batches API — half price on input and output, same bodies, same "
        "records; a request that errors or expires is a failed document, "
        "counted and named. Refused for a non-Anthropic judge (the batch "
        "API is Anthropic-native)",
    )
    parser.add_argument(
        "--batch-timeout",
        type=int,
        default=ANTHROPIC_BATCH_TIMEOUT_SECONDS,
        help="#3497: the batch waiter's own budget in seconds (the batch is "
        "polled every "
        f"{ANTHROPIC_BATCH_POLL_SECONDS}s); a batch that outlives it fails "
        "its documents, named",
    )
    parser.add_argument(
        "--batch-id",
        default=None,
        help="#3497: resume an already-submitted batch (results live 29 "
        "days) — no submit, no second spend. Implies --anthropic-batch. "
        "The batch's custom_id set must not stray outside the panel, else "
        "the run refuses before writing any record",
    )
    parser.add_argument(
        "--judge-temperature",
        type=parse_temperature,
        default=None,
        help="#3423: the judge's sampling temperature, recorded in META.json "
        "and the table. Default 'provider' (none sent): claude-sonnet-5-5 "
        "answers 400 « `temperature` is deprecated for this model » (measured "
        "2026-11-05), so a fixed temperature only exists for judges that "
        "accept one; --consensus is the remedy that works on every judge",
    )
    parser.add_argument(
        "--judge-max-tokens",
        type=parse_max_tokens,
        default=JUDGE_MAX_TOKENS,
        help=f"#3887: the judge's output budget (default {JUDGE_MAX_TOKENS}), "
        "recorded in META.json, the table and the replay command. A reasoning "
        "judge counts its reasoning in the completion: glm-5.3 and "
        "deepseek-v4-pro were cut at the default (measured 2026-12-06)",
    )
    parser.add_argument(
        "--strict-judge",
        action="store_true",
        help="#3887: a series judge — every record whose served model is not "
        "the requested one (bare ids compared: gc@glm-5.4 and glm-5.4 match) "
        "is refused, with or without a failover notice, across families and "
        "within one; the pass then exits 2 and is replayed. Without it, a "
        "third family is counted and flagged (#3852)",
    )
    parser.add_argument(
        "--judge-serial",
        action="store_true",
        help="Retry request-rate limits for serial judges (#4055).",
    )
    parser.add_argument(
        "--judge-stream",
        action="store_true",
        help="#3942: ask the OpenAI-compatible wire for a stream "
        "(stream: true, usage included) and fold it into the same record. "
        "For a route that holds an unstreamed answer until it is complete "
        "behind a header deadline (the claudish relay: 360 s, 600 s at most). "
        "--timeout then bounds the whole call; a stream left unfinished "
        "(overrun, error object, no finish_reason) is a failed call. Refused "
        "for an Anthropic judge and on the batch route",
    )
    parser.add_argument(
        "--consensus",
        type=Path,
        nargs="+",
        default=None,
        help="#3423: two or more out-dirs of passes over the same inputs; "
        "writes their consensus rows and table into --out-dir — no judge call",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="list the panel, prompt sizes and estimated cost — no call at all",
    )
    parser.add_argument(
        "--allow-degraded-arm",
        action="store_true",
        help="#3458/#3460: judge a panel whose arm is systemically broken "
        "at or beyond the refusal threshold anyway — a degraded pipeline "
        "arm or a zero-shot baseline cut at its token cap. The override's "
        "use is PRINTED, and every flagged document stays flagged in its "
        "record and the table",
    )
    parser.add_argument(
        "--rerender",
        action="store_true",
        help="#3417: re-derive the states of the rows in --out-dir and rewrite "
        "its table — no judge call, no document read. NOT the way out of a "
        "frozen judged text: that one is --rerender-text",
    )
    parser.add_argument(
        "--reverify",
        action="store_true",
        help="#3968: re-run the citation rule on stored answers without a judge "
        "call, writing a new --reverify-output directory. The pipeline text "
        "each document was judged on must be proven by the pass's recorded "
        "fingerprint — the rebuilt one, or a designated rendering "
        "(--designated-pipeline-texts) that reproduces it.",
    )
    parser.add_argument(
        "--reverify-output",
        type=Path,
        default=None,
        help="new destination for --reverify; the input pass is never modified",
    )
    parser.add_argument(
        "--designated-pipeline-texts",
        type=Path,
        default=None,
        help="#3968: a directory of <opaque_id>.txt files holding a pipeline "
        "text as another renderer produced it (#3932 re-rendered the "
        "non-argumentative notice). A designated text is used only when its "
        "SHA-256 equals the pass's recorded fingerprint; a document neither "
        "reproduces is refused.",
    )
    parser.add_argument(
        "--compare-with",
        type=Path,
        default=None,
        help="#3417, with --rerender or --consensus: a second pass's (or "
        "consensus's) out-dir; writes STABILITY.md in --out-dir (items both "
        "kept, per document). With --reverify the report is written in the "
        "--reverify-output directory, the input pass is never touched",
    )
    args = parser.parse_args(argv)
    if args.resume and (
        args.anthropic_batch
        or args.batch_id
        or args.rerender
        or args.reverify
        or args.consensus
    ):
        parser.error("--resume is only supported for synchronous judging passes")

    from scripts.dataset.run_corpus_batch import parse_doc_ids

    panel = parse_doc_ids(args.doc_ids, args.panel_file)
    modes = [
        name
        for name, on in (
            ("--rerender", args.rerender),
            ("--consensus", bool(args.consensus)),
            ("--reverify", args.reverify),
        )
        if on
    ]
    if len(modes) > 1:
        parser.error(
            f"{' and '.join(modes)} are different reads of the same rows: pick one"
        )
    if args.rerender_text and (args.rerender or args.consensus or args.reverify):
        parser.error(
            "--rerender-text judges today's rendering: it goes with a "
            "judging pass, not with a stored-rows read"
        )
    if args.rerender or args.consensus or args.reverify:
        if args.compare_with is not None:
            # A consensus inherits its first pass's provenance, not any stale
            # metadata already present in its destination.
            source = args.consensus[0] if args.consensus else args.out_dir
            _refuse_directory_comparator_mix(source, args.compare_with)
        if args.reverify:
            # #3968 — the citation rule changed, so every stored answer is
            # re-verified from the three texts it was judged on. Free: no
            # call, and the only I/O is the state dump, the zero-shot answer
            # and the corpus decrypted in memory.
            if args.reverify_output is None:
                parser.error("--reverify requires a new --reverify-output directory")
            if args.designated_pipeline_texts is not None and not (
                args.designated_pipeline_texts.is_dir()
            ):
                parser.error(
                    "--designated-pipeline-texts is not a directory: "
                    f"{args.designated_pipeline_texts}"
                )
            stored = load_rows(args.out_dir, panel)
            doc_ids = [str(row.get("opaque_id") or "") for row in stored]
            texts = panel_texts(
                doc_ids,
                args.states_dir,
                args.signatures_dir,
                args.zeroshot_dir,
                document_loader=document_loader,
            )
            designated = (
                load_designated_texts(args.designated_pipeline_texts, doc_ids)
                if args.designated_pipeline_texts is not None
                else None
            )
            rows, _table = reverify(
                args.out_dir,
                texts,
                doc_ids,
                destination=args.reverify_output,
                designated=designated,
                compare_with=args.compare_with,
            )
            print(
                f"rows re-verified under #{REVERIFY_RULE}: "
                f"{args.reverify_output / 'TABLE.md'}",
                flush=True,
            )
        elif args.rerender:
            rows, _table = rerender(args.out_dir, panel)
            print(f"table re-rendered: {args.out_dir / 'TABLE.md'}", flush=True)
        else:
            rows, _table = build_consensus(args.consensus, args.out_dir, panel)
            print(f"consensus written: {args.out_dir / 'TABLE.md'}", flush=True)
        # #3968 — a re-verification carries its stability report into the
        # destination (``reverify`` wrote it there): the input pass is never
        # written to, not even by a report about it.
        if args.compare_with is not None and not args.reverify:
            _write_stability(args.out_dir, rows, args.compare_with, panel)
        return 0
    if args.compare_with is not None:
        parser.error(
            "--compare-with reads stored rows: it goes with --rerender or --consensus"
        )
    if not args.judge_model:
        parser.error("--judge-model is required for a judging pass")
    if panel is None:
        raise SystemExit(
            "no panel given: pass --doc-ids or --panel-file. The v1 bar is a "
            "ten-document panel (#3374), never 'whatever the directory holds'"
        )

    pipeline_model, run_head = resolve_run_pricing(
        args.signatures_dir, args.zeroshot_dir
    )
    # #4026 — the ONE prompt the panel's zero-shot answers were produced
    # under, read from the arm's stamp BEFORE any call: a directory mixing
    # two prompts is refused here (two comparators in one table would read
    # as one), and the name is then written in every row, the META and the
    # table, so a reading built on one directory never reads as built on
    # the other.
    comparator = zeroshot_prompt_reading(args.zeroshot_dir, panel)
    # #3816 — the guard also reads the model the ARM ran on, not only the
    # zero-shot it is compared with: an arm of the judge's family passes the
    # zero-shot comparison whenever the zero-shot is a third family, and the
    # judge would then mark a text its own family wrote.
    reading = arm_model_reading(args.signatures_dir, panel)
    if reading["unrecorded"]:
        raise ValueError(
            f"{len(reading['unrecorded'])} signature(s) record live calls but "
            f"name no model ({', '.join(reading['unrecorded'])}): the arm's "
            "own model cannot be shown to differ from the judge's — a "
            "signature written before #3816 carries none for a priced run, "
            "so re-run the comparator with a version that records it"
        )
    # The arm's models are the judge bar's second exclusion (#3816): they are
    # read once here and reused by the per-record check (#3852), so the
    # announced judge and the model that served a record are compared with
    # the same two lists.
    arm_models = sorted(reading["models"])
    judge_family, pipeline_family = assert_judge_differs(
        args.judge_model, pipeline_model, arm_models=arm_models
    )
    if reading["silent"]:
        print(
            f"arm model: no live call recorded in "
            f"{len(reading['silent'])} signature(s) "
            f"({', '.join(reading['silent'])}) — no arm model to compare "
            "with the judge",
            flush=True,
        )

    # The source document, decrypted in memory for the whole panel — the
    # judge rules on what the DOCUMENT contradicts, so it reads the document.
    # Resolved at call time (never a default-arg binding) so a test can
    # replace the loader without touching the encrypted corpus.
    loader = document_loader or load_document_texts
    document_texts = loader(panel)
    absent = [doc_id for doc_id in panel if doc_id not in document_texts]
    if absent:
        raise SystemExit(
            f"{len(absent)} panel document(s) the corpus does not carry: "
            f"{', '.join(absent)} — the judge cannot rule on a document it "
            "cannot read (#3375)"
        )

    documents: List[Dict[str, Any]] = []
    missing: List[str] = []
    for doc_id in panel:
        state_path = args.states_dir / f"state_full_{doc_id}.json"
        sig_path = args.signatures_dir / f"signature_{doc_id}.json"
        zs_path = args.zeroshot_dir / f"{doc_id}.json"
        if not state_path.exists():
            missing.append(f"{doc_id} (no state dump)")
            continue
        zeroshot = load_json(zs_path) if zs_path.exists() else None
        if not zeroshot or not zeroshot.get("answer"):
            missing.append(f"{doc_id} (no zero-shot answer)")
            continue
        # #3460 — the arm's OWN finish_reason is read, never assumed: panel B
        # carried 2 of 10 answers cut at the cap, and a baseline judged as
        # whole biases every verdict toward the pipeline.
        zeroshot_truncated = (
            str(zeroshot.get("finish_reason") or "") in TRUNCATION_STOP_REASONS
        )
        signature = load_json(sig_path) if sig_path.exists() else {}
        state = load_json(state_path)
        documents.append(
            {
                "opaque_id": doc_id,
                "signature": signature,
                "pipeline_text": pipeline_text_from_state(state, signature),
                "zeroshot_text": zeroshot.get("answer") or "",
                "document_text": document_texts[doc_id],
                "zeroshot": zeroshot,
                # #4026 — the stamp of THIS document's zero-shot answer; it
                # rides in the row (the directory is uniform: refused above
                # when it is not).
                "zeroshot_prompt": zeroshot_record_prompt(zeroshot),
                "costs": arm_costs(signature, zeroshot, pipeline_model),
                # #3458 — the judge reads the arm's health itself, per
                # document, from the same state dump the fiche reads; the
                # run's own outcome rides with it (#3489): a signature that
                # says the run died is a broken arm whatever the dump says.
                "health": arm_health(state, signature),
                # #3460 — the baseline's own truncation, read from the arm's
                # record (never re-derived from the text: the judge does not
                # truncate or rewrite the arm's response, it flags it).
                "zeroshot_truncated": zeroshot_truncated,
            }
        )
    if missing:
        raise SystemExit(
            f"{len(missing)} panel document(s) without an arm output: "
            f"{', '.join(missing)} — the table cannot be built on a subset "
            "reported as the panel (#3375)"
        )

    # #4169 — the judged text is settled BEFORE the prompt is built: the
    # cycle's frozen copy, or today's rendering. The prompt, the
    # fingerprint of the judged texts and the table are then all read on
    # the same text.
    judged_text, pending_freeze = apply_judged_text(args, documents)

    prompts = {
        doc["opaque_id"]: build_judge_prompt(
            *(
                (doc["pipeline_text"], doc["zeroshot_text"])
                if positions(doc["opaque_id"], args.seed)["pipeline"] == 1
                else (doc["zeroshot_text"], doc["pipeline_text"])
            ),
            doc["document_text"],
        )
        for doc in documents
    }
    estimate = estimate_judge_cost(
        args.judge_model,
        [len(prompt) for prompt in prompts.values()],
        args.judge_max_tokens,
    )
    # R1162 — one derivation of the batch route, read everywhere: a resume
    # (--batch-id) implies it exactly like --anthropic-batch does.
    batch_route = args.anthropic_batch or bool(args.batch_id)
    resolved_endpoint = resolve_judge_endpoint(args.judge_model)
    # Hash the actual prompt and signature bytes, not just paths or model names.
    # The identity rides in each row, so a crash between row and META writes
    # cannot attribute a new row to an old invocation.
    identity = {
        "judge_model": args.judge_model,
        "judge_host": resolved_endpoint.get("host"),
        "judge_route": resolved_endpoint.get("route"),
        "seed": args.seed,
        "temperature": args.judge_temperature,
        "max_tokens": args.judge_max_tokens,
        "strict": bool(args.strict_judge),
        "stream": bool(args.judge_stream),
        "states_dir": str(args.states_dir.resolve()),
        "signatures_dir": str(args.signatures_dir.resolve()),
        "zeroshot_dir": str(args.zeroshot_dir.resolve()),
        # Health, costs and truncation can change without changing the prompt.
        "input_files": {
            str(doc["opaque_id"]): {
                "state": hashlib.sha256(
                    (
                        args.states_dir / f"state_full_{doc['opaque_id']}.json"
                    ).read_bytes()
                ).hexdigest(),
                "zeroshot": hashlib.sha256(
                    (args.zeroshot_dir / f"{doc['opaque_id']}.json").read_bytes()
                ).hexdigest(),
            }
            for doc in documents
        },
        "prompts": {
            str(k): hashlib.sha256(v.encode("utf-8")).hexdigest()
            for k, v in prompts.items()
        },
        "signatures": {
            str(doc["opaque_id"]): hashlib.sha256(
                json.dumps(doc["signature"], sort_keys=True, ensure_ascii=False).encode(
                    "utf-8"
                )
            ).hexdigest()
            for doc in documents
        },
    }
    started_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    invocation_id = uuid.uuid4().hex
    invocation = {
        "started_at": started_at,
        "command": shlex.join(
            [
                "python",
                "scripts/dataset/judge_panel.py",
                *(argv if argv is not None else sys.argv[1:]),
            ]
        ),
        "identity": identity,
    }
    stored_rows: Dict[str, Dict[str, Any]] = {}
    if args.resume:
        meta_path = args.out_dir / META_FILENAME
        if not meta_path.is_file():
            raise SystemExit("resume refused: pass META is missing")
        previous_meta = load_json(meta_path)
        if (
            "resume_identity" not in previous_meta
            and "zeroshot_input" not in previous_meta
        ):
            raise SystemExit(
                "resume refused: pass predates zero-shot provenance; start a new pass"
            )
        if previous_meta.get("resume_identity") != identity:
            raise SystemExit("resume refused: input provenance differs or is unproven")
        for doc in documents:
            doc_id = str(doc["opaque_id"])
            path = args.out_dir / f"{doc_id}.json"
            if path.exists():
                row = load_json(path)
                if (
                    row.get("opaque_id") != doc_id
                    or row.get("record_run", {}).get("identity") != identity
                ):
                    raise SystemExit(
                        "resume refused: record provenance differs or is unproven"
                    )
                stored_rows[doc_id] = row

    if args.dry_run:
        print(f"judge: {args.judge_model} ({judge_family})", flush=True)
        print(
            f"pipeline model: {pipeline_model} ({pipeline_family}) — families differ",
            flush=True,
        )
        # #3478 — the dry-run resolves the judge's route exactly as the paid
        # pass will: configuration only, no network call. A dry-run that
        # certifies a run which cannot start is the seam #3402 already paid
        # for once — an unresolvable route raises the same SystemExit the
        # paid pass would hit, before any call is made, so the exit code
        # says what the paid pass would have said.
        dry_endpoint = resolve_judge_endpoint(args.judge_model)
        dry_route = "anthropic-batch" if batch_route else dry_endpoint["route"]
        print(
            f"judge route: family={dry_endpoint['family']} "
            f"host={dry_endpoint['host']} route={dry_route}",
            flush=True,
        )
        print(f"seed: {args.seed}", flush=True)
        print(
            f"judge temperature: {_temperature_arg(args.judge_temperature)}",
            flush=True,
        )
        print(f"judge output budget: {args.judge_max_tokens} tokens", flush=True)
        print(
            f"zero-shot prompt: {comparator['name']}"
            + (
                f" (sha256 {comparator['sha256'][:12]})"
                if comparator["sha256"]
                else " (the answers carry no stamp: produced before #4026)"
            ),
            flush=True,
        )
        print(f"candidate documents: {len(documents)}", flush=True)
        for doc in documents:
            doc_id = doc["opaque_id"]
            pos = positions(doc_id, args.seed)
            print(
                f"  {doc_id}  pipeline={len(doc['pipeline_text'])}c  "
                f"zeroshot={len(doc['zeroshot_text'])}c  "
                f"document={len(doc['document_text'])}c  "
                f"prompt={len(prompts[doc_id])}c  "
                f"pipeline_is_texte_{pos['pipeline']}",
                flush=True,
            )
        unpriced = estimate is None
        shown_estimate = estimate
        if batch_route and estimate is not None:
            shown_estimate = round(estimate * ANTHROPIC_BATCH_FACTOR, 4)
        print(
            f"estimated judge cost: "
            f"{'unpriced (the model is not in the price table)' if unpriced else f'{shown_estimate:.4f} $'}",
            flush=True,
        )
        print("dry-run: no call made", flush=True)
        return 0

    # #3458 — the arm's health gate: a systemically broken pipeline arm is
    # refused BEFORE the first paid call. The judge would grade a broken
    # render as the pipeline's own doing, and no consensus of judges repairs
    # that — the only honest move is to refuse and name the documents.
    degraded_ids = [
        doc["opaque_id"] for doc in documents if doc["health"]["pipeline_degraded"]
    ]
    if len(degraded_ids) >= DEGRADED_ARM_REFUSAL_THRESHOLD:
        if args.allow_degraded_arm:
            print(
                f"--allow-degraded-arm: judging {len(degraded_ids)} degraded "
                f"document(s) at or beyond the refusal threshold "
                f"({DEGRADED_ARM_REFUSAL_THRESHOLD}) anyway — every one stays "
                "flagged in its record and the table (#3458)",
                flush=True,
            )
        else:
            print(
                f"REFUSED: {len(degraded_ids)}/{len(documents)} document(s) "
                "carry a degraded pipeline arm — "
                + ", ".join(
                    f"`{doc['opaque_id']}` "
                    + (
                        # #3489 — the status rides with the id: a reader
                        # tells an upstream death from a broken render.
                        "(signature status: failed — the run died upstream)"
                        if doc["health"]["upstream_failed"]
                        else (
                            # #3658 item 46a — the cut is its own cause: the
                            # act is NOT empty, so the old wording would have
                            # described a shape this document does not have.
                            "(a length-stopped act — the reader's text is cut)"
                            if doc["health"]["cut_acts"]
                            else (
                                # #3817 — no act ran to write a report; the
                                # executor's error is the only trace left.
                                "(an empty act AND a phase error recorded in "
                                "the state — no act ran to report itself)"
                                if doc["health"]["recorded_errors"]
                                else "(an empty act AND a non-empty "
                                "restitution_acts_degraded)"
                            )
                        )
                    )
                    for doc in documents
                    if doc["health"]["pipeline_degraded"]
                )
                + f" — at or beyond DEGRADED_ARM_REFUSAL_THRESHOLD="
                f"{DEGRADED_ARM_REFUSAL_THRESHOLD}. The judge would grade a "
                "broken render, not the pipeline; refusing before the first "
                "paid call (#3458). Pass --allow-degraded-arm to judge anyway.",
                flush=True,
            )
            return 3

    # #3460 — the same mechanism for the baseline arm: a systemically
    # truncated zero-shot is refused before the first paid call. Judging a
    # baseline that was never finished measures the cap, not the model —
    # and the bias always goes toward the pipeline.
    truncated_ids = [doc["opaque_id"] for doc in documents if doc["zeroshot_truncated"]]
    if len(truncated_ids) >= DEGRADED_ARM_REFUSAL_THRESHOLD:
        if args.allow_degraded_arm:
            print(
                f"--allow-degraded-arm: judging {len(truncated_ids)} "
                "document(s) whose zero-shot baseline was cut at its token "
                f"cap, at or beyond the refusal threshold "
                f"({DEGRADED_ARM_REFUSAL_THRESHOLD}) anyway — every one "
                "stays flagged in its record and the table (#3460)",
                flush=True,
            )
        else:
            print(
                f"REFUSED: {len(truncated_ids)}/{len(documents)} document(s) "
                "carry a zero-shot baseline cut at its token cap "
                "(finish_reason length/max_tokens): "
                + ", ".join(f"`{doc_id}`" for doc_id in truncated_ids)
                + f" — at or beyond DEGRADED_ARM_REFUSAL_THRESHOLD="
                f"{DEGRADED_ARM_REFUSAL_THRESHOLD}. The judge would grade a "
                "baseline that was not finished, and the bias would always "
                "go toward the pipeline; refusing before the first paid "
                "call (#3460). Pass --allow-degraded-arm to judge anyway.",
                flush=True,
            )
            return 3

    endpoint = {
        **resolved_endpoint,
        "temperature": args.judge_temperature,
        "max_tokens": args.judge_max_tokens,
        "stream": bool(args.judge_stream),
        # claudish #1839 — a strict judge refuses any substitute, so it asks
        # the hub for none. Derived from ``strict``, already in the identity.
        "no_failover": bool(args.strict_judge),
    }
    if args.judge_stream and (batch_route or endpoint["family"] == "anthropic"):
        # #3942 — the stream reader folds the OpenAI-compatible wire only.
        parser.error(
            "--judge-stream folds an OpenAI-compatible stream: refused for the "
            f"batch route and for a judge of family {endpoint['family']!r}"
        )
    if batch_route:
        if endpoint["family"] != "anthropic":
            parser.error(
                f"--anthropic-batch routes a judge through the Message Batches "
                f"API, which is Anthropic-native — the judge "
                f"{args.judge_model!r} resolves to family {endpoint['family']!r}"
            )
        # #3497 — the provenance says the batch route; the bodies, the parser
        # and the gates stay the synchronous ones.
        endpoint["route"] = "anthropic-batch"
    args.out_dir.mkdir(parents=True, exist_ok=True)
    # #4169 — the cycle's judged text is frozen NOW, by the first judged
    # pass of the tag: the refusals above are past, so this pass is going
    # to judge, and what it judges becomes the cycle's text for every later
    # pass, of any family.
    if pending_freeze is not None:
        write_judged_text_freeze(pending_freeze, documents)
    # A non-resume invocation may not certify an existing, possibly interrupted
    # or pre-ledger history merely by replacing its rows and metadata.
    prior_output = any(args.out_dir.iterdir())
    ledger_path = args.out_dir / "attempts.jsonl"
    try:
        _attempt_journal_fingerprint(ledger_path)
    except ValueError as exc:
        raise SystemExit(
            "refused: incomplete attempt journal; preserve the pass directory "
            "and investigate before retrying"
        ) from exc
    meta_path = args.out_dir / META_FILENAME
    # Invalidate any previous finalization before changing any row.
    _atomic_text(meta_path, json.dumps({"resume_identity": identity}, indent=1))

    # A pending marker makes an interruption between send and append visible.
    # A pre-ledger resume or a batch route cannot prove its complete history.
    ledger_state_path = args.out_dir / "attempts-state.json"
    ledger_complete = not args.resume and not batch_route and not prior_output
    if args.resume and ledger_state_path.is_file():
        try:
            old_state = load_json(ledger_state_path)
            ledger_complete = (
                bool(old_state.get("complete"))
                and not old_state.get("pending")
                and old_state.get("journal")
                == _attempt_journal_fingerprint(ledger_path)
                and not batch_route
            )
        except (OSError, ValueError, AttributeError):
            ledger_complete = False

    def ledger_state(pending: bool) -> None:
        _atomic_text(
            ledger_state_path,
            json.dumps(
                {
                    "complete": ledger_complete,
                    "pending": pending,
                    "journal": _attempt_journal_fingerprint(ledger_path),
                }
            ),
        )

    # Persist a failed validation even when every final row is reused.
    ledger_state(False)

    rate_limit_exhausted = False

    async def recorded_call(doc_id: str) -> Tuple[Dict[str, Any], str, float]:
        nonlocal rate_limit_exhausted
        refusals = 0
        while True:
            ledger_state(True)
            start = time.time()
            try:
                result = await judge_call(endpoint, prompts[doc_id], args.timeout)
            except Exception as exc:
                result = {"status_code": 0, "error_body_head": repr(exc)}
            duration = time.time() - start
            error = str(result.get("error_body_head") or "").lower()
            rate_limit = (
                args.judge_serial
                and result.get("status_code") == 429
                and "usage limit reached" not in error
                and "rate limit reached for requests" in error
            )
            if rate_limit:
                refusals += 1
                if refusals == 4:
                    rate_limit_exhausted = True
            wait = (
                _retry_delay(result.get("retry_after"), float(5 * 2 ** (refusals - 1)))
                if rate_limit and refusals < 4
                else None
            )
            decision = judge_failover.assess(
                result,
                pipeline_model,
                arm_models=arm_models,
                strict_model=args.judge_model if args.strict_judge else None,
            )
            attempt = _append_judge_attempt(
                args.out_dir / "attempts.jsonl",
                doc_id,
                invocation_id,
                identity,
                args.judge_model,
                result,
                duration,
                decision,
                wait,
            )
            ledger_state(False)
            if wait is None:
                return result, attempt, duration
            if wait > MAX_RATE_LIMIT_WAIT_SECONDS:
                rate_limit_exhausted = True
                print(
                    f"[{doc_id}] request-rate refusal {refusals}: requested {wait:.1f}s exceeds {MAX_RATE_LIMIT_WAIT_SECONDS}s; stopping",
                    flush=True,
                )
                return result, attempt, duration
            print(
                f"[{doc_id}] request-rate refusal {refusals}: waiting {wait:.1f}s",
                flush=True,
            )
            await sleep(wait)

    # #3497 — the whole panel through ONE batch when the flag is set: one
    # submit (or a resume via --batch-id), one waiter, one retrieval; every
    # document's record then flows through the same row builder as a
    # synchronous call. A batch-level failure (submit refused, waiter
    # timeout) fails every document, counted and named — never an empty
    # verdict. A resume that is not this panel's batch refuses loudly.
    batch_records: Optional[Dict[str, Dict[str, Any]]] = None
    batch_elapsed = 0.0
    if batch_route:
        try:
            batch_records, batch_elapsed = await judge_batch_call(
                endpoint,
                prompts,
                args.timeout,
                args.batch_timeout,
                batch_id=args.batch_id,
            )
        except Exception as exc:  # network-level or refusal: named, never silent
            batch_records = {
                doc_id: {"status_code": 0, "error_body_head": repr(exc)}
                for doc_id in prompts
            }

    rows: List[Dict[str, Any]] = []
    quota_exhausted = False
    for doc in documents:
        doc_id = doc["opaque_id"]
        previous = stored_rows.get(doc_id)
        if previous is not None and not any(unjudged_documents([previous])):
            rows.append(previous)
            continue
        if quota_exhausted or rate_limit_exhausted:
            if previous is not None:
                rows.append(previous)
            continue
        t0 = time.time()
        if batch_records is not None:
            record = batch_records.get(doc_id) or {
                "status_code": 0,
                "error_body_head": "no record returned for this document",
            }
        empty_length_retry: Optional[Dict[str, Any]] = None
        if batch_records is None:
            record, attempt_id, _ = await recorded_call(doc_id)
            if is_empty_length_stop(record):
                # #3887 (c24) — an empty answer stopped as a cut is retried
                # once, and the first attempt rides in the row. The batch
                # route returns every record at once: it is not retried here.
                empty_length_retry = {
                    "stop_reason": record.get("stop_reason"),
                    "empty": True,
                    "elapsed_seconds": round(time.time() - t0, 1),
                    "prompt_tokens": record.get("prompt_tokens"),
                    "completion_tokens": record.get("completion_tokens"),
                    "answered_model": record.get("answered_model"),
                }
                print(
                    f"[{doc_id}] empty answer stopped as "
                    f"`{record.get('stop_reason')}` after "
                    f"{empty_length_retry['elapsed_seconds']}s — retried once (#3887)",
                    flush=True,
                )
                t0 = time.time()
                record, attempt_id, _ = await recorded_call(doc_id)
        elapsed = (
            batch_elapsed if batch_records is not None else round(time.time() - t0, 1)
        )
        row = _judge_one(
            doc_id,
            doc["pipeline_text"],
            doc["zeroshot_text"],
            doc["document_text"],
            args.seed,
            record.get("answer") or "",
        )
        row["costs"] = doc["costs"]
        # #4026 — the comparator this row was judged against, on the row: a
        # reader of one record sees which brief the zero-shot was given.
        row["zeroshot_prompt"] = dict(doc["zeroshot_prompt"])
        # #3458 — the arm's health rides in the record: a degraded doc's
        # state is never read as a pipeline loss/win without this flag.
        row["pipeline_degraded"] = doc["health"]["pipeline_degraded"]
        row["pipeline_empty_acts"] = doc["health"]["empty_acts"]
        # #3658 item 46a — the cut acts ride with the flag, so a reader of the
        # record tells a truncated render from a broken one.
        row["pipeline_cut_acts"] = list(doc["health"]["cut_acts"])
        # #3489 — which half of the rule fired: a reader of the record
        # tells an upstream death from a broken render.
        row["pipeline_upstream_failed"] = doc["health"]["upstream_failed"]
        # #3817 — the state's own error count, so a reader of the record
        # tells "no act ran and the phase said so" from "no acts by design".
        row["pipeline_recorded_errors"] = doc["health"]["recorded_errors"]
        # #3599 — the failed persona reads ride in the record too, so a
        # reader of the record (not only of the table) sees which input was
        # missing from the render.
        row["persona_failed"] = list(doc["health"]["persona_failed"])
        row["zeroshot_truncated"] = doc["zeroshot_truncated"]
        row["elapsed_seconds"] = elapsed
        # #3887 (c24) — the empty first attempt, when one was retried.
        row["empty_length_retry"] = empty_length_retry
        row["status_code"] = record.get("status_code")
        row["error_body_head"] = record.get("error_body_head")
        row["answered_model"] = record.get("answered_model")
        # #3852 — the models that really served this record: the one the
        # provider names, and the ones a failover notice names. A model that
        # cannot be shown to differ from the pipeline (or from an arm) refuses
        # the record instead of counting it: the verdict of a model that may
        # be the pipeline's own family is not a blind judgement.
        # #3887 — a strict judge also refuses a record any other model
        # served, its own family included.
        failover = judge_failover.assess(
            record,
            pipeline_model,
            arm_models=arm_models,
            strict_model=args.judge_model if args.strict_judge else None,
        )
        if batch_records is None:
            row["attempt_id"] = attempt_id
        row["failover_notice"] = record.get("failover_notice")
        row["failover_notice_problem"] = record.get("failover_notice_problem")
        row["failover_models"] = list(failover["models"])
        # #3942 — the models a streamed call's chunks or served-model header
        # named beside the provider's own; empty on an unstreamed call.
        row["stream_served_models"] = list(failover["stream_models"])
        row["failover_refused"] = failover["refused"]
        # #3859 — which rule refused, so the reader is told the model's or
        # the notice's, and the two are not read as one.
        row["failover_refused_kind"] = failover["refused_kind"]
        if failover["refused"]:
            row = _refused_row(row, str(failover["refused"]))
        row["stop_reason"] = record.get("stop_reason")
        # #3942 — on a streamed call, the lines that were not OpenAI chunks
        # (skipped, never parsed as one); ``None`` on an unstreamed call.
        row["stream_foreign_lines"] = record.get("stream_foreign_lines")
        row["prompt_tokens"] = record.get("prompt_tokens")
        row["completion_tokens"] = record.get("completion_tokens")
        # The raw answer, as the module docstring promises: an UNPARSED row
        # with no answer kept cannot be diagnosed, only paid for again.
        # The output folder is gitignored (results/), like every judgement.
        row["answer"] = record.get("answer")
        from argumentation_analysis.services.model_prices import price_tokens

        # #3946 — a streamed call under-reports its usage two ways (its usage
        # object's prompt half reads 0, or no object arrives at all). Priced
        # as reported, the row read the output half of a paid call — a
        # near-zero figure the table presented as measured. Such a record
        # costs None (#1019: not measured, never 0) and its row says which
        # way it was. The unstreamed path prices what it always priced.
        incomplete = incomplete_stream_usage(record) if args.judge_stream else None
        observed = (
            None
            if incomplete is not None
            else price_tokens(
                args.judge_model,
                record.get("prompt_tokens", 0) or 0,
                record.get("completion_tokens", 0) or 0,
            )
        )
        # #3497 — the batch route bills input and output at half the
        # synchronous price; the table's number is what the pass costs.
        # R1162 — batch_route (not the flag alone): a resume bills at the
        # batch price too — the tokens were already paid on that batch.
        if observed is not None and batch_route:
            observed *= ANTHROPIC_BATCH_FACTOR
        row["judge_cost"] = round(observed, 6) if observed is not None else None
        if args.judge_stream:
            # #3946 — on every streamed row, ``None`` meaning measured: a
            # reader of a record then tells "checked, whole" from a pass that
            # never recorded it (unstreamed, or earlier than #3946).
            row["usage_incomplete"] = incomplete
        row["record_run"] = invocation
        quota_exhausted = quota_exhausted or (
            record.get("status_code") == 429
            and "usage limit reached"
            in str(record.get("error_body_head") or "").lower()
        )
        rows.append(row)
        _atomic_text(
            args.out_dir / f"{doc_id}.json",
            json.dumps(row, ensure_ascii=False, indent=1),
        )
        print(
            f"[{doc_id}] {row['state']} — kept {len(row['kept'])}, "
            f"dropped {len(row['dropped'])} in {elapsed}s",
            flush=True,
        )

    meta = {
        "resume_identity": identity,
        "record_runs": {row["opaque_id"]: row["record_run"] for row in rows},
        "judge_model": args.judge_model,
        "judge_family": judge_family,
        "pipeline_model": pipeline_model,
        "pipeline_family": pipeline_family,
        "seed": args.seed,
        "judge_temperature": args.judge_temperature,
        # #3887 — the budget the pass asked for: a cut answer is read against
        # it, and a pass at another budget is a different instrument setting.
        "judge_max_tokens": args.judge_max_tokens,
        # #3887 — a strict judge counted only the model it requested.
        "judge_strict": bool(args.strict_judge),
        # #3942 — the pass asked for a stream; its records are folded streams.
        "judge_stream": bool(args.judge_stream),
        "run_head": run_head,
        # #3639 review v4 — which pipeline run was judged: the directories,
        # the code_shas read, and a fingerprint of the judged texts. Two
        # passes of the same run record the same; a re-rendered cycle's
        # record differs, which is what condition2 links on.
        "pipeline_run": pipeline_run_record(
            documents,
            args.states_dir,
            args.signatures_dir,
            {str(d["opaque_id"]): d["signature"] for d in documents},
        ),
        # #3980 — WHICH zero-shot text the judge read, per document: the
        # directory the pass was given and the fingerprint of each answer as
        # the prompt carried it. Its own record, apart from ``pipeline_run``,
        # which the consensus compares whole.
        "zeroshot_input": zeroshot_input_record(documents, args.zeroshot_dir),
        # #4169 — WHICH judged text the pass read: the cycle's frozen copy,
        # or today's rendering. Its own record, apart from ``pipeline_run``,
        # which the consensus compares whole: the two readings differ in
        # their fingerprints, and a consensus of the two is refused.
        JUDGED_TEXT_KEY: judged_text,
        # #4026 — WHICH prompt the zero-shot answers were given, as the arm
        # stamped them. ``unstamped`` for answers produced before the stamp
        # existed (judged against the generic prompt, the only one there
        # was) — recorded as read, never rewritten.
        ZEROSHOT_PROMPT_KEY: {
            "name": comparator["name"],
            "sha256": comparator["sha256"],
        },
        "judge_host": endpoint.get("host"),
        "judge_route": endpoint.get("route"),
        # Replayable as typed (#2353): the panel selectors ride in the
        # command, so the recorded line re-runs the same ten documents.
        # #3980 — the three directories the pass read ride in it too: a
        # directory it does not carry is resolved against a default that may
        # move, which is how the i139 passes were replayed against an empty
        # zero-shot directory.
        "command": (
            "PYTHONPATH=. python scripts/dataset/judge_panel.py "
            f"--judge-model {args.judge_model}"
            + (f" --doc-ids {args.doc_ids}" if args.doc_ids else "")
            + (f" --panel-file {args.panel_file}" if args.panel_file else "")
            + f" --seed {args.seed}"
            + _directory_arg("--states-dir", args.states_dir)
            + _directory_arg("--signatures-dir", args.signatures_dir)
            + _directory_arg("--zeroshot-dir", args.zeroshot_dir)
            + (
                # #4169 — the directory the freeze lives in rides in the
                # command, derived or given: a replay freezes where the pass
                # froze.
                _directory_arg("--judged-text-dir", Path(str(judged_text["dir"])))
                if judged_text.get("dir")
                else ""
            )
            + (" --rerender-text" if args.rerender_text else "")
            + f" --judge-temperature {_temperature_arg(args.judge_temperature)}"
            + (
                f" --judge-max-tokens {args.judge_max_tokens}"
                if args.judge_max_tokens != JUDGE_MAX_TOKENS
                else ""
            )
            + (" --allow-degraded-arm" if args.allow_degraded_arm else "")
            + (" --strict-judge" if args.strict_judge else "")
            + (" --judge-stream" if args.judge_stream else "")
            + (" --judge-serial" if args.judge_serial else "")
            # #3497 — the recorded line re-runs the SAME route: the batch
            # flag and a non-default budget ride in the command; a resumed
            # run re-runs as a resume of the same batch.
            + (" --anthropic-batch" if args.anthropic_batch else "")
            + (f" --batch-id {args.batch_id}" if args.batch_id else "")
            + (
                f" --batch-timeout {args.batch_timeout}"
                if args.batch_timeout != ANTHROPIC_BATCH_TIMEOUT_SECONDS
                else ""
            )
        ),
    }
    if batch_records is not None:
        # The batch's wall time once in META (per-row elapsed_seconds carries
        # it too), and which batch a resume read.
        meta["batch_elapsed_seconds"] = batch_elapsed
        if args.batch_id:
            meta["resumed_batch_id"] = args.batch_id
    # #3417 — the meta rides beside the rows, so a re-render names this pass's
    # judge, route and command without reading them back out of a table.
    table = render_table(rows, meta)
    present = {row["opaque_id"] for row in rows}
    missing = [
        str(doc["opaque_id"]) for doc in documents if doc["opaque_id"] not in present
    ]
    if missing:
        reason = "request-rate refusals" if rate_limit_exhausted else "quota exhaustion"
        table += "\n## Documents not called\n\n" + "".join(
            f"- {doc_id}: not called after {reason}\n" for doc_id in missing
        )
    _atomic_text(args.out_dir / "TABLE.md", table)
    meta["finalized"] = True
    _atomic_text(
        args.out_dir / META_FILENAME, json.dumps(meta, ensure_ascii=False, indent=1)
    )
    print(f"table written: {args.out_dir / 'TABLE.md'}", flush=True)
    failed, truncated = unjudged_documents(rows)
    if failed or truncated or quota_exhausted or len(rows) != len(documents):
        # The table is kept (it names each failure), but a pass that did not
        # judge the whole panel is not a measurement of the panel: the exit
        # code says so, so no caller reads a 10/10 HTTP failure as a run.
        unanswered = [row["opaque_id"] for row in rows if row.get("status_code") != 200]
        refused = [
            row["opaque_id"]
            for row in rows
            if judge_failover.REFUSED_FOR_MODEL in _row_refusal_causes(row)
        ]
        refused_notice = [
            row["opaque_id"]
            for row in rows
            if judge_failover.REFUSED_FOR_NOTICE in _row_refusal_causes(row)
        ]
        refused_strict = [
            row["opaque_id"]
            for row in rows
            if judge_failover.REFUSED_FOR_STRICT in _row_refusal_causes(row)
        ]
        if unanswered:
            print(
                f"{len(unanswered)}/{len(rows)} judging call(s) failed: "
                f"{', '.join(unanswered)}",
                flush=True,
            )
        if refused:
            # #3852 — the calls answered; the records were refused. A reader of
            # the runner's log tells one from the other.
            print(
                f"{len(refused)}/{len(rows)} record(s) refused: the model that "
                f"answered cannot be shown to differ from the pipeline or an "
                f"arm (#3852) — {', '.join(refused)}",
                flush=True,
            )
        if refused_notice:
            # #3859 — the notice's cause, apart: an unreadable notice is not
            # a model of the pipeline's family, and the log says which.
            print(
                f"{len(refused_notice)}/{len(rows)} record(s) refused: the route "
                f"notice could not be read, so the model that served cannot be "
                f"shown to differ either (#3859) — "
                f"{', '.join(refused_notice)}",
                flush=True,
            )
        if refused_strict:
            # #3887 — a strict judge's own cause: another model served the
            # record, whatever its family; the pass is replayed.
            print(
                f"{len(refused_strict)}/{len(rows)} record(s) refused by the "
                f"strict judge: served by another model than "
                f"{args.judge_model!r} (#3887) — {', '.join(refused_strict)}",
                flush=True,
            )
        if truncated:
            print(
                f"{len(truncated)}/{len(rows)} answer(s) stopped at the output "
                f"cap: "
                + "; ".join(
                    describe_cut(row, args.judge_max_tokens)
                    for row in rows
                    if row["opaque_id"] in truncated
                ),
                flush=True,
            )
        print("the panel was NOT judged in full", flush=True)
        return 2
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    return asyncio.run(run(argv))


if __name__ == "__main__":
    raise SystemExit(main())
