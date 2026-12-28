"""Probe thinking modes on Anthropic's OpenAI-compatible endpoint (#3658).

Successful requests are billable. Nothing is sent without --confirm-spend.
"""

import argparse
import os


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", required=True)
    parser.add_argument("--confirm-spend", action="store_true")
    args = parser.parse_args()
    if not args.confirm_spend:
        parser.error("successful calls cost money; pass --confirm-spend to proceed")
    from openai import OpenAI, APIStatusError

    # #4247 — the accounting point: this call spends the cluster's
    # key, and a raw call spends it with no counter and no cost.
    from argumentation_analysis.services.llm_cache import (
        cached_raw_chat_completion_sync,
    )

    client = OpenAI(
        api_key=os.environ["ANTHROPIC_API_KEY"],
        base_url="https://api.anthropic.com/v1",
        max_retries=0,
    )
    for mode in ("disabled", "enabled", "between_tools", "adaptive", "auto"):
        thinking: dict[str, str | int] = {"type": mode}
        if mode == "enabled":
            thinking["budget_tokens"] = 1024
        try:
            cached_raw_chat_completion_sync(
                client,
                model=args.model,
                messages=[{"role": "user", "content": "Reply OK."}],
                max_tokens=1100,
                extra_body={"thinking": thinking},
            )
        except APIStatusError as exc:
            print(f"{mode}: HTTP {exc.status_code}")
        else:
            print(f"{mode}: accepted (billable)")


if __name__ == "__main__":
    main()
