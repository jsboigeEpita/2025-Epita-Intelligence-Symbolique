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
        --draws 5 --confirm-spend

``--plan`` makes no model call. It prints the two arms, opaque text labels,
bounded call counts, token estimates and a hard price estimate. ``--paid``
requires ``--confirm-spend``, the named Anthropic route and the requested
model. The caller owns that decision; this instrument never auto-runs it.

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
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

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
DEFAULT_MAX_COST = 0.50
DEFAULT_TIMEOUT = 300.0
DEFAULT_OUT_DIR = (
    REPO_ROOT / "argumentation_analysis" / "evaluation" / "results" / "widenet_4066"
)
CHARS_PER_TOKEN = 3
PHASE = "widenet_occurrence_probe"
USAGE_KEYS = ("calls", "calls_without_usage", "prompt_tokens", "completion_tokens")

# --- The plan's bound, measured on the instrument itself (never a guess). ---
# Every figure below is a real length, read from the taxonomy and the prompts
# the plugin builds, once, the first time a plan needs it. The bound is the
# sum over every call the run can make; per-call pricing reads the price row
# that call's own size selects, never an aggregate's long-context tier.
_TAXONOMY_DEPTH = 6
_WIDENET_PROMPT_OVERHEAD = 900
_WIDENET_ROOT_ENTRY = 90
_LEAF_PROMPT_OVERHEAD = 4200
_NAVIGATION_PROMPT_OVERHEAD = 4200
_REASONING_HISTORY = 1600
_TOOL_RESULTS = 600
_FRAME_AND_STATEMENTS = 12000
_NODE_TEXT_CAP = 1100  # the largest node measured, rounded up, never less
_SUBTREE_ENTRY = 200
_COMPLETION_MARGIN = 512  # a completion priced with a small safety margin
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
    """The largest prompt one call of either phase can carry, in tokens."""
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
    # The frame producer's bounds, not an assumed blank frame. Three statements
    # are bounded by DOCUMENT_STATEMENTS_IN_PROMPT; the widest geometry carries
    # the frame cap plus the adjacent-statement reach. Both are prompt inputs
    # of the real funnel; the one-shot carries no statement or frame itself.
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


def _paid_upper_cost(texts: List[Dict[str, Any]], args: argparse.Namespace) -> float:
    """A hard upper price before any request: every call at its worst prompt.

    The completion is priced at the phase cap plus a small margin, the prompt
    at the largest shape the funnel can build. This deliberately overstates a
    draw; it is the number the hard bound is checked against BEFORE the first
    request, not a forecast of what the draw will bill.
    """
    prompt = _max_call_prompt()
    completion = _completion_budget() + _COMPLETION_MARGIN
    per_call = _price(args.model, prompt, completion)
    total = 0.0
    for item in texts:
        chunks = _chunks_for(item["chars"])
        # One wide net + one descent budget + one bounded fallback per arm.
        calls = (chunks + _descent_call_budget() + chunks) * 2 * args.draws
        total += per_call * calls
    return total


def _descent_call_budget() -> int:
    return _probe_plugin().DESCENT_TOTAL_CALL_BUDGET


def _redacted_argv(argv: Sequence[str]) -> List[str]:
    """The command's shape, never an inline text or a source path's identity."""
    result: List[str] = []
    redact_next = False
    for token in argv:
        if redact_next:
            result.append("<path>")
            redact_next = False
            continue
        if token == "--text":
            result.extend([token, "<redacted>"])
            redact_next = False
        elif token.startswith("--text="):
            result.append("--text=<redacted>")
        elif token in ("--text-file", "--states-dir", "--panel-file", "--out-dir"):
            result.extend([token, "<path>"])
            redact_next = True
        elif any(
            token.startswith(prefix + "=")
            for prefix in ("--text-file", "--states-dir", "--panel-file", "--out-dir")
        ):
            result.append(token.split("=", 1)[0] + "=<path>")
        else:
            result.append(token)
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
    return totals


def _delta(before: Dict[str, float], after: Dict[str, float]) -> Dict[str, float]:
    return {key: after[key] - before[key] for key in before}


def _outcome(raw: str) -> Dict[str, Any]:
    payload = json.loads(raw)
    fallacies = [f for f in payload.get("fallacies", []) if isinstance(f, dict)]
    outcomes = [o for o in payload.get("branch_outcomes", []) if isinstance(o, dict)]
    if payload.get("error"):
        return {"outcome": "error", "error_type": "plugin_reported_error"}
    return {
        "branches": int(payload.get("branches_explored") or 0),
        "confirmed_leaves": len(
            {
                str(f.get("taxonomy_pk") or f.get("fallacy_type") or ""),
                str(f.get("widenet_occurrence_key") or ""),
            }
            for f in fallacies
        ),
        "distinct_confirmed_pks": len(
            {
                str(f.get("taxonomy_pk") or f.get("fallacy_type") or "")
                for f in fallacies
            }
        ),
        "located_passages": len(
            {
                str(f.get("widenet_occurrence_key"))
                for f in fallacies
                if f.get("widenet_occurrence_key")
                and "@unlocated:" not in str(f.get("widenet_occurrence_key"))
            }
            | {
                str(o.get("start_pk") or "") + "@" + str(o["window_offset"])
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


async def _run_one(
    text: str, arm: str, *, paid: bool, service: Any = None
) -> Tuple[Dict[str, Any], Any]:
    from semantic_kernel.kernel import Kernel

    from argumentation_analysis.plugins.fallacy_workflow_plugin import (
        FallacyWorkflowPlugin,
    )

    plugin = FallacyWorkflowPlugin(
        master_kernel=Kernel(),
        llm_service=service,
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
    else:
        raw = await plugin.run_guided_analysis(text)
        result = _outcome(raw)
    return result, plugin


async def _plan(
    texts: List[Dict[str, Any]], args: argparse.Namespace
) -> Dict[str, Any]:
    """Free upper bounds; no LLM service, no network and no environment reads."""
    from argumentation_analysis.services.model_prices import resolve_price_row

    model_priced = resolve_price_row(args.model, _max_call_prompt()) is not None
    budgets = []
    prompt = _max_call_prompt()
    completion = _completion_budget() + _COMPLETION_MARGIN
    retries = _retry_attempts()
    per_call = _price(args.model, prompt, completion) if model_priced else 0.0
    for item in texts:
        k = _chunks_for(item["chars"])
        # Both arms share the same wide-net and global descent budgets. Each
        # may add one bounded one-shot fallback. Transport retries multiply
        # the whole request bound, never just the first request.
        calls = 2 * (k + _descent_call_budget() + k) * retries
        budgets.append(
            {
                "label": item["label"],
                "chars": item["chars"],
                "wide_net_chunks": k,
                "max_calls": calls,
                "prompt_tokens": prompt * calls,
                "completion_tokens": completion * calls,
                "estimated_cost_usd": per_call * calls * args.draws,
            }
        )
    return {
        "texts": budgets,
        "max_calls": sum(t["max_calls"] for t in budgets),
        "prompt_tokens": sum(t["prompt_tokens"] for t in budgets),
        "completion_tokens": sum(t["completion_tokens"] for t in budgets),
        "retry_attempts": retries,
        "model": args.model,
        "cost_upper_estimate_usd": sum(t["estimated_cost_usd"] for t in budgets),
        "priced": model_priced,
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
    print(
        f"maximum logical calls: {plan['max_calls']} x {args.draws} draws = "
        f"{plan['max_calls'] * args.draws}"
    )
    print(
        f"transport retry bound: {plan['retry_attempts']} attempts per request, "
        "read from settings"
    )
    print(
        f"token upper estimate: {plan['prompt_tokens'] * args.draws} prompt + "
        f"{plan['completion_tokens'] * args.draws} completion"
    )
    if not plan["priced"]:
        print(f"cost bound: REFUSED — {plan['model']!r} has no price row")
        print("paid command: not available until the model is priced")
        return
    estimate = plan["cost_upper_estimate_usd"]
    for item in plan["texts"]:
        print(
            f"{item['label']}: estimated {item['estimated_cost_usd']:.4f} USD "
            f"for {args.draws} paired draws"
        )
    print(
        f"cost upper estimate: {estimate:.4f} USD; hard bound {args.max_cost_usd:.4f} USD"
    )
    if estimate > args.max_cost_usd:
        print(
            "REFUSED: the estimate exceeds the hard bound; reduce --draws/--documents"
        )
    else:
        print("cost bound holds; no LLM call was made")
    print("paid command: replace --plan with --paid and add --confirm-spend")


async def _paid(
    texts: List[Dict[str, Any]], args: argparse.Namespace
) -> Dict[str, Any]:
    if not args.confirm_spend:
        raise Refused("--paid requires --confirm-spend")
    if os.environ.get("LLM_CACHE_MODE", "off").lower() != "off":
        raise Refused("LLM_CACHE_MODE is not off: a replay is not a live draw")
    from argumentation_analysis.core.llm_service import create_llm_service
    from argumentation_analysis.services.llm_cache import (
        get_usage_stats,
        reset_usage_stats,
    )

    if os.environ.get("ANTHROPIC_CHAT_MODEL_ID") != args.model:
        raise Refused("ANTHROPIC_CHAT_MODEL_ID must name the requested model")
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
    service = create_llm_service(service_id=PHASE, force_authentic=True)
    model = str(getattr(service, "ai_model_id", "") or "")
    if model != args.model:
        raise Refused(f"the resolved route serves {model!r}, not {args.model!r}")
    if getattr(service, "mode", "off") != "off":
        raise Refused("the service holds a cassette: live draws cannot be claimed")
    reset_usage_stats()
    records = []
    stopped: Optional[str] = None
    for item in texts:
        for arm in ARMS:
            for draw in range(1, args.draws + 1):
                spent = _usage(get_usage_stats())["cost_usd"]
                if spent >= args.max_cost_usd:
                    stopped = "hard cost bound reached"
                    break
                result, _ = await _run_one(
                    item["text"], arm, paid=True, service=service
                )
                result.update({"label": item["label"], "arm": arm, "draw": draw})
                records.append(result)
                print(
                    f"{item['label']} {arm} draw={draw} "
                    f"branches={result.get('branches', 0)} leaves={result.get('confirmed_leaves', 0)} "
                    f"passages={result.get('located_passages', 0)} tokens={int(result['usage']['prompt_tokens'] + result['usage']['completion_tokens'])}",
                    flush=True,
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
                    "branches": sum(r.get("branches", 0) for r in records),
                    "confirmed_leaves": sum(
                        r.get("confirmed_leaves", 0) for r in records
                    ),
                    "located_passages": sum(
                        r.get("located_passages", 0) for r in records
                    ),
                    "windows": sum(r.get("windows", 0) for r in records),
                    "descent_calls": sum(r.get("descent_calls", 0) for r in records),
                    "prompt_tokens": int(
                        sum(r["usage"]["prompt_tokens"] for r in records)
                    ),
                    "completion_tokens": int(
                        sum(r["usage"]["completion_tokens"] for r in records)
                    ),
                    "timeouts": sum(r.get("outcome") == "timeout" for r in records),
                    "errors": sum(r.get("outcome") == "error" for r in records),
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
    parser.add_argument("--max-cost-usd", type=float, default=DEFAULT_MAX_COST)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--confirm-spend", action="store_true")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    if args.draws < 1 or args.max_cost_usd <= 0:
        parser.error("--draws must be positive and --max-cost-usd must be positive")
    if args.text is not None and args.text_file is not None:
        parser.error("give one synthetic source, --text or --text-file")
    if args.states_dir is None and args.panel_file is not None:
        parser.error("--panel-file requires --states-dir")
    if args.paid and not os.environ.get("ANTHROPIC_CHAT_MODEL_ID"):
        raise Refused("--paid requires the explicitly named Anthropic route")
    try:
        ensure_gitignored(args.out_dir)
        texts, panel_file = _documents(args)
        if args.plan:
            plan = asyncio.run(_plan(texts, args))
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
