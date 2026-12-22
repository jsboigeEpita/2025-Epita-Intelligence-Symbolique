#!/usr/bin/env python
"""#4066 — a paired, bounded probe of one branch per taxonomy occurrence.

The two arms are ``off`` (today's first quote per PK) and ``per_quote``.
One draw is one document-level funnel run, on exactly the same text and model.
Only the production plugin is called: no extraction, per-argument pass or other
pipeline phase is silently added to this measurement.

    python scripts/dataset/widenet_occurrence_probe.py --plan --text "..." \\
        --states-dir <cycle>/states --panel-file <panel.txt> --documents 2
    python scripts/dataset/widenet_occurrence_probe.py --paid --text-file <ignored> \\
        --states-dir <cycle>/states --panel-file <panel.txt> --documents 2 \\
        --draws 5 --max-cost-usd <the plan's ceiling or more> --confirm-spend

``--plan`` makes no model call. It prints the two arms, opaque text labels,
bounded request counts, token estimates and the run's price ceiling: every
request priced at the largest prompt the funnel can build and at the phase's
completion cap. ``--paid`` requires ``--confirm-spend``, an explicit
``--max-cost-usd``, the named Anthropic route and the requested model. The
caller owns that decision; this instrument never auto-runs it. A paid run is
refused before any service exists when its ceiling exceeds the bound, and
each request is cleared against the measured spend before it leaves.

Recorded documents are read in memory through ``state.raw_text``. The states'
panel file supplies their positions; a synthetic text is x0, x1… so it never
shares a label with a recorded document. Without a panel the recorded labels
are s0..s9, never a guessed panel position. No text, quote, document id or
justification enters stdout or the report. The output directory must be
gitignored. A plan writes only its counts; a paid report's provenance names
the command with the text arguments redacted.

Exit 0: completed plan or paid pass. Exit 2: usage/refusal before any call.
A draw's timeout, error or budget cap is recorded as an outcome, not a zero.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import re
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple
from urllib.parse import urlsplit

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.panel._common import (  # noqa: E402
    OutputRefused,
    docs_in,
    ensure_gitignored,
    labelled,
    labels_note,
    load_state,
    render_provenance,
    resolve_panel,
)

SCRIPT = Path(__file__).resolve()
REPO_ROOT = Path(__file__).resolve().parents[2]
ARMS = ("off", "per_quote")
DEFAULT_MODEL = "claude-haiku-5-5"
DEFAULT_DRAWS = 5
DEFAULT_DOCUMENTS = 2
DEFAULT_TIMEOUT = 300.0
DEFAULT_OUT_DIR = (
    REPO_ROOT / "argumentation_analysis" / "evaluation" / "results" / "widenet_4066"
)
CHARS_PER_TOKEN = 3
PHASE = "widenet_occurrence_probe"
USAGE_KEYS = ("calls", "calls_without_usage", "prompt_tokens", "completion_tokens")
#: the only flag values a provenance line may show: a model id, three numbers
_SHOWN_VALUE_ARGUMENTS = frozenset(
    {"--model", "--documents", "--draws", "--max-cost-usd"}
)
_SHOWN_VALUE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]*$")

# --- The request shapes the bound prices. ---
# Window sizes and the completion cap are the enforcing modules' own values,
# and the compact taxonomy is measured from the production file the first
# time a plan needs it. The figures below are fixed allowances, in
# characters, for the prompt text that surrounds them; they are set wide on
# purpose, so the largest shape stays a ceiling. The bound prices EVERY
# request at that largest shape, and each price is read per request, never
# from an aggregate's long-context tier.
_TAXONOMY_DEPTH = 6
_WIDENET_PROMPT_OVERHEAD = 900
_LEAF_PROMPT_OVERHEAD = 4200
_NAVIGATION_PROMPT_OVERHEAD = 4200
_REASONING_HISTORY = 1600
_TOOL_RESULTS = 600
_NODE_TEXT_CAP = 1100  # a node's text and description, well above the table's
_SUBTREE_ENTRY = 200  # characters, a cluster entry's name and description
_COMPLETION_MARGIN = 512  # above the phase cap, for a counted remainder
_taxonomy_cache: Optional[Tuple[str, int, int]] = None


def _probe_plugin(service: Any = None, arm: str = "off") -> Any:
    from argumentation_analysis.plugins.fallacy_workflow_plugin import (
        FallacyWorkflowPlugin,
    )

    return FallacyWorkflowPlugin(
        master_kernel=None,  # type: ignore[arg-type]
        llm_service=service,  # type: ignore[arg-type]
        taxonomy_file_path=str(_taxonomy_path()),
        widenet_occurrences=arm,
    )


def _taxonomy_shape() -> Tuple[str, int, int]:
    """Compact taxonomy text, its char count and the root count.

    Measured from the production taxonomy file and the plugin's own compact
    builder, once. No network and no LLM service: the taxonomy is data.
    """
    global _taxonomy_cache
    if _taxonomy_cache is None:
        plugin = _probe_plugin()
        compact = plugin._build_compact_taxonomy(max_depth=_TAXONOMY_DEPTH)
        roots = len(plugin.taxonomy_navigator.get_root_nodes())
        _taxonomy_cache = (compact, len(compact), roots)
    return _taxonomy_cache


class Refused(RuntimeError):
    """The requested run cannot be bounded, read or honestly measured."""


def _text_of(state: Dict[str, Any], label: str) -> str:
    for key in ("raw_text", "text", "full_text"):
        value = state.get(key)
        if isinstance(value, str) and value.strip():
            return value
    raise Refused(f"{label}: the recorded state holds no document text")


def _documents(args: argparse.Namespace) -> Tuple[List[Dict[str, Any]], Optional[Path]]:
    """Texts in deterministic panel/file order; only opaque labels leave here."""
    texts: List[Dict[str, Any]] = []
    # The sources sit in distinct sets: a synthetic text is x0, x1… and a
    # recorded document keeps its panel position (or its file-order s<N>).
    # Giving both sets d<N> would let one label name two different texts, and
    # the per-arm summary would silently pool their draws (#3910's point).
    synthetic: List[str] = []
    if args.text is not None:
        if not args.text.strip():
            raise Refused("--text is empty")
        synthetic.append(args.text)
    if args.text_file is not None:
        if not args.text_file.is_file():
            raise Refused("--text-file does not exist")
        ensure_gitignored(args.text_file)
        text = args.text_file.read_text(encoding="utf-8")
        if not text.strip():
            raise Refused("--text-file is empty")
        synthetic.append(text)
    for index, text in enumerate(synthetic):
        texts.append({"text": text, "label": f"x{index}"})
    panel_file: Optional[Path] = None
    if args.states_dir is not None:
        if not args.states_dir.is_dir():
            raise Refused("--states-dir is not a directory")
        try:
            panel, panel_file = resolve_panel(args.states_dir, args.panel_file)
        except ValueError as exc:
            raise Refused(str(exc)) from exc
        ids = docs_in(args.states_dir)
        if panel:
            ids = [doc for doc in panel if doc in ids]
        if not ids:
            raise Refused("no recorded document in the requested states directory")
        if args.documents is not None and not 1 <= args.documents <= len(ids):
            raise Refused("--documents exceeds the available recorded documents")
        ids = ids[: args.documents or DEFAULT_DOCUMENTS]
        # ``labelled`` is the one labeller (#3910): panel positions where a
        # panel was read, file-order s<N> elsewhere. No ``d<N>`` is derived
        # from an enumeration this probe made up.
        pairs = [(doc, None) for doc in ids]
        for label, doc, _payload in labelled(pairs, panel):
            texts.append(
                {
                    "text": _text_of(load_state(args.states_dir, doc), label),
                    "label": label,
                    "recorded": True,
                }
            )
    if not texts:
        raise Refused("give --text, --text-file or --states-dir")
    if len(texts) > 10:
        raise Refused("this probe is bounded to ten texts")
    for index, item in enumerate(texts):
        item["index"] = index
        item["chars"] = len(item["text"])
    return texts, panel_file


def _taxonomy_path() -> Path:
    from argumentation_analysis.plugins import fallacy_workflow_plugin as module

    path = (
        Path(module.__file__).resolve().parents[1]
        / "data"
        / "argumentum_fallacies_taxonomy.csv"
    )
    if not path.is_file():
        raise Refused("the production taxonomy file is absent")
    return path


def _retry_attempts() -> int:
    try:
        from argumentation_analysis.config.settings import settings

        value = int(getattr(settings.network, "retry_stop_after_attempt", 1))
        return max(1, value)
    except (AttributeError, TypeError, ValueError):
        return 1


def _completion_budget() -> int:
    from argumentation_analysis.orchestration.invoke_callables import _PHASE_MAX_TOKENS

    return max(1, int(_PHASE_MAX_TOKENS or 8192))


def _token_estimate(chars: int) -> int:
    return -(-int(chars) // CHARS_PER_TOKEN)


def _price(model: str, prompt_tokens: int, completion_tokens: int) -> float:
    """One priced call; an unknown model can never become a free one."""
    from argumentation_analysis.services.model_prices import price_tokens

    result = price_tokens(model, prompt_tokens, completion_tokens)
    if result is None:
        raise Refused(f"{model!r} has no price row: the cost bound cannot be checked")
    return result


def _chunks_for(chars: int) -> int:
    from argumentation_analysis.core.reading_window import (
        WHOLE_TEXT_CALL_CAPACITY,
        chunked_reading_offsets,
    )

    return len(chunked_reading_offsets(chars, WHOLE_TEXT_CALL_CAPACITY))


def _max_call_prompt() -> int:
    """Tokens for the largest request the funnel's shapes allow.

    The window, frame and statement caps are imported from their enforcing
    modules, so this is a calculation, not a figure to keep in sync. The
    constant allowances for prompt prose are deliberately far wider than
    those prompt builders. A document pass carries no per-unit statements or
    frame, but pricing them in the common ceiling keeps the bound safe if
    the probe is later handed one.
    """
    from argumentation_analysis.agents.core.reading.first_reading import (
        DOCUMENT_STATEMENT_AFTER_UNIT,
        FRAME_CONTEXT_MAX_CHARS,
    )
    from argumentation_analysis.core.reading_window import (
        DESCENT_WINDOW,
        WIDE_NET_WINDOW,
        WHOLE_TEXT_CALL_CAPACITY,
    )

    _, compact_chars, roots = _taxonomy_shape()
    frame_chars = 2 * FRAME_CONTEXT_MAX_CHARS + WHOLE_TEXT_CALL_CAPACITY
    statement_chars = 3 * (frame_chars + 200 + DOCUMENT_STATEMENT_AFTER_UNIT)
    context_chars = frame_chars + statement_chars + 5000
    wide_net = WHOLE_TEXT_CALL_CAPACITY + _WIDENET_PROMPT_OVERHEAD + roots * 90
    leaf = (
        DESCENT_WINDOW
        + _LEAF_PROMPT_OVERHEAD
        + 3 * _NODE_TEXT_CAP
        + _REASONING_HISTORY
        + context_chars
    )
    navigation = (
        DESCENT_WINDOW
        + _NAVIGATION_PROMPT_OVERHEAD
        + _NODE_TEXT_CAP
        + 2 * _SUBTREE_ENTRY * 50
        + _REASONING_HISTORY
        + _TOOL_RESULTS
        + context_chars
    )
    one_shot = (
        min(WIDE_NET_WINDOW, WHOLE_TEXT_CALL_CAPACITY)
        + compact_chars
        + _WIDENET_PROMPT_OVERHEAD
        + 5000
    )
    return _token_estimate(max(wide_net, leaf, navigation, one_shot))


def _bound_arguments(args: argparse.Namespace) -> Tuple[int, int, int]:
    """The common bound's prompt, completion and transport-retry terms."""
    return (
        _max_call_prompt(),
        _completion_budget() + _COMPLETION_MARGIN,
        _retry_attempts(),
    )


def _requests_per_arm(chunks: int) -> int:
    """Logical requests one arm's funnel can send on a text of ``chunks`` chunks.

    The wide net makes a call a chunk and the descent is bounded by its global
    call budget. The one-shot fallback runs at most once (no candidate, or no
    confirmed fallacy: the two exits are exclusive). A cap-spelling refusal
    (#3936) re-asks a call once: the wide net builds one settings object a
    chunk and flies them together, so every chunk can be re-asked; the
    descent's shared settings and the one-shot's own can be re-asked once each.
    """
    return 2 * chunks + _descent_call_budget() + 2


def _call_bound(chunks: int, draws: int) -> int:
    """Every request the two arms can send on one text over ``draws`` pairs.

    Transport retries multiply the whole bound. The plan and the paid
    preflight share this one term, so they cannot price two different runs.
    """
    return len(ARMS) * draws * _requests_per_arm(chunks) * _retry_attempts()


def _paid_upper_cost(texts: List[Dict[str, Any]], args: argparse.Namespace) -> float:
    """The run's price ceiling, settled before any service or request exists.

    Every request is priced at the largest prompt the funnel can build and at
    the phase's completion cap: a ceiling, deliberately far above a draw, and
    the number the bound is refused against before the first request.
    """
    prompt, completion, _retries = _bound_arguments(args)
    per_request = _price(args.model, prompt, completion)
    return per_request * sum(
        _call_bound(_chunks_for(item["chars"]), args.draws) for item in texts
    )


def _descent_call_budget() -> int:
    return _probe_plugin().DESCENT_TOTAL_CALL_BUDGET


def _redacted_argv(argv: Sequence[str]) -> List[str]:
    """The command's shape: which flags, and the few values that carry no document.

    A text, a path and any value outside the shown set is ``<value>``: a
    provenance line is stored beside the report and may be quoted on an
    indexed surface, so it names the run, never its inputs.
    """
    result: List[str] = []
    shown = False
    for token in argv:
        if shown:
            result.append(token if _SHOWN_VALUE.match(token) else "<value>")
            shown = False
        elif token.startswith("--"):
            name, separator, value = token.partition("=")
            if separator:
                kept = name in _SHOWN_VALUE_ARGUMENTS and _SHOWN_VALUE.match(value)
                result.append(f"{name}={value if kept else '<value>'}")
            else:
                result.append(name)
                shown = name in _SHOWN_VALUE_ARGUMENTS
        else:
            result.append("<value>")
    return result


def _usage(stats: Dict[str, Any]) -> Dict[str, float]:
    totals = {key: 0.0 for key in USAGE_KEYS}
    for key, bucket in stats.items():
        if not isinstance(bucket, dict):
            continue
        for name in USAGE_KEYS:
            totals[name] += float(bucket.get(name) or 0)
    cost = stats.get("computed_cost_usd")
    totals["cost_usd"] = float(cost) if isinstance(cost, (int, float)) else 0.0
    # A call the table cannot price is counted, never priced at zero (#1019).
    totals["unpriced_calls"] = float(sum((stats.get("unpriced_calls") or {}).values()))
    return totals


def _delta(before: Dict[str, float], after: Dict[str, float]) -> Dict[str, float]:
    return {key: after[key] - before[key] for key in before}


def _outcome(raw: str) -> Dict[str, Any]:
    """One draw's counts, each by the identity it claims.

    A confirmed fallacy is a (node, passage) pair under ``per_quote`` and a
    node alone under ``off`` — the production merge's own identity, never a
    reader invented here. A located passage is a window the funnel centred on
    a quote it found; windows that fell back to the head are windows, not
    located passages.
    """
    from argumentation_analysis.plugins.widenet_occurrences import merge_identity

    payload = json.loads(raw)
    fallacies = [f for f in payload.get("fallacies", []) if isinstance(f, dict)]
    outcomes = [o for o in payload.get("branch_outcomes", []) if isinstance(o, dict)]
    if payload.get("error"):
        return {"outcome": "error", "error_type": "plugin_reported_error"}
    identities = {merge_identity(f) for f in fallacies}
    return {
        "branches": int(payload.get("branches_explored") or 0),
        "confirmed_fallacies": len(identities),
        "confirmed_leaves": len({pk for pk, _passage in identities}),
        "located_passages": len(
            {
                int(o["window_offset"])
                for o in outcomes
                if o.get("quote_located") and "window_offset" in o
            }
        ),
        "windows": len(
            {int(o["window_offset"]) for o in outcomes if "window_offset" in o}
        ),
        "descent_calls": int(payload.get("descent_calls_made") or 0),
        "budget_exceeded": bool(payload.get("descent_budget_exceeded")),
        "method": str(payload.get("exploration_method") or ""),
    }


class _GuardedService:
    """The live service behind the bound: no request leaves uncleared.

    A funnel is one coroutine making up to hundreds of calls, so a bound read
    between draws cannot see the request that overshoots. Each request is
    cleared first, against the measured spend plus one request's ceiling for
    itself and for every request still in flight. Once refused, it stays
    refused: the funnel's own error handling then ends the draw without
    another request.
    """

    def __init__(self, inner: Any, clear: Callable[[int], Optional[str]]) -> None:
        self._inner = inner
        self._clear = clear
        self._in_flight = 0
        self.tripped: Optional[str] = None

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)

    def _check(self) -> None:
        if self.tripped is None:
            self.tripped = self._clear(self._in_flight)
        if self.tripped is not None:
            raise Refused(self.tripped)

    async def get_chat_message_content(self, *args: Any, **kwargs: Any) -> Any:
        self._check()
        self._in_flight += 1
        try:
            return await self._inner.get_chat_message_content(*args, **kwargs)
        finally:
            self._in_flight -= 1

    async def get_chat_message_contents(self, *args: Any, **kwargs: Any) -> Any:
        self._check()
        self._in_flight += 1
        try:
            return await self._inner.get_chat_message_contents(*args, **kwargs)
        finally:
            self._in_flight -= 1


async def _run_one(
    text: str,
    arm: str,
    *,
    paid: bool,
    service: Any = None,
    clear: Optional[Callable[[int], Optional[str]]] = None,
) -> Tuple[Dict[str, Any], Any]:
    from semantic_kernel.kernel import Kernel

    from argumentation_analysis.plugins.fallacy_workflow_plugin import (
        FallacyWorkflowPlugin,
    )

    guard = _GuardedService(service, clear) if clear is not None else None
    plugin = FallacyWorkflowPlugin(
        master_kernel=Kernel(),
        # The production plugin calls its service directly (``self.llm_service``),
        # so the guard sees every request the funnel makes.
        llm_service=guard if guard is not None else service,
        taxonomy_file_path=str(_taxonomy_path()),
        widenet_occurrences=arm,
    )
    if paid:
        from argumentation_analysis.services.llm_cache import (
            get_usage_stats,
            llm_usage_phase,
        )

        before = _usage(get_usage_stats())
        try:
            with llm_usage_phase(PHASE):
                raw = await asyncio.wait_for(
                    plugin.run_guided_analysis(text), timeout=DEFAULT_TIMEOUT
                )
            result = _outcome(raw)
        except asyncio.TimeoutError:
            result = {"outcome": "timeout"}
        except Exception as exc:  # noqa: BLE001 — a paid failure is recorded
            result = {"outcome": "error", "error_type": type(exc).__name__}
        result["usage"] = _delta(before, _usage(get_usage_stats()))
        # A draw is a measurement only when every live call in it is priced
        # from its own usage. A bare or replaying service, a response without
        # usage and an unpriced model all read as zero tokens: the run stops
        # and says why, instead of letting a zero stand for a draw.
        if guard is not None and guard.tripped is not None:
            result["stop_reason"] = guard.tripped
        elif not result["usage"]["calls"]:
            result["stop_reason"] = "no live call was accounted for this draw"
        elif (
            result["usage"]["calls_without_usage"] or result["usage"]["unpriced_calls"]
        ):
            result["stop_reason"] = "a live call's spend is not fully accounted"
    else:
        raw = await plugin.run_guided_analysis(text)
        result = _outcome(raw)
    return result, plugin


def _plan(texts: List[Dict[str, Any]], args: argparse.Namespace) -> Dict[str, Any]:
    """Free upper bounds: no LLM service and no network.

    The same term prices the plan and the paid preflight (``_call_bound``),
    so the number printed here is the number a paid run is refused against.
    ``max_requests`` counts both arms, every draw and every transport retry.
    """
    from argumentation_analysis.services.model_prices import resolve_price_row

    prompt, completion, retries = _bound_arguments(args)
    per_call = (
        _price(args.model, prompt, completion)
        if resolve_price_row(args.model, prompt) is not None
        else None
    )
    budgets = []
    for item in texts:
        chunks = _chunks_for(item["chars"])
        requests = _call_bound(chunks, args.draws)
        budgets.append(
            {
                "label": item["label"],
                "chars": item["chars"],
                "wide_net_chunks": chunks,
                "max_requests": requests,
                "prompt_tokens": prompt * requests,
                "completion_tokens": completion * requests,
                "estimated_cost_usd": (
                    None if per_call is None else per_call * requests
                ),
            }
        )
    return {
        "texts": budgets,
        "max_requests": sum(t["max_requests"] for t in budgets),
        "prompt_tokens": sum(t["prompt_tokens"] for t in budgets),
        "completion_tokens": sum(t["completion_tokens"] for t in budgets),
        "retry_attempts": retries,
        "model": args.model,
        "cost_upper_estimate_usd": (
            None if per_call is None else sum(t["estimated_cost_usd"] for t in budgets)
        ),
        "priced": per_call is not None,
    }


def _print_plan(plan: Dict[str, Any], args: argparse.Namespace) -> None:
    print(
        f"arms: {', '.join(ARMS)}; {args.draws} draws per arm; two independent funnels"
    )
    print(
        "texts: "
        + ", ".join(f"{t['label']} ({t['chars']} chars)" for t in plan["texts"])
    )
    print(
        f"wide-net chunks: {', '.join(str(t['wide_net_chunks']) for t in plan['texts'])}"
    )
    retries = plan["retry_attempts"]
    print(
        f"maximum requests: {plan['max_requests']} "
        f"({plan['max_requests'] // retries} logical calls x {retries} attempts, "
        f"{args.draws} draws, both arms)"
    )
    print("transport retry bound: read from settings.network.retry_stop_after_attempt")
    print(
        f"token upper estimate: {plan['prompt_tokens']} prompt + "
        f"{plan['completion_tokens']} completion"
    )
    if not plan["priced"]:
        print(f"cost bound: REFUSED — {plan['model']!r} has no price row")
        print("paid command: not available until the model is priced")
        return
    print(
        "cost upper estimate: the whole run priced at its ceiling; hard bound: "
        "the ceiling a paid run is refused against"
    )
    estimate = plan["cost_upper_estimate_usd"]
    for item in plan["texts"]:
        print(
            f"{item['label']}: estimated {item['estimated_cost_usd']:.4f} USD "
            f"for {args.draws} paired draws"
        )
    if args.max_cost_usd is None:
        print(
            f"cost upper estimate: {estimate:.4f} USD; no bound given — a paid "
            "run needs --max-cost-usd of at least that ceiling"
        )
    elif estimate > args.max_cost_usd:
        print(
            f"cost upper estimate: {estimate:.4f} USD exceeds the hard bound "
            f"{args.max_cost_usd:.4f} USD"
        )
        print(
            "REFUSED: a paid run would be refused before any request; reduce "
            "--draws/--documents or raise --max-cost-usd"
        )
    else:
        print(
            f"cost upper estimate: {estimate:.4f} USD; hard bound "
            f"{args.max_cost_usd:.4f} USD holds; no LLM call was made"
        )
    print("paid command: replace --plan with --paid and add --confirm-spend")


def _route() -> Optional[Dict[str, str]]:
    """The seat's resolved chat route, through the package's one resolver (#2352).

    ``{"provider", "model"}``, or ``None`` without a key. The key is read here
    and leaves this function nowhere; the provider is the base URL's host.
    """
    from argumentation_analysis.core.llm_service import resolve_chat_endpoint

    try:
        api_key, base_url, model_id = resolve_chat_endpoint()
    except ValueError:
        return None
    if not api_key:
        return None
    try:
        host = (urlsplit(base_url).hostname or "").lower()
    except ValueError:
        host = ""
    return {"provider": host or "no-host", "model": model_id}


def _route_refusal(route: Optional[Dict[str, str]], model: str) -> Optional[str]:
    """Why a paid pass cannot run on this route, or ``None`` when it can."""
    if route is None:
        return (
            f"no LLM route for {model!r}: the paid pass needs ANTHROPIC_API_KEY "
            "and the named model"
        )
    if route.get("model") != model:
        return (
            f"the route answers as {route.get('model')!r}, the probe asks for {model!r}"
        )
    return None


async def _paid(
    texts: List[Dict[str, Any]], args: argparse.Namespace
) -> Dict[str, Any]:
    """The live pass: every refusal below is settled before a service exists."""
    if not args.confirm_spend:
        raise Refused("--paid requires --confirm-spend")
    from argumentation_analysis.services.llm_cache import (
        get_cache_mode,
        get_usage_stats,
        reset_usage_stats,
    )

    if get_cache_mode() != "off":
        raise Refused("the LLM cache is not off: a replay is not a live draw")
    if os.environ.get("ANTHROPIC_CHAT_MODEL_ID") != args.model:
        raise Refused(
            "--paid requires the named Anthropic route: ANTHROPIC_CHAT_MODEL_ID "
            "must equal --model"
        )
    why = _route_refusal(_route(), args.model)
    if why:
        raise Refused(why)
    # The price of the whole run is settled BEFORE the first request: every
    # call at its worst prompt shape, the completion at the phase cap, the
    # transport retry bound on top. A run whose ceiling already exceeds the
    # hard bound never reaches a network call — a bound checked only in
    # flight has already spent (#4066's own rule for its paired probe).
    ceiling = _paid_upper_cost(texts, args)
    if ceiling > args.max_cost_usd:
        raise Refused(
            f"the run's hard price ceiling {ceiling:.4f} USD exceeds the bound "
            f"{args.max_cost_usd:.4f} USD before any request — reduce "
            "--draws/--documents or raise --max-cost-usd"
        )
    from argumentation_analysis.core.llm_service import create_llm_service

    service = create_llm_service(service_id=PHASE, force_authentic=True)
    model = str(getattr(service, "ai_model_id", "") or "")
    if model != args.model:
        raise Refused(f"the resolved route serves {model!r}, not {args.model!r}")
    reset_usage_stats()
    prompt, completion, retries = _bound_arguments(args)
    per_request = _price(args.model, prompt, completion)

    def _clear(in_flight: int) -> Optional[str]:
        usage = _usage(get_usage_stats())
        if usage["calls_without_usage"] or usage["unpriced_calls"]:
            return "a call is not fully accounted: the spend bound no longer holds"
        if (
            usage["cost_usd"] + (in_flight + 1) * per_request * retries
            > args.max_cost_usd
        ):
            return (
                f"the next request could exceed the {args.max_cost_usd:.4f} USD "
                "bound, with the in-flight requests priced at their ceiling"
            )
        return None

    records = []
    stopped: Optional[str] = None
    for item in texts:
        for arm in ARMS:
            for draw in range(1, args.draws + 1):
                result, _ = await _run_one(
                    item["text"], arm, paid=True, service=service, clear=_clear
                )
                result.update({"label": item["label"], "arm": arm, "draw": draw})
                records.append(result)
                usage = result["usage"]
                print(
                    f"{item['label']} {arm} draw={draw} "
                    f"outcome={result.get('outcome', 'completed')} "
                    f"branches={result.get('branches', 0)} "
                    f"fallacies={result.get('confirmed_fallacies', 0)} "
                    f"leaves={result.get('confirmed_leaves', 0)} "
                    f"passages={result.get('located_passages', 0)} "
                    f"calls={int(usage['calls'])} tokens={int(usage['prompt_tokens'] + usage['completion_tokens'])}",
                    flush=True,
                )
                if result.get("stop_reason"):
                    stopped = (
                        f"{item['label']} {arm} draw {draw}: {result['stop_reason']}"
                    )
            if stopped:
                break
        if stopped:
            break
    return {
        "records": records,
        "stopped": stopped,
        "model": model,
        "usage": get_usage_stats(),
    }


def _summary(
    result: Dict[str, Any], texts: List[Dict[str, Any]]
) -> List[Dict[str, Any]]:
    rows = []
    for item in texts:
        for arm in ARMS:
            records = [
                r
                for r in result["records"]
                if r["label"] == item["label"] and r["arm"] == arm
            ]
            rows.append(
                {
                    "label": item["label"],
                    "arm": arm,
                    "draws": len(records),
                    "completed": sum("outcome" not in r for r in records),
                    "branches": sum(r.get("branches", 0) for r in records),
                    "llm_calls": int(sum(r["usage"]["calls"] for r in records)),
                    "descent_calls": sum(r.get("descent_calls", 0) for r in records),
                    "confirmed_fallacies": sum(
                        r.get("confirmed_fallacies", 0) for r in records
                    ),
                    "confirmed_leaves": sum(
                        r.get("confirmed_leaves", 0) for r in records
                    ),
                    "located_passages": sum(
                        r.get("located_passages", 0) for r in records
                    ),
                    "windows": sum(r.get("windows", 0) for r in records),
                    "prompt_tokens": int(
                        sum(r["usage"]["prompt_tokens"] for r in records)
                    ),
                    "completion_tokens": int(
                        sum(r["usage"]["completion_tokens"] for r in records)
                    ),
                    "cost_usd": round(sum(r["usage"]["cost_usd"] for r in records), 6),
                    "calls_without_usage": int(
                        sum(r["usage"]["calls_without_usage"] for r in records)
                    ),
                    "unpriced_calls": int(
                        sum(r["usage"]["unpriced_calls"] for r in records)
                    ),
                    "timeouts": sum(r.get("outcome") == "timeout" for r in records),
                    "errors": sum(r.get("outcome") == "error" for r in records),
                    "stopped": sum(bool(r.get("stop_reason")) for r in records),
                    "budget_exceeded": sum(
                        r.get("budget_exceeded", False) for r in records
                    ),
                }
            )
    return rows


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        allow_abbrev=False,
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--plan", action="store_true", help="free planning, no model call"
    )
    mode.add_argument(
        "--paid", action="store_true", help="live calls, coordinator only"
    )
    parser.add_argument("--text", default=None, help="synthetic inline text")
    parser.add_argument(
        "--text-file", type=Path, default=None, help="gitignored synthetic text"
    )
    parser.add_argument(
        "--states-dir", type=Path, default=None, help="a cycle's states directory"
    )
    parser.add_argument(
        "--panel-file", type=Path, default=None, help="the cycle's panel file"
    )
    parser.add_argument("--documents", type=int, default=DEFAULT_DOCUMENTS)
    parser.add_argument("--draws", type=int, default=DEFAULT_DRAWS)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument(
        "--max-cost-usd",
        type=float,
        default=None,
        help="the bound a paid run is refused and stopped against; no default",
    )
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--confirm-spend", action="store_true")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    if args.draws < 1:
        parser.error("--draws must be positive")
    if args.max_cost_usd is not None and not (0 < args.max_cost_usd < float("inf")):
        parser.error("--max-cost-usd must be a positive finite number")
    if args.paid and args.max_cost_usd is None:
        parser.error("--paid requires an explicit --max-cost-usd")
    if args.text is not None and args.text_file is not None:
        parser.error("give one synthetic source, --text or --text-file")
    if args.states_dir is None and args.panel_file is not None:
        parser.error("--panel-file requires --states-dir")
    try:
        ensure_gitignored(args.out_dir)
        texts, panel_file = _documents(args)
        if args.plan:
            plan = _plan(texts, args)
            _print_plan(plan, args)
            args.out_dir.mkdir(parents=True, exist_ok=True)
            (args.out_dir / "plan.json").write_text(
                json.dumps(
                    {"plan": plan, "draws": args.draws}, ensure_ascii=False, indent=2
                ),
                encoding="utf-8",
            )
            return 0
        result = asyncio.run(_paid(texts, args))
        rows = _summary(result, texts)
        args.out_dir.mkdir(parents=True, exist_ok=True)
        report = {
            "provenance": render_provenance(
                SCRIPT,
                _redacted_argv(list(argv if argv is not None else sys.argv[1:])),
                directories=[args.states_dir] if args.states_dir else [],
                loaded=len([t for t in texts if t.get("recorded")]),
                model_calls=f"live: {sum(r['usage']['calls'] for r in result['records'])}",
            ),
            "labels": labels_note(panel_file),
            "arms": list(ARMS),
            "draws": args.draws,
            "model": result["model"],
            "max_cost_usd": args.max_cost_usd,
            "stopped": result["stopped"],
            "summary": rows,
            "records": result["records"],
            "usage": result["usage"],
        }
        (args.out_dir / "report.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(f"report: {args.out_dir / 'report.json'}")
        for row in rows:
            print(row)
        return 0
    except (Refused, OutputRefused) as exc:
        print(f"REFUSED — {exc}")
        return 2


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING, stream=sys.stderr)
    raise SystemExit(main())
