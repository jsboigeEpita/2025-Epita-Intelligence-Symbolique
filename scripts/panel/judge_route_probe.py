"""One call through a series judge's own route, read the way the pass reads it.

The runbook asks for a one-word streamed call before a g5 pass: if a model
other than the requested one serves it, the plan is exhausted and the pass
waits. The probe that ran it from 16/12 to 20/12 was an ad hoc script. It asked
for ``max_tokens: 16`` and read only the ``content`` deltas. ``glm-5.4``
reasons before it writes, so the 16 tokens went to reasoning and the text came
back empty. For four days, the empty text read as « g5 is down ». On 20/12, with the budget
raised and ``finish_reason`` read, the same route answered « ok »,
``finish_reason: stop``, 333 reasoning characters, in 2.8 s.

This instrument removes the two causes:

- **the pass's own request**. The spec is the one ``run_cycle --judge`` takes,
  so the route, the output budget, the stream flag and the timeout are the
  pass's. The call goes through ``judge_panel.call_judge``, the function the
  pass calls, with the same headers and cache affinity. The only difference is
  the prompt, one word, which carries no document;
- **an empty answer always gets a reason**. ``finish_reason`` decides. An answer cut
  at the output cap before any text is the probe's budget, never the route:
  exit 3, and the verdict says to raise ``--max-tokens``.

Verdicts and exit codes:

- ``served`` (0): status 200, a text, a finish reason, served by the requested
  model (``judge_failover.strict_refusal``, the rule a strict pass applies);
- ``unfinished`` (1): an empty text with a normal finish, or a stream without a
  finish reason. Nothing in the record says why, so this is not a verdict on
  the route;
- ``refused`` (2): no answer, or not the requested model's. The runbook's
  « the pass waits » case: a 1302, a « 5 hour » wall, another model;
- ``budget`` (3): cut at the output cap before any text. This verdict is about
  the instrument, not the route.

One call, never a loop. The key is resolved like the pass resolves it and is
never printed. The JSON record holds no key, no document, and at most the
first 40 characters of the answer.

Usage::

    python scripts/panel/judge_route_probe.py --judge \\
      "g5=gc@glm-5.4,strict,serial,stream,max_tokens=65536,timeout=1800,env.OPENAI_CHAT_MODEL_ID=gc@glm-5.4"

with the route the pass runs on in the environment (``OPENAI_BASE_URL`` and
``OPENAI_API_KEY`` for the sidecar).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from pathlib import Path
from typing import Any, Dict, Mapping, Optional, Sequence, Tuple

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.panel.run_cycle import Judge, parse_judge  # noqa: E402

#: One word, no document: the probe tests a route, never a judgement.
PROBE_PROMPT = "Answer with one word: ok"
#: The default timeout when the spec names none, in seconds (judge_panel's).
DEFAULT_TIMEOUT = 600
#: How much of the answer the record keeps.
ANSWER_HEAD = 40

SERVED = "served"
UNFINISHED = "unfinished"
REFUSED = "refused"
BUDGET = "budget"
EXIT_CODES = {SERVED: 0, UNFINISHED: 1, REFUSED: 2, BUDGET: 3}


def served_models(record: Mapping[str, Any]) -> Tuple[str, ...]:
    """The models the record says served: provider, notice, stream (#3942)."""
    models = []
    if record.get("answered_model"):
        models.append(str(record["answered_model"]))
    for key in ("failover_models", "stream_served_models"):
        models.extend(str(m) for m in record.get(key) or ())
    return tuple(dict.fromkeys(models))


def classify(record: Mapping[str, Any], model: str) -> Tuple[str, str]:
    """``(verdict, reason)`` for one probe record, read as a strict pass reads it.

    Pure: the record ``call_judge`` returned and the requested model in, no I/O.
    The order matters. A failed call is refused before anything else. An
    answer served by another model is refused before its text is read: a
    swap stays a swap even when its text is « ok ». The output cap is read
    before the empty text, so an empty answer cut at the cap is the budget's,
    never the route's.
    """
    from scripts.dataset import judge_failover
    from scripts.dataset.judge_panel import TRUNCATION_STOP_REASONS

    status = record.get("status_code", 0)
    if status != 200:
        head = str(record.get("error_body_head") or "")[:200]
        if status == 0 and "finish_reason" in head:
            return UNFINISHED, f"the stream ended without a finish reason: {head}"
        return REFUSED, f"status {status}: {head}"
    refusal = judge_failover.strict_refusal(
        dict(record), list(served_models(record)), model
    )
    if refusal is not None:
        return REFUSED, refusal
    answer = str(record.get("answer") or "").strip()
    stop = record.get("stop_reason")
    if stop in TRUNCATION_STOP_REASONS and not answer:
        return BUDGET, (
            f"cut at the output cap (finish_reason {stop!r}) before any text: "
            f"the model spent the budget reasoning. This is the probe's "
            f"budget, not the route: raise --max-tokens"
        )
    if not answer:
        return UNFINISHED, (
            f"an empty text with finish_reason {stop!r}: the record does not "
            f"say why, so it is no verdict on the route"
        )
    return SERVED, f"answered by {served_models(record)[0]!r}, finish_reason {stop!r}"


def probe_endpoint(
    judge: Judge, max_tokens: Optional[int], resolve: Any = None
) -> Dict[str, Any]:
    """The endpoint dict the pass builds for ``judge``, the budget overridable.

    The spec's ``env.K=V`` options are applied to this process first, as
    ``run_cycle`` gives them to the judge's step. The route is then resolved
    by ``judge_panel.resolve_judge_endpoint``, the pass's own resolver.
    """
    from scripts.dataset import judge_panel

    os.environ.update(judge.env)
    resolved = (resolve or judge_panel.resolve_judge_endpoint)(judge.model)
    return {
        **resolved,
        "temperature": None,
        "max_tokens": max_tokens if max_tokens is not None else judge.max_tokens,
        "stream": judge.stream,
        # The pass's own header: a strict judge asks the hub for no
        # substitute (claudish #1839), so the probe asks the same.
        "no_failover": judge.strict,
    }


def public_record(
    record: Mapping[str, Any],
    judge: Judge,
    endpoint: Mapping[str, Any],
    verdict: str,
    reason: str,
    seconds: float,
) -> Dict[str, Any]:
    """What the probe prints: no key, no document, an answer head only."""
    from scripts.dataset.judge_panel import judge_budget

    return {
        "judge": judge.name,
        "model_requested": judge.model,
        "host": endpoint.get("host"),
        "route": endpoint.get("route"),
        "max_tokens": judge_budget(dict(endpoint)),
        "stream": bool(endpoint.get("stream")),
        "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "status_code": record.get("status_code"),
        "served_models": list(served_models(record)),
        "finish_reason": record.get("stop_reason"),
        "answer_head": str(record.get("answer") or "")[:ANSWER_HEAD],
        "prompt_tokens": record.get("prompt_tokens"),
        "completion_tokens": record.get("completion_tokens"),
        "seconds": round(seconds, 1),
        "verdict": verdict,
        "reason": reason,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "--judge",
        required=True,
        help="the judge spec, as run_cycle --judge takes it",
    )
    parser.add_argument(
        "--max-tokens",
        type=int,
        default=None,
        help="override the spec's output budget (default: the pass's own)",
    )
    parser.add_argument("--json", type=Path, help="also write the record here")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    judge = parse_judge(args.judge)
    if args.max_tokens is not None and args.max_tokens <= 0:
        raise SystemExit("--max-tokens must be a positive integer")
    from scripts.dataset.judge_panel import call_judge

    endpoint = probe_endpoint(judge, args.max_tokens)
    timeout = judge.timeout or DEFAULT_TIMEOUT
    started = time.monotonic()
    record = asyncio.run(call_judge(endpoint, PROBE_PROMPT, timeout))
    verdict, reason = classify(record, judge.model)
    public = public_record(
        record, judge, endpoint, verdict, reason, time.monotonic() - started
    )
    text = json.dumps(public, indent=1, ensure_ascii=False)
    print(text)
    if args.json:
        args.json.write_text(text + "\n", encoding="utf-8")
    return EXIT_CODES[verdict]


if __name__ == "__main__":
    sys.exit(main())
