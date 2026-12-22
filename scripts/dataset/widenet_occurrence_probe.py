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
panel file supplies their positions, so printed labels are d0..d9. Without a
panel the labels are s0..s9, never a guessed panel position. No text, quote,
document id or justification enters stdout or the report. The output directory
must be gitignored. Logging and child stderr are kept there, not on the console.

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
    doc_labels,
    docs_in,
    ensure_gitignored,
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
    if args.text is not None:
        if not args.text.strip():
            raise Refused("--text is empty")
        texts.append({"text": args.text})
    if args.text_file is not None:
        if not args.text_file.is_file():
            raise Refused("--text-file does not exist")
        ensure_gitignored(args.text_file)
        text = args.text_file.read_text(encoding="utf-8")
        if not text.strip():
            raise Refused("--text-file is empty")
        texts.append({"text": text})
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
        labels = doc_labels(ids, panel)
        for doc in ids:
            texts.append(
                {
                    "text": _text_of(load_state(args.states_dir, doc), labels[doc]),
                    "label": labels[doc],
                }
            )
    if not texts:
        raise Refused("give --text, --text-file or --states-dir")
    synthetic = [t for t in texts if "label" not in t]
    for index, item in enumerate(synthetic):
        item["label"] = f"d{index}"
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
    return {
        "branches": int(payload.get("branches_explored") or 0),
        "confirmed_leaves": len(fallacies),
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


async def _plan(texts: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Free upper bounds; no LLM service, no network and no environment reads."""
    from argumentation_analysis.core.reading_window import (
        WHOLE_TEXT_CALL_CAPACITY,
        chunked_reading_offsets,
    )

    budgets = []
    for item in texts:
        text = item["text"]
        k = len(chunked_reading_offsets(len(text), WHOLE_TEXT_CALL_CAPACITY))
        # The two arms share the same k wide-net calls and 240-call descent
        # budget. One bounded fallback per arm is included in the upper bound.
        calls = 2 * (k + 240 + 1)
        # A call cap includes the completion budget of every bounded request;
        # this is an intentionally high ceiling, not a forecast of usage.
        prompt_chars = 2 * (len(text) + k * 3000 + 240 * (500 + 3000) + 3000)
        budgets.append(
            {
                "label": item["label"],
                "chars": len(text),
                "wide_net_chunks": k,
                "max_calls": calls,
                "prompt_tokens": _token_estimate(prompt_chars),
            }
        )
    return {
        "texts": budgets,
        "max_calls": sum(t["max_calls"] for t in budgets),
        "prompt_tokens": sum(t["prompt_tokens"] for t in budgets),
    }


def _print_plan(plan: Dict[str, Any], args: argparse.Namespace) -> None:
    retries = _retry_attempts()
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
        f"maximum logical calls: {plan['max_calls']} x {args.draws} draws = {plan['max_calls'] * args.draws}"
    )
    print(f"transport retry bound: {retries} attempts per request, read from settings")
    calls = plan["max_calls"] * args.draws * retries
    prompt = plan["prompt_tokens"] * args.draws * retries
    completion = calls * _completion_budget()
    print(f"token upper estimate: {prompt} prompt + {completion} completion")
    try:
        estimate = _price(args.model, prompt, completion)
    except Refused as exc:
        print(f"cost bound: REFUSED — {exc}")
        return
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
    if args.paid and args.out_dir is None:
        parser.error("--paid requires --out-dir")
    try:
        ensure_gitignored(args.out_dir)
        texts, panel_file = _documents(args)
        if args.plan:
            plan = asyncio.run(_plan(texts))
            _print_plan(plan, args)
            return 0
        result = asyncio.run(_paid(texts, args))
        rows = _summary(result, texts)
        args.out_dir.mkdir(parents=True, exist_ok=True)
        report = {
            "provenance": render_provenance(
                SCRIPT,
                list(argv if argv is not None else sys.argv[1:]),
                directories=[args.states_dir] if args.states_dir else [],
                loaded=len([t for t in texts if "label" in t]),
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
