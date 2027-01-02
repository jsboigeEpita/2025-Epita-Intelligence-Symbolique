"""The restitution report renderer — assembles the 3 acts into one readable
Markdown (Epic #1134 / R6).

Replaces the dimensional dump (``UnifiedReportTemplate._render_markdown``) as the
report a reader meets first. The dump is retained, folded, as an engineering
appendix (provenance) — see :mod:`.appendix`.

Contract:

* **Input**: a :class:`~.acts.RestitutionActs` (3 markdown acts + opaque source
  id) and an optional shared-state mapping for the appendix.
* **Output**: a single Markdown string = header → Acte I/II/III → readability
  verdict → folded appendix.
* **Honesty**: a missing act is *named*, not omitted (fail-loud, #1019/#369).
  The readability gate's verdict is surfaced verbatim in the report for
  transparency — the report does not claim to be readable if the gate disagrees.
* **Privacy**: ``raw_text``/snippet keys are stripped from any appendix state;
  the renderer never writes to disk — the caller picks the (gitignored for real
  corpora) path. Only the opaque ``source_id`` reaches the header.

This renderer is deliberately decoupled from *how* the acts are produced. The
generators R2/R3/R4 slot in by populating a ``RestitutionActs``; the renderer
itself is agnostic (file-disjoint lane, per the coordinator dispatch).
"""

from __future__ import annotations

from dataclasses import dataclass
import html
import re
from typing import Any, Callable, List, Mapping, Optional, Sequence

from argumentation_analysis.reporting.restitution.read_first_section import (
    READ_FIRST_HEADING,
)

from .acts import ACT_TITLES, RestitutionActs
from .act_reader_contract_check import check_act_reader_contract
from .act3_refused_annex import render_refused_annex
from .act3_render_contract import RefusedFinding
from .appendix import render_appendix
from .factual_consistency_check import check_factual_consistency
from .formal_cause_check import check_formal_cause_attribution  # #3237
from .readability_gate import GateVerdict, ReadabilityGate
from .reader_vocabulary_check import _ISSUE_NUMBER_RE, check_reader_vocabulary
from .surplus_grounding_check import check_surplus_grounding

# Minimum substantive length for an act body, below which we treat it as
# "present but thin" and flag it (distinct from entirely missing). Generous: an
# honest degraded-act fallback wording is ~80 chars, so a real act should clear
# this comfortably.
_MIN_ACT_CHARS = 120

# Generic fallback for a missing act. Honest by construction: it names the
# missing act and what the reader loses, but it does NOT name a cause — the
# cause is only known from the precise motif filed in ``acts.degraded`` (when
# the generator ran far enough to record one). ``_MISSING_ACT_LEAD`` is the
# short form used when a motif *is* available and this wording cedes the floor
# to it (#1617).
_MISSING_ACT_LEAD = {
    1: "Acte I indisponible",
    2: "Acte II indisponible",
    3: "Acte III indisponible",
}

_MISSING_ACT_WORDING = {
    1: (
        "Acte I indisponible — le générateur de mise en situation n'a pas "
        "produit de cadre. Le rapport entre directement dans l'analyse sans "
        "filet de cadrage."
    ),
    2: (
        "Acte II indisponible — le récit dialectique n'a pas pu être généré. "
        "Le rapport n'a pas de substance narrative."
    ),
    3: (
        "Acte III indisponible — la conclusion actionnable n'a pas été générée. "
        "Le rapport s'arrête sans synthèse."
    ),
}


def _reader_reason(reason: str) -> str:
    """Remove internal issue references without hiding the recorded reason."""
    reason = re.sub(
        r"\s*\(\s*#\d{3,4}(?:\s*,\s*(?:c\.|critère)\s*\d+)?\s*\)", "", reason
    )
    reason = _ISSUE_NUMBER_RE.sub("", reason)
    return re.sub(r"\(\s*\)", "", reason).strip()


@dataclass
class RenderedReport:
    """The rendered restitution report + its gate verdict (for the caller)."""

    markdown: str
    verdict: GateVerdict


class RestitutionReportRenderer:
    """Assemble three acts + appendix into one readable Markdown report.

    Parameters mirror the spec's generation protocol (§7, step 5): assemble,
    run the readability gate, emit under an opaque corpus id.
    """

    def __init__(
        self,
        gate: Optional[ReadabilityGate] = None,
        *,
        min_act_chars: int = _MIN_ACT_CHARS,
    ):
        self.gate = gate or ReadabilityGate()
        self.min_act_chars = min_act_chars

    def render(
        self,
        acts: RestitutionActs,
        *,
        state: Optional[Mapping[str, Any]] = None,
        include_full_state_json: bool = False,
        refused_findings: Optional[Sequence[RefusedFinding]] = None,
        reading_ledger: Optional[Sequence[str]] = None,
        map_builder: Optional[Callable[[int], str]] = None,
        fallacy_annex_builder: Optional[Callable[[], str]] = None,
    ) -> RenderedReport:
        """Render the full restitution report.

        Args:
            acts: the three narrative acts + opaque source id.
            state: optional shared-state mapping for the folded appendix.
            include_full_state_json: opt-in full-state appendix (gitignored path
                only). Forwarded to :func:`~.appendix.render_appendix`.
            refused_findings: the formal findings the act does not print whole
                (#3560, #4115) — printed in the annex that closes the
                document. The caller computes them from the same evidence the
                act was built on; the renderer only places them.
            reading_ledger: every recorded reading, one line each (#4115) —
                placed in the folded appendix; Act III says it in two or three
                sentences.
        """
        body_parts: list[str] = []
        thin_notes: list[str] = []
        act3_start = 0
        for n in (1, 2, 3):
            if n == 3:
                act3_start = len("\n".join(body_parts)) + (1 if body_parts else 0)
            title = ACT_TITLES[n]
            text = (acts.as_dict()[n] or "").strip()

            body_parts.append(f"## {title}")
            body_parts.append("")

            if acts.is_missing(n):
                # fail-loud: name the missing act, never omit. But a missing
                # act may carry the *precise* reason it is missing in
                # ``acts.degraded`` (e.g. no LLM injected, LLM produced nothing,
                # no substrate). When such a motif exists, the generic wording
                # cedes the floor to it — the wording stays only when no motif
                # was recorded (#1617). The ``continue`` is deliberate: a
                # missing act must NOT also fall through to the degraded branch
                # *or* the "thin act" check (``min_act_chars``) below, which
                # would count 0 chars and add misleading noise.
                key = RestitutionActs.act_key(n)
                motif = acts.degraded.get(key)
                if motif:
                    body_parts.append(f"_{_MISSING_ACT_LEAD[n]}._")
                    body_parts.append("")
                    body_parts.append(
                        f"> ⚠️ **Acte dégradé** — {_reader_reason(motif)}"
                    )
                    body_parts.append("")
                else:
                    body_parts.append(f"_{_MISSING_ACT_WORDING[n]}_")
                    body_parts.append("")
                continue

            body_parts.append(text)
            body_parts.append("")

            # degradation provenance — surface honestly, don't hide
            key = RestitutionActs.act_key(n)
            if key in acts.degraded:
                body_parts.append(
                    f"> ⚠️ **Acte dégradé** — {_reader_reason(acts.degraded[key])}"
                )
                body_parts.append("")

            # thin act — present but suspiciously short (likely a stub)
            if len(text) < self.min_act_chars:
                thin_notes.append(
                    f"{title} est anormalement court ({len(text)} caractères) — "
                    f"sortie probablement stub ou dégradée."
                )

        body = "\n".join(body_parts).strip()

        # run the gate on the acts (presence + weaving + non-dump)
        verdict = self.gate.check(acts)
        if thin_notes:
            verdict = verdict.merge(GateVerdict(band="WARN", reasons=thin_notes))

        # factual cross-check of rendered prose vs appendix (#1316, opt A):
        # detect prose theatre — a formal authority cited for an inconsistency
        # the appendix data does not support. Composes with the structural gate
        # as defense-in-depth with the #1297 prompt guardrail. Skipped honestly
        # (PASS) when no state was provided (no source of truth to check against).
        verdict = verdict.merge(check_factual_consistency(body, state))

        # #3237 — the recorded formal cause is the only cause a formal
        # constat may state: a voice-clash sentence for a contradiction the
        # run recorded otherwise is flagged (defense in depth with the Act II
        # prompt rule and producer-side strip, the #3159 lesson).
        verdict = verdict.merge(check_formal_cause_attribution(body, state))

        # #1914 criteria 8 + 5 — the reader-chair fixture: the surplus claim
        # in the prose must be grounded in the state's re-derived
        # non-procedural surplus. Same defense-in-depth shape as the factual
        # cross-check: the prompt INSTRUCTS the honest refusal, this detector
        # catches any claim that leaks through anyway; symmetrically it never
        # polices a surplus CLAIM the state actually establishes
        # (anti-pendulum) — but it does reject a DENIAL of one the state
        # establishes (criterion 5's mirror half).
        verdict = verdict.merge(check_surplus_grounding(body, state))

        # #1914 criteria 1+7 — the reader-surface vocabulary: issue numbers,
        # spec pointers, dict literals and gate echoes must not reach the
        # acts, and raw specialist badges must not enumerate there. Body
        # only — the folded appendix keeps these tokens by contract
        # (criterion 6), so the boundary of the scan is itself the ± pair.
        verdict = verdict.merge(check_reader_vocabulary(body))

        # #1914 criteria 2-4 (dispatch R1059) — deterministic post-render
        # observations on the acts: formal citations without derivation,
        # labels without function, Act III ranked shape. DIAGNOSTICS ONLY:
        # the findings ride into the folded appendix (audit side) and never
        # touch the verdict — the prose is a model output, one degrades in
        # the state, one does not raise. The acts themselves are never
        # modified: the appendix section is the only thing this adds.
        contract_findings = check_act_reader_contract(body)

        # The map precedes Act I; the budget ends at the first closing section
        # within Act III, or at the end of the acts when no such section exists.
        if map_builder is not None:
            closing = re.search(r"(?m)^### Comment [^\r\n]*", body[act3_start:])
            budget = act3_start + closing.start() if closing else len(body)
            body = map_builder(budget) + body

        # The map has now selected its details; build the inventory once.
        fallacy_annex = fallacy_annex_builder() if fallacy_annex_builder else ""

        # assemble the final document
        doc = self._assemble(
            acts,
            body,
            verdict,
            state,
            include_full_state_json,
            contract_findings,
            refused_findings,
            reading_ledger,
            fallacy_annex=fallacy_annex,
        )
        # The page decodes entities into text nodes; count the same visible text.
        issue_count = len(_ISSUE_NUMBER_RE.findall(html.unescape(doc)))
        doc = self._assemble(
            acts,
            body,
            verdict,
            state,
            include_full_state_json,
            contract_findings,
            refused_findings,
            reading_ledger,
            issue_count=issue_count,
            fallacy_annex=fallacy_annex,
        )
        return RenderedReport(markdown=doc, verdict=verdict)

    # -- assembly -------------------------------------------------------------

    def _assemble(
        self,
        acts: RestitutionActs,
        body: str,
        verdict: GateVerdict,
        state: Optional[Mapping[str, Any]],
        include_full_state_json: bool,
        contract_findings: Optional[List[Any]] = None,
        refused_findings: Optional[Sequence[RefusedFinding]] = None,
        reading_ledger: Optional[Sequence[str]] = None,
        issue_count: Optional[int] = None,
        fallacy_annex: str = "",
    ) -> str:
        source = (acts.source_id or "corpus_anonyme").strip()
        parts: list[str] = []

        # header — opaque id only, privacy HARD. #1914: the fixed preamble
        # names no toolchain (the enumeration was a reader-surface pipeline
        # vocabulary leak, 49/49 renders); it points at the fold instead.
        parts.append(f"# Rapport de restitution — {source}")
        parts.append("")
        parts.append(
            "Récit en trois actes (mise en situation → analyse narrative → "
            "conclusion actionnable). Les preuves spécialistes sont citées en "
            "appui du récit, jamais une énumération ; leur détail vérifiable "
            "est replié dans l'annexe ci-dessous."
        )
        parts.append("")

        # #4138 — the passages to be wary of come before the narrative.
        if acts.read_first:
            parts.append(f"## {READ_FIRST_HEADING}")
            parts.append("")
            parts.append(acts.read_first)
            parts.append("")

        # the narrative body
        parts.append(body)
        parts.append("")

        # the folded dimensional appendix (provenance). #1914: the gate
        # self-diagnostic rides INSIDE the fold — auditability intact, reader
        # surface clean (the contract lists gate diagnostics as appendix
        # material; the verdict block is the first thing on unfold).
        parts.append(
            render_appendix(
                state,
                include_full_state_json=include_full_state_json,
                gate_block=self._render_verdict_block(verdict, issue_count),
                contract_findings=contract_findings,
                reading_ledger=reading_ledger,
            )
        )

        # #3560 (item 108), #4115: the formal findings the act does not print
        # whole — a second fold, beside the dimensional appendix. The act does
        # not change; the annex holds them, verbatim, under their frame and
        # with their class.
        annex = render_refused_annex(refused_findings or [])
        if annex:
            parts.append(annex)
        if fallacy_annex:
            parts.append(fallacy_annex)

        return "\n".join(parts).rstrip() + "\n"

    @staticmethod
    def _render_verdict_block(
        verdict: GateVerdict, issue_count: Optional[int] = None
    ) -> str:
        icon = {"PASS": "✅", "WARN": "⚠️", "FAIL": "❌"}.get(verdict.band, "•")
        lines = [
            "---",
            "",
            f"## {icon} Gate lisibilité — {verdict.band}",
            "",
        ]
        if verdict.reasons:
            lines.append("Contrôles structurels (règle de tissage) :")
            lines.append("")
            for r in verdict.reasons:
                lines.append(f"- {_reader_reason(r)}")
        else:
            lines.append(
                "Tous les contrôles structurels passent : 3 actes présents et "
                "non-triviaux, aucune référence de cadre nue (énumération)."
            )
        lines.append("")
        if issue_count is not None:
            noun = (
                "référence interne numérotée"
                if issue_count == 1
                else "références internes numérotées"
            )
            lines.append(
                f"Le rapport entier contient {issue_count} {noun}, annexes comprises."
            )
            lines.append("")
        lines.append("_Verdict du contrôle de lisibilité._")
        return "\n".join(lines)


def render_restitution_report(
    acts: RestitutionActs,
    *,
    state: Optional[Mapping[str, Any]] = None,
    include_full_state_json: bool = False,
    gate: Optional[ReadabilityGate] = None,
    refused_findings: Optional[Sequence[RefusedFinding]] = None,
    reading_ledger: Optional[Sequence[str]] = None,
    map_builder: Optional[Callable[[int], str]] = None,
    fallacy_annex_builder: Optional[Callable[[], str]] = None,
) -> RenderedReport:
    """Shorthand entry point: render a restitution report in one call.

    This is the public face of the package for callers that already hold a
    :class:`RestitutionActs` (e.g. the spectacular pipeline, once the act
    generators R2/R3/R4 populate it). Returns the rendered markdown *and* the
    gate verdict so the caller can branch on readability.

    ``refused_findings`` are the formal findings the act does not print whole
    (#3560): the document closes on the annex that prints them.
    ``reading_ledger`` is every recorded reading, for the folded appendix (#4115).
    """
    return RestitutionReportRenderer(gate=gate).render(
        acts,
        state=state,
        include_full_state_json=include_full_state_json,
        refused_findings=refused_findings,
        reading_ledger=reading_ledger,
        map_builder=map_builder,
        fallacy_annex_builder=fallacy_annex_builder,
    )
