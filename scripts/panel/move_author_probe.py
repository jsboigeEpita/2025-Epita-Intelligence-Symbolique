"""#3747 — the paired probe: whose move is it, under two one-shot asks.

    python scripts/panel/move_author_probe.py plan --states-dir <cycle>/states \\
        --panel-file <panel.txt>
    python scripts/panel/move_author_probe.py paid --states-dir <cycle>/states \\
        --panel-file <panel.txt> --confirm-spend

The per-unit fallacy walk stores whose move a detection is (``move_author``).
On the recorded cycle, seven units the extractor states ``speaker`` drew
``reported`` from the one-shot — the walk's single-call path. #3753 replaced
the sentence the one-shot asked with and the two-value menu it offered by the
taxonomy table's own clause. Whether the new ask moves those seven answers is
not readable from the code: the reply is the model's. This runs both asks.

Two **arms**, one call per unit and draw:

- ``a`` — the template at ``b3c3aaa48``, before #3753;
- ``b`` — the template of ``main``, once #3753 is in it.

An arm is the ``argumentation_analysis`` package of that revision, read with
``git archive`` and imported in a child process: the arm's own plugin builds
the prompt, from the same recorded unit, statements and document frame. The
inputs are rebuilt by the arm's production wrappers from the recorded state,
so nothing is retyped here. Nothing is checked out: the working tree is not
touched.

#3747 — the unit's stated author rides the same way: the arm's own
``_stated_author_for_unit`` reads it, and it is handed only when that wrapper
exists. An arm that predates the lever (``a``) is handed nothing and asks its
own prompt; an arm that carries it (``b``) asks what production asks. The
author is part of the ASK, not of the inputs: ``inputs_sha`` stays the
statements and the frame, so the arms are still held to reading the same
document.

Modes:

  plan  no call. Each arm's one-shot runs with the model's seat held by a
        stub that records the prompt and answers a canned fallacy — so the
        prompt measured is the arm's real one, and the reading of
        ``move_author`` is proven before anything is paid. Prints the units,
        the calls, the token estimate and the cost bound, and the command of
        the paid pass. Refuses when the two arms build the same prompt on
        every unit (there is then nothing to measure), when they do not read
        the same units and inputs, when the estimate exceeds the bound, and
        when the seat's resolved route is not the model asked for (the paid
        pass would be refused there: better said before than after).
  paid  ``--confirm-spend`` required. Runs the plan's checks, then the calls,
        ``--draws`` per arm. A call is made only while the measured spend plus
        the next call's estimate stays under the bound. The report is written
        under ``--out-dir``, which must be gitignored, and opens with its
        provenance (#2353): the code, the arms, the resolved route, the
        command, the request count, the SDK versions, and the shape of the
        units — word counts, never a text.

The reading is ``move_author`` of the fallacy a draw files: ``speaker``,
``reported``, another stated value, or none (no detection that draw). One
draw is one observation; the dispatch reads the watched unit on three.

Exit codes: 0 run; 2 usage; 3 refused (bound, route, price); 4 nothing to
measure; 5 an arm failed.

Privacy: states are passed by path and read in memory; document text stays
in the child process and in nothing this prints. Labels are ``doc_A``… in
panel order, derived at run time — no document id is written in this file.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple
from urllib.parse import urlsplit

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = Path(__file__).resolve()
RESULTS_ROOT = REPO_ROOT / "argumentation_analysis" / "evaluation" / "results"

ARM_COMMAND = "_arm"
ARM_NAMES = ("a", "b")
ARM_A_REV = "b3c3aaa48"  # the one-shot ask before #3753
ARM_B_REV = "main"  # the one-shot ask of main once #3753 is merged
DEFAULT_MODEL = "claude-haiku-5-5"  # the recorded cycle's model
DEFAULT_DRAWS = 3
DEFAULT_BOUND_USD = 1.0
WATCHED = "doc_J"
WATCHED_RULE = "2 or more of 3 draws `reported` under arm b"
DEFAULT_OUT_DIR = RESULTS_ROOT / "panel_probes" / "move_author"

# The estimate errs high on purpose: French prose runs nearer 4 characters a
# token, and a one-shot reply is a few hundred.
CHARS_PER_TOKEN = 3
COMPLETION_TOKENS_PER_CALL = 600
CALL_TIMEOUT_S = 240.0
PHASE = "move_author_probe"
WALK_PATH = "fallacy_per_argument"
PACKAGE = "argumentation_analysis"
#: the distributions the arm's calls go through; a version is read, never named
SDK_DISTRIBUTIONS = ("semantic-kernel", "anthropic", "openai")

EXIT_OK, EXIT_USAGE, EXIT_REFUSED, EXIT_NOTHING, EXIT_ARM_FAILED = 0, 2, 3, 4, 5


# ---------------------------------------------------------------------------
# The selection, on a recorded state
# ---------------------------------------------------------------------------


def one_shot_signature(record: Dict[str, Any]) -> bool:
    """True when nothing says a guided call wrote ``record``.

    The walk's guided sites (leaf confirmation, interior confirm) set
    ``taxonomy_path`` from the node; the one-shot sets none. #3962 — the
    signature used to require no ``family`` too, and #3786 then gave the
    one-shot's records a family: on c25 the probe selected 0 of the 21
    records. ``taxonomy_path`` alone is the guided mark, measured there (3
    records carry it, all three guided).
    """
    return not record.get("taxonomy_path")


def stated_author_of(invoke_module: Any, state: Any, unit: str) -> Optional[str]:
    """#3747 — the unit's stated author as the ARM's production wrapper reads it.

    Read through the arm's own ``_stated_author_for_unit``, never retyped
    here: arm ``a`` predates the lever and holds no wrapper, and then the
    probe hands nothing — an arm whose prompt the probe built itself would no
    longer be the arm's prompt. ``state`` is the namespace the arm's wrappers
    read (its ``argument_provenance``).
    """
    wrapper = getattr(invoke_module, "_stated_author_for_unit", None)
    if wrapper is None:
        return None
    author = wrapper(state, unit)
    return author if isinstance(author, str) and author else None


def select_units(state: Dict[str, Any]) -> List[Dict[str, str]]:
    """The units in tension, in record order.

    A record of the per-unit walk, carrying the one-shot's signature, stored
    ``reported`` on a unit the extractor stated ``speaker``.
    """
    provenance = state.get("argument_provenance") or {}
    selected: List[Dict[str, str]] = []
    fallacies = state.get("identified_fallacies") or {}
    for name, record in sorted(fallacies.items()):
        if not isinstance(record, dict):
            continue
        paths = record.get("detection_paths")
        if not (isinstance(paths, list) and WALK_PATH in paths):
            continue
        if not one_shot_signature(record):
            continue
        if record.get("move_author") != "reported":
            continue
        unit = record.get("target_argument_id")
        if not isinstance(unit, str):
            continue
        stated = provenance.get(unit)
        author = stated.get("move_author") if isinstance(stated, dict) else None
        if author != "speaker":
            continue
        selected.append(
            {"record": name, "unit": unit, "stored": "reported", "stated": "speaker"}
        )
    return selected


def panel_docs(panel_file: Optional[Path], states_dir: Path) -> List[str]:
    """The documents to read, in panel order; ``[]`` when there is none."""
    if panel_file is not None:
        from scripts.dataset.panel_ids import parse_doc_ids

        return parse_doc_ids(None, str(panel_file)) or []
    prefix = "state_full_"
    return sorted(
        p.stem[len(prefix) :] for p in Path(states_dir).glob(f"{prefix}*.json")
    )


def label_of(index: int) -> str:
    """The opaque label of the ``index``-th document of the panel."""
    return "doc_" + chr(ord("A") + index)


def load_state(states_dir: Path, doc: str) -> Dict[str, Any]:
    data = json.loads(
        (Path(states_dir) / f"state_full_{doc}.json").read_text(encoding="utf-8")
    )
    inner = data.get("state")
    return inner if isinstance(inner, dict) else data


# ---------------------------------------------------------------------------
# The accounting and the refusals — pure, so they are witnessed without a key
# ---------------------------------------------------------------------------


def tokens_estimate(prompt_chars: int) -> int:
    return -(-prompt_chars // CHARS_PER_TOKEN)


def call_price(
    model: str, prompt_tokens: int, completion_tokens: int
) -> Optional[float]:
    """``None`` when the price table does not know the model."""
    # The package prints its environment report on import: it belongs on the
    # diagnostics stream, not on the report this script writes.
    with contextlib.redirect_stdout(sys.stderr):
        from argumentation_analysis.services.model_prices import price_tokens

    return price_tokens(model, prompt_tokens, completion_tokens)


def plan_calls(calls_per_unit: Sequence[int], draws: int) -> int:
    """The calls the paid pass makes: every unit's calls, every draw, both arms."""
    return sum(calls_per_unit) * draws * len(ARM_NAMES)


def bound_refusal(estimate: Optional[float], bound: float) -> Optional[str]:
    """Why the estimate cannot be let through, or ``None``."""
    if estimate is None:
        return "the model is not in the price table: the cost bound cannot be checked"
    if estimate > bound:
        return f"the estimate ({estimate:.3f} $) exceeds the cost bound ({bound:.3f} $)"
    return None


def _index(units: Sequence[Dict[str, Any]], field: str) -> Dict[str, str]:
    return {unit["key"]: unit[field] for unit in units}


def arms_refusal(arm_a: Dict[str, Any], arm_b: Dict[str, Any]) -> Optional[str]:
    """Why the two arms cannot be compared, or ``None``.

    Same units and same inputs on both sides, and at least one prompt that
    differs: a pair that sends the model the same words measures nothing but
    the model's own spread.
    """
    units_a = arm_a.get("units") or []
    units_b = arm_b.get("units") or []
    if not units_a:
        return "no unit in tension in the recorded states: nothing to measure"
    keys_a = [unit["key"] for unit in units_a]
    keys_b = [unit["key"] for unit in units_b]
    if keys_a != keys_b:
        return f"the arms do not read the same units (a: {keys_a}; b: {keys_b})"
    for field, what in (("inputs_sha", "statements and frame"),):
        differ = sorted(
            k
            for k, v in _index(units_a, field).items()
            if _index(units_b, field).get(k) != v
        )
        if differ:
            return f"the arms do not build the same {what} on: {differ}"
    same = sorted(
        k
        for k, v in _index(units_a, "prompt_sha").items()
        if _index(units_b, "prompt_sha").get(k) == v
    )
    if len(same) == len(keys_a):
        return (
            "the two arms build the SAME prompt on every unit "
            f"(a = {arm_a.get('rev')}, b = {arm_b.get('rev')}): nothing to measure. "
            "Arm b must carry #3753 — merge it first, or name its branch with --arm-b."
        )
    return None


def tally(draws: Sequence[Dict[str, Any]]) -> Dict[str, int]:
    """How many draws answered each author; ``none`` is a draw without a detection."""
    counts = {"speaker": 0, "reported": 0, "other": 0, "none": 0}
    for draw in draws:
        author = draw.get("move_author")
        if author in ("speaker", "reported"):
            counts[author] += 1
        elif author:
            counts["other"] += 1
        else:
            counts["none"] += 1
    return counts


def read_one_shot(raw: str) -> Dict[str, Any]:
    """What one one-shot run answered: the outcome and the move's author."""
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError):
        return {"outcome": "unparsable", "move_author": None}
    if not isinstance(parsed, dict):
        return {"outcome": "unparsable", "move_author": None}
    fallacies = parsed.get("fallacies")
    if isinstance(fallacies, list) and fallacies and isinstance(fallacies[0], dict):
        first = fallacies[0]
        return {
            "outcome": "detection",
            "move_author": first.get("move_author") or None,
            "move_author_label": first.get("move_author_label") or None,
            "fallacy_type": first.get("fallacy_type") or first.get("type") or None,
            "confidence": first.get("confidence"),
        }
    if parsed.get("error"):
        return {"outcome": "error", "move_author": None}
    return {
        "outcome": str(parsed.get("exploration_method") or "no_detection"),
        "move_author": None,
    }


def _sha(value: Any) -> str:
    text = (
        value
        if isinstance(value, str)
        else json.dumps(value, ensure_ascii=False, sort_keys=True)
    )
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


USAGE_KEYS = (
    "calls",
    "calls_without_usage",
    "prompt_tokens",
    "completion_tokens",
    "cost_usd",
)


def usage_totals(stats: Dict[str, Any]) -> Dict[str, float]:
    """The live spend over every phase, summed: a dict under ``USAGE_KEYS``.

    Summed over all phases on purpose: the arm's plugin may name its own phase
    around a call, and a delta taken on one phase name would then read zero.
    """
    totals: Dict[str, float] = {key: 0.0 for key in USAGE_KEYS}
    for phase in stats.values():
        if not isinstance(phase, dict):
            continue
        totals["calls"] += float(phase.get("calls") or 0)
        totals["calls_without_usage"] += float(phase.get("calls_without_usage") or 0)
        totals["prompt_tokens"] += float(phase.get("prompt_tokens") or 0)
        totals["completion_tokens"] += float(phase.get("completion_tokens") or 0)
    cost = stats.get("computed_cost_usd")
    totals["cost_usd"] = float(cost) if cost is not None else 0.0
    return totals


def usage_delta(before: Dict[str, float], after: Dict[str, float]) -> Dict[str, float]:
    """What one draw cost: the difference of two totals."""
    return {key: after[key] - before[key] for key in USAGE_KEYS}


def requests_of(arms: Dict[str, Dict[str, Any]]) -> int:
    """The LLM requests the arms made, counted on the accounting — never on the plan."""
    return sum(
        int(usage_totals(arm.get("usage") or {})["calls"]) for arm in arms.values()
    )


# ---------------------------------------------------------------------------
# The route and the provenance (#2353): named, never quoted
# ---------------------------------------------------------------------------


def route_name(base_url: str) -> str:
    """A route's name: the host of its base URL. Never a path, a query, user info."""
    return (urlsplit(base_url).hostname or "").lower() or "no-host"


def route_refusal(route: Optional[Dict[str, str]], model: str) -> Optional[str]:
    """Why a paid pass cannot run on this route, or ``None`` when it can."""
    if route is None:
        return (
            f"no LLM route for {model!r}: the paid pass needs ANTHROPIC_API_KEY + "
            "the named model, read from the environment or the checkout's .env"
        )
    if route.get("model") != model:
        return (
            f"the route answers as {route.get('model')!r}, the probe asks for {model!r}"
        )
    return None


def read_route() -> Optional[Dict[str, str]]:
    """The seat's resolved chat route, through the package's one resolver (#2352).

    ``{"provider", "model"}``, or ``None`` when no key is configured. The key
    is read here and leaves this function nowhere. The resolver raises when a
    model is named without its key (#2322): that is a route this seat has not.
    """
    from argumentation_analysis.core.llm_service import resolve_chat_endpoint

    try:
        api_key, base_url, model_id = resolve_chat_endpoint()
    except ValueError:
        return None
    if not api_key:
        return None
    return {"provider": route_name(base_url), "model": model_id}


def sdk_versions() -> Dict[str, str]:
    """The versions of the SDKs installed; an absent one is absent, never a guess."""
    from importlib import metadata

    versions: Dict[str, str] = {}
    for name in SDK_DISTRIBUTIONS:
        try:
            versions[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            continue
    return versions


# ---------------------------------------------------------------------------
# The arm: a child process on one revision's package
# ---------------------------------------------------------------------------


class Refused(Exception):
    """The run stops before a call, and says why; ``details`` goes to the result."""

    def __init__(self, message: str, details: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(message)
        self.details = details or {}


class _Answer:
    """What the plugin reads through ``str(response)``."""

    def __init__(self, text: str) -> None:
        self._text = text

    def __str__(self) -> str:
        return self._text

    __repr__ = __str__


class _Seam:
    """Holds the model's seat in the plan: records the prompt, answers canned."""

    service_id = "probe-stub"
    ai_model_id = "probe-stub"

    def __init__(self, answer: Dict[str, Any]) -> None:
        self.answer = answer
        self.prompts: List[str] = []

    async def get_chat_message_content(
        self, chat_history: Any, settings: Any = None, kernel: Any = None, **_: Any
    ) -> Any:
        self.prompts.append(str(chat_history.messages[-1].content))
        return _Answer(json.dumps(self.answer, ensure_ascii=False))


def _canned(state: Dict[str, Any], picked: Dict[str, str]) -> Dict[str, Any]:
    """A reply carrying the recorded fallacy's name: the plan's positive control."""
    record = (state.get("identified_fallacies") or {}).get(picked["record"]) or {}
    return {
        "fallacy_name": str(record.get("type") or ""),
        "taxonomy_pk": "",
        "explanation": "plan",
        "confidence": record.get("confidence"),
        "move_author": "reported",
        "move_author_label": "plan",
    }


def _taxonomy_path(invoke_module: Any) -> str:
    """Where production reads the taxonomy: the arm's own package."""
    return str(
        Path(invoke_module.__file__).resolve().parents[1]
        / "data"
        / "argumentum_fallacies_taxonomy.csv"
    )


def arm_isolation(tree: Path) -> Dict[str, List[str]]:
    """Where the loaded modules came from: the arm's strays, the checkout's packages.

    A seat with an editable install holds a meta-path finder that answers, for
    any direct child of the package it maps, the checkout's own file — whatever
    the parent package's path says. A child present in the arm wins; one absent
    from it is read from the working tree without a word. So the arm is checked
    after its imports, module by module: one module of the package read from
    outside the arm's tree is a refusal, not a detail. The other top-level
    packages of the checkout are not in the archive: the ones the arm reads are
    reported, so the report says what the arm did not carry.
    """
    root = tree.resolve()
    stray: List[str] = []
    outside: Set[str] = set()
    for name, module in list(sys.modules.items()):
        file = getattr(module, "__file__", None)
        if not file:
            continue
        resolved = Path(file).resolve()
        try:
            resolved.relative_to(REPO_ROOT)
        except ValueError:
            continue  # a library of the environment, not this checkout's
        try:
            resolved.relative_to(root)
        except ValueError:
            if name == PACKAGE or name.startswith(PACKAGE + "."):
                stray.append(f"{name} <- {resolved.parent}")
            else:
                outside.add(name.split(".", 1)[0])
    return {"strays": sorted(stray), "checkout_packages": sorted(outside)}


def check_arm_isolation(tree: Path) -> Dict[str, List[str]]:
    census = arm_isolation(tree)
    if census["strays"]:
        shown = "; ".join(census["strays"][:6])
        raise Refused(
            f"the arm read {len(census['strays'])} module(s) of {PACKAGE} from outside "
            f"its tree — an editable install answers with the checkout's: {shown}",
            details={"isolation": census},
        )
    return census


async def _run_arm(args: argparse.Namespace) -> Dict[str, Any]:
    """The child's work, on the arm's package. Never imported in a test process."""
    tree = args.tree.resolve()
    if not (tree / PACKAGE / "__init__.py").is_file():
        raise Refused(f"{tree} holds no {PACKAGE} package")
    cache_mode = os.environ.get("LLM_CACHE_MODE", "off").lower()
    if args.mode == "live" and cache_mode != "off":
        raise Refused(
            f"LLM_CACHE_MODE is {cache_mode!r}: a draw read from a cassette is not a draw. Unset it."
        )
    # The arm's package first; this checkout only for its keyless id parser.
    sys.path.insert(0, str(tree))
    sys.path.insert(1, str(REPO_ROOT))

    from argumentation_analysis.orchestration import invoke_callables as ic
    from argumentation_analysis.plugins.fallacy_workflow_plugin import (
        FallacyWorkflowPlugin,
    )
    from argumentation_analysis.services.llm_cache import get_cache_mode
    from semantic_kernel.kernel import Kernel

    if get_cache_mode() != "off":
        raise Refused("the LLM cache is not off: the draws would not be live calls")
    isolation = check_arm_isolation(tree)

    # The seat's route, read through the package's one resolver: the header
    # names it, the paid pass is refused without the model asked for.
    route = read_route()
    service: Any = None
    model = args.model
    if args.mode == "live":
        from argumentation_analysis.core.llm_service import create_llm_service

        why = route_refusal(route, args.model)
        if why:
            raise Refused(why)
        service = create_llm_service(
            service_id="fallacy_widenet_perarg", force_authentic=True
        )
        if getattr(service, "mode", "off") != "off":
            raise Refused(
                "the service holds a cassette: the draws would not be live calls"
            )
        model = str(getattr(service, "ai_model_id", None) or args.model)

    docs = panel_docs(args.panel_file, args.states_dir)
    if not docs:
        raise Refused("no document to read: empty panel and no recorded state")
    plan_units: List[Dict[str, Any]] = []
    held: Dict[str, Dict[str, Any]] = {}
    for index, doc in enumerate(docs):
        path = args.states_dir / f"state_full_{doc}.json"
        if not path.is_file():
            raise Refused(
                f"panel item {index} has no recorded state in {args.states_dir}"
            )
        state = load_state(args.states_dir, doc)
        label = label_of(index)
        arguments = state.get("identified_arguments") or {}
        for picked in select_units(state):
            unit = picked["unit"]
            text = str(arguments.get(unit) or "").strip()
            if not text:
                raise Refused(f"{label} {unit}: the recorded state holds no unit text")
            namespace = SimpleNamespace(**state)
            # Production's own wrappers (#3416 statements, #3428 frame): the
            # walk's caller computes both from the recorded state.
            statements = ic._document_statements_for_unit(namespace, unit, text)
            frame = ic._document_frame_for_unit(namespace, unit, text)
            # #3747 — and the unit's stated author, when the arm's package
            # carries the lever: handed exactly as production hands it, so
            # arm b builds production's prompt; arm a is handed nothing.
            stated = stated_author_of(ic, namespace, unit)
            key = f"{label}/{unit}"
            # The seam holds the typed seat of a chat service: the plugin
            # reads it through ``get_chat_message_content`` and ``str()`` only.
            seam: Any = _Seam(_canned(state, picked))
            kernel = Kernel()
            kernel.add_service(seam)
            plugin = FallacyWorkflowPlugin(
                master_kernel=kernel,
                llm_service=seam,
                taxonomy_file_path=_taxonomy_path(ic),
            )
            raw = await plugin.run_guided_analysis(
                argument_text=text,
                document_statements=statements,
                document_frame=frame,
                use_one_shot=True,
                allow_no_proposition=True,
                # #3747 — only when the arm holds the lever: arm a's plugin
                # takes no such keyword, and must be asked its own prompt.
                **({"stated_author": stated} if stated else {}),
            )
            read = read_one_shot(raw)
            plan_units.append(
                {
                    "key": key,
                    "doc": label,
                    "unit": unit,
                    "record": picked["record"],
                    "chars": len(text),
                    "words": len(text.split()),  # the shape, never the text
                    "calls": len(seam.prompts),
                    "prompt_chars": sum(len(p) for p in seam.prompts),
                    "prompt_sha": _sha("\n".join(seam.prompts)),
                    # The inputs are what the arm read of the DOCUMENT; the
                    # stated author (#3747) is part of the ask, and the two
                    # arms' asks differ by design — not an input mismatch.
                    "inputs_sha": _sha([statements, frame]),
                    "stated_author": stated,
                    "reader_control": read.get("move_author"),
                }
            )
            held[key] = {
                "text": text,
                "statements": statements,
                "frame": frame,
                "stated": stated,
                "picked": picked,
            }
    result: Dict[str, Any] = {
        "arm": args.arm,
        "mode": args.mode,
        "units": plan_units,
        "model": model,
        "isolation": check_arm_isolation(tree),
        # What the report's provenance names (#2353): versions, the route by
        # host and model, the labels read — counts and names, never a text.
        "python": sys.version.split()[0],
        "sdk": sdk_versions(),
        "route": route,
        "documents": [label_of(index) for index in range(len(docs))],
    }
    if args.mode != "live":
        return result

    from argumentation_analysis.services.llm_cache import (
        get_cache_stats,
        get_usage_stats,
        llm_usage_phase,
        reset_cache_stats,
        reset_usage_stats,
    )

    reset_usage_stats()
    reset_cache_stats()
    live_units: List[Dict[str, Any]] = []
    stopped: Optional[str] = None
    for planned in plan_units:
        entry = dict(planned)
        entry["draws"] = []
        inputs = held[planned["key"]]
        for draw in range(1, args.draws + 1):
            spent = usage_totals(get_usage_stats())["cost_usd"]
            next_cost = call_price(
                model,
                tokens_estimate(planned["prompt_chars"]),
                COMPLETION_TOKENS_PER_CALL,
            )
            if next_cost is None:
                stopped = (
                    f"{model} is not in the price table: the spend cannot be bounded"
                )
                break
            if args.budget_usd is not None and spent + next_cost > args.budget_usd:
                stopped = (
                    f"the bound: {spent:.4f} $ measured, the next call is estimated "
                    f"{next_cost:.4f} $, budget {args.budget_usd:.3f} $"
                )
                break
            kernel = Kernel()
            kernel.add_service(service)
            plugin = FallacyWorkflowPlugin(
                master_kernel=kernel,
                llm_service=service,
                taxonomy_file_path=_taxonomy_path(ic),
            )
            reading: Dict[str, Any] = {"outcome": "not_run", "move_author": None}
            started = time.time()
            before = usage_totals(get_usage_stats())
            with llm_usage_phase(PHASE):
                try:
                    raw = await asyncio.wait_for(
                        plugin.run_guided_analysis(
                            argument_text=inputs["text"],
                            document_statements=inputs["statements"],
                            document_frame=inputs["frame"],
                            use_one_shot=True,
                            allow_no_proposition=True,
                            # #3747 — the same ask the plan measured.
                            **(
                                {"stated_author": inputs["stated"]}
                                if inputs["stated"]
                                else {}
                            ),
                        ),
                        timeout=CALL_TIMEOUT_S,
                    )
                except asyncio.TimeoutError:
                    reading = {"outcome": "timeout", "move_author": None}
                except (
                    Exception
                ) as exc:  # noqa: BLE001 — a failed call is a recorded outcome
                    reading = {
                        "outcome": "error",
                        "move_author": None,
                        "error": type(exc).__name__,
                    }
                else:
                    reading = read_one_shot(raw)
            seconds = time.time() - started
            after = usage_totals(get_usage_stats())
            delta = usage_delta(before, after)
            reading.update(
                {
                    "draw": draw,
                    "seconds": round(seconds, 1),
                    "calls": int(delta["calls"]),
                    "prompt_tokens": int(delta["prompt_tokens"]),
                    "completion_tokens": int(delta["completion_tokens"]),
                    "cost_usd": round(delta["cost_usd"], 6),
                }
            )
            entry["draws"].append(reading)
            print(
                "draw",
                args.arm,
                planned["key"],
                draw,
                reading.get("outcome"),
                reading.get("move_author"),
                reading.get("calls"),
                reading.get("cost_usd"),
                flush=True,
            )
            if delta["calls"] != planned["calls"]:
                stopped = (
                    f"{planned['key']} draw {draw}: {int(delta['calls'])} live call(s) "
                    f"for a draw planned as {planned['calls']} — the estimate does not hold"
                )
                break
            if delta["calls_without_usage"]:
                stopped = (
                    f"{planned['key']} draw {draw}: a call reported no usage — "
                    "the spend can no longer be measured"
                )
                break
        live_units.append(entry)
        if stopped:
            break
    result["units"] = live_units
    result["stopped"] = stopped
    result["usage"] = get_usage_stats()
    result["cache_stats"] = get_cache_stats()
    result["isolation"] = check_arm_isolation(tree)
    return result


def cmd_arm(argv: Optional[Sequence[str]] = None) -> int:
    """The child's entry: one arm, plan or live; the result is a JSON file."""
    parser = argparse.ArgumentParser(
        prog=f"{SCRIPT.name} {ARM_COMMAND}", allow_abbrev=False
    )
    parser.add_argument("--mode", choices=("plan", "live"), required=True)
    parser.add_argument("--arm", choices=ARM_NAMES, required=True)
    parser.add_argument("--tree", type=Path, required=True)
    parser.add_argument("--states-dir", type=Path, required=True)
    parser.add_argument("--panel-file", type=Path, default=None)
    parser.add_argument("--result", type=Path, required=True)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--draws", type=int, default=DEFAULT_DRAWS)
    parser.add_argument("--budget-usd", type=float, default=None)
    args = parser.parse_args(argv)
    result: Dict[str, Any] = {"error": None, "refused": None}
    code = EXIT_OK
    try:
        result.update(asyncio.run(_run_arm(args)))
    except Refused as exc:
        result["refused"] = str(exc)
        result.update(exc.details)
        code = EXIT_REFUSED
    except Exception as exc:  # noqa: BLE001 — reported to the parent, never silent
        result["error"] = f"{type(exc).__name__}: {exc}"
        code = EXIT_ARM_FAILED
    args.result.parent.mkdir(parents=True, exist_ok=True)
    args.result.write_text(
        json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    return code


# ---------------------------------------------------------------------------
# The parent
# ---------------------------------------------------------------------------


def resolve_rev(rev: str) -> str:
    """The full sha of ``rev``, or a refusal naming it."""
    probe = subprocess.run(
        ["git", "rev-parse", "--verify", f"{rev}^{{commit}}"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
    )
    if probe.returncode != 0:
        raise Refused(f"{rev!r} is not a commit of this repository")
    return probe.stdout.strip()


def materialise(rev: str, dest: Path) -> str:
    """``git archive`` of the package at ``rev`` into ``dest``; the full sha."""
    full = resolve_rev(rev)
    archive = subprocess.run(
        ["git", "archive", "--format=tar", full, PACKAGE],
        cwd=REPO_ROOT,
        capture_output=True,
        check=True,
    ).stdout
    dest.mkdir(parents=True, exist_ok=True)
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        for member in tar.getmembers():
            parts = Path(member.name).parts
            if (
                not parts
                or parts[0] != PACKAGE
                or ".." in parts
                or member.name.startswith(("/", "\\"))
            ):
                raise Refused(
                    f"unexpected member in the archive of {full[:9]}: {member.name!r}"
                )
            try:
                tar.extract(member, dest, filter="data")
            except TypeError:  # Python without extraction filters
                tar.extract(member, dest)
    return full


def clear_arm(dest: Path) -> None:
    """Remove a previous materialisation — only the one this script made."""
    marker = dest / PACKAGE / "__init__.py"
    if dest.is_dir() and marker.is_file() and not (dest / ".git").exists():
        shutil.rmtree(dest)


def child_env(model: str) -> Dict[str, str]:
    """The child's environment. The cache mode is NOT forced: a seat set on a
    cassette is refused by the child, never flipped to live calls in silence."""
    env = dict(os.environ)
    env.pop("PYTHONPATH", None)  # the arm's package comes first, and only
    env["ANTHROPIC_CHAT_MODEL_ID"] = model
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    return env


def run_arm(
    mode: str,
    arm: str,
    tree: Path,
    args: argparse.Namespace,
    budget: Optional[float] = None,
    folder: Optional[Path] = None,
) -> Dict[str, Any]:
    """One arm in a child process; its result file, or the error file it wrote."""
    folder = folder if folder is not None else args.out_dir
    result_path = folder / f"{mode}_{arm}.json"
    log_path = folder / f"{mode}_{arm}.log"
    folder.mkdir(parents=True, exist_ok=True)
    command = [
        sys.executable,
        str(SCRIPT),
        ARM_COMMAND,
        "--mode",
        mode,
        "--arm",
        arm,
        "--tree",
        str(tree),
        "--states-dir",
        str(args.states_dir),
        "--result",
        str(result_path),
        "--model",
        args.model,
    ]
    if args.panel_file is not None:
        command += ["--panel-file", str(args.panel_file)]
    if mode == "live":
        command += ["--draws", str(args.draws)]
        if budget is not None:
            command += ["--budget-usd", repr(budget)]
    proc = subprocess.run(
        command, cwd=REPO_ROOT, env=child_env(args.model), capture_output=True
    )
    # The child's stderr carries the arm's logs — masked key fragments and
    # unit text among them: it goes to the gitignored out-dir, never to stdout.
    log_path.write_bytes(proc.stdout + proc.stderr)
    if mode == "live" and proc.stdout:
        # The draws' progress (opaque labels only) is echoed on diagnostics.
        sys.stderr.write(proc.stdout.decode("utf-8", "replace"))
    if not result_path.is_file():
        return {
            "error": f"the arm wrote no result (exit {proc.returncode}); see {log_path.name}",
            "units": [],
        }
    payload: Dict[str, Any] = json.loads(result_path.read_text(encoding="utf-8"))
    return payload


def _refusal_of(arm: Dict[str, Any], name: str) -> Optional[str]:
    if arm.get("refused"):
        return f"arm {name} refused: {arm['refused']}"
    if arm.get("error"):
        return f"arm {name} failed: {arm['error']}"
    return None


def prepare(
    args: argparse.Namespace,
) -> Tuple[Dict[str, Dict[str, Any]], Optional[str], int]:
    """Both arms materialised and planned; a refusal with its exit code, or none."""
    from scripts.panel import _common as c

    try:
        c.ensure_gitignored(args.out_dir)
    except c.OutputRefused as exc:
        return {}, str(exc), EXIT_REFUSED
    args.out_dir.mkdir(parents=True, exist_ok=True)
    arms: Dict[str, Dict[str, Any]] = {}
    for arm, rev in zip(ARM_NAMES, (args.arm_a, args.arm_b)):
        tree = args.out_dir / "arms" / arm
        clear_arm(tree)
        try:
            arms[arm] = {"rev": materialise(rev, tree), "asked": rev}
            arms[arm].update(run_arm("plan", arm, tree, args))
        except Refused as exc:
            return arms, str(exc), EXIT_REFUSED
        finally:
            clear_arm(tree)
        failure = _refusal_of(arms[arm], arm)
        if failure:
            return arms, failure, EXIT_ARM_FAILED
    why = arms_refusal(arms["a"], arms["b"])
    if why:
        return arms, why, EXIT_NOTHING
    for arm in ARM_NAMES:
        controls = [u["reader_control"] for u in arms[arm]["units"]]
        if any(value != "reported" for value in controls):
            return (
                arms,
                f"arm {arm} does not read the stubbed `reported` on every unit: {controls}",
                EXIT_ARM_FAILED,
            )
    return arms, None, EXIT_OK


def estimate(
    arms: Dict[str, Dict[str, Any]], draws: int, model: str
) -> Tuple[Optional[float], int, int]:
    """The estimate of the paid pass, the calls, the estimated prompt tokens."""
    total: Optional[float] = 0.0
    prompt_tokens = 0
    calls = 0
    for arm in ARM_NAMES:
        for unit in arms[arm]["units"]:
            tokens = tokens_estimate(unit["prompt_chars"])
            price = call_price(model, tokens, COMPLETION_TOKENS_PER_CALL)
            total = (
                None
                if price is None or total is None
                else total + price * unit["calls"] * draws
            )
            prompt_tokens += tokens * unit["calls"] * draws
            calls += unit["calls"] * draws
    return total, calls, prompt_tokens


def _counts(draws: Sequence[Dict[str, Any]]) -> str:
    counts = tally(draws)
    return ", ".join(f"{name} {count}" for name, count in counts.items() if count)


def _git(root: Path, *query: str) -> Optional[str]:
    """One git query in ``root``: its output, or ``None`` when git cannot answer."""
    try:
        done = subprocess.run(
            ["git", "-C", str(root), *query],
            capture_output=True,
            text=True,
            check=True,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip()


def provenance(
    args: argparse.Namespace,
    arms: Dict[str, Dict[str, Any]],
    tokens: Sequence[str],
    root: Optional[Path] = None,
) -> Dict[str, Any]:
    """The header #2353 requires: which code, which arms, which route, which command.

    Paths, shas, versions and counts — nothing corpus-derived, so a report
    stays quotable on a GitHub-indexed surface. A unit is named by its word
    and character counts. ``root`` is the checkout to read; this one by default.
    """
    root = REPO_ROOT if root is None else root
    first: Dict[str, Any] = arms.get("a") or {}
    status = _git(root, "status", "--porcelain")
    shapes = [
        {key: unit.get(key) for key in ("key", "record", "words", "chars", "calls")}
        for unit in first.get("units") or []
    ]
    return {
        "instrument": "paired one-shot probe: whose move a detection is, two asks",
        "command": ["python", f"scripts/panel/{SCRIPT.name}", *tokens],
        "code": {
            "root": str(root),
            "head": _git(root, "rev-parse", "HEAD"),
            "dirty": None if status is None else bool(status),
            "instrument_sha256": hashlib.sha256(SCRIPT.read_bytes()).hexdigest(),
            "executable": sys.executable,
        },
        "arms": {
            arm: {
                "asked": (arms.get(arm) or {}).get("asked"),
                "rev": (arms.get(arm) or {}).get("rev"),
            }
            for arm in ARM_NAMES
        },
        "route": {
            "states_dir": str(args.states_dir),
            "panel_file": None if args.panel_file is None else str(args.panel_file),
            "documents": first.get("documents"),
            "model_asked": args.model,
            "resolved": first.get("route"),
        },
        "python": first.get("python") or sys.version.split()[0],
        "sdk": first.get("sdk") or {},
        "llm_requests": requests_of(arms),
        "units": "word and character counts, never text",
        "unit_shapes": shapes,
    }


def provenance_line(header: Dict[str, Any]) -> str:
    """The header as one line, for what is read on a terminal before anything else."""
    code = header["code"]
    route = header["route"]["resolved"] or {}
    where = (
        f"{route.get('provider')} answers as {route.get('model')}"
        if route
        else "no route configured"
    )
    return (
        f"provenance: HEAD {(code['head'] or 'none')[:9]} "
        f"({'dirty' if code['dirty'] else 'clean'}), "
        f"instrument {code['instrument_sha256'][:12]}, python {header['python']}, "
        f"{', '.join(f'{name} {v}' for name, v in header['sdk'].items()) or 'no SDK read'}, "
        f"arms {' / '.join(str((header['arms'][arm]['rev'] or 'none')[:9]) for arm in ARM_NAMES)}, "
        f"{where}, {header['llm_requests']} LLM request(s), "
        f"{len(header['route']['documents'] or [])} document(s), "
        f"{len(header['unit_shapes'])} unit(s) by word counts only"
    )


def report_document(
    args: argparse.Namespace, arms: Dict[str, Dict[str, Any]], header: Dict[str, Any]
) -> Dict[str, Any]:
    """What ``report.json`` holds: the provenance first, then the reading."""
    # Each arm's child counts its own spend from zero: the pass spent the sum.
    measured = [
        (arm.get("usage") or {}).get("computed_cost_usd") for arm in arms.values()
    ]
    return {
        "provenance": header,
        "model": args.model,
        "draws": args.draws,
        "bound_usd": args.max_cost_usd,
        "llm_requests": header["llm_requests"],
        "measured_spend_usd": (
            None if any(value is None for value in measured) else sum(measured)
        ),
        "arms": arms,
    }


def report(arms: Dict[str, Dict[str, Any]], args: argparse.Namespace) -> int:
    """Print the paired reading; 0. The report file is written by ``cmd_paid``."""
    by_key = {
        arm: {unit["key"]: unit for unit in arms[arm]["units"]} for arm in ARM_NAMES
    }
    print(
        f"readings ({args.draws} draws a unit; a = {arms['a']['rev'][:9]}, b = {arms['b']['rev'][:9]}):"
    )
    for key in by_key["a"]:
        line = []
        for arm in ARM_NAMES:
            line.append(f"{arm}: {_counts(by_key[arm][key]['draws'])}")
        stored = by_key["a"][key]["record"]
        print(f"  {key:<14} {' | '.join(line)}   (recorded: {stored})")
    watched = [
        (key, unit)
        for key, unit in by_key["b"].items()
        if key.split("/")[0] == args.watch
    ]
    if len(watched) != 1:
        print(f"watched {args.watch}: {len(watched)} unit(s) — the rule is read on one")
        return EXIT_OK
    key, unit = watched[0]
    count = tally(unit["draws"])["reported"]
    draws = len(unit["draws"])
    holds = draws == DEFAULT_DRAWS and count >= 2
    print(
        f"watched {key}: `reported` on {count} of {draws} draws under arm b — "
        f"the dispatch's rule ({WATCHED_RULE}) "
        + (
            "holds"
            if holds
            else (
                "does not hold"
                if draws == DEFAULT_DRAWS
                else "is not readable on these draws"
            )
        )
    )
    return EXIT_OK


def paid_command(args: argparse.Namespace) -> str:
    """The paid pass, as this seat's paths were given: nothing of this seat's own."""

    def given(name: str, value: Any, default: Any) -> List[str]:
        return (
            []
            if value == default
            else [
                f"{name} {Path(value).as_posix() if isinstance(value, Path) else value}"
            ]
        )

    parts = (
        [
            f"python scripts/panel/{SCRIPT.name} paid",
            f"--states-dir {args.states_dir.as_posix()}",
        ]
        + (
            []
            if args.panel_file is None
            else [f"--panel-file {args.panel_file.as_posix()}"]
        )
        + given("--out-dir", args.out_dir, DEFAULT_OUT_DIR)
        + given("--arm-a", args.arm_a, ARM_A_REV)
        + given("--arm-b", args.arm_b, ARM_B_REV)
        + given("--model", args.model, DEFAULT_MODEL)
        + given("--draws", args.draws, DEFAULT_DRAWS)
        + given("--max-cost-usd", args.max_cost_usd, DEFAULT_BOUND_USD)
        + ["--confirm-spend"]
    )
    return " \\\n        ".join(parts)


def cmd_plan(args: argparse.Namespace, tokens: Sequence[str]) -> int:
    arms, why, code = prepare(args)
    if why:
        print(f"REFUSED — {why}")
        return code
    # The render opens with what produced it (#2353).
    print(provenance_line(provenance(args, arms, tokens)))
    total, calls, prompt_tokens = estimate(arms, args.draws, args.model)
    print(
        f"units in tension: {len(arms['a']['units'])} — {[u['key'] for u in arms['a']['units']]}"
    )
    print(
        f"arms: a = {arms['a']['rev']} ({args.arm_a}); b = {arms['b']['rev']} ({args.arm_b})"
    )
    same = [
        u["key"]
        for u in arms["a"]["units"]
        if any(
            v["key"] == u["key"] and v["prompt_sha"] == u["prompt_sha"]
            for v in arms["b"]["units"]
        )
    ]
    print(
        f"prompts differing between the arms: {len(arms['a']['units']) - len(same)} of {len(arms['a']['units'])}"
    )
    print(
        f"reader control: the stubbed `reported` is read on "
        f"{sum(u['reader_control'] == 'reported' for u in arms['a']['units'])} of {len(arms['a']['units'])} units (a), "
        f"{sum(u['reader_control'] == 'reported' for u in arms['b']['units'])} of {len(arms['b']['units'])} (b)"
    )
    print(
        f"calls planned: {calls} = {sum(u['calls'] for u in arms['a']['units'] + arms['b']['units'])} "
        f"unit-calls x {args.draws} draws"
    )
    print(
        f"prompt tokens estimated: {prompt_tokens} ({CHARS_PER_TOKEN} characters a token, the high side); "
        f"completion {COMPLETION_TOKENS_PER_CALL} tokens a call"
    )
    why = bound_refusal(total, args.max_cost_usd)
    print(
        "cost bound: "
        + (
            f"{total:.3f} $ estimated, bound {args.max_cost_usd:.3f} $"
            if total is not None
            else "not estimable"
        )
    )
    if why:
        print(f"REFUSED — {why}")
        return EXIT_REFUSED
    # The seat's route, said now: the paid pass is refused on the same ground.
    why = route_refusal((arms.get("a") or {}).get("route"), args.model)
    if why:
        print(f"REFUSED — {why}")
        return EXIT_REFUSED
    print("READY — the paid pass is the coordinator's to launch:")
    print("    " + paid_command(args))
    return EXIT_OK


def cmd_paid(args: argparse.Namespace, tokens: Sequence[str]) -> int:
    if not args.confirm_spend:
        print("REFUSED — the calls cost money: pass --confirm-spend", file=sys.stderr)
        return EXIT_USAGE
    arms, why, code = prepare(args)
    if why:
        print(f"REFUSED — {why}")
        return code
    total, _calls, _tokens = estimate(arms, args.draws, args.model)
    why = bound_refusal(total, args.max_cost_usd)
    if why:
        print(f"REFUSED — {why}")
        return EXIT_REFUSED
    why = route_refusal((arms.get("a") or {}).get("route"), args.model)
    if why:
        print(f"REFUSED — {why}")
        return EXIT_REFUSED
    # A paid measurement is never overwritten: each pass keeps its own folder.
    run_dir = args.out_dir / time.strftime("paid_%Y%m%dT%H%M%SZ", time.gmtime())
    # Each arm's child counts its own spend from zero: the pass spent the sum.
    spent: List[Optional[float]] = []
    live: Dict[str, Dict[str, Any]] = {}
    for arm, rev in zip(ARM_NAMES, (args.arm_a, args.arm_b)):
        tree = args.out_dir / "arms" / arm
        so_far = sum(value for value in spent if value is not None)
        clear_arm(tree)
        try:
            live[arm] = {"rev": materialise(rev, tree), "asked": rev}
            live[arm].update(
                run_arm(
                    "live",
                    arm,
                    tree,
                    args,
                    budget=args.max_cost_usd - so_far,
                    folder=run_dir,
                )
            )
        except Refused as exc:
            print(f"STOPPED — {exc}")
            return EXIT_REFUSED
        finally:
            clear_arm(tree)
        failure = _refusal_of(live[arm], arm)
        if failure:
            print(f"STOPPED — {failure}")
            return EXIT_ARM_FAILED
        cache = live[arm].get("cache_stats") or {}
        if cache.get("hit") or cache.get("miss_replay"):
            print(
                f"STOPPED — arm {arm} was not on live calls (hit={cache.get('hit')}, "
                f"miss_replay={cache.get('miss_replay')}): a replayed reply is not a draw"
            )
            return EXIT_REFUSED
        draws_made = sum(len(unit.get("draws") or []) for unit in live[arm]["units"])
        if cache.get("live") != draws_made:
            print(
                f"STOPPED — arm {arm}: {cache.get('live')} live call(s) for {draws_made} draw(s) — "
                "the accounting and the readings disagree"
            )
            return EXIT_REFUSED
        spent.append((live[arm].get("usage") or {}).get("computed_cost_usd"))
    document = report_document(args, live, provenance(args, live, tokens))
    report_path = run_dir / "report.json"
    report_path.write_text(
        json.dumps(document, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    for arm in ARM_NAMES:
        if live[arm].get("stopped"):
            print(f"arm {arm} stopped before the end — {live[arm]['stopped']}")
    print(provenance_line(document["provenance"]))
    measured = document["measured_spend_usd"]
    print(
        "measured spend: "
        + ("not measured" if measured is None else f"{measured:.4f} $")
        + f" (bound {args.max_cost_usd:.3f} $); report: {report_path}"
    )
    return report(live, args)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=__doc__.split("\n\n", 1)[0],
        formatter_class=argparse.RawDescriptionHelpFormatter,
        allow_abbrev=False,  # --arm is the child's: never an abbreviation of --arm-a
    )
    parser.add_argument("mode", choices=("plan", "paid"))
    parser.add_argument("--states-dir", type=Path)
    parser.add_argument("--panel-file", type=Path, default=None)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--arm-a", default=ARM_A_REV)
    parser.add_argument("--arm-b", default=ARM_B_REV)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--draws", type=int, default=DEFAULT_DRAWS)
    parser.add_argument("--max-cost-usd", type=float, default=DEFAULT_BOUND_USD)
    parser.add_argument("--watch", default=WATCHED)
    parser.add_argument("--confirm-spend", action="store_true")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    tokens = list(sys.argv[1:] if argv is None else argv)
    # The child is dispatched before the parent parses anything: its --arm is
    # no abbreviation of the parent's --arm-a / --arm-b.
    if tokens and tokens[0] == ARM_COMMAND:
        return cmd_arm(tokens[1:])
    parser = build_parser()
    args = parser.parse_args(tokens)
    if args.states_dir is None:
        parser.error(f"{args.mode} needs --states-dir (a recorded cycle's states)")
    if args.draws < 1:
        parser.error("--draws is at least 1")
    if args.max_cost_usd <= 0:
        parser.error("--max-cost-usd is over 0")
    if args.mode == "plan":
        return cmd_plan(args, tokens)
    return cmd_paid(args, tokens)


if __name__ == "__main__":
    raise SystemExit(main())
