"""Stakes & Stakeholders extraction specialist (Track TT #723).

Analyses discourse to identify:
- Stakes: what issues are at play (economic, political, ideological...)
- Stakeholders: which parties are engaged, with their stance
- Rhetorical register: the overall discourse strategy
- Discursive arena: the context/platform of the discourse

Uses LLM via OpenAI client with a structured JSON prompt.
Privacy: by default `deanonymized=True` (consistent with the working state), so the
prompt asks for REAL stakeholder names from source metadata — pseudonymised
references (Speaker_A, Group_X) are only emitted with `deanonymized=False`. Either
way, outputs are working artifacts: they leave the machine only through
`evaluation/sanitize_state.py` (`sanitize_state`, the unique export guard).
"""

import json
import logging
from typing import Any, Awaitable, Callable, Dict, List, Optional

from argumentation_analysis.config.settings import DEFAULT_CHAT_MODEL_ID
from argumentation_analysis.core.metadata_prompt import metadata_prompt_value
from argumentation_analysis.core.reading_window import (
    LLM_EXTRACTION_WINDOW,
    selected_text,
)
from argumentation_analysis.services.llm_cache import cached_raw_chat_completion

logger = logging.getLogger("StakesExtractor")


async def _default_chat_completion(client: Any, **kwargs: Any) -> Any:
    """Default async LLM call: a direct ``chat.completions.create``.

    The orchestrator (``_invoke_stakes_extractor``) injects the #708
    budget-guarded variant (``_guarded_chat_completion``) so this specialist's
    call is counted against the per-run runaway ceiling; unit tests inject
    fakes. Keeping the call injectable lets the specialist stay decoupled from
    the orchestration layer (no specialist imports the orchestrator) while
    still funnelling through the circuit-breaker in production.
    """
    return await cached_raw_chat_completion(client, **kwargs)


EXTRACTION_PROMPT = (
    "You are a political-rhetorical analyst. Analyse the following discourse excerpt "
    "and extract FOUR elements in strict JSON format.\n\n"
    '1. "stakes": List of objects, each with:\n'
    '   - "stake_type": one of economic, political, ideological, security, identity, '
    "geopolitical, institutional, environmental, social, legal, technological\n"
    '   - "description": 10-20 word summary of what is at stake\n'
    '   - "evidence_indices": list of integers referencing argument positions '
    "(0-based) that support this stake identification\n\n"
    '2. "stakeholders": List of objects, each with:\n'
    '   - "name": {name_instruction}\n'
    '   - "role": who they are in this discourse (speaker, opponent, audience, '
    "authority, institution, group)\n"
    '   - "stance": one of for, against, ambivalent, uncommitted\n'
    '   - "evidence_indices": list of integers referencing argument positions\n\n'
    '3. "rhetorical_register": ONE string from: mobilization, legitimation, '
    "delegitimization, polarization, anesthesia, technocratic, deliberative, protest\n\n"
    '4. "discursive_arena": ONE string describing the platform/context of the '
    'discourse (e.g. "parliamentary debate", "campaign rally", "academic conference", '
    '"media interview", "social media", "legal proceeding")\n\n'
    "Return ONLY valid JSON. No markdown fences. No commentary.\n\n"
    "Arguments identified (indexed 0..N):\n{arguments_block}\n\n"
    "Source metadata: speaker={speaker}, venue={venue}, topic={topic}, "
    "era={era}, language={language}.\n\n"
    "Discourse excerpt (first 3000 chars):\n{excerpt}"
)


class StakesExtractor:
    """Lightweight specialist for stakes & stakeholders extraction."""

    async def extract(
        self,
        arguments: List[Dict[str, Any]],
        source_metadata: Dict[str, str],
        raw_text: str = "",
        llm_client: Optional[Any] = None,
        determinism_params: Optional[Dict[str, Any]] = None,
        deanonymized: bool = True,
        model_id: str = "",
        llm_call: Optional[Callable[..., Awaitable[Any]]] = None,
        state: object = None,
    ) -> Dict[str, Any]:
        """Extract stakes, stakeholders, register, and arena from discourse.

        Args:
            arguments: List of argument dicts from shared state (with 'text' or
                       'description' keys).
            source_metadata: Speaker, venue, topic, era, language.
            raw_text: Full discourse text (truncated to 3000 chars for prompt).
            llm_client: Async OpenAI client whose ``chat.completions.create``
                        is awaitable. If None, returns empty result.
            determinism_params: Optional temperature/seed for reproducibility.
            model_id: Resolved model id to send (threaded from
                      ``_get_openai_client`` by the orchestrator). Falls back to
                      ``determinism_params["model"]`` then
                      ``settings.DEFAULT_CHAT_MODEL_ID``.
            llm_call: Async callable ``(client, **kwargs) -> response``. Defaults
                      to a direct ``await client.chat.completions.create``; the
                      orchestrator injects ``_guarded_chat_completion`` (#708
                      runaway guard).
            state: The shared state whose ``record_reading_window`` records the
                       excerpt actually sent (#3538 — the census row and the
                       README had promised this recording; the state was never
                       passed). None keeps the slice-only behaviour for callers
                       holding no state.

        Returns:
            Dict matching UnifiedAnalysisState.stakes_and_stakeholders schema.
        """
        result: Dict[str, Any] = {
            "stakes": [],
            "stakeholders": [],
            "rhetorical_register": "",
            "discursive_arena": "",
            # #3096 — discriminated outcome: an LLM failure must never read
            # as "completed, empty". The invoke turns llm_error/parse_error
            # into a degraded phase + state.errors entry.
            "extraction_status": "no_client",
        }

        if llm_client is None:
            logger.debug("No LLM client provided; returning empty stakes.")
            return result

        # Build arguments block for prompt
        args_lines = []
        for i, arg in enumerate(arguments[:30]):
            text = arg.get("text", arg.get("description", ""))
            if text:
                args_lines.append(f"[{i}] {text[:200]}")
        arguments_block = (
            "\n".join(args_lines) if args_lines else "(no arguments extracted)"
        )

        excerpt = selected_text(
            raw_text or "",
            LLM_EXTRACTION_WINDOW,
            "stakes_extractor",
            state=state,
        )

        # Epic #1258 / Track 1 #1259 — when the working state is deanonymized,
        # instruct the LLM to emit REAL stakeholder names (from source metadata);
        # otherwise restore the pseudonymisation discipline verbatim.
        name_instruction = (
            "the real name/label (the actual speaker, party, institution or public "
            "named in the source metadata above)"
            if deanonymized
            else "pseudonymised (Speaker_A, Authority_X, Group_Y, Public_Z, etc.)"
        )

        prompt = EXTRACTION_PROMPT.format(
            arguments_block=arguments_block,
            # #3512 — an unrecorded field renders as an instruction, never as
            # the corpus placeholder: the model copies what the prompt shows.
            speaker=metadata_prompt_value(source_metadata, "speaker"),
            venue=metadata_prompt_value(source_metadata, "venue"),
            topic=metadata_prompt_value(source_metadata, "topic"),
            era=metadata_prompt_value(source_metadata, "era", "date_or_year"),
            language=metadata_prompt_value(source_metadata, "language"),
            name_instruction=name_instruction,
            excerpt=excerpt,
        )

        try:
            params = determinism_params or {}
            call_fn = llm_call or _default_chat_completion
            # #3096 — sampling params pass through ONLY when configured: no
            # hardcoded temperature default here. The historical 0.3 default
            # is injected by the invoke (which can filter it per provider —
            # measured: the anthropic endpoint rejects ``temperature`` with a
            # 400, the silent cause of the empty-stakes "completed" phase).
            call_kwargs: Dict[str, Any] = {}
            if "temperature" in params:
                call_kwargs["temperature"] = params["temperature"]
            if "seed" in params:
                call_kwargs["seed"] = params["seed"]
            response = await call_fn(
                llm_client,
                model=model_id or params.get("model", DEFAULT_CHAT_MODEL_ID),
                messages=[{"role": "user", "content": prompt}],
                **call_kwargs,
            )
            content = response.choices[0].message.content.strip()
            # Strip markdown fences if present
            if content.startswith("```"):
                content = content.split("\n", 1)[-1].rsplit("```", 1)[0].strip()

            parsed = json.loads(content)
            result["stakes"] = parsed.get("stakes", [])[:10]
            result["stakeholders"] = parsed.get("stakeholders", [])[:10]
            result["rhetorical_register"] = parsed.get("rhetorical_register", "")
            result["discursive_arena"] = parsed.get("discursive_arena", "")
            result["extraction_status"] = "ok"

            logger.info(
                f"Extracted {len(result['stakes'])} stakes, "
                f"{len(result['stakeholders'])} stakeholders, "
                f"register={result['rhetorical_register']}"
            )

        except (json.JSONDecodeError, KeyError, IndexError) as e:
            logger.warning(f"Stakes extraction parse error: {e}")
            result["extraction_status"] = "parse_error"
            result["error"] = f"{type(e).__name__}: {e}"
        except Exception as e:
            logger.warning(f"Stakes extraction LLM error: {e}")
            result["extraction_status"] = "llm_error"
            result["error"] = f"{type(e).__name__}: {e}"

        return result
