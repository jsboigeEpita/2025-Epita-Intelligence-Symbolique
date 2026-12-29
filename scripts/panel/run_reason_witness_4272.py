"""Run five paired #4272 witness draws on the designated local model only.

This does not prove that the server honours its requested seeds. Keep the
returned IDs and model names with the outputs, and inspect them before claiming
independent draws. The model's availability must be checked separately before
starting. Results are saved incrementally in a new file under .tmp/.
"""

import argparse
import asyncio
import hashlib
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any, TextIO

ROOT = Path.cwd()
if not (ROOT / "argumentation_analysis").is_dir():
    raise RuntimeError("Run this probe from the repository root")
sys.path.insert(0, str(ROOT))

from argumentation_analysis.core.utils.network_utils import build_async_openai_client
from argumentation_analysis.services.llm_cache import (
    cached_raw_chat_completion,
    get_cache_mode,
)
from scripts.panel.reason_witness_4272 import parse_reply, prompt

ENDPOINT = "http://192.168.0.47:5002/v1"
SEEDS = (427201, 427202, 427203, 427204, 427205)


def require_daytime() -> None:
    now = datetime.now(timezone.utc)
    if now.date().isoformat() < "2026-12-29" or not 8 <= now.hour < 19:
        raise RuntimeError("Outside the authorized local-model day window")


async def run(model: str, output: TextIO, client: Any) -> dict[str, Any]:
    require_daytime()
    if not model.strip():
        raise ValueError("An explicitly verified local model ID is required")
    if get_cache_mode() != "off":
        raise RuntimeError("The paired witness requires LLM_CACHE_MODE=off")
    manifest: dict[str, Any] = {
        "endpoint": ENDPOINT,
        "requested_model": model,
        "utc": datetime.now(timezone.utc).isoformat(),
        "head": subprocess.check_output(
            ["git", "rev-parse", "HEAD"], text=True
        ).strip(),
        "prompt_sha256": {
            arm: hashlib.sha256(prompt(arm == "twin").encode("utf-8")).hexdigest()
            for arm in ("full", "twin")
        },
        "completed": False,
        "draws": [],
    }

    def persist() -> None:
        output.seek(0)
        json.dump(manifest, output, ensure_ascii=False, indent=2)
        output.truncate()
        output.flush()

    persist()

    async def checked_health(**kwargs: Any) -> Any:
        response = await client.chat.completions.with_raw_response.create(**kwargs)
        if response.status_code != 200:
            raise RuntimeError(f"HTTP {response.status_code}")
        return response.parse()

    health_client = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=checked_health))
    )
    try:
        await asyncio.wait_for(
            cached_raw_chat_completion(
                health_client,
                model=model,
                messages=[{"role": "user", "content": "Reply with OK."}],
                max_tokens=16,
            ),
            timeout=180,
        )
    except Exception as exc:
        status = getattr(exc, "status_code", None)
        cause = type(exc).__name__ + (
            f" HTTP {status}" if isinstance(status, int) else ""
        )
        manifest["health_error"] = cause
        persist()
        raise RuntimeError(f"Neutral health call failed: {cause}") from exc
    manifest["health_ok"] = True
    persist()
    for seed in SEEDS:
        draw: dict[str, Any] = {"seed": seed, "full": None, "twin": None, "calls": {}}
        manifest["draws"].append(draw)
        persist()
        for arm in ("full", "twin"):
            require_daytime()
            try:
                response = await asyncio.wait_for(
                    cached_raw_chat_completion(
                        client,
                        model=model,
                        messages=[{"role": "user", "content": prompt(arm == "twin")}],
                        temperature=0.7,
                        seed=seed,
                        max_tokens=2048,
                    ),
                    timeout=180,
                )
                content = response.choices[0].message.content or ""
                call: dict[str, Any] = {
                    "response_id": response.id,
                    "served_model": response.model,
                    "finish_reason": response.choices[0].finish_reason,
                    "raw": content,
                    "utc": datetime.now(timezone.utc).isoformat(),
                }
                try:
                    parsed = parse_reply(content)
                    if not isinstance(parsed, dict):
                        raise ValueError("reply is not a JSON object")
                    draw[arm] = parsed
                except (ValueError, TypeError) as exc:
                    call["parse_error"] = str(exc)
                draw["calls"][arm] = call
            except Exception as exc:
                draw["calls"][arm] = {"error": f"{type(exc).__name__}: {exc}"}
            persist()
    manifest["completed"] = True
    persist()
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", required=True, help="verified local model ID")
    parser.add_argument("--output", type=Path, required=True, help="new .tmp result")
    args = parser.parse_args()
    require_daytime()
    if not args.model.strip():
        raise SystemExit("A verified local model ID is required")
    target = args.output.resolve()
    if not target.is_relative_to((ROOT / ".tmp").resolve()) or target.exists():
        raise SystemExit("Output must be a new file under .tmp")
    from dotenv import dotenv_values

    api_key = dotenv_values(ROOT / ".env").get("OPENAI_API_KEY")
    if not api_key or not api_key.strip():
        raise SystemExit("The checkout .env must contain a local model API key")

    async def execute(output: TextIO) -> dict[str, Any]:
        client = build_async_openai_client(
            api_key=api_key, base_url=ENDPOINT, max_retries=0
        )
        try:
            return await run(args.model, output, client)
        finally:
            await client.close()

    with target.open("x", encoding="utf-8") as output:
        result = asyncio.run(execute(output))
    return (
        0
        if all(
            draw["full"] is not None and draw["twin"] is not None
            for draw in result["draws"]
        )
        else 1
    )


if __name__ == "__main__":
    raise SystemExit(main())
