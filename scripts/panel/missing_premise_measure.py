"""Run #3545's offline-prepared experiment; --dry-run never calls a model.

Example (run later, not during offline development)::

    python -m scripts.panel.missing_premise_measure --results-dir RESULTS --env-file ENV --output-dir argumentation_analysis/evaluation/results/missing-premise-run

Only paths below this checkout's ignored evaluation results directory accept private output.
The selection uses #4079's speaker central claims and #4081's shared
unit_states_claim overlap rule, not a new text-matching heuristic.
"""

from __future__ import annotations

import argparse
import asyncio
from collections import Counter
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from dataclasses import asdict, dataclass
import io
import json
import logging
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Iterator, Optional, Sequence

from scripts.panel.missing_premise_checks import Proposal
from scripts.panel.missing_premise_experiment import (
    Experiment,
    FolSolver,
    GeneratedProposal,
)

ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class Document:
    text: str
    units: tuple[str, ...]


def load_panel(results_dir: Path) -> list[Document]:
    from argumentation_analysis.core.shared_state import unit_extent
    from argumentation_analysis.orchestration.selection import (
        central_claim_records,
        merged_population_units,
        unit_states_claim,
    )

    groups = []
    for cycle in ("c28a", "c28d"):
        folder = results_dir / "panel_cycles" / cycle / "states"
        files = {path.name: path for path in folder.glob("*.json")}
        if not files:
            raise ValueError("a cycle has no states")
        groups.append(files)
    if groups[0].keys() != groups[1].keys():
        raise ValueError("cycle state sets differ")
    documents = []
    for name in sorted(groups[0]):
        text: Optional[str] = None
        selected: list[str] = []
        for files in groups:
            data = json.loads(files[name].read_text(encoding="utf-8"))
            raw = data.get("state", data)
            if not isinstance(raw, dict) or not isinstance(raw.get("raw_text"), str):
                raise ValueError("state lacks document text")
            current = raw["raw_text"]
            if not current.strip() or (text is not None and current != text):
                raise ValueError("missing or differing paired document text")
            text = current
            state = SimpleNamespace(**raw)
            claims, _ = central_claim_records(state)
            spans = [claim["extent"] for claim in claims if claim["extent"] is not None]
            for unit in merged_population_units(state):
                extent = unit_extent(unit, str(unit.text or ""))
                if extent is None or not any(
                    unit_states_claim(extent, span) for span in spans
                ):
                    continue
                start, end = extent
                if start < 0 or end > len(text) or start >= end:
                    continue
                passage = text[start:end]
                if passage != (unit.source_quote or unit.text):
                    continue
                if passage.strip() and passage not in selected:
                    selected.append(passage)
        assert text is not None
        documents.append(Document(text, tuple(selected[:3])))
    return documents


class ModelAdapter:
    """The client is injected; no network call occurs during construction."""

    def __init__(self, client: Any, model: str) -> None:
        self.client = client
        self.model = model
        self.served: set[str] = set()

    async def _ask(self, instruction: str, payload: str) -> dict[str, Any]:
        result = await self.client.chat.completions.create(
            model=self.model,
            messages=[
                {"role": "system", "content": instruction},
                {"role": "user", "content": payload},
            ],
            response_format={"type": "json_object"},
        )
        served = getattr(result, "model", None)
        if isinstance(served, str):
            self.served.add(served)
        value = json.loads(result.choices[0].message.content)
        if not isinstance(value, dict):
            raise ValueError("model response is not an object")
        return value

    async def generate(self, unit: str) -> Optional[GeneratedProposal]:
        data = await self._ask(
            'Find one argument and a missing unstated rule, or return {"proposal":null}. '
            "Return JSON with premises as [{formula,quote}], conclusion as {formula,quote}, "
            "and rule as {formula,sentence}. Quotes must be exact substrings of the passage. "
            "Use ONE shared predicate vocabulary across all formulas. Tweety FOL syntax: "
            "predicates CamelCase, constants lowercase, variables uppercase single letters; "
            "quantifiers forall X: (...) and exists X: (...); operators &&, ||, =>, !, <=>. "
            "One formula per field. The rule sentence must be in French. Do not invent stated premises.",
            unit,
        )
        # The prompt names the key ``proposal`` for the empty answer, and the
        # model may also wrap a filled object under it.
        if "proposal" in data:
            wrapped = data["proposal"]
            if wrapped is None:
                return None
            if not isinstance(wrapped, dict):
                raise ValueError("proposal is not an object")
            data = wrapped
        premises = data["premises"]
        conclusion = data["conclusion"]
        rule = data["rule"]
        if not isinstance(premises, list) or not premises:
            raise ValueError("no premises")
        if any(
            not isinstance(p, dict)
            or not isinstance(p.get("formula"), str)
            or not isinstance(p.get("quote"), str)
            for p in premises
        ):
            raise ValueError("invalid premises")
        if not isinstance(conclusion, dict) or not isinstance(rule, dict):
            raise ValueError("invalid conclusion or rule")
        if any(
            not isinstance(v, str)
            for v in (
                conclusion.get("formula"),
                conclusion.get("quote"),
                rule.get("formula"),
                rule.get("sentence"),
            )
        ):
            raise ValueError("invalid fields")
        return GeneratedProposal(
            Proposal(
                tuple(p["formula"] for p in premises),
                conclusion["formula"],
                rule["formula"],
            ),
            tuple(p["quote"] for p in premises),
            conclusion["quote"],
            rule["sentence"],
        )

    async def document_check(self, document: str, rule: str) -> Optional[bool]:
        data = await self._ask(
            "Is the rule stated anywhere in the entire document, even in different words? "
            'Return JSON {"stated": true}, {"stated": false}, or {"stated": null} if uncertain.',
            json.dumps({"rule": rule, "document": document}, ensure_ascii=False),
        )
        value = data.get("stated")
        return value if type(value) is bool else None


@contextmanager
def quiet() -> Iterator[None]:
    """Swallow library output, which can carry source-derived formulas.

    The sinks are real UTF-8 text streams: ``setup_logging`` runs on import and
    calls ``reconfigure`` on stdout, which ``io.StringIO`` does not have.
    """
    with io.TextIOWrapper(io.BytesIO(), encoding="utf-8") as sink:
        with redirect_stdout(sink), redirect_stderr(sink):
            yield


def nothing_measured(summary: dict[str, Any]) -> bool:
    """Calls that all failed are not a count of zero findings."""
    failed: int = summary["reasons"]["generator_error"]
    return failed > 0 and failed == summary["units"]


def safe_output_dir(path: Path) -> Path:
    base = (ROOT / "argumentation_analysis/evaluation/results").resolve()
    target = path.resolve()
    if target == base or base not in target.parents:
        raise ValueError(
            "output directory must be below the checkout's ignored results directory"
        )
    return target


async def measure(
    documents: Sequence[Document], adapter: ModelAdapter, solver_factory: Any
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    experiment = Experiment(adapter.generate, adapter.document_check)
    counts: Counter[str] = Counter()
    errors: Counter[str] = Counter()
    retained: list[dict[str, Any]] = []
    documents_kept = 0
    for number, doc in enumerate(documents):
        findings = await experiment.inspect(doc.text, doc.units, solver_factory)
        kept = 0
        for index, finding in enumerate(findings):
            counts[finding.reason] += 1
            if finding.error_type:
                errors[finding.error_type] += 1
            if finding.reason == "kept" and finding.proposal is not None:
                kept += 1
                retained.append(
                    {
                        "document": f"doc_{number:02d}",
                        "unit": index,
                        "passage": doc.units[index],
                        "proposal": asdict(finding.proposal),
                    }
                )
        documents_kept += int(kept > 0)
    return {
        "documents": len(documents),
        "units": sum(len(d.units) for d in documents),
        "proposals": sum(counts.values())
        - counts["no_proposal"]
        - counts["generator_error"],
        "reasons": {
            reason: counts[reason]
            for reason in (
                "no_proposal",
                "generator_error",
                "quote_not_anchored",
                "invalid_formula",
                "conclusion_predicate_absent",
                "solver_error",
                "premises_entail",
                "augmented_entail",
                "augmented_consistent",
                "rule_entails",
                "solver_unknown_premises_entail",
                "solver_unknown_augmented_entail",
                "solver_unknown_augmented_consistent",
                "solver_unknown_rule_entails",
                "document_check_error",
                "document_check_unknown",
                "rule_stated",
                "kept",
            )
        },
        "kept": len(retained),
        "error_types": dict(errors),
        "served": sorted(adapter.served),
        "documents_with_kept": documents_kept,
    }, retained


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results-dir", required=True, type=Path)
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--env-file", type=Path)
    parser.add_argument("--model", default="gpt-6-luna")
    parser.add_argument("--key-var", default="OPENAI_API_KEY")
    parser.add_argument("--url-var", default="OPENAI_BASE_URL")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    logging.disable(logging.CRITICAL)
    stage = "load_panel"
    try:
        documents = load_panel(args.results_dir)
        if args.dry_run:
            print(
                json.dumps(
                    {
                        "documents": len(documents),
                        "units": sum(len(d.units) for d in documents),
                        "documents_with_units": sum(bool(d.units) for d in documents),
                        "model_calls": 0,
                    }
                )
            )
            return 0
        stage = "configuration"
        if args.output_dir is None or args.env_file is None:
            raise ValueError("output-dir and env-file are required")
        target = safe_output_dir(args.output_dir)
        if target.exists():
            raise ValueError("output directory already exists")
        from dotenv import dotenv_values

        values = dotenv_values(args.env_file)
        key = values.get(args.key_var)
        url = values.get(args.url_var)
        if not key or not url:
            raise ValueError("endpoint configuration missing")
        with quiet():
            stage = "client"
            # The single AsyncOpenAI constructor (#2391).
            from argumentation_analysis.core.utils.network_utils import (
                build_async_openai_client,
            )

            client = build_async_openai_client(api_key=key, base_url=url, max_retries=0)
            stage = "jvm"
            from argumentation_analysis.core import jvm_setup
            from argumentation_analysis.agents.core.logic.fol_handler import FOLHandler
            from argumentation_analysis.agents.core.logic.fol_logic_agent import (
                FOLLogicAgent,
            )
            from argumentation_analysis.agents.core.logic.tweety_initializer import (
                TweetyInitializer,
            )

            if not jvm_setup.initialize_jvm():
                raise ValueError("JVM unavailable")
            initializer = TweetyInitializer()  # type: ignore[no-untyped-call]
            initializer.ensure_jvm_and_components_are_ready()  # type: ignore[no-untyped-call]
            factory = lambda: FolSolver(
                FOLHandler(initializer), FOLLogicAgent.extract_fol_metadata
            )
            stage = "measure"
            summary, findings = asyncio.run(
                measure(documents, ModelAdapter(client, args.model), factory)
            )
        if nothing_measured(summary):
            # No output directory: the same command can be run again.
            print(json.dumps(summary, sort_keys=True))
            print("Nothing measured: every proposal call failed.")
            return 3
        stage = "write"
        target.mkdir(parents=True, exist_ok=False)
        (target / "findings.json").write_text(
            json.dumps(findings, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(json.dumps(summary, sort_keys=True))
        return 0
    except Exception as exc:
        # The stage and the type only: a message could carry source text.
        print(f"Experiment failed at {stage}: {type(exc).__name__}")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
