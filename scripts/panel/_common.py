"""Shared seams of the panel-cycle instruments (Epic #3374).

Every instrument of ``scripts/panel/`` reads the same recorded artifacts of a
panel cycle — the pipeline's full state dumps and the judge's rows — and asks
where a passage the judge names stands in that state. This module holds what
they share, so two instruments cannot answer the same question two ways:

- the lenient quote locator (a judge quotes from memory of a blind text);
- the population and the selection of the per-argument pass, replayed through
  the production seams, with the **fidelity control** that makes a replay a
  measure: the replayed selection must equal the one the state recorded;
- the two random controls an overlap count is read against;
- the label of a document (#3910): ``d<N>`` is the document's **panel
  position**, ``s<N>`` is sorted file order — the two differ, so only one
  convention may write ``d<N>``, and every instrument takes it from here;
- the refusal to write an artifact that carries corpus text to a tracked path.

Privacy: nothing here names a document. Panels, states and judge rows are
passed **by path**; an instrument prints counts and the ids it was given.
"""

from __future__ import annotations

import hashlib
import json
import random
import re
import subprocess
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable, Dict, Iterator, List, Optional, Sequence, Set, Tuple

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

RESULTS_ROOT = REPO_ROOT / "argumentation_analysis" / "evaluation" / "results"
ACTS = ("act1_framing", "act2_narrative", "act3_conclusion")
DEFAULT_SEED = 3375

Span = Tuple[int, int]

# How a document's population was resolved (``DocIndex.population_kind``).
POPULATION_PRODUCTION = "production"
POPULATION_MERGED_ONLY = "merged_only"
POPULATION_UNFAITHFUL = "unfaithful"
POPULATION_NO_RECORD = "no_record"


class OutputRefused(RuntimeError):
    """The instrument would write corpus text where git could track it."""


def ensure_gitignored(path: Path, repo_root: Path = REPO_ROOT) -> None:
    """Refuse an output path git would track (privacy rule 3, #2353 rule 1).

    A path outside the repository cannot be tracked by it and is accepted.
    """
    try:
        rel = path.resolve().relative_to(repo_root.resolve()).as_posix()
    except ValueError:
        return
    probe = subprocess.run(
        ["git", "check-ignore", "-q", rel], cwd=repo_root, capture_output=True
    )
    if probe.returncode != 0:
        raise OutputRefused(
            f"output path is not gitignored ({rel}): it would carry corpus "
            "text — write under argumentation_analysis/evaluation/results/"
        )


def read_panel(panel_file: Optional[Path]) -> Optional[List[str]]:
    """The panel's ids through the campaign's ONE parser, or ``None``.

    The parser is imported from ``scripts.dataset.panel_ids``, the module
    that holds it (#3700): importing it from the corpus batch runner loaded
    the whole pipeline runtime, and the checkout's ``.env`` with it, on the
    way to thirty lines of ``re`` and ``pathlib`` — which an instrument that
    must stay keyless cannot afford (#3658 item 46c).
    """
    if panel_file is None:
        return None
    from scripts.dataset.panel_ids import parse_doc_ids

    return parse_doc_ids(None, str(panel_file))


# ---------------------------------------------------------------------------
# Locating a quote
# ---------------------------------------------------------------------------


def normalized(text: str) -> Tuple[str, List[int]]:
    """Lowercase alphanumeric stream, single spaces, and for each character of
    the stream the index it came from in ``text``."""
    out: List[str] = []
    idx: List[int] = []
    prev_space = True
    for i, ch in enumerate(text):
        if ch.isalnum():
            out.append(ch.lower())
            idx.append(i)
            prev_space = False
        elif not prev_space:
            out.append(" ")
            idx.append(i)
            prev_space = True
    return "".join(out), idx


def locate(norm: str, idx: Sequence[int], quote: Optional[str]) -> Optional[Span]:
    """The raw-text span of ``quote`` in a normalised document, or ``None``.

    A judge sometimes trims a quote at either end: when the whole quote is not
    found and it has eight words or more, its middle 60 % is tried.
    """
    q = normalized(quote or "")[0].strip()
    if not q:
        return None
    pos = norm.find(q)
    if pos < 0:
        words = q.split()
        if len(words) >= 8:
            cut = max(2, len(words) // 5)
            middle = " ".join(words[cut:-cut])
            pos = norm.find(middle)
            if pos >= 0:
                q = middle
    if pos < 0:
        return None
    return idx[pos], idx[min(len(idx) - 1, pos + len(q) - 1)] + 1


def word_runs(text: Optional[str], n: int = 6) -> Set[str]:
    """Every run of ``n`` consecutive normalised words of ``text``."""
    words = normalized(text or "")[0].split()
    return {" ".join(words[i : i + n]) for i in range(max(0, len(words) - n + 1))}


def overlaps(a: Span, b: Span) -> bool:
    return a[0] < b[1] and b[0] < a[1]


# ---------------------------------------------------------------------------
# Recorded artifacts
# ---------------------------------------------------------------------------


def state_path(states_dir: Path, doc: str) -> Path:
    return Path(states_dir) / f"state_full_{doc}.json"


def load_state(states_dir: Path, doc: str) -> Dict[str, Any]:
    data = json.loads(state_path(states_dir, doc).read_text(encoding="utf-8"))
    inner = data.get("state")
    return inner if isinstance(inner, dict) else data


def docs_in(states_dir: Path) -> List[str]:
    """The ids of the states a directory holds, sorted."""
    prefix = "state_full_"
    return sorted(
        p.stem[len(prefix) :] for p in Path(states_dir).glob(f"{prefix}*.json")
    )


def doc_of_path(path: Path) -> str:
    """The document id a state file carries (``state_full_<id>.json``)."""
    stem = Path(path).stem
    prefix = "state_full_"
    return stem[len(prefix) :] if stem.startswith(prefix) else stem


def doc_labels(docs: Sequence[str], panel: Optional[Sequence[str]]) -> Dict[str, str]:
    """The label of each document an instrument prints (#3910).

    With a panel, the label is the document's PANEL POSITION — ``d0``,
    ``d1``, … — the convention the cycle's verdict tables are written in.
    Without one the ids come in sorted file order, which is another order: a
    ``d<N>`` written there puts a panel label on a different document (the
    two orders differ on the current panel, and one label then names two
    documents). Those labels are ``s<N>`` — a form no reader takes for a
    panel position. A document the panel does not list keeps the ``s<N>``
    form: an instrument never invents a position for it.

    The ranks run over the DISTINCT ids: a list that reads one document
    twice (several directories merged) gives it one rank, so no ``s<N>`` is
    skipped and none is given twice.
    """
    labels = {doc: f"s{rank}" for rank, doc in enumerate(sorted(set(docs)))}
    for position, doc in enumerate(panel or ()):
        if doc in labels:
            labels[doc] = f"d{position}"
    return labels


PANEL_RECORD = "cycle.json"
PANEL_FIELD = "panel_file"


def cycle_panel_file(states_dir: Path, repo_root: Path = REPO_ROOT) -> Optional[Path]:
    """The panel file a cycle recorded, when ``states_dir`` belongs to one.

    A cycle's states live in ``<cycle>/states`` and ``cycle.json`` sits beside
    them, holding the ``panel_file`` the cycle ran with (#3375). Two levels are
    tried, so an instrument pointed at the cycle directory itself finds it too.
    A recorded path is checkout-relative unless absolute.
    """
    for base in (Path(states_dir), Path(states_dir).parent):
        record = base / PANEL_RECORD
        if not record.is_file():
            continue
        try:
            data = json.loads(record.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        raw = data.get(PANEL_FIELD) if isinstance(data, dict) else None
        if isinstance(raw, str) and raw.strip():
            path = Path(raw.strip())
            return path if path.is_absolute() else Path(repo_root) / path
    return None


def _shown_path(path: Path) -> str:
    """A path as its reader meets it: checkout-relative inside the checkout."""
    try:
        return path.resolve().relative_to(REPO_ROOT.resolve()).as_posix()
    except ValueError:
        return str(path)


def _panel_of(path: Path) -> List[str]:
    """The ids a panel file holds; a refusal names the file.

    The campaign's parser (#3700) refuses a file that is not there or holds
    no id, but its message does not always say which file. An instrument that
    was pointed at a panel by a cycle's record has no other way to tell its
    reader what it tried to read.
    """
    try:
        ids = read_panel(path)
    except ValueError as exc:
        reason = str(exc)
        if str(path) not in reason:
            reason = f"{_shown_path(Path(path))}: {reason}"
        raise ValueError(reason) from exc
    if not ids:
        raise ValueError(f"{_shown_path(Path(path))}: no document id in it")
    return ids


def resolve_panel(
    states_dir: Path, explicit: Optional[Path]
) -> Tuple[Optional[List[str]], Optional[Path]]:
    """The panel to label by, and the file it came from (#3910).

    An explicit ``--panel-file`` wins. Otherwise the cycle's own record is
    used when ``states_dir`` belongs to a cycle: its verdict tables are
    written in that order. Neither: ``(None, None)``, and the caller says its
    labels are file order. With several states directories, the first one is
    asked — a set of directories of different cycles has no one panel.

    Raises ``ValueError``, naming the file, when the panel file cannot be
    read (missing, or no id in it): the labels would then be file order under
    a panel that was asked for, so the caller refuses the run instead.
    """
    if explicit is not None:
        return _panel_of(Path(explicit)), Path(explicit)
    recorded = cycle_panel_file(states_dir)
    if recorded is None or not recorded.is_file():
        return None, None
    return _panel_of(recorded), recorded


def labels_note(panel_file: Optional[Path]) -> str:
    """The line an instrument prints about the order its labels follow (#3910).

    With a panel file the labels are panel positions and the file is named:
    under another panel the same ``d<N>`` is another document. Without one the
    labels are file order; the parenthesis names every case in which no panel
    was read, so the line stays true when a cycle recorded a panel the seat
    does not hold. Either way the line says which documents are ``s<N>``: a
    note that had to be completed from the instrument's docstring would not
    be read at the moment it matters.
    """
    if panel_file is not None:
        return (
            "labels: d<N> = position in the panel file "
            f"({_shown_path(Path(panel_file))}); a document the panel does not "
            "list, or a second reading of one, is s<N>"
        )
    return (
        "labels: s<N> = state-file order — not a panel position (no panel file "
        "was read: none given, none recorded for these states, or the recorded "
        "one is absent)"
    )


def labelled(
    pairs: Sequence[Tuple[str, Any]], panel: Optional[Sequence[str]]
) -> List[Tuple[str, str, Any]]:
    """``(label, doc, payload)`` for a ``(doc, payload)`` sequence (#3910).

    The label comes from :func:`doc_labels`, the one father. In ONE list two
    lines cannot hold the same label: a doc id that occurs twice (an
    instrument reading several directories into one list) gets the panel
    position the first time, and the second time an ``s<N>`` numbered after
    every first reading — its index in the sequence would be another
    document's ``s<N>`` when the directories overlap in part. An instrument
    that prints each directory behind its own line labels each directory on
    its own.
    """
    labels = doc_labels([doc for doc, _payload in pairs], panel)
    seen: Counter[str] = Counter()
    after: int = len(labels)
    out: List[Tuple[str, str, Any]] = []
    for doc, payload in pairs:
        seen[doc] += 1
        if seen[doc] == 1:
            out.append((labels[doc], doc, payload))
            continue
        out.append((f"s{after}", doc, payload))
        after += 1
    return out


#: A ``d<N>`` label the instrument builds itself, from whatever order it
#: enumerated in — an f-string or a ``"d{}".format(...)``: every form the tree
#: held when the census was written. The census below is what keeps a new
#: instrument from doing it again (#3910): a positional label is only a panel
#: position when :func:`doc_labels` gave it.
POSITIONAL_LABEL = re.compile(r"""["']d\{""")


def positional_label_emitters(root: Optional[Path] = None) -> List[str]:
    """The modules of ``root`` that write a ``d<N>`` label of their own."""
    root = Path(__file__).parent if root is None else Path(root)
    return sorted(
        path.name
        for path in root.glob("*.py")
        if POSITIONAL_LABEL.search(path.read_text(encoding="utf-8"))
    )


def iter_judge_items(
    dirs: Sequence[Path],
    codes: Sequence[str] = ("M1", "M2"),
    buckets: Sequence[str] = ("kept", "minority"),
) -> Iterator[Tuple[str, str, str, Dict[str, Any]]]:
    """``(family, doc, bucket, item)`` over pass or consensus directories.

    ``family`` is the directory's name. A pass row lists its items under
    ``kept``; a consensus row adds ``minority`` (listed, never deciding).
    """
    for directory in dirs:
        directory = Path(directory)
        for path in sorted(directory.glob("*.json")):
            if path.name == "META.json":
                continue
            row = json.loads(path.read_text(encoding="utf-8"))
            for bucket in buckets:
                for item in row.get(bucket) or []:
                    if item.get("code") in codes:
                        yield directory.name, path.stem, bucket, item


def central_passages(dirs: Sequence[Path], doc: str) -> List[str]:
    """The document quotes of the kept M1 items on the central thesis — the
    passages the judge says no line of the analysis carries."""
    quotes: List[str] = []
    for directory in dirs:
        path = Path(directory) / f"{doc}.json"
        if not path.exists():
            continue
        row = json.loads(path.read_text(encoding="utf-8"))
        for item in row.get("kept") or []:
            if item.get("code") == "M1" and item.get("on_central_thesis"):
                quote = (item.get("document_quote") or "").strip()
                if quote:
                    quotes.append(quote)
    return quotes


# ---------------------------------------------------------------------------
# The per-argument pass, replayed through the production seams
# ---------------------------------------------------------------------------


def _int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def population_of(ns: Any, anchored: bool = True) -> List[Any]:
    """The population the per-argument pass selects from.

    The steps of ``_extract_arguments_for_parallel`` (invoke_callables): the
    merged units above the 20-character gate, plus the units the first
    reading's anchors supply where the extraction cut none (#3518).
    ``anchored=False`` is the population of a state recorded before #3518.
    A state with no extracted argument has no state population at all:
    production takes that branch only on a non-empty ``identified_arguments``,
    so the anchors supply nothing there either.
    This re-assembles production's steps, so it can drift from them: the
    fidelity control of ``resolve_population`` is what says whether it has.
    """
    from argumentation_analysis.orchestration import selection as sel

    identified = getattr(ns, "identified_arguments", None)
    if not (isinstance(identified, dict) and identified):
        return []
    population = [
        u for u in sel.merged_population_units(ns) if len((u.text or "").strip()) > 20
    ]
    if anchored:
        population = population + sel.anchored_units_for_named_moves(ns, population)
    return population


def budget_of(ns: Any) -> int:
    """The per-argument budget production would give this state."""
    from argumentation_analysis.agents.core.reading import examined_unit_budget
    from argumentation_analysis.core.reading_window import per_argument_unit_budget
    from argumentation_analysis.orchestration import selection as sel

    budget = examined_unit_budget(ns)
    if budget is not None:
        return budget
    return per_argument_unit_budget(sel.state_text_length(ns) or 0)


def select(
    ns: Any,
    population: Sequence[Any],
    k: Optional[int] = None,
    rests_on: bool = False,
) -> Any:
    """The production selector on ``population`` at budget ``k`` (default:
    production's own budget), with production's priority spans.

    ``rests_on=True`` (#3511) turns on the selector variant behind its flag:
    the units a named claim rests on (``sel.rests_on_unit_ids``, model-free)
    join the priority set. Production call sites do not pass them, so the
    default here mirrors production exactly."""
    from argumentation_analysis.orchestration import selection as sel
    from argumentation_analysis.orchestration.invoke_callables import (
        _selection_priority_spans,
    )

    priority_unit_ids = sel.rests_on_unit_ids(ns, population) if rests_on else None
    return sel.select_for_budget(
        population,
        budget_of(ns) if k is None else k,
        text_length=sel.state_text_length(ns),
        priority_spans=_selection_priority_spans(ns),
        priority_unit_ids=priority_unit_ids,
    )


def recorded_selection(
    state: Dict[str, Any],
) -> Optional[Tuple[List[str], Optional[int]]]:
    """What the per-argument pass recorded: the unit ids it selected and the
    size of the population it selected from — or ``None`` when the state
    carries no record. Units a later mechanism added (``added_by``) are not
    the selector's and are left out."""
    record = (state.get("analysis_coverage") or {}).get("fallacy_per_argument")
    if not isinstance(record, dict) or "unit_ids" not in record:
        return None
    added = set((record.get("added_by") or {}).keys())
    size = record.get("N")
    return (
        [u for u in record.get("unit_ids") or [] if u not in added],
        size if _int(size) else None,
    )


def resolve_population(state: Dict[str, Any]) -> Tuple[List[Any], str]:
    """The population that reproduces the recorded selection, and its kind.

    The positive control of every replay: a population is the one the run
    used when it has the recorded size AND selecting from it gives back the
    recorded unit ids. The size decides between two populations that select
    the same units: an anchored unit the budget left out changes no id, yet
    it turns a passage "named, no unit" into "unit, not examined". The
    production population is tried first, then the merged-only one (a state
    recorded before #3518). When neither reproduces the record the kind is
    ``unfaithful`` — the state predates the code, or the replay has drifted —
    and what an instrument reads on that document is flagged, not trusted.
    """
    ns = SimpleNamespace(**state)
    recorded = recorded_selection(state)
    production = population_of(ns, anchored=True)
    if recorded is None:
        return production, POPULATION_NO_RECORD
    wanted, size = sorted(recorded[0]), recorded[1]
    for population, kind in (
        (production, POPULATION_PRODUCTION),
        (population_of(ns, anchored=False), POPULATION_MERGED_ONLY),
    ):
        if size is not None and len(population) != size:
            continue
        if sorted(u.unit_id for u in select(ns, population).selected) == wanted:
            return population, kind
    return production, POPULATION_UNFAITHFUL


def positioned_units(population: Sequence[Any]) -> Tuple[List[Any], List[int]]:
    """The units that claim a position, in document order, and the distinct
    starts the selector's nearest-before rule reads."""
    from argumentation_analysis.orchestration import selection as sel

    units = sorted((u for u in population if _int(u.offset)), key=lambda u: u.offset)
    return units, sel._population_starts([(u, u.offset) for u in units])


def units_overlapping(
    units: Sequence[Any], span: Span, starts: Sequence[int]
) -> List[Any]:
    """The units whose evidence overlaps ``span`` — the selector's own rule."""
    from argumentation_analysis.orchestration import selection as sel

    return [
        u
        for u in units
        if _int(u.offset) and sel._unit_overlaps_spans(u, [span], starts)
    ]


@dataclass
class DocIndex:
    """What one recorded state says, indexed for passage lookups."""

    doc: str
    raw: str
    norm: str
    idx: List[int]
    population_kind: str
    units: List[Any]
    starts: List[int]
    examined: Set[str]
    moves: List[Span]
    targets: Counter[Any]
    review: List[Span]
    act_runs: Dict[str, Set[str]]
    k: Optional[int]
    n: Optional[int]

    def locate(self, quote: Optional[str]) -> Optional[Span]:
        return locate(self.norm, self.idx, quote)


def build_doc_index(doc: str, state: Dict[str, Any]) -> DocIndex:
    raw = state.get("raw_text") or ""
    norm, idx = normalized(raw)
    population, kind = resolve_population(state)
    units, starts = positioned_units(population)
    record = (state.get("analysis_coverage") or {}).get("fallacy_per_argument") or {}
    moves = [
        (m["offset"], m["offset"] + len(m["quote"]))
        for m in (state.get("defining_moves") or {}).get("moves") or []
        if _int(m.get("offset")) and m.get("quote")
    ]
    targets = Counter(
        v.get("target_argument_id")
        for v in (state.get("identified_fallacies") or {}).values()
        if isinstance(v, dict)
    )
    review = [
        (r["offset"], r["offset"] + len(r["quote"]))
        for r in (state.get("coverage_review") or {}).get("items") or []
        if _int(r.get("offset")) and r.get("quote")
    ]
    return DocIndex(
        doc=doc,
        raw=raw,
        norm=norm,
        idx=idx,
        population_kind=kind,
        units=units,
        starts=starts,
        examined=set(record.get("unit_ids") or []),
        moves=moves,
        targets=targets,
        review=review,
        act_runs={act: word_runs(state.get(act) or "") for act in ACTS},
        k=record.get("k"),
        n=record.get("N"),
    )


# ---------------------------------------------------------------------------
# The provenance header (#2353)
# ---------------------------------------------------------------------------


def git_query(root: Path, *args: str) -> Optional[str]:
    """One read-only git query, ``None`` when git is absent or the query fails.

    A seat without git still measures: its header says the code identity is
    unknown instead of omitting it.
    """
    try:
        done = subprocess.run(
            ["git", "-C", str(root), *args],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def render_provenance(
    instrument: Path,
    argv: Sequence[str],
    *,
    directories: Sequence[Path],
    loaded: int,
    model_calls: str = "0 (the replay makes none)",
) -> str:
    """The header a render convention asks of a report a pull request quotes
    (#2353): which code, which command, how many states.

    Nothing here is corpus-derived — a path, two shas, two counts. The digest
    is cut to twelve characters, as a fingerprint is quoted on an indexed
    surface. The model-call count is stated by the caller: a replay that makes
    none says so, rather than leaving the reader to guess.
    """
    root = REPO_ROOT
    try:
        name = Path(instrument).resolve().relative_to(root.resolve()).as_posix()
    except ValueError:  # pragma: no cover — the instrument outside a checkout
        name = str(instrument)
    head = git_query(root, "rev-parse", "--short", "HEAD")
    status = git_query(root, "status", "--porcelain")
    digest = hashlib.sha256(Path(instrument).read_bytes()).hexdigest()[:12]
    dirty = "unknown" if status is None else ("true" if status else "false")
    return (
        f"provenance: python {name} {' '.join(argv)} | "
        f"head={head or 'unknown'} | dirty={dirty} | instrument_sha256={digest} "
        f"| states dirs={len(directories)} | state files loaded={loaded} "
        f"| model calls: {model_calls}"
    )


# ---------------------------------------------------------------------------
# Random controls: what an overlap count is read against
# ---------------------------------------------------------------------------


MATCH_TRIES = 400


def random_passage_expectation(
    passages: Sequence[Span],
    text_length: int,
    hit: Callable[[Span], bool],
    draws: int,
    rng: random.Random,
    recorded: Optional[Callable[[Span], bool]] = None,
) -> float:
    """How many passages a predicate would hit if they lay elsewhere.

    Each passage is redrawn at a uniform position with its own length;
    the mean number of hits over ``draws`` is the figure "X of Y passages
    examined" is compared with. Without it the count measures density: a
    selection that covers most of a text examines most passages by chance.

    ``recorded`` is the recorded run's own predicate. With it a passage is
    redrawn on ITS side of the record: one the recorded run did not examine
    is redrawn where that run did not examine either. The passages a cycle's
    own judge raises are chosen because the run missed them; drawn anywhere,
    some land where the run did examine, and a real gain reads as chance.
    Measured on cycle 6 at budget 45, on the 33 passages with an unexamined
    unit: 12 examined, against 12.3 drawn anywhere and 7.7 drawn on the same
    side. A passage with no position on its side within ``MATCH_TRIES``
    redraws keeps its own position for that draw, so it weighs the same in
    the count and in the control.
    """
    if not passages or draws <= 0:
        return 0.0
    sides = [bool(recorded(span)) if recorded else None for span in passages]
    hits = 0
    for _ in range(draws):
        for (start, end), side in zip(passages, sides):
            length = end - start
            span = (start, end)
            for _try in range(MATCH_TRIES if recorded else 1):
                at = rng.randrange(0, max(1, text_length - length))
                redrawn = (at, at + length)
                if recorded is None or bool(recorded(redrawn)) == side:
                    span = redrawn
                    break
            hits += bool(hit(span))
    return hits / draws


def random_anchor_expectation(
    anchors: Sequence[Span],
    passages: Sequence[Span],
    text_length: int,
    draws: int,
    rng: random.Random,
) -> float:
    """How many passages anchors of the same count and lengths would overlap
    if they lay anywhere — the control of "the reading names X passages"."""
    if not anchors or not passages or draws <= 0:
        return 0.0
    hits = 0
    for _ in range(draws):
        redrawn = []
        for start, end in anchors:
            length = end - start
            at = rng.randrange(0, max(1, text_length - length))
            redrawn.append((at, at + length))
        hits += sum(any(overlaps(a, p) for a in redrawn) for p in passages)
    return hits / draws
