"""Reference map layout and budget, operating only on supplied state and readings."""

import bisect
import re
from itertools import islice
from typing import Any

Record = dict[str, Any]
Candidate = tuple[str, int, int]

from argumentation_analysis.core.fallacy_attribution import (
    MOVE_AUTHOR_AUDIENCE,
    MOVE_AUTHOR_CHARACTER,
    MOVE_AUTHOR_EDITORIAL,
    MOVE_AUTHOR_SPEAKER,
    confidence_of,
    detector_confidence_note,
    move_author_label_of,
    move_author_of,
    reason_of,
)

from .map_locations import _locate_full

ROLE = {
    "these_centrale": "thèse centrale",
    "pilier": "pilier de la thèse",
    "recit": "récit",
    "concession": "concession",
    "reponse_adversaire": "réponse à un adversaire",
    "accusation": "accusation",
    "exhortation": "exhortation",
}
ROLE_ORDER = [
    "these_centrale",
    "pilier",
    "exhortation",
    "accusation",
    "reponse_adversaire",
    "concession",
    "recit",
    "autre",
]

# #4275: the map may run to 1.5 times the length of the acts it precedes.
# Measured on the six long documents where the map of today printed none of
# the reasons the text gives (0 of 29 to 82): with the order of ``candidates``
# below and this limit, a reader finds 77 % (gpt-6-luna) and 71 % (local
# model) of what the document argues, against 66 % and 44 % today, and one
# reason in sixty read by hand is false (bar: 5 %). The unsaid premise stays
# in the state and is not printed.
MAP_LIMIT_FACTOR = 1.5


def map_budget(acts_length: int) -> int:
    """The length a map may take in front of ``acts_length`` characters of acts."""
    return int(MAP_LIMIT_FACTOR * acts_length)


def one_line(s: Any) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip()


def fr(x: Any) -> str:
    if isinstance(x, bool) or x is None:
        return "non renseignée"
    try:
        return f"{float(x):.2f}".rstrip("0").rstrip(".").replace(".", ",")
    except (TypeError, ValueError):
        return str(x)


def head_sentences(s: Any, cap: int = 320) -> str:
    text = one_line(s)
    if len(text) <= cap:
        return text
    cut = text[:cap]
    m = list(re.finditer(r"[.!?»\"](?=\s|$)", cut))
    if m and m[-1].end() > 120:
        return cut[: m[-1].end()] + " […]"
    return cut.rsplit(" ", 1)[0] + " […]"


#: A recorded reason is two sentences at most (#4271, point 2): 427 characters
#: at the longest on the 205 reasons of c30. The cap is a guard, not a cut.
REASON_CAP = 480


def norm_map(text: str) -> tuple[str, list[int]]:
    chars, idx = [], []
    for i, ch in enumerate(text.lower()):
        if ch.isalnum():
            chars.append(ch)
            idx.append(i)
    return "".join(chars), idx


def join(
    state: Record, sp: Record
) -> tuple[list[Record], dict[str, int], dict[str, int], Record]:
    doc = state["raw_text"]
    ndoc, nidx = norm_map(doc)

    def locate(quote: Any, take: int = 60) -> int | None:
        q = "".join(ch for ch in str(quote or "").lower() if ch.isalnum())
        if len(q) < 25:
            return None
        at = ndoc.find(q[:take])
        if at < 0:
            return None
        end = min(at + len(q), len(nidx) - 1)
        return (nidx[at] + nidx[end]) // 2

    mv = sp["mouvements"]
    # A quotation accepted on its first letters is printed only when all of it is
    # in the document. Recorded readings are checked like fresh ones; the check
    # only withdraws, so a window's refusal stands.
    for m in mv:
        # A location matched without punctuation does not certify a quotation.
        # Never trust a previously recorded rendering annotation.
        m["_heading_quote"] = verified_heading(doc, m.get("debut"), 8, m.get("start"))
        m["_group_heading_quote"] = verified_heading(
            doc, m.get("debut"), 6, m.get("start")
        )
        quote = m.get("citation")
        if m.get("quote_at") is not None and (
            not isinstance(quote, str) or _locate_full(doc, quote) is None
        ):
            m["quote_at"] = None
    clean: list[int | None] = []
    last = -1
    for m in mv:
        x = m.get("start")
        if x is None or x <= last:
            clean.append(None)
        else:
            clean.append(x)
            last = x
    bounds = [(i, x) for i, x in enumerate(clean) if x is not None]
    bx = [x for _, x in bounds]

    def movement_of(pos: int | None) -> int | None:
        if pos is None or not bounds:
            return None
        k = bisect.bisect_right(bx, pos) - 1
        return bounds[k][0] if k >= 0 else None

    prov = state.get("argument_provenance") or {}
    args = state.get("identified_arguments") or {}

    def mid(arg: Any) -> int | None:
        p = prov.get(arg)
        if not isinstance(p, dict) or p.get("offset") is None:
            return None
        span = str(p.get("source_quote") or "") or str(args.get(arg) or "")
        return int(p["offset"]) + len(span) // 2

    def passage_of(c: Record) -> str:
        """#4279 — the passage an objection answers: the document's own words
        for its target (``unit_passage``, #4271 point 3 — only words the
        document carries; a sentence written by the extractor is not a
        quotation of it), the record's own quotation in the last resort;
        empty when the state names none.

        #4284 — an objection that names no target answers a fallacy: its
        passage is the one that fallacy quotes. What such an objection records
        as the argument it answers is our own sentence about the passage, in
        our language: counted as the document's words, it would win the
        movement on the words we share with ourselves."""
        arg = c.get("target_arg_id")
        if isinstance(arg, str):
            passage = unit_passage(state, arg)
            if passage:
                return passage
        answered = fal.get(str(c.get("source_fallacy_id") or ""))
        if isinstance(answered, dict):
            quote = one_line(answered.get("problematic_quote"))
            return quote if quote and in_document(state, quote) else ""
        return one_line(c.get("original_argument"))

    def by_inner_quotes(text: Any) -> int | None:
        votes: dict[int, int] = {}
        for q in re.findall(r"[\"“«'‘]([^\"”»’']{12,300})[\"”»’']", str(text or "")):
            nq = "".join(ch for ch in q.lower() if ch.isalnum())
            if len(nq) < 10 or ndoc.count(nq) != 1:
                continue
            at = ndoc.find(nq)
            k = movement_of((nidx[at] + nidx[at + len(nq) - 1]) // 2)
            if k is not None:
                votes[k] = votes.get(k, 0) + 1
        if not votes:
            return None
        best = max(votes.values())
        return min(k for k, v in votes.items() if v == best)

    examined = set(
        ((state.get("analysis_coverage") or {}).get("fallacy_per_argument") or {}).get(
            "unit_ids"
        )
        or []
    )
    for m in mv:
        m.update(
            units=[],
            examined=0,
            fallacies=[],
            counters=[],
            counter_passages=[],
            quality=[],
            review=[],
            objection=None,
        )
    for a in prov:
        k = movement_of(mid(a))
        if k is not None:
            mv[k]["units"].append(a)
            mv[k]["examined"] += a in examined
    lost = dict(fallacy=0, counter=0, quality=0, review=0)
    unplaced: Record = dict(fallacy=[], counter=[])
    via = dict(
        fallacy_quote=0,
        fallacy_inner=0,
        counter_quote=0,
        counter_fallacy=0,
        both=0,
        disagree=0,
        disagree_far=0,
    )
    fal = state.get("identified_fallacies") or {}
    # #4284 — where each fallacy stands, for the objections that answer one.
    place_of: dict[str, int] = {}
    for fid, f in fal.items():
        ki = by_inner_quotes(f.get("justification"))
        ku = movement_of(mid(f.get("target_argument_id")))
        kh = movement_of(locate(f.get("problematic_quote")))
        via["fallacy_inner"] += ki is not None
        if ki is not None and ku is not None:
            via["both"] += 1
            via["disagree"] += ki != ku
            via["disagree_far"] += abs(ki - ku) > 1
        k = ki if ki is not None else (ku if ku is not None else kh)
        via["fallacy_quote"] += ki is None and ku is None and kh is not None
        if k is None:
            lost["fallacy"] += 1
            unplaced["fallacy"].append(f)
            continue
        place_of[str(fid)] = k
        mv[k]["fallacies"].append(dict(f, id=fid))
    # #4176 — an objection not aimed at the speaker is not printed, on the map
    # either. Local import (#3640): the package of the agents loads the model
    # stack, and this module is loaded when a map is asked for.
    from argumentation_analysis.agents.core.counter_argument.objection_aim import (
        printable_counters,
        set_aside_count,
    )

    counters = printable_counters(state.get("counter_arguments") or [])
    for c in counters:
        k = movement_of(locate(c.get("original_argument")))
        via["counter_quote"] += k is not None
        if k is None:
            k = movement_of(mid(c.get("target_arg_id")))
        if k is None:
            # #4284 — it names no target and says which fallacy it answers: it
            # stands where that fallacy stands. The map did not read the link
            # and told the reader of c30 that 64 objections had no place.
            k = place_of.get(str(c.get("source_fallacy_id") or ""))
            via["counter_fallacy"] += k is not None
        if k is None:
            lost["counter"] += 1
            unplaced["counter"].append(c)
            continue
        mv[k]["counters"].append(c)
        mv[k]["counter_passages"].append(passage_of(c))
    # #4279 — chosen once, here: which objection each movement prints.
    for m in mv:
        m["objection"] = printed_objection(m)
    for a, q in (state.get("argument_quality_scores") or {}).items():
        k = movement_of(mid(a))
        if k is None or not isinstance(q, dict):
            lost["quality"] += 1
            continue
        mv[k]["quality"].append((a, q.get("overall")))
    for it in (state.get("coverage_review") or {}).get("items") or []:
        off = it.get("offset")
        k = (
            movement_of(int(off) + len(str(it.get("quote") or "")) // 2)
            if off is not None
            else None
        )
        if k is None:
            lost["review"] += 1
            continue
        mv[k]["review"].append(it)
        named = {one_line(f.get("type")).casefold() for f in mv[k]["fallacies"]}
        for f in review_fallacies(it):
            if one_line(f["type"]).casefold() not in named:
                named.add(one_line(f["type"]).casefold())
                mv[k]["fallacies"].append(f)
    totals = dict(
        fallacy=len(fal),
        counter=len(counters),
        quality=len(state.get("argument_quality_scores") or {}),
        review=len((state.get("coverage_review") or {}).get("items") or []),
    )
    unplaced["via"] = via
    # #4176 — how many were prepared, when none of them is left to print.
    unplaced["all_set_aside"] = (
        0 if counters else set_aside_count(state.get("counter_arguments"))
    )
    return mv, lost, totals, unplaced


def review_fallacies(item: Record) -> list[Record]:
    """The fallacies the descent found on a passage of the coverage review.

    #4320 — they live in the review's own answer (``finding.fallacies``) and nowhere
    else in the state. The map read ``finding.message``, a field this lens does
    not write, and printed that the lens had found nothing (4 passages of 4
    with a finding on the ten recorded states of c29b). They are returned in
    the shape of the main record, so one line prints both.
    """
    finding = (item.get("routed") or {}).get("finding") or {}
    found = finding.get("fallacies")
    out: list[Record] = []
    for f in found if isinstance(found, list) else []:
        if not isinstance(f, dict) or not one_line(f.get("fallacy_type")):
            continue
        out.append(
            dict(
                type=f.get("fallacy_type"),
                family=f.get("family"),
                confidence=f.get("confidence"),
                justification=reason_of(f.get("explanation")),
                move_author=f.get("move_author") or "speaker",
                taxonomy_path=f.get("taxonomy_path"),
            )
        )
    return out


def contradicts_record(item: Record) -> bool:
    """Whether a logic lens found the passage contradicts what was recorded.

    #4320 — the one verdict of that lens a reader can use. "Consistent" is not
    printed: a passage set beside the few formulas of the analysis almost
    never contradicts them (21 answers of 21 on c29b), so the word tells the
    reader nothing about the document.
    """
    finding = (item.get("routed") or {}).get("finding") or {}
    return finding.get("verdict") == "contradicts_run_kb"


def posed(f: Record) -> bool:
    c = confidence_of(f)
    return c is not None and c >= 0.50


def conf_key(f: Record) -> float:
    try:
        return -float(f.get("confidence") or 0)
    except (TypeError, ValueError):
        return 0.0


def first_words(s: Any, n: int = 8) -> str:
    return " ".join(one_line(s).split(" ")[:n])


def verified_heading(document: str, beginning: Any, n: int, start: Any = None) -> str:
    """Quote document words at an aligned location, or a uniquely verified snippet."""
    snippet = first_words(beginning, n)
    if not snippet:
        return ""
    normalized, _ = norm_map(snippet)
    if (
        isinstance(start, int)
        and not isinstance(start, bool)
        and 0 <= start < len(document)
    ):
        words = list(
            islice(re.finditer(r"\S+", document[start:]), len(snippet.split()))
        )
        if words:
            actual = one_line(document[start : start + words[-1].end()])
            actual_normalized, _ = norm_map(actual)
            if len(normalized) >= 12 and actual_normalized == normalized:
                return actual
    pattern = r"\s+".join(re.escape(word) for word in snippet.split())
    matches = list(re.finditer(f"(?={pattern})", document))
    return snippet if len(matches) == 1 else ""


#: The part of the target an objection aims at is recorded as an English key
#: (``premise`` / ``inference`` / ``conclusion``, stamped lower-case by
#: ``_stamp_counter_targets``). #4271 point 3 — the reader reads French.
#: #4279 — the line names that aim and nothing else: no mark, no verdict.
ATTACKED_COMPONENT_FR = {
    "premise": "vise la prémisse",
    "inference": "vise l'inférence",
    "conclusion": "vise la conclusion",
}


def component_fr(value: Any) -> str:
    """What the map says of the part of the target an objection aims at.

    ``vise …`` in the report's language for a recorded key, the key itself
    when it is none of the three, and nothing when none is recorded: the
    line then carries no parenthesis.
    """
    key = one_line(value).lower()
    if not key:
        return ""
    return ATTACKED_COMPONENT_FR.get(key, key)


_WORD = re.compile(r"[^\W\d_]{3,}")


def _words(text: Any) -> set[str]:
    """The words of a text that can be shared: three letters or more."""
    return {w.lower() for w in _WORD.findall(str(text or ""))}


def _rests_rank(c: Record) -> int:
    """#4288 — what an objection says it rests on; the lower, the better.

    0: it says it rests on the passage (``outside_fact`` empty). 1: it was not
    asked, or did not say (no key) — neither is presumed of it. 2: it says it
    rests on a fact from outside the text.

    Local import (#3640): the package of the agents loads the model stack, and
    this module is loaded when a map is asked for.
    """
    from argumentation_analysis.agents.core.counter_argument.outside_fact import (
        declared_outside_fact,
    )

    fact = declared_outside_fact(c)
    if fact is None:
        return 1
    return 2 if fact else 0


def printed_objection(m: Record) -> int | None:
    """#4279 — the objection a movement prints, as its index among its
    objections; ``None`` when it prints none.

    Among the movement's objections whose passage is known: #4288 — first one
    that says it rests on the passage, then one that says nothing, then one
    that says it rests on a fact from outside the text; then the one sharing
    the most words with that passage, as in #4279; the first of equals. The
    evaluator's verdict is not read: an objection the map can situate is
    printed whether or not it was held admissible.
    """
    passages = m.get("counter_passages") or []
    best: int | None = None
    rank = 0
    most = 0
    for j, c in enumerate(m["counters"]):
        passage = _words(passages[j] if j < len(passages) else None)
        if not passage:
            continue
        shared = len(_words(c.get("counter_content")) & passage)
        rests = _rests_rank(c)
        if best is None or (rests, -shared) < (rank, -most):
            best, rank, most = j, rests, shared
    return best


def objection_index(m: Record) -> int | None:
    """The objection a movement prints. ``join`` has chosen it; a movement
    built without ``join`` chooses it here."""
    if "objection" not in m:
        return printed_objection(m)
    chosen = m["objection"]
    return chosen if isinstance(chosen, int) else None


def in_document(state: Record, text: Any) -> bool:
    """Whether the document carries these words (#4271 point 3).

    The normalized words (letters and digits only, case folded) of the text
    must appear in the normalized document; the first sixty are enough.
    """
    doc = norm_map(str(state.get("raw_text") or ""))[0]
    words = norm_map(one_line(text))[0]
    if len(words) < 12 or not doc:
        return False
    return words[:60] in doc


def unit_passage(state: Record, arg_id: str) -> str:
    """The passage a unit rests on, as a reader can find it (#4271 point 3).

    The recorded source quotation first, then the extracted argument — but
    only when the document carries its words: an argument written by the
    extractor is not a quotation of the document. Empty when the state names
    none that the document carries: the map then names the passage by its rank.
    """
    prov = (state.get("argument_provenance") or {}).get(arg_id)
    if isinstance(prov, dict):
        quote = one_line(prov.get("source_quote"))
        if quote and in_document(state, quote):
            return quote
    argument = one_line((state.get("identified_arguments") or {}).get(arg_id))
    if argument and in_document(state, argument):
        return argument
    return ""


def _today_candidates(mv: list[Record], unplaced: int = 0) -> list[Candidate]:
    def role_rank(i: int) -> tuple[int, int]:
        r = str(mv[i].get("role") or "autre")
        return (ROLE_ORDER.index(r) if r in ROLE_ORDER else len(ROLE_ORDER), i)

    idx = sorted(range(len(mv)), key=role_rank)
    c = []
    narr = {"recit", "autre"}
    lb = [i for i in idx if str(mv[i].get("role") or "autre") not in narr]
    nar = [i for i in idx if i not in lb]
    for i in lb:
        if mv[i].get("fait"):
            c.append(("fait", i, 0))
        if mv[i]["fallacies"] and posed(sorted(mv[i]["fallacies"], key=conf_key)[0]):
            c.append(("fal", i, 0))
    c += [("repond", i, 0) for i in idx if mv[i].get("repond_a")]
    tops = [
        (conf_key(sorted(mv[i]["fallacies"], key=conf_key)[0]), i)
        for i in nar
        if mv[i]["fallacies"] and posed(sorted(mv[i]["fallacies"], key=conf_key)[0])
    ]
    c += [("fal", i, 0) for _, i in sorted(tops)]
    c += [("fait", i, 0) for i in nar if mv[i].get("fait")]
    c += [("types", i, 0) for i in idx if mv[i]["fallacies"]]
    c += [("these", i, 0) for i in idx if mv[i].get("these")]
    c += [("obj", i, 0) for i in idx if objection_index(mv[i]) is not None]
    # #4275 (merged as #4294) took the "nondit" candidate out: the unsaid
    # premise stays in the state and is no longer printed.
    more = [
        (conf_key(f), i, r)
        for i in range(len(mv))
        for r, f in enumerate(sorted(mv[i]["fallacies"], key=conf_key))
        if r >= 1 and posed(f)
    ]
    # #4284 — a finding without a place comes after the first fallacy of each
    # movement: told before them, five of them took the room of six answers and
    # four fallacies the reader can go and read on the play of c30.
    c += [(UNPLACED, 0, r) for r in range(unplaced)]
    c += [("fal", i, r) for _, i, r in sorted(more)]
    # #4320 — "read this closely" names a passage and no reason to doubt it: it
    # comes after the objections and the fallacies, which say what is wrong.
    c += [("rev", i, j) for i in idx for j in range(len(mv[i]["review"]))]
    c += [
        ("cite", i, 0)
        for i in idx
        if mv[i].get("citation") and mv[i].get("quote_at") is not None
    ]
    c += [("raisons", i, 0) for i in idx if mv[i].get("raisons")]
    # #4320 — a quality score has no scale the reader knows, and says nothing of what
    # the movement argues: it stays in the state and is counted at the end.
    return c


def candidates(mv: list[Record], unplaced: int = 0) -> list[Candidate]:
    """The order the map fills in (#4275): the text's own content first.

    The one sentence that says what each movement does; then what the arguing
    movements want admitted and give as reasons; then what they answer; then
    the first fallacy of each movement; then what the narrative movements want
    admitted; then everything else in today's order. The unsaid premise stays
    in the state and is not a candidate.

    The sentence comes first for the narrative movements too. It used to wait
    behind our own findings, and on a play the findings had spent the limit:
    17 movements of 45 were printed as a heading in the document's language
    and nothing under it.

    ``unplaced`` is how many findings without a place may be told (#4284).
    """
    c = _today_candidates(mv, unplaced)
    has = set(c)
    seen = list(dict.fromkeys(x[1] for x in c if x[0] != UNPLACED))

    def said(narrative: bool) -> list[Candidate]:
        return [
            x
            for i in seen
            if is_narr(mv[i]) == narrative
            for x in (("these", i, 0), ("raisons", i, 0))
            if x in has
        ]

    told = [("fait", i, 0) for i in seen if ("fait", i, 0) in has]
    first = (
        [x for x in told if not is_narr(mv[x[1]])]
        + [x for x in told if is_narr(mv[x[1]])]
        + said(narrative=False)
        + [x for x in c if x[0] == "repond"]
        + [x for x in c if x[0] == "fal" and x[2] == 0]
        + said(narrative=True)
        # #4320 — the sentence that carries the movement, in the document's words:
        # what lets a reader check the line above it. It came last, and the
        # long documents printed none (0 to 2 of 16 to 44 on c29b).
        + [x for x in c if x[0] == "cite" and not is_narr(mv[x[1]])]
    )
    kept = set(first)
    rest = [x for x in c if x not in kept]
    return first + rest


def is_narr(m: Record) -> bool:
    r = str(m.get("role") or "autre")
    return r in {"recit", "autre"} or r not in ROLE_ORDER


def group_entry(mv: list[Record], k: int, e: int) -> list[str]:
    run = mv[k : e + 1]
    kinds = {str(m.get("role") or "autre") for m in run}
    what = "de récit" if kinds == {"recit"} else "de récit ou de transition"
    first = mv[k].get("_group_heading_quote")
    last = mv[e].get("_group_heading_quote")
    quotes = f" « {first} […] » … « {last} […] »" if first and last else ""
    head = f"**{k + 1} à {e + 1}.{quotes}** — {len(run)} mouvements {what}"
    return [head, ""]


def whose_move(f: Record) -> str:
    """Who commits the fallacy, when it is not the speaker; empty otherwise.

    #4284 — the name the finding gives follows in brackets: on a play, "a
    character" without saying which one leaves the reader nothing to look for.
    """
    author = move_author_of(f)
    if author == MOVE_AUTHOR_SPEAKER:
        return ""
    if author == MOVE_AUTHOR_EDITORIAL:
        return "procédé d'une note ajoutée au texte"
    if author == MOVE_AUTHOR_AUDIENCE:
        return "procédé du public"
    said = (
        "procédé que le texte prête à un de ses personnages"
        if author == MOVE_AUTHOR_CHARACTER
        else "procédé que le texte prête à un tiers"
    )
    name = one_line(move_author_label_of(f))
    return f"{said} ({name})" if name else said


_TREE_CHILD_CONTEXT = re.compile(
    r"\b(?:(?:aucun(?:e|s)?(?:\s+des)?|les|ses|son|un)\s+|l['’])"
    r"(?:enfants?|children|child)\b",
    re.IGNORECASE,
)


def reader_fallacy_reason(value: Any) -> str:
    """Remove the recorder's trace and navigation commentary, not the finding."""
    text = reason_of(value)
    kept = []
    for sentence in re.split(r"(?<=[.!?])\s+", text):
        # A navigation preamble may be followed by the actual explanation.
        # Retain the explanation, rather than dropping the whole sentence.
        preamble = re.match(
            r"^aucun des enfants ne s['’]applique mieux\s*:\s*(.+)$",
            sentence,
            re.I,
        )
        if preamble:
            explanation = preamble.group(1)
            kept.append(explanation[0].upper() + explanation[1:])
            continue
        trailing_category = re.search(
            r",\s*non\s+d['’](?:une?\s+[^.!?]+?\s+ou\s+d['’])?"
            r"une autre sous.catégorie listée[.!?]?$",
            sentence,
            re.I,
        )
        if trailing_category:
            kept.append(
                sentence.removesuffix(trailing_category.group()).rstrip(" ,;") + "."
            )
            continue
        child_navigation = _TREE_CHILD_CONTEXT.search(sentence) and re.search(
            r"plus sp[ée]cifi|plus pr[ée]cis|sous.cas|niveau|taxonomie|"
            r"n[œo]ud|instanci",
            sentence,
            re.I,
        )
        if not child_navigation or not re.search(
            r"\b(?:ne\s+)?(?:décrit|décrivent|précise|s['’]applique(?:nt)?|"
            r"instanci\w*)\b",
            sentence,
            re.I,
        ):
            # Child references and taxonomy terms alone do not establish that
            # the sentence is navigation rather than part of the argument.
            kept.append(sentence)
            continue
        # When navigation is only a trailing subordinate clause, retain the
        # finding that precedes it rather than discarding the whole sentence.
        parts = re.split(
            r"[,;]\s*(?:sans que|alors que|et aucun|et non de|que ses)\b",
            sentence,
            maxsplit=1,
            flags=re.I,
        )
        if len(parts) == 2:
            prefix, suffix = parts
            if re.search(r"[,;:]", suffix) or re.match(
                r"\s*aucun(?:e|s)?\b.*\benfants?\b", prefix, re.I
            ):
                # A later clause may carry the actual argument. Do not silently
                # discard it just because the intervening words mention a tree.
                kept.append(sentence)
            elif prefix.strip():
                kept.append(prefix.rstrip(" ,;") + ".")
        elif re.search(r"[;:]", sentence):
            # The clause following the navigation may be the finding itself.
            kept.append(sentence)
    # The heuristic cannot establish that an entire recorded reason is merely
    # navigation. Keep it rather than reporting a recorded reason as missing.
    return " ".join(kept) or text


def fallacy_line(f: Record) -> str:
    """One fallacy, as the map prints it: its type, whose it is, its reason."""
    family, who = one_line(f.get("family")), whose_move(f)
    known = [
        f"famille {family}" if family else "",
        detector_confidence_note(confidence_of(f)),
        who,
    ]
    return (
        f"- Sophisme relevé — {one_line(f.get('type'))} "
        f"({' ; '.join(k for k in known if k)}) : "
        f"{head_sentences(reader_fallacy_reason(f.get('justification')), REASON_CAP)}"
    )


#: #4284 — how many findings without a place are named, the surest first.
UNPLACED_NAMED = 5
#: Their kind among the candidates; the rank is the finding's, not a movement's.
UNPLACED = "unplaced"


def unplaced_findings(
    fallacies: list[Record], counters: list[Record], detailed: set[int]
) -> list[str]:
    """What the analysis found and cannot situate in the text.

    #4284 — the reader used to be given a number ("23 sophismes ; 16
    objections") and nothing of what was found. The surest ones are named,
    always; those of ``detailed`` are told like every other fallacy of the map.
    """
    if not fallacies and not counters:
        return []
    named = sorted(fallacies, key=conf_key)[:UNPLACED_NAMED]
    out = ["**Ce que nous relevons sans savoir dire à quel endroit du texte.**", ""]
    out += [fallacy_line(f) for r, f in enumerate(named) if r in detailed]
    brief = [one_line(f.get("type")) for r, f in enumerate(named) if r not in detailed]
    rest = len(fallacies) - len(named)
    if rest:
        brief.append(f"{rest} {'autres sophismes' if rest > 1 else 'autre sophisme'}")
    if brief:
        lead = "Relevé aussi, sans détail" if detailed else "Relevé, sans détail"
        out.append(f"- {lead} : " + " ; ".join(brief) + ".")
    if counters:
        what, them = ("objections", "les") if len(counters) > 1 else ("objection", "la")
        out.append(
            f"- Nous ne reprenons pas {len(counters)} {what} de l'analyse, faute de "
            f"savoir à quel endroit du texte {them} rattacher."
        )
    return out + [""]


def _numbers(ranks: list[int]) -> str:
    return ", ".join(map(str, ranks))


def _all_set_aside_note(count: int) -> str:
    """#4176 — a report that prints no objection because none was aimed at the
    speech says so; silence would read as "nothing to object"."""
    lead = (
        "L'objection que nous avions préparée ne visait"
        if count == 1
        else f"Les {count} objections que nous avions préparées ne visaient"
    )
    return (
        f"{lead} pas le discours lui-même : aucune n'est donc reprise. Cela ne "
        "veut pas dire qu'il n'y a rien à objecter."
    )


def examined_note(
    mv: list[Record], chosen: set[Candidate], all_set_aside: int = 0
) -> list[str]:
    """What the map leaves out, said once, after the last movement.

    #4320 — it used to be said under each movement: on nine texts of c29b, 174 of
    the 353 lines of findings told the reader about our instruments (nothing
    examined, nothing found, no answer, not detailed) and not about the
    document.
    """
    unread = [i for i, m in enumerate(mv, 1) if not m["examined"]]
    clear = [i for i, m in enumerate(mv, 1) if m["examined"] and not m["fallacies"]]
    said = [f"Le texte compte {len(mv)} mouvements."]
    if unread:
        said.append(
            "Aucun passage n'a été examiné un par un pour les sophismes dans "
            + (
                f"les mouvements {_numbers(unread)}."
                if len(unread) > 1
                else f"le mouvement {unread[0]}."
            )
        )
    if clear:
        said.append(
            "Des passages ont été examinés sans que rien soit relevé dans "
            + (
                f"les mouvements {_numbers(clear)}."
                if len(clear) > 1
                else f"le mouvement {clear[0]}."
            )
        )
    if unread or clear:
        said.append("Cela ne vaut pas approbation de ces passages.")
    printed_fal = {(x[1], x[2]) for x in chosen if x[0] == "fal"}
    named = {x[1] for x in chosen if x[0] == "types"}
    nf = sum(
        1
        for i, m in enumerate(mv)
        for r in range(len(m["fallacies"]))
        if (i, r) not in printed_fal and i not in named
    )
    nc = sum(len(m["counters"]) for m in mv) - sum(1 for x in chosen if x[0] == "obj")
    nr = sum(len(m["review"]) for m in mv) - sum(1 for x in chosen if x[0] == "rev")
    nq = sum(len(m["quality"]) for m in mv)
    rest = [
        f"{n} {one if n == 1 else many}"
        for n, one, many in (
            (nf, "sophisme", "sophismes"),
            (nc, "objection", "objections"),
            (nr, "passage à lire de près", "passages à lire de près"),
            (nq, "note de qualité", "notes de qualité"),
        )
        if n
    ]
    if rest:
        said.append("Enregistrés et non repris ici : " + " ; ".join(rest) + ".")
    if all_set_aside:
        said.append(_all_set_aside_note(all_set_aside))
    return ["**Ce que cette carte ne dit pas.** " + " ".join(said), ""]


def render_map(
    sp: Record,
    mv: list[Record],
    chosen: set[Candidate],
    outcomes: Record,
    collapse: bool = False,
) -> str:
    n = len(mv)
    touched = {c[1] for c in chosen if c[0] != UNPLACED}
    grouped_until = -1
    out = ["### Le document, mouvement par mouvement", ""]
    out.append(
        "Cette partie suit l'ordre du texte : ce que dit chaque mouvement, les raisons qu'il donne, puis ce que "
        "l'analyse y relève. Les objections sont celles de l'analyse, pas des faits établis ; ce que la suite "
        "donne comme su « par ailleurs » ne vient pas du texte. Aucune source n'a été consultée pour les unes ni "
        "pour l'autre."
    )
    out.append("")
    if sp.get("these_d_ensemble"):
        out += [
            f"**Ce que le document veut faire admettre ou faire faire.** {one_line(sp['these_d_ensemble'])}",
            "",
        ]
    if sp.get("ouverture"):
        out += [f"**Comment il s'ouvre.** {one_line(sp['ouverture'])}", ""]
    if sp.get("cloture"):
        out += [f"**Comment il se ferme.** {one_line(sp['cloture'])}", ""]
    for k, m in enumerate(mv):
        if k <= grouped_until:
            continue
        if collapse and is_narr(m) and k not in touched:
            e = k
            while e + 1 < n and is_narr(mv[e + 1]) and (e + 1) not in touched:
                e += 1
            if e > k:
                out += group_entry(mv, k, e)
                grouped_until = e
                continue
        i = k + 1
        role = ROLE.get(str(m.get("role") or ""), "")
        quote = m.get("_heading_quote")
        head = f"**{i}. « {quote} […] »**" if quote else f"**{i}.**"
        tags = [t for t in [role] if t]
        s = m.get("sert")
        if isinstance(s, int) and 1 <= s <= n and s != i:
            tags.append(f"sert le mouvement {s}")
        if m.get("repond_a") and ("repond", k, 0) in chosen:
            tags.append(f"répond à : {one_line(m['repond_a'])}")
        if tags:
            head += " — " + " ; ".join(tags)
        out += [head, ""]
        body = [one_line(m.get("fait"))] if ("fait", k, 0) in chosen else []
        if ("these", k, 0) in chosen:
            body.append(f"Ce qu'il veut faire admettre : {one_line(m['these'])}")
        if ("raisons", k, 0) in chosen:
            rs = [one_line(r).rstrip(".") for r in m["raisons"] if one_line(r)]
            if rs:
                body.append("Raisons que le texte donne : " + " ; ".join(rs) + ".")
        if any(body):
            out += [" ".join(b for b in body if b), ""]
        if ("cite", k, 0) in chosen:
            out += [f"> « {one_line(m['citation'])} »", ""]
        lines = []
        fs = sorted(m["fallacies"], key=conf_key)
        rest_f = []
        for r, f in enumerate(fs):
            if ("fal", k, r) not in chosen:
                rest_f.append(f)
                continue
            lines.append(fallacy_line(f))
        cs = m["counters"]
        shown = 0
        j = objection_index(m)
        if ("obj", k, 0) in chosen and j is not None:
            c = cs[j]
            shown = 1
            # #4279 — the aim and the objection; the mark and the verdict
            # computed without the passage are no longer printed.
            # #4288 — the line says when the objection rests on a fact from
            # outside the text: nothing here verified it. Local import (#3640).
            from argumentation_analysis.agents.core.counter_argument.outside_fact import (
                outside_fact_note,
            )

            parts = [
                part
                for part in (
                    component_fr(c.get("attacked_component")),
                    outside_fact_note(c),
                )
                if part
            ]
            paren = f" ({' ; '.join(parts)})" if parts else ""
            lines.append(
                f"- Objection de l'analyse{paren} : {one_line(c.get('counter_content'))}"
            )
        for j, it in enumerate(m["review"]):
            if ("rev", k, j) not in chosen:
                continue
            quote = one_line(it.get("quote"))
            cited = ("cite", k, 0) in chosen and quote in one_line(m["citation"])
            why = one_line(it.get("reason"))
            if contradicts_record(it):
                why += (
                    " Traduit en logique, ce passage contredit ce que l'analyse a "
                    "enregistré du reste du texte."
                )
            said = [f"« {quote} »" if quote and not cited else "", why.strip()]
            if any(said):
                lines.append("- À lire de près : " + " — ".join(x for x in said if x))
        if rest_f and ("types", k, 0) in chosen:
            lines.append(
                "- Relevé aussi, sans détail : "
                + " ; ".join(
                    f"{one_line(f.get('type'))}, {detector_confidence_note(confidence_of(f))}"
                    for f in rest_f
                )
                + "."
            )
        if lines:
            out += lines + [""]
    out += examined_note(mv, chosen, outcomes.get("all_set_aside") or 0)
    out += unplaced_findings(
        outcomes["fallacy"],
        outcomes["counter"],
        {c[2] for c in chosen if c[0] == UNPLACED},
    )
    return "\n".join(out).rstrip() + "\n\n"


def greedy(
    sp: Record,
    mv: list[Record],
    outcomes: Record,
    budget: int,
    cands: list[Candidate],
    collapse: bool,
) -> tuple[set[Candidate], str, int]:
    chosen: set[Candidate] = set()
    part = render_map(sp, mv, chosen, outcomes, collapse)
    skeleton = len(part)
    for c in cands:
        trial = render_map(sp, mv, chosen | {c}, outcomes, collapse)
        if len(trial) <= budget:
            chosen.add(c)
            part = trial
    return chosen, part, skeleton


def fill_with_selection(
    sp: Record, mv: list[Record], outcomes: Record, budget: int
) -> tuple[str, int, dict[str, list[int]], set[Candidate]]:
    """Render the map and return the exact candidates whose details it prints."""
    cands = candidates(mv, min(len(outcomes["fallacy"]), UNPLACED_NAMED))
    chosen, part, skeleton = greedy(sp, mv, outcomes, budget, cands, False)
    lb_fait = [c for c in cands if c[0] == "fait" and not is_narr(mv[c[1]])]
    if any(c not in chosen for c in lb_fait):

        def last(c: Candidate) -> bool:
            return c[0] == UNPLACED or is_narr(mv[c[1]])

        cands = [c for c in cands if not last(c)] + [c for c in cands if last(c)]
        chosen, part, skeleton = greedy(sp, mv, outcomes, budget, cands, True)
    kinds: dict[str, list[int]] = {}
    for c in cands:
        t = kinds.setdefault(c[0], [0, 0])
        t[1] += 1
        t[0] += c in chosen
    return part, skeleton, kinds, chosen


def fill(
    sp: Record, mv: list[Record], outcomes: Record, budget: int
) -> tuple[str, int, dict[str, list[int]]]:
    """Render the map, preserving the established three-value interface."""
    part, skeleton, kinds, _ = fill_with_selection(sp, mv, outcomes, budget)
    return part, skeleton, kinds


def report_boundaries(report: str) -> tuple[int, int]:
    if not isinstance(report, str):
        raise ValueError("a frozen reference report is required")
    # The production renderer uses a level-two Act I heading; the reference
    # witness uses level three. Keep the report bytes and conclusion boundary.
    start = re.search(r"(?m)^#{2,3} Acte I(?=[ \t—\r\n]|$)", report)
    act3 = re.search(r"(?m)^#{2,3} Acte III(?=[ \t—\r\n]|$)", report)
    end = (
        re.search(r"(?m)^### Comment [^\r\n]*", report[act3.end() :])
        if act3 is not None
        else None
    )
    if start is None or act3 is None or end is None or act3.start() <= start.start():
        raise ValueError(
            "reference report must contain ordered Act I and conclusion markers"
        )
    return start.start(), act3.end() + end.start()


def render_card(state: Record, reading: Record, budget: int) -> str:
    """The card, ready to print before the acts of a judged text (#4203).

    The same producer the report uses (``join`` then ``fill``), on a copy of
    the reading: the reading kept in the state is the one the reader made, not
    one the rendering has annotated.
    """
    import copy

    copy_reading = copy.deepcopy(dict(reading))
    movements, _, _, unplaced = join(state, copy_reading)
    part, _, _ = fill(copy_reading, movements, unplaced, budget)
    return part


def render_forms(report: str, state: Record, reading: Record) -> dict[str, str]:
    """Apply the measured replacement and a map-before-acts variant to a frozen report.

    The report boundaries are those of the measured replacement arm; the map
    is allowed ``map_budget`` of the acts' length (#4275). The long form
    retains the original acts after the same map.
    """
    import copy

    a, b = report_boundaries(report)
    reading = copy.deepcopy(reading)
    movements, _, _, unplaced = join(state, reading)
    part, _, _ = fill(reading, movements, unplaced, map_budget(b - a))
    return {
        "short": (report[:a] + part + report[b:]).replace("\r\n", "\n"),
        "long": (report[:a] + part + report[a:]).replace("\r\n", "\n"),
    }
