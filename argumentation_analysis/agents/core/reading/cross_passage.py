"""#3432 (ask 6b) — one claim contradicted by another passage, far away.

Cycle 3b of the panel (#3374) measured that the render states the thesis but
never examines it: among the judge's persistent M1-on-thesis items is an
**internal inconsistency between distant passages** — a claim another passage
of the same document contradicts, which no line of the analysis names. A
zero-shot *notices* such a tension; a formal lens **decides** it (#1644 step
D: point the lens at the passages that carry the thesis).

**The KB comes from the defining moves, not from the opening's units.** The
propositional phase formalises a stratified selection of the *extracted*
units: a pillar the extractor did not overlap never reaches that selection,
and the thesis the first reading names is not an extraction unit either.
This module is the other KB: the thesis, the mechanism and the pillars the
first reading named (#3442), each kept with its OWN verified quote and
offset — the document's characters, never a paraphrase (#3389's citation
rule, already applied by the first reading).

**The lens decides; a prompt never does.** The translation is ONE call per
document on ONE vocabulary (#2960's lesson: two independently translated
passages name their atoms independently, so their union is trivially SAT —
nothing is ever located — or UNSAT by a name collision — a fabricated
contradiction). #4062 measured what that rule still could not see: a theory
of unrelated names is always satisfiable, so the solver had nothing to
decide. The request therefore also asks for the **links**: the implications
between the names that hold by the meaning of the words alone, in any text
and at any time. A fact of the world never belongs there. The links join
every theory the solver decides.

**A passage is decided alone before any pair is.** Each passage, WITH the
links, is satisfiable on its own before it may oppose another: a passage
unsatisfiable alone is a translation failure — set aside, counted
(``solo_unsat``), never a finding, never one side of a pair. Then every
pair of two usable passages is decided, WITH the links: a pair counts when
each member is satisfiable alone and the two together are not. Every such
pair is recorded, not only the farthest of a batch.

* ``status="inconsistent"`` — at least one located pair: two slots, each
  with its quote and its offset. Only a solver verdict writes this.
* ``status="checked"`` — every candidate pair of two usable passages was
  decided and none contradicts. A passage left out of the call, a missing
  formula, a cut answer, a silent reasoner, an unsatisfiable links set:
  any of them leaves a pair undecided, and the status is ``undecided``
  instead — a gap never reads as a result (#4062). The counts say which
  gap it was; the NOTE says nothing at all on ``checked`` (a zero that
  means nothing must not reassure the writer), while a record carrying a
  passage set aside still renders that limit.
* ``status="undecided"`` — at least one pair could not be decided, or the
  links set is unsatisfiable by itself. The named absence (#1941), never
  a False.
* ``status="unreachable"`` — no reading, no quote, no translation, no LLM:
  the check was not reached, and the render says exactly which part failed.

No second opinion: the quotes and offsets are copied from the recorded
moves; a passage's formula list is legible only when it is non-empty and
every entry is a non-empty string (the same per-element contract as
``links``), else the passage is COUNTED in ``dropped_formulas`` and kept
out of every pair; a pair whose member has no position is not a finding a
reader can locate, so it is not reported as one (it still counts toward
the coverage the record names).
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any, Awaitable, Callable, Dict, List, Optional, Sequence, Tuple

from argumentation_analysis.agents.core.reading.first_reading import defining_moves

logger = logging.getLogger("CrossPassageConsistency")

#: The slots that carry the thesis — the KB's population, in reading order.
CROSS_PASSAGE_SLOTS: Tuple[str, ...] = ("thesis", "mechanism", "pillar")

#: #4062 — how many quoted slots the ONE translation call of a document may
#: carry. The trial went up to 12 whole passages in one call; 12 is the
#: declared bound, not a tuned one. A document with more quoted carriers
#: than this keeps the thesis first and the rest in document order, and the
#: record says how many were left out (``passages_left_out``): their pairs
#: are undecided, never absent.
CROSS_PASSAGE_CALL_CAP = 12

#: The per-slot quotes the solver keeps, verbatim, never re-anchored here.
#: A slot with no quote carries no evidence: it is counted, not translated.

_TRANSLATION_RULES = (
    "You are an expert in propositional logic. Translate each numbered "
    "passage below into propositional formulas.\n\n"
    "Rules:\n"
    "- Output ONLY a JSON object with one key per passage id, each mapping "
    "to a list of formula strings.\n"
    "- Operators: ! (not), && (and), || (or), => (implies), <=> (iff).\n"
    "- Proposition names are lowercase words or snake_case (e.g. "
    "policy_applied); never reuse one name for two different claims.\n"
    "- Each passage is translated on its own: keep its explicit claims and "
    "its negations. Do NOT add anything the passage does not say, do NOT "
    "resolve any contradiction you notice — the solver decides that.\n"
    # #4062 — the measured wording, word for word: 54 of 54 planted
    # contradictions found, against 2 of 54 without this rule.
    '- Then add one more key, "links": a list of implications between the '
    "names you used, that hold by the meaning of the words alone, in any "
    "text and at any time (for example: delayed_three_payments => "
    "delayed_a_payment; all_factories_open => !two_factories_closed). Leave "
    "out every implication that needs a fact, a date, an assumption or the "
    "speaker's intention to be true. An empty list is a good answer.\n"
)


def _parse_json_object(content: str) -> Dict[str, Any]:
    """The model's JSON, fenced or not; unreadable answers raise nothing."""
    text = (content or "").strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
    try:
        parsed = json.loads(text) if text else {}
    except (json.JSONDecodeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _slot_entries(state: Any) -> List[Dict[str, Any]]:
    """The thesis/mechanism/pillar moves, as named entries for the solver.

    Each entry carries the slot, a stable id, the kind, the recorded quote
    (verbatim, already citation-checked by the first reading) and its
    offset. A move without a slot (a local move) is not part of the KB; a
    slot with no quote is named in ``untranslated`` by the caller, never
    silently skipped.
    """
    entries: List[Dict[str, Any]] = []
    for index, move in enumerate(defining_moves(state)):
        slot = str(move.get("slot") or "")
        if slot not in CROSS_PASSAGE_SLOTS:
            continue
        quote = str(move.get("quote") or "")
        offset = move.get("offset")
        if not isinstance(offset, int) or isinstance(offset, bool):
            offset = None
        entries.append(
            {
                "id": f"s{index + 1}",
                "slot": slot,
                "kind": str(move.get("kind") or ""),
                "quote": quote,
                "offset": offset,
            }
        )
    return entries


def _translation_prompt(batch: Sequence[Dict[str, Any]]) -> str:
    """One call, one theory: the passages' propositions mean the same thing
    on both sides of a contradiction, and the links name what the words
    themselves imply — the whole point of the check (#4062)."""
    passages = "\n\n".join(
        f"Passage {entry['id']}:\n{entry['quote']}" for entry in batch
    )
    return _TRANSLATION_RULES + "\n" + passages


def _distance_pair(
    left: Dict[str, Any], right: Dict[str, Any]
) -> Tuple[Dict[str, Any], Dict[str, Any], int]:
    """Two positioned entries and their gap in characters."""
    left_start = int(left["offset"])
    right_start = int(right["offset"])
    gap = abs(right_start - left_start)
    return (left, right, gap)


def _positioned_pairs(
    entries: Sequence[Dict[str, Any]],
) -> List[Tuple[Dict[str, Any], Dict[str, Any], int]]:
    """Every pair that carries a position on both sides, farthest first.

    A pair whose member has no position is not a finding a reader can
    locate: the report needs both quotes AND both positions, so the check
    only decides pairs the render could name. An unpositioned entry still
    travels in the document's call; it can never be one side of a pair.
    """
    positioned = [e for e in entries if e["offset"] is not None and e["quote"]]
    pairs = [
        _distance_pair(positioned[i], positioned[j])
        for i in range(len(positioned))
        for j in range(i + 1, len(positioned))
    ]
    pairs.sort(key=lambda item: item[2], reverse=True)
    return pairs


def _select_call_entries(
    quoted: Sequence[Dict[str, Any]],
) -> Tuple[List[Dict[str, Any]], int]:
    """The passages the ONE call carries, and how many were left out.

    #4062 — the thesis is kept first, the rest in document order. A
    document with more quoted carriers than :data:`CROSS_PASSAGE_CALL_CAP`
    sends the first of them and says how many were left out: those passages
    were never opposed, so their pairs are undecided — counted, never read
    as "no contradiction".
    """
    if not quoted:
        return [], 0
    ordered = sorted(quoted, key=lambda e: int(e["id"][1:]))
    anchor = next((e for e in ordered if e["slot"] == "thesis"), ordered[0])
    others = [e for e in ordered if e["id"] != anchor["id"]]
    selected = [anchor] + others[: max(0, CROSS_PASSAGE_CALL_CAP - 1)]
    return selected, len(ordered) - len(selected)


def _finding(
    left: Dict[str, Any], right: Dict[str, Any], *, origin: str
) -> Dict[str, Any]:
    """The reader-facing pair: two slots, two verbatim quotes, two offsets.

    The quotes are the recorded moves' own characters — this module never
    re-writes, re-anchors or paraphrases them, so the render can run them
    through the citation rule and find them in the document.
    """
    return {
        "left": {k: left[k] for k in ("id", "slot", "kind", "quote", "offset")},
        "right": {k: right[k] for k in ("id", "slot", "kind", "quote", "offset")},
        "gap": abs(int(right["offset"]) - int(left["offset"])),
        "origin": origin,
    }


async def _decide(bridge: Any, formulas: Sequence[str]) -> Optional[bool]:
    """The lens's tri-state verdict on a theory: False is UNSAT, None is
    an absence (degraded reasoner, unparseable belief set). Never a bool()
    fold — #1634's tri-state is the whole point of the control case."""
    if not formulas:
        return None
    try:
        verdict, _msg = await asyncio.to_thread(
            bridge.check_consistency, "\n".join(formulas), "propositional"
        )
    except Exception as exc:  # the reasoner is absent or died mid-call
        logger.warning("CrossPassageConsistency: solver unavailable (%s)", exc)
        return None
    return verdict if isinstance(verdict, bool) else None


def _legible_formula_list(raw: Any) -> Optional[List[str]]:
    """A passage's formulas, or ``None`` when the reply was not legible.

    #4062 relecture — the same per-element contract as ``links``: the
    passage's list is legible only when it is a non-empty list and EVERY
    entry is a non-empty string. A blank string is not a formula, and a
    null or a number is NOT coerced to text (``str(None)`` would reach the
    solver as the atom "None"); the passage is illegible, counted in
    ``dropped_formulas`` and kept out of every pair.
    """
    if not isinstance(raw, list) or not raw:
        return None
    cleaned = [f.strip() for f in raw if isinstance(f, str) and f.strip()]
    if len(cleaned) != len(raw):
        return None
    return cleaned


def _cut_reply(llm_callable: Any) -> bool:
    """The call's OWN finish reason says the answer stopped at the token cap.

    #4062 — a cut answer is not a result: its last passage may be missing,
    and the missing must never read as "no contradiction". The signal rides
    the same channel as the first reading's (#3658 item 36d): the production
    persona callable records the SDK envelope's ``finish_reason``, a test
    double exposes ``last_finish_reason`` directly. Never an inference from
    the answer's length or from the token count.
    """
    return getattr(llm_callable, "last_finish_reason", None) == "length"


async def build_cross_passage_consistency(
    state: Any,
    llm_callable: Optional[Callable[[str], Awaitable[str]]] = None,
    bridge: Any = None,
) -> Dict[str, Any]:
    """Decide whether the thesis's own passages contradict one another.

    The lens is the wired propositional reasoner (TweetyBridge SAT), called
    over a theory built from the FIRST READING's slots — never from the
    extraction window. ``bridge`` is injectable for the offline witness;
    production leaves it None and the wired bridge is built here.

    ONE call per document (#4062): the whole quoted carrier set, up to
    :data:`CROSS_PASSAGE_CALL_CAP`, in one vocabulary, plus the ``links``
    the words themselves imply. The links are decided ALONE first; each
    passage is decided alone WITH the links; then every pair of two usable
    passages is decided WITH the links. A passage unsatisfiable alone is a
    translation failure, counted and set aside — never a finding. A pair
    that could not be decided is counted, and one such pair is enough to
    keep the record off ``checked``: a gap never reads as a result.
    """
    payload: Dict[str, Any] = {
        "status": "unreachable",
        "reason": "",
        "checked": 0,
        "dropped_formulas": 0,
        "unquoted_slots": [],
        "pairs_decided": 0,
        "findings": [],
        # #4062 — a passage unsatisfiable alone (with the links) is a
        # translation failure: its id is set aside, COUNTED here, never a
        # finding and never one side of a pair. The former
        # ``single_passage_unsat`` field made it a contradiction; this one
        # only says which passages could not be used.
        "solo_unsat": [],
        # How many positioned pairs could not be decided at all — a missing
        # formula, a cut answer, a silent reasoner, a passage set aside or
        # left out of the call. ``checked`` requires 0 here.
        "pairs_not_decided": 0,
        # #4062 — a document with more quoted carriers than one call takes:
        # how many were left out. Their pairs are in ``pairs_not_decided``.
        "passages_left_out": 0,
        # How many links the model named, and whether they are satisfiable
        # by themselves. An unsatisfiable links set is set aside and the
        # check reads ``undecided`` (never a pair verdict built on it).
        "links_count": 0,
        "links_satisfiable": None,
        # #4062 relecture — the rule asks for a "links" key in EVERY answer.
        # Its absence, a null, a wrong type, a dict, a non-empty list with
        # any unreadable entry (a null, a number, a blank string) is a
        # translation gap, never the explicit empty list the rule calls a
        # good answer: no pair verdict rests on such a reply, and the record
        # says so (``undecided``, with every candidate pair counted not
        # decided) instead of ``checked``. Only an explicit ``[]`` or a
        # list of non-empty strings is legible.
        "links_legible": None,
        # The reply was cut at the token limit: counted, never read as "no
        # contradiction" (#3658 item 36d's channel, #4062's rule).
        "reply_cut": 0,
        # #3488 item 113 — the pairs the check had in front of it. Written
        # before the first early return: a check that never ran still says
        # what there was to oppose. #4062: it is also the count that
        # ``pairs_decided`` must reach for the record to read ``checked``.
        "candidate_pairs": 0,
        "basis": "cross_passage_consistency",
    }
    entries = _slot_entries(state)
    payload["candidate_pairs"] = len(_positioned_pairs(entries))
    if not entries:
        payload["reason"] = "no_first_reading_slots"
        return payload

    quoted = [e for e in entries if e["quote"]]
    payload["unquoted_slots"] = [e["slot"] for e in entries if not e["quote"]]
    if not quoted:
        payload["reason"] = "no_verbatim_quote_on_any_slot"
        return payload

    if llm_callable is None:
        payload["reason"] = "no_llm_translation_route"
        payload["pairs_not_decided"] = payload["candidate_pairs"]
        return payload

    # One call per document: the pairs the plan leaves undecided are only
    # those whose passage was left OUT of that call, and the record counts
    # them instead of reading them as "no contradiction".
    selected, left_out = _select_call_entries(quoted)
    payload["passages_left_out"] = left_out
    omitted_ids = {e["id"] for e in quoted} - {e["id"] for e in selected}

    if bridge is None:
        from argumentation_analysis.agents.core.logic.tweety_bridge import (
            TweetyBridge,
        )

        bridge = TweetyBridge()

    try:
        answer = await llm_callable(_translation_prompt(selected))
    except Exception as exc:
        # A transport error decides nothing: with pairs in front of it the
        # record cannot publish zero pairs undecided — every candidate is.
        payload["reason"] = f"translation_failed: {type(exc).__name__}"
        payload["pairs_not_decided"] = payload["candidate_pairs"]
        return payload
    if _cut_reply(llm_callable):
        # #4062 — the reply stopped at the token limit: its last passage is
        # missing, so no pair of it is decided. Counted, named, never read
        # as "no contradiction" (neither ``checked`` nor a finding).
        payload["reply_cut"] = 1
        payload["pairs_not_decided"] = payload["candidate_pairs"]
        payload["reason"] = "translation_cut_at_token_limit"
        return payload
    parsed = _parse_json_object(answer)
    formulas_by_id: Dict[str, List[str]] = {}
    for entry in selected:
        entry_formulas = _legible_formula_list(parsed.get(entry["id"]))
        if entry_formulas is not None:
            formulas_by_id[entry["id"]] = entry_formulas
            continue
        # A missing OR illegible passage is COUNTED, never read as "no
        # contradiction": it stays out of every pair, and its pairs are
        # undecided below (same treatment as a wholly missing passage).
        payload["dropped_formulas"] += 1
    raw_links = parsed.get("links")
    if isinstance(raw_links, list):
        links = [f.strip() for f in raw_links if isinstance(f, str) and f.strip()]
        # The rule's good answer is the EXPLICIT empty list, or a list whose
        # EVERY entry is a non-empty string. One unreadable entry in a
        # non-empty list (a null, a number, a blank string) means part of
        # the translation is missing: the readable links alone would still
        # drop what the model tried to say, so no verdict rests on it.
        links_legible = not raw_links or len(links) == len(raw_links)
    else:
        links = []
        links_legible = False
    payload["links_count"] = len(links)
    payload["links_legible"] = links_legible

    if not formulas_by_id:
        payload["reason"] = "translation_produced_no_formula"
        payload["pairs_not_decided"] = payload["candidate_pairs"]
        return payload

    if not links_legible:
        # No pair may rest on a links field the translation did not state:
        # deciding every formula SAT against [] would read an unreadable
        # reply as "no contradiction". Counted, named, never ``checked``.
        payload["status"] = "undecided"
        payload["reason"] = "links_field_unreadable"
        payload["pairs_not_decided"] = payload["candidate_pairs"]
        return payload

    # The links join every theory the solver decides — but only once they
    # are themselves satisfiable: an unsatisfiable links set would make
    # every theory UNSAT, so it is set aside and the check is undecided.
    links_sat: Optional[bool] = True
    if links:
        links_sat = await _decide(bridge, links)
    payload["links_satisfiable"] = links_sat
    if links_sat is not True:
        payload["pairs_not_decided"] = payload["candidate_pairs"]
        payload["status"] = "undecided"
        payload["reason"] = (
            "links_unsatisfiable" if links_sat is False else "links_not_decided"
        )
        return payload
    # The formulas the solver received: the translation's own — one entry
    # per passage plus the links. A pair theory repeats its two passages'
    # formulas, so it is not added here (the pair count is
    # ``pairs_decided``).
    payload["checked"] = sum(len(f) for f in formulas_by_id.values()) + len(links)

    # Each passage, WITH the links, on its own: a passage that contradicts
    # itself alone is a translation failure, set aside and counted — never
    # a finding, never one side of a pair (#4062 point 3).
    solo_verdicts: Dict[str, Optional[bool]] = {}
    for entry in selected:
        formulas = formulas_by_id.get(entry["id"])
        if not formulas:
            continue
        verdict = await _decide(bridge, formulas + links)
        solo_verdicts[entry["id"]] = verdict
        if verdict is False:
            payload["solo_unsat"].append(entry["id"])

    # Every pair of two usable passages, WITH the links — not only the
    # farthest of a batch: a contradiction the check located is recorded
    # wherever it sits (#4062 point 4).
    findings: List[Dict[str, Any]] = []
    decided_pairs = 0
    undecided_pairs = 0
    reasoner_silent = any(v is None for v in solo_verdicts.values())
    undecidable = {
        entry["id"] for entry in selected if solo_verdicts.get(entry["id"]) is not True
    }
    for left, right, _gap in _positioned_pairs(quoted):
        if left["id"] in omitted_ids or right["id"] in omitted_ids:
            # Left out of the one call: never opposed, so never a result.
            undecided_pairs += 1
            continue
        if left["id"] in undecidable or right["id"] in undecidable:
            undecided_pairs += 1
            continue
        left_formulas = formulas_by_id[left["id"]]
        right_formulas = formulas_by_id[right["id"]]
        verdict = await _decide(bridge, left_formulas + right_formulas + links)
        if verdict is None:
            reasoner_silent = True
            undecided_pairs += 1
            continue
        decided_pairs += 1
        if verdict is False:
            findings.append(_finding(left, right, origin="positioned_pair"))

    payload["pairs_decided"] = decided_pairs
    payload["pairs_not_decided"] = undecided_pairs
    payload["findings"] = findings
    if findings:
        payload["status"] = "inconsistent"
    elif undecided_pairs:
        # #4062 — ``checked`` means every pair with two usable passages was
        # decided and none contradicts. One undecided pair is a gap, and a
        # gap never reads as a result: the status says so, and the record's
        # counts say which gap (``dropped_formulas``, ``solo_unsat``,
        # ``passages_left_out``, ``reply_cut``, ``links_satisfiable``).
        payload["status"] = "undecided"
        payload["reason"] = (
            "the_reasoner_did_not_decide_a_pair_theory"
            if reasoner_silent
            else "some_pairs_not_opposed"
        )
    else:
        payload["status"] = "checked"
    return payload


def _slot_label(entry: Dict[str, Any]) -> str:
    """The French name of a slot, for the reader-facing block."""
    if entry["slot"] == "thesis":
        return "la thèse"
    if entry["slot"] == "mechanism":
        return "le mécanisme"
    return "un pilier de la thèse"


#: #3488 — every ``reason`` the module can write, mapped to one French
#: clause for the reader-facing note. The RECORD keeps the raw key (it is
#: the state's machine-readable vocabulary); only the NOTE translates it —
#: the Act II prompt forbids raw snake_case because writers copied such
#: tokens onto the reader surface (#3311, #3328). The dynamic reason is
#: keyed by its prefix: ``translation_failed: <ExceptionType>`` — the
#: exception class is producer detail, never reader words. The
#: completeness test walks the AST of every site that writes a ``reason`` —
#: this module, the phase's invoke callable (``no_shared_state``) and the
#: executor's failure sink (``phase_budget_exceeded``/``phase_failed``) —
#: and fails when one key has no clause here. The two #3683 keys name a
#: check that never ran its translation at all, so their clause speaks of
#: the PHASE, not of the reasoner. The #4062 keys name the cases where no
#: pair could be decided: an unsatisfiable links set is set aside (it would
#: make every theory UNSAT), and a pair the reasoner never opposed is a gap
#: named by its cause — a silent reasoner, a passage set aside or missing,
#: a passage left out of the one call, a reply cut at the token limit.
_REASON_CLAUSES: Dict[str, str] = {
    "no_first_reading_slots": (
        "aucun mouvement de première lecture n'avait été enregistré"
    ),
    "no_verbatim_quote_on_any_slot": (
        "aucun passage porteur ne porte de citation vérifiée"
    ),
    "no_llm_translation_route": "aucune route de traduction n'était disponible",
    "translation_failed": "la traduction des passages a échoué",
    "translation_produced_no_formula": (
        "la traduction n'a produit aucune formule exploitable"
    ),
    # #4062 — the two links cases: the links the model named contradict one
    # another, or the reasoner could not decide them. No pair verdict is
    # built on either, and the note says which.
    "links_unsatisfiable": (
        "les liens de sens entre les noms se contredisent entre eux"
    ),
    "links_not_decided": (
        "le raisonneur n'a pas tranché les liens de sens entre les noms"
    ),
    # #4062 relecture — the rule asks for a "links" key in every answer; a
    # missing, null, wrongly typed or unreadable one is a translation gap,
    # never the explicit empty list. The note names it, and no pair verdict
    # is built on that reply.
    "links_field_unreadable": (
        "la traduction n'a pas rendu le champ des liens de sens attendu"
    ),
    # #4062 — a pair the reasoner did not decide is a gap, named as such.
    "the_reasoner_did_not_decide_a_pair_theory": (
        "le raisonneur n'a pas tranché toutes les paires de passages"
    ),
    "some_pairs_not_opposed": (
        "certaines paires de passages n'ont pas pu être confrontées"
    ),
    # #4062 — a reply cut at the token limit: a part of the answer is
    # missing, and the note says so instead of letting the silence read as
    # a result.
    "translation_cut_at_token_limit": (
        "la réponse de traduction a été coupée à la limite de longueur"
    ),
    # #3683 — a check cut by its own phase budget is not "nothing to check":
    # the phase was attempted and died at its budget, and the reader is told
    # so. The exact clause the issue pins.
    "phase_budget_exceeded": "la phase a dépassé son budget de temps",
    "phase_failed": "la phase a échoué avant de produire un contrôle",
    # Written by the phase's invoke callable when the executor hands it no
    # shared state: the check had nowhere to read the passages.
    "no_shared_state": "la phase n'a trouvé aucun état où lire les passages",
}


def _reason_clause(reason: Any) -> str:
    """The French clause of a ``reason`` key, '' when there is none to say.

    Exact key first; then the dynamic prefixes (everything before the first
    ``:``); never the raw key back — an untranslated key printed as-is is
    the defect this table exists to close.
    """
    key = str(reason or "").strip()
    if not key:
        return ""
    if key in _REASON_CLAUSES:
        return _REASON_CLAUSES[key]
    prefix = key.split(":", 1)[0]
    return _REASON_CLAUSES.get(prefix, "")


#: How the block announces a located pair — the only case that says something
#: about the document rather than about the check.
LOCATED_CONTRADICTION_LEAD = "Le solveur établit une contradiction entre deux passages "


def cross_passage_note(state: Any) -> str:
    """The one reader-facing block of the check (#3432 ask 6b, #1941).

    #4062 — **only a located pair or a check that was not reached says
    anything to the writer.** A ``checked`` record adds NOTHING to the Act
    II prompt: its silence was measured being retold as a result, and even
    as a strength of the speech, while the check had nothing to decide. The
    record keeps the status and the counts; the note renders a pair (two
    verbatim quotes with their character positions) or the named absence of
    a check that never reached its verdict.

    Relecture — the silence covers a record with no located pair AND no
    passage set aside. A passage set aside as a translation failure
    (``solo_unsat``, or the retired ``single_passage_unsat`` of an old
    record) is a LIMIT of the check: it renders in the same words whether
    the status is ``undecided``, a historical ``inconsistent`` with no
    locatable pair, or a ``checked`` record that still carries such a
    passage — « non tranché », never the old claim that the text
    contradicts itself.

    The quotes are the moves' own characters (already citation-checked by
    the first reading), printed between « » with their position stated in
    characters, so the reader can find both passages.

    Empty on a state that carries no record at all (bare doubles): the
    prompt then omits the section rather than putting a producer's
    vocabulary where none ran — the #3395 rule.
    """
    record = getattr(state, "cross_passage_consistency", None)
    if isinstance(state, dict):
        record = state.get("cross_passage_consistency")
    if not isinstance(record, dict):
        return ""
    status = str(record.get("status") or "")
    if status not in ("inconsistent", "checked", "undecided", "unreachable"):
        return ""
    findings = [
        f
        for f in (record.get("findings") or [])
        if isinstance(f, dict)
        and isinstance(f.get("left"), dict)
        and isinstance(f.get("right"), dict)
    ]
    # The passages set aside as a translation failure, read BEFORE the
    # silence decision: the retired ``single_passage_unsat`` list of an old
    # record carries the same ids.
    solo = record.get("solo_unsat")
    if solo is None:
        old = record.get("single_passage_unsat")
        solo = [str(i) for i in old] if isinstance(old, list) else []
    if not isinstance(solo, list):
        solo = []
    if not findings:
        if not solo and status in ("checked", "inconsistent"):
            # #4062 — a record with no located pair AND no passage set aside
            # has nothing to tell the writer. ``checked`` is the measured
            # case (the writer turned the silence into a result). A record
            # written before the change may be ``inconsistent`` for one
            # passage said to contradict itself: those four recorded
            # passages did not contradict themselves, so the old
            # contradiction verdict is never restored, and a record with
            # nothing to show stays silent, loading without crashing.
            #
            # Relecture — when a passage WAS set aside, the silence would
            # hide the limit: the old ``inconsistent`` shape and a
            # ``checked`` record that still carries a set-aside passage
            # (``solo_unsat``) render the limit below, in the same words
            # as the ``undecided`` case (the check did not conclude).
            return ""
    lines: List[str] = [
        "[COHÉRENCE ENTRE PASSAGES ÉLOIGNÉS — contrôle par le raisonneur "
        "propositionnel]"
    ]
    if findings:
        for finding in findings:
            left = finding["left"]
            right = finding["right"]
            gap = finding.get("gap")
            lines.append(f"{LOCATED_CONTRADICTION_LEAD}à {gap} caractères d'écart :")
            for entry in (left, right):
                quote = str(entry.get("quote") or "")
                offset = entry.get("offset")
                if quote and isinstance(offset, int):
                    lines.append(
                        f"  — {_slot_label(entry)} « {quote} » " f"(position {offset})"
                    )
                else:
                    lines.append(f"  — {_slot_label(entry)} : citation non localisable")
            lines.append(
                "Aucune ligne du texte ne dit laquelle des deux positions "
                "l'emporte : le contrôle ne tranche pas, il constate."
            )
    else:
        # #3488 — the reason's clause, never its raw key, and the typo the
        # reader saw: « non tranché ». Relecture — only ``unreachable`` is
        # a check that was never reached; a historical ``inconsistent``
        # with no locatable pair and a ``checked`` record carrying a
        # set-aside passage are checks that did not conclude: « non
        # tranché », never « non atteint » and never the old contradiction.
        clause = _reason_clause(record.get("reason"))
        suffix = f" : {clause}" if clause else ""
        word = "non atteint" if status == "unreachable" else "non tranché"
        lines.append(f"Contrôle {word}{suffix} : aucune incohérence rapportée.")
    # #4062 — a passage unsatisfiable alone was a translation failure, not
    # a contradiction: its passage is named the way a located pair is (slot
    # in reader words, recorded quote between « », position), never by its
    # internal id, and it is never called a contradiction of the text. The
    # retired ``single_passage_unsat`` list of an old record carries the
    # same ids, so an old record still names its passages the same way —
    # without the verdict the old note printed.
    if solo:
        by_id = {entry["id"]: entry for entry in _slot_entries(state)}
        plural = "s" if len(solo) > 1 else ""
        lines.append(
            f"{len(solo)} passage{plural} mis de côté : sa traduction se "
            "contredit elle-même, ce qui est une limite du contrôle et non "
            "une contradiction du texte :"
        )
        for entry_id in solo:
            single_entry = by_id.get(str(entry_id))
            if (
                single_entry
                and str(single_entry.get("quote") or "")
                and isinstance(single_entry.get("offset"), int)
            ):
                lines.append(
                    f"  — {_slot_label(single_entry)} "
                    f"« {single_entry['quote']} » "
                    f"(position {single_entry['offset']})"
                )
            else:
                lines.append("  — un passage dont la citation n'est pas localisable")
    skipped = record.get("pairs_not_decided") or 0
    if not skipped:
        # A record written before #4062 counted the pairs split between two
        # translation lots: that number is still what was not decided.
        skipped = record.get("cross_batch_pairs_not_decided") or 0
    if skipped:
        # #3488 — a reader-facing line agrees: no ``paire(s)`` shorthand.
        plural = "s" if int(skipped) > 1 else ""
        verb = "n'ont pas" if int(skipped) > 1 else "n'a pas"
        lines.append(
            f"{int(skipped)} paire{plural} de passages {verb} pu être "
            f"décidée{plural} par le raisonneur."
        )
    left_out = record.get("passages_left_out") or 0
    if left_out:
        plural = "s" if int(left_out) > 1 else ""
        verb = "n'ont pas" if int(left_out) > 1 else "n'a pas"
        lines.append(
            f"{int(left_out)} passage{plural} porteur{plural} {verb} été "
            f"traduit{plural} : le lot dépasse la capacité d'un appel."
        )
    dropped = record.get("dropped_formulas") or 0
    if dropped:
        lines.append(f"{dropped} passage(s) sans traduction exploitable.")
    return "\n".join(lines)


__all__ = [
    "CROSS_PASSAGE_SLOTS",
    "build_cross_passage_consistency",
    "cross_passage_note",
]
