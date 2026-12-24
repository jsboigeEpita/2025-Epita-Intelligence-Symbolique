#!/usr/bin/env python3
"""#4040 (item 282) — is the neural tier's answer repeatable, and may it say
« none »?

Free, no paid call: the self-hosted tier, read on the RECORDED texts of a
panel cycle. The instrument runs the phase as the pipeline calls it, once per
arm per document, and records what each chunk answered.

The two questions, and the rule that decides a setting:

* **(a)** with ``temperature=0`` — the route's own sampling gave two
  identical draws of the same document 46 of 100 identical labels (item 273)
  — how many labels hold between two identical draws?
* **(b)** the same, with the document allowed to answer « none » (a passage
  that states propositions but commits none of the taxonomy's moves) — which
  findings go, and were they right to stay?

A setting is kept if **at least 85 labels of 100 hold** and **no more than
2 of the 20 hand-read findings were right to stay**.

Arms
----
``default``
    the route's own sampling, no abstention offered (the control).
``t0a`` / ``t0b``
    ``temperature=0``, no abstention — two identical draws.
``t0n_a`` / ``t0n_b``
    ``temperature=0`` AND the abstention offered — two identical draws.

The arm is applied by patching the two seams of the tier (the pinned
settings and the guided analysis), so the code under test is the production
code: the plugin, the prompt and the reply reader are the ones that ship.

What is recorded
----------------
Per document and arm: the per-chunk outcome (the chunk's sha1 prefix, the
kind — a detection, a verdict, an abstention — and the taxonomy node id and
name the reply gave), and the call telemetry (the temperature and seed sent,
the model served, the finish reason, the completion tokens, the duration).

**No corpus text reaches the output.** The chunk texts are written only when
``--dump-chunks`` is given, and then to a directory the operator chooses:
they are corpus plaintext and must stay out of git (the dataset privacy
rules).

Usage::

    python scripts/panel/neural_tier_stability_4040.py \\
        --states <panel_cycles/c28a/states> --out <scratch>/results.jsonl \\
        [--arms t0a,t0b] [--docs 0,1,2] [--dump-chunks <scratch>/chunks]

Exit codes: ``0`` the run happened; ``2`` no state file was loaded (no
measure at all); ``3`` a call failed on every document (no measure either).
"""

import argparse
import asyncio
import glob
import hashlib
import json
import os
import pathlib
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(ROOT / ".env")
os.environ["LLM_CACHE_MODE"] = "off"

import openai.resources.chat.completions as oc  # noqa: E402

#: The arms of the measure: (name, temperature or None, offer the abstention).
ARMS = (
    ("default", None, False),
    ("t0a", 0.0, False),
    ("t0b", 0.0, False),
    ("t0n_a", 0.0, True),
    ("t0n_b", 0.0, True),
)

CALLS = []
OUTCOMES = []
CHUNKS = []

_CREATE = oc.AsyncCompletions.create
_GUIDED = None
_PINNED = None
_SINGLE = None
_ARM = {"temperature": None, "none": False}


async def _recording_create(self, *args, **kwargs):
    """Record what the SDK was actually asked, and what came back."""
    started = time.monotonic()
    record = {
        "asked": kwargs.get("model"),
        "temperature_sent": kwargs.get("temperature", "<absent>"),
        "seed_sent": kwargs.get("seed", "<absent>"),
        "max_tokens": kwargs.get("max_tokens") or kwargs.get("max_completion_tokens"),
    }
    try:
        response = await _CREATE(self, *args, **kwargs)
    except BaseException as error:  # noqa: BLE001 — the failure is the record
        record.update(
            status=type(error).__name__, s=round(time.monotonic() - started, 2)
        )
        CALLS.append(record)
        raise
    usage = response.usage
    details = getattr(usage, "completion_tokens_details", None) if usage else None
    record.update(
        status="ok",
        s=round(time.monotonic() - started, 2),
        served=response.model,
        finish=[choice.finish_reason for choice in response.choices],
        completion_tokens=usage.completion_tokens if usage else None,
        reasoning_tokens=getattr(details, "reasoning_tokens", None),
    )
    CALLS.append(record)
    return response


def _install_patches():
    """Patch the two seams of the tier, and record each chunk's outcome."""
    global _GUIDED, _PINNED, _SINGLE

    from argumentation_analysis.plugins import (
        fallacy_workflow_plugin as plugin_module,
    )

    _GUIDED = plugin_module.FallacyWorkflowPlugin.run_guided_analysis
    _PINNED = plugin_module.FallacyWorkflowPlugin._pinned_settings
    _SINGLE = plugin_module.FallacyWorkflowPlugin._one_shot_single_call

    async def _recording_single(self, windowed_text, **kwargs):
        outcome = await _SINGLE(self, windowed_text, **kwargs)
        fallacy = outcome.get("fallacy")
        if fallacy is not None:
            fallacy = self._with_taxonomy_node(fallacy)
        OUTCOMES.append(
            {
                "chunk": hashlib.sha1(windowed_text.encode("utf-8")).hexdigest()[:10],
                "chars": len(windowed_text),
                "kind": outcome.get("kind"),
                "name": fallacy.fallacy_type if fallacy else None,
                "pk": fallacy.taxonomy_pk if fallacy else None,
                "move_author": fallacy.move_author if fallacy else None,
                "explanation": (fallacy.explanation or "")[:600] if fallacy else None,
                "quote": (fallacy.problematic_quote or "")[:400] if fallacy else None,
            }
        )
        CHUNKS.append(windowed_text)
        return outcome

    async def _guided(self, *args, **kwargs):
        kwargs["allow_no_fallacy"] = _ARM["none"]
        return await _GUIDED(self, *args, **kwargs)

    def _pinned(self, settings):
        settings = _PINNED(self, settings)
        temperature = _ARM["temperature"]
        settings.temperature = None if temperature is None else temperature
        return settings

    plugin_module.FallacyWorkflowPlugin._one_shot_single_call = _recording_single
    plugin_module.FallacyWorkflowPlugin.run_guided_analysis = _guided
    plugin_module.FallacyWorkflowPlugin._pinned_settings = _pinned


async def _run(states, arms, out_path, dump_chunks, docs):
    from argumentation_analysis.orchestration.invoke_callables import (
        _invoke_camembert_fallacy,
    )

    failures = 0
    for index, path in enumerate(states):
        if docs and index not in docs:
            continue
        text = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))["raw_text"]
        for arm, temperature, none in arms:
            _ARM["temperature"] = temperature
            _ARM["none"] = none
            CALLS.clear()
            OUTCOMES.clear()
            CHUNKS.clear()
            started = time.monotonic()
            result = await _invoke_camembert_fallacy(text, {})
            if dump_chunks:
                dump_chunks.mkdir(parents=True, exist_ok=True)
                for position, chunk_text in enumerate(CHUNKS):
                    (dump_chunks / f"{arm}_s{index}_c{position}.txt").write_text(
                        chunk_text, encoding="utf-8"
                    )
            line = {
                "doc": index,
                "chars": len(text),
                "arm": arm,
                "wall_s": round(time.monotonic() - started, 1),
                "found": sorted(result.get("detected_fallacies", {})),
                "status": result.get("status"),
                "method": result.get("extraction_method"),
                "degradation": result.get("degradation_reason"),
                "outcomes": list(OUTCOMES),
                "calls": list(CALLS),
                "ended_utc": time.strftime("%H:%M:%SZ", time.gmtime()),
            }
            with out_path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(line, ensure_ascii=False) + "\n")
            kinds = {}
            for outcome in OUTCOMES:
                kinds[outcome["kind"]] = kinds.get(outcome["kind"], 0) + 1
            print(
                f"s{index} {arm}: {line['wall_s']}s, {len(line['calls'])} calls, "
                f"{len(line['found'])} labels, kinds={kinds}, "
                f"temp={sorted({str(c.get('temperature_sent')) for c in CALLS})}, "
                f"served={sorted({str(c.get('served')) for c in CALLS})}",
                flush=True,
            )
            if line["calls"] and all(c.get("status") != "ok" for c in line["calls"]):
                failures += 1
    return failures


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--states",
        required=True,
        help="the directory of recorded panel states (the .json files)",
    )
    parser.add_argument("--out", required=True, help="the JSONL of the run")
    parser.add_argument(
        "--arms",
        default=",".join(name for name, _t, _n in ARMS),
        help="the arms to run, comma separated",
    )
    parser.add_argument(
        "--docs",
        default="",
        help="the document indexes to run, comma separated (default: all)",
    )
    parser.add_argument(
        "--dump-chunks",
        default="",
        help="a directory for the chunk TEXTS (corpus plaintext: keep it out "
        "of git); empty writes none",
    )
    args = parser.parse_args()

    states = sorted(glob.glob(str(pathlib.Path(args.states) / "*.json")))
    if not states:
        print(f"no state file under {args.states}", file=sys.stderr)
        raise SystemExit(2)
    wanted = {name.strip() for name in args.arms.split(",") if name.strip()}
    arms = tuple(arm for arm in ARMS if arm[0] in wanted)
    if not arms:
        print(f"no arm matches {args.arms}", file=sys.stderr)
        raise SystemExit(2)
    docs = {int(value) for value in args.docs.split(",") if value.strip()}

    out_path = pathlib.Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    dump_chunks = pathlib.Path(args.dump_chunks) if args.dump_chunks else None

    oc.AsyncCompletions.create = _recording_create
    _install_patches()
    failures = asyncio.run(_run(states, arms, out_path, dump_chunks, docs))
    if failures:
        print(f"{failures} document/arm had no successful call", file=sys.stderr)
        raise SystemExit(3)


if __name__ == "__main__":
    main()
