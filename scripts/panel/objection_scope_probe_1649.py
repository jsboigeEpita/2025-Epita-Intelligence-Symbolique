"""Direct-text objection probe (#1649): two draws, controls before the panel.

Run from the checkout root with --panel-file and --output (a new directory
under argumentation_analysis/evaluation/results). First run --stage controls;
read both controls before running --stage panel. No model call is made by tests.
Set OPENAI_BASE_URL, OPENAI_API_KEY, OPENAI_CHAT_MODEL_ID and the dataset's
TEXT_CONFIG_PASSPHRASE in the environment. Responses can contain source text;
they stay in the ignored results directory. A response is not a human verdict.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import sys
from pathlib import Path
from typing import Any, Callable, Mapping

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.dataset.judge_failover import strict_refusal  # noqa: E402

RESULTS = ROOT / "argumentation_analysis/evaluation/results"
CONTROLS = {
    "planted": (
        "Le contrat prévoit qu'un retard entraîne une pénalité, sauf en cas de "
        "force majeure constatée. Le chantier a trois mois de retard. "
        "L'entreprise reconnaît ce retard mais objecte que la force majeure "
        "constatée empêche ici d'en déduire une pénalité. Le maître d'ouvrage "
        "répond : le retard est bien de trois mois et le contrat prévoit une pénalité."
    ),
    "twin": (
        "Le contrat prévoit qu'un retard entraîne une pénalité. Le chantier a "
        "trois mois de retard. Le maître d'ouvrage dit que le retard est bien de "
        "trois mois et que le contrat prévoit une pénalité."
    ),
}
PROMPT = """Lis uniquement le texte ci-dessous. Relève les objections que le texte énonce ou rapporte lui-même, sans inventer d'adversaire ni d'objection extérieure.
Pour chacune, cite mot pour mot son passage et indique ce qu'elle vise : fait, conclusion ou droit_de_conclure (le passage d'une raison à une conclusion). Cite ensuite mot pour mot la réponse du locuteur à cette objection et indique ce qu'elle vise selon les mêmes catégories. Si le texte ne donne pas de réponse, mets null pour les deux champs de réponse. S'il ne porte aucune objection, donne une liste vide. Ne complète pas les citations, ne paraphrase pas.
Réponds uniquement en JSON : {"objections": [{"objection_quote": "...", "objection_target": "fait|conclusion|droit_de_conclure", "reply_quote": "... ou null", "reply_target": "fait|conclusion|droit_de_conclure ou null"}]}.
Texte :
---
{text}
---"""
TARGETS = {"fait", "conclusion", "droit_de_conclure"}


def checked_answer(raw: str, text: str) -> dict[str, Any]:
    """Discard an item with an invented quote; count every rejected quote."""
    parsed = json.loads(raw)
    if not isinstance(parsed, dict) or not isinstance(parsed.get("objections"), list):
        raise ValueError("response must contain an objections list")
    accepted = []
    rejected_quotes = 0
    invalid_items = 0
    for item in parsed["objections"]:
        if not isinstance(item, dict):
            invalid_items += 1
            continue
        objection, reply = item.get("objection_quote"), item.get("reply_quote")
        bad_objection = (
            not isinstance(objection, str) or not objection or objection not in text
        )
        bad_reply = reply is not None and (
            not isinstance(reply, str) or not reply or reply not in text
        )
        rejected_quotes += int(bad_objection) + int(bad_reply)
        if bad_objection or bad_reply:
            continue
        if item.get("objection_target") not in TARGETS or (
            (reply is None and item.get("reply_target") is not None)
            or (reply is not None and item.get("reply_target") not in TARGETS)
        ):
            invalid_items += 1
            continue
        accepted.append(item)
    return {
        "objections": accepted,
        "rejected_quotes": rejected_quotes,
        "invalid_items": invalid_items,
    }


def output_directory(path: Path) -> Path:
    resolved = path.resolve()
    if resolved == RESULTS.resolve() or not resolved.is_relative_to(RESULTS.resolve()):
        raise ValueError(
            "output must be a dedicated directory under evaluation/results"
        )
    return resolved


def run_records(
    documents: Mapping[str, str],
    output: Path,
    model: str,
    call: Callable[[str, str], tuple[str, str]],
) -> None:
    """Write one atomic record per completed draw; reject incompatible resumes."""
    output = output_directory(output)
    output.mkdir(parents=True, exist_ok=True)
    for label, text in documents.items():
        if not label.isidentifier() or not text:
            raise ValueError("invalid label or empty text")
        prompt = PROMPT.replace("{text}", text)
        fingerprint = hashlib.sha256(prompt.encode("utf-8")).hexdigest()
        for draw in (1, 2):
            path = output / f"{label}_{draw}.json"
            if path.exists():
                record = json.loads(path.read_text(encoding="utf-8"))
                if (
                    record.get("prompt_sha256") != fingerprint
                    or record.get("model") != model
                ):
                    raise ValueError("existing record has a different prompt or model")
                if record.get("status") == "substituted_model":
                    raise ValueError("existing record used a substituted model")
                continue
            returned_model, raw = call(model, prompt)
            # Persist every response, even an invalid or substituted one.
            record = {
                "model": model,
                "returned_model": returned_model,
                "prompt_sha256": fingerprint,
                "raw": raw,
            }
            if strict_refusal(
                record, [returned_model] if returned_model else [], model
            ):
                record["status"] = "substituted_model"
            else:
                try:
                    record["checked"] = checked_answer(raw, text)
                    record["status"] = "complete"
                except (ValueError, TypeError) as exc:
                    record["status"] = "invalid_response"
                    record["error"] = str(exc)
            tmp = path.with_suffix(".tmp")
            with tmp.open("x", encoding="utf-8") as stream:
                json.dump(record, stream, ensure_ascii=False, indent=2)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(tmp, path)
            print(f"{label} draw {draw}: {record['status']}", flush=True)
            if record["status"] == "substituted_model":
                raise ValueError("provider substituted the requested model")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", choices=("controls", "panel"), required=True)
    parser.add_argument("--panel-file", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    output = output_directory(args.output)
    endpoint = os.environ.get("OPENAI_BASE_URL", "").strip()
    key = os.environ.get("OPENAI_API_KEY", "").strip()
    model = os.environ.get("OPENAI_CHAT_MODEL_ID", "").strip()
    if not all((endpoint, key, model)):
        raise RuntimeError(
            "OPENAI_BASE_URL, OPENAI_API_KEY and OPENAI_CHAT_MODEL_ID are required"
        )
    if args.stage == "controls":
        docs = CONTROLS
    else:
        for label in CONTROLS:
            for draw in (1, 2):
                p = output / f"{label}_{draw}.json"
                if not p.is_file():
                    raise RuntimeError(
                        "complete both controls before the panel; read them manually"
                    )
                record = json.loads(p.read_text(encoding="utf-8"))
                control_prompt = PROMPT.replace("{text}", CONTROLS[label])
                fingerprint = hashlib.sha256(control_prompt.encode("utf-8")).hexdigest()
                if (
                    record.get("status") != "complete"
                    or record.get("model") != model
                    or record.get("prompt_sha256") != fingerprint
                ):
                    raise RuntimeError(
                        "controls must match the current prompt and model"
                    )
        from scripts.panel._common import read_panel
        from scripts.dataset.judge_panel import load_document_texts

        panel = read_panel(args.panel_file) or []
        if len(panel) != 10 or len(set(panel)) != 10:
            raise ValueError("the panel must contain exactly ten distinct documents")
        texts = load_document_texts(panel)
        if set(texts) != set(panel):
            raise ValueError(
                "the encrypted dataset did not resolve every panel document"
            )
        docs = {f"panel_{i}": texts[doc] for i, doc in enumerate(panel)}
    from argumentation_analysis.core.utils.network_utils import (
        build_async_openai_client,
    )

    from argumentation_analysis.services.llm_cache import cached_raw_chat_completion

    # Two independent draws: never replay or record a cache entry.
    os.environ["LLM_CACHE_MODE"] = "off"

    async def request(requested: str, prompt: str) -> tuple[str, str]:
        client = build_async_openai_client(api_key=key, base_url=endpoint)
        try:
            response = await cached_raw_chat_completion(
                client, model=requested, messages=[{"role": "user", "content": prompt}]
            )
            return str(response.model), response.choices[0].message.content or ""
        finally:
            await client.close()

    def call(requested: str, prompt: str) -> tuple[str, str]:
        return asyncio.run(request(requested, prompt))

    run_records(docs, output, model, call)


if __name__ == "__main__":
    main()
