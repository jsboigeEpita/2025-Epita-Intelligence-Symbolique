# -*- coding: utf-8 -*-
"""#1912 — the single native-Dung decoder shared by Acts II and III.

Every formalism lives under the same ``state.dung_frameworks`` container:
native Dung verification entries (``verification_{semantics}``, written by
``_write_dung_extensions_to_state``) sit next to ABA / ADF / SetAF /
weighted / social / EAF / DeLP sidecars, each carrying its own extension
shape (``aba_extensions``, ``setaf_extensions``, ``social_ranking``, …).

Both act plugins used to decode that container with a generic resolver that
treated **any** entry as native Dung: a sidecar shape the resolver did not
understand collapsed to ``accepted = ∅`` and every sidecar argument was
reported rejected by Dung — 221 false rejections measured on the real
corpus (#1894 forensic), contaminating 35/35 documents and invalidating the
whole Dung axis of the verdict.

The boundary this module draws (predicted by the #1648 inventory): the
defect is at the READER, not the producer —

- only ``verification_*`` entries are native Dung evidence; sidecars keep
  their formalism-specific readers and are skipped here, whatever their
  shape, without being removed from the state;
- a native extension shape the decoder does not recognize is
  **non-concluable**: it contributes no rejection and says so. It never
  collapses to ``accepted = ∅`` (which would reject every argument) and
  never fabricates a guessed set;
- a *decodable* empty extension (``{"all_members": []}``) remains a genuine
  verdict — the solver accepted nothing, so the arguments are really
  rejected. Honesty about shape is not hesitation about verdicts.

All IDs opaque (arg_N) — privacy HARD.
"""

from __future__ import annotations

from typing import Any, Dict, FrozenSet, List, NamedTuple, Optional, Set, Tuple


class NativeDungDecoding(NamedTuple):
    """Result of decoding a state's native Dung frameworks.

    ``rejected_by_arg`` maps opaque arg_id → semantics label for arguments
    **out** of the grounded labelling — attacked by an argument **in** it
    (#3153: absence from the accepted extension is not rejection).
    ``non_concluable`` lists the semantics labels of native frameworks whose
    **extension** could not be decoded (honest unknown — no verdict).
    ``graph_undecodable`` lists the semantics labels of native frameworks
    whose extension IS readable but whose **attack graph** is not (#4406:
    the two causes are different facts; a reader told « the extension is
    undecodable » because the graph is unreadable is told a falsehood).
    ``undecided_by_arg`` maps opaque arg_id → semantics label for arguments
    the graph does **not** settle (mutual attack, or attacked only by an
    undecided argument): a finding, never a rejection.
    ``credulously_accepted`` maps opaque arg_id → semantics label for the
    UNDECIDED arguments some native extension contains (read as "credulously
    accepted", #3153 request 2); only undecided members appear here, so the
    reader can qualify the stand-off without re-deriving it.
    """

    rejected_by_arg: Dict[str, str]
    non_concluable: List[str]
    undecided_by_arg: Dict[str, str]
    credulously_accepted: Dict[str, str]
    graph_undecodable: Tuple[str, ...] = ()


def is_native_dung_framework(fw: Any) -> bool:
    """True only for native Dung verification entries.

    The writer folds the semantics into ``name=f"verification_{semantics}"``
    (``state_writers._write_dung_extensions_to_state``). Sidecar writers use
    their own prefixes (``aba_``, ``setaf_``, ``weighted_``, ``social_af``,
    …) — an entry carrying one of those names is a different formalism
    sharing the container, never native Dung evidence.
    """
    if not isinstance(fw, dict):
        return False
    name = str(fw.get("name", "") or "")
    return name.startswith("verification_")


def native_semantics_label(fw: Dict[str, Any]) -> str:
    """Recover the semantics label of a native framework.

    Finding D (#1151/#1153): ``add_dung_framework`` stores no ``semantics``
    key — the writer folds it into ``name``. An explicit key wins when
    present; else parse it back from the name; only default to ``grounded``
    when neither carries a signal.
    """
    sem = fw.get("semantics")
    if not sem:
        name = str(fw.get("name", "") or "")
        if name.startswith("verification_"):
            sem = name[len("verification_") :]
    return str(sem or "grounded")


def decode_accepted_members(ext: Any) -> Optional[Set[str]]:
    """Decode a native framework's extension into its accepted members.

    Returns ``None`` when the shape is unknown or malformed — the honest
    non-concluable signal. Returns a possibly-empty set for any decodable
    shape: ``set()`` means the solver genuinely accepted nothing.

    Decodable shapes: the canonical ``{"all_members": [...]}`` dict; a
    non-empty dict whose every value is a list of strings or lists of
    strings (multi-extension semantics, read as the union); a list of
    strings or lists of strings. Anything else — empty dict, non-list
    values, non-string items — is unknown.
    """
    if isinstance(ext, dict):
        if "all_members" in ext:
            members = ext.get("all_members")
            if not isinstance(members, list):
                return None
            if not all(isinstance(m, str) for m in members):
                return None
            return set(members)
        if not ext:
            return None
        accepted: Set[str] = set()
        for val in ext.values():
            if not isinstance(val, list):
                return None
            for item in val:
                if isinstance(item, str):
                    accepted.add(item)
                elif isinstance(item, list):
                    for x in item:
                        if not isinstance(x, str):
                            return None
                        accepted.add(x)
                else:
                    return None
        return accepted
    if isinstance(ext, list):
        accepted = set()
        for item in ext:
            if isinstance(item, str):
                accepted.add(item)
            elif isinstance(item, list):
                for x in item:
                    if not isinstance(x, str):
                        return None
                    accepted.add(x)
            else:
                return None
        return accepted
    return None


def grounded_labelling(fw: Any) -> Optional[Dict[str, str]]:
    """Grounded labelling (``in`` / ``out`` / ``undec``) of a native graph.

    #3153: rejection is NOT the complement of acceptance. Under grounded
    semantics an argument outside the grounded extension is either **out**
    (attacked by an ``in`` argument — the graph does settle against it) or
    **undec** (a conflict the graph does not settle: a mutual attack, or an
    argument attacked only by undecided ones). Reading the complement as
    "rejected" turned a measured stand-off (doc_B: ``arg_1`` ↔ ``arg_6``)
    into four formal rejections and promoted its targets to Act III's P1.

    The node set is ``arguments`` plus the attack endpoints; the returned
    dict covers ``arguments`` only. ``None`` means the shape is undecodable
    (honest unknown — the caller reports non-concluable instead of guessing).
    """
    args = fw.get("arguments") if isinstance(fw, dict) else None
    attacks = fw.get("attacks") if isinstance(fw, dict) else None
    if args is None:
        args = []
    if not isinstance(args, list) or not all(isinstance(a, str) for a in args):
        return None
    # A frame with NO attack graph recorded cannot be labelled: the labelling
    # is a property of the graph, and « no attacks were recorded » is not
    # « nothing attacks anything ». Saying ``None`` keeps the honest unknown;
    # assuming an empty graph would report zero rejections with no reason
    # (#3153 — never silently drop a verdict).
    if not isinstance(attacks, list):
        return None
    edges: Set[Tuple[str, str]] = set()
    for atk in attacks:
        if (
            not isinstance(atk, (list, tuple))
            or len(atk) != 2
            or not all(isinstance(x, str) for x in atk)
        ):
            return None
        edges.add((atk[0], atk[1]))
    nodes: Set[str] = set(args)
    for attacker, target in edges:
        nodes.add(attacker)
        nodes.add(target)
    in_set: Set[str] = set()
    out_set: Set[str] = set()
    changed = True
    while changed:
        changed = False
        for node in nodes:
            if node in in_set or node in out_set:
                continue
            attackers = {a for a, t in edges if t == node}
            if attackers <= out_set:  # every attacker is already out
                in_set.add(node)
                changed = True
        for node in nodes:
            if node in in_set or node in out_set:
                continue
            attackers = {a for a, t in edges if t == node}
            if attackers & in_set:
                out_set.add(node)
                changed = True
    return {
        arg: ("in" if arg in in_set else "out" if arg in out_set else "undec")
        for arg in args
    }


def rejected_from_framework(
    fw: Dict[str, Any], accepted: Optional[Set[str]] = None
) -> Optional[Dict[str, str]]:
    """Rejections of ONE native framework: the arguments the ground settles
    AGAINST (#3153), labeled with ITS semantics.

    Single home of the rejection rule: ``decode_native_dung`` aggregates it
    per ``verification_*`` entry, and the Act II primary trace applies it to
    the primary framework alone — a trace announcing one semantics must never
    carry another framework's rejections (R868 rework: the aggregate measured
    ``semantics=preferred, accepted=[arg_1, arg_2], rejected={arg_2:
    grounded}`` with zero sidecars).

    Only an **out** argument is rejected (attacked by an ``in`` one). An
    argument absent from the accepted extension but *undecided* in the
    labelling is a stand-off, not a verdict — it is recorded by
    ``decode_native_dung`` under ``undecided_by_arg`` instead. Returns
    ``None`` when the extension shape (unless ``accepted`` is provided) or
    the attack graph is undecodable (non-concluable).
    """
    if not is_native_dung_framework(fw):
        return {}
    if accepted is None:
        accepted = decode_accepted_members(fw.get("extensions"))
        if accepted is None:
            return None
    labelling = grounded_labelling(fw)
    if labelling is None:
        return None
    label = native_semantics_label(fw)
    return {arg: label for arg, position in labelling.items() if position == "out"}


def sourced_rejection_attacks(state: Any) -> Dict[str, Tuple[str, str, str, str]]:
    """Return recorded in→out attacks with both passages quoted.

    This is a writer-facing subset, not a change to the graph verdict.  The
    entire graph is used, never its display sample; an unlocatable quote or
    an undecodable graph leaves the rejection in the annex only.
    """
    frameworks = getattr(state, "dung_frameworks", {}) or {}
    provenance = getattr(state, "argument_provenance", {}) or {}
    raw_text = getattr(state, "raw_text", "") or ""
    if not isinstance(frameworks, dict) or not isinstance(provenance, dict):
        return {}
    result: Dict[str, Tuple[str, str, str, str]] = {}
    for fw in frameworks.values():
        if not is_native_dung_framework(fw):
            continue
        if decode_accepted_members(fw.get("extensions")) is None:
            continue
        labels = grounded_labelling(fw)
        if labels is None:
            continue
        # Include endpoints omitted from the framework's argument list: the
        # labelling algorithm itself includes them when it settles a node.
        endpoints = sorted({x for edge in fw["attacks"] for x in edge})
        full_labels = grounded_labelling({**fw, "arguments": endpoints})
        if full_labels is None:
            continue
        for attacker, target in sorted(tuple(edge) for edge in fw["attacks"]):
            if labels.get(target) != "out" or full_labels.get(attacker) != "in":
                continue
            entry = provenance.get(attacker)
            quote = entry.get("source_quote") if isinstance(entry, dict) else None
            target_entry = provenance.get(target)
            target_quote = (
                target_entry.get("source_quote")
                if isinstance(target_entry, dict)
                else None
            )
            if (
                isinstance(quote, str)
                and quote.strip()
                and quote in raw_text
                and isinstance(target_quote, str)
                and target_quote.strip()
                and target_quote in raw_text
            ):
                result.setdefault(
                    target, (attacker, quote, native_semantics_label(fw), target_quote)
                )
    return result


def decode_native_dung(state: Any) -> NativeDungDecoding:
    """Decode ONLY the native verification_* Dung frameworks of a state.

    Sidecar entries (ABA/ADF/SetAF/weighted/social/EAF/DeLP) are skipped
    whatever their shape: reading their extension as native acceptance is
    the fabrication #1912 repairs. They stay in the state, untouched, for
    their formalism-specific readers.

    #3153: per frame, the grounded labelling separates the arguments the
    graph settles AGAINST (``out`` — rejected) from the ones it does not
    settle (``undec`` — recorded as undecided, never as a rejection). An
    undecided argument some accepted extension contains is additionally
    recorded as credulously accepted.

    #4406: the extension and the attack graph are two different objects and
    they fail apart. ``non_concluable`` keeps the frameworks whose EXTENSION
    cannot be read; ``graph_undecodable`` carries the frameworks whose
    extension reads fine under a graph that cannot be read. A surface that
    reads the first list as « the extension is undecodable » is right about
    the first and wrong about the second.
    """
    rejected: Dict[str, str] = {}
    non_concluable: List[str] = []
    graph_undecodable: List[str] = []
    undecided: Dict[str, str] = {}
    credulous: Dict[str, str] = {}
    frameworks = getattr(state, "dung_frameworks", {}) or {}
    if not isinstance(frameworks, dict):
        return NativeDungDecoding(rejected, non_concluable, undecided, credulous)
    for _fid, fw in frameworks.items():
        if not is_native_dung_framework(fw):
            continue
        label = native_semantics_label(fw)
        accepted = decode_accepted_members(fw.get("extensions"))
        labelling = grounded_labelling(fw)
        # #4406 — the two causes are told apart. An extension that cannot be
        # read IS an undecodable extension; an extension that reads fine
        # under a graph that cannot be read is NOT one — the graph is what
        # fails, and a reader told otherwise is told a falsehood.
        if accepted is None:
            non_concluable.append(label)
            continue
        if labelling is None:
            graph_undecodable.append(label)
            continue
        # ONE home for the rejection rule (#3153): the aggregate reads
        # ``rejected_from_framework`` like the Act II trace does, so the two
        # surfaces cannot drift apart on what « rejeté » means.
        for arg, rej_label in (rejected_from_framework(fw, accepted) or {}).items():
            rejected.setdefault(arg, rej_label)
        for arg, position in labelling.items():
            if position == "undec":
                undecided.setdefault(arg, label)
                if arg in accepted:
                    credulous.setdefault(arg, label)
    for arg in rejected:
        undecided.pop(arg, None)
        credulous.pop(arg, None)
    return NativeDungDecoding(
        rejected, non_concluable, undecided, credulous, tuple(graph_undecodable)
    )


def select_primary_native(frameworks: Any) -> Optional[Dict[str, Any]]:
    """Pick the primary native framework: preferred → grounded → first.

    The trace surfaces one extension to the reader; this mirrors the
    semantics the pipeline treats as primary. Returns ``None`` when no
    ``verification_*`` entry exists (honest absence — the caller reports
    the Dung axis unavailable rather than fabricating one).
    """
    if not isinstance(frameworks, dict):
        return None
    for pref in ("preferred", "grounded"):
        for _fid, fw in frameworks.items():
            if isinstance(fw, dict) and str(fw.get("name", "") or "") == (
                f"verification_{pref}"
            ):
                return fw
    for _fid, fw in frameworks.items():
        # ``is_native_dung_framework`` already rejects every non-dict (its
        # first statement), so the guard is a no-op at run time — it is what
        # lets the return be typed as the dict it provably is (#3325).
        if isinstance(fw, dict) and is_native_dung_framework(fw):
            return fw
    return None


# The semantics a dict keyed by semantics carries (conversational
# ``_build_dung_framework_from_state`` writes ``grounded``); the readers of
# #2672 display these three.
KEYED_SEMANTICS = ("grounded", "preferred", "stable")


def _as_extension_list(value: Any) -> Optional[List[List[str]]]:
    """``[[a, b], [c]]`` as is, a flat ``[a, b]`` as the one extension it is.

    ``[]`` is zero extensions. Anything else is unknown (``None``).
    """
    if not isinstance(value, list):
        return None
    if all(isinstance(x, str) for x in value):
        return [list(value)] if value else []
    if all(isinstance(x, list) and all(isinstance(y, str) for y in x) for x in value):
        return [list(x) for x in value]
    return None


def extension_lists(fw: Any) -> Optional[Dict[str, List[List[str]]]]:
    """The extensions ONE framework entry computed, per semantics (#2672).

    Two producers write Dung extensions, in two shapes:

    - the pipeline files one ``verification_{sem}`` entry per semantics, whose
      ``extensions`` is ``{"extensions": [[...], ...], "count", "sizes",
      "all_members"}`` (``_invoke_dung_extensions``, ``DungStudentProvider``);
    - conversational mode files ``conversational_dung`` with a dict keyed by
      semantics, ``{"grounded": [...]}``.

    Returns ``None`` when the entry carries neither: every formalism sidecar
    (its keys are formalism-specific: ``aba_extensions``, ``delp_query_results``,
    …), ``verification_multi`` (a copy of the primary under a label that is not
    a semantics), and a native entry whose extensions were never computed.
    ``all_members`` is the union of the extensions, not an extension, so it is
    never returned as one.
    """
    if not isinstance(fw, dict):
        return None
    ext = fw.get("extensions")
    if not isinstance(ext, dict):
        return None
    if is_native_dung_framework(fw) and "extensions" in ext:
        label = native_semantics_label(fw)
        lists = _as_extension_list(ext.get("extensions"))
        if label == "multi" or lists is None:
            return None
        return {label: lists}
    found: Dict[str, List[List[str]]] = {}
    for sem in KEYED_SEMANTICS:
        if sem in ext:
            lists = _as_extension_list(ext[sem])
            if lists is not None:
                found[sem] = lists
    return found or None


def dung_reading(
    frameworks: Any,
) -> Tuple[Optional[Dict[str, Any]], Dict[str, List[List[str]]]]:
    """The framework to present as "the Dung framework", and its extensions
    per semantics (#2672).

    ``dung_frameworks`` holds every formalism, and its first entry is usually a
    sidecar (DeLP's, with no arguments, on every pipeline run). The native
    verification entries come first (``select_primary_native``), with the
    extensions of all ``verification_{sem}`` entries merged: one writer call
    files them over one argument set. Without a native entry, the first entry
    keyed by semantics is read (conversational mode), then the first entry with
    no extensions at all (a framework an agent declared through
    ``StateManagerPlugin.add_dung_framework`` without ``extensions_json``).
    Every formalism sidecar carries its own keys, so it matches neither: a
    state holding only sidecars has no Dung reading, ``(None, {})``.

    An empty mapping next to a framework means its extensions were never
    computed (``verification_unavailable``, compare mode): say so, never render
    it as an empty extension.
    """
    if not isinstance(frameworks, dict):
        return None, {}
    primary = select_primary_native(frameworks)
    if primary is not None:
        by_semantics: Dict[str, List[List[str]]] = {}
        for fw in frameworks.values():
            if is_native_dung_framework(fw):
                for sem, lists in (extension_lists(fw) or {}).items():
                    by_semantics.setdefault(sem, lists)
        return primary, by_semantics
    for fw in frameworks.values():
        # #3325 — its own name: the loop above binds ``lists`` as ONE
        # extension list, this one as the per-semantics mapping. Same value
        # at run time, two different types, and the reuse was what made the
        # strict check red.
        by_sem = extension_lists(fw)
        if by_sem:
            return fw, by_sem
    for fw in frameworks.values():
        if isinstance(fw, dict) and not fw.get("extensions"):
            return fw, {}
    return None, {}


# #2928 — cap on units the arbitration statement names (prompt budget
# discipline, same family as _SEQUENCE_RENDER_CAP): a panel state can carry
# more contested units than a prompt wants; the overflow is NAMED, never
# silently dropped.
_ARBITRATION_UNIT_CAP = 8


def arbitration_note(
    state: Any, *, decided_only: bool = False, appendix: bool = False
) -> str:
    """#2928 — the Dung-arbitration statement, rendered by its one reader.

    Reads the ``dung_arbitration`` framework the state writer files
    (``_write_dung_arbitration_to_state``) and renders the coordinator's
    #2928 sentence: which detections a RIVAL FAMILY contests on the same
    unit, and which of these contests the stage leaves undecided. The
    statement is an éclairage, never a filter — every detection stays in the
    report, and the note says so at its head.

    Honest absence, all three shapes, renders one line (or none):

    - no ``dung_arbitration`` framework at all (the stage never ran — every
      pre-#2928 state): ``""`` — the act prompt is byte-identical to the
      stage-free one, the issue's control;
    - the framework with ``enabled=False`` (the stage ran OFF): ``""``, same
      control;
    - the framework with no attacks (``honest_absent``): one line saying no
      family contests a detection on the same unit — the stage ran and found
      nothing to arbitrate, which is a finding, not a silence.

    Fault names come from candidate provenance or a unique historical match.
    A contest without resolvable names is counted rather than invented; the
    associated passage is included when available.

    ``decided_only`` (#4322) is the form for a writer that receives only what
    says something about the document: the contests one reading wins, once
    each. A contest that sets both readings aside, or leaves both open, tells
    the passage's two readings apart in nothing; the counts of what the note
    leaves out speak of the stage. Empty when no contest is won.
    """
    frameworks = getattr(state, "dung_frameworks", {}) or {}
    if not isinstance(frameworks, dict):
        return ""
    fw: Optional[Dict[str, Any]] = None
    for entry in frameworks.values():
        if isinstance(entry, dict) and entry.get("name") == "dung_arbitration":
            fw = entry
            break
    if fw is None:
        return ""
    ext = fw.get("extensions")
    ext = ext if isinstance(ext, dict) else {}
    if not ext.get("enabled"):
        return ""

    prov: Dict[str, Dict[str, Any]] = {
        str(p.get("id")): p
        for p in ext.get("candidates_provenance") or []
        if isinstance(p, dict) and p.get("id")
    }
    surviving = {str(c) for c in ext.get("surviving_ids") or []}
    eliminated_raw = ext.get("eliminated_ids") or {}
    eliminated = (
        {str(k): str(v) for k, v in eliminated_raw.items()}
        if isinstance(eliminated_raw, dict)
        else {}
    )
    attacks = [
        (str(pair[0]), str(pair[1]))
        for pair in fw.get("attacks") or []
        if isinstance(pair, (list, tuple)) and len(pair) >= 2
    ]

    def _unit(cid: str) -> str:
        p = prov.get(cid)
        return str(p.get("target_argument") or "").strip() if p else ""

    candidate_paths: Dict[str, str] = {}

    def _fault(cid: str) -> str:
        p = prov.get(cid) or {}
        name = str(p.get("fallacy_type") or "").strip()
        if name:
            path = str(p.get("taxonomy_path") or "").strip()
            findings = getattr(state, "identified_fallacies", {}) or {}
            unit = _unit(cid)
            if not path and unit and isinstance(findings, dict):
                matches = [
                    f
                    for f in findings.values()
                    if isinstance(f, dict)
                    and str(f.get("type") or f.get("fallacy_type") or "")
                    .strip()
                    .casefold()
                    == name.casefold()
                    and str(
                        f.get("target_argument_id") or f.get("target_argument") or ""
                    ).strip()
                    == unit
                ]
                if len(matches) == 1:
                    path = str(matches[0].get("taxonomy_path") or "").strip()
            candidate_paths[cid] = path
            return name
        # Old candidate ids are positions, not finding ids. Only a unique
        # family/unit match permits joining them to a recorded finding.
        family, unit = str(p.get("family") or "").strip(), _unit(cid)
        findings = getattr(state, "identified_fallacies", {}) or {}
        if not family or not unit or not isinstance(findings, dict):
            return ""
        matches = [
            f
            for f in findings.values()
            if isinstance(f, dict)
            and str(f.get("family") or "").strip() == family
            and str(
                f.get("target_argument_id") or f.get("target_argument") or ""
            ).strip()
            == unit
        ]
        if len(matches) != 1:
            return ""
        candidate_paths[cid] = str(matches[0].get("taxonomy_path") or "")
        return str(
            matches[0].get("type") or matches[0].get("fallacy_type") or ""
        ).strip()

    # One contest = one unordered candidate pair (the rivalry policy may emit
    # both directions; a symmetric pair is ONE contest). Grouped by the unit
    # the pair shares — the same span anchor is the same target argument.
    seen_pairs: Set[FrozenSet[str]] = set()
    contests: Dict[Tuple[str, str, str], Dict[str, List[str]]] = {}
    omitted = 0
    missing_unit = 0
    identical = 0
    for a, b in attacks:
        pair = frozenset((a, b))
        if len(pair) != 2 or pair in seen_pairs:
            continue
        seen_pairs.add(pair)
        unit_a, unit_b = _unit(a), _unit(b)
        if not unit_a or not unit_b or unit_a != unit_b:
            missing_unit += 1
            continue
        unit = unit_a
        names = (_fault(a), _fault(b))
        if not all(names) or any(
            cid not in surviving and cid not in eliminated for cid in (a, b)
        ):
            omitted += 1
            continue
        if names[0].casefold() == names[1].casefold():
            identical += 1
            continue
        slot = contests.setdefault(
            (unit, a, b), {"families": [], "paths": [], "aside": [], "kept": []}
        )
        for cid, name in zip((a, b), names):
            if name not in slot["families"]:
                slot["families"].append(name)
                slot["paths"].append(candidate_paths.get(cid, ""))
            if cid in eliminated and name not in slot["aside"]:
                slot["aside"].append(name)
            elif cid in surviving and name not in slot["kept"]:
                slot["kept"].append(name)

    if not attacks:
        if decided_only or appendix:
            return ""
        return (
            "ARBITRAGE DUNG ENTRE FAMILLES RIVALES — l'étage a tourné : aucune "
            "famille rivale ne conteste une détection sur la même unité, et "
            "toutes les détections restent dans le rapport."
        )

    def _fr_list(items: List[str]) -> str:
        # French enumeration: « A, B et C » — the plain " et " join reads as
        # a pair even with three or more families on one unit.
        if len(items) <= 1:
            return "".join(items)
        return ", ".join(items[:-1]) + " et " + items[-1]

    def _unit_sort_key(unit: str) -> Tuple[str, int]:
        # Natural order (arg_2 before arg_11): the note follows the text's
        # own unit order, not the lexicographic one.
        head, _, tail = unit.rpartition("_")
        try:
            return (head or unit, int(tail))
        except ValueError:
            return (unit, 0)

    from argumentation_analysis.utils.taxonomy_loader import (
        taxonomy_definition,
        taxonomy_definition_choices,
    )

    defined_names: Set[str] = set()

    def _defined_name(name: str, path: str) -> str:
        key = name.casefold()
        if key in defined_names:
            return name
        defined_names.add(key)
        definition = taxonomy_definition(name, path or None)
        if definition:
            return f"{definition} ({name})"
        if appendix:
            choices = taxonomy_definition_choices(name)
            if choices:
                return (
                    f"{name} (sens possibles, non départagés : {' / '.join(choices)})"
                )
            return f"{name} (définition indisponible)"
        return name

    ordered_pairs = sorted(contests, key=lambda key: (_unit_sort_key(key[0]), key[1:]))
    ordered_units = list(dict.fromkeys(key[0] for key in ordered_pairs))
    lines: List[str] = []
    arguments = getattr(state, "identified_arguments", {}) or {}
    if decided_only:
        won = {
            key: slot
            for key, slot in contests.items()
            if slot["aside"] and slot["kept"]
        }
        ordered_units = [u for u in ordered_units if any(k[0] == u for k in won)]
    for unit in ordered_units if appendix else ordered_units[:_ARBITRATION_UNIT_CAP]:
        argument = arguments.get(unit, {}) if isinstance(arguments, dict) else {}
        raw_text = (
            str(argument.get("text") or "")
            if isinstance(argument, dict)
            else argument if isinstance(argument, str) else ""
        )
        if appendix and not raw_text:
            resolved = getattr(state, "arbitration_passages", None)
            if isinstance(resolved, dict):
                raw_text = str(resolved.get(unit) or "")
        if appendix and not raw_text:
            from argumentation_analysis.agents.core.reading import defining_moves
            from argumentation_analysis.orchestration.selection import (
                _read_first_passages,
            )

            prefix, separator, index = unit.rpartition("_")
            if separator and index.isdecimal():
                passage_index = int(index)
                if prefix == "reading":
                    moves = defining_moves(state)
                    if passage_index < len(moves):
                        raw_text = str(moves[passage_index].get("quote") or "")
                elif prefix == "warned":
                    raw_text = next(
                        (
                            words
                            for i, _, words in _read_first_passages(state)
                            if i == passage_index
                        ),
                        "",
                    )
        text = " ".join(raw_text.split())
        where = (
            f"passage « {text[:160]}{'…' if len(text) > 160 else ''} »"
            if text
            else (
                "passage non retrouvé"
                if appendix
                else (f"unité {unit}" if unit else "une même unité")
            )
        )
        details: List[str] = []
        if decided_only and not text:
            continue
        if decided_only:
            told: Set[Tuple[str, str]] = set()
            for key in ordered_pairs:
                if key[0] != unit or key not in won:
                    continue
                slot = won[key]
                names_told = (_fr_list(slot["kept"]), _fr_list(slot["aside"]))
                if names_told in told:
                    continue
                told.add(names_told)
                paths = dict(zip(slot["families"], slot["paths"]))
                kept, aside = (
                    _fr_list([_defined_name(n, paths.get(n, "")) for n in side])
                    for side in (slot["kept"], slot["aside"])
                )
                details.append(f"« {kept} » résiste à « {aside} »")
            lines.append(f"  • {where} : {' ; '.join(details)}.")
            continue
        reading_labels: Dict[Tuple[str, str], str] = {}
        if appendix:
            # Keep each recorded pair and outcome, but state the passage and
            # each distinct reading/definition only once for this unit.
            readings: Dict[Tuple[str, str], None] = {}
            for key in ordered_pairs:
                if key[0] == unit:
                    slot = contests[key]
                    for name, path in zip(slot["families"], slot["paths"]):
                        readings[(name, path)] = None
            definitions = []
            for number, (name, path) in enumerate(readings, 1):
                ambiguous = (
                    sum(other.casefold() == name.casefold() for other, _ in readings)
                    > 1
                )
                suffix = f" (lecture {number})" if ambiguous else ""
                reading_labels[(name, path)] = name + suffix
                defined_names.clear()
                definitions.append(_defined_name(name, path) + suffix)
            lines.append(f"  • {where} : lectures : {_fr_list(definitions)}.")
        for key in ordered_pairs:
            if key[0] != unit:
                continue
            slot = contests[key]
            paths = dict(zip(slot["families"], slot["paths"]))

            def label(name: str) -> str:
                return reading_labels.get((name, paths.get(name, "")), name)

            fams = _fr_list(
                [label(name) for name in slot["families"]]
                if appendix
                else [
                    _defined_name(name, path)
                    for name, path in zip(slot["families"], slot["paths"])
                ]
            )
            if slot["aside"]:
                aside = _fr_list(
                    [label(name) for name in slot["aside"]]
                    if appendix
                    else slot["aside"]
                )
                if slot["kept"]:
                    kept_labels = (
                        [label(name) for name in slot["kept"]]
                        if appendix
                        else slot["kept"]
                    )
                    benefit = f"et maintient {_fr_list(kept_labels)}"
                else:
                    # Another candidate of this unit may nevertheless survive.
                    benefit = "sans maintenir l'autre lecture de ce concours"
                outcome = f"écarte {aside} {benefit}"
            elif appendix and len(slot["kept"]) == 2:
                outcome = "les deux lectures sont maintenues"
            else:
                outcome = "concours INDÉCIDÉ"
            detail = f"{fams} se contestent sur la même unité : {outcome}"
            if appendix:
                lines.append(f"    - {detail}.")
            else:
                details.append(detail)
        if not appendix:
            lines.append(f"  • {where} : {' ; '.join(details)}.")
    if decided_only:
        if not lines:
            return ""
        return (
            "LECTURES RIVALES D'UN MÊME PASSAGE (deux procédés se disputent le "
            "passage, l'un résiste à l'autre ; aucun n'est retiré) :\n"
            + "\n".join(lines)
        )
    overflow = 0 if appendix else max(0, len(ordered_units) - _ARBITRATION_UNIT_CAP)
    overflow_parts = []
    if overflow:
        noun = "unité" if overflow == 1 else "unités"
        overflow_parts.append(f"{overflow} {noun} au-delà de la limite")
    if omitted:
        reason = "sans provenance complète" if appendix else "sans noms résolus"
        overflow_parts.append(f"{omitted} concours {reason}")
    if missing_unit:
        overflow_parts.append(f"{missing_unit} concours sans unité commune établie")
    overflow_line = (
        f"  • {' et '.join(overflow_parts)}, non détaillés ici."
        if overflow_parts
        else ""
    )
    if identical:
        lines.append(
            f"  • Note interne : {identical} concours oppose des fautes de même nom ; "
            "ne pas le présenter comme deux fautes distinctes au lecteur."
        )
    body = "\n".join(
        [ln for ln in lines + ([overflow_line] if overflow_line else []) if ln]
    )
    header = (
        "ARBITRAGE DUNG ENTRE FAMILLES RIVALES (éclairage, JAMAIS un filtre — "
        "chaque détection, même écartée, RESTE dans le rapport) :\n"
    )
    return header + body
