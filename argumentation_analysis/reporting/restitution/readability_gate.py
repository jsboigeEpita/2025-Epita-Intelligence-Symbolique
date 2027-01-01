"""The readability gate — mechanical enforcement of the weaving rule (spec §4).

This is the load-bearing anti-énumération contract of the restitution report.
Spec §4 states:

    For EVERY citation of a formal or informal framework (Tweety, Dung/ASPIC,
    taxonomy descent, AIF/Walton, virtues), the report MUST provide a narrative
    anchor: the framework is the *proof of a story point*, never an isolated
    list entry.

    A framework reference is valid iff it is bound to (a) a located textual move
    and (b) the concrete verdict that framework produced. A framework block with
    neither anchor is an enumeration and MUST be rejected by the readability
    gate (R6) or rewritten.

This module turns that prose rule into a deterministic, CI-friendly check. It
detects the *enumeration smell* — the spec's canonical counter-example is::

    ❌ « Sophisme : ad verecundiam (score 0.8) » — a name and a number, detached
       from any story.

The detector flags a line as a **bare framework reference** when it cites a
framework (a solver, a scheme family, or a Latin/English fallacy name) *and*
carries an isolated score *and* has no narrative verb anchoring it to a beat.
The contrast case::

    ✅ « … le solveur Tweety confirme l'inconsistance de l'inférence. »

…cites Tweety but carries a verb (``confirme``) and no isolated score, so it is
*woven*, not bare.

Honesty contract (#1019): the gate *reports* what it finds. It never
manufactures a passing verdict, and a bare reference is reported at the level
its count warrants (WARN for a residual few, FAIL for a manifest enumeration).
The verdict is surfaced in the rendered report for transparency — the gate does
not grade on a curve to please.

Optional reader-check (issue #1140): a 0-shot "non-specialist reader" LLM probe
answering three comprehension questions. Off by default; when an LLM callable is
injected it augments the structural verdict. Not run in CI (no API key).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional

from .acts import RestitutionActs
from .fr_accord import accord

# --- catalogues ---------------------------------------------------------------

# Formal solvers / scheme frameworks cited as *proof notes* in the narrative.
_FRAMEWORK_SOLVERS = {
    "tweety",
    "tweetyproject",
    "dung",
    "aspic",
    "aspic+",
    "aif",
    "walton",
    "jtms",
    "atms",
    "dung/aspic",
}

# Latin / English fallacy names (the "nom (latin)" the differentiator demotes).
# Lowercased substrings — matched word-boundary-light because Latin names are
# multi-word ("ad hominem"). Kept to the high-frequency families; an exhaustive
# list lives in the taxonomy and is not duplicated here (anti-pendule).
_FALLACY_NAMES = (
    "ad hominem",
    "ad verecundiam",
    "ad populum",
    "ad baculum",
    "ad misericordiam",
    "ad ignorantiam",
    "ad passum",
    "ad antiquitatem",
    "tu quoque",
    "post hoc",
    "petitio",
    "non sequitur",
    "ex falso",
    "slippery slope",
    "straw man",
    "strawman",
    "red herring",
    "redherring",
    "false dichotomy",
    "faux dilemme",
    "circular",
    "bandwagon",
    "hasty generalization",
    "falsa bifurcation",
    "faux sillogisme",
    "sophisme",
    "paralogisme",  # generic — only flags when paired with a score
)

# Narrative verbs (French + a few English) anchoring a framework to a beat.
# Presence of one of these in the same line means the framework is *woven* into
# a sentence, not dropped as a bare list entry. Inflected common forms only.
# NB: deliberately excludes words that are common RHETORICAL SUBSTANTIVES too
# (``attaque``, ``forme``, ``présente``…) — a bare ref like "ASPIC+ : attaque
# (score 0.65)" cites a framework + score + the noun "attaque", and must still
# count as bare. Being strict here is the honest default (spec §4): better to
# flag a residual enumeration than to mask one behind an ambiguous token.
_NARRATIVE_VERBS = (
    "confirme",
    "invalide",
    "valide",
    "montre",
    "prouve",
    "démontre",
    "isole",
    "défait",
    "appuie",
    "soutient",
    "implique",
    "révèle",
    "suggère",
    "indique",
    "établit",
    "repose",
    "résulte",
    "découle",
    "signifie",
    "traduit",
    "reflète",
    "expose",
    "illustre",
    "incarne",
    "matérialise",
    "concrétise",
    "ancré",
    "ancrée",
    "ancrés",
    "ancrées",
    "cite",
    "citee",
    "confirmé",
    "invalidé",
    "prouvé",
    # auxiliaries / copulas — a sentence with "est/sont + [substantive]" is prose
    "n'est",
    "qu'un",
    "qu'une",
    "c'est",
    "il s'agit",
    "il s’agit",
    "permet",
    "explique",
    "justifie",
    "fonde",
    "garantit",
    "entraîne",
    "provient",
    "emprunte",
    "relève",
    "constitue",
)

# An isolated score: a float in [0, 1], alone in parens or after a colon/label.
# Catches "(0.8)", "(score 0.8)", "confiance: 0.8", ": 0.85". Rejects years /
# large numbers and version strings. Word-boundaried to avoid matching inside
# identifiers.
_SCORE_RE = re.compile(
    r"(?:\(?\s*(?:score|confiance|poids|severity|sévérité|confidence)\s*[:=]?\s*)?"
    r"0?\.\d{1,2}\b"
)
# but only count it when clearly a standalone metric — require a paren or a
# label prefix, to avoid flagging "0.5" inside a normal sentence by accident.
_STANDALONE_SCORE_RE = re.compile(
    r"\(\s*0?\.\d{1,2}\s*\)"  # (0.8)
    r"|\(?\s*(?:score|confiance|poids|confidence|sévérité)\s*[:=]?\s*0?\.\d{1,2}\b"  # score 0.8
)

# A numbered enumeration heading the dimensional dump uses — "Sophisme 1:",
# "Argument 2:", "Sophisme N". Repeated (> threshold) inside an act = the act
# degenerated into a dimension list.
_DUMP_HEADING_RE = re.compile(
    r"^\s*#{0,6}\s*(?:Sophisme|Argument|Dimension|Phase)\s+\d+\s*[:\-—]?",
    re.IGNORECASE | re.MULTILINE,
)


# --- verdict ------------------------------------------------------------------


@dataclass
class GateVerdict:
    """Honest verdict of the readability gate.

    ``band`` is one of ``PASS`` / ``WARN`` / ``FAIL``:

    * **PASS** — every act is present and non-trivial, no enumeration smell.
    * **WARN** — present and readable, but a small number of bare framework
      references remain (residual enumeration). Reported, not blocked.
    * **FAIL** — a structural problem: a missing act, a manifest enumeration
      (many bare refs or repeated dump headings), or (if injected) a failed
      reader-check. The report is not considered readable.

    ``reasons`` are specific and human-readable (which act, how many bare refs,
    which questions the reader failed) so the verdict is auditable, not a black
    box.
    """

    band: str
    reasons: List[str] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        """True for PASS/WARN (report is readable); False for FAIL."""
        return self.band in ("PASS", "WARN")

    def merge(self, other: "GateVerdict") -> "GateVerdict":
        """Combine two verdicts — the worse band wins, reasons accumulate."""
        order = {"PASS": 0, "WARN": 1, "FAIL": 2}
        worst = self if order[self.band] >= order[other.band] else other
        return GateVerdict(band=worst.band, reasons=[*self.reasons, *other.reasons])


# --- detector -----------------------------------------------------------------

# A line is flagged as a bare framework ref when it carries a framework term
# AND a standalone score AND none of the narrative verbs. Thresholds below
# decide WARN vs FAIL.
_BARE_WARN_THRESHOLD = 2  # 1–2 bare refs → WARN (residual)
_BARE_FAIL_THRESHOLD = 3  # ≥3 → FAIL (manifest enumeration)
_DUMP_FAIL_THRESHOLD = 2  # ≥2 repeated dump headings in one act → FAIL

# A raw taxonomy address leaking into reader prose (#2031): dotted-decimal
# codes like "6.1.3.1.2" — observed parenthesised "(6.1.3.1.2)", bracketed
# "[descente: 5.2.1.1]" and bare. ≥3 segments so decimals ("1.5 million"),
# years and 2-segment versions ("Tweety 1.31") stay legitimate; the letter
# guards (not a digit or dot on either side) keep it out of identifiers.
_TAXONOMY_CODE_RE = re.compile(r"(?<![0-9.])\d+(?:\.\d+){2,}(?![0-9.])")
_TAXCODE_WARN_THRESHOLD = 1  # any leak is worth a reason; 1–2 → WARN (residual)
_TAXCODE_FAIL_THRESHOLD = 3  # ≥3 → FAIL (same band as a manifest enumeration)

# #2980 — a raw internal id printed into a rendered act. The no-raw-id rule
# (FB-34) was enforced on the INPUT only (prompt discipline + ids kept out of
# the sequence block): a measured sample printed « l'argument arg_6 » and the
# gate said PASS — nothing checked the OUTPUT. The classes below are the
# opaque ids the state mints (``_generate_id`` prefixes: arg, fallacy, gov,
# dung, jtms, ca, extract, task, error, qlog, the ``*_bs`` belief-set shapes)
# plus the ``fl_N``/``fw_N`` fixture shapes. Two guards, each doing its own
# job (measured): the digit tail is what keeps ``abs_arg_dung`` out — its tail
# is a word, not a number, so the token is not an id; the ``\b`` pair is what
# keeps a *partial* id shape inside a longer word (``subarg_1``, ``arg_1x``,
# ``my_arg_2bis``) from being read as a printed standalone id. Greek letters
# have their own rule below (#3317) — they never match here.
_RAW_INTERNAL_ID_RE = re.compile(
    r"\b(?:task|arg|reading|warned|fallacy|fl|fw|qlog|extract|error|ca|jtms|dung|gov"
    r"|[a-z]+_bs)_\d+\b"
)
_RAW_ID_WARN_THRESHOLD = 1  # any printed id is worth a reason; 1–2 → WARN
_RAW_ID_FAIL_THRESHOLD = 3  # ≥3 → FAIL (jargon has taken over the prose)

# #3311 — a snake_case field name printed into an act. The Act I metadata
# block used to hand the writer the raw keys, and 18/90 stored renders
# printed them (« (era : unknown, year_bucket : unknown) ») while no rule
# read the acts for them (#3159: a rule the writer can break is not one).
# The source now labels the fields (#3311's repair); this rule reads the
# OUTPUT, so whatever teaching survives is named, never rewritten (#2980's
# shape). Anchors (the citation channel) and « … » quotations are stripped
# first — their keys are data — and raw internal ids are left to their own
# rule (#2980): one token never raises two reasons. The shape is the
# MEASURED class exactly — two letter segments (discourse_type,
# year_bucket, regime_type, source_metadata): a digit tail is the id
# shapes' own discriminator (arg_6, my_arg_2bis stay #2980's), and a third
# letter segment is the module/appendix vocabulary the #2980 controls
# already ruled PASS (abs_arg_dung; nl_to_logic, which the census itself
# sets apart from the metadata class).
_SNAKE_CASE_RE = re.compile(r"\b[a-z]+_[a-z]+\b")
_SNAKE_WARN_THRESHOLD = 1  # any printed key is worth a reason; 1–2 → WARN
_SNAKE_FAIL_THRESHOLD = 3  # ≥3 → FAIL (field names have taken the prose)

# #3317 — a Greek letter printed into the render. #3305 gave the WRITER a
# per-act letter table whose legend decodes it; the legend lives in the
# prompt only, so a letter that reaches the reader is a designation they
# cannot resolve — #3296's defect with a letter in place of the id. Measured
# on the first paid pass after #3305 (R1129a): 18 letter tokens in one act,
# against 0 before the table (R1127a/b/c). Letters are matched as a
# standalone token (no letter/digit touching either side, so prose words
# never match) and inside a « … » quotation they are DATA, not a
# designation — the citation channel is stripped first, same as below.
_GREEK_LABEL_RE = re.compile(r"(?<!\w)[αβγδεζηθικλμνξοπρστυφχψω]+(?!\w)")
_GREEK_WARN_THRESHOLD = 1  # any printed letter is worth a reason; 1–2 → WARN
_GREEK_FAIL_THRESHOLD = 3  # ≥3 → FAIL (the handle has taken over the prose)

#: Citation channels — their content is quoted data, never a printed
#: designation or a technical key (shared by #3311's rule and #3317's).
_QUOTED_SPAN_RE = re.compile(r"\[artifact:[^\]]*\]|«[^»]*»")


def _find_snake_case_keys(text: str) -> List[str]:
    """Snake_case field tokens printed into a rendered text, in order."""
    stripped = _QUOTED_SPAN_RE.sub(" ", text or "")
    for token in set(_RAW_INTERNAL_ID_RE.findall(stripped)):
        stripped = re.sub(rf"\b{re.escape(token)}\b", " ", stripped)
    return _SNAKE_CASE_RE.findall(stripped)


def _find_greek_labels(text: str) -> List[str]:
    """Standalone Greek-letter tokens printed into a rendered text, in order.

    A token inside a « … » quotation or an ``[artifact: …]`` anchor is
    quoted data — stripped before the scan, never counted.
    """
    return _GREEK_LABEL_RE.findall(_QUOTED_SPAN_RE.sub(" ", text or ""))


#: Sentence split for the letter-carrying sentences — the same idiom the
#: restitution checks carry (``virtue_attribution_check._SENTENCE``).
_LABEL_SENTENCE = re.compile(r"\s*[^.!?\n]+[.!?]*")


def greek_label_sentences(body: str) -> List[str]:
    """The sentences of ``body`` that print a Greek-letter designation (#3367).

    Same reading as the gate's own letter count (#3317): a letter inside a
    « … » quotation or an ``[artifact: …]`` anchor is quoted data and never
    counts. Returned as the flagged sentences, in order — the bounded retry
    (#3343/#3367) quotes them back to the writer, who is the only reader who
    ever held the legend (#3296). Empty when nothing prints a letter.
    """
    if not body:
        return []
    hits: List[str] = []
    for raw in _LABEL_SENTENCE.findall(body):
        if _find_greek_labels(raw):
            hits.append(raw.strip())
    return hits


def designation_letter_retry_motif(
    act_label: str,
    flagged_before: int,
    flagged_after: Optional[int] = None,
    failure: str = "",
) -> str:
    """The motive of the bounded letter retry (#3367) — the #3343 shape.

    Act, counts and which draft was kept, never a sentence (#3249): the
    flagged sentences stay on the trace log. ``failure`` names a retry that
    produced nothing (the ``weave`` contract, #1108/#2345) — the first draft
    is kept and the report says so.
    """
    plural = "s" if flagged_before > 1 else ""
    head = (
        f"{act_label} : relance bornée du rédacteur sur {flagged_before} "
        f"phrase{plural} imprimant une lettre de désignation (#3367)"
    )
    if failure:
        return (
            f"{head} — la relance n'a rien produit ({failure}) ; le premier "
            "brouillon est conservé."
        )
    if flagged_after is None:
        flagged_after = flagged_before
    kept = "la réécriture" if flagged_after < flagged_before else "le premier brouillon"
    return f"{head} — {flagged_after} après relance ; version conservée : {kept}."


def _find_internal_ids(body: str) -> List[str]:
    """Raw internal-id tokens present in a rendered text, in order."""
    return _RAW_INTERNAL_ID_RE.findall(body)


def _find_taxonomy_codes(markdown: str) -> List[str]:
    """Raw dotted taxonomy codes present in a rendered text, in order."""
    return _TAXONOMY_CODE_RE.findall(markdown)


def designation_leak_count(body: str) -> int:
    """How many raw ids and Greek-letter handles a draft prints (#3358).

    The #2980 and #3317 counts, summed — the two reasons a writer draft
    cannot hand the reader a designation they can resolve. Exposed for the
    bounded-retry draft comparison (#3343/#3358): a rewrite that fixes its
    own motive by printing ids or letters must never read as « better »,
    so its leak count joins the flag count the comparison already sums.
    Quoted spans (``« … »``, ``[artifact: …]``) are data, not leaks — the
    same exemption each rule applies at the gate.
    """
    return len(_find_internal_ids(body)) + len(_find_greek_labels(body))


def _line_has_framework(line: str) -> bool:
    low = line.lower()
    # solver / scheme family
    if any(k in low for k in _FRAMEWORK_SOLVERS):
        return True
    # fallacy name (word-bounded for the generic ones to limit false positives)
    for name in _FALLACY_NAMES:
        if name in low:
            return True
    return False


def _line_is_bare(line: str) -> bool:
    """A bare framework reference: framework cited + isolated score, no verb."""
    if not _line_has_framework(line):
        return False
    if not _STANDALONE_SCORE_RE.search(line):
        return False
    low = line.lower()
    if any(v in low for v in _NARRATIVE_VERBS):
        return False  # woven into a sentence — not bare
    return True


def _count_dump_headings(markdown: str) -> int:
    return len(_DUMP_HEADING_RE.findall(markdown))


# --- #1908: raw formal machinery on the reader surface -------------------------
#
# The defect changed clothes between passes without changing nature: July's
# ``[tags]`` became September's « guillemets », but both are solver output in
# reader prose. The families below cover BOTH forms — a detector keyed on the
# July shape alone is blind to the live one (the round's measured trap).
_MORPHOLOGY_S_RE = re.compile(
    r"\b\S+\(s\)"
)  # retenu(s), vérifiée(s)… — no trailing \b: « ) » is non-word, a word-boundary can never follow it
_BRACKETED_ID_LIST_RE = re.compile(r"\b(acceptés|rejetés)\s*\[")
_EXTENSION_ENUM_RE = re.compile(r"\bextension\s+\S+\s*:", re.IGNORECASE)
_ATTACK_EDGE_HINT_RE = re.compile(r"\battaques?\s+clés?\b", re.IGNORECASE)


def _count_machinery_dumps(body: str) -> int:
    """Count machinery signature hits in the reader body.

    Hits, not families: the default-mode trap is MULTIPLE identical solver
    chains in one prose (« 4 occurrences (PL/FOL/modal + dump) » on corpus B)
    — four families-less identical chains must still exceed the threshold.
    The ``(s)`` morphology and the ``→`` arrow each count their occurrences;
    a bracket list or extension enumeration counts per occurrence too, so
    the count scales with how much machinery met the reader.
    """
    hits = 0
    hits += len(_MORPHOLOGY_S_RE.findall(body))
    hits += len(_BRACKETED_ID_LIST_RE.findall(body))
    hits += len(_EXTENSION_ENUM_RE.findall(body))
    hits += len(_ATTACK_EDGE_HINT_RE.findall(body))
    hits += body.count("→")
    return hits


# --- #2037: one number per syntagme --------------------------------------------
#
# Measured (corpus_A/corpus_B, R931): « 149 arguments extraits » (Acte I
# inventory) next to « bâti à partir des neuf arguments extraits » (Acte II
# graph volume) — same syntagme, two populations, no bridge. Both numbers
# can be true; the defect is the shared name (the fix renames the graph's
# population to « retenus pour le graphe » and names the reduction). This
# detector enforces the invariant: the syntagme « N arguments extraits »
# carries AT MOST ONE distinct value per body. Number words count as their
# value — the measured defect spelled one of the two numbers out.
_EXTRACTED_COUNT_WORD = (
    r"(?:\d+|une?|deux|trois|quatre|cinq|six|sept|huit|neuf|dix|onze|douze|"
    r"treize|quatorze|quinze|seize|dix-sept|dix-huit|dix-neuf|vingt|trente|"
    r"quarante|cinquante|soixante|cent|mille)"
)
_EXTRACTED_ARGS_VALUE_RE = re.compile(
    rf"\b({_EXTRACTED_COUNT_WORD})\s+arguments?\s+extrait(?:e|s|es)?\b",
    re.IGNORECASE,
)
_NUMBER_WORDS = {
    "un": 1,
    "une": 1,
    "deux": 2,
    "trois": 3,
    "quatre": 4,
    "cinq": 5,
    "six": 6,
    "sept": 7,
    "huit": 8,
    "neuf": 9,
    "dix": 10,
    "onze": 11,
    "douze": 12,
    "treize": 13,
    "quatorze": 14,
    "quinze": 15,
    "seize": 16,
    "dix-sept": 17,
    "dix-huit": 18,
    "dix-neuf": 19,
    "vingt": 20,
    "trente": 30,
    "quarante": 40,
    "cinquante": 50,
    "soixante": 60,
    "cent": 100,
    "mille": 1000,
}


def _distinct_extracted_arg_values(body: str) -> "set[int]":
    """Distinct numeric values carried by « N arguments extraits »."""
    values: set[int] = set()
    for match in _EXTRACTED_ARGS_VALUE_RE.finditer(body):
        token = match.group(1).lower()
        values.add(_NUMBER_WORDS[token] if token in _NUMBER_WORDS else int(token))
    return values


class ReadabilityGate:
    """Deterministic structural check of a restitution report (spec §4).

    Construct with tuned thresholds (defaults follow the spec), then call
    :meth:`check_acts` (on the three acts) or :meth:`check_body` (on the
    assembled narrative body, i.e. the three acts concatenated, *excluding*
    the engineering appendix). The two are meant to be merged into one final
    verdict by the renderer.
    """

    def __init__(
        self,
        *,
        bare_warn_threshold: int = _BARE_WARN_THRESHOLD,
        bare_fail_threshold: int = _BARE_FAIL_THRESHOLD,
        dump_fail_threshold: int = _DUMP_FAIL_THRESHOLD,
        reader_check: Optional[Callable[[str], "ReaderCheckResult"]] = None,
    ):
        self.bare_warn_threshold = bare_warn_threshold
        self.bare_fail_threshold = bare_fail_threshold
        self.dump_fail_threshold = dump_fail_threshold
        self._reader_check = reader_check

    # -- structural checks ----------------------------------------------------

    def check_acts(self, acts: RestitutionActs) -> GateVerdict:
        """Check the three acts for presence, weaving, and non-dump."""
        reasons: List[str] = []
        worst_band = "PASS"

        total_bare = 0
        total_taxcodes = 0
        total_raw_ids = 0
        total_keys = 0
        total_letters = 0

        for n in (1, 2, 3):
            text = acts.as_dict()[n] or ""
            title = {1: "Acte I", 2: "Acte II", 3: "Acte III"}[n]

            # (1) presence — an act must exist and be non-trivial
            if acts.is_missing(n):
                reasons.append(
                    f"{title} absent — le rapport n'est pas complet "
                    f"(générateur non câblé ou acte vide)."
                )
                worst_band = _worsen(worst_band, "FAIL")
                continue

            # (1b) degraded provenance — the act was emitted but its generator
            # flagged it diminished; cite the stored motif, WARN not FAIL:
            # degraded is a documented, still-readable mode (#2059).
            motif = acts.degraded.get(acts.act_key(n), "")
            if motif:
                reasons.append(f"{title}: version dégradée — {motif}")
                worst_band = _worsen(worst_band, "WARN")

            # (2) weaving — bare framework references per act
            bare_lines = [ln.strip() for ln in text.splitlines() if _line_is_bare(ln)]
            total_bare += len(bare_lines)
            if bare_lines:
                preview = bare_lines[0][:90]
                reasons.append(
                    f"{title}: "
                    f"{accord(len(bare_lines), 'référence de cadre « nue »', 'références de cadre « nues »')} "
                    f"(framework + score isolé, sans ancrage narratif). "
                    f"Ex: « {preview} »."
                )

            # (2b) raw taxonomy addresses — internal dotted codes are never
            # reader prose, whatever wrapper the renderer or the LLM put
            # around them (#2031).
            act_codes = _find_taxonomy_codes(text)
            total_taxcodes += len(act_codes)
            if act_codes:
                reasons.append(
                    f"{title}: "
                    f"{accord(len(act_codes), 'code de taxonomie brut', 'codes de taxonomie bruts')} "
                    f"en prose (adresse interne pointée, illisible pour le "
                    f"lecteur — #2031). Ex: « {act_codes[0]} »."
                )

            # (2c) raw internal ids — an opaque state id printed into the
            # act is jargon the reader cannot resolve (#2980). The motif
            # names the token CLASS, never the referent's content.
            act_ids = _find_internal_ids(text)
            total_raw_ids += len(act_ids)
            if act_ids:
                reasons.append(
                    f"{title}: "
                    f"{accord(len(act_ids), 'identifiant interne brut', 'identifiants internes bruts')} "
                    f"de classe « {act_ids[0].rsplit('_', 1)[0]}_N » en prose "
                    f"(id opaque du state, illisible pour le lecteur — "
                    f"#2980). Ex: « {act_ids[0]} »."
                )

            # (2d) snake_case field names — the Act I metadata keys
            # (#3311): a printed field name is a key the reader cannot
            # resolve, whatever wrapped it.
            act_keys = _find_snake_case_keys(text)
            total_keys += len(act_keys)
            if act_keys:
                reasons.append(
                    f"{title}: "
                    f"{accord(len(act_keys), 'clé technique snake_case', 'clés techniques snake_case')} "
                    f"en prose (nom de champ du state, illisible pour le "
                    f"lecteur — #3311). Ex: « {act_keys[0]} »."
                )

            # (2e) Greek letter labels — the writer's per-act handle printed
            # into the render (#3317). The legend that decodes it lives in
            # the PROMPT only, so the reader meets a letter they cannot
            # resolve: #3296's defect with a letter in place of the id.
            act_letters = _find_greek_labels(text)
            total_letters += len(act_letters)
            if act_letters:
                reasons.append(
                    f"{title}: "
                    f"{accord(len(act_letters), 'lettre de désignation imprimée', 'lettres de désignation imprimées')} "
                    f"en prose (poignée de l'écrivain, jamais rendue au "
                    f"lecteur — #3317). Ex: « {act_letters[0]} »."
                )

            # (3) non-dump — repeated numbered dimension headings = enumeration
            dump_n = _count_dump_headings(text)
            if dump_n >= self.dump_fail_threshold:
                reasons.append(
                    f"{title}: {dump_n} titres de type « Sophisme N: / Argument N: » "
                    f"détectés — l'acte a dégénéré en énumération dimensionnelle."
                )
                worst_band = _worsen(worst_band, "FAIL")

        # aggregate bare refs across acts → WARN/FAIL by threshold
        if total_bare >= self.bare_fail_threshold:
            worst_band = _worsen(worst_band, "FAIL")
        elif total_bare >= self.bare_warn_threshold:
            worst_band = _worsen(worst_band, "WARN")

        # aggregate raw taxonomy codes across acts → WARN/FAIL by threshold
        if total_taxcodes >= _TAXCODE_FAIL_THRESHOLD:
            worst_band = _worsen(worst_band, "FAIL")
        elif total_taxcodes >= _TAXCODE_WARN_THRESHOLD:
            worst_band = _worsen(worst_band, "WARN")

        # aggregate raw internal ids across acts → WARN/FAIL (#2980)
        if total_raw_ids >= _RAW_ID_FAIL_THRESHOLD:
            worst_band = _worsen(worst_band, "FAIL")
        elif total_raw_ids >= _RAW_ID_WARN_THRESHOLD:
            worst_band = _worsen(worst_band, "WARN")

        # aggregate snake_case field names across acts → WARN/FAIL (#3311)
        if total_keys >= _SNAKE_FAIL_THRESHOLD:
            worst_band = _worsen(worst_band, "FAIL")
        elif total_keys >= _SNAKE_WARN_THRESHOLD:
            worst_band = _worsen(worst_band, "WARN")

        # aggregate printed letter labels across acts → WARN/FAIL (#3317)
        if total_letters >= _GREEK_FAIL_THRESHOLD:
            worst_band = _worsen(worst_band, "FAIL")
        elif total_letters >= _GREEK_WARN_THRESHOLD:
            worst_band = _worsen(worst_band, "WARN")

        return GateVerdict(band=worst_band, reasons=reasons)

    def check_body(self, body: str) -> GateVerdict:
        """Check the assembled narrative body (3 acts concatenated, no appendix).

        Runs the same bare-ref / dump detection on the joined text, plus the
        optional reader-check when one was injected.
        """
        reasons: List[str] = []
        worst_band = "PASS"

        bare_lines = [ln.strip() for ln in body.splitlines() if _line_is_bare(ln)]
        if len(bare_lines) >= self.bare_fail_threshold:
            worst_band = _worsen(worst_band, "FAIL")
            reasons.append(
                f"Corps: {len(bare_lines)} références de cadre nues (énumération "
                f"manifeste)."
            )
        elif len(bare_lines) >= self.bare_warn_threshold:
            worst_band = _worsen(worst_band, "WARN")
            reasons.append(
                f"Corps: {len(bare_lines)} références de cadre nues résiduelles."
            )

        if _count_dump_headings(body) >= self.dump_fail_threshold:
            worst_band = _worsen(worst_band, "FAIL")
            reasons.append("Corps: titres d'énumération dimensionnelle détectés.")

        body_codes = _find_taxonomy_codes(body)
        if len(body_codes) >= _TAXCODE_FAIL_THRESHOLD:
            worst_band = _worsen(worst_band, "FAIL")
            reasons.append(
                f"Corps: {len(body_codes)} codes de taxonomie bruts en prose "
                f"(adresses internes pointées — #2031)."
            )
        elif len(body_codes) >= _TAXCODE_WARN_THRESHOLD:
            worst_band = _worsen(worst_band, "WARN")
            reasons.append(
                f"Corps: "
                f"{accord(len(body_codes), 'code de taxonomie brut résiduel', 'codes de taxonomie bruts résiduels')}."
            )

        machinery = _count_machinery_dumps(body)
        if machinery >= 2:
            worst_band = _worsen(worst_band, "FAIL")
            reasons.append(
                f"Corps: {machinery} signatures de machinerie formelle brute "
                "(extension/IDs/arêtes ou chaîne solveur en prose — #1908 : "
                "la machinerie vit en annexe)."
            )
        elif machinery == 1:
            worst_band = _worsen(worst_band, "WARN")
            reasons.append(
                "Corps: 1 signature résiduelle de machinerie formelle brute."
            )

        # #2980 — raw internal ids printed into the rendered prose. This is
        # the check the acts' self-controls call (check_body), so a hit lands
        # in the act's ``degraded`` map and in ``restitution_acts_degraded``
        # via the existing plumbing — the run says it, nothing is rewritten.
        body_ids = _find_internal_ids(body)
        if len(body_ids) >= _RAW_ID_FAIL_THRESHOLD:
            worst_band = _worsen(worst_band, "FAIL")
            reasons.append(
                f"Corps: {len(body_ids)} identifiants internes bruts en prose "
                f"(ids opaques du state — #2980)."
            )
        elif len(body_ids) >= _RAW_ID_WARN_THRESHOLD:
            worst_band = _worsen(worst_band, "WARN")
            reasons.append(
                f"Corps: identifiant interne brut de classe "
                f"« {body_ids[0].rsplit('_', 1)[0]}_N » en prose "
                f"(id opaque du state, illisible pour le lecteur — #2980). "
                f"Ex: « {body_ids[0]} »."
            )

        # #3311 — snake_case field names printed into the rendered prose
        # (the Act I metadata keys). The self-controls call check_body, so a
        # hit lands in the act's ``degraded`` map through the existing
        # plumbing — the run says it, nothing is rewritten.
        body_keys = _find_snake_case_keys(body)
        if len(body_keys) >= _SNAKE_FAIL_THRESHOLD:
            worst_band = _worsen(worst_band, "FAIL")
            reasons.append(
                f"Corps: {len(body_keys)} clés techniques snake_case en prose "
                f"(noms de champs du state — #3311)."
            )
        elif len(body_keys) >= _SNAKE_WARN_THRESHOLD:
            worst_band = _worsen(worst_band, "WARN")
            reasons.append(
                f"Corps: clé technique snake_case en prose "
                f"(nom de champ du state, illisible pour le lecteur — #3311). "
                f"Ex: « {body_keys[0]} »."
            )

        # #3317 — the writer's per-act letter handle printed into the
        # assembled prose. Same rule, on the body: the self-controls call
        # check_body, so a hit lands in the act's ``degraded`` map through
        # the existing plumbing — the run says it, nothing is rewritten.
        body_letters = _find_greek_labels(body)
        if len(body_letters) >= _GREEK_FAIL_THRESHOLD:
            worst_band = _worsen(worst_band, "FAIL")
            reasons.append(
                f"Corps: {len(body_letters)} lettres de désignation imprimées "
                f"en prose (poignée de l'écrivain, jamais rendue au lecteur — "
                f"#3317)."
            )
        elif len(body_letters) >= _GREEK_WARN_THRESHOLD:
            worst_band = _worsen(worst_band, "WARN")
            reasons.append(
                f"Corps: lettre de désignation imprimée en prose "
                f"(poignée de l'écrivain, jamais rendue au lecteur — #3317). "
                f"Ex: « {body_letters[0]} »."
            )

        extracted_values = _distinct_extracted_arg_values(body)
        if len(extracted_values) >= 2:
            worst_band = _worsen(worst_band, "FAIL")
            reasons.append(
                f"Corps: {len(extracted_values)} valeurs distinctes "
                f"({', '.join(str(v) for v in sorted(extracted_values))}) "
                "sous le syntagme « arguments extraits » — deux populations "
                "sous un même nom sans pont nommé (#2037)."
            )

        if self._reader_check is not None:
            result = self._reader_check(body)
            if not result.passed:
                worst_band = _worsen(worst_band, "FAIL")
                reasons.append(
                    f"Reader-check (lecteur non-spécialiste) échoué sur "
                    f"{result.failed_questions}/{result.total_questions} "
                    f"{accord(result.failed_questions, 'question de compréhension', 'questions de compréhension')}."
                )
            else:
                reasons.append(
                    f"Reader-check passé ({result.total_questions}/{result.total_questions})."
                )

        return GateVerdict(band=worst_band, reasons=reasons)

    def check(self, acts: RestitutionActs) -> GateVerdict:
        """Full verdict: per-act structural check merged with the body check."""
        by_acts = self.check_acts(acts)
        # body excludes any act that is missing (honest — we don't gate on gaps
        # twice, the per-act check already FAILs those).
        body = "\n\n".join(
            (acts.as_dict()[n] or "") for n in (1, 2, 3) if not acts.is_missing(n)
        )
        by_body = self.check_body(body)
        return by_acts.merge(by_body)


# --- reader-check (optional, injected) ----------------------------------------


@dataclass
class ReaderCheckResult:
    """Outcome of an optional 0-shot reader comprehension probe (#1140).

    ``passed`` is True iff the reader answered all comprehension questions
    correctly enough. The gate treats a failed reader-check as a structural
    FAIL — an illegible report cannot pass readability, no matter how well
    woven its sentences are in isolation.
    """

    passed: bool
    total_questions: int
    failed_questions: int
    notes: str = ""


def _worsen(current: str, candidate: str) -> str:
    """Return the worse of two bands (PASS < WARN < FAIL)."""
    order = {"PASS": 0, "WARN": 1, "FAIL": 2}
    return candidate if order[candidate] > order[current] else current
