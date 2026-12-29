"""Reference map layout and budget, operating only on supplied state and readings."""

import bisect
import re
from typing import Any

Record = dict[str, Any]
Candidate = tuple[str, int, int]

from argumentation_analysis.core.fallacy_attribution import (
    confidence_of,
    detector_confidence_note,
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
        empty when the state names none."""
        arg = c.get("target_arg_id")
        if isinstance(arg, str):
            passage = unit_passage(state, arg)
            if passage:
                return passage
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
            quality_passage={},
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
        both=0,
        disagree=0,
        disagree_far=0,
    )
    fal = state.get("identified_fallacies") or {}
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
        mv[k]["fallacies"].append(dict(f, id=fid))
    # #4176 — an objection not aimed at the speaker is not printed, on the map
    # either. Local import (#3640): the package of the agents loads the model
    # stack, and this module is loaded when a map is asked for.
    from argumentation_analysis.agents.core.counter_argument.objection_aim import (
        printable_counters,
    )

    counters = printable_counters(state.get("counter_arguments") or [])
    for c in counters:
        k = movement_of(locate(c.get("original_argument")))
        via["counter_quote"] += k is not None
        if k is None:
            k = movement_of(mid(c.get("target_arg_id")))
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
        mv[k]["quality_passage"][a] = unit_passage(state, a)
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
    totals = dict(
        fallacy=len(fal),
        counter=len(counters),
        quality=len(state.get("argument_quality_scores") or {}),
        review=len((state.get("coverage_review") or {}).get("items") or []),
    )
    unplaced["via"] = via
    return mv, lost, totals, unplaced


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
    """The passage a scored unit rests on, as a reader can find it (#4271 point 3).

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


def unit_label(movement: Record, unit: str, passage: Any) -> str:
    """How the map names a scored passage — the passage or its rank, never arg_N.

    The passage's first eight words when it is longer than that (the ellipsis
    says the quotation is cut), the whole passage when it is shorter, its rank
    among the movement's passages when the state names none, a named absence
    otherwise.
    """
    opening = one_line(passage)
    if opening:
        words = opening.split(" ")
        if len(words) <= 8:
            return f"le passage « {opening} »"
        return f"le passage « {' '.join(words[:8])} […] »"
    units = movement.get("units") or []
    if len(units) > 1 and unit in units:
        return f"le passage {units.index(unit) + 1} de ce mouvement"
    return "un passage de ce mouvement"


def _today_candidates(mv: list[Record]) -> list[Candidate]:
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
    c += [("rev", i, j) for i in idx for j in range(len(mv[i]["review"]))]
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
    c += [("fal", i, r) for _, i, r in sorted(more)]
    c += [
        ("cite", i, 0)
        for i in idx
        if mv[i].get("citation") and mv[i].get("quote_at") is not None
    ]
    c += [("raisons", i, 0) for i in idx if mv[i].get("raisons")]
    c += [("qual", i, 0) for i in idx if mv[i]["quality"]]
    return c


def candidates(mv: list[Record]) -> list[Candidate]:
    """The order the map fills in (#4275): the text's own content first.

    What the arguing movements say, want admitted and give as reasons; then
    what they answer; then the first fallacy of each movement; then the same
    content for the narrative movements; then everything else in today's
    order. The unsaid premise stays in the state and is not a candidate.
    """
    c = _today_candidates(mv)
    has = set(c)
    seen = list(dict.fromkeys(x[1] for x in c))

    def said(narrative: bool) -> list[Candidate]:
        return [
            x
            for i in seen
            if is_narr(mv[i]) == narrative
            for x in (("fait", i, 0), ("these", i, 0), ("raisons", i, 0))
            if x in has
        ]

    first = (
        said(narrative=False)
        + [x for x in c if x[0] == "repond"]
        + [x for x in c if x[0] == "fal" and x[2] == 0]
        + said(narrative=True)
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
    head = (
        f"**{k + 1} à {e + 1}. « {first_words(mv[k].get('debut'), 6)} […] » … "
        f"« {first_words(mv[e].get('debut'), 6)} […] »** — {len(run)} mouvements {what}"
    )
    u = sum(len(m["units"]) for m in run)
    x = sum(int(m["examined"] or 0) for m in run)
    nf = sum(len(m["fallacies"]) for m in run)
    nc = sum(len(m["counters"]) for m in run)
    nr = sum(len(m["review"]) for m in run)
    nq = sum(len(m["quality"]) for m in run)
    if not u:
        line = "- Aucun passage extrait ici : mouvements non examinés."
    else:
        line = (
            f"- {u} passage{'s' if u > 1 else ''} extrait{'s' if u > 1 else ''}, "
            + (
                f"{x} examiné{'s' if x > 1 else ''} un par un pour les sophismes."
                if x
                else "aucun examiné un par un pour les sophismes."
            )
        )
    rest = []
    if nf:
        rest.append(f"{nf} sophisme{'s' if nf > 1 else ''}")
    if nc:
        rest.append(f"{nc} objection{'s' if nc > 1 else ''}")
    if nr:
        rest.append(f"{nr} passage{'s' if nr > 1 else ''} de la revue de couverture")
    # Said only where nothing else is recorded: beside other findings the count
    # costs a report under budget about as much as the note, and takes the room.
    if nq and not (nf or nc or nr):
        rest.append(f"{nq} évaluation{'s' if nq > 1 else ''} de qualité")
    if rest:
        line += " Non détaillés ici : " + " ; ".join(rest) + "."
    elif u and x:
        line += " Rien relevé."
    return [head, "", line, ""]


def render_map(
    sp: Record,
    mv: list[Record],
    chosen: set[Candidate],
    outcomes: Record,
    collapse: bool = False,
) -> str:
    n = len(mv)
    touched = {c[1] for c in chosen}
    grouped_until = -1
    with_units = sum(1 for m in mv if m["units"])
    with_exam = sum(1 for m in mv if m["examined"])
    bare = [
        i
        for i, m in enumerate(mv, 1)
        if not (m["fallacies"] or m["counters"] or m["review"] or m["quality"])
    ]
    out = ["### Le document, mouvement par mouvement", ""]
    out.append(
        "Cette partie suit l'ordre du texte. Une lecture du document entier en a tracé les mouvements ; le code a "
        "rangé sous chacun les constats enregistrés sur ses passages, recopiés tels quels, dans leur langue."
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
    cov = (
        f"**Ce qui a été examiné.** Le texte compte {n} mouvements. Les instruments ont extrait au moins un "
        f"passage dans {with_units} d'entre eux, et en ont examiné au moins un pour les sophismes dans {with_exam}."
    )
    if bare:
        cov += (
            f" {len(bare)} mouvement{'s' if len(bare) > 1 else ''} ne porte{'nt' if len(bare) > 1 else ''} "
            f"aucun constat (n° {', '.join(map(str, bare))}) : cela ne vaut pas approbation du passage."
        )
    out += [cov, ""]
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
        head = f"**{i}. « {first_words(m.get('debut'))} […] »**"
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
            who = (
                ""
                if str(f.get("move_author") or "speaker") == "speaker"
                else " ; procédé que le texte prête à un tiers"
            )
            lines.append(
                f"- Sophisme relevé — {one_line(f.get('type'))} (famille {one_line(f.get('family'))} ; "
                f"{detector_confidence_note(confidence_of(f))}{who}) : {head_sentences(f.get('justification'))}"
            )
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
            routed = it.get("routed") or {}
            finding = routed.get("finding") or {}
            if routed.get("status") == "answered" and finding.get("message"):
                res = f"Réponse de la lentille « {one_line(it.get('lens'))} » : {one_line(finding.get('message'))}"
                if finding.get("formula"):
                    res += f" — formule : `{one_line(finding['formula'])}`"
            elif routed.get("status"):
                res = f"La lentille « {one_line(it.get('lens'))} » n'a rendu aucun constat"
            else:
                res = f"Lentille désignée : « {one_line(it.get('lens'))} »"
            if ("rev", k, j) in chosen:
                lines.append(
                    f"- Passage retenu par la revue de couverture ({one_line(it.get('class'))}) : "
                    f"{one_line(it.get('reason'))} {res}."
                )
        rev_hidden = sum(
            1 for j in range(len(m["review"])) if ("rev", k, j) not in chosen
        )
        rest = []
        if rest_f:
            t = f"{len(rest_f)} sophisme{'s' if len(rest_f) > 1 else ''}"
            if ("types", k, 0) in chosen:
                t += (
                    " ("
                    + " ; ".join(
                        f"{one_line(f.get('type'))}, {detector_confidence_note(confidence_of(f))}"
                        for f in rest_f
                    )
                    + ")"
                )
            rest.append(t)
        other = len(cs) - shown
        if other:
            rest.append(f"{other} objection{'s' if other > 1 else ''}")
        if rev_hidden:
            rest.append(
                f"{rev_hidden} passage{'s' if rev_hidden > 1 else ''} de la revue de couverture"
            )
        only_quality = m["quality"] and not (
            m["fallacies"] or m["counters"] or m["review"]
        )
        if only_quality and ("qual", k, 0) not in chosen:
            nq = len(m["quality"])
            rest.append(f"{nq} évaluation{'s' if nq > 1 else ''} de qualité")
        if rest:
            lines.append("- Non détaillés ici : " + " ; ".join(rest) + ".")
        if ("qual", k, 0) in chosen:
            passages = m.get("quality_passage") or {}
            lines.append(
                "- Note de qualité d'ensemble : "
                + " ; ".join(
                    f"{fr(v)} pour {unit_label(m, a, passages.get(a))}"
                    for a, v in m["quality"]
                )
                + "."
            )
        if not (m["fallacies"] or m["counters"] or m["review"] or m["quality"]):
            if not m["units"]:
                lines.append("- Aucun passage extrait ici : mouvement non examiné.")
            elif not m["examined"]:
                u = len(m["units"])
                lines.append(
                    f"- {u} passage{'s' if u > 1 else ''} extrait{'s' if u > 1 else ''}, aucun examiné pour les sophismes."
                )
            else:
                e = m["examined"]
                lines.append(
                    f"- {e} passage{'s' if e > 1 else ''} examiné{'s' if e > 1 else ''} pour les sophismes : rien relevé."
                )
        out += lines + [""]
    uf, uc = outcomes["fallacy"], outcomes["counter"]
    if uf or uc:
        bits = []
        if uf:
            bits.append(f"{len(uf)} sophisme{'s' if len(uf) > 1 else ''}")
        if uc:
            bits.append(f"{len(uc)} objection{'s' if len(uc) > 1 else ''}")
        out += [
            "**Constats que le code n'a pas su situer dans le texte.** "
            + " ; ".join(bits)
            + ". Leur attribution à un mouvement n'a pas pu être établie : ils ne sont rangés sous aucun mouvement.",
            "",
        ]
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


def fill(
    sp: Record, mv: list[Record], outcomes: Record, budget: int
) -> tuple[str, int, dict[str, list[int]]]:
    cands = candidates(mv)
    chosen, part, skeleton = greedy(sp, mv, outcomes, budget, cands, False)
    lb_fait = [c for c in cands if c[0] == "fait" and not is_narr(mv[c[1]])]
    if any(c not in chosen for c in lb_fait):
        cands = [c for c in cands if not is_narr(mv[c[1]])] + [
            c for c in cands if is_narr(mv[c[1]])
        ]
        chosen, part, skeleton = greedy(sp, mv, outcomes, budget, cands, True)
    kinds: dict[str, list[int]] = {}
    for c in cands:
        t = kinds.setdefault(c[0], [0, 0])
        t[1] += 1
        t[0] += c in chosen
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
