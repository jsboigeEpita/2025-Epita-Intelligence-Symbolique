#!/usr/bin/env python3
"""Corpus batch runner — encrypted corpus → per-doc sanitized signatures.

Iterates over every (source, extract) in the encrypted dataset, runs the
chosen workflow on each, and persists both the full state dump and a
privacy-safe signature.

Supports checkpoint/resume: after each DAG level, a checkpoint file is
written atomically.  On crash, ``--resume`` picks up from the last
checkpoint instead of restarting the document.

Usage:
    python scripts/dataset/run_corpus_batch.py \\
        --workflow spectacular \\
        --output-dir analysis_kb/signatures \\
        --max-docs 0 \\
        --skip-existing

    # Resume an interrupted batch
    python scripts/dataset/run_corpus_batch.py --resume

Runbook B — pre-campaign canary (#2282, coord arbitration 2026-09-18):
    Every run stamps its environment on stdout next to the results, and in
    each signature file. Before launching (or trusting) a campaign:
    1. Probe the environment axis you depend on:
        python -c "from argumentation_analysis.evaluation.env_manifest import environment_manifest as m; print(m()['jvm'])"
    2. A stamp ``jvm: not_started`` on a JVM-facing campaign means the formal
       phases ran dead (#2276): STOP&REPAIR — fix the environment (jars in
       libs/tweety or Maven for provisioning), never pin around it.
    3. After the run, the summary stamp is the canary verdict: a not-started
       JVM next to green-looking buckets is a dead run regardless of ``ok``.

One batch at a time per clone (#4111): a run locks ``analysis_kb/.pipeline.lock``
before its first write and holds it until the process ends.

Output layout (all gitignored):
    analysis_kb/
    ├── .pipeline.lock  held by the running batch
    ├── checkpoints/   <opaque_id>.checkpoint.json
    ├── state_dumps/   state_full_<opaque_id>.json
    └── signatures/    signature_<opaque_id>.json
"""

from __future__ import annotations

import argparse
import asyncio
import faulthandler
import json
import logging
import os
import re
import sys
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from argumentation_analysis.evaluation.env_manifest import (
    environment_manifest,
    render_environment_stamp,
)
from argumentation_analysis.evaluation.run_provenance import provenance_block
from argumentation_analysis.services.model_prices import PRICES_READ_ON
from argumentation_analysis.reporting.restitution.conclusion_salience import (
    projection_from_state,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
# #3700 — the panel's ONE parser lives in a module whose top level imports
# nothing from ``argumentation_analysis``, so an instrument that must stay
# keyless and model-clientless (the act-replay preflight, #3658 item 46c) can
# name a panel without loading this file. Imported from there under this
# module's name, which three call sites still read; a copy would drift (#3375).
from argumentation_analysis.core.jvm_preflight import (  # noqa: E402
    PREFLIGHT_MODULE,
    check_java,
)
from scripts.dataset import act_health  # noqa: E402
from scripts.dataset.panel_ids import parse_doc_ids  # noqa: E402
from scripts.dataset.writer_lock import hold_for_life, lock_path  # noqa: E402

#: The provenance word for a batch run with --without-java (#4214).
JAVA_DECLINED = "declined"
DATA_DIR = REPO_ROOT / "argumentation_analysis" / "data"
ENCRYPTED_PATH = DATA_DIR / "extract_sources.json.gz.enc"
DEFAULT_KB = REPO_ROOT / "analysis_kb"


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger("corpus_batch")


class _SafeEncoder(json.JSONEncoder):
    """JSON encoder that converts sets to sorted lists."""

    def default(self, o: Any) -> Any:
        if isinstance(o, set):
            return sorted(o, key=str)
        return super().default(o)


# ---------------------------------------------------------------------------
# Metadata classifier — simple heuristics from source_name / date
# ---------------------------------------------------------------------------


def classify_metadata(source_name: str, date_iso: str = "") -> Dict[str, str]:
    """Infer discourse_type, era, regime_type from source metadata.

    This is a best-effort heuristic.  When metadata is unavailable the
    fields default to ``"unknown"``.
    """
    meta: Dict[str, str] = {
        "discourse_type": "unknown",
        "era": "unknown",
        "regime_type": "unknown",
        "year_bucket": "unknown",
    }
    name_lower = source_name.lower()

    # Era from date
    if date_iso and len(date_iso) >= 4:
        try:
            year = int(date_iso[:4])
            meta["era"] = str(year)
            bucket = f"{(year // 5) * 5}-{(year // 5) * 5 + 4}"
            meta["year_bucket"] = bucket
        except ValueError:
            pass

    # Discourse type heuristics (very loose)
    political_kw = {"discours", "president", "ministre", "chancelier", "speech"}
    media_kw = {"editorial", "tribune", "chronique", "op-ed"}
    scientific_kw = {"etude", "rapport", "study", "report"}
    if any(kw in name_lower for kw in political_kw):
        meta["discourse_type"] = "political"
    elif any(kw in name_lower for kw in media_kw):
        meta["discourse_type"] = "media"
    elif any(kw in name_lower for kw in scientific_kw):
        meta["discourse_type"] = "scientific"

    # #1906: ``regime_type`` was assigned "democracy" unconditionally here --
    # not a heuristic but a constant, contradicting this function's own
    # docstring ("the fields default to unknown"). It has no code consumer, yet
    # since #1913 wired ``source_metadata`` through the batch runner it reaches
    # the Act I framing verbatim (act1_framing_plugin renders every key), so the
    # model was handed a hard-coded claim about every source as established
    # metadata. Removed rather than replaced: the declared default already says
    # "unknown", and a corpus definition that states the regime now wins at the
    # merge site below.

    return meta


def merge_source_metadata(
    classified: Dict[str, str], src_meta: Dict[str, Any]
) -> Dict[str, str]:
    """Overlay a corpus definition's explicit metadata onto the inference.

    #1906: explicit structured metadata wins over label inference, field by
    field. The previous ``classified.setdefault(k, v)`` did the opposite:
    ``classify_metadata`` always writes its four keys, so an explicit ``era``
    from the definition was discarded in favour of the inferred ``"unknown"``
    -- the sentinel is a value, and ``setdefault`` treats it as present. Only
    keys the inference never writes (e.g. ``speaker``) used to survive.

    An explicit ``"unknown"`` does **not** erase a resolved inference:
    precedence is for values, not for the sentinel. Extracted from ``main()``
    so the merge is reachable by a test -- inline, it could only be checked by
    a copy of itself, which cannot fail.
    """
    merged = dict(classified)
    for k, v in src_meta.items():
        if v not in (None, "", "unknown"):
            merged[k] = v
        else:
            merged.setdefault(k, v)
    return merged


# ---------------------------------------------------------------------------
# Legacy label parser (#1906 scope item 2)
# ---------------------------------------------------------------------------

_GENRE_KEYWORDS = [
    ("compte rendu", "rapport"),
    ("editorial", "éditorial"),
    ("discours", "discours"),
    ("speech", "discours"),
    ("address", "discours"),
    ("débat", "débat"),
    ("debat", "débat"),
    ("rapport", "rapport"),
]

# Parenthetical file-format tags — not venues, whatever else they say.
_FORMAT_TAG_RE = re.compile(r"\A(?:pdf|mp3|wav|txt|docx?|source)\Z", re.IGNORECASE)

_FRENCH_MONTHS = (
    "janvier|février|mars|avril|mai|juin|juillet|"
    "août|septembre|octobre|novembre|décembre"
)
_DATE_NUMERIC_RE = re.compile(r"\b(\d{1,2}/\d{1,2}/(\d{4}))\b")
_DATE_FRENCH_RE = re.compile(
    rf"\b(\d{{1,2}}(?:er)?\s+(?:{_FRENCH_MONTHS})\s+(\d{{4}}))\b", re.IGNORECASE
)
_YEAR_RE = re.compile(r"\b(1[5-9]\d{2}|20\d{2})\b")
_TITLE_STOPWORDS = {"the", "le", "la", "les", "du", "de", "des", "un", "une"}


def _person_shaped(segment: str) -> bool:
    """True for a ``First Last`` / ``First Middle Last`` person name."""
    words = segment.split()
    return (
        2 <= len(words) <= 3
        and all(w[:1].isupper() for w in words)
        and not any(w.lower() in _TITLE_STOPWORDS for w in words)
    )


def parse_legacy_label(source_name: str) -> Dict[str, str]:
    """Structurally parse a legacy corpus source label into short metadata.

    #1906: most corpus definitions carry speaker/title/year information only
    in the label string. Without a parser, ``source_metadata`` reached Act I
    as ``unknown`` for fields the label states explicitly, and Act III then
    inferred the speaker from the text — the inter-act contradiction this
    issue exists to close.

    Only structurally stated information is claimed: a field the label does
    not carry is omitted, never invented. Precedence (heuristics < parsed
    label < explicit corpus metadata) is applied by the merge sites above.
    """
    meta: Dict[str, str] = {}
    text = source_name.strip()

    year: Optional[int] = None
    m = _DATE_NUMERIC_RE.search(text) or _DATE_FRENCH_RE.search(text)
    if m:
        meta["date_or_year"] = m.group(1)
        year = int(m.group(2))
    else:
        m = _YEAR_RE.search(text)
        if m:
            year = int(m.group(1))
            meta["date_or_year"] = str(year)
    if year is not None:
        meta["era"] = str(year)
        meta["year_bucket"] = f"{(year // 5) * 5}-{(year // 5) * 5 + 4}"

    paren = re.search(r"\(([^)]*)\)", text)
    if paren and paren.group(1).strip():
        inner = paren.group(1).strip()
        if not (
            _DATE_NUMERIC_RE.search(inner)
            or _DATE_FRENCH_RE.search(inner)
            or _FORMAT_TAG_RE.match(inner)
            or inner.isupper()
        ):
            # #3051 — an all-caps parenthetical is an acronym, and an acronym
            # names its issuer (publisher, agency, broadcaster), never the
            # arena. Filing it as ``venue`` staged speeches at the publisher
            # of the transcript (Acts I/III rendered it as the place and the
            # audience; census over the corpus parentheticals: 2 of 3 were
            # misfiled, no explicit metadata field exists to settle it, so the
            # shape is the decider). Omitted rather than re-keyed as a
            # provenance tag: no reader renders one, and a produced key with
            # no reader is #1019's family. The mixed-case institution shape
            # still files as venue.
            meta["venue"] = inner

    lowered = text.lower()
    for keyword, genre in _GENRE_KEYWORDS:
        if re.search(rf"\b{re.escape(keyword)}\b", lowered):
            meta["genre"] = genre
            keyword_pos = lowered.find(keyword)
            break
    else:
        keyword_pos = -1

    segments = [s.strip() for s in re.split(r"\s+-\s+", text) if s.strip()]
    if len(segments) >= 2:
        if (
            len(segments) == 2
            and len(segments[0].split()) == 1
            and _person_shaped(segments[1])
        ):
            # ``Oeuvre - Auteur``, the inverted shape.
            meta["speaker"] = segments[1]
            meta["title"] = segments[0]
        else:
            meta["speaker"] = segments[0]
            meta["title"] = " - ".join(segments[1:])
        for key in ("speaker", "title"):
            meta[key] = _YEAR_RE.sub("", meta[key]).strip()
            meta[key] = re.sub(r"\s*\([^)]*\)", "", meta[key]).strip()
    elif keyword_pos > 0:
        speaker = text[:keyword_pos].strip(" -:–")
        if speaker:
            meta["speaker"] = speaker
    # #2877 — a third branch used to stand here, filing a bare hyphenated pair
    # at the head of the label (``<NameA>-<NameB>``) as a ``speaker``. That is
    # the shape a debate or a two-author series takes, and nothing on the label
    # says which of the two speaks, or that a series rather than an orator is
    # being named at all. Traced on the document #2845 was opened from: its
    # recorded metadata carries ``speaker`` with neither ``title`` nor ``genre``,
    # which rules out the two branches above and leaves only this one.
    # Removed rather than narrowed — the pair is equally ambiguous as a
    # hyphenated given name (``Jean-Luc`` matches the same regex), so no
    # predicate over the text recovers a speaker claim the label does not carry,
    # and this module's contract is to omit such a field, never invent one. The
    # two branches above still attribute a speaker whenever the label marks the
    # position (a `` - `` separator, a genre keyword), so a label naming one
    # person still yields one; a label of the removed shape now yields none,
    # which the restitution acts render honestly ("aucune métadonnée
    # renseignée", #2845).

    meta = {k: v for k, v in meta.items() if v}
    return meta


# ---------------------------------------------------------------------------
# Checkpoint-aware per-document processing
# ---------------------------------------------------------------------------


def strip_reader_header(text: str) -> Tuple[str, int]:
    """Remove a leading reader metadata block, retaining the body verbatim.

    The reader header exists in two shapes and both are stripped: fields on
    separate lines (#3487's original wording) and all fields on one line,
    separated by spaces — the shape the analysed corpus actually carries
    (#3490 review: the marker sits mid-line, body right after its single
    following space). Recognition is by prefix fields, not line anchors: the
    block must start at offset 0 with ``Title:`` or ``URL Source:`` and carry
    its ``Markdown Content:`` marker within the first 1 500 characters,
    whatever separates the fields.
    """
    marker = re.search(r"Markdown Content:[^\S\r\n]*(?:\r?\n)?", text)
    if marker is None or marker.end() > 1500:
        return text, 0
    prefix = text[: marker.start()]
    if not re.match(r"(?:Title|URL Source):", prefix):
        return text, 0
    return text[marker.end() :], marker.end()


_LINK_URL = r"https?://(?:[^\s()]|\([^\s()]*\))*"
_TIMESTAMP_LINK = rf"\\?\[\d{{1,2}}(?::\d{{2}}){{1,2}}\\?\]\({_LINK_URL}\)"
# A transcript's timestamp link, with the parentheses that wrap it, if any.
_ANY_TIMESTAMP_LINK = rf"(?:\({_TIMESTAMP_LINK}\)|{_TIMESTAMP_LINK})"
_TIMESTAMP_LINK_RE = re.compile(
    rf"(?:(?<=\s)|\A){_ANY_TIMESTAMP_LINK}[ \t]+|{_ANY_TIMESTAMP_LINK}"
)
_TEXT_LINK_RE = re.compile(rf"(?<![\\!])\[(?P<label>[^\[\]\n]*)\]\({_LINK_URL}\)")


def strip_link_markup(text: str) -> Tuple[str, int]:
    """Remove link markup from a source text (#4186).

    A transcript export puts a timestamp link before its passages, and the
    analysis read each one as words of the speaker. A timestamp link goes
    whole, with one of the two spaces around it. A link whose label is text
    keeps the label. A text without a link comes back unchanged. Returns the
    text and the number of characters removed.
    """
    stripped = _TEXT_LINK_RE.sub(r"\g<label>", _TIMESTAMP_LINK_RE.sub("", text))
    return stripped, len(text) - len(stripped)


def expand_corpus(
    definitions: List[Dict[str, Any]],
    max_chars: int = 0,
    doc_ids: Optional[List[str]] = None,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, str]], int]:
    """Flatten corpus definitions into per-document records, named skip counts.

    #1909 slice 2: a document skipped for length and a source that produced
    no document are populations the batch summary must be able to count — the
    ``skipped_too_long`` and ``source_without_extract`` buckets. Returns
    ``(docs, omitted_sources, skipped_too_long)``.

    #3375: ``doc_ids`` narrows the result to a panel, IN THE ORDER THE PANEL
    ASKED FOR (a panel file is a reading order, not a corpus order). An id
    the corpus does not carry — or one ``--max-chars`` filtered out — is an
    error, not a shorter panel: a typo would otherwise run nine documents and
    report ten.
    """
    from argumentation_analysis.evaluation.opaque_id import opaque_id as _opaque_id

    docs: List[Dict[str, Any]] = []
    omitted_sources: List[Dict[str, str]] = []
    skipped_too_long = 0
    for source_def in definitions:
        src_name = source_def.get("source_name", "unknown")
        src_meta = source_def.get("metadata", {})
        date_iso = src_meta.get("date_iso", source_def.get("date", ""))
        # #1906 precedence chain: keyword heuristics < parsed legacy label <
        # explicit corpus metadata. Each layer may only resolve what the
        # previous one left unknown or absent.
        classified = merge_source_metadata(
            merge_source_metadata(
                classify_metadata(src_name, date_iso),
                parse_legacy_label(src_name),
            ),
            src_meta,
        )

        src_oid = _opaque_id(src_name)
        extracts = source_def.get("extracts", [])
        src_doc_count = 0
        n_filtered = 0
        n_no_text = 0
        for ext_idx, extract in enumerate(extracts):
            # #3392 ask 2 — the EXTRACT is the record: extract-level metadata
            # overlays the source-level classification with the same #1906
            # precedence (explicit values win, the "unknown" sentinel does
            # not erase a resolved inference). Before this, an extract that
            # recorded its own event, participants or title carried fields
            # nothing read — source[9]-shaped extracts already do.
            ext_meta = extract.get("metadata")
            doc_meta = (
                merge_source_metadata(classified, ext_meta)
                if isinstance(ext_meta, dict)
                else classified
            )
            # Corpus uses "extract_text" (not "full_text") at extract level.
            # Fallback chain: extract_text → full_text_segment → source full_text.
            full_text = (
                extract.get("extract_text", "")
                or extract.get("full_text_segment", "")
                or source_def.get("full_text", "")
            )
            full_text, reader_header_stripped = strip_reader_header(full_text)
            full_text, link_markup_stripped = strip_link_markup(full_text)
            if not full_text:
                logger.info(
                    "[%s] skip (extract %d/%d has no text after fallback chain)",
                    src_oid,
                    ext_idx + 1,
                    len(extracts),
                )
                n_no_text += 1
                continue
            if max_chars > 0 and len(full_text) > max_chars:
                logger.info(
                    "[%s] skip (text too long: %d > %d)",
                    src_oid,
                    len(full_text),
                    max_chars,
                )
                n_filtered += 1
                continue
            # Per-extract unique ID: src_oid_ext_N or src_oid if only 1 extract
            if len(extracts) > 1:
                oid = f"{src_oid}_ext{ext_idx}"
            else:
                oid = src_oid
            docs.append(
                {
                    "source_name": src_name,
                    "source_opaque_id": src_oid,
                    "opaque_id": oid,
                    "full_text": full_text,
                    "reader_header_stripped": reader_header_stripped,
                    "link_markup_stripped": link_markup_stripped,
                    "metadata": doc_meta,
                }
            )
            src_doc_count += 1

        skipped_too_long += n_filtered
        if src_doc_count == 0:
            if not extracts:
                cause = "0 extract"
            elif n_filtered and n_no_text:
                cause = (
                    f"{n_filtered} extract(s) filtered, " f"{n_no_text} without text"
                )
            elif n_filtered:
                cause = f"all {n_filtered} extract(s) filtered (--max-chars)"
            else:
                cause = f"all {n_no_text} extract(s) without text"
            logger.info("[%s] source without documents: %s", src_oid, cause)
            omitted_sources.append({"opaque_id": src_oid, "cause": cause})

    if doc_ids is not None:
        by_id = {doc["opaque_id"]: doc for doc in docs}
        missing = [item for item in doc_ids if item not in by_id]
        if missing:
            raise ValueError(
                f"panel id(s) not in the corpus — unknown, or filtered out by "
                f"--max-chars: {missing}"
            )
        docs = [by_id[item] for item in doc_ids]

    return docs, omitted_sources, skipped_too_long


# #4367 — ``degraded_empty_act`` counts with the failures: the run came back
# on its own, but one of its acts is missing, so the document is not
# delivered. The batch does not pass on it, and a resume draws it again.
_FAILED_STATUSES = (
    "failed",
    "partial_timeout",
    "partial_error",
    act_health.EMPTY_ACT_STATUS,
    "unknown",
)


def summarize_batch(
    outcome_counts: Dict[str, int],
    skipped_too_long: int,
    sources_without_extract: int,
) -> Dict[str, Any]:
    """Project per-document outcomes into the five reader-facing buckets.

    ``argumentative`` maps from ``ok`` (the pipeline has no other success
    status; the tri-state lives in ``document_classification``), the valid
    no-analysis terminal keeps its own bucket (#1909), and every failure,
    partial, and unreadable status lands in ``failed`` with the raw status
    counts preserved under ``failed_detail`` — the buckets are a sum for
    humans, never a replacement of what the runner must be able to say.

    #4367 — a document whose analysis ended with an empty act lands there
    too, under its own status: how many are in that case is readable
    without opening a signature.
    """
    failed_detail = {
        status: outcome_counts.get(status, 0) for status in _FAILED_STATUSES
    }
    return {
        "argumentative": outcome_counts.get("ok", 0),
        "non_argumentative": outcome_counts.get("non_argumentative", 0),
        "failed": sum(failed_detail.values()),
        "skipped_too_long": skipped_too_long,
        "source_without_extract": sources_without_extract,
        "failed_detail": failed_detail,
    }


def render_batch_summary(summary: Dict[str, Any]) -> str:
    return (
        "Batch summary: argumentative={} non_argumentative={} failed={} "
        "skipped_too_long={} source_without_extract={} (failed detail: {})".format(
            summary["argumentative"],
            summary["non_argumentative"],
            summary["failed"],
            summary["skipped_too_long"],
            summary["source_without_extract"],
            summary["failed_detail"],
        )
    )


def render_batch_verdict(summary: Dict[str, Any]) -> str:
    failed = summary["failed"]
    if failed:
        # #4367 — "failed" alone would read as a crash: an empty act is a
        # run that came back short, and the remedy is a resume, not a fix.
        empty_act = (summary.get("failed_detail") or {}).get(
            act_health.EMPTY_ACT_STATUS, 0
        )
        if empty_act:
            return (
                f"Verdict: FAIL ({failed} document(s) failed, {empty_act} with an "
                "empty act: a resume draws them again)"
            )
        return f"Verdict: FAIL ({failed} document(s) failed)"
    return "Verdict: PASS (0 documents failed)"


def render_empty_act_restitution(doc_id: str, outcome: Dict[str, Any]) -> str:
    """#4367 — the reader-facing line for a document whose analysis ended
    with an empty act: which act, what the writer recorded, what follows.

    The reason is the act writers' own closed vocabulary (motif codes and
    notes); no passage of the document travels here.
    """
    acts = ", ".join(str(act) for act in outcome.get("empty_acts") or [])
    reason = outcome.get("reason")
    return (
        f"{doc_id}: the analysis ended with an empty act ({acts}) — not finished, "
        f"a resume draws it again; recorded ({outcome.get('trace', 'unknown')}): "
        f"{reason}"
    )


def _usage_totals(usage: Dict[str, Any]) -> Dict[str, int]:
    """Prompt/completion/calls summed across the per-phase buckets (#2849).

    #3095 — only phase buckets carry ``calls``; the run-level fields the
    accounting now adds (``unpriced_calls`` is a dict too) are not phases and
    must not inflate the phase count."""
    prompt = completion = calls = without_usage = 0
    phases = 0
    for value in usage.values():
        if not isinstance(value, dict) or "calls" not in value:
            continue
        prompt += int(value.get("prompt_tokens", 0))
        completion += int(value.get("completion_tokens", 0))
        calls += int(value.get("calls", 0))
        without_usage += int(value.get("calls_without_usage", 0))
        phases += 1
    return {
        "prompt_tokens": prompt,
        "completion_tokens": completion,
        "calls": calls,
        "calls_without_usage": without_usage,
        "phases": phases,
    }


def render_usage_line(usage: Optional[Dict[str, Any]]) -> str:
    """#2849 — one token-usage line. #3095: the run's cost is computed from
    its own tokens through the dated price table; the provider-reported
    figure is printed apart and labelled, because a BYOK route reports 0 on
    every call and that zero is never the run's cost. An unknown model is
    named ("not priced: <id>"), never shown as 0. A missing dollar figure —
    legacy dicts, no priceable call — stays "not reported" (#2849 DoD 2)."""
    if not usage:
        return "LLM usage: not measured (no accounting window)"
    totals = _usage_totals(usage)
    computed = usage.get("computed_cost_usd")
    unpriced = usage.get("unpriced_calls") or {}
    unverified = usage.get("unverified_price_calls") or {}
    reported = usage.get("cost_usd")
    without_usage = totals["calls_without_usage"]
    tokens_txt = (
        f"{totals['prompt_tokens']} prompt + {totals['completion_tokens']} completion tokens"
        if not without_usage
        else f"not reported for {without_usage} of {totals['calls']} call(s)"
    )

    if isinstance(computed, (int, float)):
        priced_calls = totals["calls"] - sum(unpriced.values())
        cost_txt = f"${computed:.4f} (price table read {PRICES_READ_ON}"
        if unpriced:
            cost_txt += f"; {priced_calls} of {totals['calls']} call(s) priced"
        cost_txt += ")"
    elif unpriced:
        named = ", ".join(
            f"{model} ({count} call(s))" for model, count in sorted(unpriced.items())
        )
        cost_txt = f"not priced: {named}"
    elif isinstance(reported, (int, float)):
        cost_txt = "not priced (no priceable call)"
    else:
        cost_txt = "not reported"

    # #3102 — a price is not a bill: name the models whose row no provider
    # bill ever confirmed, so the computed figure is not read as a billed one.
    if unverified:
        cost_txt += " — unverified against a bill: " + ", ".join(sorted(unverified))

    if isinstance(reported, (int, float)):
        cost_txt += f" — provider-reported: ${reported:.4f}"
        if reported == 0 and totals["calls"]:
            cost_txt += (
                " (reported 0 on every call — a BYOK route bills the key "
                "elsewhere, never this run's cost)"
            )
    return (
        f"LLM usage: {tokens_txt} across "
        f"{totals['calls']} call(s) in {totals['phases']} phase(s) — "
        f"cost: {cost_txt}"
    )


def render_usage_total(signatures: List[Dict[str, Any]]) -> str:
    """#2849 — batch-total tokens from the signatures, naming the documents
    whose signature predates the accounting point instead of dropping them."""
    prompt = completion = calls = 0
    without_usage = 0
    unverified: Dict[str, int] = {}
    for sig in signatures:
        usage = sig.get("llm_usage")
        if not isinstance(usage, dict) or not _usage_totals(usage)["calls"]:
            without_usage += 1
            continue
        totals = _usage_totals(usage)
        prompt += totals["prompt_tokens"]
        completion += totals["completion_tokens"]
        calls += totals["calls"]
        # #3102 — the batch total also names the models it priced from a row
        # no bill confirmed; a reader must not take the total for a billed one.
        for model, count in (usage.get("unverified_price_calls") or {}).items():
            unverified[model] = unverified.get(model, 0) + int(count)
    tail = (
        f" ({without_usage} signature(s) without usage — pre-#2849)"
        if without_usage
        else ""
    )
    if unverified:
        tail += " — unverified against a bill: " + ", ".join(sorted(unverified))
    return (
        f"Batch LLM usage: {prompt} prompt + {completion} completion tokens "
        f"across {calls} call(s){tail}"
    )


def render_surplus_aggregate(signatures: List[Dict[str, Any]]) -> str:
    """#2298 — the corpus-scale zero-shot surplus aggregate, on stdout.

    Non-vacuity is the contract: a batch whose documents carry no
    established surplus prints that measured absence explicitly — an empty
    line here would be indistinguishable from an unwired instrument.
    """

    def _proj(sig: Dict[str, Any]) -> Dict[str, Any]:
        p = sig.get("zero_shot_surplus")
        return p if isinstance(p, dict) else {}

    measured = [
        s for s in signatures if _proj(s) and "unavailable_reason" not in _proj(s)
    ]
    unavailable = len(signatures) - len(measured)
    carrying = [s for s in measured if _proj(s).get("carries_non_procedural_surplus")]
    by_nature: Dict[str, int] = {}
    for s in measured:
        for nature, count in (_proj(s).get("established_by_nature") or {}).items():
            by_nature[nature] = by_nature.get(nature, 0) + count
    parts = [
        "Zero-shot surplus aggregate: {}/{} documents carry non-procedural "
        "surplus".format(len(carrying), len(measured))
    ]
    if by_nature:
        ventilation = ", ".join(
            "{}={}".format(n, c) for n, c in sorted(by_nature.items())
        )
        parts.append("by nature: {}".format(ventilation))
    else:
        parts.append("by nature: none — measured absence, not an unwired instrument")
    if unavailable:
        parts.append(
            "{} document(s) unavailable (partial run, projection not derived)".format(
                unavailable
            )
        )
    return "; ".join(parts)


def render_non_argumentative_restitution(
    opaque_id_str: str, outcome: Dict[str, Any]
) -> str:
    """Short reader-facing report for the valid no-analysis case (#1909).

    States what kind of material was found and why no argumentative analysis
    follows — a named terminal success, never confusable with a failure.
    """
    phase = outcome.get("phase", "extraction")
    return (
        f"Document {opaque_id_str}: classified non-argumentative at {phase} — "
        "the extraction found factual material with no identified arguments; "
        "argument-dependent phases were skipped as a valid terminal "
        "classification (#1909). Analysis intentionally partial: not a failure."
    )


def _with_document_classification(
    signature: Dict[str, Any], analysis_outcome: Dict[str, Any]
) -> Dict[str, Any]:
    """Surface the tri-state on the signature (#1909 slice 2, scope 4).

    Mirrors the pipeline: the key is written only for the non-argumentative
    classification; argumentative documents leave it absent.
    """
    if analysis_outcome.get("status") == "non_argumentative":
        signature["document_classification"] = "non_argumentative"
    return signature


async def _run_single(
    text: str,
    source_name: str,
    opaque_id_str: str,
    workflow: str,
    metadata: Dict[str, str],
    state_dumps_dir: Path,
    signatures_dir: Path,
    skip_existing: bool,
    timeout: int = 900,
    checkpoint_mgr: Optional[Any] = None,
    pipeline_fn: Optional[Any] = None,
    sanitize_fn: Optional[Callable[[Dict[str, Any]], Dict[str, Any]]] = None,
    provenance: Optional[Dict[str, Any]] = None,
    readings_dir: Optional[Path] = None,
) -> Optional[Dict[str, Any]]:
    """Process one document and write outputs.  Returns signature dict or None."""

    sig_path = signatures_dir / f"signature_{opaque_id_str}.json"
    if skip_existing and sig_path.exists():
        logger.info("[%s] skip (signature exists; reusing its outcome)", opaque_id_str)
        try:
            existing = json.loads(sig_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            return {
                "opaque_id": opaque_id_str,
                "outcome": {
                    "status": "partial_error",
                    "reason": f"unreadable existing signature: {type(exc).__name__}",
                },
            }
        if isinstance(existing, dict):
            if isinstance(existing.get("outcome"), dict):
                return existing
            if existing.get("partial") is True:
                existing["outcome"] = {
                    "status": "partial_error",
                    "reason": "legacy partial signature without outcome",
                }
                return existing
            legacy_fields = {"opaque_id", "workflow", "state"}
            if legacy_fields.issubset(existing):
                existing["outcome"] = {
                    "status": "skipped_existing",
                    "reason": "legacy successful signature without outcome",
                }
                return existing
            return {
                "opaque_id": opaque_id_str,
                "outcome": {
                    "status": "partial_error",
                    "reason": "existing signature has no recognizable outcome",
                },
            }
        return {
            "opaque_id": opaque_id_str,
            "outcome": {
                "status": "partial_error",
                "reason": "existing signature is not a JSON object",
            },
        }

    if sanitize_fn is None:
        from argumentation_analysis.evaluation.sanitize_state import sanitize_state

        sanitize_fn = sanitize_state

    # --- Resume logic -------------------------------------------------------
    resume_from: Optional[Set[str]] = None
    # #3548 R1205 — the analysed document's opaque id travels by CONTEXT, the
    # one path that reaches the semantic-index phase. Never source_metadata:
    # Act I renders every key of that block, and the recorded states carry no
    # source_name there (0 of 407, measured).
    resume_context: Dict[str, Any] = {
        "analysed_document_id": opaque_id_str,
    }
    # #4203 (item 329) — the card is read when the arm is on (the default), and
    # the reading is kept beside the state. The arm is read here, once: the
    # pipeline reads the same setting. #4257 — the pipeline is not asked for
    # the reading: it is taken below, after the document's limit, so that a
    # slow reading cannot cost a finished analysis its outcome.
    from argumentation_analysis.reporting.restitution.reference_reading import (
        argument_map_from_env,
    )

    wants_card = argument_map_from_env() == "on"
    checkpoint_snapshot: Optional[Dict[str, Any]] = None

    if checkpoint_mgr is not None:
        ckpt = checkpoint_mgr.load(opaque_id_str)
        if ckpt is not None:
            completed = set(ckpt.get("completed_phases", []))
            if completed:
                from argumentation_analysis.orchestration.checkpoint import (
                    deserialize_phase_outputs,
                )
                from argumentation_analysis.orchestration.workflow_dsl import (
                    PhaseResult,
                    PhaseStatus,
                )

                phase_outputs = deserialize_phase_outputs(ckpt.get("phase_outputs", {}))
                resume_from = completed
                checkpoint_snapshot = ckpt.get("state_snapshot")

                for pname in completed:
                    output = phase_outputs.get(pname)
                    if output is not None:
                        resume_context[f"phase_{pname}_output"] = output
                        resume_context[f"phase_{pname}_result"] = PhaseResult(
                            phase_name=pname,
                            status=PhaseStatus.COMPLETED,
                            capability="unknown",
                            output=output,
                        )
                logger.info(
                    "[%s] resuming from checkpoint (%d phases)",
                    opaque_id_str,
                    len(completed),
                )

    # --- Build checkpoint callback ------------------------------------------
    level_counter = [0]

    def _checkpoint_callback(results: Dict[str, Any], ctx: Dict[str, Any]) -> None:
        """Called by WorkflowExecutor after each DAG level."""
        if checkpoint_mgr is None:
            return

        from argumentation_analysis.orchestration.checkpoint import (
            serialize_phase_result,
        )

        completed_phases = sorted(
            n for n, r in results.items() if r.status.value == "completed"
        )
        phase_outputs = {}
        for name in completed_phases:
            r = results[name]
            phase_outputs[name] = serialize_phase_result(
                name, r.status.value, r.output, r.duration_seconds, r.error
            )

        # Capture state snapshot if available
        snap = None
        ust = ctx.get("unified_state")
        if ust is not None and hasattr(ust, "get_state_snapshot"):
            try:
                snap = ust.get_state_snapshot(summarize=False)
            except Exception:
                pass

        checkpoint_mgr.save(
            doc_id=opaque_id_str,
            workflow=workflow,
            completed_phases=completed_phases,
            phase_outputs=phase_outputs,
            state_snapshot=snap,
        )
        level_counter[0] += 1

    # --- Execute pipeline ---------------------------------------------------
    # #2849 — one accounting window per document: the per-run token counter is
    # reset before the pipeline and read after, whatever the outcome (ok,
    # timeout, error). A partial run reports the tokens it did spend.
    from argumentation_analysis.services.llm_cache import (
        get_usage_stats,
        reset_usage_stats,
    )

    reset_usage_stats()
    t0 = time.perf_counter()
    partial = False
    partial_reason: Optional[str] = None
    analysis_outcome: Dict[str, Any] = {"status": "ok"}
    state_snapshot: Dict[str, Any] = {}
    # #2298 — the live state object the surplus projection re-reads (the
    # snapshot dict is not enough: the projection uses the same deterministic
    # reader as the Acte III render, on the object itself).
    unified_state_obj: Optional[Any] = None
    # #4203 (item 329) — the card the run read, kept beside the state.
    reading: Optional[Dict[str, Any]] = None

    try:
        if pipeline_fn is None:
            from argumentation_analysis.orchestration.unified_pipeline import (
                run_unified_analysis,
            )

            pipeline_fn = run_unified_analysis

        result = await asyncio.wait_for(
            pipeline_fn(
                text,
                workflow_name=workflow,
                context=resume_context,
                checkpoint_callback=(
                    _checkpoint_callback if checkpoint_mgr is not None else None
                ),
                resume_from=resume_from,
                source_metadata=metadata,
            ),
            timeout=timeout,
        )
        returned_outcome = result.get("analysis_outcome")
        if isinstance(returned_outcome, dict) and isinstance(
            returned_outcome.get("status"), str
        ):
            analysis_outcome = dict(returned_outcome)
        # Prefer full (non-summarized) state for pattern mining.
        state_snapshot = result.get("state_snapshot", {})
        # Prefer full (non-summarized) state for pattern mining.
        unified = result.get("unified_state")
        unified_state_obj = unified
        if unified is not None:
            try:
                full = unified.get_state_snapshot(summarize=False)
                if full:
                    state_snapshot = full
            except Exception:
                pass

        # Merge checkpoint snapshot with new snapshot if resuming
        if checkpoint_snapshot and isinstance(state_snapshot, dict):
            merged = _merge_snapshots(checkpoint_snapshot, state_snapshot)
            state_snapshot = merged
    except asyncio.TimeoutError:
        partial_reason = f"timeout after {timeout}s"
        logger.warning("[%s] %s, marking partial", opaque_id_str, partial_reason)
        partial = True
        analysis_outcome = {
            "status": "partial_timeout",
            "reason": partial_reason,
        }
    except Exception as exc:
        partial_reason = str(exc) or type(exc).__name__
        logger.error("[%s] error: %s", opaque_id_str, partial_reason)
        partial = True
        analysis_outcome = {
            "status": "partial_error",
            "reason": partial_reason,
        }

    # #4367 — a writer that gives up neither raises nor times out: it
    # records why and leaves the act empty. The run then came back "ok",
    # the runner kept the document as finished and a resume skipped it,
    # while the judge refused the same state. The rule is the judge's
    # (``scripts.dataset.act_health``, #3458 and #3817); the batch writes
    # what it finds, with the act and the recorded reason. Only a run that
    # says "ok" is read: a cut, a death, and a document with no acts by
    # design (``non_argumentative``) keep the outcome they earned. The
    # checkpoint is dropped below like any other finished run, so that the
    # resume draws the whole analysis again instead of skipping the phases
    # that wrote nothing.
    if analysis_outcome.get("status") == "ok":
        finding = act_health.empty_act_finding(state_snapshot)
        if finding is not None:
            analysis_outcome = {
                "status": act_health.EMPTY_ACT_STATUS,
                **finding,
            }
            logger.warning(
                "[%s] the analysis ended with an empty act (%s): %s",
                opaque_id_str,
                ", ".join(finding["empty_acts"]),
                finding["reason"],
            )

    # #4203 (item 329), repaired by #4257 — the card is read HERE, with the
    # analysis over and its outcome written in stone. It used to be read by
    # the pipeline, inside the document's limit above: a limit falling during
    # the reading recorded the whole document as cut, its acts complete. The
    # reading now has the document's limit for itself, and whatever it does —
    # fails, too slow, no state — changes nothing to the outcome above.
    card: Dict[str, Any] = {}
    if wants_card:
        if partial:
            card = {
                "status": "not_read",
                "cause": f"analysis {analysis_outcome.get('status', 'partial')}",
            }
        elif unified_state_obj is None:
            card = {"status": "not_read", "cause": "the run returned no state"}
        else:
            seconds = 0.0
            try:
                from argumentation_analysis.orchestration.unified_pipeline import (
                    read_argument_map,
                )

                read_from = time.perf_counter()
                outcome = await read_argument_map(unified_state_obj, limit=timeout)
                seconds = round(time.perf_counter() - read_from, 1)
            except Exception as exc:  # noqa: BLE001 — the outcome above stands
                outcome = {
                    "argument_map_status": "failed",
                    "argument_map_cause": type(exc).__name__,
                }
            reading = outcome.get("argument_map_reading")
            if isinstance(reading, dict):
                card = {
                    "status": outcome.get("argument_map_status", "completed"),
                    "windows_failed": outcome.get("argument_map_windows_failed", 0),
                    "seconds": seconds,
                }
                logger.info(
                    "[%s] argument map read in %.1fs (%d movements)",
                    opaque_id_str,
                    seconds,
                    len(reading.get("mouvements") or []),
                )
            else:
                reading = None
                card = {
                    "status": "failed",
                    "cause": outcome.get("argument_map_cause", "unknown"),
                    "seconds": seconds,
                }
                logger.warning(
                    "[%s] argument map failed: %s — no card",
                    opaque_id_str,
                    card["cause"],
                )

    wall_clock = round(time.perf_counter() - t0, 1)
    llm_usage = get_usage_stats()
    logger.info("[%s] %s", opaque_id_str, render_usage_line(llm_usage))

    # Write full state dump
    state_dumps_dir.mkdir(parents=True, exist_ok=True)
    # #2849 — the token accounting is part of the document's end state: a dump
    # without it cannot answer "what did analyzing this document cost?".
    state_snapshot["llm_usage"] = llm_usage
    # #4203 (item 329) — the snapshot was taken before the reading (#4257):
    # the reading rejoins it, so the dump carries the card the state carries.
    if reading is not None:
        state_snapshot["argument_map_reading"] = reading
    # #4214 — only when declined: an ordinary run's dump keeps its shape.
    if (provenance or {}).get("java_machine") == JAVA_DECLINED:
        state_snapshot["java_machine"] = JAVA_DECLINED
    dump_path = state_dumps_dir / f"state_full_{opaque_id_str}.json"
    dump_path.write_text(
        json.dumps(state_snapshot, ensure_ascii=False, indent=2, cls=_SafeEncoder),
        encoding="utf-8",
    )
    logger.info(
        "[%s] state dump written (%d bytes)", opaque_id_str, dump_path.stat().st_size
    )

    # #4203 (item 329) — the reading travels beside the state: the judged text
    # is built from the state alone, and the panel's replay finds the card
    # there, without a call.
    if (
        readings_dir is not None
        and isinstance(reading, dict)
        and reading.get("mouvements")
    ):
        readings_dir.mkdir(parents=True, exist_ok=True)
        reading_path = readings_dir / f"{opaque_id_str}.json"
        reading_path.write_text(
            json.dumps(reading, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        logger.info(
            "[%s] argument map reading written (%d movements)",
            opaque_id_str,
            len(reading.get("mouvements") or []),
        )

    # Build sanitized signature
    sanitized = sanitize_fn(state_snapshot)
    signature: Dict[str, Any] = {
        "opaque_id": opaque_id_str,
        "metadata": metadata,
        "workflow": workflow,
        "wall_clock_s": wall_clock,
        "outcome": analysis_outcome,
        "state": sanitized,
        # #2849 — per-run token accounting, persisted with the signature so the
        # cost of a document is knowable after the fact (not only in the log).
        "llm_usage": llm_usage,
    }
    # #2045 : provenance de run écrite au moment du dump — un dump sans
    # provenance n'est pas attributable à un run (le lot la fournit pour
    # grouper les dumps d'un même batch sous un même horodatage de départ).
    if provenance is None:
        provenance = provenance_block(
            params={"workflow": workflow, "timeout_s": timeout}
        )
    # #2282 : the batch provenance is probed BEFORE the loop, so its
    # jvm_started is necessarily False (nothing has booted yet). Re-probe
    # the environment at signature time — the doc's own end state — while
    # keeping the batch identity (run_started_utc, params, #2045).
    provenance = dict(provenance)
    provenance["environment"] = environment_manifest()
    signature["provenance"] = provenance
    # #2298 — persist the structured zero-shot surplus projection (natures +
    # opaque anchors, never prose). Re-derived from the live state object by
    # the same deterministic reader the Acte III render used, so signature
    # and prose cannot drift. Three-valued on partial runs (None state is
    # named, never conflated with a measured-empty surplus).
    signature["zero_shot_surplus"] = projection_from_state(unified_state_obj)
    # #4203 (item 329) — the card's fate travels with the signature (#4257):
    # read, cut by its own limit, failed — or not asked for at all (no key).
    if card:
        signature["argument_map"] = card
    if partial:
        signature["partial"] = True
    _with_document_classification(signature, analysis_outcome)

    signatures_dir.mkdir(parents=True, exist_ok=True)
    sig_path.write_text(
        json.dumps(signature, ensure_ascii=False, indent=2, cls=_SafeEncoder),
        encoding="utf-8",
    )
    logger.info("[%s] signature written (wall=%.1fs)", opaque_id_str, wall_clock)

    # Remove checkpoint on success
    if checkpoint_mgr is not None and not partial:
        checkpoint_mgr.remove(opaque_id_str)

    # #2080 — armed at the coroutine's tail: the window between this return
    # and the caller's next loop iteration is asyncio.run's teardown
    # (asyncgens, then the unbounded executor join) — where the exit-hang
    # lives. Arming any earlier would spend the threshold on analysis
    # wall-time (~770 s on a healthy document). The caller's finally
    # disarms the moment asyncio.run comes back.
    _arm_teardown_watchdog(opaque_id_str)

    return signature


def _merge_snapshots(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    """Merge two state snapshots.  *override* takes precedence."""
    merged = dict(base)
    for key, val in override.items():
        if key in merged and isinstance(merged[key], dict) and isinstance(val, dict):
            merged[key] = {**merged[key], **val}
        else:
            merged[key] = val
    return merged


# ---------------------------------------------------------------------------
# #2080 — asyncio.run() teardown watchdog
#
# A real campaign froze after a document was fully persisted: the coroutine
# had returned (signature written), but asyncio.run's shutdown never came
# back — shutdown_default_executor joins the default-executor workers with
# no timeout, and one worker was stuck in a native call (R1090 named one
# culprit, an unbounded JVM enumeration, bounded at its source since #3050;
# this instrument is how any OTHER culprit names itself on the next real
# occurrence). Pure observation: exit=False — nothing is killed, no timeout
# masks the hang; repeat=False — one dump carries the culprit's frame, not
# one dump per interval. 60 s sits under the 90 s kill-after-silence a
# per-document supervisor uses, so the dump lands before any external kill.
# ---------------------------------------------------------------------------

_TEARDOWN_WATCHDOG_S = 60.0


def _arm_teardown_watchdog(
    opaque_id: str,
    seconds: float = _TEARDOWN_WATCHDOG_S,
    file: Optional[Any] = None,
) -> None:
    """Arm the one-shot #2080 teardown dump (observation only, exit=False)."""
    faulthandler.dump_traceback_later(
        seconds, repeat=False, exit=False, file=file if file is not None else sys.stderr
    )
    logger.info(
        "[%s] teardown watchdog armed (%.0fs, pid=%d): silence followed by a "
        "faulthandler dump below means the asyncio.run teardown hung — native "
        "frames while it spins: py-spy dump --native --pid %d",
        opaque_id,
        seconds,
        os.getpid(),
        os.getpid(),
    )


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


def _java_starts() -> bool:
    """#4214: may the batch start? Logs the cause when it may not."""
    if os.environ.get("DISABLE_JAVA_LOGIC") == "1":
        reason = "DISABLE_JAVA_LOGIC=1 is set in the environment"
    else:
        preflight = check_java()
        if preflight.started:
            return True
        reason = preflight.reason
    logger.error(
        "the Java machine does not start, nothing is run: %s\n"
        "Check a clone alone with `python -m %s`; pass --without-java to run "
        "without Java on purpose.",
        reason,
        PREFLIGHT_MODULE,
    )
    return False


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Corpus batch runner")
    parser.add_argument(
        "--workflow",
        default="spectacular",
        help="Workflow name (default: spectacular)",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=None,
        help="Directory for sanitized signatures (gitignored)",
    )
    parser.add_argument(
        "--run-output-root",
        type=Path,
        default=None,
        help="Isolated root for this run's state dumps, signatures and checkpoints",
    )
    parser.add_argument(
        "--max-docs", type=int, default=0, help="Max docs to process (0 = all)"
    )
    parser.add_argument(
        "--max-chars",
        type=int,
        default=0,
        help="Skip extracts longer than N chars (0 = no limit)",
    )
    # #3375 — the v1 panel: the SAME documents go through the zero-shot arm,
    # which parses its selection with the same helper (#2841 rule 4).
    parser.add_argument(
        "--doc-ids",
        default=None,
        help="Comma/whitespace separated document ids — the panel, in order",
    )
    parser.add_argument(
        "--panel-file",
        default=None,
        help="File with one document id per line ('#' comments, blanks ignored)",
    )
    parser.add_argument(
        "--skip-existing",
        action="store_true",
        help="Skip docs with existing signatures",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=900,
        help="Per-doc timeout in seconds (default: 900). The argument map is "
        "read after it, with the same time for itself",
    )
    parser.add_argument(
        "--resume",
        action="store_true",
        help="Resume interrupted batch from per-document checkpoints",
    )
    parser.add_argument(
        "--without-java",
        action="store_true",
        help="Run on purpose without the Java machine: the formal phases are "
        "declined, and each document says so",
    )
    args = parser.parse_args(argv)

    if args.run_output_root is not None and args.output_dir is not None:
        parser.error("--run-output-root and --output-dir cannot be combined")
    output_root = args.run_output_root or DEFAULT_KB
    state_dumps_dir = output_root / "state_dumps"
    checkpoint_dir = output_root / "checkpoints"
    # #4203 (item 329) — the card's reading, beside the states it belongs to.
    readings_dir = output_root / "readings"
    if args.output_dir is None:
        args.output_dir = output_root / "signatures"

    # #4111 — one pipeline at a time per clone: the lock is taken before the
    # first write and held until the process dies, whatever root it writes to.
    if not hold_for_life(DEFAULT_KB):
        logger.error(
            "another pipeline holds %s: nothing written", lock_path(DEFAULT_KB)
        )
        return 1

    # Setup checkpoint manager
    checkpoint_mgr = None
    if args.resume:
        from argumentation_analysis.orchestration.checkpoint import CheckpointManager

        checkpoint_mgr = CheckpointManager(checkpoint_dir)
        incomplete = checkpoint_mgr.list_incomplete()
        if incomplete:
            logger.info(
                "Resume mode: %d incomplete checkpoints found: %s",
                len(incomplete),
                incomplete[:5],
            )
        else:
            logger.info("Resume mode: no incomplete checkpoints found")

    # Also enable checkpoints for new runs when --resume is active
    if checkpoint_mgr is None and args.resume:
        from argumentation_analysis.orchestration.checkpoint import CheckpointManager

        checkpoint_mgr = CheckpointManager(checkpoint_dir)

    # Load encrypted dataset
    from dotenv import load_dotenv

    load_dotenv(REPO_ROOT / ".env")
    passphrase = os.getenv("TEXT_CONFIG_PASSPHRASE")
    if not passphrase:
        logger.error("TEXT_CONFIG_PASSPHRASE not set in .env")
        return 1

    # #4214 — before the first document: a batch whose Java machine does not
    # start would record every formal phase as failed, and go on.
    if args.without_java:
        os.environ["DISABLE_JAVA_LOGIC"] = "1"
        logger.warning(
            "running without Java on purpose (--without-java): the formal "
            "phases are declined"
        )
    elif not _java_starts():
        return 2

    from argumentation_analysis.core.utils.crypto_utils import derive_encryption_key
    from argumentation_analysis.core.io_manager import load_extract_definitions

    key = derive_encryption_key(passphrase)
    if not key:
        logger.error("Failed to derive encryption key")
        return 1

    definitions = load_extract_definitions(
        config_file=ENCRYPTED_PATH,
        b64_derived_key=key.decode("utf-8"),
        raise_on_decrypt_error=True,
    )

    # Flatten to (source_name, full_text, metadata) tuples.
    # #1903: a source contributing zero documents must be named with its
    # cause -- an unlogged omission silently falsifies the denominator of
    # every corpus report.
    docs, omitted_sources, skipped_too_long = expand_corpus(
        definitions, args.max_chars, parse_doc_ids(args.doc_ids, args.panel_file)
    )

    documents_before_limit = len(docs)
    truncated_source_ids: List[str] = []
    if args.max_docs > 0:
        processed_source_ids = {
            doc["source_opaque_id"] for doc in docs[: args.max_docs]
        }
        all_source_ids = {doc["source_opaque_id"] for doc in docs}
        truncated_source_ids = sorted(all_source_ids - processed_source_ids)
        docs = docs[: args.max_docs]

    # #1903: the honest denominator, on stdout (the surface #1874 established
    # for run-visible facts) and before processing starts. #1919 preserves the
    # byte-identical unlimited line while naming both populations when a limit
    # excludes otherwise valid source documents.
    if args.max_docs > 0:
        print(
            "Coverage: {} sources -> {} documents before --max-docs; "
            "{} documents processed; {} sources without documents: [{}]; "
            "{} sources excluded by --max-docs: [{}]".format(
                len(definitions),
                documents_before_limit,
                len(docs),
                len(omitted_sources),
                ", ".join(o["opaque_id"] for o in omitted_sources),
                len(truncated_source_ids),
                ", ".join(truncated_source_ids),
            ),
            flush=True,
        )
    else:
        print(
            "Coverage: {} sources -> {} documents; {} sources without documents: "
            "[{}]".format(
                len(definitions),
                len(docs),
                len(omitted_sources),
                ", ".join(o["opaque_id"] for o in omitted_sources),
            ),
            flush=True,
        )

    logger.info(
        "Starting batch: %d docs, workflow=%s, skip_existing=%s, resume=%s",
        len(docs),
        args.workflow,
        args.skip_existing,
        args.resume,
    )

    # #2045 : provenance de lot partagée par tous les dumps de ce run — même
    # horodatage de départ + paramètres de lot regroupent les dumps d'une
    # même exécution sous une identité de run unique.
    batch_provenance = provenance_block(
        params={
            "workflow": args.workflow,
            "timeout_s": args.timeout,
            "skip_existing": args.skip_existing,
            "resume": args.resume,
            "max_docs": args.max_docs,
            "max_chars": args.max_chars,
            "state_dumps_dir": state_dumps_dir.name,
            "signatures_dir": args.output_dir.name,
        }
    )
    # #4214 — Java declined is not Java missing: each document says which.
    if args.without_java:
        batch_provenance["java_machine"] = JAVA_DECLINED

    # Process documents serially
    signatures: List[Dict[str, Any]] = []
    for i, doc in enumerate(docs, 1):
        logger.info("[%d/%d] Processing %s", i, len(docs), doc["opaque_id"])
        # #2080 — _run_single arms the teardown watchdog at its tail; this
        # finally is the disarm. It runs on the healthy return (teardown took
        # milliseconds — cancel before the one-shot can fire) and on a
        # raising teardown (a stale one-shot would fire during the NEXT
        # document's analysis and report a hang where there is none). When
        # the teardown HANGS, neither branch runs: the one-shot fires into
        # the log and names the stuck worker — exactly the datum #2080
        # wants, with nothing killed and nothing masked.
        try:
            sig = asyncio.run(
                _run_single(
                    text=doc["full_text"],
                    source_name=doc["source_name"],
                    opaque_id_str=doc["opaque_id"],
                    workflow=args.workflow,
                    metadata=doc["metadata"],
                    state_dumps_dir=state_dumps_dir,
                    signatures_dir=args.output_dir,
                    skip_existing=args.skip_existing,
                    timeout=args.timeout,
                    checkpoint_mgr=checkpoint_mgr,
                    provenance=batch_provenance,
                    readings_dir=readings_dir,
                )
            )
        finally:
            faulthandler.cancel_dump_traceback_later()
        if sig is not None:
            signatures.append(sig)
            outcome = sig.get("outcome")
            if (
                isinstance(outcome, dict)
                and outcome.get("status") == "non_argumentative"
            ):
                print(
                    render_non_argumentative_restitution(doc["opaque_id"], outcome),
                    flush=True,
                )
            # #4367 — said per document, on the run-visible surface: which
            # act is empty and what the writer recorded.
            elif (
                isinstance(outcome, dict)
                and outcome.get("status") == act_health.EMPTY_ACT_STATUS
            ):
                print(
                    render_empty_act_restitution(doc["opaque_id"], outcome),
                    flush=True,
                )

    outcome_counts: Dict[str, int] = {}
    for signature in signatures:
        outcome = signature.get("outcome")
        status = outcome.get("status") if isinstance(outcome, dict) else "unknown"
        outcome_counts[str(status)] = outcome_counts.get(str(status), 0) + 1

    logger.info(
        "Batch complete: %d/%d signatures produced; outcomes=%s",
        len(signatures),
        len(docs),
        outcome_counts,
    )
    summary = summarize_batch(outcome_counts, skipped_too_long, len(omitted_sources))
    # stdout is the run-visible surface (#1874/#1903): the five buckets and
    # the gate verdict in plain text, not a logger line. The environment
    # stamp (#2282) is probed HERE — after the run — so jvm_started says
    # whether the JVM actually started during it, and a dead axis is LOUD
    # in the summary, not only in a signature file.
    print(render_environment_stamp(environment_manifest()), flush=True)
    print(render_batch_summary(summary), flush=True)
    print(render_usage_total(signatures), flush=True)
    print(render_surplus_aggregate(signatures), flush=True)
    print(render_batch_verdict(summary), flush=True)
    return 1 if summary["failed"] else 0


def _run_with_environment_stamp_on_abort() -> int:
    """Emit the #2282 environment stamp even when the run dies early.

    The stamp at the end of ``main()`` is deliberately placed *after* the
    batch so ``jvm_started`` reports the JVM of the run that actually
    happened -- that position is load-bearing and is not moved here.

    But it made the instrument unreachable in the one case it was built
    for: a run that aborts is exactly when the environment is the prime
    suspect (#2276 -- 11 phases failed on a dead JVM), and an abort used
    to print nothing about the environment at all. Measured firsthand on
    ai-01, 18/09: a mini-campaign died at corpus expansion on an unset
    ``OPAQUE_ID_SALT`` and emitted zero environment information.

    So the abort path probes too, under its own banner -- never the same
    text as the end-of-run stamp, so an abort stamp can never be read as
    a completed run's. The original exception always propagates.
    """
    try:
        return main()
    except SystemExit:
        raise
    except BaseException:
        print(
            "==== RUN ABORTED (#2282) — environment probed AT THE ABORT, "
            "not after a completed run ====",
            flush=True,
        )
        try:
            print(render_environment_stamp(environment_manifest()), flush=True)
        except BaseException as stamp_exc:  # pragma: no cover - probe of a broken env
            # A guard that depends on what it probes must not replace the
            # real traceback with its own failure: say so, then re-raise
            # the original.
            print(
                f"environment stamp unavailable at abort: {stamp_exc!r}",
                flush=True,
            )
        raise


if __name__ == "__main__":
    sys.exit(_run_with_environment_stamp_on_abort())
