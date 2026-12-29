"""Local-only paired probe for #4271; run the same script on base and PR.

Each invocation records five units from each invented passage. Run twice on
base and once on the candidate, then compare the final labels per unit; retain
missing, failed and budget-capped results as unmeasurable, not agreements.
This instrument does not score language or replace the required human reading.
"""

import argparse
import asyncio
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Awaitable, Callable, TextIO

ROOT = Path.cwd()
if not (ROOT / "argumentation_analysis").is_dir():
    raise RuntimeError("Run this probe from the repository root")
sys.path.insert(0, str(ROOT))

PASSAGES = {
    "fr": [
        "La bibliothèque devrait ouvrir plus tôt, car les étudiants attendent dehors chaque matin.",
        "Deux personnes ont rendu leur livre en retard ; personne ne respecte jamais les règles.",
        "Une salle silencieuse aiderait les lecteurs, même si les travaux de groupe restent utiles.",
        "Le maire aime cette idée ; elle est donc forcément bonne.",
        "Si le budget manque, commençons par une permanence hebdomadaire.",
    ],
    "en": [
        "The town should plant more trees because summer streets are increasingly hot.",
        "Two trees died last year, so every planting project is doomed to fail.",
        "Shade would help pedestrians, although maintenance also costs money.",
        "A famous actor supports the plan, therefore it must be the best option.",
        "If funds are limited, the town could begin with one street.",
    ],
}


def configure_local_route(model: str) -> None:
    """Never fall through to a paid provider or start before the day window."""
    now = datetime.now(timezone.utc)
    if now.date().isoformat() < "2026-12-29" or not 8 <= now.hour < 19:
        raise RuntimeError("Outside the authorized local-model day window")
    if not model.strip():
        raise ValueError("An explicitly verified local model ID is required")
    from dotenv import dotenv_values

    api_key = dotenv_values(ROOT / ".env").get("OPENAI_API_KEY")
    if not api_key or not api_key.strip():
        raise RuntimeError("The checkout .env must contain a local model API key")
    for key in list(os.environ):
        if key.startswith(
            ("ANTHROPIC_", "OPENROUTER_", "AZURE_OPENAI_", "OPENAI_")
        ) or key.lower() in {"http_proxy", "https_proxy", "all_proxy"}:
            os.environ.pop(key)
    os.environ["NO_PROXY"] = "192.168.0.47"
    os.environ["OPENAI_API_KEY"] = api_key
    os.environ["OPENAI_BASE_URL"] = "http://192.168.0.47:5002/v1"
    os.environ["OPENAI_CHAT_MODEL_ID"] = model
    os.environ["LLM_CACHE_MODE"] = "off"


async def run(model: str, output: TextIO) -> dict[str, Any]:
    configure_local_route(model)
    from semantic_kernel import Kernel
    from argumentation_analysis.core.llm_service import (
        create_llm_service,
        resolve_chat_endpoint,
    )
    from argumentation_analysis.plugins.fallacy_workflow_plugin import (
        FallacyWorkflowPlugin,
    )
    from argumentation_analysis.orchestration.invoke_callables import (
        _generate_counters_for_targets,
    )

    # #4308 — the client goes through the single constructor (#2391): a client
    # built beside it bypasses the repair of #2387, and #4247 counts the model
    # requests that reach the accounting point.
    from argumentation_analysis.core.utils.network_utils import (
        build_async_openai_client,
    )

    # Imports may load dotenv files. Reassert the local-only route afterwards.
    configure_local_route(model)
    _, endpoint, resolved_model = resolve_chat_endpoint()
    if endpoint != "http://192.168.0.47:5002/v1" or resolved_model != model:
        raise RuntimeError(
            "Resolved route does not match the authorized local endpoint"
        )
    service = create_llm_service(
        service_id="fallacy_widenet", model_id=model, force_authentic=True
    )
    kernel = Kernel()
    kernel.add_service(service)
    taxonomy = ROOT / "argumentation_analysis/data/argumentum_fallacies_taxonomy.csv"
    plugin = FallacyWorkflowPlugin(
        master_kernel=kernel, llm_service=service, taxonomy_file_path=str(taxonomy)
    )
    lock = asyncio.Lock()
    original_call = plugin._llm_call_with_cap_refusal

    async def serial_call(
        call: Callable[[Any], Awaitable[Any]], settings: Any, label: str
    ) -> Any:
        async with lock:
            configure_local_route(model)
            return await original_call(call, settings, label)

    setattr(plugin, "_llm_call_with_cap_refusal", serial_call)
    client = build_async_openai_client(
        api_key=os.environ["OPENAI_API_KEY"], base_url=endpoint
    )
    result: dict[str, Any] = {
        "model": model,
        "endpoint": endpoint,
        "utc": datetime.now(timezone.utc).isoformat(),
        "head": subprocess.check_output(
            ["git", "rev-parse", "HEAD"], text=True
        ).strip(),
        "completed": False,
        "records": [],
    }

    def persist() -> None:
        output.seek(0)
        json.dump(result, output, ensure_ascii=False, indent=2)
        output.truncate()
        output.flush()

    persist()
    try:
        for language, units in PASSAGES.items():
            for index, unit in enumerate(units):
                configure_local_route(model)
                record: dict[str, Any] = {
                    "id": f"{language}_{index + 1}",
                    "passage": unit,
                }
                try:
                    raw = await asyncio.wait_for(
                        plugin.run_guided_analysis(
                            argument_text=unit, allow_no_proposition=True
                        ),
                        timeout=600,
                    )
                    record["descent"] = json.loads(raw)
                except Exception as exc:
                    record["descent_error"] = f"{type(exc).__name__}: {exc}"
                try:
                    configure_local_route(model)
                    record["counters"] = await asyncio.wait_for(
                        _generate_counters_for_targets(
                            client, model, [unit], target_ids=[record["id"]]
                        ),
                        timeout=180,
                    )
                except Exception as exc:
                    record["counter_error"] = f"{type(exc).__name__}: {exc}"
                result["records"].append(record)
                persist()
        result["completed"] = True
        persist()
    finally:
        await client.close()
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--model", required=True, help="verified model ID on the local endpoint"
    )
    parser.add_argument(
        "--output", type=Path, required=True, help="new gitignored result file"
    )
    args = parser.parse_args()
    target = args.output.resolve()
    if not target.is_relative_to((ROOT / ".tmp").resolve()):
        raise SystemExit(
            "Results must stay in the repository's gitignored .tmp directory"
        )
    if target.exists():
        raise SystemExit("Refusing to overwrite an existing result")
    configure_local_route(args.model)
    with target.open("x", encoding="utf-8") as output:
        asyncio.run(run(args.model, output))


if __name__ == "__main__":
    main()
