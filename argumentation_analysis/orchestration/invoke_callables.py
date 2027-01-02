"""Invoke callables for the unified pipeline.

Each _invoke_* function implements a single pipeline capability.
They are registered in the CapabilityRegistry by setup_registry().

Split from unified_pipeline.py (#310).
"""

import asyncio
import threading
import contextvars
import hashlib
import json
import logging
import math
import os
import re
import time
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from typing import (
    Dict,
    Any,
    Awaitable,
    Callable,
    Final,
    FrozenSet,
    Iterator,
    Optional,
    List,
    Sequence,
    Set,
    Tuple,
    TypeVar,
)

from argumentation_analysis.services.jtms.belief_names import is_discourse_belief
from argumentation_analysis.core.reading_window import (
    K_CALL_CONCURRENCY,
    LLM_EXTRACTION_WINDOW,
    LOGIC_ARGUMENT_WINDOW,
    LOGIC_READING_WINDOW,
    STATUS_SELECTED,
    WHOLE_TEXT_CALL_CAPACITY,
    WindowSelection,
    chunked_reading_offsets,
    gather_k_calls,
    logic_unit_budget,
    one_call_extraction_capacity,
    per_argument_unit_budget,
    reading_state_from_context,
    reads_whole_text_in_one_call,
    selected_text,
    selected_text_and_selection,
    stratified_window_offsets,
)
from argumentation_analysis.orchestration.structured_arg_translator import (
    _MAX_INVENTORY as _AF_FRAME_NODE_BUDGET,
)
from argumentation_analysis.plugins.widenet_occurrences import merge_identity
from argumentation_analysis.plugins.identification_models import confidence_outranks
from argumentation_analysis.core.fallacy_attribution import (  # #3754
    move_author_value_definitions_fr,
    move_author_values,
    normalize_move_author,  # #3747
)

# File-local window meanings (#2915): fallback excerpts used only by
# this module's phase runners — no other module shares them.
_COUNTER_ARGUMENT_FALLBACK_WINDOW = 500
_GOVERNANCE_DELIBERATION_WINDOW = 2000
from argumentation_analysis.core.llm_service import (
    classify_route,
    get_determinism_params as _get_determinism_params,
    is_reasoning_model as _is_reasoning_model,
    resolve_active_model_id as _resolve_model_id,
    resolve_chat_endpoint,
    REASONING_MODEL_PREFIXES as _REASONING_MODEL_PREFIXES,
)

# #3096 — the ONE per-provider wire-compat decision (JSON mode + sampling
# params). Not in llm_service: the route naming belongs to #3095/#3096
# item 6 (another lane's file).
from argumentation_analysis.core.wall_clock import scaled
from argumentation_analysis.core.endpoint_compat import (
    resolved_json_response_format,
    sampling_kwargs,
)
from argumentation_analysis.services.llm_cache import LLMCacheMiss
from argumentation_analysis.services.local_llm_service import (
    DEFAULT_LOCAL_LLM_TIMEOUT_S,
)
from argumentation_analysis.orchestration.fol_cause import (
    classify_inconsistency,
    classify_pl_inconsistency,
    mus_by_deletion,
)
from argumentation_analysis.orchestration.kb_atom_renaming import rename_atoms_apart
from argumentation_analysis.orchestration.selection import (
    SelectableUnit,
    anchored_unit_record,
    anchored_units_for_named_moves,
    budget_priority_armed,
    budget_priority_pick_label,
    budget_priority_record,
    budgeted_selection,
    central_claim_priority_ids,
    coverage_figure,
    FORMAL_PRIORITY_ARMS,
    FORMAL_PRIORITY_EVERY_TARGET,
    FORMAL_PRIORITY_HALF_SEATS,
    FORMAL_PRIORITY_OFF,
    FORMAL_PRIORITY_PILLARS,
    formal_lens_selection,
    formal_pillar_record,
    merged_population_units,
    named_move_residue,
    per_argument_selection,
    pillar_record_for_selection,
    pillar_seat_selection,
    rests_on_unit_ids,
    select_for_budget,
    state_text_length,
)
from argumentation_analysis.orchestration.walk_outcomes import (  # #3948
    PASS_PER_ARGUMENT,
    PASS_WINNER_READING,
    STATED_MOVE_AUTHOR_KEY,  # #3747
    WalkRecord,
)
from argumentation_analysis.services.argument_ids import (
    ARG_ID_RE as _ARG_ID_RE,
    FALLACY_TARGET_KEYS as _FALLACY_TARGET_KEYS,
    read_fallacy_target as _read_fallacy_target,
    resolve_target_argument_index as _resolve_target_argument_index,
)
from argumentation_analysis.core.modal_axis import has_modal_operator  # #4301
from argumentation_analysis.core.prover9_runner import SolverInputDefect

logger = logging.getLogger("UnifiedPipeline")

# #1019: Preflight solver availability check (module-level, runs once)
_SOLVER_PREFLIGHT_CHECKED = False


def _preflight_solver_check() -> None:
    """Log a one-time WARNING if external theorem provers are absent.

    #2971: reads the registry the handlers read
    (``jvm_setup.EXTERNAL_TOOL_PATHS`` — populated at JVM start from BOTH
    the vendored trees and PATH). The previous bare ``shutil.which`` saw
    only PATH installs, so the preflight warned about solvers the run then
    actually used through their registered vendored binary — one
    availability probe per tool, the modal sibling of the FOL probe #2482.
    """
    global _SOLVER_PREFLIGHT_CHECKED
    if _SOLVER_PREFLIGHT_CHECKED:
        return
    _SOLVER_PREFLIGHT_CHECKED = True
    try:
        from argumentation_analysis.core.jvm_setup import EXTERNAL_TOOL_PATHS
    except Exception:  # pragma: no cover - import guard
        return
    missing = []
    if "eprover" not in EXTERNAL_TOOL_PATHS:
        missing.append("eprover (FOL)")
    if "spass" not in EXTERNAL_TOOL_PATHS:
        missing.append("SPASS (modal)")
    if missing:
        logger.warning(
            "External solvers not registered (EXTERNAL_TOOL_PATHS): %s. "
            "Pipeline will use TweetyBridge (JVM) for FOL/modal reasoning. "
            "Install solvers under ext_tools/ for optimal performance.",
            ", ".join(missing),
        )


# ---------------------------------------------------------------------------
# RA-4 #1049 item 3 — Strategic objective consumption by tactical callables
# ---------------------------------------------------------------------------


def _get_strategic_directives(context: Dict[str, Any]) -> Tuple[str, List[str]]:
    """Extract active strategic objectives from state and format as NL directives.

    Returns:
        Tuple of (formatted_directives_text, list_of_objective_ids).
        The text is empty string if no objectives are available.
    """
    state = context.get("_state_object")
    if state is None:
        return "", []

    objectives = getattr(state, "strategic_objectives", [])
    if not objectives:
        return "", []

    active = [
        obj
        for obj in objectives
        if isinstance(obj, dict)
        and obj.get("status", "active") in ("active", "in_progress")
    ]
    if not active:
        return "", []

    lines = []
    obj_ids: List[str] = []
    for obj in active[:5]:  # Cap at 5 to avoid prompt bloat
        oid = obj.get("objective_id", obj.get("id", f"obj_{len(obj_ids)+1}"))
        desc = obj.get("description", obj.get("text", ""))
        priority = obj.get("priority", "normal")
        if desc:
            lines.append(f"[{oid}] (priority: {priority}) {desc}")
            obj_ids.append(str(oid))

    if not lines:
        return "", []

    header = "STRATEGIC DIRECTIVES — the PM has identified these long-term analysis goals. Prioritize detection and analysis aligned with these objectives:"
    return f"{header}\n" + "\n".join(lines), obj_ids


# #1794: the module-level load_dotenv() that used to live here ran at pytest
# COLLECTION time (any test-module import reached this line) and loaded the
# nearest .env into the process env before the first test ran — deciding
# "no api key" premises by machine topology instead of by the test. Env
# loading now belongs to process entry points only (api/main.py,
# run_orchestration.py; interface_web is a pure proxy).

# Export all underscore-prefixed functions for star-import in unified_pipeline facade
__all__ = [
    "_get_openai_client",
    "_guarded_chat_completion",
    "llm_budget_scope",
    "LLMBudgetExceeded",
    "_invoke_quality_evaluator",
    "_aggregate_virtue_scores",
    "_llm_enrich_quality",
    "_invoke_counter_argument",
    "_evaluate_counter_arguments",
    "_invoke_debate_analysis",
    "_invoke_governance",
    "_invoke_jtms",
    "_invoke_atms",
    "_generate_hypotheses",
    "_invoke_camembert_fallacy",
    "_invoke_local_llm",
    "_invoke_semantic_index",
    "_invoke_speech_transcription",
    "_extract_arguments_from_context",
    "_generate_attacks_from_args",
    "_python_ranking_fallback",
    "_enrich_ranking_with_justification",
    "_invoke_ranking",
    "_invoke_bipolar",
    "_invoke_aba",
    "_invoke_adf",
    "_python_aspic_fallback",
    "_invoke_aspic",
    "_invoke_belief_revision",
    "_invoke_probabilistic",
    "_invoke_dialogue",
    "_invoke_dl",
    "_invoke_cl",
    "_invoke_sat",
    "_invoke_setaf",
    "_invoke_weighted",
    "_invoke_social",
    "_python_social_fallback",
    "_python_eaf_fallback",
    "_invoke_eaf",
    "_invoke_delp",
    "_invoke_qbf",
    "_invoke_asp_reasoning",
    "_invoke_hierarchical_fallacy",
    "_invoke_hierarchical_fallacy_per_argument",
    "_invoke_fallacy_winner_reading",
    "_walk_single_fallacy_unit",
    "_normalize_items_with_quotes",
    "_normalize_fallacies_with_quotes",
    "_invoke_fact_extraction",
    "_invoke_propositional_logic",
    "_invoke_fol_reasoning",
    "_invoke_cross_passage_consistency",
    "_invoke_coverage_review",
    "_invoke_read_first",
    "_coverage_route_to_lens",
    "_coverage_run_logic_lens",
    "_invoke_nl_to_logic",
    "_invoke_modal_logic",
    "_invoke_dung_extensions",
    "_python_dung_fallback",
    "_compare_dung_backends",
    "DungAttacksNotMaterializedError",
    "compare_all_axes",
    "_invoke_formal_synthesis",
    "_invoke_narrative_synthesis",
    "_invoke_text_to_kb",
    "_invoke_kb_to_tweety",
    "_invoke_tweety_interpretation",
    "_invoke_external_fol_solver",
    "_invoke_external_modal_solver",
    "_invoke_deep_synthesis",
    "_invoke_stakes_extractor",
    "_invoke_ai_shield",
    "_invoke_dung_arbitration",
]


def _resolve_llm_route() -> Tuple[str, str, str, str]:
    """Resolve (api_key, base_url, model_id, provider) — canonical resolver (#2352).

    Single route resolution shared by the async enrichment client and the
    sync agentic-detector client (#2331). Since #2352 it DELEGATES to
    :func:`resolve_chat_endpoint` instead of re-deriving the OpenRouter toggle:
    this function used to be a third copy of it, and reproduced both divergences
    the audit measured — no ``OPENAI_CHAT_MODEL_ID`` jump when only OpenRouter
    is configured, and no #1930 obsolescence substitution (measured on the
    prescribed seat: ``gpt-5-mini`` here vs ``gpt-5.6-luna`` canonically). It
    also carried a second "LLM config resolved" log line, which could disagree
    with the canonical one; the log line, the substitution and the declared-route
    guard (#2322) now all live at the one resolver. An empty ``api_key`` still
    means "no route" for both consumers.
    """
    api_key, base_url, model_id = resolve_chat_endpoint()
    return api_key, base_url, model_id, classify_route(base_url)


def _get_openai_client() -> Tuple[Any, str]:
    """Create an AsyncOpenAI client + model id from environment variables.

    Honors the OpenRouter toggle (mirrors create_llm_service): if
    OPENROUTER_BASE_URL + OPENROUTER_API_KEY are set, the client targets
    OpenRouter (OpenAI-compatible) with the provider-prefixed
    OPENROUTER_CHAT_MODEL_ID; otherwise the official OpenAI endpoint is used.
    This routes every raw-SDK caller through the same provider, so they no
    longer hit OpenAI's quota when OpenRouter is configured.

    Returns (client, model_id) or (None, "") if no API key is available.
    """
    api_key, base_url, model_id, _provider = _resolve_llm_route()
    if not api_key:
        return None, ""
    try:
        from argumentation_analysis.core.utils.network_utils import (
            build_async_openai_client,
        )

        return build_async_openai_client(api_key=api_key, base_url=base_url), model_id
    except ImportError:
        return None, ""


# #2331 — explicit concurrency bound for the wired quality phase.
#
# The phase evaluates up to 8 units per document (raw_args[:8]) and, when the
# agentic layer is wired, each unit drives sequential LLM calls through its
# detectors. Unbounded would be one semaphore-free gather; the bound is an
# explicit wiring parameter, not a benchmark default inherited implicitly.
# Measured 2026-09-20 (run reported on #2331): 12 units × 3 structural
# virtues = 76 calls / ~31k tokens held 43 s wall at 6 workers on
# gpt-5.6-luna via OpenRouter — the same ratio keeps a document's phase
# in the same tens-of-seconds band instead of ~3 min sequential.
_AGENTIC_QUALITY_MAX_WORKERS: Final[int] = 6


def _make_agentic_llm_callable() -> Tuple[Optional[Callable[[str], str]], str, str]:
    """Build the sync str→str LLM callable the agentic detectors need (#2331).

    The detectors' contract (``agentic_virtue_detectors``) is a synchronous
    ``llm(prompt) -> str``; this builds a dedicated SYNC client on the same
    resolved route as the async enrichment client (one toggle, both layers),
    with the parameters of the measured instrument (timeout 120 s, one
    retry — the configuration that held 43 s at 6 workers).

    Returns (callable, route, model_id) for tracing, or (None, "no_route", "")
    when no key/route is resolvable — the caller then runs the NAMED degraded
    path (lexical fallback traced in state), never a silent one.
    """
    api_key, base_url, model_id, provider = _resolve_llm_route()
    if not api_key:
        return None, "no_route", ""
    try:
        from openai import OpenAI
    except ImportError:
        logger.warning(
            "#2331: openai SDK unavailable for the agentic quality layer — "
            "degrading to lexical detectors (traced in the phase state)."
        )
        return None, "no_sdk", ""
    client = OpenAI(
        api_key=api_key, base_url=base_url, timeout=scaled(120.0), max_retries=1
    )

    def _call(prompt: str) -> str:
        # #2324 : ce callable doit passer par le seam BO-3 (#1473) comme
        # chaque autre appel direct — sinon la phase qualité part en live
        # pendant le replay (mesuré : 12-14 POSTs par run sur le test de
        # délégation, egress non-nul dans la bande replay). Le jumeau sync
        # partage clés et cache avec le chemin async : une session record
        # couvre les deux.
        from argumentation_analysis.services.llm_cache import (
            cached_raw_chat_completion_sync,
        )

        response = cached_raw_chat_completion_sync(
            client,
            model=model_id,
            messages=[{"role": "user", "content": prompt}],
        )
        choice = response.choices[0] if response.choices else None
        if choice is None or choice.message is None:
            return ""
        return choice.message.content or ""

    return _call, provider, model_id


# #4203 — the settings of the measured argument maps.
_ARGUMENT_MAP_TEMPERATURE: Final[float] = 0.2
_ARGUMENT_MAP_DOCUMENT_TOKENS: Final[int] = 20000
_ARGUMENT_MAP_WINDOW_TOKENS: Final[int] = 12000


def _make_argument_map_readers(
    deadline: Optional[float] = None,
) -> Optional[Tuple[Callable[[str], Dict[str, Any]], Callable[[str], Dict[str, Any]]]]:
    """Build the (document, window) readers of the argument map (#4203).

    Same route as the other raw-SDK phases, through the replay seam. A reasoning
    model takes no temperature and spells the cap ``max_completion_tokens``.
    Returns None when no route is configured. With ``deadline`` (a monotonic
    clock reading, #4257) no call outlives it: the remaining time is the call's
    own timeout, and a spent deadline refuses before sending anything.
    """
    from argumentation_analysis.reporting.restitution.reference_reading import (
        UnusableAnswer,
    )

    api_key, base_url, model_id, _provider = _resolve_llm_route()
    if not api_key:
        return None
    try:
        from openai import OpenAI
    except ImportError:
        return None
    call_timeout = scaled(900.0)
    client = OpenAI(
        api_key=api_key, base_url=base_url, timeout=call_timeout, max_retries=0
    )

    def _reader(cap: int) -> Callable[[str], Dict[str, Any]]:
        params: Dict[str, Any] = (
            {"max_completion_tokens": cap}
            if _is_reasoning_model(model_id)
            else {"max_tokens": cap, "temperature": _ARGUMENT_MAP_TEMPERATURE}
        )

        def _call(prompt: str) -> Dict[str, Any]:
            from argumentation_analysis.services.llm_cache import (
                cached_raw_chat_completion_sync,
            )

            bounded: Dict[str, Any] = {}
            if deadline is not None:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("the reading's time is spent")
                bounded["timeout"] = min(call_timeout, remaining)
            response = cached_raw_chat_completion_sync(
                client,
                model=model_id,
                messages=[{"role": "user", "content": prompt}],
                **params,
                **bounded,
            )
            choice = response.choices[0] if response.choices else None
            text = (choice.message.content or "") if choice and choice.message else ""
            found = re.search(r"\{.*\}", text, re.S)
            if found is None:
                raise UnusableAnswer(
                    "no JSON object in the answer" if text.strip() else "empty answer"
                )
            parsed: Dict[str, Any] = json.loads(found.group(0))
            return parsed

        return _call

    return _reader(_ARGUMENT_MAP_DOCUMENT_TOKENS), _reader(_ARGUMENT_MAP_WINDOW_TOKENS)


# --- Global per-run LLM-call circuit breaker (issue #708, Track LL-bis) ---
#
# A single analysis run funnels EVERY LLM chat-completion through
# ``_guarded_chat_completion``, which counts the call against a per-run budget.
# This is the only backstop that covers *every* phase: the counter-argument
# chain (``_extract_arguments_from_context`` → ``_invoke_counter_argument`` →
# ``_generate_counters_for_targets``) is otherwise uncapped and scales with the
# upstream argument count, which is what produced the 8h / ~12,417-call DAG
# runaway. Anti-pendulum: the ceiling is generous-but-finite (a healthy
# ``spectacular`` run is ~60-100 calls), so it never bites a real run but stops
# a runaway dead. It does NOT re-introduce a small per-phase cap (that would
# undo the GG #696 volume win).


class LLMBudgetExceeded(RuntimeError):
    """Raised when one analysis run exceeds its global LLM-call ceiling (#708).

    Caught per-phase by the workflow executor / each ``_invoke_*`` try/except,
    so it degrades a runaway into a graceful fallback rather than propagating.
    """


class _LLMBudget:
    """Mutable per-run LLM-call counter shared across phase sub-tasks.

    Stored in a ``ContextVar`` set once at the start of a run. asyncio copies
    the *context* (the var binding) into every child task spawned via
    ``asyncio.gather`` / ``asyncio.wait_for``, but the bound object is shared by
    reference — so incrementing ``count`` from any phase task aggregates into one
    global per-run total. (A plain int in a ContextVar would NOT aggregate,
    because each task gets its own binding.)
    """

    __slots__ = ("count", "ceiling")

    def __init__(self, ceiling: int) -> None:
        self.count = 0
        self.ceiling = ceiling


_N = TypeVar("_N", int, float)


def _env_number(key: str, default: _N, kind: Callable[[str], _N]) -> _N:
    """Read a numeric knob from the environment.

    Unset or blank means *default*. Any other value must parse with *kind*: a
    typo such as ``LLM_CALL_TIMEOUT_S=thirty`` raises, naming the key and the
    value, instead of running on a default the operator did not ask for
    (#2344). Every numeric knob of this module is read here.
    """
    raw = os.environ.get(key)
    if raw is None or not str(raw).strip():
        return default
    try:
        return kind(raw)
    except (TypeError, ValueError) as exc:
        expected = "an integer" if kind is int else "a number"
        raise ValueError(
            f"{key}={raw!r} is not {expected}; unset it to use the default "
            f"({default})"
        ) from exc


def _default_llm_call_budget() -> int:
    """Generous per-run LLM-call ceiling (override via ``LLM_CALL_BUDGET``).

    Healthy ``spectacular`` run ~60-100 calls; the default 500 never bites a
    healthy run but stops a 12K-call runaway.
    """
    return max(1, _env_number("LLM_CALL_BUDGET", 500, int))


_llm_budget: "contextvars.ContextVar[Optional[_LLMBudget]]" = contextvars.ContextVar(
    "llm_call_budget", default=None
)


@contextmanager
def llm_budget_scope(ceiling: Optional[int] = None) -> Iterator["_LLMBudget"]:
    """Activate a per-run LLM-call circuit breaker for the duration of the block.

    Every ``_guarded_chat_completion`` call made within (including in child
    asyncio tasks) counts against one shared ceiling; exceeding it raises
    ``LLMBudgetExceeded``. Re-entrant: a nested scope reuses the already-active
    budget so the count stays global across the whole run.
    """
    existing = _llm_budget.get()
    if existing is not None:
        # Already inside a budget scope — keep one global count, don't reset it.
        yield existing
        return
    budget = _LLMBudget(ceiling if ceiling is not None else _default_llm_call_budget())
    token = _llm_budget.set(budget)
    try:
        yield budget
    finally:
        _llm_budget.reset(token)


def _bump_sk_budget(n: int = 1) -> None:
    """Increment the LLM budget counter for SK-native agent calls (#1029).

    SK's ``AgentGroupChat.invoke()`` and ``ChatCompletionAgent.invoke()``
    call the OpenAI API directly, bypassing ``_guarded_chat_completion``.
    This helper closes that gap by manually incrementing the shared
    ``_LLMBudget`` counter (stored in a ``ContextVar``), so that the
    ceiling check fires even for SK-native calls.

    No-op when no budget scope is active (e.g. unit tests, standalone calls).
    """
    budget = _llm_budget.get()
    if budget is not None:
        budget.count += n
        if budget.count > budget.ceiling:
            raise LLMBudgetExceeded(
                f"Global LLM-call budget exceeded "
                f"({budget.count} > {budget.ceiling}) "
                f"— runaway guard (issue #708)."
            )


# Defense-in-depth (#730-bis): hard per-call wall-clock cap so a single stalled
# network round-trip cannot hang an entire analysis run. Observed live: the
# conversational-spectacular path hung ~50 min on one unbounded call. Generous
# default (300s) — far above a legitimate reasoning-model call (<2 min) but well
# below a pathological hang. Set LLM_CALL_TIMEOUT_S=0 to disable.
_LLM_CALL_TIMEOUT_S = _env_number("LLM_CALL_TIMEOUT_S", 300.0, float)

# Dung extension computation timeout (seconds). Preferred/stable semantics on
# large attack graphs can hang indefinitely.  On timeout, falls back to
# pure-Python grounded-only computation with degraded=True.  Set
# DUNG_TIMEOUT_S=0 to disable timeout (not recommended).
_DUNG_TIMEOUT_S = _env_number("DUNG_TIMEOUT_S", 180.0, float)

# #1290 — Bounded deterministic retry for LLM fact extraction. The LLM
# occasionally emits malformed JSON (e.g. ``Expecting value (char 3033)``),
# which previously fell straight through to a *silent* heuristic fallback
# (``arguments:[]`` with no signal), starving every downstream layer
# (FOL/Dung/Modal/Acte II/III) while looking like an empty corpus. A bounded
# retry recovers transiently-malformed outputs (the LLM is nondeterministic —
# a second call frequently parses cleanly); remaining failures surface an
# explicit ``extraction_status="failed:<reason>"`` instead of a silent ``[]``.
# Override via EXTRACTION_MAX_ATTEMPTS=3 (min 1).
_EXTRACTION_MAX_ATTEMPTS = max(1, _env_number("EXTRACTION_MAX_ATTEMPTS", 3, int))

# #1290 M1 (po-2023 diagnostic) — the malformed-JSON signature
# ``Expecting value (char ~3033)`` is a *truncated output*, not bad escaping:
# the LLM's JSON gets cut mid-generation when the default completion budget
# runs out on a dense corpus. strict-JSON-mode forces the *format*, not the
# *length*, so without an explicit ceiling a dense extraction still truncates
# → fail-loud fires (good, levier 3) but the downstream stays starved (no
# substance). Thread an explicit generous max_tokens so dense corpora are not
# silently clipped at the default ceiling. This is the cause-root lever; the
# retry (levier 2) only masks the truncation probabilistically. Override via
# EXTRACTION_MAX_TOKENS=8192 (set 0 to omit the param entirely).
_EXTRACTION_MAX_TOKENS = _env_number("EXTRACTION_MAX_TOKENS", 8192, int)

# #3658 follow-up (R1203) - the calls that send NO explicit cap get claudish's
# ingress default (4096): on the measured doc_J pass, DeLP, ASPIC and Act II
# stopped at exactly 4 096, and the route rewrites enable_thinking:false to
# adaptive, so the cap must size thinking PLUS the JSON. One named ceiling,
# shared by every call site that had none (translator + acts), MEASURED from
# the phases that carried our configured cap (8192). Override via
# PHASE_MAX_TOKENS; 0 omits the param (the pre-fix behaviour, never advised).
_PHASE_MAX_TOKENS = _env_number("PHASE_MAX_TOKENS", 8192, int)

# #3658 item 46b — the acts' OWN ceiling, named apart from the shared one.
# ``PHASE_MAX_TOKENS`` was measured on JSON phases; the acts write prose AFTER
# a reasoning pass, and on the measured route the reasoning tokens are billed
# but not returned (#3096 comment 6527232924), so a cap is spent before the
# act's first word. The c22 panel (Haiku, cycle 22) stopped EVERY act at
# exactly 8 192: Act II on 9 of its 12 calls, Act III on 9 of its 11, and 7 of
# 10 documents came out with an empty act.
#
# The arithmetic, from measures already in the issue:
# - c22 rate: 8 192 tokens take 38 to 40 s, so about 210 tokens per second
#   end-to-end (prompt handling included in those calls).
# - the acts' phase budget is 180 s each (``workflows.py``: act1_framing,
#   act2_narrative, act3_conclusion), and the two long acts make up to TWO
#   calls (the primary and the bounded one retry, #3343).
#
# #3658 item 46f — the bound that actually binds is NOT ``180 / 2``. The
# executor publishes the phase budget and ``PhaseBudgetTransport`` cuts EACH
# transport attempt at ``compose_attempt_deadline(180)``
# = min(90, max(1.5, (180 - 10 - 10) / 2)) = **80 s** (``network_utils.py``;
# ``NetworkSettings``: ``default_timeout`` 90, ``retry_wait_max`` 10, margin
# 10). At 205 to 215 tokens per second — the LOW end is the one that binds —
# the 16 384-token value read 76 to 80 s: 0 to 4 s for the prompt and the
# first token. A call that ran to the cap could therefore hit the timeout
# instead of stopping on ``length``; it was re-issued (the first generation
# billed and discarded) and the phase could be cancelled with the act empty
# and unreported, so the #3458 guard saw nothing.
#
# So the cap is re-derived on the deadline the transport applies, with 46b's
# own allowance of 12 s of prompt handling per call:
#   (80 s - 12 s) x 205 tok/s = 13 940 tokens -> the largest fitting value.
# 13 824 (13.5 x 1024) is the value: 67.4 s at the low rate, leaving 12.6 s of
# slack inside the deadline — 12 s for the prompt allowance and 0.6 s over
# (15.7 s of slack at 215 tok/s) — and 5.5 % above the measured per-call
# maximum (doc_J's Act II spent 26 225 completion tokens over 2 calls, ~13.1 k
# per call; the Sonnet c21 maximum was 14.4 k per document over 2 calls). The
# ~20 % headroom 46b wanted no longer fits inside this deadline: a call that
# needs more now stops on ``length`` and is NAMED (item 46a) instead of
# expiring silently and being billed twice.
#
# The other lever the coordinator offered — raising the three acts'
# ``timeout_seconds`` — is deliberately NOT taken here: it moves the composed
# deadline for every document of every cycle, while the cap is the act's OWN
# ceiling. One lever at a time; the witness records the constraint either way.
#
# Override via ACT_MAX_TOKENS; 0 omits the param (the pre-fix wire form).
_ACT_MAX_TOKENS = _env_number("ACT_MAX_TOKENS", 13824, int)


# The declared fields that can carry the cap, in the order a settings class
# spells them (OpenAIChatPromptExecutionSettings has max_tokens; some
# reasoning-classes spell it max_completion_tokens).
_CAP_FIELDS = ("max_tokens", "max_completion_tokens")
_cap_barren_types: List[str] = []


def _name_cap_barren_type(type_name: str, reason: Any) -> None:
    if type_name not in _cap_barren_types:
        _cap_barren_types.append(type_name)
        logger.warning(
            "#3658: settings class %s cannot carry the phase cap (%s) — "
            "its calls run with the route's default ceiling",
            type_name,
            reason,
        )


def _with_phase_max_tokens(settings: Any, cap: Optional[int] = None) -> Any:
    """Pin a cap on an act's SK settings — on the DECLARED field (#3658).

    On the real ``OpenAIChatPromptExecutionSettings`` a key added to
    ``extension_data`` after construction is never serialised (measured SK
    1.44, coordinator review R1204): the cap rides the declared
    ``max_tokens`` field — or ``max_completion_tokens`` on a class that
    spells it that way, named once. An explicit per-call cap always wins;
    a limit of 0 adds nothing. A settings class carrying neither field is
    named once and left as it was.

    ``cap`` (#3658 item 46b) is the site's OWN ceiling; ``None`` keeps the
    shared ``PHASE_MAX_TOKENS``. The three acts pass ``_ACT_MAX_TOKENS``, so
    the value that is sized for prose-after-reasoning is read at the call site
    rather than inferred from the phase name here.
    """
    limit = _PHASE_MAX_TOKENS if cap is None else cap
    if not limit or settings is None:
        return settings
    for field in _CAP_FIELDS:
        if getattr(settings, field, None):
            return settings
    type_name = type(settings).__name__
    for field in _CAP_FIELDS:
        if not hasattr(settings, field):
            continue
        try:
            setattr(settings, field, limit)
        except (ValueError, AttributeError) as exc:
            _name_cap_barren_type(type_name, exc)
        return settings
    _name_cap_barren_type(type_name, "no declared cap field")
    return settings


# The words a provider puts in a refusal that names the cap's spelling, rather
# than in a failure about its VALUE (measured 08/12, #3936: ``Error code: 400 -
# … "Unsupported parameter: 'max_tokens' is not supported with this model. Use
# 'max_completion_tokens' instead."``). The word test only decides when the
# exception carries no HTTP status of its own.
_CAP_REFUSAL_WORDS = ("400", "unsupported", "not supported", "unknown", "unrecognized")


def names_rejected_cap(exc: BaseException) -> bool:
    """Does this call's refusal name the cap's spelling? (#3936)

    Both spellings are read, because an endpoint may refuse either one. A
    timeout message quoting the prompt, or a reply that happens to contain
    "max_tokens", names neither condition: the status is 400 (or the words are
    a 400's) AND the spelling is there, or the refusal is not this refusal.
    """
    message = str(exc).lower()
    if "max_tokens" not in message and "max_completion_tokens" not in message:
        return False
    if getattr(exc, "status_code", None) == 400:
        return True
    return any(word in message for word in _CAP_REFUSAL_WORDS)


def flip_cap_spelling(settings: Any) -> Optional[str]:
    """Move the cap to the settings' other DECLARED spelling; None if it cannot.

    ``None`` means nothing moved — a class that declares only ``max_tokens``
    (SK's ``OpenAIPromptExecutionSettings``, measured 1.44) cannot carry the
    other name at all, and an attribute added to it never serialises (#3658).
    The caller must not count a flip it did not get: an unanswered refusal is
    still a refusal (#1019).
    """
    if settings is None:
        return None
    carried = next(
        (field for field in _CAP_FIELDS if getattr(settings, field, None)), None
    )
    if carried is None:
        return None
    other = next(field for field in _CAP_FIELDS if field != carried)
    if not hasattr(settings, other):
        return None
    cap = getattr(settings, carried)
    try:
        setattr(settings, carried, None)
        setattr(settings, other, cap)
    except (ValueError, AttributeError) as exc:  # pragma: no cover - duck-typed
        _name_cap_barren_type(type(settings).__name__, exc)
        return None
    return other


async def call_with_cap_refusal(
    call: Callable[[Any], Awaitable[Any]],
    settings: Any,
    *,
    label: str = "",
    logger: Optional[logging.Logger] = None,
    flipped: Optional[Dict[str, Any]] = None,
) -> Any:
    """Run ``call(settings)``; a cap-spelling refusal is retried ONCE per call (#3936).

    ``flipped`` is the caller's per-instance record. Once a refusal has been
    answered it carries ``{"field": <the spelling the endpoint took>}``, and a
    workflow that builds a fresh settings object per call reads it back and
    pins that spelling from the start — so the calls that follow a settled
    refusal do not pay it again.

    The record says which spelling to land on; the retry belongs to the CALL.
    Calls travel together (the wide net's chunks, Phase 2's branches sharing
    one settings object), so the refusals sent before the first one was
    answered arrive after it. A retry bounded per instance re-raised them as
    they came: 1 call of 4 was answered (measured 08/12, #3947). Hence:

    - nothing recorded: this call moves its own cap and records the spelling;
    - a spelling recorded and this call's settings not on it: the cap is moved
      onto the recorded spelling — or the call is retried as is, when a
      concurrent call already moved the settings object they share.

    Each call makes at most two requests: a refusal on the recorded spelling
    travels to the caller, never a loop. A shared settings object needs a
    shared record — without one, two concurrent calls can each flip it back.

    Any other exception, and a refusal this call cannot answer (no other
    declared spelling), traverses unchanged: the caller's own handler keeps
    deciding what a failed call means.
    """
    try:
        return await call(settings)
    except Exception as exc:
        if not names_rejected_cap(exc):
            raise
        target = (flipped or {}).get("field")
        if target:
            # Sent before the spelling was recorded: land this call on it.
            if not getattr(settings, target, None):
                if flip_cap_spelling(settings) != target:
                    raise
        else:
            target = flip_cap_spelling(settings)
            if target is None:
                raise
            if flipped is not None:
                flipped["field"] = target
        if logger is not None:
            logger.info(
                "%s: the endpoint refused the cap's spelling — retried once with %s (#3936)",
                label or "llm call",
                target,
            )
        return await call(settings)  # once; a second refusal travels to the caller


def pin_settled_cap_spelling(settings: Any, flipped: Optional[Dict[str, Any]]) -> Any:
    """Land a FRESH settings object on the spelling a refusal settled on (#3936).

    ``call_with_cap_refusal`` answers a refusal once per call. A site that
    builds its settings anew on every call — the three acts, the
    counter-argument agent — would otherwise pay the refused request again
    each time: the record would name the spelling and nothing would start
    on it. Called before the first request, this makes the cap start where
    the endpoint took it.

    Nothing recorded, or a settings object already on the record: nothing
    moves. A class that cannot carry the other spelling stays as it is —
    its refusals keep travelling to the caller, one extra request each.
    """
    target = (flipped or {}).get("field")
    if target and not getattr(settings, target, None):
        flip_cap_spelling(settings)
    return settings


def _expose_finish_reason(call: Any, result: Any, settings: Any) -> None:
    """Record the call's OWN finish reason on the callable (#3658 item 46a).

    The three act callables kept only ``str(result)`` — which is
    ``str(value[0])``, the completion's TEXT (SK's ``FunctionResult.__str__``).
    The completion OBJECT survives in ``FunctionResult.value``, and with it the
    service's ``finish_reason``: a ``FinishReason`` str-enum on the OpenAI
    connector, and Anthropic's ``max_tokens`` mapped to ``length``. Exposed the
    way the persona callable already does (#3658 item 36d), so
    ``llm_weaving.weave`` reads ONE seam whether the text came from the SK path
    or a test double.

    ``last_max_tokens`` is the cap the call actually carried, read from the
    settings — the reason a reader can tell an 8 192 stop from a larger one.
    Anything unreadable is ``None``, which names nothing: never a guess.
    """
    reason = None
    try:
        value = getattr(result, "value", None)
        first = value[0] if isinstance(value, (list, tuple)) and value else value
        reason = getattr(first, "finish_reason", None)
    except Exception:  # pragma: no cover - defensive: an unforeseen shape
        reason = None
    cap = None
    for field in _CAP_FIELDS:
        cap = getattr(settings, field, None)
        if cap:
            break
    try:
        call.last_finish_reason = reason
        call.last_max_tokens = cap
    except Exception:  # pragma: no cover - a callable that refuses attributes
        pass


# #3511 — the FIRST READING's own completion cap, named apart from the
# extraction constant above: a capacity is an INPUT bound (chars per chunk,
# ``WHOLE_TEXT_CALL_CAPACITY``); this is an OUTPUT bound on the reading's one
# answer. Before #3511 the call carried NO completion cap: the provider's own
# default decided where the inventory ended, unrecorded.
#
# Sized from the 24/11 measure (R1211: 15 uncut calls on the panel's long
# documents), not from the inventory's visible JSON. On those calls completion
# ran from 4 226 to 11 617 tokens, and 5 of 15 exceeded 8 192. The two
# premises of the original sizing are both false:
# - the prompt states 80 entries on these documents, not 30 moves;
# - on this endpoint the hidden thinking is billed INSIDE the same cap
#   (#3658), so a cap is spent before the answer's first visible token.
# At 8 192 the reading stopped on the longest document and kept 7 moves.
#
# #3658 item 46h — 46d sized the value at 24 576 (2.1× the measured maximum)
# against the phase's own 180 s budget, reading "the slowest measured call ran
# 11 617 tokens in 44.0 s — about 264 tokens per second". The transport does
# not apply 180 s to a call: ``PhaseBudgetTransport`` rewrites each ATTEMPT to
# ``compose_attempt_deadline(180)`` = 80 s (``(180 - 10 - 10) / 2``, under the
# 90 s client default), and tenacity re-issues an attempt that expires — the
# generation is billed and discarded, and the phase can end empty. At 24 576 a
# reading that runs to its cap needs ~120 s at c22's 205 tok/s: it can never
# stop on ``length``. The cap is now sized on that deadline, as 46f did for
# the acts: (80 - 12) s × 205 tok/s ≈ 13 940, and 13 824 (the acts' own value
# — same deadline, same route, one arithmetic for both prose caps) spends
# 67.4 s + 12 s of prompt handling = 79.4 s inside the 80 s attempt. It stays
# above the 11 617-token maximum measured on 15 calls, with ~19 % headroom
# instead of 2.1×: the deadline binds, and the trade is named rather than left
# to look like a margin. Raising the phase's ``timeout_seconds`` is NOT the
# lever here — the composition is capped at ``settings.network.default_timeout``
# (90 s), which would deliver at most ~16 380 tokens, still far below 24 576;
# the cap had to move. Override via FIRST_READING_MAX_TOKENS (set 0 to omit the
# parameter entirely); an override is a measuring tool, the default is what
# production runs.
_FIRST_READING_MAX_TOKENS = _env_number("FIRST_READING_MAX_TOKENS", 13824, int)


async def _guarded_chat_completion(
    client: Any, *, cache_refresh: bool = False, **kwargs: Any
) -> Any:
    """Single funnel for every LLM chat-completion call (#708 runaway guard).

    Increments the active per-run budget (if any) and raises
    ``LLMBudgetExceeded`` past the ceiling *before* issuing the network call, so
    a degenerate upstream (e.g. a large argument list feeding the uncapped
    counter sweep) cannot run away into thousands of round-trips. Inert when no
    budget scope is active, so a direct unit-test call of a single callable is
    unaffected.

    Each call is also bounded by ``_LLM_CALL_TIMEOUT_S`` (#730-bis): on a stalled
    round-trip an ``asyncio.TimeoutError`` propagates and is handled by the
    callers' existing ``except`` blocks (batch dropped / coverage retry) instead
    of hanging the whole run.
    """
    budget = _llm_budget.get()
    if budget is not None:
        budget.count += 1
        if budget.count > budget.ceiling:
            raise LLMBudgetExceeded(
                f"Global LLM-call budget exceeded "
                f"({budget.count} > {budget.ceiling}) in a single analysis run "
                f"— runaway guard (issue #708)."
            )
    # Cache-aware dispatch (BO-3 #1473): route the direct OpenAI call through
    # the raw LLM cache. In record mode the response is persisted; in replay
    # mode a miss raises LLMCacheMiss (fail-loud — never a silent live call);
    # in off mode it passes through unchanged. This single seam covers EVERY
    # direct-path phase (extract/governance/quality/fallacy/counter-arg), so a
    # replay run is deterministic for these phases. SK-native agent calls
    # (ChatCompletionAgent/AgentGroupChat) bypass this funnel and are cached at
    # the service level (create_llm_service) — separate follow-up.
    from argumentation_analysis.services.llm_cache import (
        cached_raw_chat_completion,
    )

    if _LLM_CALL_TIMEOUT_S > 0:
        return await asyncio.wait_for(
            cached_raw_chat_completion(client, cache_refresh=cache_refresh, **kwargs),
            timeout=scaled(_LLM_CALL_TIMEOUT_S),
        )
    return await cached_raw_chat_completion(
        client, cache_refresh=cache_refresh, **kwargs
    )


# --- Invoke callables for registered components ---
# Each callable: async (input_text: str, context: Dict[str, Any]) -> Any


async def _invoke_quality_evaluator(
    input_text: str, context: Dict[str, Any]
) -> Dict[str, Any]:
    """Invoke 9-virtue argument quality evaluator on each extracted argument.

    Evaluates individual arguments from upstream fact_extraction rather than
    the entire raw text, producing per-argument quality scores.
    """
    from argumentation_analysis.agents.core.quality.passage import (
        locate_quote,
        sentence_passage,
    )
    from argumentation_analysis.agents.core.quality.quality_evaluator import (
        ArgumentQualityEvaluator,
        ContextLevel,
    )

    # #2331 — the construction site of the quality instrument. The evaluator
    # is constructed WITH its agentic callable when a route resolves; the
    # guard asserts HERE (double substitution counting invocations), never on
    # scores — refutation counts legitimately fluctuate between passes. No
    # route → None: the NAMED degraded path (lexical fallback, traced in the
    # phase state output below), never a silent one.
    agentic_llm, agentic_route, agentic_model = _make_agentic_llm_callable()
    evaluator = ArgumentQualityEvaluator(agentic_llm=agentic_llm)

    # #2588 review-2: the language of the phase is decided HERE, on the
    # document the phase holds. The units scored below are extracted claims,
    # often too short for the detector (~10 % of the real corpus): without
    # this, a short argument's clarity fell back to the word-length heuristic
    # while an English document was in hand. The units inherit the document's
    # Flesch scale; an undecidable document passes nothing, and each unit then
    # decides on itself — the union/heuristic paths, never a guessed language.
    from argumentation_analysis.agents.core.text_scoring import (
        SUPPORTED_LANGUAGES,
        detect_language,
    )

    _document_lang = detect_language(input_text)
    lang = _document_lang if _document_lang in SUPPORTED_LANGUAGES else None

    # #2850 slice A — ONE population: the merged identified_arguments (BOTH
    # producers), selected across the text by select_for_budget. This phase
    # used to read the extract output alone — producer llm_extract only —
    # so on a long document it scored the opening: the born-red three-thirds
    # run held arg_1 alone while thirds 2-3 carried heuristic units nobody
    # evaluated. The budget (8) is UNCHANGED; the selection is stratified
    # over unit offsets, and the coverage figure lands in
    # state.analysis_coverage["quality"].
    extract_output = context.get("phase_extract_output", {})
    extract_args = (
        extract_output.get("arguments", []) if isinstance(extract_output, dict) else []
    )
    state_obj = context.get("_state_object")
    _population = merged_population_units(state_obj, fallback_args=extract_args)
    # #4081 — the budget (8) stays; the resolved arm decides the picks. Armed,
    # the passage that states each central claim takes a seat the stratified
    # pass left out.
    _selection = budgeted_selection(state_obj, _population, 8)
    raw_args = [
        {"text": u.text, "source_quote": u.source_quote, "unit_id": u.unit_id}
        for u in _selection.selected
    ]
    if state_obj is not None and hasattr(state_obj, "record_analysis_coverage"):
        state_obj.record_analysis_coverage(
            "quality",
            _selection.k,
            _selection.n_total,
            _selection.bands_covered,
            _selection.bands_total,
            span=_selection.span,
            largest_uncovered_stretch=_selection.largest_uncovered_stretch,
            unit_ids=[u.unit_id for u in _selection.selected],
            # #4081 — off: None, the record's exact former shape.
            extra_fields=budget_priority_record(state_obj, _selection.priority_taken),
        )

    # (#289) Read fallacy output to penalize arguments affected by fallacies
    fallacy_output = context.get("phase_hierarchical_fallacy_output", {})
    detected_fallacies = (
        fallacy_output.get("fallacies", []) if isinstance(fallacy_output, dict) else []
    )
    # Build a map: arg_index → list of fallacy types targeting that argument.
    #
    # #1633 site 2: this read ``target_argument`` into a variable named
    # ``target_text`` and fed it to a substring match. The field carries an
    # *identifier* — ``_enrich_fallacies`` writes ``f["target_argument"] =
    # arg_id`` and no producer of this phase writes prose there — so
    # ``"arg_1" in <prose>`` and ``<prose>[:40] in "arg_1"`` were both false and
    # ``fallacy_targets`` stayed empty: the #289 penalty never applied.
    # Measured on the real producer shape, 0 of 3 arguments were penalized where
    # 3 of 3 should have been (the pre-existing test passed only because its
    # fixture supplied full argument text, a value no producer emits).
    # The defect was invisible because "no argument penalized" looks exactly
    # like "no fallacy targeted an argument".
    #
    # Resolution is now by identifier, shared with ``_generate_attacks_from_args``
    # (#1629/#1632) — same field, same meaning, one mechanism. ``arg_N`` indexes
    # the extract phase's argument list 1-based, which is the very list
    # ``raw_args`` holds, so the inverse is arithmetic. Unresolvable references
    # (absent, or the ``paragraph_N`` ids the heuristic fallback mints) are
    # counted and logged, never guessed (#1019).
    fallacy_targets: Dict[int, list[str]] = {}
    unresolved_fallacy_targets = 0
    # #2850 slice A — the unit list is now a stratified SELECTION whose order
    # is text order, so its positions are no longer the 1-based enumeration
    # resolve_target_argument_index inverts. Resolve by exact unit_id first
    # (the state ids fallacy targets actually carry on the pipeline path);
    # the arithmetic inverse stays for the stateless fallback, whose units
    # still mint arg_{i+1} over their own list.
    _selected_ids = [str(a.get("unit_id", "")) for a in raw_args]
    for f in detected_fallacies:
        if not isinstance(f, dict):
            continue
        fallacy_type = f.get("type", f.get("fallacy_type", "unknown"))
        target_ref = _read_fallacy_target(f)
        idx = None
        target_str = str(target_ref) if target_ref else ""
        if target_str in _selected_ids:
            idx = _selected_ids.index(target_str)
        else:
            idx = _resolve_target_argument_index(target_ref, len(raw_args))
        if idx is None:
            unresolved_fallacy_targets += 1
            continue
        fallacy_targets.setdefault(idx, []).append(str(fallacy_type))
    if detected_fallacies:
        logger.info(
            "(#289) fallacy→argument targeting: %d resolved onto %d argument(s), "
            "%d unresolved (of %d detections)",
            len(detected_fallacies) - unresolved_fallacy_targets,
            len(fallacy_targets),
            unresolved_fallacy_targets,
            len(detected_fallacies),
        )

    _agentic_error_cls: Optional[type] = None
    if agentic_llm is not None:
        try:
            from argumentation_analysis.agents.core.quality.agentic_virtue_detectors import (
                AgenticDetectorError,
            )

            _agentic_error_cls = AgenticDetectorError
        except ImportError:
            logger.warning(
                "#2331: agentic_virtue_detectors importable-check failed — "
                "a wired callable cannot upgrade the detectors."
            )

    async def _evaluate_unit(
        text: str, context_level: Optional[ContextLevel] = None
    ) -> Tuple[Dict[str, Any], Optional[str]]:
        """Score one unit; return ``(result, degraded_reason)``.

        Shared by the per-argument units and the whole-text fallback (#2444:
        the fallback used to call the evaluator bare, so it neither degraded
        by name nor said which layer scored). ``context_level`` est le niveau
        DÉCLARÉ (#2403) : ``None`` laisse l'évaluateur l'inférer de la
        longueur — le même argument est passé au re-jeu dégradé, sinon la
        reprise lexical jugerait un autre objet que l'appel initial.
        ``lang`` est la langue DÉCIDÉE SUR LE DOCUMENT (#2588 review-2),
        portée par les DEUX appels : une reprise qui changerait d'échelle de
        lisibilité jugerait un autre objet que l'appel initial.
        """
        try:
            return (
                await asyncio.to_thread(
                    evaluator.evaluate,
                    text,
                    lang=lang,
                    context_level=context_level,
                ),
                None,
            )
        except Exception as exc:
            if _agentic_error_cls is not None and isinstance(exc, _agentic_error_cls):
                # #2331 — the per-unit named degraded path: the agentic
                # chain produced nothing for THIS unit. Provenance
                # decides — lexical re-run (explicit None overrides the
                # constructor wiring), reason recorded in the phase
                # state output, never only in a log. Any other
                # exception (fail-loud deps gate included) propagates.
                reason = f"{type(exc).__name__}: {str(exc)[:160]}"
                result = await asyncio.to_thread(
                    evaluator.evaluate,
                    text,
                    agentic_llm=None,
                    lang=lang,
                    context_level=context_level,
                )
                return result, reason
            raise

    def _agentic_wiring(
        units_evaluated: int, units_degraded: Dict[str, str]
    ) -> Dict[str, Any]:
        # #2331 — provenance of the layer that produced these scores, in the
        # STATE output (not only a log): "wired" (model route + which units
        # degraded per-unit to lexical and why) or the named degraded mode
        # when no route resolved.
        return {
            "mode": (
                "wired" if agentic_llm is not None else f"degraded_{agentic_route}"
            ),
            "route": agentic_route,
            "model": agentic_model,
            "units_evaluated": units_evaluated,
            "units_degraded": units_degraded,
        }

    async def _whole_text_output() -> Dict[str, Any]:
        # No argument unit to score: the whole text is the one unit, with the
        # same degraded path and the same provenance (#2444).
        result, reason = await _evaluate_unit(input_text)
        if isinstance(result, dict):
            result["agentic_wiring"] = _agentic_wiring(
                1, {"text": reason} if reason is not None else {}
            )
        return result

    if raw_args:
        # #2331 — units are evaluated concurrently under an EXPLICIT bound
        # (``_AGENTIC_QUALITY_MAX_WORKERS``): a wired unit parks its thread on
        # sequential LLM detector calls, so units in flight = LLM streams in
        # flight. The bound is a wiring parameter, not a benchmark default.
        _unit_sem = asyncio.Semaphore(_AGENTIC_QUALITY_MAX_WORKERS)
        # #4426 — the passage each unit was marked on: the appreciation reads
        # the same object as the marks.
        passages_by_id: Dict[str, str] = {}

        async def _eval_unit(
            i: int, arg: Any
        ) -> Tuple[int, str, Optional[Dict[str, Any]], Optional[str]]:
            arg_text = arg.get("text", str(arg)) if isinstance(arg, dict) else str(arg)
            # #2850 — the id is the unit's OWN state id (the writer keys
            # per_argument_scores by it); positional minting survives only
            # for the stateless fallback, whose units carry no unit_id.
            arg_id = str(arg.get("unit_id") or f"arg_{i+1}")
            if len(arg_text) < 10:
                return i, arg_id, None, None
            # #2403 — l'unité jugée est la claim PLUS le passage source où
            # elle se situe, localisé via la citation de l'extracteur. Le
            # niveau est DÉCLARÉ (LOCAL_CONTEXT), pas deviné de la longueur :
            # juger la paraphrase seule faisait exister les 7 vertus
            # structurelles selon la verbosité de la session d'extraction.
            # Citation non localisable → l'unité reste CLAIM (niveau inféré,
            # comportement d'avant), et le rendement le compte.
            quote = arg.get("source_quote", "") if isinstance(arg, dict) else ""
            span = locate_quote(input_text, str(quote or ""))
            if span is not None:
                passage = sentence_passage(input_text, span[0], span[1])
                judged = f"{arg_text}\n{passage}" if passage else arg_text
                declared_level = ContextLevel.LOCAL_CONTEXT if passage else None
            else:
                judged = arg_text
                declared_level = None
            if span is not None and passage:
                passages_by_id[arg_id] = passage
            async with _unit_sem:
                result, reason = await _evaluate_unit(judged, declared_level)
            if isinstance(result, dict):
                result["evaluated_on"] = (
                    "claim+passage" if span is not None and passage else "claim"
                )
            return i, arg_id, result, reason

        # #2850 slice A — raw_args IS the stratified selection (≤8 by
        # construction); the residual head-slice here was the old cap's
        # second face, and it is gone with the defect it measured.
        outcomes = await asyncio.gather(
            *(_eval_unit(i, a) for i, a in enumerate(raw_args))
        )
        results: Dict[str, Any] = {}
        degraded_units: Dict[str, str] = {}
        for i, arg_id, result, degraded_reason in outcomes:
            if not isinstance(result, dict):
                continue
            if degraded_reason is not None:
                degraded_units[arg_id] = degraded_reason
            # (#289) Penalize score if argument is targeted by a fallacy
            if i in fallacy_targets:
                penalty = min(0.3 * len(fallacy_targets[i]), 0.6)
                original_score = result.get("note_finale", 0)
                result["note_finale"] = max(
                    0, original_score - original_score * penalty
                )
                result["fallacy_penalty"] = {
                    "applied": True,
                    "fallacies": fallacy_targets[i],
                    "penalty_factor": penalty,
                    "original_score": original_score,
                }
            results[arg_id] = result
        # Also compute aggregate
        if results:
            all_overalls = [
                r.get("note_finale", 0)
                for r in results.values()
                if isinstance(r.get("note_finale"), (int, float))
            ]
            aggregate_score = (
                sum(all_overalls) / len(all_overalls) if all_overalls else 0
            )

            # LLM enrichment pass (#290): deeper qualitative analysis with fallacy context
            llm_enrichment = await _llm_enrich_quality(
                results, raw_args, detected_fallacies, passages=passages_by_id
            )

            # (#290) Merge per-argument LLM assessments back into results
            if llm_enrichment and isinstance(llm_enrichment.get("enrichments"), list):
                for enr in llm_enrichment["enrichments"]:
                    if not isinstance(enr, dict):
                        continue
                    eid = enr.get("arg_id", "")
                    if eid in results and isinstance(results[eid], dict):
                        results[eid]["llm_assessment"] = enr.get("llm_assessment", "")
                        results[eid]["reasoning_assessment"] = enr.get(
                            "reasoning_assessment", ""
                        )
                        results[eid]["evidence_quality"] = enr.get(
                            "evidence_quality", ""
                        )
                        results[eid]["bias_indicators"] = enr.get("bias_indicators", [])

            output = {
                "per_argument_scores": results,
                "aggregate_score": round(aggregate_score, 2),
                "arguments_evaluated": len(results),
                # Keep top-level keys for state writer compatibility
                "note_finale": aggregate_score,
                "scores_par_vertu": _aggregate_virtue_scores(results),
                "agentic_wiring": _agentic_wiring(len(results), degraded_units),
                # #2403 — combien d'unités ont été jugées sur claim+passage
                # (niveau LOCAL_CONTEXT déclaré) vs paraphrase seule. Un
                # rendu où tout est « claim_only » dit que la localisation
                # a échoué, pas que le document n'a pas de passages.
                "passage_basis": {
                    "claim_and_passage": sum(
                        1
                        for r in results.values()
                        if isinstance(r, dict)
                        and r.get("evaluated_on") == "claim+passage"
                    ),
                    "claim_only": sum(
                        1
                        for r in results.values()
                        if isinstance(r, dict) and r.get("evaluated_on") == "claim"
                    ),
                },
            }
            if detected_fallacies:
                _fallacy_cross: Dict[str, Any] = {
                    "fallacies_found": len(detected_fallacies),
                    "arguments_penalized": len(fallacy_targets),
                }
                # #2850 lot 5 — the enrichment prompt shows only the first 6
                # fallacies; the cross-reference pairs shown de found.
                if isinstance(llm_enrichment, dict):
                    _fallacy_cross["prompt_shown"] = llm_enrichment.get(
                        "basis", {}
                    ).get("fallacies_in_prompt", 0)
                output["fallacy_cross_reference"] = _fallacy_cross
            if llm_enrichment:
                output["llm_enrichment"] = llm_enrichment
            # Trace entry for quality evaluation specialist
            _state = context.get("_state_object")
            if _state is not None and output.get("per_argument_scores"):
                # #2969: reacts_to names what this run actually consumed.
                _consumed, _empty = _consumed_react_targets(
                    [
                        ("extract", raw_args),
                        ("hierarchical_fallacy", detected_fallacies),
                    ]
                )
                _state.add_trace_entry(
                    phase="quality",
                    agent="QualityScorer",
                    reacts_to=_consumed,
                    summary=_quality_trace_summary(len(results), output)
                    + (
                        f" Entrées vides à la lecture : {', '.join(_empty)}."
                        if _empty
                        else ""
                    ),
                )
            return output
        # Fallback if no results
        return await _whole_text_output()
    else:
        return await _whole_text_output()


def _quality_fraction(scores: Any) -> Optional[float]:
    """Share of the ceiling that was actually reachable on this unit (#1907).

    ``note_finale`` alone is no longer on a fixed scale: an argument evaluated
    on nine dimensions and one evaluated on two are summed over different
    denominators, so comparing or printing the raw value ranks instrument reach
    rather than argument quality. Returns ``None`` when the unit carries no
    usable measurement — the caller must then say "unmeasured", never 0.
    """
    if not isinstance(scores, dict):
        return None
    note = scores.get("note_finale")
    ceiling = scores.get("note_max_applicable")
    if not isinstance(note, (int, float)):
        return None
    if isinstance(ceiling, (int, float)) and ceiling > 0:
        return float(note) / float(ceiling)
    return None


def _quality_trace_summary(n_evaluated: int, output: Any) -> str:
    """Trace line for the quality phase, on an honest scale (#1907).

    The previous wording read "score moyen: 1.8/10", which is what a corpus of
    isolated claims produced when seven inapplicable dimensions were averaged
    in as zeros. There is no fixed /10 to report: each unit has its own
    reachable ceiling, so we report the share of it that held.

    #2331: the line also names the layer that produced the scores — the
    degraded mode is traced in the STATE trace, never only in a log.
    """
    per_arg = output.get("per_argument_scores", {}) if isinstance(output, dict) else {}
    fracs = [
        f for f in (_quality_fraction(s) for s in per_arg.values()) if f is not None
    ]
    if not fracs:
        body = (
            f"Évaluation qualité de {n_evaluated} arguments — part des "
            "dimensions applicables non mesurable sur ce run. "
            "Détection par vertus rhétoriques."
        )
    else:
        avg = sum(fracs) / len(fracs)
        body = (
            f"Évaluation qualité de {n_evaluated} arguments — {avg:.0%} des "
            "dimensions applicables tiennent en moyenne. "
            "Détection par vertus rhétoriques."
        )
    wiring = output.get("agentic_wiring", {}) if isinstance(output, dict) else {}
    if isinstance(wiring, dict):
        mode = wiring.get("mode")
        n_deg = len(wiring.get("units_degraded", {}) or {})
        if mode == "wired":
            body += " Couche agentic câblée (#2331)."
        elif isinstance(mode, str):
            body += f" Couche agentic en repli lexical explicite — mode {mode} (#2331)."
        if n_deg:
            body += (
                f" {n_deg} unité(s) dégradée(s) en lexical après échec de "
                "chaîne agentic (#2331)."
            )
    # #2850 lot 5 — the trace says what the enrichment model was shown:
    # whole units (#4426), and the first 6 fallacies (counts only, #2908).
    enrichment = output.get("llm_enrichment") if isinstance(output, dict) else None
    if isinstance(enrichment, dict) and isinstance(enrichment.get("basis"), dict):
        eb = enrichment["basis"]
        shown = eb.get("fallacies_in_prompt", 0)
        clause = (
            f" Enrichissement LLM : {eb.get('units_in_prompt', 0)} unité(s) "
            f"lues en entier, {eb.get('units_with_passage', 0)} avec leur passage"
        )
        if eb.get("fallacies_available"):
            clause += f", {shown} de {eb.get('fallacies_available')} sophismes montrés"
        body += clause + ". (#2850)"
    return body


def _aggregate_virtue_scores(per_arg_results: Dict[str, Any]) -> Dict[str, float]:
    """Average virtue scores across all evaluated arguments."""
    all_virtues: Dict[str, list[float]] = {}
    for result in per_arg_results.values():
        if not isinstance(result, dict):
            continue
        scores = result.get("scores_par_vertu", {})
        if not isinstance(scores, dict):
            continue
        for virtue, score in scores.items():
            if isinstance(score, (int, float)):
                all_virtues.setdefault(virtue, []).append(score)
    return {
        v: round(sum(vals) / len(vals), 2) for v, vals in all_virtues.items() if vals
    }


#: #4426 — the appreciation is printed beside the mark, on a French page. It is
#: asked for that reader, in the form of #4271 and #4284: the language is
#: decided when the finding is recorded, never translated at print.
ASSESSMENT_ASK_FR = (
    "Rédige llm_assessment en français, en deux phrases au plus, pour un "
    "lecteur qui n'a que le texte sous les yeux : ce que l'argument établit "
    "et ce qu'il laisse sans appui, sans un mot de la note, du nom d'une "
    "vertu ni d'une pénalité. Chaque texte est tiré d'un document plus long : "
    "ne lui reproche pas d'être un extrait."
)


async def _llm_enrich_quality(
    heuristic_results: Dict[str, Any],
    raw_args: List[Any],
    detected_fallacies: Optional[List[Any]] = None,
    passages: Optional[Dict[str, str]] = None,
) -> Optional[Dict[str, Any]]:
    """LLM enrichment pass for quality evaluation (#290).

    Sends heuristic scores + argument text + fallacy context to LLM for
    deeper qualitative analysis: implicit assumptions, reasoning strength,
    evidence quality, bias indicators.
    The LLM enriches — it does NOT replace heuristic scores.

    ``passages`` maps a unit id to the passage its marks were given on (#4426):
    the appreciation reads the same object as the marks, whole. Cut at 200
    characters, 50 of the 67 units of a cycle reached the model amputated, and
    14 of their appreciations reproached the speaker for our cut.

    Returns None if LLM is unavailable or fails.
    """
    try:
        client, model_id = _get_openai_client()
        if not client:
            return None

        # #2959 — match units BY ID, never by position: heuristic results are
        # keyed by each unit's state id (the writer's key, #2850), and the
        # stratified selection makes ids and positions diverge — parsing
        # arg_16 as position 16 sent another unit's text, or none at all
        # (measured on doc_A: every enriched unit read ``Text: ""``). The
        # minting mirrors _eval_unit exactly, so a stateless unit (no
        # unit_id) still answers to its arg_{i+1}.
        units_by_id: Dict[str, Any] = {}
        for i, unit in enumerate(raw_args):
            if isinstance(unit, dict):
                unit_id = str(unit.get("unit_id") or f"arg_{i+1}")
            else:
                unit_id = f"arg_{i+1}"
                unit = {"text": str(unit)}
            units_by_id[unit_id] = unit

        # Build summary of heuristic scores for LLM context. The whole
        # selection goes in (≤8 by construction, #2850): the former [:4]
        # cap predates the budget-bounded selection and left half of it —
        # unrecorded — without a narrative.
        score_summary = []
        units_with_passage = 0
        for arg_id, scores in heuristic_results.items():
            if not isinstance(scores, dict):
                continue
            unit = units_by_id.get(arg_id)
            if unit is None:
                # Unknown id: no text to show — never another unit's.
                continue
            virtues = scores.get("scores_par_vertu", {})
            note = scores.get("note_finale", 0)
            arg_text = unit.get("text", str(unit))
            weakest = min(virtues, key=virtues.get) if virtues else "unknown"
            penalty_info = ""
            fallacy_penalty = scores.get("fallacy_penalty", {})
            if fallacy_penalty.get("applied"):
                penalty_info = (
                    f"\n  FALLACY PENALTY: {fallacy_penalty.get('fallacies', [])}, "
                    f"penalty={fallacy_penalty.get('penalty_factor', 0):.0%}"
                )
            passage = (passages or {}).get(arg_id, "")
            units_with_passage += bool(passage)
            shown = f"  Text: {arg_text}"
            if passage and str(arg_text).strip() in passage:
                shown = f"  Text: {passage}"
            elif passage:
                shown += f"\n  Passage of the document: {passage}"
            score_summary.append(
                f"[{arg_id}] score={note:.1f}/9, weakest={weakest}\n"
                f"{shown}{penalty_info}"
            )

        if not score_summary:
            return None

        # (#290) Include fallacy context in prompt
        fallacy_context = ""
        if detected_fallacies:
            fallacy_lines = []
            for f in detected_fallacies[:6]:
                if not isinstance(f, dict):
                    continue
                ftype = f.get("type", f.get("fallacy_type", "unknown"))
                target = f.get("target_argument", "")[:80]
                fallacy_lines.append(f'  - {ftype}: "{target}"')
            if fallacy_lines:
                fallacy_context = (
                    "\n\nDETECTED FALLACIES in this text:\n"
                    + "\n".join(fallacy_lines)
                    + "\n\nFactor these fallacies into your quality assessment. "
                    "Arguments affected by fallacies should receive harsher assessments "
                    "on reasoning_assessment and evidence_quality."
                )

        det_params = _get_determinism_params()
        response = await _guarded_chat_completion(
            client,
            model=model_id,
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You are an argument quality expert. Given heuristic quality scores "
                        "for arguments, provide deeper qualitative analysis. For each argument:\n"
                        "1. Identify implicit assumptions\n"
                        "2. Assess reasoning strength (beyond what regex can detect)\n"
                        "3. Evaluate evidence quality\n"
                        "4. Note any bias indicators\n"
                        "5. Suggest how the weakest virtue could be improved\n"
                        "6. Write a brief qualitative assessment\n\n"
                        "When an argument carries a passage of the document, "
                        "assess what the passage says: the text above it is the "
                        "analyst's own summary.\n"
                        + ASSESSMENT_ASK_FR
                        + "\n\nRespond with ONLY a JSON object:\n"
                        '{"enrichments": [{"arg_id": "arg_1", '
                        '"implicit_assumptions": ["..."], '
                        '"reasoning_assessment": "strong/moderate/weak", '
                        '"evidence_quality": "strong/moderate/weak/none", '
                        '"bias_indicators": ["..."], '
                        '"improvement_suggestion": "...", '
                        '"llm_assessment": "..."}]}'
                    ),
                },
                {
                    "role": "user",
                    "content": "\n\n".join(score_summary) + fallacy_context,
                },
            ],
            **det_params,
        )
        raw = response.choices[0].message.content or ""
        text_content = raw.strip()
        if "```json" in text_content:
            text_content = text_content.split("```json")[1].split("```")[0]
        elif "```" in text_content:
            text_content = text_content.split("```")[1].split("```")[0]
        start = text_content.find("{")
        end = text_content.rfind("}") + 1
        if start >= 0 and end > start:
            parsed = json.loads(text_content[start:end])
            # #2850 lot 5 — the prompt carries whole units (#4426) and the
            # first 6 fallacies. The parsed dict rides the quality payload
            # (lot 4's ``llm_enrichment`` key), so the basis rides WITH it —
            # the reader of an llm_assessment learns what the model was shown.
            # Counts only.
            if isinstance(parsed, dict):
                parsed["basis"] = {
                    "units_in_prompt": len(score_summary),
                    "units_with_passage": units_with_passage,
                    "fallacies_in_prompt": (
                        len(fallacy_lines) if detected_fallacies else 0
                    ),
                    "fallacies_available": len(detected_fallacies or []),
                }
            return parsed  # type: ignore[no-any-return]
    except LLMCacheMiss:
        # #2320: a replay miss is a lane defect (missing/drifting cassette),
        # never a product degradation — it must traverse, not be dropped.
        raise
    except Exception as e:
        logger.debug(f"LLM quality enrichment skipped: {e}")
    return None


def _parse_counter_array(raw: str) -> List[Dict[str, Any]]:
    """Extract a JSON array of counter-argument dicts from an LLM response."""
    text_content = (raw or "").strip()
    if "```json" in text_content:
        text_content = text_content.split("```json")[1].split("```")[0]
    elif "```" in text_content:
        text_content = text_content.split("```")[1].split("```")[0]
    start_arr = text_content.find("[")
    end_arr = text_content.rfind("]") + 1
    if start_arr >= 0 and end_arr > start_arr:
        try:
            parsed = json.loads(text_content[start_arr:end_arr])
            if isinstance(parsed, list):
                return [c for c in parsed if isinstance(c, dict)]
        except Exception:
            pass
    start = text_content.find("{")
    end = text_content.rfind("}") + 1
    if start >= 0 and end > start:
        try:
            obj = json.loads(text_content[start:end])
            if isinstance(obj, dict):
                return [obj]
        except Exception:
            pass
    return []


# #4176 — a fallacy target opens with the passage of the document, then our
# reading of it. The two openings are also how a stored counter is recognised
# as a reply to a fallacy (``lens_convergence``).
FALLACY_PASSAGE_OPENING = "passage: «"
FALLACY_READING_OPENING = "our reading of it ["
FALLACY_TARGET_OPENINGS = (FALLACY_PASSAGE_OPENING, FALLACY_READING_OPENING)

_PASSAGE_REPLY_INSTRUCTION = (
    "Each item is a passage of the document, followed by the analyst's own "
    "reading of it. The counter-argument answers what the PASSAGE asserts; it "
    "never argues for or against the analyst's reading or its label."
)

# The identifiers of the descent that the fallacy writer appends to a
# justification: not part of the reading.
_FALLACY_TRACE_SUFFIX_RE = re.compile(r"(?:\s*\[(?:taxonomy|trace):[^\]]*\])+\s*$")


def _fallacy_reading_target(passage: str, fallacy_type: str, justification: str) -> str:
    """#4176 — what the generator is offered for one fallacy.

    The justification travels whole: cut at 100 characters and sent without the
    passage, it left the model nothing but our label to answer. ``passage`` is
    empty when no unit text is known for the finding; the reading then travels
    alone.
    """
    reading = f"{FALLACY_READING_OPENING}{fallacy_type}]: {justification}"
    if not passage:
        return reading
    return f"{FALLACY_PASSAGE_OPENING}{passage}»\n{reading}"


async def _generate_counters_for_targets(
    client: Any,
    model_id: str,
    targets: List[str],
    batch_size: int = 12,
    k_per_target: int = 1,
    target_ids: Optional[List[Optional[str]]] = None,
    context_note: str = "",
    passage_count: int = 0,
) -> List[Dict[str, Any]]:
    """Generate ``k_per_target`` counter-arguments per target via the LLM.

    GG #696 introduced one-CA-per-target sweep; GG-bis #709 added retry on thin
    batches. Track YY #730 observed that ``args_count + 1`` total CAs (the floor
    of one-per-arg + retry overflow) under-shoots zero-shot baselines on smaller
    corpora — on corpus_C with 12 args, the CONV path produced 13 CAs vs 18 from
    the zero-shot reference. Defaulting ``k_per_target=2`` and asking the LLM to
    use DIFFERENT rhetorical strategies per CA brings the CONV volume above the
    zero-shot baseline on every observed corpus without raising ``batch_size``
    (no mega-prompt drop-off) or relaxing the per-target coverage guarantee.

    #2968 — the target's IDENTITY travels as an opaque key. Each offered item
    carries ``target_ids[i]`` as its key; the prompt asks for the key back in
    ``target_argument`` and the returned id is accepted ONLY if it is one the
    batch offered. Every counter is stamped ``target_unit_id`` (the validated
    key, or None with a ``target_unresolved_reason``) and ``target_text`` (the
    offered text of the key it answers). Callers that pass no ``target_ids``
    get no stamped id — the free-text echo never resolves an id.

    #1649 — the prompt now asks for ``attacked_component`` (premise /
    inference / conclusion): WHICH part of the target the counter attacks.
    Only the canonical trio survives stamping; the ASPIC consumer reads the
    field to emit one undercut rule for an ``inference`` counter.

    #3377 — ``context_note`` is the historian's labelled situation block,
    appended to the system prompt AFTER the base contract, same convention as
    nl_to_logic (one producer of the wording; empty note = the previous
    prompt byte for byte).

    #4176 — the first ``passage_count`` targets are fallacy readings
    (:func:`_fallacy_reading_target`). They are batched apart, under the
    instruction to answer the passage and not the reading; the other batches
    keep the prompt they had.

    #4288 — the prompt asks for one more field, ``outside_fact``: the fact the
    objection relies on that the passage does not state, in one short
    sentence, or an empty string; and it says to argue from the passage first
    when both are possible. The stamper keeps the field; a reply that carries
    none is recorded as not said, never as "none".
    """
    counters: List[Dict[str, Any]] = []
    det_params = _get_determinism_params()
    k = max(1, int(k_per_target))
    if k == 1:
        prompt_count_clause = (
            "Return EXACTLY one counter-argument per listed item, "
            "using the most appropriate strategy."
        )
    else:
        prompt_count_clause = (
            f"For EACH listed item, generate {k} DISTINCT counter-arguments "
            f"using DIFFERENT strategies "
            f"(reductio ad absurdum, counter-example, distinction, "
            f"reformulation, concession+pivot — pick {k} different ones). "
            f"Total = {k} × (number of items). Each CA must target the same "
            f"item but via a different rhetorical move."
        )
    # #2344: the strength scale is the enum the evaluator weighs, so every mark
    # it can read is one the model is offered.
    from argumentation_analysis.agents.core.counter_argument.definitions import (
        ArgumentStrength,
        DECISIVE_CRITERION,
    )

    strength_scale = "|".join(s.value for s in ArgumentStrength)
    # #1633 — TRAP: the identically-named ``target_argument`` field in
    # ``phase_hierarchical_fallacy_output`` is an ``arg_N`` IDENTIFIER, while
    # here it carries the echoed KEY of the offered item. Same name, two
    # meanings — a consumer must know which payload it is reading. Do not
    # unify the two branches.
    # #1649 — the reply says WHICH part of the target it attacks; the ASPIC
    # consumer turns an "inference" counter into one undercut rule.
    # #4288 — the reply also says which fact outside the passage the objection
    # relies on, if any: the report states it as unverified, and never in its
    # own name.
    system_prompt = (
        "You are an expert in argumentation and counter-argument generation. "
        + prompt_count_clause
        + " Rédige counter_argument en français, en deux phrases au plus. "
        " Each listed item starts with its [key] — answer with that key "
        "verbatim in target_argument. For each counter, attacked_component "
        "names WHICH part of the target it attacks: premise (one of its "
        "stated premises), inference (the step from premises to conclusion), "
        "or conclusion (the claim itself). Argue from the passage first when "
        "both are possible. outside_fact names the fact the objection relies "
        "on that the passage does not state, in one short sentence, or an "
        "empty string when it relies on none. Respond with ONLY a JSON "
        "array:\n"
        '[{"counter_argument": "text", "strategy_used": "name", '
        '"target_argument": "[key of the item you counter]", '
        f'"strength": "{strength_scale}", '
        '"attacked_component": "premise|inference|conclusion", '
        '"outside_fact": "the fact it relies on that the passage does not '
        'state, or an empty string", '
        '"reasoning": "why this works"}, ...]\n' + DECISIVE_CRITERION
    )
    passage_prompt = f"{system_prompt}\n\n{_PASSAGE_REPLY_INSTRUCTION}"
    # #3377 — the historian's situation rides on the SYSTEM prompt, after the
    # counter contract: same convention as nl_to_logic (one producer of the
    # wording; empty note = the previous prompt byte for byte).
    if context_note:
        system_prompt = f"{system_prompt}\n\n{context_note}"
        passage_prompt = f"{passage_prompt}\n\n{context_note}"
    ids: List[Optional[str]] = (
        list(target_ids) if target_ids is not None else [None] * len(targets)
    )
    batches = [
        (start, min(start + batch_size, end), prompt)
        for first, end, prompt in (
            (0, passage_count, passage_prompt),
            (passage_count, len(targets), system_prompt),
        )
        for start in range(first, end, batch_size)
    ]
    for start, stop, batch_prompt in batches:
        batch = targets[start:stop]
        batch_ids = ids[start:stop]
        # #2968: the key is the offered id when there is one, unique per batch
        # (a positional key would rebuild the very defect this fixes).
        keys: List[str] = []
        for i, tid in enumerate(batch_ids):
            key = str(tid) if tid else f"item_{start + i + 1}"
            while key in keys:
                key += "'"
            keys.append(key)
        text_by_key = dict(zip(keys, batch))
        targets_text = "\n".join(f"[{key}] {t}" for key, t in zip(keys, batch))
        expected = k * len(batch)
        try:
            response = await _guarded_chat_completion(
                client,
                model=model_id,
                messages=[
                    {"role": "system", "content": batch_prompt},
                    {"role": "user", "content": targets_text},
                ],
                **det_params,
            )
            raw = response.choices[0].message.content or ""
            parsed = _parse_counter_array(raw)
            counters.extend(
                _stamp_counter_targets(parsed, keys, text_by_key, batch_ids)
            )
            # GG-bis #709: retry once if the batch returned fewer CAs than the
            # k-per-target floor (k * batch_len). #730 raises the threshold to
            # the k floor instead of the one-per-target floor.
            if parsed and len(parsed) < expected:
                logger.info(
                    f"Counter-argument batch [{start}:{stop}] "
                    f"thin ({len(parsed)}/{expected} with k={k}), retrying"
                )
                try:
                    retry = await _guarded_chat_completion(
                        client,
                        model=model_id,
                        messages=[
                            {"role": "system", "content": batch_prompt},
                            {"role": "user", "content": targets_text},
                        ],
                        **det_params,
                    )
                    retry_raw = retry.choices[0].message.content or ""
                    retry_parsed = _parse_counter_array(retry_raw)
                    counters.extend(
                        _stamp_counter_targets(
                            retry_parsed, keys, text_by_key, batch_ids
                        )
                    )
                except LLMCacheMiss:
                    raise
                except Exception as retry_err:
                    logger.warning(f"Counter-argument retry failed: {retry_err}")
        except LLMCacheMiss:
            raise
        except Exception as e:
            logger.warning(f"Counter-argument batch [{start}:{stop}] failed: {e}")
    return counters


def _stamp_counter_targets(
    counters: List[Dict[str, Any]],
    keys: List[str],
    text_by_key: Dict[str, str],
    batch_ids: List[Optional[str]],
) -> List[Dict[str, Any]]:
    """#2968 — stamp each returned counter with the target it answers.

    The echoed key is accepted ONLY if it is one the batch offered; the id it
    resolves to is the offered id behind that key. An echo that matches no
    offered key — a number, a paraphrase, free prose — leaves
    ``target_unit_id`` None with the reason recorded: no substring, no
    first-match, no positional guess (#1019).
    """
    id_by_key = {key: batch_ids[i] for i, key in enumerate(keys) if i < len(batch_ids)}
    stamped: List[Dict[str, Any]] = []
    for ca in counters:
        if not isinstance(ca, dict):
            stamped.append(ca)
            continue
        # Provenance is assigned by the producer, never by the model reply.
        ca.pop("source_fallacy_id", None)
        echo = str(ca.get("target_argument", "")).strip()
        key = (
            echo[1:-1].strip() if echo.startswith("[") and echo.endswith("]") else echo
        )
        if key in text_by_key:
            ca["target_unit_id"] = id_by_key.get(key)
            ca["target_text"] = text_by_key[key]
            if ca["target_unit_id"] is None:
                ca["target_unresolved_reason"] = "target carried no id"
        else:
            ca["target_unit_id"] = None
            ca["target_text"] = None
            ca["target_unresolved_reason"] = (
                f"echoed target {echo[:60]!r} matches no offered key"
            )
        # #1649 — the component survives only in its canonical vocabulary
        # (normalized lower): a reply that says something else carries no
        # component, not a guessed one — the ASPIC consumer reads exactly
        # the trio.
        component = str(ca.get("attacked_component", "")).strip().lower()
        if component in ("premise", "inference", "conclusion"):
            ca["attacked_component"] = component
        else:
            ca.pop("attacked_component", None)
        # #4288 — the fact the objection says it relies on, kept as the model
        # wrote it, on one line. An empty string says it relies on none, and
        # is kept as such; no field, or one that is not a string, is not said
        # and stays absent — never read as "none".
        outside = ca.get("outside_fact")
        if isinstance(outside, str):
            ca["outside_fact"] = " ".join(outside.split())
        else:
            ca.pop("outside_fact", None)
        stamped.append(ca)
    return stamped


def _outside_fact_field(ca: Dict[str, Any]) -> Dict[str, str]:
    """#4288 — ``outside_fact`` for the state, as the stamper kept it.

    The field itself when the counter carries a string — an empty one says
    the objection relies on no outside fact, and is kept as such; nothing
    when it carries none, so the state records "not said" by the key's
    absence.
    """
    outside = ca.get("outside_fact")
    return {"outside_fact": outside} if isinstance(outside, str) else {}


def _evaluator_mark(ca: Dict[str, Any]) -> Optional[float]:
    """#4279 — the mark an objection carries when the conversational sweep
    writes it.

    No evaluator runs on this path: the mark is the one the evaluator gave
    (``evaluation_score``) when the record carries one, and ``None``
    otherwise. The sweep used to write ``0.0`` in place of a mark nobody
    gave — 43 of the 48 objections of the recorded conversational state.
    """
    raw = ca.get("evaluation_score")
    if raw is None or isinstance(raw, bool):
        return None
    try:
        return float(raw)
    except (TypeError, ValueError):
        return None


async def _generate_counter_arguments_from_state(state: Any) -> Dict[str, Any]:
    """Ensure >=k counter-arguments per identified argument (GG #696 + YY #730).

    The conversational path under-produces counter-arguments (the agent emits a
    handful before its turn budget runs out), so the collaborative path loses to
    the zero-shot baseline on volume. This deterministic post-processor mirrors
    the Dung/modal/ASPIC post-processors: after the dialogue, it sweeps every
    identified argument and generates targeted counter-arguments, written back
    via ``state.add_counter_argument`` — #4279: with no mark unless an
    evaluator gave one.

    YY #730: defaults to ``k_per_target=2`` so total CA = ``2 × args`` beats the
    zero-shot baseline on the observed A/B/C corpora (max 0-shot=18, min
    args=12 ⇒ 24 ≥ 18+marge). If the state exposes ``zero_shot_reference``,
    calibrate k dynamically with a +1 safety margin.
    """
    args = getattr(state, "identified_arguments", []) or []
    # #2968: each target carries its id (the state's own key) — dict form is
    # {arg_id: description}, list form carries the id inside each entry.
    if isinstance(args, dict):
        pairs: List[Tuple[Optional[str], str]] = [
            (str(k), v if isinstance(v, str) else str(v)) for k, v in args.items()
        ]
    else:
        pairs = []
        for a in args:
            if isinstance(a, dict):
                aid = a.get("id") or a.get("arg_id")
                text = a.get("text") or a.get("description") or a.get("content") or ""
                pairs.append((str(aid) if aid else None, str(text)))
            else:
                pairs.append((None, str(a)))
    targets: List[str] = []
    target_ids: List[Optional[str]] = []
    for aid, text in pairs:
        text = text.strip()
        if text:
            targets.append(text)
            target_ids.append(aid)
    if not targets:
        return {"added": 0, "targets": 0}
    offered_ids = {aid for aid in target_ids if aid}

    client, model_id = _get_openai_client()
    if not client:
        return {"added": 0, "targets": len(targets)}

    # YY #730: calibrate k_per_target. Default k=2 covers the observed corpora
    # without raising batch_size. If the state exposes a zero-shot reference,
    # bump k just enough to clear it with a +1 safety margin.
    k_per_target = 2
    zs_ref = getattr(state, "zero_shot_reference", None)
    if isinstance(zs_ref, dict):
        zs_ca = zs_ref.get("counter_arguments", 0) or 0
        try:
            zs_ca_int = int(zs_ca)
            target_total = max(2 * len(targets), zs_ca_int + 1)
            k_per_target = max(2, -(-target_total // len(targets)))  # ceil div
        except (TypeError, ValueError):
            pass

    # #3377 — the historian's situation note reaches this generator too
    # (same ONE producer as nl_to_logic; empty note = byte-identical prompt).
    from argumentation_analysis.agents.core.context.historian import (
        context_note as _historian_note,
    )

    _sweep_note = _historian_note(state)

    counters = await _generate_counters_for_targets(
        client,
        model_id,
        targets,
        k_per_target=k_per_target,
        target_ids=target_ids,
        context_note=_sweep_note,
    )

    def _ca_target(ca: Dict[str, Any]) -> Tuple[str, Optional[str]]:
        """(#2968) The offered text + the validated id of the answered target."""
        tid = ca.get("target_unit_id")
        tid = tid if isinstance(tid, str) and tid in offered_ids else None
        text = ca.get("target_text") or ca.get("target_argument") or ""
        return str(text)[:300], tid

    added = 0
    for ca in counters:
        if not isinstance(ca, dict):
            continue
        content = ca.get("counter_argument", "")
        if not content:
            continue
        score = _evaluator_mark(ca)
        original_arg, tid = _ca_target(ca)
        try:
            state.add_counter_argument(
                original_arg=original_arg,
                counter_content=str(content),
                strategy=str(ca.get("strategy_used", "")),
                score=score,
                target_arg_id=tid,
                **_outside_fact_field(ca),
            )
            added += 1
        except Exception as e:
            logger.debug(f"add_counter_argument failed: {e}")

    # GG-bis #709: guarantee >=1 CA per argument — retry uncovered targets once.
    # YY #730: retry still requests k_per_target CAs per uncovered item so total
    # CA count stays ≥ k × args even when the first batch missed targets.
    # #2968: coverage is measured by the VALIDATED id when the target carries
    # one — a substring on the free-text echo covered nothing real.
    if added < len(targets) and client:
        covered_indices: set[int] = set()
        covered_ids = {
            ca.get("target_unit_id")
            for ca in counters
            if isinstance(ca, dict) and ca.get("target_unit_id")
        }
        for i, (t, aid) in enumerate(zip(targets, target_ids)):
            if aid is not None:
                if aid in covered_ids:
                    covered_indices.add(i)
            else:
                for ca in counters:
                    if not isinstance(ca, dict):
                        continue
                    if t[:80] in str(ca.get("target_argument", "")):
                        covered_indices.add(i)
                        break
        uncovered = [t for i, t in enumerate(targets) if i not in covered_indices]
        uncovered_ids = [
            aid for i, aid in enumerate(target_ids) if i not in covered_indices
        ]
        if uncovered:
            logger.info(
                f"GG-bis: {len(uncovered)} targets uncovered "
                f"({len(covered_indices)}/{len(targets)}), retrying with k={k_per_target}"
            )
            try:
                retry_counters = await _generate_counters_for_targets(
                    client,
                    model_id,
                    uncovered,
                    k_per_target=k_per_target,
                    target_ids=uncovered_ids,
                    context_note=_sweep_note,
                )
                for ca in retry_counters:
                    if not isinstance(ca, dict):
                        continue
                    content = ca.get("counter_argument", "")
                    if not content:
                        continue
                    score = _evaluator_mark(ca)
                    original_arg, tid = _ca_target(ca)
                    try:
                        state.add_counter_argument(
                            original_arg=original_arg,
                            counter_content=str(content),
                            strategy=str(ca.get("strategy_used", "")),
                            score=score,
                            target_arg_id=tid,
                            **_outside_fact_field(ca),
                        )
                        added += 1
                    except Exception as e:
                        logger.debug(f"add_counter_argument retry failed: {e}")
            except LLMCacheMiss:
                raise
            except Exception as e:
                logger.warning(f"GG-bis coverage retry failed: {e}")

    return {"added": added, "targets": len(targets)}


async def _run_formal_logic_from_state(
    state: Any, input_text: str = ""
) -> Dict[str, int]:
    """Populate PL/FOL volet-1 writers on the conversational path (HH #697).

    The conversational dialogue routes formal logic to ``belief_sets`` and never
    calls the volet-1 writers, so ``propositional_analysis_results`` /
    ``fol_analysis_results`` stay empty (PL/FOL = 0) — losing the quantitative
    axis vs the zero-shot baseline. This deterministic post-processor mirrors the
    Dung/modal/ASPIC ones: it reuses ``_invoke_propositional_logic`` /
    ``_invoke_fol_reasoning`` so the formulas are Tweety-verified exactly as on
    the sequential path, then writes them back via the state's add_* methods.
    """
    result = {"pl_added": 0, "fol_added": 0}

    ident = getattr(state, "identified_arguments", None)
    if isinstance(ident, dict):
        arg_texts = [str(v).strip() for v in ident.values() if v]
    elif isinstance(ident, list):
        arg_texts = [
            (
                str(
                    a.get("text") or a.get("description") or a.get("content") or ""
                ).strip()
                if isinstance(a, dict)
                else str(a).strip()
            )
            for a in ident
        ]
    else:
        return result
    arg_texts = [t for t in arg_texts if t]
    if not arg_texts:
        return result

    context: Dict[str, Any] = {
        "_state_object": state,
        "phase_extract_output": {"arguments": [{"text": t} for t in arg_texts]},
        "source_metadata": {"opaque_id": getattr(state, "source_id", "conversational")},
    }

    # Propositional logic — only if not already populated.
    if hasattr(state, "add_propositional_analysis_result") and not getattr(
        state, "propositional_analysis_results", None
    ):
        try:
            pl_out = await _invoke_propositional_logic(input_text, context)
            formulas = pl_out.get("formulas", []) if isinstance(pl_out, dict) else []
            if formulas:
                # Three states (#1650): the canonical writer keeps an absent
                # ``satisfiable`` None, never folded onto False — and attaches
                # the #3122 cause/sources. One writer path, no duplicated
                # attach logic between the DAG and this arm.
                from argumentation_analysis.orchestration.state_writers import (
                    _write_propositional_to_state,
                )

                _write_propositional_to_state(pl_out, state, context)
                result["pl_added"] = len(formulas)
        except LLMCacheMiss:
            raise
        except Exception as e:
            logger.warning(f"Conversational PL enrichment failed: {e}")

    # First-order logic — only if not already populated.
    if hasattr(state, "add_fol_analysis_result") and not getattr(
        state, "fol_analysis_results", None
    ):
        try:
            fol_out = await _invoke_fol_reasoning(input_text, context)
            formulas = fol_out.get("formulas", []) if isinstance(fol_out, dict) else []
            if formulas:
                state.add_fol_analysis_result(
                    formulas,
                    fol_out.get(
                        "consistent"
                    ),  # None=unverified, True/False=verified (#1019)
                    fol_out.get("inferences", []) or [],
                    float(fol_out.get("confidence", 0.0) or 0.0),
                )
                sig = fol_out.get("fol_signature", [])
                if isinstance(sig, list) and sig:
                    state.fol_signature = sig
                # #3545 — this path appends its entry directly, not through
                # ``_write_fol_to_state``: the census is hung here too, so
                # the entry still says which gate emptied ``inferences``.
                from argumentation_analysis.orchestration.state_writers import (
                    _attach_conclusion_census,
                )

                _attach_conclusion_census(
                    getattr(state, "fol_analysis_results", None), fol_out
                )
                result["fol_added"] = len(formulas)
        except LLMCacheMiss:
            raise
        except Exception as e:
            logger.warning(f"Conversational FOL enrichment failed: {e}")

    return result


async def _run_quality_sweep_from_state(state: Any) -> Dict[str, int]:
    """Score every identified argument's quality on the conversational path (JJ #699).

    The conversational ``QualityAgent`` depends on the agent turn budget; when the
    budget runs out the dialogue emits 0 quality scores, so the collaborative path
    is non-deterministic and some corpora end with quality = 0. This deterministic
    post-processor mirrors the Dung/modal/ASPIC/PL/FOL ones: it reuses the robust
    sequential ``_invoke_quality_evaluator`` (9-virtue evaluator, deterministic —
    the LLM enrichment pass is optional) over ``state.identified_arguments`` and
    writes every score back via ``state.add_quality_score``. Gated by the caller on
    under-production, so it only fills gaps — it never overwrites agent scores.
    """
    result = {"added": 0}

    ident = getattr(state, "identified_arguments", None)
    if isinstance(ident, dict):
        arg_texts = [str(v).strip() for v in ident.values() if v]
    elif isinstance(ident, list):
        arg_texts = [
            (
                str(
                    a.get("text") or a.get("description") or a.get("content") or ""
                ).strip()
                if isinstance(a, dict)
                else str(a).strip()
            )
            for a in ident
        ]
    else:
        return result
    arg_texts = [t for t in arg_texts if t]
    if not arg_texts:
        return result

    if not hasattr(state, "add_quality_score"):
        return result

    context: Dict[str, Any] = {
        "phase_extract_output": {"arguments": [{"text": t} for t in arg_texts]},
    }
    try:
        q_out = await _invoke_quality_evaluator("", context)
    except LLMCacheMiss:
        raise
    except Exception as e:
        logger.warning(f"Conversational quality sweep failed: {e}")
        return result

    if not isinstance(q_out, dict):
        return result

    per_arg = q_out.get("per_argument_scores")
    if isinstance(per_arg, dict) and per_arg:
        already = set(getattr(state, "argument_quality_scores", {}) or {})
        for arg_id, scored in per_arg.items():
            if arg_id in already or not isinstance(scored, dict):
                continue
            try:
                state.add_quality_score(
                    arg_id,
                    scored.get("scores_par_vertu", {}) or {},
                    float(scored.get("note_finale", 0.0) or 0.0),
                    llm_assessment=scored.get("llm_assessment"),
                    fallacy_penalty=scored.get("fallacy_penalty"),  # #3133
                )
                result["added"] += 1
            except Exception as e:
                logger.debug(f"add_quality_score failed for {arg_id}: {e}")
    return result


async def _annotate_document_replies(
    context: Dict[str, Any], counters: List[Any], unit_texts: Dict[str, str]
) -> Dict[str, int]:
    """#4176 — ask whether the document replies to the best objections.

    Off unless the run was set to it (``document_reply_armed``, resolved once
    at pipeline setup). The verdicts are stamped on the counters themselves.
    """
    from argumentation_analysis.agents.core.counter_argument.document_reply import (
        DOCUMENT_REPLY_ON,
        annotate_document_replies,
    )

    state = context.get("_state_object")
    if not counters or getattr(state, "document_reply_armed", "") != DOCUMENT_REPLY_ON:
        return {}
    call, reason = _build_persona_callable("document_reply")
    if call is None:
        logger.info("DocumentReply: %s, no verdict.", reason)
        return {}
    counts = await annotate_document_replies(
        counters, unit_texts, str(getattr(state, "raw_text", "") or ""), call
    )
    logger.info("DocumentReply: %s", counts)
    return counts


async def _annotate_objection_aims(
    context: Dict[str, Any], counters: List[Any], unit_texts: Dict[str, str]
) -> Dict[str, int]:
    """#4176 — ask whom each counter-argument is aimed at.

    Off unless the run was set to it (``objection_aim_armed``, resolved once at
    pipeline setup). The answer is stamped on the counter itself.
    """
    from argumentation_analysis.agents.core.counter_argument.objection_aim import (
        OBJECTION_AIM_ON,
        annotate_objection_aims,
    )

    state = context.get("_state_object")
    if not counters or getattr(state, "objection_aim_armed", "") != OBJECTION_AIM_ON:
        return {}
    call, reason = _build_persona_callable("objection_aim")
    if call is None:
        logger.info("ObjectionAim: %s, no answer.", reason)
        return {}
    provenance = getattr(state, "argument_provenance", None) or {}
    source_quotes = {
        str(unit): str(entry.get("source_quote") or "")
        for unit, entry in provenance.items()
        if isinstance(entry, dict)
    }
    counts = await annotate_objection_aims(
        counters,
        unit_texts,
        source_quotes,
        str(getattr(state, "raw_text", "") or ""),
        call,
    )
    logger.info("ObjectionAim: %s", counts)
    return counts


async def _invoke_counter_argument(
    input_text: str, context: Dict[str, Any]
) -> Dict[str, Any]:
    """Invoke counter-argument analysis via plugin + LLM enrichment."""
    from argumentation_analysis.agents.core.counter_argument.counter_agent import (
        CounterArgumentPlugin,
    )

    plugin = CounterArgumentPlugin()  # type: ignore[no-untyped-call]
    parsed_json = plugin.parse_argument(input_text)
    strategy_json = plugin.suggest_strategy(input_text)
    parsed = json.loads(parsed_json)
    strategy = json.loads(strategy_json)

    # #904: Override strategy when forced via --counter-strategy parametric selector
    # CLI uses short aliases (socratic, reductio, …); internal state uses RhetoricalStrategy
    # enum values (socratic_questioning, reductio_ad_absurdum, …) for comparability.
    _COUNTER_STRATEGY_ALIASES = {
        "socratic": "socratic_questioning",
        "reductio": "reductio_ad_absurdum",
        "analogy": "analogical_counter",
        "authority": "authority_appeal",
        "statistical": "statistical_evidence",
    }
    forced_strategy = context.get("counter_strategy", "auto")
    if forced_strategy != "auto":
        enum_value = _COUNTER_STRATEGY_ALIASES.get(forced_strategy, forced_strategy)
        strategy = {"strategy": enum_value}
        logger.info(
            f"Counter-argument strategy forced: {forced_strategy} → {enum_value} (parametric selector)"
        )

    # Enrich with LLM-generated counter-arguments for fallacious/weak arguments
    llm_counters = []
    # #1597 — honest degradation flag. Set True only when the LLM enrichment
    # was *attempted* but raised (network/key/parse). Mirrors the governance
    # top-level ``degraded`` canon (BO-2 #1472): the phase still COMPLETED —
    # parsed_argument/suggested_strategy come from the deterministic plugin —
    # but the LLM enrichment was lost, and that loss must not be silent (a
    # consumer reading ``llm_counter_arguments`` cannot otherwise tell "none
    # needed" from "the LLM never ran" — the inverse of the #1019 phantom
    # key). Surfaced via the pipeline rollup
    # (unified_pipeline.run_unified_analysis → capabilities_degraded).
    llm_enrichment_failed = False
    # #2850 lot 4 — the text fallback's k of N, initialized BEFORE the branch
    # that sets it (the sibling lesson: a name bound only inside `if not
    # targets` would raise NameError on every other path). 0 = never ran.
    _ca_fallback_k = 0
    _ca_fallback_n = 0
    # #4176 — the passage behind each unit id, read by the document-reply step.
    unit_texts: Dict[str, str] = {}
    try:
        client, model_id = _get_openai_client()
        if client:
            # Collect fallacious arguments + weakest arguments for targeted CAs
            extract_output = context.get("phase_extract_output", {})
            arguments = extract_output.get("arguments", [])
            fallacy_output = context.get("phase_hierarchical_fallacy_output", {})
            fallacies = (
                fallacy_output.get("fallacies", [])
                if isinstance(fallacy_output, dict)
                else []
            )

            # #2896 (c): the counter reads the merged population through the
            # coverage layer, not the extraction alone — the extraction reads
            # the first 3,000 chars, so on the paid run every counter target
            # sat at 0.00–0.05 while the population carried located units
            # across the text. k=10 = the layer's standard unit budget (the
            # same population and budget the fallacy phase selects over, so
            # both phases see the same units); the positional arg_{i+1} key
            # the old sweep minted is replaced by the unit's own id.
            _ca_state = context.get("_state_object")
            _ca_population = merged_population_units(_ca_state, fallback_args=arguments)
            # #4081 — same seam, same budget of 10.
            _ca_selection = budgeted_selection(_ca_state, _ca_population, 10)
            if _ca_state is not None and hasattr(_ca_state, "record_analysis_coverage"):
                _ca_state.record_analysis_coverage(
                    "counter",
                    _ca_selection.k,
                    _ca_selection.n_total,
                    _ca_selection.bands_covered,
                    _ca_selection.bands_total,
                    span=_ca_selection.span,
                    largest_uncovered_stretch=_ca_selection.largest_uncovered_stretch,
                    unit_ids=[u.unit_id for u in _ca_selection.selected],
                    extra_fields=budget_priority_record(
                        _ca_state, _ca_selection.priority_taken
                    ),
                )

            # (#289) Read quality scores to prioritize weakest arguments
            quality_output = context.get("phase_quality_output", {})
            per_arg_scores = (
                quality_output.get("per_argument_scores", {})
                if isinstance(quality_output, dict)
                else {}
            )

            # Build targets: ALL fallacious arguments + the SELECTED units by
            # quality. GG #696: the previous top-3 fallacies + 5-total caps
            # held output to <=5 counter-arguments, losing to the zero-shot
            # baseline on volume; the sweep keeps every target the budgeted
            # selection carries, and _generate_counters_for_targets batches
            # the LLM calls so coverage stays reliable on dense corpora.
            # Fallacy-first priority kept (#2896): fallacious targets lead.
            # #4176 — a fallacy target is the passage of its unit, then our
            # reading with the whole justification.
            unit_texts = {u.unit_id: u.text for u in _ca_population}
            if _ca_state is not None:
                for u in anchored_units_for_named_moves(_ca_state, _ca_population):
                    unit_texts.setdefault(u.unit_id, u.text)
            stored_fallacies = getattr(_ca_state, "identified_fallacies", None)
            # The phase index is the persisted join to the fallacy producer.
            records_by_rank: Dict[int, List[Tuple[str, Dict[str, Any]]]] = {}
            if isinstance(stored_fallacies, dict):
                for key, value in stored_fallacies.items():
                    if isinstance(value, dict) and isinstance(
                        value.get("phase_index"), int
                    ):
                        records_by_rank.setdefault(value["phase_index"], []).append(
                            (str(key), value)
                        )

            targets = []
            target_ids: List[Optional[str]] = []
            # offered text -> the stored id of each finding offered with it
            fallacy_ids_by_target: Dict[str, List[Optional[str]]] = {}
            # #4279 — offered text -> the passage of the document it carries,
            # alone. The offered text wraps that passage: our reading of the
            # finding follows it, a quality band precedes it. The evaluator
            # reads the passage, never the wrapper.
            passage_by_target: Dict[str, str] = {}
            for phase_index, f in enumerate(fallacies):
                if isinstance(f, dict):
                    fallacy_type = f.get("type", f.get("fallacy_type", "unknown"))
                    found = [
                        entry
                        for entry in records_by_rank.get(phase_index, [])
                        if entry[1].get("type") == fallacy_type
                    ]
                    fallacy_id, record = found[0] if len(found) == 1 else (None, {})
                    # #2968: the fallacy payload carries the arg_N it attacks
                    # (#1633: an identifier HERE, free text in the counter
                    # payload) — the counter answers that same unit. The stored
                    # record's resolved id comes first.
                    unit_id = str(
                        record.get("target_argument_id")
                        or f.get("target_argument")
                        or ""
                    )
                    justification = _FALLACY_TRACE_SUFFIX_RE.sub(
                        "",
                        str(record.get("justification") or f.get("explanation") or ""),
                    )
                    targets.append(
                        _fallacy_reading_target(
                            unit_texts.get(unit_id, ""),
                            str(fallacy_type),
                            justification,
                        )
                    )
                    fallacy_ids_by_target.setdefault(targets[-1], []).append(fallacy_id)
                    # Empty when no unit text is known for the finding.
                    passage_by_target.setdefault(
                        targets[-1], unit_texts.get(unit_id, "")
                    )
                    target_ids.append(unit_id or None)
            fallacy_count = len(targets)

            # Sort the SELECTED units by quality score (weakest first)
            scored_args = []
            for u in _ca_selection.selected:
                # #1907: rank on the share of the reachable ceiling, not on
                # the raw sum — otherwise an argument that happened to be
                # evaluated on more dimensions always outranks a shorter one
                # regardless of merit. Unmeasured arguments sort last and say
                # so, instead of being handed a fabricated middling 5.0.
                frac = _quality_fraction(per_arg_scores.get(u.unit_id, {}))
                scored_args.append((frac, u.text, u.unit_id))
            scored_args.sort(key=lambda x: (x[0] is None, x[0]))  # weakest first

            for frac, text, unit_id in scored_args:
                if text:
                    label = (
                        "quality=non mesurée"
                        if frac is None
                        else f"quality={frac:.0%} des dimensions applicables"
                    )
                    targets.append(f"[{label}] {text}")
                    passage_by_target.setdefault(targets[-1], text)
                    # #2968: the unit's own id travels as the opaque key —
                    # the writer accepts the echoed key only if the batch
                    # offered it.
                    target_ids.append(str(unit_id) if unit_id else None)

            if not targets:
                targets = [
                    selected_text(
                        input_text,
                        _COUNTER_ARGUMENT_FALLBACK_WINDOW,
                        "counter_argument",
                        state=reading_state_from_context(context),
                    )
                ]
                target_ids = [None]
                # #2850 lot 4 — the window's k of N, read by the trace below.
                _ca_fallback_k = len(targets[0])
                _ca_fallback_n = len(input_text)

            # #3377 — the historian's situation note reaches the production
            # counter phase: same ONE producer as nl_to_logic (the wording
            # lives with the persona); empty note = byte-identical prompt.
            from argumentation_analysis.agents.core.context.historian import (
                context_note as _historian_note,
            )

            _ca_persona_state = context.get("_state_object")
            _ca_context_note = (
                _historian_note(_ca_persona_state)
                if _ca_persona_state is not None
                else ""
            )
            llm_counters = await _generate_counters_for_targets(
                client,
                model_id,
                targets,
                target_ids=target_ids,
                context_note=_ca_context_note,
                passage_count=fallacy_count,
            )
            # The counter answers the finding whose offered text its key names.
            # Two findings offered in the same words are ambiguous: no id,
            # never the first candidate.
            for counter in llm_counters:
                if not isinstance(counter, dict):
                    continue
                behind = fallacy_ids_by_target.get(
                    str(counter.get("target_text") or ""), []
                )
                if len(behind) == 1 and behind[0]:
                    counter["source_fallacy_id"] = behind[0]
                # #4279 — the passage behind the key the counter answered. An
                # echo that matched no offered key has none; so has the text
                # window offered when nothing else could be (no unit behind).
                offered = str(counter.get("target_text") or "")
                if offered in passage_by_target:
                    counter["target_passage"] = passage_by_target[offered]
    except LLMCacheMiss:
        raise
    except Exception as e:
        logger.warning(f"LLM counter-argument enrichment failed: {e}")
        llm_enrichment_failed = True

    # (#294) Auto-evaluate each LLM counter-argument
    if llm_counters:
        llm_counters = _evaluate_counter_arguments(llm_counters, input_text)

    # #4176 — before the reply question: an objection not aimed at the speaker
    # is not printed, and is not asked whether the document replies to it.
    aim_counts = await _annotate_objection_aims(context, llm_counters, unit_texts)

    # #4176 step 2 — after the scores: the best objections are asked about.
    reply_counts = await _annotate_document_replies(context, llm_counters, unit_texts)

    result = {
        "parsed_argument": parsed,
        "suggested_strategy": strategy,
        "quality_context": context.get("phase_quality_output"),
    }
    if aim_counts:
        result["objection_aims"] = aim_counts
    if reply_counts:
        result["document_replies"] = reply_counts
    if llm_counters:
        # Keep first as llm_counter_argument for backward compat
        result["llm_counter_argument"] = llm_counters[0] if llm_counters else None
        result["llm_counter_arguments"] = llm_counters
    if llm_enrichment_failed:
        result["degraded"] = True
    # Trace entry for counter-argument specialist (Track UU #724)
    _state = context.get("_state_object")
    if _state is not None and llm_counters:
        _n_ca = len(llm_counters)
        _top_strat = ""
        if _n_ca > 0 and isinstance(llm_counters[0], dict):
            _top_strat = str(llm_counters[0].get("strategy_used", ""))
        # #2850 lot 4 — when no unit could be targeted, the counter reads the
        # document through a 500-char window; the trace says so (counts only,
        # no source text — #2908).
        # #4279 — a second clause counts the objections that carry no mark
        # because their key designated no passage (counts only).
        _ca_window_note = (
            f" Lecture de repli : {_ca_fallback_k} de {_ca_fallback_n} "
            "caractères. (#2850)"
            if _ca_fallback_k and _ca_fallback_k < _ca_fallback_n
            else ""
        )
        _ca_unmarked_k = sum(
            1
            for c in llm_counters
            if isinstance(c, dict)
            and isinstance(c.get("evaluation"), dict)
            and bool(c["evaluation"].get("not_scored"))
        )
        _ca_default_note = (
            f" Objections sans note (la clé ne désigne aucun passage) : "
            f"{_ca_unmarked_k} de {_n_ca}. (#4279)"
            if _ca_unmarked_k
            else ""
        )
        _state.add_trace_entry(
            phase="counter",
            agent="CounterArgumentAgent",
            reacts_to=["extract", "quality"],
            summary=f"{_n_ca} contre-arguments générés — stratégie dominante: {_top_strat or 'mixte'}. Analyse par 5 stratégies rhétoriques.{_ca_window_note}{_ca_default_note}",
        )
    return result


def _build_counter_argument_validation(
    overall_score: float,
    logical_strength: float,
) -> Dict[str, Any]:
    """Populate a counter-argument ``validation`` dict (G6 #1180, Epic #1165).

    The unified ``ValidationResult`` (``counter_argument/definitions.py:94``)
    was defined + exported but never populated in the pipeline — the 4 boolean
    fields (``is_valid_attack``/``original_survives``/``counter_succeeds``/
    ``logical_consistency``) came, in the original student deliverable
    (``counter_agent/logic/tweety_bridge.py``), from a Dung-theory attack
    graph built per counter-argument. That formal bridge was dropped during
    the #35 unification (β audit gap G6).

    Anti-pendule / fail-loud (#1019): we do NOT fabricate a formal Dung
    verdict here. We surface the *already-computed* 5-criteria evaluation
    (the evaluator's real output) into the validation shape, with thresholds
    derived from the original student fallback
    (``tweety_bridge._fallback_validation``), which itself mapped strength
    labels → booleans. The unified evaluator produces a continuous
    ``overall_score`` ∈ [0,1] (weighted sum of 5 criteria, each ∈ [0,1]),
    a richer signal than the student's categorical strength — so we map the
    score onto the boolean fields with documented thresholds, and we label
    ``formal_representation`` honestly as a heuristic (NOT a Tweety check):

      - ``counter_succeeds``: overall_score ≥ 0.5 (the counter lands).
      - ``original_survives``: overall_score < 0.6 (the original still holds
        below a strong counter). Asymmetric vs ``counter_succeeds`` by design:
        a mid-range counter both lands and leaves the original partially
        standing (a real dynamic in argumentation).
      - ``is_valid_attack``: counter_succeeds AND logical_strength ≥ 0.4
        (a landing counter that is also internally coherent).
      - ``logical_consistency``: logical_strength ≥ 0.4 (the counter's own
        internal logic is coherent — not a cross-argument Dung check).

    Returns a plain dict (not the dataclass) so it serializes into the state
    entry without an import dependency at write time.
    """
    counter_succeeds = overall_score >= 0.5
    original_survives = overall_score < 0.6
    is_valid_attack = counter_succeeds and logical_strength >= 0.4
    logical_consistency = logical_strength >= 0.4
    return {
        "is_valid_attack": is_valid_attack,
        "original_survives": original_survives,
        "counter_succeeds": counter_succeeds,
        "logical_consistency": logical_consistency,
        "formal_representation": (
            "heuristic (5-criteria weighted score; not a Tweety/Dung "
            "formal verification)"
        ),
    }


def _unmarked_cause(ca_dict: Dict[str, Any]) -> str:
    """Why an objection carries no mark (#4279).

    The stamper's own reason first (#2968: an echo that matched no offered
    key, a target that carried no id); a record that designates no passage
    and says nothing else says that.
    """
    reason = str(ca_dict.get("target_unresolved_reason") or "").strip()
    return reason or "the key designates no passage of the document"


def _evaluate_counter_arguments(
    llm_counters: List[Dict[str, Any]], input_text: str
) -> List[Dict[str, Any]]:
    """Auto-evaluate each LLM counter-argument using CounterArgumentEvaluator (#294).

    Wraps each LLM-generated dict into proper Argument/CounterArgument dataclass
    objects, runs the 5-criteria evaluator, and attaches the evaluation_score.

    G6 (#1180): also populates a ``validation`` dict (``ValidationResult`` shape)
    from the already-computed evaluation, so the counter-argument *validity*
    verdict reaches the state and the restitution report can cite it — not
    just that counter-arguments exist. Surface-only (no fabricated formal
    signal); see ``_build_counter_argument_validation``.

    #4279 — the evaluator reads the passage the key designates
    (``target_passage``, stamped by the counter phase: the unit's text,
    without the label or the reading the offered text wraps it in), never the
    echoed key. An objection whose key designates no passage — a reading
    offered alone, an echo that matched no offered key, a record that carries
    no passage — gets no mark and no verdict, and the cause is recorded in
    ``evaluation["not_scored"]``. Nothing is scored against the document's
    opening any more (the #2850 lot 5 fallback): a text the objection was not
    written against is not its passage. ``input_text`` is kept for the
    callers and is not read.
    """
    try:
        from argumentation_analysis.agents.core.counter_argument.evaluator import (
            CounterArgumentEvaluator,
        )
        from argumentation_analysis.agents.core.counter_argument.definitions import (
            Argument,
            CounterArgument as CADataclass,
            CounterArgumentType,
            ArgumentStrength,
        )
    except ImportError:
        return llm_counters

    evaluator = CounterArgumentEvaluator()  # type: ignore[no-untyped-call]
    strength_map = {s.value: s for s in ArgumentStrength}
    strategy_to_type = {
        "reductio ad absurdum": CounterArgumentType.REDUCTIO_AD_ABSURDUM,
        "counter-example": CounterArgumentType.COUNTER_EXAMPLE,
        "distinction": CounterArgumentType.ALTERNATIVE_EXPLANATION,
        "reformulation": CounterArgumentType.ALTERNATIVE_EXPLANATION,
        "concession": CounterArgumentType.PREMISE_CHALLENGE,
    }

    for ca_dict in llm_counters:
        if not isinstance(ca_dict, dict) or not ca_dict.get("counter_argument"):
            continue
        # #4279 — no passage, no mark. The evaluator used to read the echoed
        # key (``[arg_3]``) in place of the passage: every stored mark of c29a
        # is rebuilt from the key alone, and 220 of 230 relevances were zero.
        passage = ca_dict.get("target_passage")
        if not isinstance(passage, str) or not passage.strip():
            ca_dict["evaluation"] = {"not_scored": _unmarked_cause(ca_dict)}
            ca_dict.pop("validation", None)
            continue
        try:
            original = Argument(
                content=passage,
                premises=[passage],
                conclusion=passage[:100],
                argument_type="claim",
                confidence=0.5,
            )
            strategy_used = str(ca_dict.get("strategy_used", "")).lower()
            ca_type = CounterArgumentType.DIRECT_REFUTATION
            for key, val in strategy_to_type.items():
                if key in strategy_used:
                    ca_type = val
                    break
            raw_strength = ca_dict.get("strength")
            strength = strength_map.get(str(raw_strength).lower())
            ca_obj = CADataclass(
                original_argument=original,
                counter_type=ca_type,
                counter_content=str(ca_dict["counter_argument"]),
                target_component="premise",
                strength=(
                    strength if strength is not None else ArgumentStrength.MODERATE
                ),
                confidence=0.5,
                rhetorical_strategy=strategy_used,
            )
            evaluation = evaluator.evaluate(original, ca_obj)
            # #4279 — the scores were computed against the designated passage,
            # and nothing else: there is no second basis left to disclose (the
            # #2850 lot 5 ``target_basis`` named a fallback this function no
            # longer runs).
            ca_dict["evaluation"] = {
                "overall_score": round(evaluation.overall_score, 3),
                "relevance": round(evaluation.relevance, 3),
                "logical_strength": round(evaluation.logical_strength, 3),
                "persuasiveness": round(evaluation.persuasiveness, 3),
                "originality": round(evaluation.originality, 3),
                "clarity": round(evaluation.clarity, 3),
                "recommendations": evaluation.recommendations,
            }
            if strength is None:
                # #2344: the model's strength is off the scale or missing. The
                # evaluator scored it as moderate, and its record says so.
                ca_dict["evaluation"]["strength_assumed"] = {
                    "answered": raw_strength,
                    "scored_as": ArgumentStrength.MODERATE.value,
                }
            # G6 (#1180): surface the validation verdict from the computed
            # evaluation. Anti-pendule: built from the real overall_score +
            # logical_strength, never fabricated. Fail-loud: if this branch
            # runs, evaluation succeeded; the validation dict is always set.
            ca_dict["validation"] = _build_counter_argument_validation(
                float(evaluation.overall_score),
                float(evaluation.logical_strength),
            )
        except Exception as e:
            logger.debug(f"Counter-argument evaluation skipped: {e}")
    return llm_counters


def _resolve_debate_quality(
    base_scores: Dict[str, Any],
    llm_debate: Optional[Dict[str, Any]],
) -> Tuple[Optional[float], str]:
    """Resolve an honest debate_quality value (GE-5 #1467, anti-théâtre #1019).

    Returns (value, source) where:
        - value ∈ [0.0, 5.0] or None
        - source ∈ {"llm", "heuristic", "unscored"}

    Order of preference (most to least authoritative):
        1. LLM-reported debate_quality ∈ [1, 5] (int or float).
           The LLM is asked to produce an integer 1-5 score; we accept any
           value within that range as authoritative.
        2. Plugin heuristic `persuasiveness` ∈ [0, 1] (always computed by
           DebatePlugin.analyze_argument_quality). Multiplied by 5 to map
           into the same scale. Honest about its origin.
        3. None (unscored). The downstream trace must display "—/5", never "0/5".

    Anti-théâtre rationale: returning 0 here is a lie — it implies the
    debate ran and the score is genuinely 0, when in fact no measurement
    was taken. Distinguishing "LLM scored 1/5" from "no score available"
    matters for the corpus_A "qualité 0/5" diagnostic.
    """
    if isinstance(llm_debate, dict):
        raw_q = llm_debate.get("debate_quality")
        if isinstance(raw_q, (int, float)) and 1 <= raw_q <= 5:
            return float(raw_q), "llm"
    persu = base_scores.get("persuasiveness")
    if isinstance(persu, (int, float)) and 0.0 <= float(persu) <= 1.0:
        return float(persu) * 5.0, "heuristic"
    return None, "unscored"


def _debate_retraction_lines(jtms_output: Dict[str, Any]) -> List[str]:
    """Debate-context lines for JTMS retractions (#3226).

    Only beliefs that are actually False are listed — ``valid=None`` is the
    recompute's "unknown", not a retraction (the old ``not
    v.get("valid", True)`` filter counted every unknown claim as retracted).
    Each listed belief carries WHY it fell, from the retraction chain's
    ``causes`` map: « set False by fallacy X on unit Y » or « cascaded
    through justification J » — so a cascade is never read as a judgement
    on the claim it reaches.
    """
    if not isinstance(jtms_output, dict):
        return []
    beliefs = jtms_output.get("beliefs")
    if not isinstance(beliefs, dict) or not beliefs:
        return []
    retracted = [
        name
        for name, v in beliefs.items()
        if isinstance(v, dict) and v.get("valid") is False
    ]
    if not retracted:
        return []
    causes: Dict[str, str] = {}
    for entry in jtms_output.get("retraction_chain", []) or []:
        if isinstance(entry, dict):
            _entry_causes = entry.get("causes")
            if isinstance(_entry_causes, dict):
                causes.update(_entry_causes)
    lines = ["RETRACTED BELIEFS (JTMS):"]
    for name in retracted[:5]:
        cause = causes.get(name)
        lines.append(f"  {name} ({cause})" if cause else f"  {name}")
    if len(retracted) > 5:
        lines.append(f"  … and {len(retracted) - 5} more")
    return ["\n".join(lines)]


async def _invoke_debate_analysis(
    input_text: str, context: Dict[str, Any]
) -> Dict[str, Any]:
    """Invoke debate argument analysis via plugin + LLM adversarial assessment."""
    from argumentation_analysis.agents.core.debate.debate_agent import DebatePlugin

    plugin = DebatePlugin()  # type: ignore[no-untyped-call]
    scores_json = plugin.analyze_argument_quality(input_text)
    base_scores = json.loads(scores_json)

    # GE-5 #1467 — honest degraded branch: if upstream extraction yielded no
    # arguments, there is nothing to debate. Mirror the SetAF corpus-A/C
    # honest-degraded pattern (anti-théâtre #1019, no fabricated debate).
    extract_output = context.get("phase_extract_output", {}) or {}
    raw_arguments = (
        extract_output.get("arguments", []) if isinstance(extract_output, dict) else []
    )
    if not raw_arguments:
        base_scores["debate_degraded"] = True
        base_scores["debate_degraded_reason"] = "no_arguments_upstream"
        # #4419 — the phase takes the status its callable declares: a debate
        # that was not held is SKIPPED with its cause, never COMPLETED.
        base_scores["status"] = "skipped: no_arguments_upstream"
        base_scores["reason"] = "no_arguments_upstream"
        base_scores["debate_quality"] = None
        base_scores["debate_quality_source"] = "unscored"
        _state = context.get("_state_object")
        if _state is not None:
            # #2969: reacts_to names what this run actually consumed — the
            # debate did not run, so the trace says which inputs were there.
            _consumed, _empty = _consumed_react_targets(
                [
                    ("extract", raw_arguments),
                    (
                        "hierarchical_fallacy",
                        _phase_field(
                            context.get("phase_hierarchical_fallacy_output"),
                            "fallacies",
                        ),
                    ),
                    (
                        "counter",
                        _phase_field(
                            context.get("phase_counter_output"),
                            "llm_counter_arguments",
                        ),
                    ),
                    (
                        "quality",
                        _phase_field(
                            context.get("phase_quality_output"),
                            "per_argument_scores",
                        ),
                    ),
                    (
                        "jtms",
                        _phase_field(context.get("phase_jtms_output"), "beliefs"),
                    ),
                ]
            )
            _state.add_trace_entry(
                phase="debate",
                agent="DebateAgent",
                reacts_to=_consumed,
                summary=(
                    "Débat NON TENU — aucun argument extrait en amont "
                    "(degraded=True, raison=no_arguments_upstream). "
                    "Pas de verdict fabriqué."
                    + (
                        f" Entrées vides à la lecture : {', '.join(_empty)}."
                        if _empty
                        else ""
                    )
                ),
            )
        return base_scores  # type: ignore[no-any-return]

    # Enrich with LLM-based adversarial debate assessment
    try:
        client, model_id = _get_openai_client()
        if client:
            # Build adversarial debate from upstream analysis
            extract_output = context.get("phase_extract_output", {})
            raw_arguments = extract_output.get("arguments", [])
            # (#289) Read fallacies from hierarchical fallacy phase, not extract
            fallacy_output = context.get("phase_hierarchical_fallacy_output", {})
            raw_fallacies = (
                fallacy_output.get("fallacies", [])
                if isinstance(fallacy_output, dict)
                else []
            )
            counter_output = context.get("phase_counter_output", {})
            raw_cas = (
                counter_output.get("llm_counter_arguments", [])
                if isinstance(counter_output, dict)
                else []
            )
            # (#289) Cross-KB: quality scores + JTMS beliefs inform debate
            quality_output = context.get("phase_quality_output", {})
            per_arg_scores = (
                quality_output.get("per_argument_scores", {})
                if isinstance(quality_output, dict)
                else {}
            )
            jtms_output = context.get("phase_jtms_output", {})

            def _txt(item: Any) -> str:
                return (
                    item.get("text", str(item)) if isinstance(item, dict) else str(item)
                )

            # #2850 batch 2 — shape (a) for the debate material: the
            # ARGUMENTS block reads the merged population through the
            # coverage layer (slice-A pattern) and
            # record_analysis_coverage("debate") names the selection; the
            # extraction head [:6] survives as the named stateless fallback.
            _deb_state = context.get("_state_object")
            _deb_units = merged_population_units(_deb_state)
            _deb_selection = None
            if (
                _deb_state is not None
                and _deb_units
                and hasattr(_deb_state, "record_analysis_coverage")
            ):
                # #4081 — same seam, same budget of 6.
                _deb_selection = budgeted_selection(_deb_state, _deb_units, 6)
                # #4081 — the header names the pick that was made.
                _deb_pick_label = budget_priority_pick_label(
                    _deb_state, "sélection stratifiée"
                )
                _deb_argument_lines = [
                    f"  A{i + 1}. {u.text}"
                    for i, u in enumerate(_deb_selection.selected)
                ]
                _deb_state.record_analysis_coverage(
                    "debate",
                    _deb_selection.k,
                    _deb_selection.n_total,
                    _deb_selection.bands_covered,
                    _deb_selection.bands_total,
                    span=_deb_selection.span,
                    largest_uncovered_stretch=_deb_selection.largest_uncovered_stretch,
                    unit_ids=[u.unit_id for u in _deb_selection.selected],
                    extra_fields=budget_priority_record(
                        _deb_state, _deb_selection.priority_taken
                    ),
                )
            else:
                _deb_argument_lines = [
                    f"  A{i + 1}. {_txt(a)}" for i, a in enumerate(raw_arguments[:6])
                ]

            # Build structured debate material
            debate_parts = []
            if raw_arguments:
                debate_parts.append(
                    "ARGUMENTS identified"
                    + (
                        f" ({_deb_selection.k} de {_deb_selection.n_total} "
                        f"unités de la population, {_deb_pick_label})"
                        if _deb_selection is not None
                        else ""
                    )
                    + ":\n"
                    + "\n".join(_deb_argument_lines)
                )
            if raw_fallacies:
                debate_parts.append(
                    f"FALLACIES detected ({min(5, len(raw_fallacies))} de "
                    f"{len(raw_fallacies)}):\n"
                    + "\n".join(
                        f"  F{i+1}. {_txt(f)} — {f.get('justification', '')[:80] if isinstance(f, dict) else ''}"
                        for i, f in enumerate(raw_fallacies[:5])
                    )
                )
            if raw_cas:
                debate_parts.append(
                    "COUNTER-ARGUMENTS available:\n"
                    + "\n".join(
                        f"  CA{i+1}. [{ca.get('strategy_used', '?')}] {ca.get('counter_argument', '')[:100]}"
                        for i, ca in enumerate(raw_cas[:5])
                        if isinstance(ca, dict)
                    )
                )
            # (#289) Cross-KB: quality scores tell debate which args are strong/weak
            if per_arg_scores:
                quality_lines = []
                for key, scores in list(per_arg_scores.items())[:6]:
                    if isinstance(scores, dict):
                        note = scores.get("note_finale", "?")
                        penalty = scores.get("fallacy_penalty", {})
                        suffix = (
                            " [PENALIZED by fallacy]" if penalty.get("applied") else ""
                        )
                        # #1907: the denominator is the number of dimensions
                        # that were applicable to this unit, not a fixed 10 —
                        # the score never could reach 10, so "x/10" told the
                        # debate agent every argument was weak.
                        ceiling = scores.get("note_max_applicable")
                        scale = (
                            f"/{ceiling:.0f} applicable dimension(s)"
                            if isinstance(ceiling, (int, float)) and ceiling
                            else ""
                        )
                        quality_lines.append(f"  {key}: {note}{scale}{suffix}")
                if quality_lines:
                    debate_parts.append(
                        f"QUALITY SCORES ({min(6, len(per_arg_scores))} de "
                        f"{len(per_arg_scores)} arguments scorés):\n"
                        + "\n".join(quality_lines)
                    )
            # (#289) Cross-KB: JTMS beliefs inform debate about retracted claims
            if isinstance(jtms_output, dict) and jtms_output.get("beliefs"):
                # #3226 — only actually-False beliefs, each with its cause
                # (a cascade is not a judgement on the claim it reaches).
                debate_parts.extend(_debate_retraction_lines(jtms_output))
                if not jtms_output.get("formal_consistency", True):
                    debate_parts.append(
                        "WARNING: Formal inconsistency detected in PL/FOL analysis"
                    )

            # #2850 lot 4 — the text fallback that stood here was DEAD code:
            # this phase returns at :2063 when ``raw_arguments`` is empty
            # (``no_arguments_upstream``) and appends the ARGUMENTS block
            # unconditionally at :2190 whenever it is not, so ``debate_parts``
            # is never empty on any path that reaches this line. Subtract the
            # read rather than disclose one that never happens.
            debate_material = "\n\n".join(debate_parts)

            det_params = _get_determinism_params()
            # G8 (#1184): hand the LLM the restored Walton scheme table so
            # exchanges can be scheme-grounded. The scheme classification is
            # re-checked deterministically at write-time (classify_scheme) — this
            # prompt block nudges the LLM toward scheme-shaped exchanges but the
            # authoritative scheme label comes from the deterministic matcher
            # (anti-pendule: no fabricated scheme if the LLM hallucinates one).
            try:
                from argumentation_analysis.agents.core.debate.argumentation_schemes import (
                    schemes_as_prompt_context,
                )

                scheme_kb = schemes_as_prompt_context()
            except ImportError:
                scheme_kb = ""
            scheme_directive = (
                (
                    "\n\nGROUNDED SCHEMES (Walton-Krabbe, restored engine G8):\n"
                    f"{scheme_kb}\n"
                    "Each Agent A point should resemble one of these schemes; Agent B's "
                    "rebuttal should stress its critical question. Name the scheme the "
                    "point relies on inside agent_a_point when clearly applicable — do "
                    "NOT force a scheme label where none fits (honest absence > fake label).\n"
                )
                if scheme_kb
                else ""
            )
            response = await _guarded_chat_completion(
                client,
                model=model_id,
                messages=[
                    {
                        "role": "system",
                        "content": (
                            "You are a debate moderator running an adversarial analysis. "
                            "Agent A DEFENDS the strongest arguments. "
                            "Agent B ATTACKS using detected fallacies and counter-arguments. "
                            "Produce a structured debate with new analytical insights "
                            "(perspectives the raw extraction alone doesn't reveal). "
                            "Respond with ONLY a JSON object:\n"
                            '{"strongest_argument": "which argument Agent A defends", '
                            '"weakest_argument": "which argument Agent B targets", '
                            '"winner": "Agent A|Agent B|draw", '
                            '"debate_quality": 1-5, '
                            '"key_exchanges": [{"agent_a_point": "text", "agent_b_rebuttal": "text", "judge_note": "text"}], '
                            '"new_insights": ["insight 1 not obvious from extraction alone", ...], '
                            '"reasoning": "assessment of argumentative quality"}'
                            + scheme_directive
                        ),
                    },
                    {"role": "user", "content": debate_material},
                ],
                **det_params,
            )
            raw = response.choices[0].message.content or ""
            text_content = raw.strip()
            if "```json" in text_content:
                text_content = text_content.split("```json")[1].split("```")[0]
            elif "```" in text_content:
                text_content = text_content.split("```")[1].split("```")[0]
            start = text_content.find("{")
            end = text_content.rfind("}") + 1
            if start >= 0 and end > start:
                llm_debate = json.loads(text_content[start:end])
                base_scores["llm_debate_assessment"] = llm_debate
                if not base_scores.get("winner"):
                    base_scores["winner"] = llm_debate.get("winner")
    except LLMCacheMiss:
        raise
    except Exception as e:
        logger.warning(f"LLM debate assessment failed: {e}")

    # GE-5 #1467 — resolve debate_quality HONESTLY. The previous contract
    # returned 0/5 whenever the LLM path failed (rate-limit, JSON parse, missing
    # field) — that is THEATER (no real measurement, but reported as 0/5).
    # New contract:
    #   - LLM said it  → use it (source="llm")
    #   - LLM absent/failed but plugin heuristic ran  → derive from
    #     base_scores["persuasiveness"] (∈ [0,1]) × 5 (source="heuristic")
    #   - nothing usable → None (source="unscored")
    # Stored as `debate_quality` (rounded int in [0,5] or None) +
    # `debate_quality_source` (string). Anti-théâtre: never silently 0.
    _quality_value, _quality_source = _resolve_debate_quality(
        base_scores, base_scores.get("llm_debate_assessment")
    )
    base_scores["debate_quality"] = _quality_value
    base_scores["debate_quality_source"] = _quality_source

    # Trace entry for debate analysis specialist
    _state = context.get("_state_object")
    if _state is not None and base_scores:
        _winner = base_scores.get("winner", "indéterminé")
        # GE-5 #1467 — honest rendering: None displayed as "—/5", not "0/5".
        _quality_value = base_scores.get("debate_quality")
        _quality_str = (
            f"{int(round(_quality_value))}/5"
            if isinstance(_quality_value, (int, float))
            else "—/5"
        )
        # #2850 batch 2 — the material's caps speak in the trace summary
        # (recomputed from the context, like reacts_to above): the coverage
        # record names the debated units, the headers name the rest.
        _deb_fallacies_ctx = _phase_field(
            context.get("phase_hierarchical_fallacy_output"), "fallacies"
        )
        _deb_scores_ctx = _phase_field(
            context.get("phase_quality_output"), "per_argument_scores"
        )
        _deb_cov = _state.analysis_coverage.get("debate", {})
        _deb_bits = []
        if _deb_cov:
            _deb_bits.append(
                f"{_deb_cov.get('k')} de {_deb_cov.get('N')} unités débattues "
                f"({_deb_pick_label})"
            )
        if _deb_fallacies_ctx:
            _deb_bits.append(
                f"{min(5, len(_deb_fallacies_ctx))} de {len(_deb_fallacies_ctx)} sophismes"
            )
        if _deb_scores_ctx:
            _deb_bits.append(
                f"{min(6, len(_deb_scores_ctx))} de {len(_deb_scores_ctx)} scores de qualité"
            )
        _deb_material = (
            f" Matériel du débat : {', '.join(_deb_bits)}." if _deb_bits else ""
        )
        _state.add_trace_entry(
            phase="debate",
            agent="DebateAgent",
            # #2969: reacts_to names what this run actually consumed. The
            # reads are recomputed from the context — the locals above are
            # bound only when the LLM client existed.
            reacts_to=_consumed_react_targets(
                [
                    ("extract", raw_arguments),
                    (
                        "hierarchical_fallacy",
                        _phase_field(
                            context.get("phase_hierarchical_fallacy_output"),
                            "fallacies",
                        ),
                    ),
                    (
                        "counter",
                        _phase_field(
                            context.get("phase_counter_output"),
                            "llm_counter_arguments",
                        ),
                    ),
                    (
                        "quality",
                        _phase_field(
                            context.get("phase_quality_output"),
                            "per_argument_scores",
                        ),
                    ),
                    (
                        "jtms",
                        _phase_field(context.get("phase_jtms_output"), "beliefs"),
                    ),
                ]
            )[0],
            summary=(
                f"Débat complété (source={_quality_source}) — "
                f"vainqueur: {_winner}, qualité: {_quality_str}. "
                f"Évaluation adversariale multi-agent." + _deb_material
            ),
        )
    return base_scores  # type: ignore[no-any-return]


def _record_governance_vote_population(
    state: Any, options: Sequence[str]
) -> Optional[Dict[str, Any]]:
    """#2850 R1107 — the population the VOTE was decided over.

    One key, two producers. ``analysis_coverage["governance"]`` names the
    CONFLICT selection (6 units of the merged population, stratified), while
    the verdict is decided over the QUALITY population — the keys of
    ``per_argument_scores``. Measured on the R1106 state (doc_A): the
    conflict read arg_16/27/42/50/70/85, the vote elected arg_15 — a unit
    the record never named. Any reader asking "the deliberation examined k
    of N units" would have quoted the wrong k AND the wrong units.

    The vote therefore records ITS population, under its own key
    (``governance_vote``): k of N plus the ids it voted on. The conflict
    keeps its own record — two populations, two keys, never one.

    Nothing is selected here: the options ARE the units the vote consumed
    (the quality phase's population), so the figure is measured on them
    with the same geometry as every recorded coverage (bands, span, largest
    uncovered stretch). No prompt changes, no new LLM call, no budget moved.

    #3293 (review po-2023, points 2 and 3) — two honest-absence rules:

    * **No fabricated N.** A stateless context has no visible population; the
      denominator was then ``max(len(units), len(options))`` = ``k``, i.e. a
      100 % coverage claim over a population nobody can see. The record now
      carries ``k`` and the ids and NO ``N`` — the absence this module
      practises everywhere else.
    * **k counts what the geometry measured.** An option the population does
      not carry is recorded apart (``outside_population``), never folded into
      k: k, the bands and the span then describe ONE population. (The vote's
      options come from ``per_argument_scores``, whose keys are the
      ``unit_id``s of the quality phase's selection over
      ``merged_population_units`` — a code provenance. A replayed
      ``quality_output`` may still name another state's units, so the case is
      recorded, not assumed away.)

    Returns the record (``k``/ids, and ``N`` when the population is visible),
    or ``None`` when there is no vote to describe (no options — an honest
    absence, never a zero that would read as a coverage).
    """
    if not options:
        return None
    units = merged_population_units(state)
    by_id = {u.unit_id: u for u in units}
    voted = [by_id[o] for o in options if o in by_id]
    outside = [str(o) for o in options if o not in by_id]
    if units:
        # The population is visible: k is what the geometry measured on it.
        record: Dict[str, Any] = {
            "k": len(voted),
            "unit_ids": [str(u.unit_id) for u in voted],
            "source": "quality_per_argument_scores",
        }
        if outside:
            record["outside_population"] = outside
        bands_covered, bands_total, span, stretch = coverage_figure(
            voted, state_text_length(state)
        )
        record["N"] = len(units)
        # #4081 — the vote has no selection of its own: its options ARE
        # quality's scored units, so the central-claims arm reaches the vote
        # THROUGH quality. The count is measured on the voted units (the
        # priority seats among them), never a fabricated selection. Unarmed,
        # the record keeps exactly its former keys.
        _priority = budget_priority_record(state, 0)
        if _priority is not None:
            _priority_ids = central_claim_priority_ids(state, units)
            _priority["budget_priority_seats_taken"] = sum(
                1 for u in voted if str(u.unit_id) in _priority_ids
            )
            record.update(_priority)
        if state is not None and hasattr(state, "record_analysis_coverage"):
            state.record_analysis_coverage(
                "governance_vote",
                record["k"],
                record["N"],
                bands_covered,
                bands_total,
                span=span,
                largest_uncovered_stretch=stretch,
                unit_ids=record["unit_ids"],
                extra_fields=_priority,
            )
        return record
    # No visible population: k and the ids are all that can be proven. No N —
    # a manufactured denominator would read as a 100 % coverage.
    record = {
        "k": len(options),
        "unit_ids": [str(o) for o in options],
        "source": "quality_per_argument_scores",
    }
    return record


def _derive_governance_profile(
    quality_output: Dict[str, Any],
) -> Tuple[List[str], List[List[str]], List[Any], bool, str]:
    """Derive a multi-elector preference profile from upstream quality scores (GE-4 #1462).

    HONEST derivation — no fabricated preferences. Each of the 9 argumentative
    virtues is a real evaluation criterion, hence a legitimate *elector* whose
    preference ranks the extracted arguments by its own score.

    - Options = evaluated arguments (opaque ids ``arg_1``, ``arg_2``…).
    - Electors = virtues present in ``scores_par_vertu`` across the arguments.
    - Preference of elector *v* = arguments ordered by their score on *v* (desc).

    Returns ``(options, ballots, agents, derivable, reason)``. ``derivable=False``
    triggers the honest-degraded branch (<2 options or no virtue scores): the
    material carries no orderable preferences, mirroring the SetAF branch-OR on
    corpus A/C. Unanimous preferences are NOT degraded — they are reported
    honestly as concordant (empty divergence), a genuine collective decision.
    """
    from argumentation_analysis.agents.core.governance.governance_agent import Agent

    per_arg = (
        quality_output.get("per_argument_scores", {})
        if isinstance(quality_output, dict)
        else {}
    )
    if not isinstance(per_arg, dict) or len(per_arg) < 2:
        return (
            [],
            [],
            [],
            False,
            ("fewer than 2 evaluated arguments — no collective choice possible"),
        )

    options = sorted(per_arg.keys())
    virtue_to_scores: Dict[str, List[Tuple[float, str]]] = {}
    for arg_id in options:
        result = per_arg.get(arg_id)
        if not isinstance(result, dict):
            continue
        scores = result.get("scores_par_vertu", {})
        if not isinstance(scores, dict):
            continue
        for virtue, score in scores.items():
            if isinstance(score, (int, float)):
                virtue_to_scores.setdefault(virtue, []).append((float(score), arg_id))

    if not virtue_to_scores:
        return (
            [],
            [],
            [],
            False,
            ("no per-virtue scores available — cannot derive ordered preferences"),
        )

    agents: List[Any] = []
    ballots: List[List[str]] = []
    for virtue in sorted(virtue_to_scores.keys()):
        ranked = sorted(virtue_to_scores[virtue], key=lambda t: (-t[0], t[1]))
        order = [arg_id for _, arg_id in ranked]
        if len(order) < 2:
            continue
        agents.append(
            Agent(
                name=f"elector_{virtue}",
                personality="stubborn",
                preferences=list(order),
            )
        )
        ballots.append(list(order))

    if not agents:
        return [], [], [], False, "no elector produced a full ordering"

    return (
        options,
        ballots,
        agents,
        True,
        (f"{len(agents)} electors derived from {len(virtue_to_scores)} virtues"),
    )


def _derive_player_profile(
    strategic_read: Any,
) -> Tuple[List[str], List[List[str]], List[Any], bool, str]:
    """#3386 (re-scope of 13/11) — electors built from the DOCUMENT'S players.

    The virtue electors above rank the arguments the quality phase scored.
    The players the strategist read (``strategic_read.players``, stances
    anchored per #3430) rank the framings in competition
    (``strategic_read.options``) — a different profile over a different
    option space, and the strategy engine the user named on 03/11 (« il ne
    vote qu'entre réponses »): the electors are the document's own players,
    each voting the ranking the strategist recorded for it, never a
    preference the pipeline invented.

    A player is an elector exactly when its recorded preference is a FULL
    ranking over the options (each option exactly once) — the same rule the
    strategist engine's ballot completion applies; a partial ranking cannot
    be scored and costs its own player, never the play. Players iterate in
    the strategist's own order (salience), duplicates keep the first.

    Returns ``(options, ballots, agents, derivable, reason)`` with the same
    honest-degraded contract as :func:`_derive_governance_profile`.
    """
    from argumentation_analysis.agents.core.governance.governance_agent import Agent

    read = strategic_read if isinstance(strategic_read, dict) else {}
    raw_options = read.get("options")
    options = (
        [str(o) for o in raw_options]
        if isinstance(raw_options, list) and raw_options
        else []
    )
    if len(options) < 2:
        return [], [], [], False, "fewer than 2 strategist options — no play possible"
    raw_preferences = read.get("preferences")
    preferences = raw_preferences if isinstance(raw_preferences, dict) else {}
    agents: List[Any] = []
    ballots: List[List[str]] = []
    seen: Set[str] = set()
    for player in read.get("players") or []:
        name = str(player.get("name") or "").strip() if isinstance(player, dict) else ""
        if not name or name in seen:
            continue
        # #3386 review fix 5 (14/11) — the name is claimed at FIRST SIGHT,
        # in the strategist's salience order, BEFORE the ballot check: the
        # docstring's contract (« duplicates keep the first ») holds by
        # construction — a first occurrence with a partial or absent ballot
        # costs its own player, never hands the seat to a later duplicate.
        seen.add(name)
        ranking = preferences.get(name)
        if not isinstance(ranking, list):
            continue
        ballot = [str(o) for o in ranking]
        if sorted(ballot) != sorted(options) or len(set(ballot)) != len(options):
            continue
        agents.append(
            Agent(name=name, personality="stubborn", preferences=list(ballot))
        )
        ballots.append(ballot)
    if len(agents) < 2:
        return (
            [],
            [],
            [],
            False,
            (
                f"{len(agents)} player(s) with a full ranking over the "
                f"{len(options)} options — a play needs at least 2 electors"
            ),
        )
    return (
        options,
        ballots,
        agents,
        True,
        (
            f"{len(agents)} player electors over {len(options)} framings "
            "(strategist read)"
        ),
    )


def _aggregate_governance_votes(
    agents: List[Any], options: List[str], ballots: List[List[str]]
) -> Dict[str, Any]:
    """Run the 7 governance methods (5 voting rules + 2 distributed-consensus
    protocols) + 8 social-choice functions on the derived profile
    (GE-4 #1462). The "7 voting methods" phrasing was the category error
    #1981; Byzantine and Raft are consensus protocols, not scrutins.

    Returns the per-method winners and the **divergence set** (distinct winners
    across methods) — reported verbatim, NEVER reconciled into a single number
    (cf. multi-prover FOL / I5 anti-reconcile discipline).

    #3394 — the support POPULATION is the SCRUTINS: ``n_methods_decided``
    counts the deciding scrutins (10 when all of them decide), and the two
    consensus protocols' own verdicts travel apart in
    ``consensus_protocols``. A protocol is not a scrutin (CLAUDE.md:
    « 5 voting rules + 2 distributed-consensus protocols — the latter are not
    scrutins »), and counting it as one inflated the rendered fraction
    (12 instead of 10) while listing « Raft » among the methods that carried
    a winner. The divergence set still reads every decided method.

    Deterministic by construction: ``byzantine`` and ``raft`` are stochastic by
    design (faulty-agent / leader-election models); they run under a fixed local
    seed (RNG state snapshotted and restored) so the verdict is reproducible and
    flagged ``stochastic_methods``.
    """
    import numpy as np

    from argumentation_analysis.agents.core.governance.governance_methods import (
        CONSENSUS_PROTOCOLS,
        GOVERNANCE_METHODS,
    )
    from argumentation_analysis.agents.core.governance import social_choice as sc

    stochastic_methods = ["byzantine", "raft"]
    agent_context: Dict[str, Any] = {}
    winners: Dict[str, Any] = {}

    # 7 agent-based methods (byzantine/raft under a fixed local seed).
    rng_state = np.random.get_state()
    np.random.seed(42)
    try:
        for name, fn in GOVERNANCE_METHODS.items():
            try:
                winners[name] = fn(agents, options, agent_context)  # type: ignore[no-untyped-call]  # legacy governance_methods (GE-4 #1462)
            except Exception as exc:  # noqa: BLE001 — fail-soft per method
                winners[name] = None
                logger.debug("governance method %s failed: %s", name, exc)
    finally:
        np.random.set_state(rng_state)

    # 5 social-choice methods (operate on the preference ballots directly).
    social_winners: Dict[str, Any] = {}
    try:
        social_winners["approval"] = sc.approval_voting(ballots, options)[0]
    except Exception as exc:  # noqa: BLE001
        logger.debug("approval voting skipped: %s", exc)
    try:
        stv_winners, _rounds = sc.stv(ballots, options, seats=1)
        social_winners["stv"] = stv_winners[0] if stv_winners else None
    except Exception as exc:  # noqa: BLE001
        logger.debug("stv skipped: %s", exc)
    try:
        social_winners["copeland"] = sc.copeland(ballots, options)[0]
    except Exception as exc:  # noqa: BLE001
        logger.debug("copeland skipped: %s", exc)
    try:
        social_winners["schulze"] = sc.schulze(ballots, options)[0]
    except Exception as exc:  # noqa: BLE001
        logger.debug("schulze skipped: %s", exc)
    try:
        social_winners["condorcet_winner"] = sc.condorcet_winner(ballots, options)
    except Exception as exc:  # noqa: BLE001
        logger.debug("condorcet_winner skipped: %s", exc)

    winners.update(social_winners)

    decided = {k: v for k, v in winners.items() if v is not None}
    distinct_winners = sorted({str(v) for v in decided.values()})
    # #3394 (tranche R1145) — the support POPULATION counts scrutins only:
    # the band renders « 9 des 10 scrutins », never « 9 des 12 méthodes ».
    # Byzantine and Raft are consensus protocols, not scrutins (CLAUDE.md's
    # classification, carried by ``CONSENSUS_PROTOCOLS``); counting them as
    # voting methods inflated the denominator by two and let a random-vote
    # simulation carry the winner's fraction. Their own verdicts are recorded
    # APART below (``consensus_protocols``) so the render can name them as
    # what they are — and ``distinct_winners`` keeps reading every decided
    # method: a protocol that lands elsewhere IS a divergence, and the
    # declared winner's tiers (condorcet → majority → plurality) never read
    # either protocol, unchanged.
    scrutin_decided = {k: v for k, v in decided.items() if k not in CONSENSUS_PROTOCOLS}
    consensus_protocol_verdicts = {
        k: v for k, v in decided.items() if k in CONSENSUS_PROTOCOLS
    }
    n_decided = len(scrutin_decided)
    disagreement = len(distinct_winners) > 1

    # #2300 — the rendered winner, defined ONCE at the aggregate: the strict
    # Condorcet winner if one exists, else majority, else plurality (the GE-4
    # canon vote_result already applied). Until now only vote_result carried
    # the fallback: the demo and the WS broadcast read the raw strict
    # ``condorcet_winner`` and rendered "no winner" on a genuine 1-1 pairwise
    # tie (measured: 2 electors, arg_1 vs arg_3 split 1-1, 11 other methods
    # decided). ``winner_basis`` keeps the honest trace of which tier decided.
    condorcet_w = social_winners.get("condorcet_winner")
    if condorcet_w:
        winner, winner_basis = condorcet_w, "condorcet"
    elif winners.get("majority"):
        winner, winner_basis = winners["majority"], "majority"
    elif winners.get("plurality"):
        winner, winner_basis = winners["plurality"], "plurality"
    else:
        winner, winner_basis = None, None

    return {
        "winners_per_method": winners,
        # #3394 — the DECIDING SCRUTINS. The two consensus protocols decide
        # their own verdict (``consensus_protocols`` below) and are not part
        # of this population: the band's fraction is a fraction of scrutins.
        "n_methods_decided": n_decided,
        "consensus_protocols": consensus_protocol_verdicts,
        "distinct_winners": distinct_winners,
        "inter_method_disagreement": disagreement,
        "condorcet_winner": condorcet_w,
        "winner": winner,
        "winner_basis": winner_basis,
        "stochastic_methods": stochastic_methods,
        "derivation": "formal-vote-aggregation (virtue electors)",
    }


def _resolve_phase_output(context: Dict[str, Any], *keys: str) -> Dict[str, Any]:
    """Resolve a phase output dict by trying multiple context keys in order.

    Different workflows name the same logical phase differently — e.g. the
    ``democratech`` workflow names its quality phase ``quality_baseline`` and
    its debate phase ``adversarial_debate``, while the canonical context keys
    most callables read are ``phase_quality_output`` / ``phase_debate_output``.
    Without this fallback, a workflow whose phase names don't match the
    canonical keys feeds governance an empty upstream → the verdict is
    *always* degraded (BO-2 #1472: ``democratech`` reported an empty
    governance verdict even with a live LLM key, because governance read
    ``phase_quality_output`` while the populated key was
    ``phase_quality_baseline_output``). Returns the first non-empty dict.
    """
    for key in keys:
        value = context.get(key)
        if isinstance(value, dict) and value:
            return value
    return {}


def _consumed_react_targets(
    reads: List[Tuple[str, Any]],
) -> Tuple[List[str], List[str]]:
    """(#2969) Split a consumer's declared reads into (consumed, empty).

    ``reacts_to`` must say what was READ on this run, never a static
    literal: measured on doc_A, the governance trace claimed a reaction to
    ``jtms`` while jtms ran one level later and its output had not been
    written. A producer whose payload the consumer found empty did not
    happen — the trace entry names it among the empty inputs instead of
    asserting a reaction that did not occur.
    """
    consumed = [name for name, payload in reads if payload]
    empty = [name for name, payload in reads if not payload]
    return consumed, empty


def _phase_field(output: Any, key: str) -> Any:
    """Read ``key`` from a phase-output dict, tolerating a non-dict payload."""
    return output.get(key) if isinstance(output, dict) else None


async def _invoke_governance(
    input_text: str, context: Dict[str, Any]
) -> Dict[str, Any]:
    """Invoke governance analysis via plugin + LLM-powered deliberation assessment."""
    from argumentation_analysis.agents.core.context.strategist import (
        compute_manipulability,
    )
    from argumentation_analysis.agents.core.governance.coalition_play import (
        play_sensitivity,
    )
    from argumentation_analysis.plugins.governance_plugin import GovernancePlugin

    plugin = GovernancePlugin()
    methods_json = plugin.list_governance_methods()
    available_methods = json.loads(methods_json)

    # (#289) Build positions from upstream phases (extract, debate, counter,
    # quality, fallacy, jtms). BO-2 #1472: resolve via canonical key first,
    # then the democratech phase-name variants — otherwise a workflow whose
    # phase names differ from the canonical keys (democratech: quality_baseline,
    # adversarial_debate, counter_arguments, fallacy_detection, belief_tracking)
    # feeds governance an empty upstream and the verdict is always degraded.
    extract_output = _resolve_phase_output(context, "phase_extract_output")
    debate_output = _resolve_phase_output(
        context, "phase_debate_output", "phase_adversarial_debate_output"
    )
    counter_output = _resolve_phase_output(
        context, "phase_counter_output", "phase_counter_arguments_output"
    )
    quality_output = _resolve_phase_output(
        context,
        "phase_quality_output",
        "phase_quality_baseline_output",
        "phase_quality_recheck_output",
    )
    fallacy_output = _resolve_phase_output(
        context,
        "phase_hierarchical_fallacy_output",
        "phase_fallacy_detection_output",
    )
    jtms_output = _resolve_phase_output(
        context, "phase_jtms_output", "phase_belief_tracking_output"
    )

    arguments = extract_output.get("arguments", [])
    claims = extract_output.get("claims", [])

    # Detect conflicts using plugin if we have enough upstream data
    # #2969: positions carry the unit's TEXT — ``str(dict)`` of an extract
    # record is the repr of a mapping, and the conflict detector read that
    # repr (all 15 conflicts degenerate at level 1.0 on doc_A).
    # #2850 batch 1 — shape (a): the positions read the MERGED population
    # through the coverage layer (slice-A pattern, like the jtms/atms
    # premises), so conflict detection no longer covers the document's
    # opening only; ``record_analysis_coverage("governance")`` names the
    # selection. The window head survives for stateless contexts (named
    # fallback, no state to record into). Claims are LLM-produced facts,
    # not the argument population (same rule as the jtms premises): the
    # cap stays — shape (b) — and the record then says k of N claims.
    positions = {}
    _gov_state = context.get("_state_object")
    _gov_units = merged_population_units(_gov_state)
    if _gov_units:
        # #4081 — same seam, same budget of 6.
        _gov_selection = budgeted_selection(_gov_state, _gov_units, 6)
        for i, _gov_unit in enumerate(_gov_selection.selected):
            positions[f"agent_{i+1}"] = _gov_unit.text
        if _gov_state is not None and hasattr(_gov_state, "record_analysis_coverage"):
            _gov_state.record_analysis_coverage(
                "governance",
                _gov_selection.k,
                _gov_selection.n_total,
                _gov_selection.bands_covered,
                _gov_selection.bands_total,
                span=_gov_selection.span,
                largest_uncovered_stretch=_gov_selection.largest_uncovered_stretch,
                unit_ids=[u.unit_id for u in _gov_selection.selected],
                extra_fields=budget_priority_record(
                    _gov_state, _gov_selection.priority_taken
                ),
            )
    elif arguments:
        for i, arg in enumerate(arguments[:6]):
            positions[f"agent_{i+1}"] = str(
                arg.get("text", arg) if isinstance(arg, dict) else arg
            )
    else:
        _gov_claim_head = claims[:6]
        for i, claim in enumerate(_gov_claim_head):
            positions[f"agent_{i+1}"] = str(
                claim.get("text", claim) if isinstance(claim, dict) else claim
            )
        if (
            _gov_state is not None
            and claims
            and hasattr(_gov_state, "record_analysis_coverage")
        ):
            _gov_state.record_analysis_coverage(
                "governance",
                len(_gov_claim_head),
                len(claims),
                0,
                0,
                unit_ids=[f"claim_{i + 1}" for i in range(len(_gov_claim_head))],
            )

    conflicts = []
    resolutions = []
    if positions:
        conflicts_json = plugin.detect_conflicts_fn(json.dumps(positions))
        conflicts = json.loads(conflicts_json)
        # Resolve each conflict with collaborative strategy
        for conflict in conflicts[:5]:
            resolution_json = plugin.resolve_conflict_fn(
                json.dumps(conflict), strategy="collaborative"
            )
            resolutions.append(json.loads(resolution_json))

    # (#294) Auto-run social choice vote when we have enough positions
    # GE-4 #1462 — formal vote aggregation on HONESTLY derived preferences.
    # The 9 quality virtues act as electors (real criteria, not fabricated).
    # Verdict = the formal aggregation; the LLM assessment below is a prior only.
    g_options, g_ballots, g_agents, g_derivable, g_reason = _derive_governance_profile(
        quality_output
    )
    if g_derivable:
        # #3386 + #3418 R1144 — the verdict is the DECLARED aggregate, always.
        # The negotiation is a SENSITIVITY, never the vote: TWO arbitrary
        # inputs decide a play — the seat order (stances rotate over it AND
        # the round-robin follows it, so it fixes who hears which proposal
        # last) and the stance shift — so one play's winner is a fact about
        # the assignment, not about the document (measured on the planted
        # profile: all three arguments win somewhere as the seats rotate,
        # while the declared winner stayed arg_2). play_sensitivity runs every
        # seat rotation against every stance shift; a flip is rendered only
        # when it is uniform across the whole family, and otherwise the record
        # says stance_dependent and prints nothing.
        governance_verdict = _aggregate_governance_votes(g_agents, g_options, g_ballots)
        governance_verdict["degraded"] = False
        governance_verdict["derivation_reason"] = g_reason
        g_sensitivity = play_sensitivity(
            g_agents, g_options, g_ballots, _aggregate_governance_votes
        )
        if (
            g_sensitivity["stance_dependent"]
            or g_sensitivity["outcome_changed"]
            or g_sensitivity["blocs"]
        ):
            governance_verdict["coalition"] = g_sensitivity
        # #3386 (b) + #3530 — the declared profile's manipulability, from the
        # SAME engine the strategist phase uses (#3385's
        # compute_manipulability — imported, not copied). #3524 made a witness
        # a BENEFICIAL move; the Condorcet block then keeps none on every
        # profile — structurally, a change needs a mover it harms — and it is
        # never computed without a Condorcet winner, so its kept lists can no
        # longer feed this field. #3530 (coordinator decision of 13/11, option
        # b restricted to Borda) adds the points rule: the finding is the first
        # single-player witness (the stronger claim), else the first pair, on
        # the Borda block. The record names its rule so the render can state
        # « si l'issue se réglait aux points » and the two winners apart.
        g_manip = compute_manipulability(
            {a.name: list(a.preferences) for a in g_agents}, list(g_options)
        )
        g_borda = g_manip.get("borda") or {}
        g_finding = None
        if g_borda.get("single_player"):
            first = g_borda["single_player"][0]
            g_finding = {
                "kind": "single_player",
                "players": [first["player"]],
                "report": " > ".join(str(name) for name in first.get("ballot") or []),
                "winner": first["winner"],
            }
        elif g_borda.get("coalitions"):
            first = g_borda["coalitions"][0]
            g_finding = {
                "kind": "coalition",
                "players": list(first["players"]),
                "report": " / ".join(
                    " > ".join(str(name) for name in ballot)
                    for ballot in first.get("ballots") or []
                ),
                "winner": first["winner"],
            }
        if g_finding is not None:
            g_finding["rule"] = "borda"
            g_finding["baseline"] = g_borda.get("winner")
            g_finding["condorcet_winner"] = g_manip.get("winner")
            g_finding["engine"] = g_borda.get("engine")
            # #3563 review (fix 3) — the finding's status is the BLOCK's own,
            # never the enclosing Condorcet status: a ``rule: "borda"``
            # finding on a profile with no Condorcet winner used to carry
            # ``no_condorcet_winner``, which describes a population the
            # finding was not computed on.
            g_finding["status"] = g_borda.get("status")
            governance_verdict["manipulability"] = g_finding
        # #2850 R1107 — the vote names the population it was decided over,
        # apart from the conflict's own record. The winner is a member of
        # this set; the record says so.
        governance_verdict["vote_population"] = _record_governance_vote_population(
            context.get("_state_object"), g_options
        )
    else:
        governance_verdict = {
            "degraded": True,
            "reason": g_reason,
            "derivation": "formal-vote-aggregation (virtue electors)",
        }
        logger.debug("governance formal aggregation degraded: %s", g_reason)

    # #3386 (re-scope of 13/11) — the PLAYERS' play, beside the verdict
    # whatever the quality profile's own derivability: the electors are the
    # document's players (``strategic_read.players``, stances per #3430)
    # voting their recorded ranking over the strategist's framings. The
    # coordinator's rule was measure-first: the count on the recorded cycle-6
    # states (9 runnable documents) gave ``outcome_changed`` on 0 — no
    # uniform flip anywhere — so the record is an ANNEX (the measured fact on
    # the state, never a rendered sentence; ``coalition_note`` reads only the
    # virtue play's ``coalition`` key, unchanged). A future cycle where a
    # players' coalition uniformly flips a framing re-opens the render with
    # this same record.
    p_options, p_ballots, p_agents, p_derivable, p_reason = _derive_player_profile(
        getattr(_gov_state, "strategic_read", None)
    )
    if p_derivable:
        governance_verdict["players_play"] = {
            **play_sensitivity(
                p_agents, p_options, p_ballots, _aggregate_governance_votes
            ),
            "electors": [a.name for a in p_agents],
            "derivation_reason": p_reason,
        }

    # Enrich with LLM-based governance and deliberation assessment
    llm_governance = None
    # #2850 lot 3 — fallacy-types k of N, initialized before the enrichment
    # block so the payload keys are unconditional (0 of 0 when no client /
    # no context was built — honest zeros, not absent keys).
    _gov_fallacy_types_considered = 0
    _gov_fallacy_types_total = 0
    # #2850 lot 4 — the deliberation window's k of N, initialized before the
    # enrichment block (0 = the structured parts fed the prompt, the window
    # never ran).
    _gov_window_k = 0
    _gov_window_n = 0
    try:
        client, model_id = _get_openai_client()
        if client:
            # Build context from upstream phases
            context_parts = []
            if arguments:
                context_parts.append(
                    "Arguments identified:\n" + "\n".join(f"- {a}" for a in arguments)
                )
            if debate_output.get("llm_debate_assessment"):
                da = debate_output["llm_debate_assessment"]
                context_parts.append(
                    f"Debate winner: {da.get('winner', 'unknown')}, "
                    f"quality: {da.get('debate_quality', 'N/A')}/5"
                )
            cas = counter_output.get("llm_counter_arguments", [])
            if isinstance(cas, list) and cas:
                ca_lines = []
                for ca in cas[:5]:
                    if isinstance(ca, dict):
                        ca_lines.append(
                            f"  - [{ca.get('strategy_used', '?')}] "
                            f"{ca.get('counter_argument', '')[:150]}"
                        )
                context_parts.append(
                    f"Counter-arguments ({len(ca_lines)}):\n" + "\n".join(ca_lines)
                )
            elif counter_output.get("llm_counter_argument"):
                ca = counter_output["llm_counter_argument"]
                context_parts.append(
                    f"Counter-argument ({ca.get('strategy_used', 'unknown')}): "
                    f"{ca.get('counter_argument', '')[:200]}"
                )
            if conflicts:
                context_parts.append(
                    f"Conflicts detected: {len(conflicts)} between "
                    + ", ".join(" vs ".join(c.get("agents", [])) for c in conflicts[:3])
                )
            # (#289) Cross-KB: quality scores, fallacies, JTMS inform governance
            per_arg_scores = (
                quality_output.get("per_argument_scores", {})
                if isinstance(quality_output, dict)
                else {}
            )
            if per_arg_scores:
                _fracs = [
                    f
                    for f in (_quality_fraction(s) for s in per_arg_scores.values())
                    if f is not None
                ]
                avg_frac = sum(_fracs) / len(_fracs) if _fracs else None
                penalized = sum(
                    1
                    for s in per_arg_scores.values()
                    if isinstance(s, dict)
                    and s.get("fallacy_penalty", {}).get("applied")
                )
                context_parts.append(
                    (
                        "Quality assessment: unmeasured in this analysis, "
                        if avg_frac is None
                        else f"Quality assessment: {avg_frac:.0%} of the "
                        "applicable dimensions held on average, "
                    )
                    + f"{penalized} argument(s) penalized by fallacies"
                )
            raw_fallacies = (
                fallacy_output.get("fallacies", [])
                if isinstance(fallacy_output, dict)
                else []
            )
            if raw_fallacies:
                # #2850 lot 3 — the deliberation prompt stays byte-identical
                # (the comprehension is unchanged over the same 5-element
                # head); the k of N disclosure lands on the phase payload,
                # never inside the LLM input (cassette-key stability).
                _gov_fallacy_types_total = len(raw_fallacies)
                _gov_fallacy_head = raw_fallacies[:5]
                ftypes: list[str] = [
                    str(f.get("type", f.get("fallacy_type", "unknown")))
                    for f in _gov_fallacy_head
                    if isinstance(f, dict)
                ]
                _gov_fallacy_types_considered = len(ftypes)
                context_parts.append(f"Fallacies detected: {', '.join(ftypes)}")
            if isinstance(jtms_output, dict):
                retracted = [
                    k
                    for k, v in jtms_output.get("beliefs", {}).items()
                    if isinstance(v, dict) and not v.get("valid", True)
                ]
                if retracted:
                    context_parts.append(
                        f"JTMS retracted beliefs: {', '.join(retracted[:5])}"
                    )
                if not jtms_output.get("formal_consistency", True):
                    context_parts.append("Formal inconsistency detected in PL/FOL")

            deliberation_input = (
                "\n\n".join(context_parts)
                if context_parts
                else selected_text(
                    input_text,
                    _GOVERNANCE_DELIBERATION_WINDOW,
                    "governance",
                    state=reading_state_from_context(context),
                )
            )
            # #2850 lot 4 — the fallback reads a 2,000-char head of the
            # document: the trace (gated below on conflicts OR this window)
            # names the k of N, so even a run with no material at all says
            # what it read.
            if not context_parts:
                _gov_window_k = len(deliberation_input)
                _gov_window_n = len(input_text)

            det_params = _get_determinism_params()
            response = await _guarded_chat_completion(
                client,
                model=model_id,
                messages=[
                    {
                        "role": "system",
                        "content": (
                            "You are a governance and collective decision-making analyst. "
                            "Analyze the arguments, conflicts, and positions presented. "
                            "Assess which voting/decision method would be most appropriate, "
                            "evaluate consensus potential, and recommend a governance approach. "
                            "Available methods: " + ", ".join(available_methods) + ". "
                            "Respond with ONLY a JSON object:\n"
                            '{"recommended_method": "method_name", '
                            '"consensus_potential": 0.0-1.0, '
                            '"fairness_assessment": "brief text", '
                            '"conflict_severity": "low|medium|high", '
                            '"stakeholder_analysis": [{"agent": "name", "position": "summary", "influence": 0.0-1.0}], '
                            '"recommended_resolution": "collaborative|competitive|compromise", '
                            '"governance_reasoning": "brief explanation of recommendation"}'
                        ),
                    },
                    {"role": "user", "content": deliberation_input},
                ],
                **det_params,
            )
            raw = response.choices[0].message.content or ""
            text_content = raw.strip()
            if "```json" in text_content:
                text_content = text_content.split("```json")[1].split("```")[0]
            elif "```" in text_content:
                text_content = text_content.split("```")[1].split("```")[0]
            start = text_content.find("{")
            end = text_content.rfind("}") + 1
            if start >= 0 and end > start:
                llm_governance = json.loads(text_content[start:end])
    except LLMCacheMiss:
        raise
    except Exception as e:
        logger.warning(f"LLM governance assessment failed: {e}")

    # GE-4 #1462 — reconstruct a backward-compatible, HONEST vote_result from
    # the formal aggregation (per-method winners as the 'votes' list; the
    # winner comes from the aggregate's own fallback canon — #2300 moved its
    # single definition into _aggregate_governance_votes). This supersedes the
    # former fabricated self-deprecating ballots.
    vote_result = None
    if not governance_verdict.get("degraded"):
        wpm = governance_verdict.get("winners_per_method", {})
        winner = governance_verdict.get("winner")
        votes = [v for v in wpm.values() if v is not None]
        vote_result = {
            "winner": winner,
            "votes": votes,
            "method": "formal-aggregation",
            "results": governance_verdict,
        }

    result = {
        "available_methods": available_methods,
        "positions": positions,
        "conflicts": conflicts,
        "resolutions": resolutions,
        "conflict_count": len(conflicts),
        # #2850 lot 4 — the deliberation window's k of N (0/0 when the
        # structured parts were the material).
        "deliberation_window_chars": _gov_window_k,
        "deliberation_source_length": _gov_window_n,
        "extraction_method": "llm" if llm_governance else "heuristic",
        # GE-4 #1462 — the genuine verdict: a formal vote aggregation (or an
        # honest-degraded marker). NOT LLM-scored; the LLM assessment below is
        # at most a prior (recommended method), never the verdict.
        "governance_verdict": governance_verdict,
        "governance_decided_firsthand": not governance_verdict.get("degraded", True),
        # BO-2 #1472 — emit the codebase-standard ``degraded`` canon at the
        # top level so the pipeline rollup (unified_pipeline.run_unified_analysis)
        # surfaces this phase in ``capabilities_degraded`` instead of
        # ``capabilities_used``. Without it, a 9-phase deliberation whose
        # governance verdict is empty (no derivable preferences) is reported as
        # 9/9 success — the theatre #1019 forbids (Constat n°5: degraded !=
        # used). Mirrors the existing canon in state_writers / fallacy_detection.
        "degraded": bool(governance_verdict.get("degraded", False)),
        # #2850 lot 3 — shape (b): the deliberation context names at most 5
        # fallacy types (byte-identical prompt); the payload says k of N.
        "fallacy_types_considered": _gov_fallacy_types_considered,
        "fallacy_types_total": _gov_fallacy_types_total,
    }
    if vote_result:
        result["vote_result"] = vote_result
    # Consensus threshold check (parametric selector --consensus-threshold, #899)
    consensus_threshold = context.get("consensus_threshold", 0.7)
    if positions and vote_result:
        # #2344: the plugin names the metrics it cannot compute from this vote
        # result (``unavailable``). Anything it raises is a bug in our code, so
        # it fails the phase instead of dropping the metrics at debug level.
        metrics_json = plugin.compute_consensus_metrics(json.dumps(vote_result))
        consensus_metrics = json.loads(metrics_json)
        consensus_rate = consensus_metrics["consensus_rate"]
        result["consensus_metrics"] = consensus_metrics
        result["consensus_met"] = consensus_rate >= consensus_threshold
        result["consensus_threshold_used"] = consensus_threshold
    if llm_governance:
        # GE-4 #1462: LLM assessment is a PRIOR (method recommendation /
        # qualitative framing), explicitly not the governance verdict.
        result["llm_governance_assessment"] = llm_governance
        result["recommended_method"] = llm_governance.get("recommended_method")
        result["consensus_potential"] = llm_governance.get("consensus_potential")
    # Trace entry for governance specialist
    _state = context.get("_state_object")
    # #2850 lot 4 — the window is its own reason to speak: the fallback only
    # fires on a run with no material at all, where conflicts are 0 — gating
    # the trace on conflicts alone kept that run silent about a 2,000-char
    # head reading as if it were the document.
    if _state is not None and (result.get("conflict_count", 0) > 0 or _gov_window_k):
        _n_conflicts = result.get("conflict_count", 0)
        _decided = result.get("governance_decided_firsthand", False)
        _verdict = result.get("governance_verdict", {})
        _distinct = _verdict.get("distinct_winners", [])
        _disagree = _verdict.get("inter_method_disagreement", False)
        _verdict_kind = (
            f"verdict formel ({len(_verdict.get('winners_per_method', {}))} méthodes, "
            f"divergence={'oui' if _disagree else 'non'})"
            if _decided
            else f"verdict dégradé ({_verdict.get('reason', 'n/a')})"
        )
        _fallacy_note = (
            f" Types de sophismes cités: {_gov_fallacy_types_considered} de "
            f"{_gov_fallacy_types_total}. (#2850)"
            if _gov_fallacy_types_total
            else ""
        )
        _window_note = (
            f" Lecture de repli : {_gov_window_k} de {_gov_window_n} "
            "caractères. (#2850)"
            if _gov_window_k
            else ""
        )
        _state.add_trace_entry(
            phase="governance",
            agent="GovernanceModule",
            # #2969: reacts_to names what this run actually consumed —
            # measured on doc_A, the literal claimed a reaction to jtms
            # while jtms ran one level later and had not written.
            reacts_to=_consumed_react_targets(
                [
                    ("extract", arguments or claims),
                    (
                        "debate",
                        _phase_field(debate_output, "llm_debate_assessment"),
                    ),
                    (
                        "counter",
                        _phase_field(counter_output, "llm_counter_arguments")
                        or _phase_field(counter_output, "llm_counter_argument"),
                    ),
                    ("quality", _phase_field(quality_output, "per_argument_scores")),
                    ("hierarchical_fallacy", _phase_field(fallacy_output, "fallacies")),
                    ("jtms", _phase_field(jtms_output, "beliefs")),
                ]
            )[0],
            summary=(
                f"{_n_conflicts} conflits détectés — {_verdict_kind}. "
                f"Gagnants distincts: {_distinct}.{_fallacy_note}{_window_note} "
                "(GE-4 #1462, #2969)"
            ),
        )
    return result


def _live_under(belief: Any, validity: Dict[str, Optional[bool]]) -> bool:
    """Whether a belief has one live justification under a validity snapshot.

    Shared by the counterfactual pass for its two liveness reads (#3547
    revision, #3570): BEFORE the withdrawal (the original network's own
    labels) and DURING the cascade (the copy's current labels).
    """
    return any(
        all(validity.get(p.name) is True for p in j.in_list)
        and all(validity.get(o.name) is not True for o in j.out_list)
        for j in belief.justifications
    )


#: #3570 minor — the counterfactual pass's bound. The upstream belief budget
#: is ~36 today (the jtms selection), so the cap never fires on the panel; a
#: growth of that budget would otherwise inherit the measured curve (200
#: beliefs = 28.67 s on synthetic chains). Candidates are tested in network
#: order; when the cap fires the payload SAYS it
#: (``counterfactual_premises_capped``), so the k-of-N trace line keeps its
#: meaning: N denominates the premises asked, never the whole population.
_COUNTERFACTUAL_PREMISE_CAP = 25


def _jtms_counterfactual_withdrawals(
    session: Any, belief_name_by_id: Dict[str, str]
) -> Tuple[List[Dict[str, Any]], int, bool]:
    """What would lose its only justification if a premise were withdrawn (#3547).

    Today the pipeline retracts a belief only when a fallacy targets it; no act
    says what would fall if a PREMISE went. This pass answers that question on
    a COPY of the network — the session's own labels, chain and trace never
    change.

    Solver. For each belief that held True and premises at least one support
    edge: ``set_belief_validity(premise, False)`` on the copy, then compare.
    Under Step 3 every unit belief is a FACT, and facts are exempt from the
    unsupported set — so a plain label diff would measure nothing. The
    counterfactual therefore also RELEASES, on the copy only, each belief that
    held True STANDING ON THE STRUCTURE (a live justification before the
    withdrawal) and whose every justification died IN the withdrawal
    (``set_belief_validity(name, None)`` pops the fact and lets the label
    answer to justification structure alone): the acceptance of B rested on
    the structure, and the question is precisely what that acceptance rests
    ON. #3570: liveness is photographed BEFORE the withdrawal and only what
    CHANGED is released — the fallacy path leaves beliefs whose only
    justification is already dead yet still True (they are facts), and a pass
    that asked merely "dead after the withdrawal" would credit the next
    premise it withdraws with the fallacy's own kill (arg_3, whose arg_2 died
    to the fallacy, re-attributed to arg_1's withdrawal). The release
    cascades (B falls → the C it alone supported loses its rule) until the
    copy stabilises. A belief with a second live justification keeps it
    (mutation control); a belief with no justification ever — an independent
    premise — never had one to lose and holds (#3226's honest unknowns are
    never touched: only True beliefs are eligible).

    Population (#3570). Premise candidates and recorded falls are drawn only
    from beliefs carrying a unit id (``belief_name_by_id``): ``FALLACY:*``,
    ``defeat:*`` and ``_CONTRADICTION_`` are the retraction machinery's own
    bookkeeping — a withdrawal entry naming one would render the machinery,
    not the discourse. A bookkeeping belief may still be released on the copy
    (the cascade must run through it), but it never reaches the records.

    Minors (#3570). Each entry carries ``rest_stands`` — whether any OTHER
    unit belief still holds after the withdrawal — so the render's
    « le reste tient » is a claim made only when a rest exists (a 2-belief
    A→B network has none). And the pass is capped
    (``_COUNTERFACTUAL_PREMISE_CAP``): the pass cost grows with the belief
    population (measured on synthetic chains: 200 beliefs take 28.67 s), and
    any growth of the upstream budget would inherit that curve. When the cap
    fires, ``counterfactual_premises_capped`` says so — the count then
    denominates the premises ASKED, never the whole population.

    Returns the withdrawals with at least one fall (premise name + unit id +
    text, falls in cascade order, ``rest_stands``), the number of premises
    tested, and whether the cap stopped the pass.
    """
    jtms = session.jtms

    def _text_of(name: str, unit_id: Optional[str]) -> str:
        if unit_id and name.startswith(f"{unit_id}:"):
            return name[len(unit_id) + 1 :]
        return name

    # Step 1's uid → belief-name convention, reversed to name → uid so the
    # records carry unit ids for the render's label/persona lookups.
    unit_id_by_name = {name: uid for uid, name in belief_name_by_id.items()}
    original = {name: b.valid for name, b in jtms.beliefs.items()}
    # #3570 — the BEFORE photograph: what stood on the structure before any
    # withdrawal. A belief already standing on a dead justification (the
    # fallacy regime leaves one behind every kill) has nothing the withdrawal
    # can take: "died IN the withdrawal", never "dead after it".
    live_before = {
        name: _live_under(belief, original) for name, belief in jtms.beliefs.items()
    }

    premised: Set[str] = set()  # belief names that premise a support edge
    for belief in jtms.beliefs.values():
        for justification in belief.justifications:
            for premise in justification.in_list:
                premised.add(premise.name)

    # #3570 — candidates carry a unit id: bookkeeping beliefs are never a
    # premise the reader could see withdrawn.
    candidates = [
        name
        for name, valid in original.items()
        if valid is True
        and name in premised
        and name in unit_id_by_name
        and is_discourse_belief(name)
    ]
    withdrawals: List[Dict[str, Any]] = []
    tested = 0
    for premise in candidates:
        if tested >= _COUNTERFACTUAL_PREMISE_CAP:
            break
        tested += 1
        net = jtms.copy()
        net.set_belief_validity(premise, False)
        falls: List[Dict[str, Any]] = []
        # Everything released on the copy — recorded falls AND the
        # bookkeeping beliefs the cascade must pass through (#3570).
        released: Set[str] = {premise}
        changed = True
        while changed:
            changed = False
            for name, belief in net.beliefs.items():
                if name in released:
                    continue
                if original.get(name) is not True or not belief.justifications:
                    continue
                if not live_before.get(name):
                    continue  # died before the withdrawal, not in it (#3570)
                if _live_under(belief, {n: b.valid for n, b in net.beliefs.items()}):
                    continue
                net.set_belief_validity(name, None)
                released.add(name)
                uid = unit_id_by_name.get(name)
                if uid is not None and is_discourse_belief(name):
                    falls.append(
                        {"name": name, "unit_id": uid, "text": _text_of(name, uid)}
                    )
                changed = True
        if falls:
            uid = unit_id_by_name.get(premise)
            # #3570 minor — « le reste tient » claims a rest: does any OTHER
            # unit belief still hold once this withdrawal's falls are taken?
            rest_stands = any(
                name != premise
                and name not in released
                and name in unit_id_by_name
                and is_discourse_belief(name)
                and original.get(name) is True
                for name in original
            )
            withdrawals.append(
                {
                    "premise": premise,
                    "premise_unit_id": uid,
                    "text": _text_of(premise, uid),
                    "falls": falls,
                    "rest_stands": rest_stands,
                }
            )
    return withdrawals, tested, tested < len(candidates)


async def _invoke_jtms(input_text: str, context: Dict[str, Any]) -> Dict[str, Any]:
    """Invoke JTMS belief maintenance with ExtendedBelief and agent metadata (#214).

    Builds a proper belief network from upstream phase outputs:
    - Arguments → beliefs (IN premises, supported claims)
    - Fallacies → retract undermined beliefs via OUT-list
    - Counter-arguments → create competing OUT-list entries
    - Quality scores → modulate justification strength

    Uses JTMSSession with ExtendedBelief for agent source tracking and confidence (#214).
    """
    from argumentation_analysis.services.jtms.extended_belief import JTMSSession

    session = JTMSSession(session_id="pipeline_jtms", owner_agent="unified_pipeline")

    # ── Collect upstream data ────────────────────────────────────────
    extract_output = context.get("phase_extract_output", {})
    raw_args = (
        extract_output.get("arguments", []) if isinstance(extract_output, dict) else []
    )
    raw_claims = (
        extract_output.get("claims", []) if isinstance(extract_output, dict) else []
    )

    # Quality scores for justification strength
    quality_output = context.get("phase_quality_output", {})
    per_arg_scores = (
        quality_output.get("per_argument_scores", {})
        if isinstance(quality_output, dict)
        else {}
    )

    # Fallacies
    fallacy_output = context.get("phase_hierarchical_fallacy_output", {})
    detected_fallacies = (
        fallacy_output.get("fallacies", []) if isinstance(fallacy_output, dict) else []
    )

    # Counter-arguments
    counter_output = context.get("phase_counter_output", {})
    counter_args = (
        counter_output.get("llm_counter_arguments", [])
        if isinstance(counter_output, dict)
        else []
    )

    # Formal reasoning results (#285 — cross-KB: formal feeds JTMS)
    pl_output = context.get("phase_pl_output", {})
    fol_output = context.get("phase_fol_output", {})
    formal_consistency = (
        pl_output.get("satisfiable", True) if isinstance(pl_output, dict) else True
    )

    # ── Build belief names ───────────────────────────────────────────
    def _text(item: Any) -> str:
        return (item.get("text", str(item)) if isinstance(item, dict) else str(item))[
            :80
        ]

    # #2850 slice A — argument beliefs come from the MERGED population (both
    # producers), stratified at the same budget (10) — this phase used to read
    # the extract output alone, so belief premises covered the opening only.
    # Claims stay on the extract output: they are LLM-produced facts, not the
    # argument population.
    _jtms_state = context.get("_state_object")
    _jtms_units = merged_population_units(_jtms_state)
    if _jtms_units:
        # #3903 — the formal lenses' one selection seam. Unarmed (the
        # default) it makes the call this site always made; armed, the units
        # the speaker's own sophismes target take seats first, at the same
        # budget of 10.
        # #4064 — ``pillars`` seats claims in the 40-unit AF frame only (the
        # paid trial moved no other population): under it this 10-seat
        # population keeps the unarmed selection.
        _jtms_arm = getattr(_jtms_state, "formal_priority_armed", "") or ""
        if _jtms_arm == FORMAL_PRIORITY_PILLARS:
            _jtms_arm = FORMAL_PRIORITY_OFF
        if budget_priority_armed(_jtms_state):
            # #4081 — the budgeted arm, measured by the same replay rule as
            # every other site. The pipeline refuses a run that arms both
            # switches, so this cannot shadow an armed formal arm.
            _jtms_selection = budgeted_selection(_jtms_state, _jtms_units, 10)
        else:
            _jtms_selection = formal_lens_selection(
                _jtms_state, _jtms_units, 10, _jtms_arm
            )
        _raw_arg_texts = [_text({"text": u.text}) for u in _jtms_selection.selected]
        # #2895 — the belief name carries the unit's OWN id, never the
        # selection index: a stratified pick reorders units, so arg_{i+1}
        # names another argument (10/10 on the #2850 run) and convergence
        # counts retractions on the wrong units.
        _raw_arg_ids = [u.unit_id for u in _jtms_selection.selected]
        if _jtms_state is not None and hasattr(_jtms_state, "record_analysis_coverage"):
            _jtms_state.record_analysis_coverage(
                "jtms",
                _jtms_selection.k,
                _jtms_selection.n_total,
                _jtms_selection.bands_covered,
                _jtms_selection.bands_total,
                span=_jtms_selection.span,
                largest_uncovered_stretch=_jtms_selection.largest_uncovered_stretch,
                unit_ids=[u.unit_id for u in _jtms_selection.selected],
                extra_fields=budget_priority_record(
                    _jtms_state, _jtms_selection.priority_taken
                ),
            )
    else:
        _fallback_args = raw_args[:10]
        _raw_arg_texts = [_text(a) for a in _fallback_args]
        # Stateless fallback: the extract order makes index and id coincide,
        # as before #2887 (pattern of :755's own-id-first read).
        _raw_arg_ids = [
            (
                str(a.get("unit_id") or f"arg_{i + 1}")
                if isinstance(a, dict)
                else f"arg_{i + 1}"
            )
            for i, a in enumerate(_fallback_args)
        ]
    claim_beliefs = [_text(c) for c in raw_claims[:6]]
    # #2850 batch 1 — the sub-population caps stay (shape (b): claims,
    # fallacies and counters are produced facts/detections, not the argument
    # population), but their totals are carried so the drop is no longer
    # silent: k of N on the payload and the trace summary.
    _jtms_claims_total = len(raw_claims)
    _jtms_sentences_total: Optional[int] = None

    if not _raw_arg_texts and not claim_beliefs:
        sentences = [s.strip() for s in input_text.split(".") if len(s.strip()) > 10]
        _raw_arg_texts = [s[:73] for s in sentences[:8]]
        _raw_arg_ids = [f"arg_{i + 1}" for i in range(len(_raw_arg_texts))]
        _jtms_sentences_total = len(sentences)

    # Prefix each belief name with the unit's id so compute_argument_convergence
    # can index JTMS signals by arg_id (startswith "arg_N:") — #2895: the N is
    # the SELECTED UNIT's id, the same key the quality writer scores by, never
    # the enumeration index. Without the prefix, names are raw text excerpts
    # and the arg_id substring check never matches, silently dropping the JTMS
    # convergence signal for every corpus.
    arg_beliefs = [f"{uid}:{t[:66]}" for uid, t in zip(_raw_arg_ids, _raw_arg_texts)]

    # ── Step 1: Add argument and claim beliefs (with ExtendedBelief metadata) ─
    for i, name in enumerate(arg_beliefs + claim_beliefs):
        is_arg = i < len(arg_beliefs)
        belief_type = "premise" if is_arg else "claim"
        if is_arg:
            # #2895 — the confidence is read by the unit's own id (the key
            # the quality writer emits); the positional key only ever
            # matched by accident of the pre-#2887 prefix selection.
            confidence: float = float(
                per_arg_scores.get(_raw_arg_ids[i], {}).get("note_finale", 0.5)
            )
        else:
            confidence = 0.5
        session.add_belief(
            name,
            agent_source="unified_pipeline",
            context={"belief_type": belief_type, "index": i, "text": name},
            confidence=confidence,
        )

    # ── Step 2: Justifications carry only RECORDED relations (#3226) ──
    # The synthetic network is gone: Step 2 used to put ALL argument beliefs
    # in EVERY claim's IN-list (and, claim-less, in a synthetic
    # ``overall_argument_validity`` conclusion), so one fallacy on one unit
    # cascaded the retraction to every extracted claim — a justification
    # that recorded nothing. A justification is added now only for a
    # relation the run recorded: a bipolar support pair between two units
    # ([source, target] — source REINFORCES target), or a claim's recorded
    # source unit. A claim with no recorded support stays an unjustified
    # belief (valid=None, the recompute's honest "unknown") and the result
    # says so (``claims_without_recorded_support``).
    _belief_by_uid = dict(zip(_raw_arg_ids, arg_beliefs))
    _recorded_edges = 0
    _claims_without_support: List[str] = []
    # #3226 — why each belief became False, for the retraction chain and
    # the debate context: a cascade is never read as a judgement on the
    # claim it reaches.
    _trigger_causes: Dict[str, str] = {}

    _support_pairs: List[Tuple[str, str]] = []
    _raw_supports = context.get("supports", [])
    if isinstance(_raw_supports, list):
        _support_pairs.extend(
            (str(p[0]), str(p[1]))
            for p in _raw_supports
            if isinstance(p, (list, tuple)) and len(p) == 2
        )
    _bipolar_results = getattr(_jtms_state, "bipolar_results", None) or []
    if isinstance(_bipolar_results, list):
        # Recorded supports from the bipolar pass (#3547: bipolar runs
        # BEFORE jtms — declared in the workflow — so these exist on first
        # runs too, as well as on re-runs and pre-supplied states) — same
        # [source, target] pair convention.
        for _bipolar_entry in _bipolar_results:
            if isinstance(_bipolar_entry, dict):
                _support_pairs.extend(
                    (str(p[0]), str(p[1]))
                    for p in _bipolar_entry.get("supports", []) or []
                    if isinstance(p, (list, tuple)) and len(p) == 2
                )
    # Count distinct non-self recorded relations with at least one endpoint
    # outside the selected beliefs. This does not change the ten-seat policy.
    _supports_without_seat = sum(
        1
        for source, target in set(_support_pairs)
        if source != target
        and (source not in _belief_by_uid or target not in _belief_by_uid)
    )
    for source_uid, target_uid in _support_pairs:
        source_belief = _belief_by_uid.get(source_uid)
        target_belief = _belief_by_uid.get(target_uid)
        if source_belief and target_belief and source_belief != target_belief:
            session.add_justification(
                [source_belief], [], target_belief, agent_source="unified_pipeline"
            )
            _recorded_edges += 1

    # #2850: no new window here — claim_beliefs is built from raw_claims[:6]
    # above (the registered cap), so zipping on the shorter side pairs each
    # claim with exactly its own dict, no second slice needed.
    for claim_dict, claim in zip(raw_claims, claim_beliefs):
        # #3226 — a claim's recorded source unit, when the producer stamps
        # one (``source_unit`` / ``source_units``). Extract currently stamps
        # none: that is the honest absence the result carries, not an edge
        # to invent.
        source_uids: List[str] = []
        if isinstance(claim_dict, dict):
            single = claim_dict.get("source_unit")
            if isinstance(single, str):
                source_uids.append(single)
            many = claim_dict.get("source_units")
            if isinstance(many, list):
                source_uids.extend(str(u) for u in many)
        wired = False
        for uid in source_uids:
            source_belief = _belief_by_uid.get(uid)
            if source_belief and source_belief != claim:
                session.add_justification(
                    [source_belief], [], claim, agent_source="unified_pipeline"
                )
                _recorded_edges += 1
                wired = True
        if not wired:
            _claims_without_support.append(claim)

    # ── Step 3: Accept premises (set initial validity) ───────────────
    for name in arg_beliefs:
        session.set_fact(name, is_true=True)

    # ── Step 4: Fallacies → retract undermined beliefs + propagation ─
    fallacy_beliefs = []
    _jtms_fallacy_head = detected_fallacies[:6]
    _jtms_fallacies_total = len(detected_fallacies)
    # #3917 — the ranks, in the PHASE's own list, of the head entries this
    # step turned into beliefs. ``detected_fallacies`` is the phase output's
    # list; the state keeps a dict whose order is the writer's insertion
    # order, not the phase's. Without the ranks a replay can only re-derive
    # the head from the wrong order (measured on the c25 panel, d8: 1
    # withdrawal replayed instead of 3). A rank is recorded per APPLIED
    # fallacy — a non-dict entry or an unmeasured confidence (the two
    # ``continue``s below) never reached the network, so it names no edge.
    _jtms_applied_indexes: List[int] = []
    _unresolved_fallacy_targets = 0
    _fallacy_targets_without_seat = 0
    if _jtms_units:
        _population_texts = [(u.unit_id, u.text) for u in _jtms_units]
    else:
        _population_texts = [
            (
                (
                    str(arg.get("unit_id") or f"arg_{index + 1}")
                    if isinstance(arg, dict)
                    else f"arg_{index + 1}"
                ),
                str(arg.get("text", str(arg))) if isinstance(arg, dict) else str(arg),
            )
            for index, arg in enumerate(raw_args)
        ]
        if not _population_texts and _jtms_sentences_total is not None:
            _population_texts = [
                (f"arg_{index + 1}", sentence)
                for index, sentence in enumerate(sentences)
            ]
    _population_ids = {uid for uid, _ in _population_texts} | set(_raw_arg_ids)
    _population_by_text: Dict[str, List[str]] = {}
    for _uid, _full_text in _population_texts:
        _population_by_text.setdefault(_full_text, []).append(_uid)
    # #3434 — fallacies the descent declares UNMEASURED (#3029/#3034: the
    # key is present and None, the reason travels in ``confidence_note``).
    # They are excluded from the belief set and named in the phase output:
    # inventing the number the model did not give is what #3029 removed,
    # and a belief whose confidence nobody measured would read as measured
    # in every reader downstream (ExtendedBelief coerces to float and
    # max()-merges on update). Honest absence (#1019), never a TypeError.
    _jtms_unmeasured: List[Dict[str, str]] = []
    session.jtms.enable_tracing()  # type: ignore[no-untyped-call]  # Track retraction cascades (#350)
    for i, f in enumerate(_jtms_fallacy_head):
        if not isinstance(f, dict):
            continue
        fallacy_type = f.get("type", f.get("fallacy_type", f"fallacy_{i+1}"))
        fallacy_name = f"FALLACY:{fallacy_type}"[:80]
        raw_confidence = f.get("confidence", f.get("severity", 0.7))
        if raw_confidence is None:
            _jtms_unmeasured.append(
                {
                    "fallacy_type": str(fallacy_type),
                    "confidence_note": str(f.get("confidence_note") or ""),
                }
            )
            continue
        confidence = float(raw_confidence)
        session.add_belief(
            fallacy_name,
            agent_source="fallacy_detector",
            context={
                "fallacy_type": fallacy_type,
                "explanation": f.get("explanation", ""),
            },
            confidence=confidence,
        )
        session.set_fact(fallacy_name, is_true=True)  # Fallacy is confirmed
        fallacy_beliefs.append(fallacy_name)
        # #3917 — the phase rank of a fallacy that DID enter the network.
        _jtms_applied_indexes.append(i)

        # Resolve against the whole population before asking whether it has a
        # seat. Belief labels are truncated and cannot identify full text.
        target_idx = -1
        target_id = f.get("target_argument_id")
        target = f.get("target_argument", "")
        resolved_id = None
        if isinstance(target_id, str) and target_id in _population_ids:
            resolved_id = target_id
        elif isinstance(target, str) and target in _population_ids:
            resolved_id = target
        elif isinstance(target, str) and target:
            text_matches = _population_by_text.get(target, [])
            if len(text_matches) == 1:
                resolved_id = text_matches[0]
        if resolved_id is None:
            _unresolved_fallacy_targets += 1
        else:
            matches = [
                idx for idx, uid in enumerate(_raw_arg_ids) if uid == resolved_id
            ]
            if len(matches) == 1:
                target_idx = matches[0]
            elif not matches:
                _fallacy_targets_without_seat += 1
            else:
                _unresolved_fallacy_targets += 1

        if target_idx >= 0:
            target_arg = arg_beliefs[target_idx]
            # Create a DEFEAT justification: fallacy OUT-lists the argument
            defeat_name = f"defeat:{fallacy_type}→{target_arg[:30]}"[:80]
            session.add_belief(
                defeat_name,
                agent_source="fallacy_detector",
                context={"defeat_type": "fallacy_undermining", "fallacy": fallacy_type},
                confidence=confidence,
            )
            # The defeat holds when the fallacy is IN and the argument is OUT
            session.add_justification(
                [fallacy_name],
                [target_arg],
                defeat_name,
                agent_source="fallacy_detector",
            )
            # Retract the undermined argument
            session.jtms.set_belief_validity(target_arg, False)
            _trigger_causes[target_arg] = (
                f"set False by fallacy {fallacy_type} on unit "
                f"{target_arg.split(':', 1)[0] if ':' in target_arg else target_arg}"
            )
            _recorded_edges += 1  # the defeat justification above is a real edge

    # Coverage belongs to the selected population, not the phase output alone.
    _coverage = getattr(_jtms_state, "analysis_coverage", {}).get("jtms")
    if isinstance(_coverage, dict):
        _coverage["unresolved_fallacy_targets"] = _unresolved_fallacy_targets
        _coverage["fallacy_targets_without_seat"] = _fallacy_targets_without_seat
        _coverage["supports_without_seat"] = _supports_without_seat

    # ── Step 5: Counter-arguments → competing beliefs ────────────────
    _jtms_counter_head = counter_args[:4]
    _jtms_counters_total = len(counter_args)
    for i, ca in enumerate(_jtms_counter_head):
        if not isinstance(ca, dict):
            continue
        ca_text = ca.get("counter_argument", f"counter_arg_{i+1}")[:80]
        # #2968: the counter weakens the unit its VALIDATED id names (belief
        # names carry the unit id as prefix, #2895). The free-text echo never
        # substring-resolves — measured, 4 of 4 refutations linked a wrong
        # unit because the echo was a batch number. A text fallback stays
        # only under the writer's rule: long (≥ 20) and unique.
        target_id = ca.get("target_unit_id")
        matched = None
        if isinstance(target_id, str):
            matched = next(
                (ab for ab in arg_beliefs if ab.startswith(f"{target_id}:")), None
            )
        if matched is None:
            needle = str(
                ca.get("target_text") or ca.get("target_argument") or ""
            ).strip()
            if len(needle) >= 20:
                hits = [ab for ab in arg_beliefs if needle[:60].lower() in ab.lower()]
                matched = hits[0] if len(hits) == 1 else None
        target = str(ca.get("target_text") or ca.get("target_argument", ""))[:40]
        confidence = float(ca.get("confidence", 0.6))
        session.add_belief(
            ca_text,
            agent_source="counter_argument_generator",
            context={"target": target, "index": i, "target_unit_id": target_id or ""},
            confidence=confidence,
        )
        session.set_fact(ca_text, is_true=True)

        # Counter-argument weakens its target via OUT-list
        if matched:
            rebuttal_name = f"rebuttal:{ca_text[:20]}→{matched[:20]}"[:80]
            session.add_belief(
                rebuttal_name,
                agent_source="counter_argument_generator",
                context={"counter_text": ca_text, "target": matched},
                confidence=confidence,
            )
            session.add_justification(
                [ca_text],
                [matched],
                rebuttal_name,
                agent_source="counter_argument_generator",
            )
            _recorded_edges += 1  # the rebuttal justification above is a real edge

    # ── Step 5b: Formal inconsistency → flag in belief network (#285) ─
    if not formal_consistency and arg_beliefs:
        inconsistency_name = "FORMAL_INCONSISTENCY"
        session.add_belief(
            inconsistency_name,
            agent_source="formal_logic",
            context={
                "pl_satisfiable": (
                    pl_output.get("satisfiable")
                    if isinstance(pl_output, dict)
                    else None
                ),
                "fol_satisfiable": (
                    fol_output.get("satisfiable")
                    if isinstance(fol_output, dict)
                    else None
                ),
            },
            confidence=0.9,
        )
        session.set_fact(inconsistency_name, is_true=True)

    # ── Step 6: Quality scores → annotate belief metadata ────────────
    quality_annotations = {}
    # #2895 — the score key is the unit's own id: annotate the belief that
    # carries THAT id. The previous ``arg_id.split("_")[-1] - 1`` index into
    # ``arg_beliefs`` was the same index-for-id substitution the labels had
    # — under a stratified selection it annotated another unit's belief,
    # and every id beyond the budget was silently dropped.
    _belief_name_by_id = dict(zip(_raw_arg_ids, arg_beliefs))
    for arg_id, scores in per_arg_scores.items():
        if not isinstance(scores, dict):
            continue
        annotated = _belief_name_by_id.get(arg_id)
        if annotated is not None:
            quality_annotations[annotated] = {
                "quality_score": scores.get("note_finale", 0),
                "weakest_virtue": min(
                    scores.get("scores_par_vertu", {"?": 0}),
                    key=scores.get("scores_par_vertu", {"?": 0}).get,
                ),
            }

    # ── Step 5c: Counterfactual withdrawals on a COPY (#3547) ─────────
    # The network is final (fallacies, rebuttals and facts all applied);
    # asking on a copy what a premise's withdrawal would drop leaves the
    # session's labels, chain and trace exactly as they are.
    (
        _counterfactual_withdrawals,
        _counterfactual_premises_tested,
        _counterfactual_premises_capped,
    ) = _jtms_counterfactual_withdrawals(session, _belief_name_by_id)

    # ── Build output with ExtendedBelief metadata ────────────────────
    beliefs_output = {}
    for name, ext_belief in session.extended_beliefs.items():
        # Use JTMS belief (has justifications) not ExtendedBelief wrapper
        b = session.jtms.beliefs.get(name, ext_belief._jtms_belief)
        entry = {
            "valid": b.valid,
            "justifications": [
                {
                    "in_list": [ib.name[:40] for ib in j.in_list],
                    "out_list": [ob.name[:40] for ob in j.out_list],
                }
                for j in b.justifications
            ],
            "content": name,
            # ExtendedBelief metadata (#214)
            "agent_source": ext_belief.agent_source,
            "confidence": ext_belief.confidence,
            "context": ext_belief.context,
            "creation_timestamp": ext_belief.creation_timestamp.isoformat(),
            "modification_count": len(ext_belief.modification_history),
        }
        if name in quality_annotations:
            entry["quality"] = quality_annotations[name]
        beliefs_output[name] = entry

    # ── Retraction chain with causes (#3226) ──────────────────────────
    # Each entry keeps its shape (trigger/retracted/cascaded/reason) for
    # its readers (narrative_synthesis, html_report, cross_reference_graph,
    # deep_synthesis) and gains the cause of every drop: the trigger's
    # fallacy, each cascade's justification edge.
    _retraction_chain = session.jtms.get_retraction_chain()
    for _chain_entry in _retraction_chain:
        _causes: Dict[str, str] = {}
        _trigger_name = _chain_entry.get("trigger")
        if _trigger_name in _trigger_causes:
            _causes[_trigger_name] = _trigger_causes[_trigger_name]
        for _edge in _chain_entry.get("cascade_edges", []) or []:
            _through = _edge.get("through_in", []) or []
            _causes[_edge.get("conclusion", "")] = (
                f"cascaded through justification {' + '.join(_through)}"
            )
        if _causes:
            _chain_entry["causes"] = _causes

    _jtms_result = {
        "beliefs": beliefs_output,
        "belief_count": len(session.extended_beliefs),
        "justified_count": sum(
            1 for b in session.jtms.beliefs.values() if b.justifications
        ),
        "valid_count": sum(1 for b in session.jtms.beliefs.values() if b.valid is True),
        "undermined_count": sum(
            1 for b in session.jtms.beliefs.values() if b.valid is False
        ),
        "fallacy_count": len(fallacy_beliefs),
        "counter_argument_count": len(
            [ca for ca in _jtms_counter_head if isinstance(ca, dict)]
        ),
        # #2850 batch 1 — shape (b): the caps stay, the drops are said.
        # k of N travels on the payload (programmatic readers) AND the
        # trace summary below (read by deep-synthesis's trace sections and
        # the text_sequence restitution) — never only in a comment.
        "claims_in_network": len(claim_beliefs),
        "claims_total": _jtms_claims_total,
        # #3226 — the honest absence: claims the run recorded no source for.
        # Their beliefs are unjustified (valid=None), never cascaded False.
        "claims_without_recorded_support": _claims_without_support,
        "fallacies_considered": len(_jtms_fallacy_head),
        "fallacies_total": _jtms_fallacies_total,
        # #3917 — the ranks in the phase's list of the fallacies that entered
        # the network. The replay reads these instead of walking the state's
        # dict order; absent (a state recorded before this key) means the
        # head is not citable, and the instrument says so.
        "applied_fallacy_indexes": _jtms_applied_indexes,
        "counter_arguments_considered": len(_jtms_counter_head),
        "counter_arguments_total": _jtms_counters_total,
        # #3226 — re-based on recorded edges (support pairs, claim source
        # units, defeats, rebuttals): the synthetic claims network this key
        # used to measure no longer exists.
        "has_real_dependencies": bool(_recorded_edges),
        "formal_consistency": formal_consistency,
        "session_version": session.version,
        "consistency_checks": session.consistency_checks,
        "retraction_chain": _retraction_chain,
        # #3547 — the counterfactual: premises whose withdrawal (on a copy)
        # would drop other beliefs' only justification. Empty list = no
        # premise carries that weight (honest absence); ``premises_tested``
        # says how many were asked so the empty case reads as asked-and-none.
        "counterfactual_withdrawals": _counterfactual_withdrawals,
        "counterfactual_premises_tested": _counterfactual_premises_tested,
    }
    if _counterfactual_premises_capped:
        # #3570 — the pass's cap fired: said here so ``premises_tested``
        # keeps meaning "asked", never silently truncated (#1622 idiom).
        _jtms_result["counterfactual_premises_capped"] = True
    if _jtms_sentences_total is not None:
        # The sentence fallback fired: its cap is disclosed too (honest
        # absence otherwise — the branch did not run).
        _jtms_result["arguments_from_sentences"] = len(_raw_arg_texts)
        _jtms_result["sentences_total"] = _jtms_sentences_total
    if _jtms_unmeasured:
        # #3434 — the fallacies the loop EXCLUDED because the descent
        # declared their confidence unmeasured (None, #3029/#3034): named
        # with their note, so ``fallacies_considered`` minus ``fallacy_count``
        # is explained, not silent. Absent key = none were excluded.
        _jtms_result["unmeasured_confidence_fallacies"] = _jtms_unmeasured
    # Trace entry for JTMS specialist
    _state = context.get("_state_object")
    _n_beliefs_raw = _jtms_result.get("belief_count", 0)
    if _state is not None and isinstance(_n_beliefs_raw, int) and _n_beliefs_raw > 0:
        _n_beliefs = _n_beliefs_raw
        _n_retracted = (
            _jtms_result.get("undermined_count", 0)
            if isinstance(_jtms_result.get("undermined_count"), int)
            else 0
        )
        # #2850 batch 1 — the trace line NAMES what each cap dropped (k de
        # N), so the render surfaces that read analysis_trace (deep-synthesis
        # sections, text_sequence restitution) can say it too.
        _disclosures = [
            f"{_jtms_result['fallacies_considered']} de {_jtms_result['fallacies_total']} sophismes",
            f"{_jtms_result['counter_arguments_considered']} de {_jtms_result['counter_arguments_total']} contre-arguments",
            f"{_jtms_result['claims_in_network']} de {_jtms_result['claims_total']} claims",
        ]
        if claim_beliefs:
            # #3226 — the absence is part of the measurement: claims with no
            # recorded relation stay unjustified, the render says so.
            _disclosures.append(
                f"{len(_claims_without_support)} de "
                f"{_jtms_result['claims_in_network']} claims sans support enregistré"
            )
        if _counterfactual_withdrawals:
            # #3547 — the counterfactual's k-of-N rides the trace too, so the
            # surfaces reading analysis_trace can say it (#2850's convention).
            # #3570 — when the cap stopped the pass, N denominates the
            # premises ASKED; the cap is said, never silent (#1622 idiom).
            _disclosures.append(
                f"{len(_counterfactual_withdrawals)} de "
                f"{_counterfactual_premises_tested} prémisses portent un retrait "
                f"contrefactuel"
                + (" (plafond atteint)" if _counterfactual_premises_capped else "")
            )
        if "arguments_from_sentences" in _jtms_result:
            _disclosures.append(
                f"{_jtms_result['arguments_from_sentences']} de {_jtms_result['sentences_total']} phrases"
            )
        _state.add_trace_entry(
            phase="jtms",
            agent="JTMSAgent",
            reacts_to=["hierarchical_fallacy"],
            summary=(
                f"{_n_beliefs} croyances ajoutées — {_n_retracted} rétractées par sophismes. "
                f"Réseau de dépendances JTMS propagé — {', '.join(_disclosures)} soumis au réseau."
            ),
        )
    return _jtms_result


async def _invoke_atms(input_text: str, context: Dict[str, Any]) -> Dict[str, Any]:
    """Invoke ATMS assumption-based reasoning (#292).

    Builds an ATMS from upstream outputs: arguments and claims become assumption
    nodes, fallacies create contradiction-environments, formal-logic results
    constrain consistency. Returns minimal assumption environments per node.
    """
    from argumentation_analysis.services.jtms.atms_core import ATMS

    atms = ATMS()

    # ── Collect upstream data ────────────────────────────────────────
    extract_output = context.get("phase_extract_output", {})
    raw_args = (
        extract_output.get("arguments", []) if isinstance(extract_output, dict) else []
    )
    raw_claims = (
        extract_output.get("claims", []) if isinstance(extract_output, dict) else []
    )

    fallacy_output = context.get("phase_hierarchical_fallacy_output", {})
    detected_fallacies = (
        fallacy_output.get("fallacies", []) if isinstance(fallacy_output, dict) else []
    )

    quality_output = context.get("phase_quality_output", {})
    per_arg_scores = (
        quality_output.get("per_argument_scores", {})
        if isinstance(quality_output, dict)
        else {}
    )

    # ── Helper ───────────────────────────────────────────────────────
    def _text(item: Any) -> str:
        return (item.get("text", str(item)) if isinstance(item, dict) else str(item))[
            :60
        ]

    # ── Step 1: Arguments → assumptions ──────────────────────────────
    # #2896 (c): the assumptions come from the merged population through
    # the coverage layer (k=8, the phase's unchanged budget), not the
    # extraction's opening window — same defect as the counter phase: the
    # window only ever made the document's first units into assumptions.
    # The ids travel with the names so hypothesis quality lookup keys by
    # the unit's own id (the extract-era positional arg_{i+1} key named
    # another unit under a stratified pick — the #2895 family).
    _atms_state = context.get("_state_object")
    # #4081 — same seam, same budget of 8.
    _atms_selection = budgeted_selection(
        _atms_state,
        merged_population_units(_atms_state, fallback_args=raw_args[:8]),
        8,
    )
    arg_names: list[str] = []
    arg_ids: list[str] = []
    for u in _atms_selection.selected:
        # 80 chars, like the JTMS sibling's unit-text truncation (R1053):
        # the legacy ATMS 60 was the raw-args era; selected units follow
        # the sibling convention.
        name = u.text[:80]
        atms.add_assumption(name)
        arg_names.append(name)
        arg_ids.append(u.unit_id)

    # #4370 — the step says which of the arguments it took its own fallacy
    # search flagged. The second set is formed without them, and it is the
    # only set that can hold when a flagged argument is among the taken ones:
    # the page reads this record to say why that set holds or is absent,
    # instead of re-deriving the rule from the state's records (the first
    # six detections, in the step's own order).
    _atms_extra = (
        budget_priority_record(_atms_state, _atms_selection.priority_taken) or {}
    )
    _atms_extra["flagged_unit_ids"] = [
        arg_ids[position]
        for position in _assumptions_flagged_by_fallacies(
            arg_names, detected_fallacies, arg_ids
        )
    ]
    if _atms_state is not None and hasattr(_atms_state, "record_analysis_coverage"):
        _atms_state.record_analysis_coverage(
            "atms",
            _atms_selection.k,
            _atms_selection.n_total,
            _atms_selection.bands_covered,
            _atms_selection.bands_total,
            span=_atms_selection.span,
            largest_uncovered_stretch=_atms_selection.largest_uncovered_stretch,
            unit_ids=[u.unit_id for u in _atms_selection.selected],
            extra_fields=_atms_extra,
        )

    _atms_sentences_total: Optional[int] = None
    _atms_sentences_considered = 0
    if not arg_names:
        sentences = [s.strip() for s in input_text.split(".") if len(s.strip()) > 10]
        _atms_sentences_total = len(sentences)
        for s in sentences[:6]:
            atms.add_assumption(s[:60])
            arg_names.append(s[:60])
            _atms_sentences_considered += 1

    # ── Step 2: Claims → derived nodes with justifications ───────────
    # #2850 lot 3 — shape (b), the batch-1 rule: the cap stays (claims are
    # produced facts, not the argument population), the drop is said — k
    # of N on the payload and the atms trace summary below.
    _atms_claims_total = len(raw_claims)
    _atms_claims_head = raw_claims[:4]
    claim_names = []
    for i, c in enumerate(_atms_claims_head):
        name = _text(c)
        atms.add_node(name)
        claim_names.append(name)
        # Derive claim from supporting arguments
        supporting = arg_names[: min(i + 2, len(arg_names))]
        if supporting:
            atms.add_justification(supporting, [], name)

    # ── Step 3: Fallacies → contradictions ───────────────────────────
    # Durable contradiction registry (#2968): ``(CONTRA name, environment)``
    # pairs the ⊥-justifications are about to invalidate. See the comment
    # at the justification call — the ATMS strips nogood environments from
    # ⊥'s own label, so this list is the only place they survive.
    nogoods: List[Tuple[str, FrozenSet[str]]] = []
    # #2850 lot 3 — same shape (b) rule: k of N detections became CONTRA
    # nodes; the rest is said on the payload and the trace, not hidden.
    _atms_fallacies_total = len(detected_fallacies)
    _atms_fallacies_considered = 0
    for i, f in enumerate(detected_fallacies[:4]):
        if not isinstance(f, dict):
            continue
        _atms_fallacies_considered += 1
        fallacy_type = f.get("type", f.get("fallacy_type", f"fallacy_{i+1}"))
        contra_name = f"CONTRA:{fallacy_type}"[:60]
        atms.add_node(contra_name)
        # #2968: the contradiction sits on the unit the fallacy's OWN id
        # names (``target_argument``, an arg_N identifier here — #1633) —
        # never the i-th assumption by position (measured: 4 of 4
        # hypotheses invalidated on the wrong unit).
        fallacy_target = str(f.get("target_argument", "") or "")
        try:
            target_idx = arg_ids.index(fallacy_target) if fallacy_target else -1
        except ValueError:
            target_idx = -1
        target_arg = arg_names[target_idx] if 0 <= target_idx < len(arg_names) else None
        if target_arg:
            atms.add_justification([target_arg], [], contra_name)
            # Mark as contradiction — the assumption leads to inconsistency
            # #2968: the label contract (#2094) makes the contradiction node
            # self-clearing \u2014 ``add_justification`` invalidates the nogood
            # environment and strips it from every label INCLUDING ``\u22a5``'s,
            # so a ``has_contradictions`` reading ``\u22a5`` always answered
            # False (measured: 4 CONTRA recorded, 0 reported). The consumer
            # keeps its own durable registry, as that contract says it must:
            # the environments the CONTRA just derived are exactly the ones
            # about to become nogood.
            nogoods.extend(
                (contra_name, env) for env in atms.get_environments(contra_name)
            )
            atms.add_justification([contra_name], [], "\u22a5")  # ⊥

    # ── Step 4: Build result ─────────────────────────────────────────
    environments: Dict[str, Dict[str, Any]] = {}
    for name in arg_names + claim_names:
        if name in atms.nodes:
            envs = atms.get_environments(name)
            environments[name] = {
                "is_assumption": atms.nodes[name].is_assumption,
                "environments": [sorted(e) for e in envs],
                "env_count": len(envs),
            }

    assumptions = atms.get_assumptions()
    consistent_envs: list[Dict[str, Any]] = []
    for node_name, node_data in environments.items():
        if not node_data["is_assumption"]:
            for env in node_data["environments"]:
                if atms.is_consistent(frozenset(env)):
                    consistent_envs.append({"belief": node_name, "environment": env})

    # ── Step 5: Multi-context hypothesis testing (#349) ──────────────
    # #2850 lot 3 — _generate_hypotheses reads the first 6 detections as
    # h_fallacy_excluded's exclusion targets; that second head over the
    # same population is said too (k of N, payload + trace).
    _atms_hypo_targets_total = len(detected_fallacies)
    _atms_hypo_targets_considered = min(6, _atms_hypo_targets_total)
    hypotheses = _generate_hypotheses(
        arg_names,
        claim_names,
        detected_fallacies,
        per_arg_scores,
        arg_ids=arg_ids,
    )

    atms_contexts = []
    for hyp in hypotheses:
        hyp_assumptions = frozenset(hyp["assumptions"])
        # #2968: an assumption set holding any recorded nogood is
        # inconsistent — ``atms.is_consistent`` alone reads the
        # self-cleared ⊥ label and answers True for everything.
        is_consistent = atms.is_consistent(hyp_assumptions) and not any(
            env.issubset(hyp_assumptions) for _, env in nogoods
        )

        derivable_beliefs = []
        for name, node in atms.nodes.items():
            if node.is_assumption or name == "⊥":
                continue
            for env in node.label:
                if env.issubset(hyp_assumptions):
                    derivable_beliefs.append(name)
                    break

        # #2968: contradiction membership reads the durable registry — the
        # ATMS strips a nogood from every label INCLUDING the CONTRA that
        # derived it, so reading the CONTRA labels reported zero
        # contradictions for inconsistent hypotheses (measured: 4 CONTRA
        # recorded, every context ``coherent: true``).
        contradicting_beliefs = sorted(
            {name for name, env in nogoods if env.issubset(hyp_assumptions)}
        )

        atms_contexts.append(
            {
                "hypothesis_id": hyp["id"],
                "label": hyp["label"],
                "assumptions": sorted(hyp_assumptions),
                "coherent": is_consistent,
                "derivable_beliefs": sorted(set(derivable_beliefs)),
                "contradicting_beliefs": sorted(set(contradicting_beliefs)),
                "derivation_count": len(derivable_beliefs),
                "contradiction_count": len(contradicting_beliefs),
            }
        )

    _atms_result = {
        "assumption_count": len(assumptions),
        "assumptions": assumptions,
        "node_count": len(atms.nodes) - 1,  # exclude ⊥
        "environments": environments,
        "consistent_derivations": consistent_envs,
        # #2968: the durable registry decides — the contradiction node's own
        # label is empty by contract (#2094) the moment a nogood lands, so
        # reading it reported "no contradiction" while CONTRA beliefs had
        # just been recorded.
        "has_contradictions": len(nogoods) > 0,
        "contradiction_environments": [
            {"belief": name, "environment": sorted(env)} for name, env in nogoods
        ],
        "atms_contexts": atms_contexts,
        # #2850 lot 3 — shape (b): the caps stay, the drops are said. k of
        # N travels on the payload (programmatic readers) AND the trace
        # summary below (deep-synthesis's Section 5 and text_sequence read
        # analysis_trace) — never only in a comment.
        "claims_considered": len(claim_names),
        "claims_total": _atms_claims_total,
        "fallacies_considered": _atms_fallacies_considered,
        "fallacies_total": _atms_fallacies_total,
        "hypothesis_fallacy_targets_considered": _atms_hypo_targets_considered,
        "hypothesis_fallacy_targets_total": _atms_hypo_targets_total,
    }
    if _atms_sentences_total is not None:
        # The sentence fallback fired: its cap is disclosed too (honest
        # absence otherwise — the branch did not run).
        _atms_result["assumptions_from_sentences"] = _atms_sentences_considered
        _atms_result["sentences_total"] = _atms_sentences_total
    # Trace entry for the ATMS specialist (#2850 lot 3 — the atms phase
    # wrote no trace entry at all; the render surfaces that read
    # analysis_trace never saw an atms line).
    if _atms_state is not None and arg_names:
        _disclosures = [
            f"{len(claim_names)} de {_atms_claims_total} claims",
            f"{_atms_fallacies_considered} de {_atms_fallacies_total} sophismes",
            (
                f"{_atms_hypo_targets_considered} de {_atms_hypo_targets_total} "
                "cibles d'exclusion"
            ),
        ]
        if "assumptions_from_sentences" in _atms_result:
            _disclosures.append(
                f"{_atms_sentences_considered} de {_atms_sentences_total} phrases"
            )
        _atms_state.add_trace_entry(
            phase="atms",
            agent="ATMSModule",
            reacts_to=_consumed_react_targets(
                [
                    ("extract", raw_args or raw_claims),
                    ("hierarchical_fallacy", detected_fallacies),
                    ("quality", per_arg_scores),
                ]
            )[0],
            summary=(
                f"ATMS propagé — {len(atms_contexts)} contextes d'hypothèses. "
                f"Environnements d'hypothèses calculés — {', '.join(_disclosures)} "
                "soumis au réseau."
            ),
        )
    return _atms_result


def _assumptions_flagged_by_fallacies(
    arg_names: List[str],
    fallacies: List[Any],
    arg_ids: Optional[List[str]] = None,
) -> List[int]:
    """#4370 — the positions, in ``arg_names``, of the assumptions that the
    fallacy search flagged.

    A fallacy's target is the id of the unit it attacks (an identifier in
    ``target_argument``, #1633, or ``target_argument_id`` in a state record),
    and every assumption carries its unit's id in ``arg_ids``. The target was
    compared with the assumption's NAME — words against an id — so the set
    formed without the flagged arguments never was (measured on 311 recorded
    states: 1080 sets, none of this one). The target is read through the one
    owner of the key convention and matched by identity. A target that is no
    assumption's id flags nothing: the function does not guess (#1019).
    Without ``arg_ids``, the name is the only identity the caller gave (the
    stateless convention, as in the third hypothesis).

    The first six detections are read, as before. One rule serves the second
    hypothesis and the step's own record (``flagged_unit_ids``, read by the
    page): neither re-derives what the other decided.
    """
    fallacy_targets: Set[str] = set()
    for f in fallacies[:6]:
        if isinstance(f, dict):
            target = _read_fallacy_target(f)
            if target:
                fallacy_targets.add(str(target))
    flagged: List[int] = []
    for position, name in enumerate(arg_names):
        if not arg_ids:
            identity: Optional[str] = str(name)
        elif position < len(arg_ids):
            identity = arg_ids[position]
        else:
            # An assumption the caller gave no id for (a shorter ``arg_ids``).
            identity = None
        if identity is not None and identity in fallacy_targets:
            flagged.append(position)
    return flagged


def _generate_hypotheses(
    arg_names: List[str],
    claim_names: List[str],
    fallacies: List[Any],
    per_arg_scores: Dict[str, Any],
    arg_ids: Optional[List[str]] = None,
) -> List[Dict[str, Any]]:
    """Generate 3-4 testable hypotheses from analysis data for ATMS multi-context.

    Each hypothesis is a named set of assumptions representing a possible
    world. Hypotheses vary in which arguments they accept as true, producing
    contexts where some beliefs are coherent and others are not.

    ``arg_ids`` (#2896, optional, keyword at the production call site)
    carries each assumption's unit id alongside its name: quality scores
    are keyed by the unit's own id, so hypothesis 3 reads them through
    ``arg_ids`` — the positional ``arg_{idx+1}`` key the extract-era
    signature implied named another unit under a stratified pick (the
    #2895 family).
    """
    hypotheses = []

    # Hypothesis 1: Accept all arguments (full trust context)
    hypotheses.append(
        {
            "id": "h_full_trust",
            "label": "All arguments accepted",
            "assumptions": list(arg_names),
        }
    )

    # Hypothesis 2: Exclude arguments implicated in fallacies
    # #4370 — the rule is ``_assumptions_flagged_by_fallacies``: the step
    # reads it too, and records on the state which of the arguments it took
    # are left out here.
    flagged = set(_assumptions_flagged_by_fallacies(arg_names, fallacies, arg_ids))
    # An assumption the caller gave no id for (a shorter ``arg_ids``) keeps
    # no identity there, so no target names it and it stays in the set.
    clean_args = [
        name for position, name in enumerate(arg_names) if position not in flagged
    ]
    if clean_args and set(clean_args) != set(arg_names):
        hypotheses.append(
            {
                "id": "h_fallacy_excluded",
                "label": "Arguments implicated in fallacies excluded",
                "assumptions": list(clean_args),
            }
        )
    elif len(arg_names) >= 2:
        hypotheses.append(
            {
                "id": "h_partial_accept",
                "label": "Partial acceptance (last argument excluded)",
                "assumptions": list(arg_names[:-1]),
            }
        )

    # Hypothesis 3: Only high-quality arguments (if quality data available)
    if per_arg_scores:
        high_quality = []
        # Own-id-first (#2896, the :755 pattern): the score key is the
        # unit's id; the free-text name stays as the last fallback for
        # score tables emitted before any id convention existed.
        for idx, arg_name in enumerate(arg_names):
            canonical = (
                arg_ids[idx] if arg_ids and idx < len(arg_ids) else f"arg_{idx + 1}"
            )
            scores = per_arg_scores.get(canonical)
            if not isinstance(scores, dict):
                scores = per_arg_scores.get(arg_name)
            if isinstance(scores, dict):
                if (
                    float(str(scores.get("overall", scores.get("note_finale", 0))))
                    >= 3.0
                ):
                    high_quality.append(arg_name)
        if high_quality and set(high_quality) != set(arg_names):
            hypotheses.append(
                {
                    "id": "h_high_quality",
                    "label": "Only high-quality arguments",
                    "assumptions": list(high_quality),
                }
            )

    # Hypothesis 4: Minimal set -- first argument only (skeptical context)
    if len(arg_names) >= 2:
        hypotheses.append(
            {
                "id": "h_skeptical",
                "label": "Skeptical: single argument only",
                "assumptions": [arg_names[0]],
            }
        )

    # Ensure at least 3 hypotheses
    if len(hypotheses) < 3 and len(arg_names) >= 3:
        mid = len(arg_names) // 2
        hypotheses.append(
            {
                "id": "h_first_half",
                "label": "First half of arguments",
                "assumptions": list(arg_names[:mid]),
            }
        )

    return hypotheses[:4]


def _summarize_neural_finish_reasons(
    events: list[dict[str, Any]],
) -> dict[str, Any]:
    """Count service attempts and returned choice reasons separately, by phase."""
    phases: dict[str, Any] = {}
    for event in events:
        phase = event["phase"]
        bucket = phases.setdefault(
            phase, {"attempts": 0, "statuses": {}, "reasons": {}, "models": {}}
        )
        bucket["attempts"] += 1
        status = event["status"]
        bucket["statuses"][status] = bucket["statuses"].get(status, 0) + 1
        for reason in event.get("finish_reasons", []):
            key = reason if reason is not None else "unknown"
            bucket["reasons"][key] = bucket["reasons"].get(key, 0) + 1
        for key in {
            model if model is not None else "unknown"
            for model in event.get("served_models", [])
        }:
            bucket["models"][key] = bucket["models"].get(key, 0) + 1
    return phases


#: #1087 — the funnel's call count is not known in advance, so its limit is fixed.
_NEURAL_FUNNEL_LIMIT_S = 300.0
#: #4040 — a one-shot makes one call per chunk of the text, at most
#: ``K_CALL_CONCURRENCY`` at a time, so its limit follows the number of rounds.
#: Measured on the self-hosted engine with the taxonomy in the prompt: 58 to 69 s
#: per round on three documents, and a 30-chunk one had 29 replies after 600 s
#: (8 rounds) — under a fixed 300 s it was never read.
_NEURAL_ONE_SHOT_ROUND_S = 100.0


def _neural_reading_limit_s(text_length: int, regime: str) -> float:
    """How long the self-hosted tier may read one document."""
    if regime == "funnel":
        return scaled(_NEURAL_FUNNEL_LIMIT_S)
    chunks = len(chunked_reading_offsets(text_length, WHOLE_TEXT_CALL_CAPACITY))
    rounds = math.ceil(chunks / K_CALL_CONCURRENCY)
    return scaled(max(_NEURAL_FUNNEL_LIMIT_S, rounds * _NEURAL_ONE_SHOT_ROUND_S))


async def _invoke_camembert_fallacy(
    input_text: str, context: Dict[str, Any]
) -> Dict[str, Any]:
    """Invoke self-hosted LLM fallacy detector via SK function calling (#297).

    Replaces the dead CamemBERT Tier 2.5 with a self-hosted LLM endpoint
    using the same FallacyWorkflowPlugin infrastructure (function calling
    for structured output). Falls back to symbolic-only if endpoint unavailable.
    """
    endpoint = os.environ.get("SELF_HOSTED_LLM_ENDPOINT", "")
    api_key = os.environ.get("SELF_HOSTED_LLM_API_KEY", "not-needed")
    model_id = os.environ.get("SELF_HOSTED_LLM_MODEL", "")

    if not endpoint or not model_id:
        # Fail-loud (#1019): report unavailability explicitly so the empty
        # result is NOT misread as "analysis ran and found 0 fallacies".
        return {
            "detected_fallacies": {},
            "arguments": {},
            "tiers_used": ["none"],
            "status": "unavailable",
            # Same degraded signal as the runtime-failure branch below (#1275):
            # both "not configured" and "failed at runtime" are honest zeros.
            "degraded": True,
            "degradation_reason": ("Self-hosted LLM endpoint/model not configured"),
            "explanation": "Self-hosted LLM endpoint not configured",
            "configured_model": model_id or None,
            "total_fallacies": 0,
        }

    plugin = None
    try:
        from argumentation_analysis.core.utils.network_utils import (
            build_async_openai_client,
        )
        from semantic_kernel.kernel import Kernel
        from argumentation_analysis.plugins.fallacy_workflow_plugin import (
            FallacyWorkflowPlugin,
        )
        from argumentation_analysis.services.llm_cache import (
            AccountedOpenAIChatCompletion,
        )

        async_client = build_async_openai_client(api_key=api_key, base_url=endpoint)
        from argumentation_analysis.core.llm_service import _wrap_with_llm_cache

        # #2849 — a raw SK service would bypass the one accounting point; the
        # wrapper is an inert passthrough in off mode that still counts usage.
        # #4239 — the service counts one MODEL REQUEST (the kernel call can
        # hold several, and only the last one reaches the caller).
        llm_service = _wrap_with_llm_cache(
            AccountedOpenAIChatCompletion(
                ai_model_id=model_id,
                async_client=async_client,
            )
        )
        master_kernel = Kernel()
        master_kernel.add_service(llm_service)

        # #2141 temps 2: the funnel is selected, not assumed. "funnel" is a
        # deliberate opt-in: it turns one call into a wide-net plus up to
        # MAX_BRANCHES descents.
        # #4040 — the regime now chooses the PATH and both paths receive the
        # taxonomy. Default "one_shot" used to be obtained by withholding it:
        # the wide-net then ran on an empty navigator for nothing, and the
        # one-shot asked for "the exact name as it appears in the taxonomy
        # below" above an empty list.
        from argumentation_analysis.utils.taxonomy_loader import (
            get_taxonomy_path,
            get_taxonomy_regime,
        )

        _regime = get_taxonomy_regime()

        plugin = FallacyWorkflowPlugin(
            master_kernel=master_kernel,
            llm_service=llm_service,
            taxonomy_file_path=str(get_taxonomy_path()),
            # #2850 lot 7 — document-path construction: the plugin's windows
            # (wide-net head, descent prompts, one-shot) record into the
            # #1737 table so the acts can say them.
            reading_state=reading_state_from_context(context),
        )

        # RA-4 #1049 item 3: inject strategic directives into LLM prompt
        _strat_text_cam, _strat_ids_cam = _get_strategic_directives(context)
        _effective_text_cam = (
            f"{_strat_text_cam}\n\n{input_text}" if _strat_text_cam else input_text
        )

        # Bounded reading (#1087): the descent is unbounded and explodes on dense
        # corpora; a one-shot's limit follows its known number of calls (#4040).
        _limit_s = _neural_reading_limit_s(len(_effective_text_cam), _regime)
        try:
            result_json = await asyncio.wait_for(
                plugin.run_guided_analysis(
                    argument_text=_effective_text_cam,
                    use_one_shot=_regime != "funnel",
                ),
                timeout=_limit_s,
            )
            result = json.loads(result_json)
        except asyncio.TimeoutError:
            logger.warning(
                "Self-hosted fallacy reading (%s) timed out (>%.0fs) on %d chars "
                "— no neural reading of this document (#1087)",
                _regime,
                _limit_s,
                len(_effective_text_cam),
            )
            result = {
                "fallacies": [],
                "exploration_method": "widenet_timeout_camembert",
                "wide_net_timed_out": True,
            }

        # Map hierarchical result to adapter format
        fallacies = result.get("fallacies", [])
        detected = {}
        for f in fallacies:
            if isinstance(f, dict):
                ftype = f.get("fallacy_type", f.get("fallacy_name", "unknown"))
                detected[ftype] = {
                    "source": "self_hosted_llm",
                    # #3029 — raw passthrough: the plugin already emits None
                    # for an unmeasured confidence; a 0.5 here would fabricate
                    # the number back before the writer's rule could fire.
                    "confidence": f.get("confidence"),
                    "description": f.get("explanation", ""),
                    "taxonomy_pk": f.get("taxonomy_pk", ""),
                }

        # #2130 (R1070 measure): a plugin that FAILS without raising returns
        # {"error": ..., "fallacies": []} — on the measured paid run (401 on
        # every call) the invoker dropped that error and published only the
        # taxonomy bypass marker as the degradation reason, so the run log
        # said 401 while the state said taxonomy. The error is the real
        # reason the phase produced nothing; it outranks the bypass marker
        # and is carried verbatim into the phase output.
        plugin_error = result.get("error")

        _ret = {
            "detected_fallacies": detected,
            "arguments": {},
            "tiers_used": ["self_hosted_llm"],
            "configured_model": model_id,
            "explanation": f"Self-hosted LLM ({model_id}): {len(detected)} fallacy(ies) detected",
            "total_fallacies": len(detected),
            "extraction_method": result.get("exploration_method", "self_hosted"),
        }
        # #2141: carry the regime the run was actually produced under, so a
        # consumer can tell a one-shot from a funnel run without re-deriving
        # the call path. The plugin's bypass marker says a funnel was asked
        # for and its navigator held nothing (a taxonomy file that did not
        # load); a one-shot that was selected carries none (#4040).
        _ret["analysis_regime"] = result.get("analysis_regime", _regime)
        if result.get("fallback_reason"):
            _ret["degraded"] = True
            _ret["degradation_reason"] = (
                f"wide-net funnel bypassed ({result['fallback_reason']}, "
                f"taxonomy_state={result.get('taxonomy_state', 'unknown')})"
            )
            _ret["taxonomy_state"] = result.get("taxonomy_state", "unknown")
        if plugin_error:
            # #2130: overrides the bypass marker above — the analysis did not
            # merely degrade its funnel, it produced nothing (measured: the
            # one-shot failed with 401 while the marker also rode along).
            _ret["degraded"] = True
            _ret["degradation_reason"] = (
                f"self-hosted LLM fallacy analysis failed: {plugin_error}"
            )
            _ret["error"] = plugin_error
        events = getattr(plugin, "finish_reason_events", [])
        if isinstance(events, list):
            events = [{**event, "configured_model": model_id} for event in events]
            _ret["finish_reason_events"] = events
            _ret["finish_reason_counts"] = _summarize_neural_finish_reasons(events)
            served = sorted(
                {
                    model
                    for event in events
                    for model in event.get("served_models", [])
                    if model
                }
            )
            if any(model != model_id for model in served):
                _ret["explanation"] += f"; served by {', '.join(served)}"
        if _strat_ids_cam:
            _ret["strategic_objective_ids"] = _strat_ids_cam
        return _ret

    except Exception as e:
        logger.warning(
            "Self-hosted LLM fallacy detection failed (model=%s, endpoint=%s): %s",
            model_id,
            endpoint,
            e,
        )
        recorded = getattr(plugin, "finish_reason_events", None)
        recorded = (
            [{**event, "configured_model": model_id} for event in recorded]
            if isinstance(recorded, list)
            else []
        )
        return {
            "detected_fallacies": {},
            "arguments": {},
            "tiers_used": ["none"],
            # Anti-théâtre #1019 (#1275): a runtime failure — e.g. the configured
            # SELF_HOSTED_LLM_MODEL does not exist on the endpoint (404) — must
            # NOT read downstream as "ran and found 0 fallacies". Surface a
            # degraded status + reason, consistent with the not-configured
            # branch above, so the empty result is honestly attributed instead
            # of silently passing as a clean zero.
            "status": "unavailable",
            "degraded": True,
            "degradation_reason": (
                f"self-hosted LLM call failed (model={model_id!r}, "
                f"endpoint={endpoint!r}): {e}"
            ),
            "explanation": f"Self-hosted LLM unavailable: {e}",
            "configured_model": model_id,
            "total_fallacies": 0,
            "error": str(e),
            "finish_reason_events": recorded,
            "finish_reason_counts": _summarize_neural_finish_reasons(recorded),
        }


_LOCAL_LLM_UNIT_BUDGET = 12
_LOCAL_LLM_WINDOW_CHARS = 12000


def _local_llm_timeout_s() -> float:
    """``SELF_HOSTED_LLM_TIMEOUT`` decides the per-request budget (#3124).

    ``DEFAULT_LOCAL_LLM_TIMEOUT_S`` applies where nothing is declared. A
    declared value that is not a positive number is a configuration error:
    logged, and the default applies — the phase never crashes on its config.
    """
    raw = os.environ.get("SELF_HOSTED_LLM_TIMEOUT", "")
    if not raw:
        return DEFAULT_LOCAL_LLM_TIMEOUT_S
    try:
        value = float(raw)
    except ValueError:
        value = 0.0
    if value <= 0:
        logger.warning(
            "SELF_HOSTED_LLM_TIMEOUT=%r is not a positive number — using %.1f s",
            raw,
            DEFAULT_LOCAL_LLM_TIMEOUT_S,
        )
        return DEFAULT_LOCAL_LLM_TIMEOUT_S
    return value


def _local_llm_input(
    input_text: str, context: Dict[str, Any]
) -> Tuple[str, Dict[str, Any]]:
    """Decide WHAT the local tier is asked to analyse, and record it (#3124).

    With an extracted population the phase sends the #2850 selection of units
    — what the docstring always promised ("optionally include upstream
    extract results") and what every other budgeted phase sends. Without one
    it sends a bounded head window of the document and records the
    truncation: never the whole document under one fixed budget (measured on
    doc_A: 56 430 chars, 60.2 s wall, empty error).
    """
    from argumentation_analysis.orchestration.selection import (
        merged_population_units,
        select_for_budget,
        state_text_length,
    )

    state = context.get("_state_object")
    extract_output = context.get("phase_extract_output", {})
    fallback_args = (
        extract_output.get("arguments", []) if isinstance(extract_output, dict) else []
    )
    units = merged_population_units(state, fallback_args=fallback_args)
    if units:
        selection = select_for_budget(
            units, _LOCAL_LLM_UNIT_BUDGET, text_length=state_text_length(state)
        )
        lines = [
            "Arguments extracted from the document (a bounded selection):",
            *(f"- [{u.unit_id}] {u.text}" for u in selection.selected),
            "",
            "Analyse these arguments for rhetorical strategy, fallacies and "
            "logical structure.",
        ]
        facts: Dict[str, Any] = {
            "input_mode": "selected_units",
            "input_units": selection.k,
            "input_units_total": selection.n_total,
        }
        return "\n".join(lines), facts
    window = input_text[:_LOCAL_LLM_WINDOW_CHARS]
    facts = {
        "input_mode": "document_window",
        "input_truncated": len(input_text) > _LOCAL_LLM_WINDOW_CHARS,
        "input_chars_total": len(input_text),
    }
    return window, facts


def _read_local_answer(
    response: Any,
) -> Tuple[Optional[str], Any, Optional[str]]:
    """(served_model, content, finish_reason) from an OpenAI-shaped envelope.

    The shared hub serves an alias with another model by design (#3124): the
    response's own ``model`` field names the model that answered, next to the
    alias that was requested. ``content`` can be ``None`` on a reasoning
    model that spent its budget reasoning — ``finish_reason`` carries that
    fact. A shape this reader cannot parse is returned as JSON text: kept,
    never silently dropped.
    """
    if not isinstance(response, dict):
        return None, str(response), None
    served = response.get("model")
    served_model = str(served) if served else None
    finish_reason = None
    choices = response.get("choices")
    if isinstance(choices, list) and choices and isinstance(choices[0], dict):
        finish_reason = choices[0].get("finish_reason")
        message = choices[0].get("message")
        if isinstance(message, dict) and isinstance(message.get("content"), str):
            return served_model, message["content"], finish_reason
    return (
        served_model,
        json.dumps(response, ensure_ascii=False, sort_keys=True),
        finish_reason,
    )


async def _invoke_local_llm(input_text: str, context: Dict[str, Any]) -> Dict[str, Any]:
    """Invoke local LLM service for text analysis (#834).

    Enriched with state writing: persists results to state.local_llm_results
    and adds a trace entry. Falls back gracefully when the configured
    endpoint is unreachable (status=skipped: endpoint_unavailable), and
    says "skipped: not_configured" when no SELF_HOSTED_LLM_ENDPOINT is set
    (#3113) — two different facts, never one blur.
    """
    from argumentation_analysis.services.local_llm_service import (
        LocalLLMService,
        describe_exception,
    )

    # #3113 — the service is built from the configuration the self-hosted
    # tier already declares: the SELF_HOSTED_LLM_* triple
    # ``_invoke_camembert_fallacy`` reads. A dedicated LOCAL_LLM_* name would
    # give a second name to one endpoint. "Not configured" is a fact
    # distinct from "configured, unreachable" — the skip says which one it
    # is, instead of every seat reporting the unreachable localhost default.
    endpoint = os.environ.get("SELF_HOSTED_LLM_ENDPOINT", "")
    api_key = os.environ.get("SELF_HOSTED_LLM_API_KEY", "not-needed")
    model_id = os.environ.get("SELF_HOSTED_LLM_MODEL", "") or None

    if not endpoint:
        logger.info("Self-hosted LLM endpoint not configured — skipping")
        result: Dict[str, Any] = {
            "status": "skipped: not_configured",
            "model": model_id,
        }
        _state = context.get("_state_object")
        if _state is not None and hasattr(_state, "local_llm_results"):
            _state.local_llm_results.append(result)
        return result

    timeout_s = _local_llm_timeout_s()
    service = LocalLLMService(
        endpoint=endpoint, model=model_id, api_key=api_key, timeout=timeout_s
    )

    # Check availability first
    try:
        available = await service.is_available()
    except Exception:
        available = False
    if not available:
        logger.info("Local LLM endpoint unavailable — skipping")
        result = {
            "status": "skipped: endpoint_unavailable",
            "model": getattr(service, "model", "unknown"),
        }
        _state = context.get("_state_object")
        if _state is not None and hasattr(_state, "local_llm_results"):
            _state.local_llm_results.append(result)
        return result

    # #3124 — the phase decides what it sends (extracted units, or a bounded
    # window when no population exists) and records which, instead of the
    # whole document under one fixed budget.
    user_content, input_facts = _local_llm_input(input_text, context)
    system_prompt = (
        "You are an argument analysis assistant. "
        "Analyze the text for arguments, fallacies, and logical structure."
    )

    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_content},
    ]

    try:
        response = await service.chat_completion(messages)
    except Exception as exc:
        logger.warning("Local LLM call failed: %s", describe_exception(exc, timeout_s))
        response = {"error": describe_exception(exc, timeout_s)}

    if isinstance(response, dict) and "error" in response:
        result = {
            "status": "error",
            "error": str(response["error"]),
            "model": getattr(service, "model", None),
            "timeout_s": timeout_s,
            "input_length": len(user_content),
            **input_facts,
        }
    else:
        served_model, content, finish_reason = _read_local_answer(response)
        result = {
            "status": "completed",
            "response": content,
            "model": getattr(service, "model", None),
            "served_model": served_model,
            "finish_reason": finish_reason,
            "timeout_s": timeout_s,
            "input_length": len(user_content),
            **input_facts,
        }

    # Write to shared state
    _state = context.get("_state_object")
    if _state is not None:
        if hasattr(_state, "local_llm_results"):
            _state.local_llm_results.append(result)
        _state.add_trace_entry(
            phase="local_llm",
            agent="LocalLLM",
            reacts_to=["extract"],
            summary=(
                f"Local LLM: error ({result['error']})"
                if result["status"] == "error"
                else (
                    f"Local LLM: completed ({result['input_length']} chars, "
                    f"{result['input_mode']})"
                )
            ),
        )

    logger.info(
        f"Local LLM: {result['status']} ({result.get('input_length', 0)} chars)"
    )
    return result


def _semantic_query_from_state(state: Any) -> Tuple[str, str]:
    """The run's question: what the first reading says the document is about.

    #3387 decision 1 — retrieval is queried by the **central thesis and the
    mechanism** (#3415's slots), never by the arguments the run already
    extracted: searching back what the pipeline just produced is the
    self-referential loop R1300 measured. A reading that recorded no thesis
    leaves no question, and the phase says so instead of embedding the empty
    string. #4037 — an editorial move (a bracketed note of the document) is
    never the thesis: the question reads the SPEAKER's moves.

    Returns ``(query, reason)``; ``reason`` is ``""`` when a query exists.
    """
    from argumentation_analysis.agents.core.reading import speaker_moves

    if state is None:
        return "", "no state object in context — the first reading is unreachable"
    moves = speaker_moves(state)
    if not moves:
        return "", "the first reading recorded no defining move — no question to ask"
    wanted = ("thesis", "mechanism")
    parts: List[str] = []
    for move in moves:
        if str(move.get("kind") or "") not in wanted:
            continue
        quote = str(move.get("quote") or "").strip()
        reading = str(move.get("reading") or "").strip()
        part = " — ".join(p for p in (quote, reading) if p)
        if part:
            parts.append(part)
    if not parts:
        kinds = sorted({str(m.get("kind") or "other") for m in moves})
        return (
            "",
            (
                "the reading named no thesis or mechanism move "
                f"(kinds recorded: {', '.join(kinds)})"
            ),
        )
    return "\n".join(parts), ""


#: The CONTEXT key that carries the analysed document's opaque id from the
#: batch runner to the phase (#3548 R1205). Never ``source_metadata``: the
#: 407 recorded ``state_full_*.json`` carry no ``source_name`` there, and Act I
#: renders every key of that block — an id there would enter the prompt.
_ANALYSED_DOCUMENT_ID_CONTEXT_KEY = "analysed_document_id"

#: The batch runner names an extract ``<base>_ext<N>``; the corpus KB keys the
#: SOURCE by its base opaque id. Both forms must exclude, or the panel's
#: multi-extract documents answer their own query.
_ANALYSED_EXTRACT_SUFFIX = re.compile(r"_ext\d+$")


def _analysed_document_ids(context: Any) -> "set[str]":
    """Every id under which the analysed document appears in the corpus (#3548).

    The id comes from the CONTEXT the batch runner hands the pipeline — the
    one production path that actually carries it (measured on the recorded
    states: ``source_metadata`` never does). The extract suffix reduces to the
    source's base id, which is how the KB keys it. Ids only — a name is never
    returned, and an absent id is the caller's named skip, not a fallback.
    """
    ids: "set[str]" = set()
    if not isinstance(context, dict):
        return ids
    raw = str(context.get(_ANALYSED_DOCUMENT_ID_CONTEXT_KEY) or "").strip()
    if raw:
        ids.add(raw)
        ids.add(_ANALYSED_EXTRACT_SUFFIX.sub("", raw))
    return ids


# The UNFILTERED corpus KB, held for the process (#3548 wiring). The phase's
# context is copied per document — WorkflowExecutor builds a fresh dict on
# every run (workflow_dsl.py:457, ``ctx = dict(context or {})``) — so a
# context-level holder would rebuild the KB (and re-embed the whole corpus)
# for every document of a cycle. Keyed by the route and the definitions
# file; the per-document exclusion is applied AT QUERY TIME, so the same
# vectors serve every document. Shape A of the design note: volatile, never
# persisted, dropped with the process.
_CORPUS_KB_HOLDER: Dict[Tuple[str, str, str, str], List[Any]] = {}
#: A failed KB build is remembered for the process, keyed like the KB (#3548
#: item 35, R1206): a transport failure during the build (claudish answers 404
#: on /v1/embeddings) is NOT retried for every document of the cycle — the
#: status names it (``skipped: corpus_failed (cached)``). The value is the
#: exception's ``Type: message`` so the cached skip stays self-describing.
_CORPUS_KB_FAILED: Dict[Tuple[str, str, str, str], str] = {}
# Hold this only in worker threads: concurrent first readers must not each
# embed the corpus, and waiting for another build must not block asyncio.
_CORPUS_KB_BUILD_LOCK = threading.Lock()


def _load_corpus_definitions(
    config_file: Path, passphrase: str
) -> List[Dict[str, Any]]:
    """The decrypted corpus, each definition carrying its opaque ``id``.

    In memory only. The one shape both ends of a corpus match consume:
    ``build_corpus_kb`` (once per process, to embed the chunks) and
    ``read_corpus_passages`` (when the precision stage reads a candidate's
    passage, #3900). A definition without a name gets no id and stays out.
    """
    from argumentation_analysis.core.io_manager import load_extract_definitions
    from argumentation_analysis.core.utils.crypto_utils import (
        derive_encryption_key,
    )

    derived = derive_encryption_key(passphrase)
    definitions = load_extract_definitions(
        config_file,
        derived.decode("utf-8") if isinstance(derived, bytes) else derived,
    )
    entries: List[Dict[str, Any]] = []
    for definition in definitions or []:
        if not isinstance(definition, dict):
            continue
        try:
            from argumentation_analysis.evaluation.opaque_id import opaque_id

            doc_id = opaque_id(str(definition.get("source_name") or ""))
        except Exception:  # noqa: BLE001 — unnamed definition: no id, no KB
            continue
        entry = dict(definition)
        entry["id"] = doc_id
        entries.append(entry)
    return entries


def _corpus_candidate(match: Dict[str, Any]) -> Any:
    """A ranked chunk as the precision stage's ``Candidate`` — no passage yet.

    The reader's own record: an opaque id and the measured span and score,
    never text. The passage is attached by :func:`_verify_corpus_matches`,
    read in memory for its call alone.
    """
    from argumentation_analysis.services.corpus_match_verifier import Candidate

    return Candidate(
        doc=str(match.get("doc") or ""),
        start=int(match.get("start", 0)),
        end=int(match.get("end", 0)),
        score=float(match.get("score") or 0.0),
    )


async def _verify_corpus_matches(
    thesis: str,
    matches: List[Dict[str, Any]],
    config_file: Path,
    passphrase: str,
    thesis_reason: str = "",
) -> List[Dict[str, Any]]:
    """The precision stage (#3900, form (b) of item 128b): the THESIS is checked.

    The candidates are the reader's — ranked chunks, offsets only. What the
    stage compares them to is the first reading's thesis, never the
    strategist's objective: the query keeps its own form (``interests``
    first if present), the verifier receives the thesis alone. In a fresh
    spectacular panel workflow indexing precedes the strategist, so the query
    normally falls back to the thesis. An empty thesis makes
    every candidate ``no_thesis`` — nothing is read and nothing is called,
    because an objective is not checkable as a thesis.

    The route is the persona seam (``_build_persona_callable``): the same
    client, the same runaway guard and the same cassette recording as every
    other model call of a phase. With no route nothing is checked AND
    nothing is decrypted: every candidate is ``no_route``, carrying the
    route's reason. With a route, the verifier is asked ``VERIFIER_DRAWS``
    times per candidate and ``verified`` needs unanimity.

    The passages are read for this call alone. The corpus is decrypted a
    second time in memory (0.19 s for the key and the file on the worker's
    seat, measured 07/12), sliced at the recorded offsets and dropped here —
    the KB keeps vectors, never text, so this is the only place a passage
    exists. A candidate whose passage could not be read is ``unread``.
    """
    from argumentation_analysis.services import corpus_match_verifier as cmv
    from argumentation_analysis.services import semantic_retrieval as sr

    if not matches:
        return []
    if not thesis.strip():
        reason = thesis_reason or (
            "the first reading named no thesis — an objective is not a thesis"
        )
        return [
            cmv.to_record(_corpus_candidate(match), cmv.NO_THESIS, reason)
            for match in matches
        ]
    verifier, route_reason = _build_persona_callable("corpus_match_verifier")
    if verifier is None:
        return [
            cmv.to_record(
                _corpus_candidate(match), cmv.NO_ROUTE, " ".join(route_reason.split())
            )
            for match in matches
        ]
    passages: Dict[Tuple[str, int, int], str] = {}
    unread_reason = "the passage is not in the corpus read for the check"
    try:
        entries = await asyncio.to_thread(
            _load_corpus_definitions, config_file, passphrase
        )
        passages = sr.read_corpus_passages(entries, matches)
    except Exception as exc:  # noqa: BLE001 — a named absence, never a silent verdict
        logger.warning(
            "corpus match verifier: the passages could not be read (%s)",
            type(exc).__name__,
        )
        unread_reason = (
            f"the corpus could not be read for the check: {type(exc).__name__}"
        )
    candidates: List[Any] = []
    for match in matches:
        candidate = _corpus_candidate(match)
        candidates.append(
            replace(
                candidate,
                passage=passages.get(
                    (candidate.doc, candidate.start, candidate.end), ""
                ),
            )
        )
    verification = await cmv.verify_corpus_matches(
        thesis,
        candidates,
        verifier,
        unread_reason=unread_reason,
        thesis_reason=thesis_reason,
    )
    logger.info(
        "corpus match verifier: %d candidate(s), %d call(s), by verdict: %s",
        len(matches),
        verification.calls,
        verification.by_verdict,
    )
    return verification.records


async def _corpus_second_reader(
    state: Any, context: Dict[str, Any], route: Any
) -> Dict[str, Any]:
    """The corpus as a second reader: the same claim, elsewhere (#3548 wiring).

    Loads the encrypted definitions IN MEMORY (never persisted) and builds the
    KB ONCE PER PROCESS into the module-level ``_CORPUS_KB_HOLDER`` — the
    context does not outlive one document, so it cannot be the holder. The
    holder keeps the UNFILTERED KB; the analysed document is excluded by id
    AT QUERY TIME, so a cycle's second document is neither served the first
    document's exclusion nor its own text. A missing analysed id, passphrase,
    source or claim names itself in ``status`` and makes no call.
    """
    from argumentation_analysis.services import semantic_retrieval as sr

    exclude = _analysed_document_ids(context)
    if not exclude:
        return {
            "status": "skipped: no_analysed_id",
            "reason": (
                "the analysed document's opaque id never reached the phase "
                f"(no {_ANALYSED_DOCUMENT_ID_CONTEXT_KEY} in the context) — an "
                "unexcluded KB would answer its own claim"
            ),
        }
    claim, claim_reason = sr.corpus_claim_from_state(state)
    if not claim:
        return {"status": "skipped: no_corpus_claim", "reason": claim_reason}
    # #3900 ask 5 (item 128b) — the query keeps its form above; the VERIFIER
    # receives the first reading's thesis. No thesis means no checkable
    # claim: the phase says so instead of ranking passages it can never
    # verify, and nothing is decrypted for it.
    thesis, thesis_reason = sr.corpus_thesis_from_state(state)
    if not thesis:
        return {"status": "skipped: no_thesis", "reason": thesis_reason}
    passphrase = (os.environ.get("TEXT_CONFIG_PASSPHRASE") or "").strip()
    if not passphrase:
        return {
            "status": "skipped: no_corpus_key",
            "reason": "TEXT_CONFIG_PASSPHRASE is unset — the corpus stays encrypted",
        }
    from argumentation_analysis.config.settings import settings as app_settings

    config_file = app_settings.config_file_enc
    definitions_path = str(config_file)
    key = (route.base_url, route.model, route.source, definitions_path)

    def load_or_build() -> Tuple[Optional[List[Any]], Optional[Dict[str, Any]]]:
        # Serialize cache misses in worker threads, not on the event loop.
        with _CORPUS_KB_BUILD_LOCK:
            cached = _CORPUS_KB_HOLDER.get(key)
            if cached is not None:
                return cached, None
            if key in _CORPUS_KB_FAILED:
                return None, {
                    "status": "skipped: corpus_failed (cached)",
                    "reason": _CORPUS_KB_FAILED[key],
                }
            # Keep loading outside the build exception handler as before.
            entries = _load_corpus_definitions(config_file, passphrase)
            try:
                built, reason = sr.build_corpus_kb(entries, route)
            except Exception as exc:  # noqa: BLE001 — named build failure
                logger.warning("corpus reader: KB build failed: %s", exc)
                _CORPUS_KB_FAILED[key] = f"{type(exc).__name__}: {exc}"
                return None, {
                    "status": "skipped: corpus_failed",
                    "reason": f"{type(exc).__name__}: {exc}",
                    "corpus_build": getattr(exc, "stats", None),
                }
            if not built:
                return None, {
                    "status": "skipped: no_corpus",
                    "reason": reason or "no corpus document yielded a chunk",
                }
            _CORPUS_KB_HOLDER[key] = built
            return built, None

    kb, skip = await asyncio.to_thread(load_or_build)
    if skip is not None:
        return skip
    assert kb is not None
    # Exclusion by id at QUERY TIME, for this document alone (the extract
    # suffix reduces to the base opaque id): the analysed document never
    # answers its own query, and the cached KB serves every document of the
    # cycle with the same vectors.
    build_stats = getattr(kb, "stats", None)
    kb = [e for e in kb if e.doc_id not in exclude]
    try:
        answer = await asyncio.to_thread(
            sr.query_corpus_for_claim,
            claim,
            kb,
            route,
            top_k=10,
            expected_model=(build_stats or {}).get("answered_model", ""),
        )
    except Exception as exc:  # noqa: BLE001 — named skip, never a silent success
        logger.warning("corpus reader: embedding failed: %s", exc)
        return {
            "status": "skipped: corpus_failed",
            "reason": f"{type(exc).__name__}: {exc}",
        }
    # #3900 — the precision stage. The bar above is a pre-filter: every
    # candidate it let through gets its model check, and the verdict rides
    # next to the offsets. A stage that cannot check names it on each
    # candidate; none of them is ever left `verified` by default. Item 128b:
    # the stage checks the THESIS, and `verified` needs three unanimous draws.
    matches = await _verify_corpus_matches(
        thesis, answer["matches"], config_file, passphrase, thesis_reason
    )
    return {
        "corpus_matches": matches,
        "corpus_threshold": answer["threshold"],
        "corpus_chunks": answer["chunks"],
        "corpus_build": build_stats,
    }


async def _invoke_semantic_index(
    input_text: str, context: Dict[str, Any]
) -> Dict[str, Any]:
    """Retrieve, over the document's own text, the passages that answer it.

    #3387 repoint (decided 2026-11-05). The phase used to index the run's own
    extracted arguments and search them back under the run's namespace — a
    loop with no corpus in it and no reader outside the writer (R1300). It now
    indexes the analysed document: ``chunk_by_arguments`` over its text, one
    embedding per chunk through an OpenAI-compatible endpoint, ranked against
    the central thesis the first reading named. What it returns is the SPANS
    of the best chunks — offsets into a text the caller already holds, so
    nothing decrypted is stored or carried.

    The spans are a hint for the budget selector (``select_for_budget``'s
    ``priority_spans``, the #3395/#3406 consumer): the reader exists, it is
    not a new surface.

    Cost, stated plainly: the default route is the pipeline's provider route
    and it is PAID. A panel-scale embedding spend is expected to be small (the
    coordinator's order of magnitude is under a cent per document), but it is
    a cost to be MEASURED by a dry run — this phase makes no "free" claim. A
    seat that serves its own endpoint declares the
    ``SEMANTIC_INDEX_EMBEDDING_*`` pair and no provider call is made; the
    phase records which source answered.

    #3900 — the precision stage adds model calls per corpus candidate (at
    most ten per document, through the chat route and its
    runaway guard): one per draw, ``VERIFIER_DRAWS`` draws, since a single
    draw does not decide (measured dispersion). It is the price of « la
    même thèse figure déjà dans un autre document »: without it a score
    above the bar is a topic neighbour. The stage checks the first reading's
    THESIS, never the strategist's objective. With no chat route resolved
    the candidates are recorded ``no_route``; with no thesis, ``no_thesis``
    and no call at all.

    Honest absence (#1019): a missing route, a missing question, an empty
    chunk population and a transport failure each name themselves in
    ``status`` — the phase never answers ``ran`` over nothing.
    """
    from argumentation_analysis.services.semantic_retrieval import (
        resolve_embedding_route,
        retrieve_priority_spans,
    )

    route, route_reason = resolve_embedding_route()
    if route is None:
        return {"status": "skipped: no_embedding_route", "reason": route_reason}

    query, query_reason = _semantic_query_from_state(context.get("_state_object"))
    if not query:
        return {"status": "skipped: no_reading_query", "reason": query_reason}

    # #3548 wiring (item 35) — the corpus is a second reader: the same claim,
    # elsewhere. Runs BEFORE the document's own spans so a skip of the latter
    # never costs the corpus its say. A named absence (no key, no claim, no
    # corpus) rides ``corpus_status``; a hit rides ``corpus_matches`` and the
    # state writer stores the offsets-only refs (#3548 ask 7). #3900: each
    # candidate carries the precision stage's verdict — ``verified`` is true
    # for ``same_claim`` only, so a run without a model route records its
    # candidates as ``no_route`` and Act I stays silent about them.
    corpus = await _corpus_second_reader(context.get("_state_object"), context, route)
    corpus_fields = {
        "corpus_status": corpus.get("status", "ran"),
        **({"corpus_reason": corpus["reason"]} if corpus.get("reason") else {}),
        **(
            {"corpus_build": corpus["corpus_build"]}
            if corpus.get("corpus_build")
            else {}
        ),
        **(
            {
                "corpus_matches": corpus["corpus_matches"],
                "corpus_threshold": corpus["corpus_threshold"],
                "corpus_chunks": corpus["corpus_chunks"],
            }
            if "corpus_matches" in corpus
            else {}
        ),
    }

    if not input_text or len(input_text.strip()) < 200:
        return {
            "status": "skipped: no_document_text",
            "reason": (
                "the analysed text is absent or too short to chunk "
                f"({len(input_text or '')} chars)"
            ),
            **corpus_fields,
        }

    try:
        retrieval = await asyncio.to_thread(
            retrieve_priority_spans, input_text, query, route
        )
    except Exception as exc:  # noqa: BLE001 — named skip, never a silent success
        logger.warning("semantic index: embedding/retrieval failed: %s", exc)
        return {
            "status": "skipped: embedding_failed",
            "reason": f"{type(exc).__name__}: {exc}",
            "embedding_model": route.model,
            "route_source": route.source,
            **corpus_fields,
        }

    if not retrieval["spans"]:
        return {
            "status": "skipped: no_chunk_span",
            "reason": retrieval.get("reason")
            or "no chunk of the text could be located",
            "route_source": route.source,
            "embedding_model": route.model,
            **corpus_fields,
        }

    return {
        "status": "ran",
        "priority_spans": retrieval["spans"],
        "scores": retrieval["scores"],
        "chunks": retrieval["chunks"],
        "ranked": retrieval["ranked"],
        "top_k": len(retrieval["spans"]),
        "query_chars": len(query),
        "route_source": route.source,
        "embedding_model": route.model,
        **corpus_fields,
    }


async def _invoke_speech_transcription(
    input_text: str, context: Dict[str, Any]
) -> Dict[str, Any]:
    """Invoke speech transcription — requires audio_path in context."""
    return {
        "status": "ready",
        "note": "Pass audio file path via context['audio_path'] for transcription.",
    }


# --- Track A: Tweety handler invoke functions ---


def _extract_arguments_from_context(
    input_text: str, context: Dict[str, Any], basis: Optional[Dict[str, Any]] = None
) -> List[str]:
    """Extract argument labels from upstream phase outputs.

    Priority order:
    1. ``arguments`` list from extract/quality phases (LLM-extracted, best quality)
    2. ``claims`` list from extract phase (heuristic fallback, still real text)
    3. Sentence splitting from input_text (last resort before placeholder)

    #2850 lot 5 — ``basis`` (optional, never required): the caller's out-dict.
    Each return path fills it with the k-of-N it applied (``path``,
    ``selected``, ``available``) so the stateless arms can name where their
    translated population came from instead of silently narrowing it. The
    caps themselves are UNCHANGED (anti-pendulum: named, not widened).
    """
    # Try various upstream phase outputs — check extract first (best source)
    for phase_key in [
        "phase_extract_output",
        "phase_quality_baseline_output",
        "phase_quality_output",
    ]:
        phase_out = context.get(phase_key, {})
        if isinstance(phase_out, dict):
            # Primary: explicit arguments list (from fact_extraction LLM).
            # Generous cap [:40] (#708, anti-pendulum): this list feeds the
            # uncapped counter sweep; bounding it stops a degenerate upstream
            # from driving thousands of LLM calls, while 40 still far exceeds
            # the 0-shot argument volume (the GG #696 volume win is preserved).
            if "arguments" in phase_out:
                args = phase_out["arguments"]
                if isinstance(args, list) and args:
                    selected = [
                        a.get("text", str(a)) if isinstance(a, dict) else str(a)
                        for a in args[:40]
                    ]
                    if basis is not None:
                        basis.update(
                            path="extract_arguments",
                            selected=len(selected),
                            available=len(args),
                        )
                    return selected
            # Secondary: claims list (from fact_extraction heuristic fallback)
            if "claims" in phase_out:
                claims = phase_out["claims"]
                if isinstance(claims, list) and claims:
                    selected = [
                        c.get("text", str(c)) if isinstance(c, dict) else str(c)
                        for c in claims[:8]
                    ]
                    if basis is not None:
                        basis.update(
                            path="extract_claims",
                            selected=len(selected),
                            available=len(claims),
                        )
                    return selected
            # Tertiary: scores dict keyed by argument ID
            if "scores" in phase_out and isinstance(phase_out["scores"], dict):
                keys = list(phase_out["scores"].keys())
                if basis is not None:
                    basis.update(path="scores", selected=len(keys), available=len(keys))
                return keys

    # Fall back: use actual text sentences as argument content (not opaque labels)
    sentences = [
        s.strip()
        for s in input_text.replace("\n", ". ").split(".")
        if len(s.strip()) > 10
    ]
    if len(sentences) >= 2:
        # Use truncated real sentences so downstream consumers have meaningful content
        selected = [s[:120] for s in sentences[: min(len(sentences), 6)]]
        if basis is not None:
            basis.update(
                path="sentences",
                selected=len(selected),
                available=len(sentences),
            )
        return selected
    # Absolute fallback: use the input text itself as a single argument
    if basis is not None:
        basis.update(path="document_opening", selected=1, available=1, window_chars=200)
    return [input_text[:200] if len(input_text) > 10 else "argument_placeholder"]


# #1629/#1633/#2744: the ``arg_N`` target conventions and their resolver now
# live in ``argumentation_analysis.services.argument_ids`` (single owner,
# shared with ``semantic_index_service``). The historical private names are
# bound to that module's exports at import time — see the imports above.


def _resolve_target_argument_id(raw_target: Any, arguments: List[str]) -> Optional[str]:
    """Resolve an upstream ``arg_N`` reference to its entry in ``arguments``.

    Indexing back into the caller's own list (rather than returning the
    producer's stored description) guarantees every attack endpoint is a member
    of the argument set the graph is built over; a resolved text absent from
    that set would corrupt the graph just as surely as a wrong target.

    Returns ``None`` when the reference is absent, malformed, or out of range.
    The caller must NOT invent a target in that case (#1019): an attack we
    cannot ground is an attack we do not assert.
    """
    index = _resolve_target_argument_index(raw_target, len(arguments))
    return None if index is None else arguments[index]


def _counter_edges(
    cas: List[Any], arguments: List[str], context: Optional[Dict[str, Any]] = None
) -> List[List[str]]:
    """Edges ``[counter, unit]`` for counters whose validated id grounds a member.

    Both endpoints are exact members of the caller's lists: a consumer that
    filters edges by membership (the dialogue handler does) keeps them. A
    counter without a validated ``target_unit_id`` produces no edge — the
    wrong edge is worse than none (#2968, #1019).
    """
    edges: List[List[str]] = []
    id_map: Dict[str, str] = {}
    state = (context or {}).get("_state_object")
    identified = getattr(state, "identified_arguments", None)
    if isinstance(identified, dict):
        id_map = {str(k): str(v) for k, v in identified.items()}
    members = set(arguments)
    for ca in cas:
        if not isinstance(ca, dict):
            continue
        target_id = ca.get("target_unit_id")
        unit = id_map.get(target_id) if isinstance(target_id, str) else None
        if unit is None or unit not in members:
            continue
        counter = str(ca.get("counter_argument") or "")[:100]
        if counter:
            edges.append([counter, unit])
    return edges


def _generate_attacks_from_args(
    arguments: List[str], context: Optional[Dict[str, Any]] = None
) -> List[List[str]]:
    """Generate attack relations between arguments from upstream detections.

    - A fallacy attacks the argument it targets, resolved by identifier.
    - Counter-arguments attack the arguments they rebut, matched by text.

    #1629: the fallacy branch used to read ``target_text`` / ``argument`` /
    ``text``. No producer writes any of those. The hierarchical fallacy phase
    writes ``target_argument`` (an ``arg_N`` identifier) and ``shared_state``
    entries write ``target_argument_id``. Every lookup therefore missed and
    fell through to an enumeration-index pairing — ``fallacy_0`` -> ``arg_1``,
    ``fallacy_1`` -> ``arg_2``, … — which spreads one attack per argument
    regardless of what was detected. Real targeting *concentrates* (measured on
    a real corpus: six fallacies on the first argument, six on the second),
    so the two graphs differ in topology, not in detail. Since extensions are a
    function of topology, every downstream reasoner (Dung, ranking, SETAF,
    bipolar, weighted, ABA, DeLP) computed correct answers about a graph that
    was never the corpus'. Reading the right key alone would not have fixed it:
    the old strategy fed its value to a word-overlap match, and ``"arg_1"``
    shares no words with argument prose, so it would have missed too.

    NOTE: ``target_argument`` carries an *identifier* in the fallacy payload
    and *free text* in ``phase_counter_output``. Same name, two meanings — do
    not unify the two branches.
    """
    attacks: List[List[str]] = []
    resolved_targets = 0
    unresolved_targets = 0

    if context:
        # Use fallacies to generate attacks: fallacious arg attacks its target
        fallacy_output = context.get("phase_hierarchical_fallacy_output", {})
        fallacies = (
            fallacy_output.get("fallacies", [])
            if isinstance(fallacy_output, dict)
            else []
        )
        for i, f in enumerate(fallacies):
            if not isinstance(f, dict):
                continue
            fallacy_label = f.get("type", f.get("fallacy_type", f"fallacy_{i}"))
            # #1633: key reading and id resolution are shared with the #289
            # quality penalty, which read the same field with a text match.
            target_arg = _resolve_target_argument_id(_read_fallacy_target(f), arguments)
            if target_arg is None:
                # Non-taxonomic detections carry no target at all. Pairing them
                # by position is what this fix removes; skip and count instead.
                unresolved_targets += 1
                continue
            # The fallacious argument attacks the argument it undermines
            attacks.append([f"fallacy_{i}_{fallacy_label}", target_arg])
            resolved_targets += 1

        # Use counter-arguments to generate attacks. #2968: the counter
        # attacks the unit its VALIDATED id names — resolved through the
        # run's id→text map, then grounded as a member of the caller's own
        # list. The free-text echo ("1", "2", …) never resolves (measured:
        # 27 of 27 edges linked a fallacy to the wrong counter); the text
        # fallback keeps the writer's rule — long (≥ 20) and unique.
        ca_output = context.get("phase_counter_output", {})
        if isinstance(ca_output, dict):
            cas = ca_output.get("llm_counter_arguments", [])
            if isinstance(cas, list):
                id_map: Dict[str, str] = {}
                _st = context.get("_state_object")
                _ia = getattr(_st, "identified_arguments", None)
                if isinstance(_ia, dict):
                    id_map = {str(k): str(v) for k, v in _ia.items()}
                for ca in cas:
                    if not isinstance(ca, dict):
                        continue
                    target_arg = None
                    target_id = ca.get("target_unit_id")
                    if isinstance(target_id, str) and target_id in id_map:
                        desc = id_map[target_id]
                        target_arg = next((a for a in arguments if a == desc), None)
                    if target_arg is None:
                        needle = str(
                            ca.get("target_text") or ca.get("target_argument") or ""
                        ).strip()
                        if len(needle) >= 20:
                            hits = [
                                a for a in arguments if needle[:60].lower() in a.lower()
                            ]
                            target_arg = hits[0] if len(hits) == 1 else None
                    if target_arg is not None:
                        attacks.append(
                            [f"CA: {ca.get('counter_argument', '')[:50]}", target_arg]
                        )

    # #1629: the ``(i + j) % 3 == 0`` fallback that stood here is REMOVED by
    # subtraction (anti-pendulum), not replaced. It built a modulo graph over
    # the arguments whenever nothing else fired — a shape with no relation to
    # the corpus, handed to solvers that then reported extensions over it. An
    # attack graph we cannot derive is empty, and an empty graph is a truthful
    # input: every argument stands, because none was shown to be attacked.
    if unresolved_targets:
        logger.info(
            "Attack graph: %d edge(s) total, %d from resolved fallacy targets; "
            "%d detection(s) carried no resolvable target and were skipped "
            "(no positional pairing, #1629).",
            len(attacks),
            resolved_targets,
            unresolved_targets,
        )

    return attacks


# --- Input-shaping helpers for dormant Dung-family reasoners (#1169 W1) ---
#
# These map spectacular's canonical context (arguments: List[str],
# attacks: List[List[str]] pairs from _generate_attacks_from_args) into the
# typed structures each Tweety handler expects. Without this shaping the
# handlers raise on signature/type mismatch (same bug family as E1b #1168
# layer-2: invokeables feeding the wrong input shape). The mapping is
# deterministic and lossless for the attack graph; weights/beliefs default
# to neutral values when upstream provides none (#1019: no fabricated signal).


def _setaf_attacks_from_pairs(
    attacks: List[List[str]],
) -> List[Dict[str, Any]]:
    """Convert ``[attacker, target]`` pairs into SetAF attack specs.

    SetAF allows a *set* of attackers jointly attacking a target; for the
    pairwise graph produced by ``_generate_attacks_from_args`` each pair
    becomes a singleton-attacker set.
    """
    specs: List[Dict[str, Any]] = []
    for pair in attacks:
        if isinstance(pair, (list, tuple)) and len(pair) >= 2:
            specs.append({"attackers": [str(pair[0])], "target": str(pair[1])})
    return specs


def _weighted_attacks_from_pairs(
    attacks: List[List[str]],
    weights: Optional[Dict[str, float]] = None,
    default_weight: float = 0.5,
) -> List[Tuple[str, str, float]]:
    """Convert ``[source, target]`` pairs into weighted-attack triples.

    Weights are looked up by ``"source->target"`` key when upstream provides
    them (e.g. derived from fallacy confidence); otherwise the neutral
    ``default_weight`` is used (no fabricated confidence signal, #1019).
    """
    triples: List[Tuple[str, str, float]] = []
    for pair in attacks:
        if isinstance(pair, (list, tuple)) and len(pair) >= 2:
            src, tgt = str(pair[0]), str(pair[1])
            w = default_weight
            if weights and f"{src}->{tgt}" in weights:
                w = float(weights[f"{src}->{tgt}"])
            triples.append((src, tgt, w))
    return triples


def _aba_rules_from_context(
    arguments: List[str],
    context: Dict[str, Any],
) -> Tuple[List[str], List[Dict[str, Any]]]:
    """Derive ABA assumptions + rules from spectacular's argument graph.

    Assumptions = the first few arguments (the open premises to defend).
    Rules = each non-assumption argument is supported by the assumption(s)
    preceding it (``head=arg, body=[assumption]``). When upstream provides
    explicit ``assumptions``/``rules`` in context, those win.
    """
    assumptions = context.get("assumptions")
    if not isinstance(assumptions, list) or not assumptions:
        # Take up to 3 leading arguments as the assumptions to test.
        assumptions = [str(a) for a in arguments[: min(3, len(arguments))]]
    else:
        assumptions = [str(a) for a in assumptions]

    rules = context.get("rules")
    if isinstance(rules, list) and rules:
        shaped = [
            {
                "head": str(r.get("head", "")),
                "body": [str(b) for b in r.get("body", [])],
            }
            for r in rules
            if isinstance(r, dict)
        ]
        if shaped:
            return assumptions, shaped

    # Derive: each non-assumption argument is concluded from an assumption.
    derived: List[Dict[str, Any]] = []
    for arg in arguments:
        arg_s = str(arg)
        if arg_s in assumptions:
            continue
        # Support this argument from the first assumption (a real premise link).
        derived.append({"head": arg_s, "body": [assumptions[0]]})
    if not derived and assumptions:
        # At least one rule so the theory is non-empty.
        derived.append({"head": assumptions[0], "body": [assumptions[0]]})
    return assumptions, derived


# --- #1698: honest attack-retention accounting for the Dung family ----------
#
# Every Dung-family handler (af, weighted, social, setaf) builds its framework
# by guarding each attack against the inventory ``arg_map`` and SILENTLY
# dropping any edge with an endpoint outside it (af_handler.py:101,
# weighted_handler.py:107, social_handler.py:97, setaf_handler.py:102/106/108).
# ``_generate_attacks_from_args`` mints synthetic sources (``fallacy_*``,
# ``CA:*``) that are never inventory members, so on the real corpus 100% of
# edges are dropped — yet the producers paste the INPUT attacks back into the
# output as if they were the evaluated graph, and up to thirteen state entries
# (11 ``verification_*`` + ``social_af`` + ``weighted_grounded``) echo them.
#
# The retain/drop decision is a pure membership test in all four handlers, so
# it is faithfully reproducible from the inputs they received — no second Java
# build, no handler change. These helpers make the echo honest: the output
# carries the edges actually in the frame plus an explicit
# submitted/retained/dropped accounting, so a graph evaluated with no edge
# declares itself (#1698 item 3 — the honest report, NOT the attacker-identity
# design decision, which is gated on #1629).


def _attack_content_signature(atk: Any) -> Any:
    """Canonical, shape-normalized signature for retained-vs-dropped detection.

    #2068: ``_retained_attacks`` normalizes a Weighted triple ``(src, tgt, w)``
    to the ``{source, target, weight}`` dict the writer's sanitiser accepts, so
    the retained set no longer holds the same object identity as the submitted
    list. A content signature replaces the ``id()`` membership test that relied
    on re-appending the very object submitted. SetAF / Dung / Social re-append
    the same object, so their signature matches exactly as ``id()`` did.
    """
    if isinstance(atk, dict) and "attackers" in atk and "target" in atk:
        return (
            "setaf",
            str(atk.get("target", "")),
            tuple(str(a) for a in (atk.get("attackers") or [])),
        )
    if isinstance(atk, dict) and "source" in atk and "target" in atk:
        try:
            w = float(atk.get("weight", 0.0))
        except (TypeError, ValueError):
            w = 0.0
        return ("weighted", str(atk["source"]), str(atk["target"]), w)
    if isinstance(atk, (list, tuple)) and len(atk) >= 3:
        try:
            w = float(atk[2])
        except (TypeError, ValueError):
            w = 0.0
        return ("weighted", str(atk[0]), str(atk[1]), w)
    if isinstance(atk, (list, tuple)) and len(atk) >= 2:
        return ("pair", str(atk[0]), str(atk[1]))
    return ("other",)


def _retained_attacks(arguments: List[str], submitted_attacks: List[Any]) -> List[Any]:
    """Attacks whose endpoints are all members of ``arguments``.

    Shapes (the four handlers' input contracts):
      - Dung/Social pair ``[src, tgt]``            -> src and tgt in inventory
      - Weighted triple ``(src, tgt, w)``          -> src and tgt in inventory;
        NORMALIZED to ``{source, target, weight}`` (#2068) so the output the
        writer's dict-only sanitiser consumes keeps the weight.
      - Weighted dict ``{source, target, weight}`` -> src and tgt in inventory
      - SetAF spec ``{"attackers": [...], "target"}`` -> target in inventory AND
        at least one attacker in inventory (the handler keeps the partial set).

    Anything else (malformed / unknown shape) is dropped — the caller must not
    assert an attack it cannot ground (#1019). The form ``output["attacks"]``
    carries after this helper is decided HERE, once; producers and writers are
    not patched at both ends to agree (#2068 anti-pendule).
    """
    arg_set = {str(a) for a in arguments}
    retained: List[Any] = []
    for atk in submitted_attacks:
        if isinstance(atk, dict) and "attackers" in atk and "target" in atk:
            target = str(atk.get("target", ""))
            attackers = atk.get("attackers") or []
            if target in arg_set and any(str(a) in arg_set for a in attackers):
                retained.append(atk)
        elif isinstance(atk, dict) and "source" in atk and "target" in atk:
            if str(atk["source"]) in arg_set and str(atk["target"]) in arg_set:
                retained.append(atk)
        elif isinstance(atk, (list, tuple)) and len(atk) >= 3:
            src, tgt = str(atk[0]), str(atk[1])
            if src in arg_set and tgt in arg_set:
                retained.append({"source": src, "target": tgt, "weight": float(atk[2])})
        elif isinstance(atk, (list, tuple)) and len(atk) >= 2:
            if str(atk[0]) in arg_set and str(atk[1]) in arg_set:
                retained.append(atk)
    return retained


def _attack_source_nature(attacker: Any) -> str:
    """Classify a synthetic attack source by nature (#1698 R791 item 2).

    The producer mints two disjoint families (``_generate_attacks_from_args``):
    ``fallacy_{i}_{label}`` from fallacy detections, ``CA: {text[:50]}`` from
    counter-argument text matches. Anything else (malformed, unknown, or a
    real inventory member when upstream provided ``context["attacks"]``) lands
    in ``other`` — a defensive bucket that keeps
    ``sum(natures) == attacks_submitted`` verifiable.

    Returns the KEY only, never the source string: ``CA:`` sources embed
    counter-argument text (= corpus), so callers must never print them
    (#1698 privacy HARD — the frontier is GitHub indexation).
    """
    s = str(attacker)
    if s.startswith("fallacy_"):
        return "fallacy"
    if s.startswith("CA: "):
        return "ca"
    return "other"


def _annotate_attack_retention(
    output: Dict[str, Any],
    arguments: List[str],
    submitted_attacks: List[Any],
    *,
    framework_name: str,
    state: Any = None,
) -> Dict[str, Any]:
    """Make a Dung-family producer's attack echo honest about retention.

    Replaces the input-echo ``output["attacks"]`` with the edges that actually
    reached the framework, and records how many were submitted, retained, and
    dropped. ``statistics.attacks_count`` is aligned to the retained count (it
    previously echoed the input size and fed verdicts about a graph that had
    no edges). When edges were dropped, a single trace entry declares it —
    replacing today's pattern where ``af_handler`` logs the drop once while the
    state entries echo the input as a result.

    Anti-pendule (#1698): this reports the CURRENT behaviour honestly. It does
    NOT make synthetic sources inventory members — that is the attacker-identity
    design decision, gated on #1629 and on a measured rejection.
    """
    retained = _retained_attacks(arguments, submitted_attacks)
    n_sub = len(submitted_attacks) if isinstance(submitted_attacks, list) else 0
    n_ret = len(retained)
    output["attacks"] = retained
    output["attacks_submitted"] = n_sub
    output["attacks_retained"] = n_ret
    output["attacks_dropped"] = n_sub - n_ret
    # #1698 (R791 item 2): per-nature split of the accounting. The dropped
    # edges are not persisted as a list anywhere, so the split is declared
    # HERE, at the point where the candidates are in hand — reproducible by
    # construction, never reconstructed post-hoc from a snapshot. Keys are
    # counts only; the ``CA:`` sources embed counter-argument text (= corpus)
    # and must never be printed or persisted verbatim (#1698 privacy HARD).
    # ``_retained_attacks`` appends the same candidate objects, so id()
    # membership is a faithful retained test across shapes.
    if isinstance(submitted_attacks, list):
        retained_sigs = {_attack_content_signature(a) for a in retained}
        by_nature: Dict[str, List[int]] = {
            "fallacy": [0, 0],
            "ca": [0, 0],
            "other": [0, 0],
        }  # [submitted, dropped]
        for atk in submitted_attacks:
            attacker: Any = None
            if isinstance(atk, dict) and atk.get("attackers"):
                attackers = atk["attackers"]
                attacker = (
                    attackers[0] if isinstance(attackers, (list, tuple)) else None
                )
            elif isinstance(atk, (list, tuple)) and atk:
                attacker = atk[0]
            nature = _attack_source_nature(attacker)
            by_nature[nature][0] += 1
            if _attack_content_signature(atk) not in retained_sigs:
                by_nature[nature][1] += 1
        for nature, (sub, dropped) in by_nature.items():
            output[f"attacks_submitted_{nature}"] = sub
            output[f"attacks_dropped_{nature}"] = dropped
    stats = output.get("statistics")
    if isinstance(stats, dict):
        # statistics.attacks_count now counts what was EVALUATED (retained),
        # not what was submitted — the old value echoed the input (#1698).
        stats["attacks_count"] = n_ret
        stats["attacks_submitted"] = n_sub
    if n_sub - n_ret > 0 and state is not None:
        add_trace = getattr(state, "add_trace_entry", None)
        if callable(add_trace):
            add_trace(
                phase="dung",
                agent="AttackRetentionAccounting",
                reacts_to=["extract", "counter"],
                summary=(
                    f"Cadre {framework_name}: {n_sub} arête(s) soumise(s), "
                    f"{n_ret} retenue(s) — {n_sub - n_ret} hors inventaire "
                    f"droppée(s) (#1698)."
                ),
            )
    return output


def _adf_conditions_from_context(
    arguments: List[str],
    context: Dict[str, Any],
) -> Tuple[List[str], Dict[str, str]]:
    """Derive ADF statements + acceptance conditions from spectacular arguments.

    Each statement gets a verum/falsum condition derived from whether the
    argument appears as a supporter or attacker in the attack graph.
    Upstream ``statements``/``acceptance_conditions`` in context override.
    """
    statements = context.get("statements")
    if isinstance(statements, list) and statements:
        statements = [str(s) for s in statements]
    else:
        statements = [str(a) for a in arguments]

    conds_in = context.get("acceptance_conditions")
    if isinstance(conds_in, dict) and conds_in:
        return statements, {str(k): str(v) for k, v in conds_in.items()}

    # Derive conditions from attack graph: attacked args → contradiction-ish.
    attacks = context.get("attacks") or []
    attacked = set()
    for pair in attacks:
        if isinstance(pair, (list, tuple)) and len(pair) >= 2:
            attacked.add(str(pair[1]))
    # Tweety ADF acceptance condition strings: "T" (tautology/accepted),
    # "F" (contradiction), or a propositional formula over other statements.
    conditions: Dict[str, str] = {}
    for s in statements:
        conditions[s] = "F" if s in attacked else "T"
    if not conditions and statements:
        conditions[statements[0]] = "T"
    return statements, conditions


def _eaf_beliefs_from_context(
    arguments: List[str],
    context: Dict[str, Any],
) -> Optional[Dict[str, List[str]]]:
    """Derive EAF epistemic beliefs (agent → believed args) from context.

    EAF expects ``Dict[agent_name, List[arg_name]]`` — NOT floats. Returns
    None when no agent structure is derivable; the handler then evaluates
    extensions without agent-specific epistemic constraints.
    """
    beliefs_in = context.get("epistemic_beliefs")
    if isinstance(beliefs_in, dict) and beliefs_in:
        # Already the right shape (agent → list of args)?
        sample = next(iter(beliefs_in.values()))
        if isinstance(sample, (list, tuple)):
            return {str(k): [str(x) for x in v] for k, v in beliefs_in.items()}
        # Float-valued (probability per arg): treat as a single agent's beliefs
        # above a neutral 0.5 threshold — no fabricated multi-agent structure.
        believed = [str(k) for k, v in beliefs_in.items() if float(v) >= 0.5]
        if believed:
            return {"agent_0": believed}
    return None


def _python_ranking_fallback(
    arguments: List[str],
    attacks: List[List[str]],
    method: str,
    cause: Optional[Exception] = None,
) -> Dict[str, Any]:
    """Fail-loud stub — ranking semantics requires JVM/Tweety (#1019, RA-8 #1053).

    Previous pure-Python fallback produced synthetic scores that entered state
    as authentic formal results (anti-theater violation). Now raises instead.
    #1826: quand le handler lui-même a échoué, ``cause`` porte l'erreur réelle —
    une entrée mal formée ne doit pas se lire « JVM absente » alors que la JVM
    tourne. Sans cause (appel direct/tripwire), le message environnemental
    reste le bon diagnostic.
    """
    if cause is not None:
        raise RuntimeError(
            f"Ranking semantics ({method}) unavailable: {cause}"
        ) from cause
    raise RuntimeError(
        f"Ranking semantics ({method}) unavailable: JVM/Tweety required. "
        "Install JVM and ensure Tweety JARs are on the classpath."
    )


def _enrich_ranking_with_justification(
    result: Dict[str, Any],
    args: List[str],
    attacks: List[List[str]],
    context: Dict[str, Any],
) -> Dict[str, Any]:
    """Enrich ranking output with strength justification based on upstream data.

    Uses Dung extensions, quality scores, and fallacy data to explain
    WHY each argument is ranked where it is.
    """
    scores = result.get("scores", {})
    ranking = result.get("ranking", [])

    # Gather upstream quality scores
    quality_output = context.get("phase_quality_output", {})
    quality_scores = {}
    if isinstance(quality_output, dict):
        qs = quality_output.get("quality_scores", quality_output.get("scores", {}))
        if isinstance(qs, dict):
            quality_scores = qs

    # Gather fallacy targets
    fallacy_output = context.get("phase_hierarchical_fallacy_output", {})
    fallacy_targets = set()
    if isinstance(fallacy_output, dict):
        for f in fallacy_output.get("fallacies", []):
            if isinstance(f, dict):
                target = f.get("target_argument", "")
                if not target:
                    continue
                # #2968: ``target_argument`` is the unit's ``arg_N``
                # identifier here (#1633); the ranked arguments are TEXTS.
                # The old id-vs-text substring never matched anything, so
                # no argument was ever annotated "targeted by fallacy".
                # Resolve the id to its text member first.
                resolved = _resolve_target_argument_id(target, args)
                if resolved:
                    fallacy_targets.add(resolved.lower()[:30])

    # Build per-argument strength justification
    strength_analysis = []
    for rank_pos, arg in enumerate(ranking):
        arg_score = scores.get(arg, 0.0)
        # Count attacks on this argument
        incoming = sum(1 for src, tgt in attacks if tgt == arg)
        outgoing = sum(1 for src, tgt in attacks if src == arg)

        reasons = []
        if incoming == 0:
            reasons.append("unattacked (no incoming attacks)")
        elif incoming >= 2:
            reasons.append(f"heavily attacked ({incoming} incoming)")
        else:
            reasons.append(f"{incoming} incoming attack(s)")

        if outgoing > 0:
            reasons.append(f"attacks {outgoing} other argument(s)")

        # Check if targeted by fallacy
        is_fallacious = any(ft in arg.lower()[:30] for ft in fallacy_targets)
        if is_fallacious:
            reasons.append("targeted by detected fallacy (weakened)")

        # Check quality score
        arg_quality = quality_scores.get(arg)
        if isinstance(arg_quality, (int, float)):
            reasons.append(f"quality score: {arg_quality:.2f}")
        elif isinstance(arg_quality, dict) and "overall" in arg_quality:
            reasons.append(f"quality score: {arg_quality['overall']:.2f}")

        strength_analysis.append(
            {
                "rank": rank_pos + 1,
                "argument": arg[:80],
                "score": round(arg_score, 4),
                "reasons": reasons,
            }
        )

    result["strength_analysis"] = strength_analysis
    if not result.get("comparisons"):
        # Generate comparisons from ranking
        comparisons = []
        for i in range(len(ranking) - 1):
            s1 = scores.get(ranking[i], 0)
            s2 = scores.get(ranking[i + 1], 0)
            comparisons.append(
                {
                    "stronger": ranking[i][:60],
                    "weaker": ranking[i + 1][:60],
                    "score_diff": round(s1 - s2, 4),
                }
            )
        result["comparisons"] = comparisons
    return result


async def _invoke_ranking(input_text: str, context: Dict[str, Any]) -> Dict[str, Any]:
    """Invoke ranking semantics handler with JVM fallback.

    Enriches ranking with Dung extension data and strength justification.
    """
    node_ids, labels, node_by_label, identity_payload = _af_family_frame(
        input_text, context
    )
    args = node_ids
    # #3014: the fallback producer reads TEXTS; the returned pairs translate
    # back to node ids exactly (same in-memory pairs, never a prefix join).
    attacks, dropped = _edges_labels_to_ids(
        node_by_label,
        context.get("attacks") or _generate_attacks_from_args(labels, context),
    )
    method = context.get("ranking_method", "categorizer")
    # #3014 follow-up: endpoints that resolved to nothing are counted, never
    # dropped silently before the #1698 retention accounting.
    identity_payload["dropped_unresolved"] = dropped

    try:
        from argumentation_analysis.agents.core.logic.ranking_handler import (
            RankingHandler,
        )

        handler = RankingHandler()
        result = await asyncio.to_thread(handler.rank_arguments, args, attacks, method)
        # Enrich Tweety result with strength justification
        if isinstance(result, dict) and "ranking" in result:
            result = _enrich_ranking_with_justification(result, args, attacks, context)
        if isinstance(result, dict):
            result.update(identity_payload)
        return result
    except Exception as e:
        logger.info(
            f"Ranking handler failed ({e}); failing loud with the cause (#1826)"
        )
        # The fail-loud stub raises (#1826) — no degraded payload on this path.
        return _python_ranking_fallback(args, attacks, method, cause=e)


def _propagate_structured_arg_cause(
    context: Dict[str, Any], capability: str, cause: str, error: str = ""
) -> None:
    """Write the discriminated translation cause into the pipeline context (#1608).

    The recorder ``state_writers._record_structured_arg_status`` reads these
    keys (namespaced per capability) to label the axis with its true status
    (``translator_failed`` / ``no_genuine_relations`` / ``translator_unconfigured``)
    instead of the #1236-era ``absent_no_translator`` catch-all.
    """
    from argumentation_analysis.orchestration.state_writers import (
        _translation_cause_key,
        _translation_error_key,
    )

    context[_translation_cause_key(capability)] = cause
    context[_translation_error_key(capability)] = error


def _structured_arg_cause(context: Dict[str, Any], capability: str) -> Optional[str]:
    """Read the discriminated translation cause a translator wrote into context.

    Inverse of ``_propagate_structured_arg_cause`` (which writes it). Used by
    the Dung-family invokes to decide whether an arbiter already answered
    (#1629 soustraction): ``no_genuine_relations`` means the translator RAN and
    found nothing — an analytical result, distinct from ``translator_failed`` /
    ``translator_unconfigured`` where no answer was obtained.
    """
    from argumentation_analysis.orchestration.state_writers import (
        _translation_cause_key,
    )

    cause = context.get(_translation_cause_key(capability))
    return cause if isinstance(cause, str) else None


# #1698: the derived Dung attack graph is memoised in the pipeline context so
# the four axes that consume it translate ONCE. Not a micro-optimisation: four
# independent translations of the same text could disagree, and one analysis
# carrying four different attack graphs would be an incoherence no reader could
# see. The cached entry carries the inventory it was derived for, so a caller
# that changes ``arguments`` between axes gets a fresh derivation rather than a
# graph over the wrong nodes.
_DUNG_ATTACKS_DERIVED_KEY = "_dung_attacks_derived"


async def _translate_dung_attacks_once(
    input_text: str, arguments: List[str]
) -> Tuple[List[List[str]], str, str, Optional[Dict[str, Any]]]:
    """Run the #1698 Dung attack translator, returning pairs/cause/error/counts."""
    try:
        from argumentation_analysis.orchestration.structured_arg_translator import (
            translate_to_dung_attacks,
        )

        outcome = await translate_to_dung_attacks(input_text, arguments)
    except Exception as e:  # import / unexpected — never fatal to the run
        logger.warning(
            "Dung attack translator unavailable (%s) — empty graph, "
            "translator_failed (#1698).",
            type(e).__name__,
        )
        return [], "translator_failed", type(e).__name__, None
    relations = outcome.relations if isinstance(outcome.relations, list) else []
    counts = getattr(outcome, "counts", None)
    return (
        relations,
        outcome.cause,
        outcome.error,
        counts if isinstance(counts, dict) else None,
    )


async def _derive_dung_attacks(
    input_text: str,
    arguments: List[str],
    context: Dict[str, Any],
    *,
    capability: str,
) -> List[List[str]]:
    """Genuine, id-validated attack pairs for a Dung-family axis (#1698).

    Replaces ``_generate_attacks_from_args`` on the four axes that had no
    arbiter. That producer has exactly two branches and both mint a **source
    outside the inventory** (``fallacy_{i}_{label}`` / ``CA: {text}``), so the
    frame received edges that connect nothing: measured ``BOTH_in = 0`` on
    3/3 real corpora, every acceptance semantics returning the whole inventory
    and ``conflict_free`` containing all of it. Nothing could ever be rejected
    — under formal authority.

    **No fallback.** When the translator yields nothing the graph is empty and
    the reason is propagated into the context (``no_genuine_relations`` /
    ``translator_unconfigured`` / ``translator_failed``), never replaced by
    fabricated edges. An empty attack graph is a truthful input: every argument
    stands because none was *shown* to be attacked — the same subtraction
    #1629 applied to the modulo fallback.

    Anti-pendule: the attacker is never promoted to a node. A ``fallacy_*``
    node would be an unattacked argument that always wins, turning "0 rejected
    over 8 nodes" into "everything rejected over 37 nodes" — the symmetrical
    false green.

    The derived pairs are deliberately NOT written to ``context["attacks"]``:
    eight other call sites read that key, and silently re-feeding them would
    make it impossible to attribute any change in extensions to this fix.
    """
    key = tuple(str(a) for a in arguments)
    cached = context.get(_DUNG_ATTACKS_DERIVED_KEY)
    if not (isinstance(cached, tuple) and len(cached) == 5 and cached[0] == key):
        translated = await _translate_dung_attacks_once(input_text, arguments)
        # Test doubles predating #4059 return the 3-tuple; the real translator
        # returns counts as a fourth element.
        if isinstance(translated, tuple) and len(translated) >= 4:
            relations, cause, error, counts = (
                translated[0],
                translated[1],
                translated[2],
                translated[3],
            )
        else:
            relations, cause, error = translated
            counts = None
        if not isinstance(counts, dict):
            counts = None
        cached = (key, relations, cause, error, counts)
        context[_DUNG_ATTACKS_DERIVED_KEY] = cached
    _, relations, cause, error, _dung_counts = cached
    _propagate_structured_arg_cause(context, capability, cause, error)
    # Unconditional (#1706 instrument): a line that only prints when there is
    # something to report cannot distinguish "no attack in the text" from "the
    # translator was never reached".
    logger.info(
        "Dung attack graph for %s (#1698): %d id-validated edge(s), cause=%s%s. "
        "No synthetic fallback — an empty graph means none was derived.",
        capability,
        len(relations),
        cause,
        f" ({error})" if error else "",
    )
    return list(relations)


async def _invoke_bipolar(input_text: str, context: Dict[str, Any]) -> Dict[str, Any]:
    """The bipolar axis, JVM-free: the support relation and its two properties.

    #3544 — the solver's call left the phase. The frame, the ``supports`` the
    translator establishes and the two structural properties of that relation
    (support cycles, articulation points) are computed here without a JVM and
    without a handler; what the reader takes from this lens never came from the
    solver, whose extension the writer dropped on every run. The count that
    decided it is in the comment at the return site below.

    #3014 — the frame's nodes are the merged population's unit ids (see
    :func:`_af_family_frame`): the ``supports`` edges the export and the
    sanitizer handle are keyed by ``arg_N``, joinable to the units, with the
    texts travelling as ``argument_labels``. Before #3014 the nodes came from
    the extraction window alone, named by text.
    """
    node_ids, labels, node_by_label, identity_payload = _af_family_frame(
        input_text, context
    )
    args = node_ids
    # #3014: the fallback producer reads TEXTS; the returned pairs translate
    # back to node ids exactly (same in-memory pairs, never a prefix join).
    attacks, dropped = _edges_labels_to_ids(
        node_by_label,
        context.get("attacks") or _generate_attacks_from_args(labels, context),
    )
    # Supports are name-referencing pairs whichever way they arrive: translate
    # resolvable endpoints to node ids; an endpoint that joins no node is
    # dropped — an edge that connects nothing enters no frame.
    supports, supports_dropped = _edges_labels_to_ids(
        node_by_label, context.get("supports", [])
    )
    dropped += supports_dropped
    fw_type = context.get("framework_type", "necessity")
    # TR-1 #1419 / FP-17 #1236: when no genuine supports were supplied, derive
    # them from the real text + extracted arguments (the translation gap). The
    # translator validates relations against the real argument inventory —
    # fabricated pairs are dropped, so an empty result keeps the honest
    # absent_no_translator status (anti-théâtre #1019). Persisting into
    # ``context`` lets _record_structured_arg_status label the axis "evaluated".
    # #3014: the translator reads TEXTS (LLM-facing inventory); the returned
    # pairs translate back to node ids below, exactly.
    # #4054 ask 2 / denominator: the translator's per-passage counts ride the
    # phase output (additive key) whether or not an edge survived — a frame
    # where 30 of 40 passages went unexamined is a fact about the RUN, and a
    # reader that only sees ``supports == []`` cannot tell it from a text with
    # no support. Declared before the translator block so the return site
    # below carries it.
    supports_counts: Optional[Dict[str, Any]] = None
    if not supports:
        try:
            from argumentation_analysis.orchestration.structured_arg_translator import (
                translate_to_bipolar_supports,
            )

            outcome = await translate_to_bipolar_supports(input_text, labels)
            supports, translator_dropped = _edges_labels_to_ids(
                node_by_label, outcome.relations
            )
            dropped += translator_dropped
            # getattr + dict guard: a translator outcome that predates the
            # field (or a test double) carries none — honest absence, never a
            # raise that would relabel a real translation as failed.
            outcome_counts = getattr(outcome, "counts", None)
            if isinstance(outcome_counts, dict):
                supports_counts = outcome_counts
            if supports:
                context["supports"] = supports
            _propagate_structured_arg_cause(
                context, "bipolar_argumentation", outcome.cause, outcome.error
            )
        except Exception as e:
            logger.warning("Bipolar translator unavailable (%s); translator_failed.", e)
            _propagate_structured_arg_cause(
                context, "bipolar_argumentation", "translator_failed", type(e).__name__
            )
    # #3014 follow-up: endpoints that resolved to nothing are counted, never
    # dropped silently before the #1698 retention accounting.
    identity_payload["dropped_unresolved"] = dropped
    if supports_counts is not None:
        # Additive only: an old reader never looks the key up, an old state
        # simply lacks it. Counts + short cause strings, never document text.
        identity_payload["supports_counts"] = supports_counts

    # #1645 section A: the bipolar axis's singular contribution is the SUPPORT
    # relation. Its most distinctive structural property — a support cycle
    # (circular authority: A backs B which backs A, no external anchor) — is
    # pure graph theory over the ``supports`` edges: no JVM, no Tweety reasoner.
    # Computing it here (not inside the JVM-bound handler) keeps the insight
    # available wherever the handler does not run.
    # Measured firsthand (E pass 1): without this, a planted cycle was rendered
    # by ``_bipolar_finding`` as two innocuous "appuie" pairs — structurally
    # present in the input, invisible in the prose (anti-théâtre #1019).
    #
    # The import is guarded: ``agents.core.logic.__init__`` eagerly imports the
    # logic agents (propositional/fol/modal) which pull ``TweetyBridge`` →
    # ``import jpype`` at module level. In a jpype-less environment (#1677
    # probe, or jpype genuinely uninstalled) importing the package raises
    # ImportError HERE — which would crash _invoke_bipolar. Degrade the
    # INSIGHT honestly (no cycle, no articulation point computable without the
    # import) rather than the pipeline: the support relation itself — the
    # axis's payload — is computed above and survives.
    # #3544: since the solver's call left the phase, this guard no longer
    # protects a JVM-absent branch but the axis's own two properties.
    try:
        from argumentation_analysis.agents.core.logic.bipolar_insight import (
            detect_support_articulation_points,
            detect_support_cycles,
        )

        support_cycles = detect_support_cycles(supports)
        articulation_points = detect_support_articulation_points(supports)
    except ImportError:
        support_cycles = []
        articulation_points = []

    # #3544 (row 399 of #3533): the SOLVER'S CALL LEAVES THE PHASE.
    #
    # Measured on the recorded states of cycle c30 — the instrument of #4345,
    # ``scripts/panel/bipolar_attacks_census_3544.py``: the phase builds 204
    # attacks between the frame's arguments and 0 of them reach the solver;
    # 0 document of 10 receives one, at or below the bar of 3 the issue set
    # (c29a, measured the same way: 186 built, 0 reaching, 0 of 9). The solver
    # had nothing to decide on any document.
    #
    # The extension it returned was never kept: the payload reached
    # ``_write_bipolar_to_state``, which writes no ``extensions`` field — no
    # field received it, on any run (measured 29/12). What the reader takes
    # from this lens — the support between two passages, and the two
    # structural properties of that relation — never came from the solver: it
    # is computed here, JVM-free, over the recorded ``supports`` edges.
    #
    # So the phase needs no JVM and no handler: the frame, the supports (the
    # translator's own work), the support cycles and the articulation points
    # are all computed without one. The two branches the call needed are gone
    # with it — the JVM-absent honest-absent dict (#1670/#1677) and the
    # fail-loud dict (#1645). There is nothing left to be absent and nothing
    # left to fail; a real error now propagates instead of being caught by a
    # broad ``except`` (the fail-loud half of #1645 is now the default, not a
    # branch).
    output = {
        "framework_type": fw_type,
        "arguments": list(args),
        # The attacks are still built and joined: the state's
        # ``dropped_unresolved`` counts the endpoints the join could not
        # resolve, attacks and supports alike, and the census instrument
        # (#4345) reads that figure as its fidelity control. No solver
        # consumes them any more.
        "attacks": list(attacks),
        # The support relation the translator established (translation needs
        # no JVM). It is the ONLY payload of this axis on the real artefacts,
        # and it is what _write_bipolar_to_state and the #1667 presence
        # channel read from this dict.
        "supports": [[s, t] for s, t in supports],
        # The two structural properties of that relation, computed JVM-free
        # above (#1645 section A and PR2).
        "support_cycles": [list(c) for c in support_cycles],
        "articulation_points": [dict(ap) for ap in articulation_points],
        "statistics": {
            "arguments_count": len(args),
            "attacks_count": len(attacks),
            "supports_count": len(supports),
            # The solver's verdict is not computed — the phase says so rather
            # than leaving a reader to guess what the missing key means.
            "backend": "not-called",
            "solver": "not_called",
            "solver_reason": (
                "no attack reaches the bipolar solver (204 built, 0 reaching, "
                "0 document of 10 on the recorded states of c30); the "
                "extension it returned was dropped by the writer on every "
                "run, and the support relation the reader uses never came "
                "from it (#3544)"
            ),
        },
    }
    # NO ``extensions`` key — deliberately. The honest-absence ledger counts
    # the members of ``extensions`` and falls back to ``supports`` only when
    # the key is ABSENT; an empty list reads as "the framework ran and
    # arbitrated nothing", which files the axis degraded and drops the very
    # sentence the supports earn (#1671, #2844). No list at all is the right
    # record: the solver's verdict was never computed and never kept.
    #
    # #3014: the node identity fields ride every return site, joinable
    # (#3009 parity).
    output.update(identity_payload)
    return output


def _aba_derived_contraries(
    assumptions: List[str],
    rules: List[Dict[str, Any]],
    contrary_atoms: Dict[str, str],
    contrary_sentences: Dict[str, str],
) -> Dict[str, str]:
    """Return contrary sentences whose atoms are reachable by forward closure."""
    reachable = set(assumptions)
    while True:
        heads = {
            rule["head"]
            for rule in rules
            if isinstance(rule.get("head"), str)
            and isinstance(rule.get("body"), list)
            and all(
                isinstance(atom, str) and atom in reachable for atom in rule["body"]
            )
        }
        if heads <= reachable:
            break
        reachable.update(heads)
    return {
        assumption: contrary_sentences[assumption]
        for assumption, atom in contrary_atoms.items()
        if assumption in assumptions
        and assumption in contrary_sentences
        and atom in reachable
    }


async def _invoke_aba(input_text: str, context: Dict[str, Any]) -> Dict[str, Any]:
    """Invoke ABA handler with JVM fallback.

    #3014: the theory's nodes are the units' ``arg_N`` ids (family frame) —
    ids are exactly what a Tweety ``Proposition`` name wants, where free
    prose is not (the ``_pl_atom`` contract). The texts travel as labels:
    the translator seam keeps reading them, its contrary dict translates
    back through the single join, and the contrary SENTENCE stays prose in
    the echoed payload — a label, never a node.
    """
    node_ids, labels, node_by_label, identity_payload = _af_family_frame(
        input_text, context
    )
    # ABA rules come as {head, body} dicts. Shape from the argument graph
    # when upstream provides none (bug family E1b #1168: handler rejected the
    # old string rules ``"a => valid"``). #3014: shaped over the node ids;
    # caller overrides resolve through ``_node_id_for`` — an endpoint that
    # already IS an id passes through (idempotent, R1084 review item 1).
    assumptions, rules = _aba_rules_from_context(node_ids, context)
    # #2850 lot 5 — the assumptions are the first min(3, N) arguments (the
    # open premises under test): the payload says tested de N, never a
    # silent head-slice (#4763's cap).
    identity_payload["assumptions_basis"] = {
        "tested": len(assumptions),
        "of": len(node_ids),
    }
    dropped = len(assumptions)
    assumptions = [
        node_id
        for a in assumptions
        if (node_id := _node_id_for(node_by_label, a)) is not None
    ]
    dropped -= len(assumptions)
    untranslated_rules = rules
    contraries_raw = context.get("contraries")
    semantics = context.get("semantics", "preferred")
    # TR-1 #1419 / FP-17 #1236: when no genuine contraries were supplied, derive
    # them from the real text + extracted arguments (the translation gap). Same
    # honest-absent contract as bipolar: validated against the real inventory,
    # empty result keeps absent_no_translator (anti-théâtre #1019).
    if not contraries_raw:
        try:
            from argumentation_analysis.orchestration.structured_arg_translator import (
                translate_to_aba_contraries,
            )

            outcome = await translate_to_aba_contraries(input_text, labels)
            contraries_raw = outcome.relations
            if contraries_raw:
                context["contraries"] = contraries_raw
            _propagate_structured_arg_cause(
                context, "aba_reasoning", outcome.cause, outcome.error
            )
        except Exception as e:
            logger.warning("ABA translator unavailable (%s); translator_failed.", e)
            _propagate_structured_arg_cause(
                context, "aba_reasoning", "translator_failed", type(e).__name__
            )
    # Key = assumption LABEL → unit id through the single join; value = the
    # defeating SENTENCE — not an inventory member, so it never joins a unit.
    # It rides as prose in the echo (a label) and reaches the theory as a
    # sanitized atom.
    contraries_sentences = {
        asm_id: str(sentence)
        for asm, sentence in (contraries_raw or {}).items()
        if (asm_id := _node_id_for(node_by_label, asm)) is not None
    }
    dropped += len(contraries_raw or {}) - len(contraries_sentences)
    contraries = {
        asm_id: _pl_atom(sentence, prefix="contrary")
        for asm_id, sentence in contraries_sentences.items()
    }
    contrary_by_sentence = {
        sentence: contraries[asm_id]
        for asm_id, sentence in contraries_sentences.items()
    }
    translated_rules: List[Dict[str, Any]] = []
    for rule in untranslated_rules:
        raw_head = rule.get("head")
        head = contrary_by_sentence.get(raw_head) if isinstance(raw_head, str) else None
        if head is None:
            head = _node_id_for(node_by_label, raw_head)
        dropped += head is None
        raw_body = rule.get("body")
        if not isinstance(raw_body, list):
            dropped += 1
            continue
        body = [
            node_id
            for b in raw_body
            if (node_id := _node_id_for(node_by_label, b)) is not None
        ]
        dropped += len(raw_body) - len(body)
        # Never turn an unresolved premise into a fact or a weaker rule.
        if head is not None and len(body) == len(raw_body):
            translated_rules.append({"head": head, "body": body})
    rules = translated_rules
    # #3014 follow-up: every name that resolved to nothing — assumptions,
    # rule heads and bodies, contrary keys — is counted, never dropped
    # silently before the #1698 retention accounting.
    identity_payload["dropped_unresolved"] = dropped

    try:
        from argumentation_analysis.agents.core.logic.aba_handler import ABAHandler

        handler = ABAHandler()
        result = await asyncio.to_thread(
            handler.analyze_aba_framework,
            assumptions,
            rules,
            contraries if contraries else None,
            semantics,
        )
        result.update(identity_payload)
        result["derived_contraries"] = _aba_derived_contraries(
            assumptions, rules, contraries, contraries_sentences
        )
        # The echoed contraries carry the SENTENCES, keyed by unit id — the
        # sidecar reader keeps the prose while the theory kept atoms.
        if contraries_sentences:
            result["contraries"] = dict(contraries_sentences)
        return result
    except Exception as e:
        raise RuntimeError(
            f"ABA reasoning unavailable: JVM/Tweety required ({e}). "
            "Install JVM and ensure Tweety JARs are on the classpath."
        )


async def _invoke_adf(input_text: str, context: Dict[str, Any]) -> Dict[str, Any]:
    """Invoke ADF handler with JVM fallback.

    #3014: the statements are the units' ``arg_N`` ids (family frame) — the
    ``ADFArgument`` names — with the texts travelling as labels. The
    attacked-statement derivation reads attack endpoints through the single
    join, and an override condition that references a peer (``negation:…``)
    resolves the same way, so the override path stays internally consistent.
    """
    node_ids, labels, node_by_label, identity_payload = _af_family_frame(
        input_text, context
    )
    # ADF acceptance conditions map statement → propositional formula string.
    # Shape from the attack graph when upstream provides none. #3014: shaped
    # over the node ids, with the attack endpoints translated BEFORE the
    # shaper reads them (its attacked-set is a membership test against the
    # statements it was handed) — a shallow copy, the caller's context is
    # never mutated.
    shaped_ctx = dict(context)
    shaped_attacks, dropped = _edges_labels_to_ids(
        node_by_label, context.get("attacks") or []
    )
    shaped_ctx["attacks"] = shaped_attacks
    statements, conditions = _adf_conditions_from_context(node_ids, shaped_ctx)
    semantics = context.get("semantics", "grounded")
    # Caller overrides (statements / acceptance_conditions keys) resolve
    # through the single join; an endpoint already an id passes through.
    dropped += len(statements)
    statements = [
        node_id
        for s in statements
        if (node_id := _node_id_for(node_by_label, s)) is not None
    ]
    dropped -= len(statements)

    def _translate_condition(condition: str) -> str:
        if condition.startswith("negation:"):
            other = _node_id_for(node_by_label, condition.split(":", 1)[1])
            if other is not None:
                return f"negation:{other}"
        return condition

    conditions_in = dict(conditions)
    conditions = {
        node_id: _translate_condition(str(cond))
        for s, cond in conditions.items()
        if (node_id := _node_id_for(node_by_label, s)) is not None
    }
    dropped += len(conditions_in) - len(conditions)
    # #3014 follow-up: statements, condition keys and attack endpoints that
    # resolved to nothing are counted, never dropped silently.
    identity_payload["dropped_unresolved"] = dropped

    try:
        from argumentation_analysis.agents.core.logic.adf_handler import ADFHandler

        handler = ADFHandler()  # type: ignore[no-untyped-call]
        result = await asyncio.to_thread(
            handler.analyze_adf, statements, conditions, semantics
        )
        result.update(identity_payload)
        return result
    except Exception as e:
        raise RuntimeError(
            f"ADF reasoning unavailable: JVM/Tweety required ({e}). "
            "Install JVM and ensure Tweety JARs are on the classpath."
        )


def _pl_atom(text: str, prefix: str = "p") -> str:
    """Sanitize free text into a valid propositional-logic atom.

    Tweety's ``PlParser.parseFormula`` rejects atoms containing anything
    outside ``[A-Za-z0-9_]`` (e.g. ``Unknown object teleprompteranecdote``
    when raw corpus text leaked into a belief set / ASPIC rule). Upstream
    pipeline data (extracted arguments, fallacy types) is free-form text —
    it must be reduced to a stable alphanumeric atom before PL parsing.

    The mapping is lossy by design (PL atoms are opaque labels, not
    semantics): we keep up to 24 leading alnum chars of the text, lowercased,
    non-alnum collapsed to ``_``. A short hash suffix disambiguates distinct
    inputs that collapse to the same prefix (avoids false collisions that
    would merge distinct beliefs). Deterministic (no Math.random).
    """
    import re as _re
    import hashlib as _hashlib

    if not text:
        return f"{prefix}_0"
    cleaned = _re.sub(r"[^A-Za-z0-9]+", "_", str(text)).strip("_").lower()[:24]
    if not cleaned:
        cleaned = "x"
    digest = _hashlib.md5(str(text).encode("utf-8")).hexdigest()[:6]
    return f"{prefix}_{cleaned}_{digest}"


def _python_aspic_fallback(
    args: List[str],
    strict: List[str],
    defeasible: List[str],
    fallacies: List[Any],
    context: Dict[str, Any],
    cause: Optional[Exception] = None,
) -> Dict[str, Any]:
    """Fail-loud stub — ASPIC+ analysis requires JVM/Tweety (#1019, RA-8 #1053).

    Previous pure-Python fallback produced synthetic defensibility scores that
    entered state as authentic formal results (anti-theater violation).
    #1826: ``cause`` porte l'échec réel du handler quand il y en a un —
    sans cause (appel direct/tripwire), le message environnemental reste.
    """
    if cause is not None:
        raise RuntimeError(f"ASPIC+ analysis unavailable: {cause}") from cause
    raise RuntimeError(
        "ASPIC+ analysis unavailable: JVM/Tweety required. "
        "Install JVM and ensure Tweety JARs are on the classpath."
    )


async def _invoke_aspic(input_text: str, context: Dict[str, Any]) -> Dict[str, Any]:
    """Invoke ASPIC+ handler with JVM fallback.

    Generates meaningful strict and defeasible rules from the argument structure:
    - Strict rules: factual claims support conclusions
    - Defeasible rules: arguments that may be undermined by fallacies
    """
    # Dung's naming: the frame's first return is the theory's ARGUMENTS list
    # (unit ids) — the #2850 census reads the ``[:4]`` head slice over it
    # below, so the cap stays in the ledger (base renamed with #3014).
    arguments, labels, node_by_label, identity_payload = _af_family_frame(
        input_text, context
    )
    # #3014: the theory's atoms are the units' ``arg_N`` ids when the
    # population minted them — an id IS a valid PL atom (``[A-Za-z0-9_]``),
    # so a rule body citing ``arg_1`` is joinable to the unit by every
    # reader of ``aspic_results``. On the sentence fallback (no ids) every
    # member still goes through ``_pl_atom`` — prose never reaches a
    # ``Proposition`` either way.
    have_ids = identity_payload.get("argument_ids_absent_reason") is None

    def _atom(text: str) -> str:
        if have_ids:
            unit = _node_id_for(node_by_label, text)
            if unit is not None:
                return unit
        return _pl_atom(text, prefix="arg")

    # TR-2 #1425: when the caller supplied no genuine defeasible rules, derive
    # them from the real text + extracted arguments (mirror TR-1 bipolar/ABA).
    # The translator validates each premise→conclusion link against the real
    # argument inventory — rules citing unknown ids are dropped, so an empty
    # result keeps the honest absent_no_translator status (anti-théâtre #1019).
    # Persisting into ``context["defeasible_rules"]`` lets
    # _record_structured_arg_status label the axis "evaluated" via the existing
    # has_genuine_input path. Caller-supplied rules are never overridden, and the
    # honest-absent gate is not modified. #3014: the inventory stays the LABELS
    # (the seam is LLM-facing) and the atomizer maps members to unit ids.
    aspic_counts: Optional[Dict[str, Any]] = None
    if not context.get("defeasible_rules"):
        try:
            from argumentation_analysis.orchestration.structured_arg_translator import (
                translate_to_aspic_rules,
            )

            outcome = await translate_to_aspic_rules(input_text, labels, atomizer=_atom)
            derived_rules = outcome.relations
            if derived_rules:
                context["defeasible_rules"] = derived_rules
            outcome_counts = getattr(outcome, "counts", None)
            if isinstance(outcome_counts, dict):
                aspic_counts = outcome_counts
            _propagate_structured_arg_cause(
                context, "aspic_plus_reasoning", outcome.cause, outcome.error
            )
        except Exception as e:
            logger.warning("ASPIC+ translator unavailable (%s); translator_failed.", e)
            _propagate_structured_arg_cause(
                context, "aspic_plus_reasoning", "translator_failed", type(e).__name__
            )
    if aspic_counts is not None:
        # #4059: additive counts on the phase output and the ASPIC+ state entry.
        identity_payload["aspic_counts"] = aspic_counts

    # Build meaningful rules from upstream data
    fallacy_output = context.get("phase_hierarchical_fallacy_output", {})
    fallacies = (
        fallacy_output.get("fallacies", []) if isinstance(fallacy_output, dict) else []
    )

    # #2850 batch 2 — derived-cap counters (bound when the derived branches
    # below run; the payload guards re-read the same conditions).
    _aspic_targets: List[str] = []
    _aspic_selection = None
    _aspic_claims_total = 0

    strict = context.get("strict_rules")
    if not strict:
        strict = []
        # Strict rules: factual claims support conclusions. The ASPIC handler
        # expects dicts {head, body} with PL-atom heads/bodies (not raw rule
        # strings — the handler builds StrictRule/DefeasibleRule itself).
        # Atoms are sanitized via _pl_atom (Tweety's Proposition rejects
        # non-alphanumeric names).
        extract_output = context.get("phase_extract_output", {})
        claims = (
            extract_output.get("claims", []) if isinstance(extract_output, dict) else []
        )
        # #2850 batch 2 — the derived strict-rule cap speaks: k of N claims
        # on the payload, mirrored by the trace summary line below.
        _aspic_claims_total = len(claims)
        for i, claim in enumerate(claims[:4]):
            text = (
                claim.get("text", str(claim)) if isinstance(claim, dict) else str(claim)
            )
            strict.append(
                {"head": f"supported_{i+1}", "body": [_pl_atom(text, prefix="claim")]}
            )
        # If claims feed into arguments, chain them.
        if len(arguments) >= 2:
            strict.append(
                {"head": "argument_chain", "body": ["supported_1", "supported_2"]}
            )

    defeasible = context.get("defeasible_rules")
    if not defeasible:
        defeasible = []
        # #2850 batch 2 — shape (a) for the defeasible rules: they cite a
        # STRATIFIED selection of the frame's population (slice-A pattern),
        # recorded via record_analysis_coverage("aspic"); the [:4] insertion
        # head survives as the named stateless fallback. Join-safe by
        # construction: the selection draws from the frame's own units, so
        # every body atom is a node id (_node_id_for's idempotent arm) — a
        # selection over the uncapped population could name units beyond the
        # frame's 40-node budget, which _atom would rewrite (identity break).
        # #3903 — the selection goes through the formal lenses' one seam:
        # armed, the speaker's targets among the FRAME's units take the
        # seats first. Still drawn from the frame, so still join-safe.
        # #4064 — ``pillars`` seats claims in the 40-unit frame only (the
        # paid trial moved no other population): under it these four seats
        # keep the unarmed selection, drawn from the frame the arm built.
        _aspic_state = context.get("_state_object")
        _aspic_frame_units = [
            u
            for u in merged_population_units(_aspic_state)
            if str(u.unit_id) in set(arguments)
        ]
        _aspic_arm = getattr(_aspic_state, "formal_priority_armed", "") or ""
        if _aspic_arm == FORMAL_PRIORITY_PILLARS:
            _aspic_arm = FORMAL_PRIORITY_OFF
        _aspic_selection = None
        if (
            _aspic_state is not None
            and _aspic_frame_units
            and hasattr(_aspic_state, "record_analysis_coverage")
        ):
            _aspic_selection = formal_lens_selection(
                _aspic_state,
                _aspic_frame_units,
                4,
                _aspic_arm,
            )
            _aspic_targets = [str(u.unit_id) for u in _aspic_selection.selected]
            _aspic_state.record_analysis_coverage(
                "aspic",
                _aspic_selection.k,
                _aspic_selection.n_total,
                _aspic_selection.bands_covered,
                _aspic_selection.bands_total,
                span=_aspic_selection.span,
                largest_uncovered_stretch=_aspic_selection.largest_uncovered_stretch,
                unit_ids=_aspic_targets,
            )
        else:
            _aspic_targets = arguments[:4]
        for i, arg in enumerate(_aspic_targets):
            defeasible.append(
                {
                    "head": f"plausible_conclusion_{i+1}",
                    "body": [_atom(arg)],
                    "name": f"def_arg_{i+1}",
                }
            )
        # Fallacy-based defeat: a detected fallacy undermines an argument.
        for j, f in enumerate(fallacies[:3]):
            if isinstance(f, dict):
                ft = str(f.get("type", f.get("fallacy_type", "unknown")))
                defeasible.append(
                    {
                        "head": f"undermined_{j+1}",
                        "body": [_pl_atom(ft, prefix="fallacy")],
                        "name": f"defeater_{j+1}",
                    }
                )

    # #1649 case 5 — the WK-undercut lever, wired consumer-side. The counter
    # lane carries the adversarial material (the ASPIC translator is
    # structurally blind to it: its inventory only ever sees the text's own
    # arguments, and the repaired doc_A run proposed 0 undercuts). This reads
    # the producer field ``attacked_component`` — only ``inference`` counters
    # become undercuts (the premise/conclusion emission contracts are not
    # measured; undermine-via-atom is bounded out by #3050). Every
    # non-emission path records its reason on the payload; the absent field
    # says it is absent (on states produced before the producer asked for it).
    # The WK contract is the R1223-measured shape: a defeasible rule named
    # after the attacking unit (the counter's minted atom), head_negated on
    # the TARGET RULE'S NAME, body citing the counter atom — which the
    # leaf-atom derivation below mints as an ordinary premise, so the
    # attacker is derivable (#1678 attacker side).
    _aspic_undercut_reasons: List[str] = []
    _aspic_undercut_decisions: List[Dict[str, str]] = []
    _aspic_undercut_emitted = 0
    _aspic_undercut_considered = 0
    _aspic_counter_output = _resolve_phase_output(
        context, "phase_counter_output", "phase_counter_arguments_output"
    )
    _aspic_counters = _phase_field(_aspic_counter_output, "llm_counter_arguments")
    _aspic_counters = _aspic_counters if isinstance(_aspic_counters, list) else []
    _aspic_undercut_total = len(_aspic_counters)
    _aspic_any_component = any(
        isinstance(c, dict) and "attacked_component" in c for c in _aspic_counters
    )
    if _aspic_counters and not _aspic_any_component:
        _aspic_undercut_reasons.append(
            f"attacked_component absent on all {_aspic_undercut_total} counters "
            "(producer field not requested yet — the wiring awaits it)"
        )
    # The frame's arguments are the units' string ids at runtime (the
    # ``SelectableUnit`` annotation is wider); ``str`` keeps the membership
    # check honest for both.
    _aspic_unit_ids = {str(a) for a in arguments}
    # #1649: the 4-counter cap shipped with the wiring (#3100), when no
    # producer stamped a component — a speculative sample. Documents carry
    # 13 to 65 counters, so it excluded up to 61 of them. The gate below
    # (component, validity, resolved target, existing rule) is the real
    # filter; every counter is considered, and the considered/total counts
    # still disclose the population.
    for _ci, c in enumerate(_aspic_counters):
        if not isinstance(c, dict):
            continue
        # The producer list carries no per-counter id (the id is minted by
        # the state writer); the caller-supplied one is honoured, else the
        # position names the counter in the refusal list.
        _cid = str(c.get("id") or "") or f"#{_ci}"
        _component = c.get("attacked_component")
        if _component != "inference":
            if _component is None and _aspic_any_component:
                _aspic_undercut_reasons.append(
                    f"{_cid}: no attacked_component (producer mixed)"
                )
            elif _component is not None:
                _aspic_undercut_reasons.append(
                    f"{_cid}: attacked_component={_component!r} emits nothing "
                    "in this step (inference only)"
                )
            continue
        _aspic_undercut_considered += 1
        _validation = c.get("validation")
        if not (isinstance(_validation, dict) and _validation.get("is_valid_attack")):
            _aspic_undercut_reasons.append(f"{_cid}: is_valid_attack not truthy")
            continue
        # #1649: read the producer's keys (#2968 stamp); the state-entry
        # keys stay as a fallback for callers that still pass them.
        _target = str(c.get("target_unit_id") or c.get("target_arg_id") or "")
        if _target not in _aspic_unit_ids:
            # The producer records WHY the echo resolved nothing (#2968) —
            # the refusal carries it rather than dropping the evidence.
            _target_reason = str(c.get("target_unresolved_reason") or "")
            _aspic_undercut_reasons.append(
                f"{_cid}: target {_target!r} unresolved among the frame units"
                + (f" ({_target_reason})" if _target_reason else "")
            )
            continue
        _target_rule = next(
            (
                r
                for r in defeasible
                if isinstance(r, dict)
                and r.get("name")
                and not r.get("head_negated")
                and _target in (r.get("body") or [])
            ),
            None,
        )
        if _target_rule is None:
            _aspic_undercut_reasons.append(
                f"{_cid}: target {_target} has no defeasible rule to undercut"
            )
            continue
        # #1649: the atom is named from the counter's TEXT (the producer's
        # ``counter_argument``); a counter with no text has no mintable
        # attacker — named, never minted from an empty string.
        _counter_text = str(c.get("counter_argument") or c.get("counter_content") or "")
        if not _counter_text:
            _aspic_undercut_reasons.append(
                f"{_cid}: no counter text to mint the attacker atom"
            )
            continue
        _counter_atom = _pl_atom(_counter_text, prefix="wk_ca")
        defeasible.append(
            {
                "name": f"wk_{_counter_atom}",
                "head": str(_target_rule["name"]),
                "body": [_counter_atom],
                "head_negated": True,
            }
        )
        _aspic_undercut_decisions.append(
            {
                "counter_id": _cid,
                "counter_atom": _counter_atom,
                "target_unit": _target,
                "target_rule": str(_target_rule["name"]),
            }
        )
        _aspic_undercut_emitted += 1

    axioms_raw = context.get("axioms")
    # Sanitize axioms too (list of proposition names).
    axioms = None
    if axioms_raw:
        axioms = [_pl_atom(a, prefix="ax") for a in axioms_raw if isinstance(a, str)]

    # #1678 (manque 1): no orchestration site writes ``context["axioms"]``, so
    # without derivation the theory has zero ordinary premises → zero derivable
    # argument → ``extensions: [[]]`` (the vacuous-evaluated trap). The natural
    # ordinary premises are the LEAF atoms: body atoms no rule's (non-negated)
    # head produces. Without them as ordinary premises, no rule chain fires.
    # Measured firsthand (coordinator #1678): axioms=None ⇒ 0 argument.
    all_rules = list(strict or []) + list(defeasible or [])
    head_atoms = {
        str(r.get("head"))
        for r in all_rules
        if r.get("head") and not r.get("head_negated")
    }
    body_atoms: set[str] = set()
    for r in all_rules:
        for b in r.get("body", []) or []:
            body_atoms.add(str(b))
    leaf_atoms = sorted(body_atoms - head_atoms)
    if leaf_atoms:
        axioms = list(axioms or []) + leaf_atoms

    try:
        from argumentation_analysis.agents.core.logic.aspic_handler import ASPICHandler

        handler = ASPICHandler()
        result = await asyncio.to_thread(
            handler.analyze_aspic_framework, strict, defeasible, axioms
        )
        result.update(identity_payload)
        # #1649 case 5 — the undercut lever speaks on the payload whatever
        # the emission count: emitted/considered/total, the two-unit anchor
        # per emission, and the reason each non-emitting counter was refused
        # (the absent producer field says it is absent).
        result["aspic_undercut_emitted"] = _aspic_undercut_emitted
        result["aspic_undercut_considered"] = _aspic_undercut_considered
        result["aspic_undercut_total"] = _aspic_undercut_total
        if _aspic_undercut_decisions:
            result["aspic_undercut_decisions"] = _aspic_undercut_decisions
        if _aspic_undercut_reasons:
            result["aspic_undercut_reasons"] = _aspic_undercut_reasons
        # #2850 batch 2 — the derived caps speak (k of N on the payload; a
        # caller who supplied rules carries no derived cap — honest absence).
        # The trace summary is the render surface: deep-synthesis reads
        # analysis_trace for its sections, text_sequence renders it.
        if not context.get("strict_rules"):
            result["aspic_claims_considered"] = min(4, _aspic_claims_total)
            result["aspic_claims_total"] = _aspic_claims_total
        if not context.get("defeasible_rules"):
            result["aspic_units_considered"] = len(_aspic_targets)
            result["aspic_units_total"] = (
                _aspic_selection.n_total
                if _aspic_selection is not None
                else len(arguments)
            )
            result["aspic_fallacies_considered"] = min(3, len(fallacies))
            result["aspic_fallacies_total"] = len(fallacies)
        _aspic_trace_state = context.get("_state_object")
        if _aspic_trace_state is not None and hasattr(
            _aspic_trace_state, "add_trace_entry"
        ):
            _aspic_disclosures = []
            if "aspic_claims_total" in result:
                _aspic_disclosures.append(
                    f"{result['aspic_claims_considered']} de "
                    f"{result['aspic_claims_total']} claims en règles strictes"
                )
            if "aspic_units_total" in result:
                _aspic_disclosures.append(
                    f"{result['aspic_units_considered']} de "
                    f"{result['aspic_units_total']} unités en règles déféasibles "
                    "(sélection stratifiée)"
                )
            if "aspic_fallacies_total" in result:
                _aspic_disclosures.append(
                    f"{result['aspic_fallacies_considered']} de "
                    f"{result['aspic_fallacies_total']} sophismes en défeaters"
                )
            if result.get("aspic_undercut_total"):
                _aspic_disclosures.append(
                    f"{result['aspic_undercut_emitted']} undercut WK émis "
                    f"({result['aspic_undercut_considered']} de "
                    f"{result['aspic_undercut_total']} contre-arguments)"
                )
            if _aspic_disclosures:
                _aspic_trace_reacts = ["extract", "hierarchical_fallacy"]
                if result.get("aspic_undercut_total"):
                    # #1649: the undercuts were read from the counter phase's
                    # output — the trace names the input that fed them.
                    _aspic_trace_reacts.append("counter_arguments")
                _aspic_trace_state.add_trace_entry(
                    phase="aspic",
                    agent="ASPICHandler",
                    reacts_to=_aspic_trace_reacts,
                    summary=(
                        "Réseau ASPIC+ évalué — " + " ; ".join(_aspic_disclosures)
                    ),
                )
        return result
    except Exception as e:
        logger.info(f"ASPIC+ handler failed ({e}); failing loud with the cause (#1826)")
        return _python_aspic_fallback(
            arguments, strict, defeasible, fallacies, context, cause=e
        )


# #3088 item 4 — the Tweety handler's belief count is bounded BY NAME. Measured
# ladder on this call's own shape (N positive unit beliefs + one new belief,
# fresh JVM, -Xms256m -Xmx2048m): 8 beliefs -> 0.01 s, 16 -> 2.76 s,
# 24 -> java.lang.OutOfMemoryError after 112 s. Above the measured-safe count
# the handler is not called at all: it would OOM the JVM the other phases share
# (measured, unwrapped) or burn the phase's 180 s budget (the wrapped runs). The
# refusal names the bound and its measurement; the axis's insight — computed
# JVM-free — is unaffected.
_HANDLER_MAX_BELIEFS = 16
_HANDLER_BOUND_MEASUREMENT = (
    "fresh JVM, -Xms256m -Xmx2048m: 8 beliefs -> 0.01 s, 16 -> 2.76 s, "
    "24 -> java.lang.OutOfMemoryError after 112 s"
)


async def _invoke_belief_revision(
    input_text: str, context: Dict[str, Any]
) -> Dict[str, Any]:
    """Invoke belief revision — revise beliefs based on counter-arguments and fallacies.

    Uses upstream counter-arguments or fallacy detections as new evidence that
    forces actual revision of the original belief set.

    #1646: the axis's singular insight is the **minimal retraction** — the
    smallest set of beliefs whose removal restores consistency (a minimum
    correction subset). It is a global cardinality property no other component
    computes (PL says UNSAT but not what to give up; the Tweety-bound handler
    below runs the Levi expansion, not a distance-based retraction). So it is
    computed HERE as a pure SAT enumeration over the belief base (mirroring the
    bipolar insight wiring, #1645) and attached to the result on BOTH the JVM-up
    and the honest-degraded paths — a structural insight that lives only inside
    the JVM-bound handler dies on the degraded path where the handler never runs
    (#1670/#1677).

    #3014 — the belief base is the merged population's units (see
    :func:`_af_family_frame`): the insight's retraction options name ``arg_N``
    ids (joinable to the units, the texts travelling as
    ``argument_labels`` — the Act III reader resolves them for the prose), and
    a caller ``belief_set`` (free text, caller data) still feeds the handler
    verbatim. The fallacy targets index the population positions, so a target
    naming a unit beyond the extraction window resolves now (it was out of
    range against the window's length and silently dropped).
    """
    node_ids, labels, node_by_label, identity_payload = _af_family_frame(
        input_text, context
    )
    args = node_ids
    # #3014: the belief base is the population — the fallback list IS the
    # unit ids; a caller ``belief_set`` entry that names a unit by its text
    # resolves to the unit's id (the family's single join), so the handler's
    # atoms and the echoed ``original`` join back to the units.
    raw_beliefs = context.get("belief_set") or args
    beliefs = [
        (_node_id_for(node_by_label, b) or b) if isinstance(b, str) else b
        for b in raw_beliefs
    ]
    # #4303: the distance-based revision is withdrawn — the handler refuses
    # that name by name, with the reason. The default asks for the operator
    # that actually runs, so the state names it truthfully.
    method = context.get("revision_method", "levi")

    # Upstream fallacies — read once: they drive both the Levi ``new_belief`` and
    # the belief-base construction (a fallacy negates its target, #1646 incr 2).
    fallacy_output = context.get("phase_hierarchical_fallacy_output", {})
    fallacies = (
        fallacy_output.get("fallacies", []) if isinstance(fallacy_output, dict) else []
    )

    # Derive new_belief from upstream counter-arguments or fallacies (not from args!)
    new_belief = context.get("new_belief")
    if not new_belief:
        # Try counter-argument output
        ca_output = context.get("phase_counter_output", {})
        if isinstance(ca_output, dict):
            llm_ca = ca_output.get("llm_counter_argument", {})
            if isinstance(llm_ca, dict) and llm_ca.get("counter_argument"):
                # #2968: negate the OFFERED target text (the unit the
                # validated id names), never the free-text echo — measured,
                # the revised belief was NOT(1).
                negated = str(
                    llm_ca.get("target_text")
                    or llm_ca.get("target_argument")
                    or "unknown"
                )[:60]
                new_belief = f"NOT({negated})"

        # Try fallacy output — a detected fallacy undermines a belief
        if not new_belief and fallacies and isinstance(fallacies[0], dict):
            ft = fallacies[0].get("type", fallacies[0].get("fallacy_type", ""))
            new_belief = f"Fallacy detected: {ft} — undermines argument credibility"

        # Last resort: generate a revision-triggering belief
        if not new_belief:
            new_belief = "New evidence contradicts one of the original claims"

    # #1646 incr 3: build a genuinely-inconsistent belief base (each fallacy
    # negates its target) and compute the minimal retraction JVM-free. The import
    # is guarded: ``agents.core.logic.__init__`` eagerly imports the logic agents
    # → ``TweetyBridge`` → bare ``import jpype`` (#1697). In a jpype-less env
    # (the #1677 probe, or jpype genuinely absent) the package import raises
    # ImportError HERE — degrade the INSIGHT honestly (no minimal retraction
    # computable), not the pipeline. Mirrors the guarded import in _invoke_bipolar
    # (l.3600). ``minimal_retractions`` itself imports pysat lazily, so a missing
    # pysat degrades the same way.
    negated_indices: List[int] = []
    for f in fallacies:
        if not isinstance(f, dict):
            continue
        idx = _resolve_target_argument_index(_read_fallacy_target(f), len(args))
        if idx is not None:
            negated_indices.append(idx)
    # One negation clause per targeted belief (build_belief_base dedups too, but
    # resolving once here keeps the count honest for logging).
    negated_indices = sorted(set(negated_indices))

    minimal_retraction: Optional[Dict[str, Any]] = None
    try:
        from argumentation_analysis.agents.core.logic.belief_revision_insight import (
            build_belief_base,
            minimal_retractions,
            shape_minimal_retraction,
        )

        base, names = build_belief_base(args, negated_indices)
        # #3088: the search decomposes the base into connected components, so the
        # 40-unit population costs one sweep per clash pair and returns the exact
        # cardinality and multiplicity (2**n) instead of exhausting the flat
        # sweep's subset budget at k=8 (~36 s, then a bare -1).
        retraction = minimal_retractions(base)
        # Named labels + capped stored options + exact options_total (B-2
        # multiplicity), shared shaping with the conversational producer. A
        # refusal keeps its name and measured reason in the entry (#3088 item 4).
        minimal_retraction = shape_minimal_retraction(retraction, names)
    except ImportError:
        # logic/__init__ cascade (#1697) OR missing pysat: the insight is
        # unavailable, not the phase. cardinality -1 → the reader produces
        # nothing (honest), the pipeline continues.
        minimal_retraction = {
            "cardinality": -1,
            "options": [],
            "base_size": 0,
            "touched_count": 0,
            "degraded": True,
        }

    # #1646: resolve the JVM state ONCE, before the try (mirrors _invoke_bipolar
    # l.3627). ``jvm_setup`` imports jpype at module level, so in a jpype-less env
    # the import raises ImportError HERE — treat as "JVM not available" so the
    # handler import below raises into the except and the honest-absent branch
    # fires (the insight still reaches the state).
    try:
        from argumentation_analysis.core.jvm_setup import is_jvm_started

        jvm_up = is_jvm_started()
    except ImportError:
        jvm_up = False

    try:
        from argumentation_analysis.agents.core.logic.belief_revision_handler import (
            BeliefRevisionHandler,
        )

        # Sanitize free-form beliefs/new_belief into valid PL atoms.
        # Upstream data (caller belief sets, fallacy types, LLM
        # counter-arguments) is free text — Tweety's PlParser rejects
        # non-alphanumeric atoms (ParserException: Unknown object ...).
        # #3014: a belief that IS a node id passes through untouched (a unit
        # id is a valid PL atom and the echo stays joinable — ``_pl_atom``
        # would rewrite it to a prefixed, hashed atom); free text still
        # reduces to a stable atom.
        node_id_set = set(args)
        safe_beliefs = [
            b if b in node_id_set else _pl_atom(b)
            for b in beliefs
            if b and isinstance(b, str)
        ]
        safe_new_belief = _pl_atom(new_belief, prefix="n")
        if not safe_beliefs:
            safe_beliefs = [_pl_atom("initial_belief", prefix="b")]

        # #3088 item 4 — the handler's belief count is bounded BY NAME before the
        # call (see ``_HANDLER_MAX_BELIEFS``). Above the measured-safe count the
        # kernel revision OOMs the shared JVM, or spends the phase's whole 180 s
        # budget on the wrapped runs. Refusing here keeps the axis's insight —
        # computed JVM-free above — and states the bound and its measurement,
        # instead of dying silently or freezing. ``revised`` stays [] (tri-state:
        # not computed).
        if len(safe_beliefs) > _HANDLER_MAX_BELIEFS:
            refused = {
                "method": method,
                "original": list(beliefs) if isinstance(beliefs, list) else [],
                "new_belief": new_belief,
                "revised": [],  # tri-state: not computed (the bound refused it)
                "statistics": {
                    "handler": "BeliefRevisionHandler",
                    "backend": "bound-refused",
                    "bound": f"beliefs <= {_HANDLER_MAX_BELIEFS}",
                    "measured": _HANDLER_BOUND_MEASUREMENT,
                },
                "minimal_retraction": minimal_retraction,
                "degraded": True,
                "absent_reason": "handler_size_bound",
                "message": (
                    f"belief revision refused by name: {len(safe_beliefs)} beliefs "
                    f"exceed the measured-safe handler bound of "
                    f"{_HANDLER_MAX_BELIEFS} — the Tweety kernel revision needs "
                    "more heap and time than the shared JVM can give at that size"
                ),
            }
            # #3014: every return site carries the node identity fields.
            refused.update(identity_payload)
            return refused

        handler = BeliefRevisionHandler()  # type: ignore[no-untyped-call]
        result = await asyncio.to_thread(
            handler.revise, safe_beliefs, safe_new_belief, method
        )
        if isinstance(result, dict):
            result["minimal_retraction"] = minimal_retraction
            # #3014: every return site carries the node identity fields.
            result.update(identity_payload)
        return result
    except Exception as e:
        # Three states, never two (mirrors _invoke_bipolar l.3646-3702). JVM
        # absent ⇒ honest-absent: the phase continues degraded and the
        # minimal-retraction insight (computed JVM-free above) still reaches the
        # state and the reader. Handler/analysis failure WITH the JVM up ⇒ fail
        # loud with the real cause (preserved via ``from e``), never relabeled
        # as an environment gap. Anti-pendule: do NOT swap the raise for a silent
        # ``return {}`` — that would trade this defect for its mirror (#1019).
        #
        # NB: this adds an honest-absent branch to a handler that previously
        # raised unconditionally — #1646's architecture lesson (R779, mirror
        # #1645/#1670) requires the insight to survive the degraded path. The
        # ``logic/__init__`` jpype cascade itself stays tracked in #1697.
        if not jvm_up:
            logger.warning(
                "Belief revision unavailable: JVM not started (honest-absent, "
                "the phase continues degraded; minimal-retraction insight still "
                "computed). Underlying signal: %s",
                e,
            )
            degraded = {
                "method": method,
                "original": list(beliefs) if isinstance(beliefs, list) else [],
                "new_belief": new_belief,
                "revised": [],  # tri-state: not computed under Levi (JVM absent)
                "statistics": {
                    "handler": "BeliefRevisionHandler",
                    "backend": "jvm-unavailable",
                },
                "minimal_retraction": minimal_retraction,
                "degraded": True,
                "absent_reason": "jvm_not_started",
                "message": (
                    "belief revision unavailable: JVM not started (honest-absent)"
                ),
                "error": f"{type(e).__name__}: {e}",
            }
            # #3014: the degraded return is joinable too — every return site
            # carries the node identity fields (bipolar parity, #3009).
            degraded.update(identity_payload)
            return degraded
        raise RuntimeError(
            f"Belief revision ({method}) failed with JVM up: "
            f"{type(e).__name__}: {e}"
        ) from e


async def _invoke_probabilistic(
    input_text: str, context: Dict[str, Any]
) -> Dict[str, Any]:
    """Invoke probabilistic argumentation handler with JVM fallback.

    #3014 — the frame's nodes are the merged population's unit ids (see
    :func:`_af_family_frame`): the ``acceptance_probabilities`` the export
    reports are keyed by ``arg_N``, joinable to the units, with the texts
    travelling as ``argument_labels``.
    """
    node_ids, labels, node_by_label, identity_payload = _af_family_frame(
        input_text, context
    )
    args = node_ids
    # #1698: id-validated attacks derived from the text, no synthetic
    # fallback. #3014: the derivation reads TEXTS; the returned edges
    # translate back to node ids exactly (never a prefix join).
    text_edges = context.get("attacks") or await _derive_dung_attacks(
        input_text, labels, context, capability="probabilistic_argumentation"
    )
    attacks, dropped = _edges_labels_to_ids(node_by_label, text_edges)
    # Probabilities are keyed by argument NAME — translate resolvable keys to
    # node ids; a key that joins no node is dropped, never guessed onto one.
    # R1084 review item 1: the join goes through ``_node_id_for``, the family's
    # single label→id resolver (stripped on both sides). #3014 follow-up: the
    # dropped keys are counted — an empty table after resolution (count > 0)
    # stays distinguishable from "no keys given" (count 0, 0.5 defaults).
    probs_in = context.get("probabilities")
    if isinstance(probs_in, dict) and probs_in:
        probs = {
            node_id: v
            for k, v in probs_in.items()
            if (node_id := _node_id_for(node_by_label, k)) is not None
        }
        dropped += len(probs_in) - len(probs)
        probabilities_source = "caller"
    else:
        probs = {node_id: 0.5 for node_id in args}
        probabilities_source = "default_0.5"
    identity_payload["dropped_unresolved"] = dropped
    # #3096 item 3 — the 40 uniform 0.5 values measured on the Claude pass
    # were THESE defaults: no phase ever supplies ``context["probabilities"]``,
    # so the axis renders model-looking numbers nobody estimated. The source
    # is now named in the state entry and available to the render — defaults
    # stay honest (the semantics need a prior), they just stop impersonating
    # an estimate.
    identity_payload["probabilities_source"] = probabilities_source

    try:
        from argumentation_analysis.agents.core.logic.probabilistic_handler import (
            ProbabilisticHandler,
        )

        handler = ProbabilisticHandler()  # type: ignore[no-untyped-call]
        output = await asyncio.to_thread(
            handler.analyze_probabilistic_framework, args, attacks, probs
        )
        output.update(identity_payload)
        return output
    except Exception as e:
        raise RuntimeError(
            f"Probabilistic argumentation unavailable: JVM/Tweety required ({e}). "
            "Install JVM and ensure Tweety JARs are on the classpath."
        )


async def _invoke_dialogue(input_text: str, context: Dict[str, Any]) -> Dict[str, Any]:
    """Invoke dialogue protocol handler with JVM fallback.

    Organizes arguments into proponent/opponent positions using upstream data:
    - Counter-arguments become opponent moves
    - Original arguments become proponent moves

    #3014 — the proponent's position is the merged population's unit ids (see
    :func:`_af_family_frame`); the opponent's counters stay texts (they are
    not population units). Every edge endpoint resolves through the family's
    join when it names a unit and is kept verbatim otherwise
    (:func:`_dialogue_edges`); the topic follows the same rule so the
    membership check that decides ``accepted`` keeps its meaning across the
    keying change. The texts travel as ``argument_labels``.
    """
    node_ids, labels, node_by_label, identity_payload = _af_family_frame(
        input_text, context
    )
    args = node_ids

    # Use counter-arguments as opponent position if available
    ca_output = context.get("phase_counter_output", {})
    ca_list: List[str] = []
    cas: List[Any] = []
    if isinstance(ca_output, dict):
        raw_cas = ca_output.get("llm_counter_arguments", [])
        if isinstance(raw_cas, list):
            for ca in raw_cas:
                if isinstance(ca, dict) and ca.get("counter_argument"):
                    cas.append(ca)
                    ca_list.append(str(ca.get("counter_argument"))[:100])

    if ca_list:
        pro_args = context.get("proponent_args") or args
        opp_args = context.get("opponent_args") or ca_list
        # #3014: the generators are text-consuming seams — they read the
        # LABELS (the counter branch of _generate_attacks_from_args matches
        # texts, _counter_edges grounds the unit as a text member); the edges
        # they return translate back to node ids below.
        pro_attacks = context.get("proponent_attacks") or _generate_attacks_from_args(
            labels, context
        )
        # #2968: an opponent edge names BOTH endpoints exactly as the
        # dialogue's lists carry them — the counter attacking the unit its
        # validated id names. The old call resolved fallacy ``arg_N`` ids
        # against the counter texts themselves (measured: 27 of 27 edges
        # linked a fallacy to the wrong counter) and prefixed sources with
        # "CA: ", which the handler's membership filter then dropped.
        opp_attacks = context.get("opponent_attacks") or _counter_edges(
            cas, labels, context
        )
    else:
        mid = max(1, len(args) // 2)
        pro_args = context.get("proponent_args") or args[:mid]
        opp_args = context.get("opponent_args") or args[mid:]
        # The halves are positionally aligned between ids and labels (the
        # frame guarantees it), so each seam reads ITS half of the labels.
        pro_attacks = context.get("proponent_attacks") or _generate_attacks_from_args(
            labels[:mid], context
        )
        opp_attacks = context.get("opponent_attacks") or _generate_attacks_from_args(
            labels[mid:], context
        )
    # #3014: caller-provided or generated, every edge resolves-or-keeps its
    # endpoints; the topic follows the same rule (an accepted topic names a
    # member, and the members are ids now).
    pro_attacks = _dialogue_edges(node_by_label, pro_attacks)
    opp_attacks = _dialogue_edges(node_by_label, opp_attacks)
    topic = _dialogue_endpoint(node_by_label, context.get("topic", input_text[:200]))

    try:
        from argumentation_analysis.agents.core.logic.dialogue_handler import (
            DialogueHandler,
        )

        handler = DialogueHandler()  # type: ignore[no-untyped-call]
        output = await asyncio.to_thread(
            handler.execute_dialogue,
            pro_args,
            pro_attacks,
            opp_args,
            opp_attacks,
            topic,
        )
        # #3014: the result's members (grounded_extension, trace, merged
        # framework) are unit ids where they name units — the labels ride
        # along for the reader.
        output.update(identity_payload)
        return output
    except Exception as e:
        raise RuntimeError(
            f"Dialogue protocol unavailable: JVM/Tweety required ({e}). "
            "Install JVM and ensure Tweety JARs are on the classpath."
        )


async def _invoke_dl(input_text: str, context: Dict[str, Any]) -> Dict[str, Any]:
    """Invoke Description Logic handler (#86) with JVM fallback.

    #2970: an empty KB (0 TBox axioms, 0 ABox assertions) is vacuously
    consistent — that is a fact about the empty set, not a verdict on the
    document, yet the 06/10 doc_A run counted it as ``fol_1.consistent=True``
    in ``overall_validity``. No verdict without an understood input (#1774):
    an empty ontology is not evaluated, never positively consistent.
    """
    tbox = context.get("tbox", [])
    abox_concepts = context.get("abox_concepts", [])
    abox_roles = context.get("abox_roles", [])
    if not tbox and not abox_concepts and not abox_roles:
        return {
            "consistent": None,
            "message": (
                "Not evaluated — empty knowledge base (a vacuous consistency "
                "is not a verdict on the document, #2970)."
            ),
            "tbox_size": 0,
            "abox_size": 0,
            "input_ontology": {
                "tbox": [],
                "abox_concepts": [],
                "abox_roles": [],
            },
            "status": "not_evaluated",
            "statistics": {"handler": "DLHandler", "reasoner": "NaiveDlReasoner"},
        }

    try:
        from argumentation_analysis.agents.core.logic.dl_handler import DLHandler
        from argumentation_analysis.agents.core.logic.tweety_initializer import (
            ready_initializer,
        )

        initializer = ready_initializer()
        handler = DLHandler(initializer)
        kb = await asyncio.to_thread(
            handler.create_knowledge_base, tbox, abox_concepts, abox_roles
        )
        consistent, msg = await asyncio.to_thread(handler.is_consistent, kb)
        return {
            "consistent": consistent,
            "message": msg,
            "tbox_size": len(tbox),
            "abox_size": len(abox_concepts) + len(abox_roles),
            # #1693: carry the INPUT ontology the reasoner worked over, named
            # as provenance (these are context entries, not reasoner output —
            # _write_dl_to_state attaches them as a formalism_specific sidecar
            # so a reader can distinguish "the reasoner produced this" from
            # "this was handed to the reasoner", anti-#1019). The lists are
            # source-derived (NL→DL translation of claim text) and scrubbed on
            # export via sanitize_state pass 5f.
            "input_ontology": {
                "tbox": list(tbox),
                "abox_concepts": list(abox_concepts),
                "abox_roles": list(abox_roles),
            },
            "statistics": {"handler": "DLHandler", "reasoner": "NaiveDlReasoner"},
        }
    except Exception as e:
        raise RuntimeError(
            f"Description Logic unavailable: JVM/Tweety required ({e}). "
            "Install JVM and ensure Tweety JARs are on the classpath."
        )


async def _invoke_cl(input_text: str, context: Dict[str, Any]) -> Dict[str, Any]:
    """Invoke Conditional Logic handler (#86) with JVM fallback.

    #2970: the no-query branch used to return ``entailed=True`` ("No query
    specified — KB constructed.") — a fabricated positive verdict the writer
    projected as ``pl_2.satisfiable=True`` and formal synthesis counted on
    the 06/10 doc_A run. A KB construction with nothing asked decides
    nothing (#1774): not evaluated, never True.
    """
    conditionals = context.get("conditionals", [])
    query_conclusion = context.get("query_conclusion")
    query_premise = context.get("query_premise")

    try:
        from argumentation_analysis.agents.core.logic.cl_handler import CLHandler
        from argumentation_analysis.agents.core.logic.tweety_initializer import (
            ready_initializer,
        )

        initializer = ready_initializer()
        handler = CLHandler(initializer)
        kb = await asyncio.to_thread(handler.create_knowledge_base, conditionals)
        if query_conclusion:
            entailed, msg = await asyncio.to_thread(
                handler.query, kb, query_conclusion, query_premise
            )
        else:
            entailed, msg = None, (
                "Not evaluated — no query specified (KB constructed, #2970)."
            )
        result = {
            "entailed": entailed,
            "message": msg,
            "num_conditionals": len(conditionals),
            # #1693: carry the INPUT conditionals the reasoner worked over,
            # named as provenance (context entry, not reasoner output — see
            # the DL sibling above). Source-derived (NL→CL translation) and
            # scrubbed on export via sanitize_state pass 5f.
            "input_conditionals": list(conditionals),
            "statistics": {"handler": "CLHandler", "reasoner": "SimpleCReasoner"},
        }
        if not query_conclusion:
            result["status"] = "not_evaluated"
        return result
    except Exception as e:
        raise RuntimeError(
            f"Conditional Logic unavailable: JVM/Tweety required ({e}). "
            "Install JVM and ensure Tweety JARs are on the classpath."
        )


async def _invoke_sat(input_text: str, context: Dict[str, Any]) -> Dict[str, Any]:
    """Invoke SAT solver handler (#86)."""
    from argumentation_analysis.agents.core.logic.sat_handler import SATHandler

    formulas = context.get("formulas", [input_text] if input_text else [])
    mode = context.get("sat_mode", "solve")  # solve, maxsat, mus
    try:
        handler = SATHandler(context.get("solver", "cadical195"))
    except RuntimeError as exc:
        # PySAT (python-sat) is an OPTIONAL backend and is not provisioned in
        # every environment — e.g. the CI env provisions via environment.yml,
        # which does not list python-sat (it is absent from both environment.yml
        # and requirements.txt). SATHandler.__init__ fails loud with a
        # RuntimeError when PYSAT_AVAILABLE is False (#1019). Surface that gap
        # as a structured degraded result at the orchestration boundary —
        # honest-degraded, not a raw crash — mirroring the MUS branch below and
        # every other _invoke_* on solver-absence. The test contract
        # (test_sat_solve / test_sat_mus_mode) anticipates ``error`` / ``mode``
        # keys, never an exception escaping the boundary. Same outlier class as
        # the MUS wrap landed in #1360, one level up (construction, not call).
        logger.warning("SAT backend unavailable (PySAT not installed): %s", exc)
        return {
            "mode": mode,
            "satisfiable": None,
            "model": None,
            "mus_count": 0,
            "error": str(exc),
            "statistics": {"handler": "SATHandler", "backend": "pysat-unavailable"},
        }
    if mode == "mus":
        try:
            mus_list = await asyncio.to_thread(handler.find_mus, formulas)
        except RuntimeError as exc:
            # MUS extraction requires z3-solver (MARCO). z3 is an OPTIONAL
            # backend and may be absent from the environment; SATHandler.find_mus
            # fails loud with a RuntimeError in that case. Surface the gap as a
            # structured degraded result rather than letting the exception escape
            # the orchestration boundary — honest-degraded, not silent, and not a
            # raw crash either (#1019). Every other _invoke_* callable returns a
            # dict on solver-absence; the MUS branch was the outlier.
            logger.warning("SAT MUS mode unavailable: %s", exc)
            return {
                "mode": "mus",
                "mus_count": 0,
                "mus_subsets": [],
                "error": str(exc),
                "statistics": {"handler": "SATHandler", "backend": "Z3-MARCO"},
            }
        return {
            "mode": "mus",
            "mus_count": len(mus_list),
            "mus_subsets": mus_list,
            "statistics": {"handler": "SATHandler", "backend": "Z3-MARCO"},
        }
    is_sat, model, stats = await asyncio.to_thread(handler.solve_formulas, formulas)
    # FP-20 #1244: opt-in multi-backend comparison (PySAT ×6 + Sat4j + SimplePlReasoner).
    # ADDITIVE — only runs when caller passes context["compare_backends"], leaving the
    # default single-solver path untouched. Surfaces every backend's verdict + timing +
    # agreement flag; disagreement is never silently reconciled (#1019, mandate R468).
    sat_backend_comparison: Optional[Dict[str, Any]] = None
    if context.get("compare_backends"):
        try:
            from argumentation_analysis.agents.core.logic.sat_handler import (
                compare_pl_backends,
            )

            sat_backend_comparison = await compare_pl_backends(formulas)
            logger.info(
                "SAT backend comparison: agreement=%s, decided=%s",
                sat_backend_comparison.get("agreement"),
                list(sat_backend_comparison.get("decided", {}).keys()),
            )
            for _dis in sat_backend_comparison.get("disagreement", []):
                logger.warning("SAT backend %s", _dis)
        except Exception as _cmp_err:
            logger.warning(f"SAT backend comparison skipped ({_cmp_err}).")
    result: Dict[str, Any] = {
        "satisfiable": is_sat,
        "model": model,
        "statistics": stats,
    }
    if sat_backend_comparison is not None:
        result["sat_backend_comparison"] = sat_backend_comparison
    return result


# --- SetAF / Weighted AF / Social AF invoke functions (#87) ---


async def _invoke_setaf(input_text: str, context: Dict[str, Any]) -> Dict[str, Any]:
    """Invoke Set Argumentation Framework handler (#87) with JVM fallback.

    #3014 — the frame's nodes are the merged population's unit ids (see
    :func:`_af_family_frame`): the ``set_attacks`` sidecar the Act III
    projector reads is keyed by ``arg_N``, joinable to the units, with the
    texts travelling as ``argument_labels``. Before #3014 the nodes came
    from the extraction window alone, named by text.
    """
    node_ids, labels, node_by_label, identity_payload = _af_family_frame(
        input_text, context
    )
    args = node_ids
    # Genuine SetAF joint-attacks: if the caller did not supply them, try to
    # derive them from the text (validated by id). Never overrides a caller's
    # explicit set; empty/failed derivation leaves the key unset so the handler
    # honestly falls back to auto-shaped pairwise attacks.
    # #3014: the translator reads TEXTS (its inventory is LLM-facing) — the
    # returned relations reference labels and translate back to node ids
    # below, exactly (same in-memory pairs, never a prefix join).
    if not context.get("set_attacks"):
        try:
            from argumentation_analysis.orchestration.structured_arg_translator import (
                translate_to_setaf_attacks,
            )

            outcome = await translate_to_setaf_attacks(input_text, labels)
            derived_attacks = outcome.relations
            if derived_attacks:
                context["set_attacks"] = derived_attacks
            _propagate_structured_arg_cause(
                context, "setaf_reasoning", outcome.cause, outcome.error
            )
        except Exception as e:
            logger.warning("SetAF translator unavailable (%s); translator_failed.", e)
            _propagate_structured_arg_cause(
                context, "setaf_reasoning", "translator_failed", type(e).__name__
            )
    # SetAF attacks come as {attackers, target} dicts. Upstream may provide
    # them directly, else shape from the canonical pairwise attack graph.
    # #3014: whichever way they arrived, their members reference argument
    # names — translate to node ids; an entry whose target resolves to no
    # node or whose attackers all resolve to nothing joins nothing and is
    # dropped (deterministic first-label match).
    raw_attacks = context.get("set_attacks")
    dropped = 0
    if (
        isinstance(raw_attacks, list)
        and raw_attacks
        and isinstance(raw_attacks[0], dict)
    ):
        attacks = []
        for entry in raw_attacks:
            if not isinstance(entry, dict):
                continue
            target = _node_id_for(node_by_label, entry.get("target"))
            dropped += target is None
            attackers = []
            for a in entry.get("attackers") or []:
                node_id = _node_id_for(node_by_label, a)
                if node_id is not None:
                    attackers.append(node_id)
                else:
                    dropped += 1
            if target is not None and attackers:
                attacks.append({"attackers": attackers, "target": target})
    elif _structured_arg_cause(context, "setaf_reasoning") == "no_genuine_relations":
        # #1629 soustraction: the translator arbitrated and found NO genuine
        # joint attacks in the source — an analytical result, not a failure
        # (it is correct on 2/3 corpus). Do NOT fall back to synthetic
        # _generate_attacks_from_args pairs: that fabricated edges whose
        # endpoints were never inventory members, so the handler dropped 100%
        # of them while the producer echoed the input as a result (#1698).
        # Fabricating nothing is the honest input to a "nothing to attack"
        # graph. (Dung/social have no translator covering naked attacks and
        # stay out of this scope.)
        attacks = []
    else:
        pairs = context.get("attacks") or _generate_attacks_from_args(labels, context)
        edges, dropped = _edges_labels_to_ids(node_by_label, pairs)
        attacks = _setaf_attacks_from_pairs(edges)
    # #3014 follow-up: targets, attacker names and edge endpoints that
    # resolved to nothing are counted, never dropped silently.
    identity_payload["dropped_unresolved"] = dropped
    semantics = context.get("semantics", "grounded")

    try:
        from argumentation_analysis.agents.core.logic.setaf_handler import SetAFHandler
        from argumentation_analysis.agents.core.logic.tweety_initializer import (
            ready_initializer,
        )

        initializer = ready_initializer()
        handler = SetAFHandler(initializer)
        output = await asyncio.to_thread(
            handler.analyze_setaf, args, attacks, semantics
        )
        # #1698: the handler echoes the INPUT attacks; make the echo honest.
        output = _annotate_attack_retention(
            output,
            args,
            attacks,
            framework_name=f"setaf_{semantics}",
            state=context.get("_state_object"),
        )
        output.update(identity_payload)
        return output
    except Exception as e:
        raise RuntimeError(
            f"SetAF analysis unavailable: JVM/Tweety required ({e}). "
            "Install JVM and ensure Tweety JARs are on the classpath."
        )


async def _invoke_weighted(input_text: str, context: Dict[str, Any]) -> Dict[str, Any]:
    """Invoke Weighted AF handler (#87) with JVM fallback.

    #3014 — the frame's nodes are the merged population's unit ids (see
    :func:`_af_family_frame`): the ``attack_weights`` sidecar the Act III
    projector reads is keyed by ``arg_N``, joinable to the units, with the
    texts travelling as ``argument_labels``. Before #3014 the nodes came
    from the extraction window alone, named by text.
    """
    node_ids, labels, node_by_label, identity_payload = _af_family_frame(
        input_text, context
    )
    args = node_ids
    # Genuine weighted attacks: if the caller did not supply them, try to
    # derive them from the text (validated by id). Never overrides a caller's
    # explicit set; empty/failed derivation leaves the key unset so the handler
    # honestly falls back to auto-shaped pairwise attacks with neutral weight.
    # #3014: the translator reads TEXTS (its inventory is LLM-facing) — the
    # returned triples reference labels and translate back to node ids below,
    # exactly (same in-memory pairs, never a prefix join).
    weighted_counts: Optional[Dict[str, Any]] = None
    if not context.get("weighted_attacks"):
        try:
            from argumentation_analysis.orchestration.structured_arg_translator import (
                translate_to_weighted_attacks,
            )

            outcome = await translate_to_weighted_attacks(input_text, labels)
            derived_attacks = outcome.relations
            if derived_attacks:
                context["weighted_attacks"] = derived_attacks
            outcome_counts = getattr(outcome, "counts", None)
            if isinstance(outcome_counts, dict):
                weighted_counts = outcome_counts
            _propagate_structured_arg_cause(
                context, "weighted_argumentation", outcome.cause, outcome.error
            )
        except Exception as e:
            logger.warning(
                "Weighted translator unavailable (%s); translator_failed.", e
            )
            _propagate_structured_arg_cause(
                context, "weighted_argumentation", "translator_failed", type(e).__name__
            )
    # Weighted attacks come as (source, target, weight) triples. Upstream may
    # provide them directly, else shape from the canonical pairwise graph with
    # neutral weight 0.5 (#1019: no fabricated confidence).
    # #3014: whichever way they arrived, the endpoints reference argument
    # names — translate to node ids; a triple whose endpoint resolves to no
    # node is dropped (the weight rides along unchanged).
    raw_attacks = context.get("weighted_attacks")
    dropped = 0
    if (
        isinstance(raw_attacks, list)
        and raw_attacks
        and isinstance(raw_attacks[0], (list, tuple))
        and len(raw_attacks[0]) >= 3
    ):
        # R1084 review item 1: both endpoints resolve through the family's
        # single join (``_node_id_for``) — the weight rides the resolved pair.
        # #3014 follow-up: a triple endpoint that resolves to nothing is
        # counted, never dropped silently.
        attacks = []
        for t in raw_attacks:
            if not (isinstance(t, (list, tuple)) and len(t) >= 3):
                continue
            src = _node_id_for(node_by_label, t[0])
            tgt = _node_id_for(node_by_label, t[1])
            if src is not None and tgt is not None:
                attacks.append((src, tgt, float(t[2])))
            else:
                dropped += (src is None) + (tgt is None)
    elif (
        _structured_arg_cause(context, "weighted_argumentation")
        == "no_genuine_relations"
    ):
        # #1629 soustraction: the translator arbitrated and found NO genuine
        # weighted attacks — an analytical result, not a failure. Do NOT fall
        # back to synthetic _generate_attacks_from_args pairs with a fabricated
        # neutral weight: those edges were dropped by the handler (out-of-
        # inventory sources) and echoed as a result (#1698). See setaf twin.
        attacks = []
    else:
        pairs = context.get("attacks") or _generate_attacks_from_args(labels, context)
        edges, dropped = _edges_labels_to_ids(node_by_label, pairs)
        attacks = _weighted_attacks_from_pairs(edges)
    # #3014 follow-up: endpoints that resolved to nothing are counted, never
    # dropped silently before the #1698 retention accounting.
    identity_payload["dropped_unresolved"] = dropped
    if weighted_counts is not None:
        identity_payload["weighted_counts"] = weighted_counts
    semantics = context.get("semantics", "grounded")

    try:
        from argumentation_analysis.agents.core.logic.weighted_handler import (
            WeightedHandler,
        )
        from argumentation_analysis.agents.core.logic.tweety_initializer import (
            ready_initializer,
        )

        initializer = ready_initializer()
        handler = WeightedHandler(initializer)
        output = await asyncio.to_thread(
            handler.analyze_weighted_framework, args, attacks, semantics
        )
        # #1698: the handler echoes the INPUT attacks; make the echo honest.
        output = _annotate_attack_retention(
            output,
            args,
            attacks,
            framework_name=f"weighted_{semantics}",
            state=context.get("_state_object"),
        )
        output.update(identity_payload)
        return output
    except Exception as e:
        raise RuntimeError(f"Weighted AF analysis unavailable: {e}") from e


async def _invoke_social(input_text: str, context: Dict[str, Any]) -> Dict[str, Any]:
    """Invoke Social AF handler (#87) with JVM fallback.

    #3014 — the frame's nodes are the merged population's unit ids (see
    :func:`_af_family_frame`): the ranking/scores the handler computes are
    keyed by ``arg_N``, joinable to the units, with the texts travelling as
    ``argument_labels``. Before #3014 the nodes came from the extraction
    window alone, named by text.
    """
    node_ids, labels, node_by_label, identity_payload = _af_family_frame(
        input_text, context
    )
    args = node_ids
    # #1698: id-validated attacks derived from the text, no synthetic
    # fallback. #3014: the derivation reads TEXTS (its inventory is
    # LLM-facing); the returned edges translate back to node ids exactly —
    # both sides from the same in-memory pairs, never a prefix join.
    text_edges = context.get("attacks") or await _derive_dung_attacks(
        input_text, labels, context, capability="social_argumentation"
    )
    attacks, dropped = _edges_labels_to_ids(node_by_label, text_edges)
    # Votes are keyed by argument name: translate label keys to node ids; a
    # key that resolves to no node joins nothing and is dropped — counted
    # (#3014 follow-up), never silent.
    votes_in = context.get("votes", {})
    votes = {}
    for k, v in votes_in.items():
        node = _node_id_for(node_by_label, k)
        if node is not None:
            votes[node] = tuple(v) if isinstance(v, list) else v
        else:
            dropped += 1
    identity_payload["dropped_unresolved"] = dropped

    try:
        from argumentation_analysis.agents.core.logic.social_handler import (
            SocialHandler,
        )
        from argumentation_analysis.agents.core.logic.tweety_initializer import (
            ready_initializer,
        )

        initializer = ready_initializer()
        handler = SocialHandler(initializer)
        output = await asyncio.to_thread(
            handler.analyze_social_framework, args, attacks, votes
        )
        # #1698: the handler echoes the INPUT attacks; make the echo honest.
        output = _annotate_attack_retention(
            output,
            args,
            attacks,
            framework_name="social_af",
            state=context.get("_state_object"),
        )
        output.update(identity_payload)
        return output
    except Exception as e:
        logger.info(f"Social handler failed ({e}); failing loud with the cause (#1826)")
        # The fail-loud stub always raises (#1826) — there is no degraded
        # payload to carry the identity fields on this path.
        return _python_social_fallback(args, attacks, votes, context, cause=e)


def _python_social_fallback(
    args: List[str],
    attacks: List[List[str]],
    votes: Dict[str, Any],
    context: Dict[str, Any],
    cause: Optional[Exception] = None,
) -> Dict[str, Any]:
    """Fail-loud stub — Social AF requires JVM/Tweety (#1019, RA-8 #1053).

    Previous pure-Python fallback produced synthetic social scores that entered
    state as authentic formal results (anti-theater violation).
    #1826: ``cause`` porte l'échec réel du handler quand il y en a un —
    sans cause (appel direct/tripwire), le message environnemental reste.
    """
    if cause is not None:
        raise RuntimeError(f"Social argumentation unavailable: {cause}") from cause
    raise RuntimeError(
        "Social argumentation unavailable: JVM/Tweety required. "
        "Install JVM and ensure Tweety JARs are on the classpath."
    )


def _python_eaf_fallback(
    args: List[str],
    attacks: List[List[str]],
    semantics: str,
    context: Dict[str, Any],
    cause: Optional[Exception] = None,
) -> Dict[str, Any]:
    """Fail-loud stub — EAF analysis requires JVM/Tweety (#1019, RA-8 #1053).

    Previous pure-Python fallback produced synthetic epistemic states that entered
    state as authentic formal results (anti-theater violation).
    #1826: ``cause`` porte l'échec réel du handler quand il y en a un —
    sans cause (appel direct/tripwire), le message environnemental reste.
    """
    if cause is not None:
        raise RuntimeError(
            f"Epistemic AF analysis ({semantics}) unavailable: {cause}"
        ) from cause
    raise RuntimeError(
        f"Epistemic AF analysis ({semantics}) unavailable: JVM/Tweety required. "
        "Install JVM and ensure Tweety JARs are on the classpath."
    )


# --- EAF / DeLP / QBF invoke functions (#88, #89, #90) ---


async def _invoke_eaf(input_text: str, context: Dict[str, Any]) -> Dict[str, Any]:
    """Invoke Epistemic AF handler (#88) with JVM fallback.

    #3014 — the frame's nodes are the merged population's unit ids (see
    :func:`_af_family_frame`): the ``epistemic_beliefs`` sidecar the Act III
    projector reads is keyed by ``arg_N``, joinable to the units, with the
    texts travelling as ``argument_labels``. Before #3014 the nodes came
    from the extraction window alone, named by text.
    """
    node_ids, labels, node_by_label, identity_payload = _af_family_frame(
        input_text, context
    )
    args = node_ids
    # #1698: id-validated attacks derived from the text, no synthetic
    # fallback. #3014: the derivation reads TEXTS; the returned edges
    # translate back to node ids exactly (same in-memory pairs, never a
    # prefix join).
    text_edges = context.get("attacks") or await _derive_dung_attacks(
        input_text, labels, context, capability="epistemic_argumentation"
    )
    attacks, dropped = _edges_labels_to_ids(node_by_label, text_edges)
    # EAF expects Dict[agent, List[arg]] beliefs, NOT float probabilities.
    # Shape/validate; None leaves agent-specific constraints absent. #3014:
    # the belief lists reference
    # argument names — translate the resolvable ones to node ids. Preserve
    # explicitly empty lists (an unconstrained agent), but drop an agent
    # whose nonempty list contained only unresolved names. Count those names.
    beliefs = _eaf_beliefs_from_context(labels, context)
    if beliefs:
        dropped += sum(len(names) for names in beliefs.values())
        translated = {
            str(agent): [
                node_id
                for x in arg_names
                if (node_id := _node_id_for(node_by_label, x)) is not None
            ]
            for agent, arg_names in beliefs.items()
        }
        dropped -= sum(len(lst) for lst in translated.values())
        beliefs = {
            agent: lst for agent, lst in translated.items() if lst or not beliefs[agent]
        } or None
    identity_payload["dropped_unresolved"] = dropped
    semantics = context.get("semantics", "grounded")

    try:
        from argumentation_analysis.agents.core.logic.eaf_handler import EAFHandler
        from argumentation_analysis.agents.core.logic.tweety_initializer import (
            ready_initializer,
        )

        initializer = ready_initializer()
        handler = EAFHandler(initializer)
        output = await asyncio.to_thread(
            handler.analyze_epistemic_framework, args, attacks, beliefs, semantics
        )
        output.update(identity_payload)
        return output
    except Exception as e:
        logger.info(f"EAF handler failed ({e}); failing loud with the cause (#1826)")
        # The fail-loud stub always raises (#1826) — there is no degraded
        # payload to carry the identity fields on this path.
        return _python_eaf_fallback(args, attacks, semantics, context, cause=e)


async def _invoke_delp(input_text: str, context: Dict[str, Any]) -> Dict[str, Any]:
    """Invoke DeLP handler (#89) with JVM fallback.

    #1215 (FP-12): the DOCUMENT's prose is never fed to ``DelpParser`` — DeLP
    syntax (facts / strict rules / defeasible rules) is not prose. Two whole
    ways a program reaches the handler, both validated: (1) an explicit
    ``program`` in context; (2) #3546 asks 2-6 — the structured-arg
    translator derives a program from the run's own units, whose atoms are
    ASCII snake_case identifiers, no free text (privacy: #1702). Honest-absent
    when neither yields a program, never a fake parse.
    """
    program_text = context.get("program")
    queries = context.get("queries", [])
    criterion = context.get("criterion", "generalized_specificity")
    program_origin = "context" if program_text else None
    # #3545 — the inventory ids each program line was derived from, one list
    # per line. Only a translator-derived program has them: the join between
    # a line and the unit it cites was consumed by the validator and written
    # nowhere, so no recorded state could say which units a pair came from.
    program_sources: List[List[str]] = []
    # #3546 (R1198 rework) — the units the translator derives from: an
    # explicit ``context["arguments"]`` first (a caller-supplied inventory),
    # else the SAME shared helper the PL/FOL/NTL arms use. The executor
    # fills only ``phase_<name>_output`` (workflow_dsl.py:1258), so reading
    # ``context["arguments"]`` alone left the producer at ZERO units in a
    # real run (coordinator's probe on this head: 0 translator call) — the
    # anti-pendulum rule bars making the executor write ``arguments`` for
    # this one phase; the canonical source is the shared helper.
    _delp_basis: Dict[str, Any] = {}
    _explicit_units = context.get("arguments")
    if isinstance(_explicit_units, list) and _explicit_units:
        _delp_units = [
            a.get("text", str(a)) if isinstance(a, dict) else str(a)
            for a in _explicit_units
        ]
        _delp_basis.update(
            path="context_arguments",
            selected=len(_delp_units),
            available=len(_explicit_units),
        )
    else:
        _delp_units = _extract_arguments_from_context(
            input_text, context, basis=_delp_basis
        )

    if not program_text:
        # #3546 asks 2-6: one producer derives the defeasible KB (facts +
        # strict rules + defeasible rules) and the contested queries from
        # the run's own units. The translator's output is validated DeLP
        # (whole literals, ASCII snake_case identifiers, no free text) —
        # #1215 bars the prose itself, not a derived program.
        try:
            from argumentation_analysis.orchestration.structured_arg_translator import (
                translate_to_delp_program,
            )

            outcome = await translate_to_delp_program(input_text, _delp_units)
            _propagate_structured_arg_cause(
                context, "delp_reasoning", outcome.cause, outcome.error
            )
            if outcome.relations.get("program_text"):
                program_text = outcome.relations["program_text"]
                queries = queries or list(outcome.relations.get("queries", []))
                program_origin = "translator"
                _derived_sources = outcome.relations.get("sources")
                if isinstance(_derived_sources, list):
                    program_sources = [
                        [s for s in group if isinstance(s, str)]
                        for group in _derived_sources
                        if isinstance(group, list)
                    ]
                logger.info(
                    "DeLP: translator-derived program (%d lines, %d queries).",
                    len(program_text.splitlines()),
                    len(queries),
                )
        except Exception as e:
            logger.warning(
                "DeLP program translator unavailable (%s); translator_failed.",
                e,
            )
            _propagate_structured_arg_cause(
                context, "delp_reasoning", "translator_failed", type(e).__name__
            )

    if not program_text:
        # #3546 (ask 1): an unavailable DeLP result must be filed DEGRADED,
        # not completed — the rollup (_compute_workflow_degraded) reads
        # output["degraded"] on COMPLETED phases, and without the flag the
        # absence ledger never named the phase (measured: 9 of 10 panel
        # documents filed completed, 0 degraded). Pattern matches the
        # self-hosted LLM unavailable branch (:4810, :4970) and the bipolar
        # honest-absent dict (#1645).
        return {
            "status": "unavailable",
            "degraded": True,
            "degradation_reason": (
                "no DeLP 'program' in context and the translator derived none "
                "(prose is never parsed as DeLP, #1215) — the phase did not "
                "reason over any defeasible KB"
            ),
            "message": (
                "DeLP analysis requires an explicit 'program' in context "
                "(DeLP syntax: 'fact.', 'head <- body.' strict, "
                "'head -< body.' defeasible) or a translator-derived one. "
                "Raw text is not a valid program."
            ),
            "queries": queries,
            # #2850 lot 5 — the k-of-N the units came from, even on the
            # honest-absent path: 0 units selected names WHY no program
            # was derived instead of leaving it unsourced.
            "arguments_basis": dict(_delp_basis),
        }

    try:
        from argumentation_analysis.agents.core.logic.delp_handler import DeLPHandler
        from argumentation_analysis.agents.core.logic.tweety_initializer import (
            ready_initializer,
        )

        initializer = ready_initializer()
        handler = DeLPHandler(initializer)
        result = await asyncio.to_thread(
            handler.analyze_delp, program_text, queries, criterion
        )
        if isinstance(result, dict):
            result.setdefault("program_origin", program_origin)
            result.setdefault("arguments_basis", dict(_delp_basis))
            # #3545 — the join rides the payload, beside the program it
            # explains. An outcome without sources (an older shape) adds no
            # key: a reader tells "not derived here" from "derived, no
            # source", and never reads an empty list as a measured zero.
            if program_sources:
                result.setdefault("program_sources", program_sources)
        return result
    except Exception as e:
        raise RuntimeError(
            f"DeLP analysis unavailable: JVM/Tweety required ({e}). "
            "Install JVM and ensure Tweety JARs are on the classpath."
        )


async def _invoke_qbf(input_text: str, context: Dict[str, Any]) -> Dict[str, Any]:
    """Invoke QBF handler (#90) with JVM fallback.

    #2970 (the #1215 FP-12 class, measured on the 06/10 doc_A run): the old
    ``context.get("formula", input_text[:200])`` default fed the first 200
    characters of the DOCUMENT — its header, no quantifier, not a QBF
    formula — to the solver, which answered "QBF VALID" over prose and the
    writer projected it as ``pl_3.satisfiable=True``. No positive formal
    assertion without a formal computation on an understood input (#1774):
    without an explicit ``formula`` there is nothing to decide. Honest
    not-evaluated, never an ``input_text`` fallback.
    """
    quantifiers = context.get("quantifiers", [])
    formula = context.get("formula")
    if not formula:
        return {
            "quantifiers": quantifiers,
            "formula": None,
            # Three states (#1650): not-evaluated is ``valid: None`` — folding
            # onto False would make "no formula supplied" indistinguishable
            # from "the formula is invalid".
            "valid": None,
            "status": "not_evaluated",
            "message": (
                "QBF analysis requires an explicit 'formula' in context; raw "
                "document text is not a QBF formula (#2970)."
            ),
        }

    try:
        from argumentation_analysis.agents.core.logic.qbf_handler import QBFHandler
        from argumentation_analysis.agents.core.logic.tweety_initializer import (
            ready_initializer,
        )

        initializer = ready_initializer()
        handler = QBFHandler(initializer)
        return await asyncio.to_thread(handler.analyze_qbf, quantifiers, formula)
    except Exception as e:
        logger.info(f"QBF JVM handler unavailable ({e}), using native Python fallback")
        try:
            from argumentation_analysis.agents.core.logic.qbf_native import analyze_qbf

            return await asyncio.to_thread(analyze_qbf, quantifiers, formula)
        except Exception as e2:
            logger.warning(f"QBF native fallback also failed: {e2}")
            return {
                "quantifiers": quantifiers,
                "formula": formula[:100],
                # Three states (#1650): the QBF analysis FAILED — the validity
                # verdict is undetermined, not False. Folding onto False would
                # make "no solver ran" indistinguishable from "the formula is
                # invalid" for every downstream reader of `valid`.
                "valid": None,
                "message": f"QBF unavailable: {e2}",
                "fallback": "error",
            }


class ClingoJvmEmptyModels(RuntimeError):
    """Tweety's ClingoSolver returned no answer set, and clingo did not print
    ``UNSATISFIABLE`` (#2626).

    ``getModels`` also returns an empty list when the binary fails, or when its
    output does not parse (clingo >= 5.5 prints ``Answer: 1 (Time: ...)``). An
    empty list is therefore a verdict only when clingo's own output says so.
    """


def _clingo_reported_unsatisfiable(output: Optional[str]) -> bool:
    """Whether clingo's raw output has its ``UNSATISFIABLE`` verdict line."""
    return any(
        line.strip() == "UNSATISFIABLE" for line in str(output or "").splitlines()
    )


def _af_to_asp_program(
    arguments: List[str], attacks: List[Any]
) -> Tuple[str, Dict[str, str]]:
    """Encode a Dung AF as the standard ASP stable-extension program (#1604).

    Emits ``arg/1`` and ``att/2`` facts plus the two rules the coordination
    decision prescribed::

        in(X)  :- arg(X), not out(X).
        out(X) :- att(Y,X), in(Y).

    Answer sets of this program projected on ``in/1`` are exactly the stable
    extensions of the framework. Argument names from the pipeline are prose,
    not ASP constants — each is carried by an injective sanitized-constant
    mapping (original name -> constant) so the comparison in
    :func:`_asp_cross_check_from_dung` happens on the ORIGINAL names. Attacks
    whose endpoints are not among the arguments are dropped: the Dung writer
    guarantees node membership (#1698) and a stray endpoint would mint an
    ``att/2`` fact about an argument the framework does not carry.

    Returns ``(program, name_to_const)``.
    """
    import re

    name_to_const: Dict[str, str] = {}
    facts: List[str] = []

    def _const(name: str) -> Optional[str]:
        base = re.sub(r"[^A-Za-z0-9_]", "_", str(name)).strip("_") or "x"
        candidate = f"c{len(name_to_const)}_{base}"
        name_to_const[str(name)] = candidate  # index-prefixed => injective
        return candidate

    arg_consts: List[str] = []
    seen_names: set[str] = set()
    for name in arguments:
        if name in seen_names:
            continue  # duplicate names would mint phantom second arguments
        seen_names.add(name)
        c = _const(name)
        if c:
            arg_consts.append(c)
            facts.append(f"arg({c}).")

    known = set(arg_consts)
    for atk in attacks:
        if isinstance(atk, dict):
            src, tgt = atk.get("source"), atk.get("target")
        elif isinstance(atk, (list, tuple)) and len(atk) == 2:
            src, tgt = atk[0], atk[1]
        else:
            continue
        cs = name_to_const.get(str(src))
        ct = name_to_const.get(str(tgt))
        if cs in known and ct in known:
            facts.append(f"att({cs},{ct}).")

    rules = [
        "in(X) :- arg(X), not out(X).",
        "out(X) :- att(Y,X), in(Y).",
        "#show in/1.",
    ]
    return "\n".join(facts + rules), name_to_const


def _compare_extension_sets(
    asp_sets: List[List[str]], tweety_sets: List[List[str]]
) -> Dict[str, Any]:
    """Compare ASP answer sets with Tweety stable extensions (#1604).

    Both sides are normalised to sets of frozensets of argument names. The
    verdict is data, never an exception (#1019 doctrine): a disagreement is
    a solver output the state carries. ``agreement`` is one of ``equal``,
    ``asp_only`` (ASP found extensions Tweety did not), ``tweety_only``, or
    ``differ`` (both sides have private extensions).
    """
    asp = {frozenset(s) for s in asp_sets}
    tweety = {frozenset(s) for s in tweety_sets}
    asp_only = sorted((sorted(s) for s in asp - tweety), key=tuple)
    tweety_only = sorted((sorted(s) for s in tweety - asp), key=tuple)
    if not asp_only and not tweety_only:
        agreement = "equal"
    elif asp_only and tweety_only:
        agreement = "differ"
    elif asp_only:
        agreement = "asp_only"
    else:
        agreement = "tweety_only"
    return {
        "agreement": agreement,
        "asp_only_extensions": asp_only,
        "tweety_only_extensions": tweety_only,
    }


def _tweety_stable_extensions(dung_output: Dict[str, Any]) -> Optional[List[List[str]]]:
    """Extract the stable extensions from a dung_extensions phase output.

    Handles both the enriched per-semantics shape (``extensions["stable"]
    ["extensions"]``) and a raw list. Returns ``None`` when the run computed
    no stable semantics at all (degraded Dung run) — the caller skips rather
    than comparing against a fabricated empty list.
    """
    ext = dung_output.get("extensions")
    if not isinstance(ext, dict):
        return None
    stable = ext.get("stable")
    if isinstance(stable, dict):
        stable = stable.get("extensions")
    if not isinstance(stable, list):
        return None
    normalized: List[List[str]] = []
    for e in stable:
        if isinstance(e, (list, tuple)):
            normalized.append([str(x) for x in e])
        else:
            normalized.append([str(e)])
    return normalized


def _asp_cross_check_from_dung(
    dung_output: Dict[str, Any], context: Dict[str, Any]
) -> Dict[str, Any]:
    """The #1604 claim: two independent solvers, same framework.

    Encodes the run's Dung AF as the standard ASP stable-extension program
    (:func:`_af_to_asp_program`), decides it with the **Python clingo
    binding**, and compares the answer sets with Tweety's stable extensions
    (:func:`_compare_extension_sets`). The JVM ClingoSolver path is
    deliberately NOT consulted here: its program parser cannot express
    default negation — ``not out(X)`` becomes an atom literally named
    ``not out(X)``, the ``in/1`` rule body then never fires, and the phase
    would report a quiet WRONG verdict (#1019 theatre). The Python binding
    decides; if it is unavailable the result is a named degradation, never a
    fabricated answer set.
    """
    arguments = dung_output.get("arguments")
    attacks = dung_output.get("attacks")
    arguments = [str(a) for a in arguments] if isinstance(arguments, list) else []
    attacks = attacks if isinstance(attacks, list) else []
    if not arguments:
        return {
            # #4419 — the cause is declared in the status: the executor keeps
            # that code, never ``reason``.
            "status": "skipped: no_argumentation_framework",
            "reason": "no_argumentation_framework",
            "note": (
                "asp_reasoning cross-checks the run's Dung AF; the upstream "
                "phase wrote no arguments, so there is nothing to decide — "
                "the analysed text is never parsed as ASP (#1604)."
            ),
        }
    tweety_stable = _tweety_stable_extensions(dung_output)
    if tweety_stable is None:
        return {
            "status": "skipped: no_tweety_stable_extensions",
            "reason": "no_tweety_stable_extensions",
            "note": (
                "the Dung phase computed no stable semantics (degraded or "
                "absent) — comparing against a fabricated empty list would "
                "invent agreement (#1019)."
            ),
        }

    program, name_to_const = _af_to_asp_program(arguments, attacks)
    const_to_name = {c: n for n, c in name_to_const.items()}

    try:
        import clingo as clingo_py  # type: ignore[import-untyped,unused-ignore]
    except ImportError:
        return {
            "status": "degraded",
            "reason": "no_naf_capable_solver",
            "note": (
                "the ASP stable-extension cross-check needs default negation; "
                "only the Python clingo binding provides it (the JVM parser "
                "mints 'not x' as an atom). No fabricated answer sets (#1019)."
            ),
            "program": program[:500],
        }

    py_models: List[List[str]] = []
    ctl = clingo_py.Control(arguments=["--models=0"])
    ctl.add("base", [], program)
    ctl.ground([("base", [])])

    def on_model(model: Any) -> None:
        names = []
        for sym in model.symbols(shown=True):
            # sym is in(Const) — the shown predicate's name is "in"; the
            # framework argument is the CONSTANT inside (first argument).
            if sym.arguments:
                const = str(sym.arguments[0])
            else:
                const = str(sym)
            names.append(const_to_name.get(const, const))
        py_models.append(sorted(names))

    ctl.solve(on_model=on_model)

    verdict = _compare_extension_sets(py_models, tweety_stable)
    return {
        "status": "cross_check",
        "arguments": arguments,
        "attacks": attacks,
        "asp_answer_sets": py_models,
        "tweety_stable_extensions": [list(e) for e in tweety_stable],
        "num_answer_sets": len(py_models),
        "satisfiable": bool(py_models),
        "solver": "clingo_python",
        "program": program[:500],
        **verdict,
    }


async def _invoke_asp_reasoning(
    input_text: str, context: Dict[str, Any]
) -> Dict[str, Any]:
    """Invoke Clingo ASP solver for Answer Set Programming (#479).

    Uses Tweety's ClingoSolver when JVM+Clingo are available.
    Falls back to Python clingo package or pure-Python heuristic.

    #1604 wiring: when the caller supplies no explicit ``program`` but the
    context carries the upstream ``dung_extensions`` phase output, the
    handler runs the stable-extension cross-check instead — the analysed
    prose is never parsed as ASP. An explicit ``program`` keeps the legacy
    hand-written-caller behaviour unchanged.
    """
    dung_output = context.get("phase_dung_extensions_output")
    if "program" not in context and isinstance(dung_output, dict):
        return _asp_cross_check_from_dung(dung_output, context)
    program = context.get("program", input_text)
    max_models = context.get("max_models", 0)  # 0 = all models
    # Why the JVM result was refused, carried into the fallback's result so
    # the switch of solver is visible in state, not only in the log (#2626).
    jvm_refusal: Optional[str] = None

    # Try JVM + Tweety ClingoSolver first
    try:
        from argumentation_analysis.core.jvm_setup import (
            is_jvm_started,
            EXTERNAL_TOOL_PATHS,
            EXTERNAL_TOOL_REJECTIONS,
        )

        # ClingoSolver has NO no-arg constructor in Tweety 1.28+ — the clingo
        # binary directory MUST be passed to the ctor. Without a registered
        # path there is no honest JVM ASP path; fall through to the explicit
        # Python fallback rather than throwing-and-masking (anti-théâtre #1019).
        clingo_path = EXTERNAL_TOOL_PATHS.get("clingo")
        jvm_started = is_jvm_started()
        if jvm_started and not clingo_path:
            # #2852: when only incompatible binaries were probed, the named
            # rejection is in the registry — carry it into the phase output so
            # the solver switch is counted, not silent.
            # #4249: only after a JVM boot. The registry is process state; with
            # no JVM started there is no JVM verdict to refuse, and a rejection
            # left behind by another test was reaching this result.
            rejection = EXTERNAL_TOOL_REJECTIONS.get("clingo")
            if rejection:
                jvm_refusal = f"no compatible clingo binary ({rejection})"
        if jvm_started and clingo_path:
            import jpype

            JString = jpype.JClass("java.lang.String")
            ClingoSolver = jpype.JClass(
                "org.tweetyproject.lp.asp.reasoner.ClingoSolver"
            )
            Program = jpype.JClass("org.tweetyproject.lp.asp.syntax.Program")
            ASPRule = jpype.JClass("org.tweetyproject.lp.asp.syntax.ASPRule")
            ASPAtom = jpype.JClass("org.tweetyproject.lp.asp.syntax.ASPAtom")

            # Parse simple rules: "a :- b." format. Build every rule via the
            # no-arg ctor + getHead()/getBody().add() — the only construction
            # the current Tweety build supports (ASPRule(list, list) does NOT
            # exist; the old fact branch raised and was silently swallowed).
            rules = []
            prog_vocab = set()  # atom names appearing in the program (Herbrand)
            for line in str(program).strip().splitlines():
                line = line.strip().rstrip(".")
                if not line or line.startswith("%"):
                    continue
                rule = ASPRule()
                if ":-" in line:
                    head, body = line.split(":-", 1)
                    for h in head.split(","):
                        if h.strip():
                            rule.getHead().add(ASPAtom(h.strip()))
                            prog_vocab.add(h.strip())
                    for b in body.split(","):
                        if b.strip():
                            rule.getBody().add(ASPAtom(b.strip()))
                            prog_vocab.add(b.strip())
                else:
                    rule.getHead().add(ASPAtom(line))
                    prog_vocab.add(line)
                rules.append(rule)

            prog = Program()
            for r in rules:
                prog.add(r)

            # Ctor injection of the binary directory (registry path from
            # _configure_external_tools). The old ``ClingoSolver()`` raised
            # "No matching overloads found for constructor ClingoSolver()" and
            # was silently swallowed into the clingo_python fallback — the
            # 029bdf7c rogue-disconnect (R467). Mirror the EProver fix (#1209).
            solver = ClingoSolver(JString(clingo_path))
            answer_sets = solver.getModels(prog, max_models)

            models = []
            for i in range(answer_sets.size()):
                # AnswerSet is a java.util.Set — iterate, don't index (it has
                # no .get(j); the old indexed loop raised and was swallowed).
                models.append([str(atom) for atom in answer_sets.get(i)])

            # Sanity guard: Tweety's ClingoSolver output parser is incompatible
            # with clingo >= 5.x — it mis-parses the version banner into fake
            # atoms (e.g. {"version", "clingo"}). Every atom of a genuine answer
            # set must belong to the program's Herbrand base; if a model is
            # disjoint from prog_vocab the parse is corrupt, so we DROP the JVM
            # result and fall through to the genuine clingo Python binding
            # rather than report fabricated answer sets (anti-théâtre #1019).
            if prog_vocab and any(m and not (set(m) & prog_vocab) for m in models):
                raise ValueError(
                    "Tweety ClingoSolver returned atoms outside the program "
                    f"vocabulary (banner mis-parse): {models!r} vs {sorted(prog_vocab)!r}"
                )

            # #2626: the guard above cannot see an EMPTY list, and getModels
            # also returns one when the binary fails or its output does not
            # parse. An empty list is a verdict only when clingo printed
            # UNSATISFIABLE; otherwise the genuine Python binding decides.
            if not models and not _clingo_reported_unsatisfiable(solver.getOutput()):
                raise ClingoJvmEmptyModels(
                    "Tweety ClingoSolver returned no answer set and clingo did "
                    "not report UNSATISFIABLE"
                )

            return {
                "answer_sets": models,
                "num_models": len(models),
                "satisfiable": bool(models),
                "solver": "clingo_jvm",
                "program": str(program)[:500],
            }
    except Exception as e:
        jvm_refusal = f"{type(e).__name__}: {e}"
        logger.info(f"Clingo JVM solver unavailable ({e}), trying Python fallback")

    # Try Python clingo package
    try:
        import clingo as clingo_py  # type: ignore[import-untyped,unused-ignore]

        py_models: list[list[str]] = []
        ctl = clingo_py.Control(
            arguments=[f"--models={max_models}" if max_models else "--models=0"]
        )
        ctl.add("base", [], str(program))
        ctl.ground([("base", [])])

        def on_model(model: Any) -> None:
            py_models.append([str(s) for s in model.symbols(shown=True)])

        solve_result = ctl.solve(on_model=on_model)
        py_result: Dict[str, Any] = {
            "answer_sets": py_models,
            "num_models": len(py_models),
            "satisfiable": solve_result.satisfiable,
            "solver": "clingo_python",
            "program": str(program)[:500],
        }
        if jvm_refusal:
            py_result["jvm_refused"] = jvm_refusal
        return py_result
    except ImportError:
        logger.debug("Python clingo package not available")
    except Exception as e:
        logger.info(f"Clingo Python solve failed ({e})")

    # No genuine ASP solver was available (neither the JVM Tweety ClingoSolver
    # nor the official clingo Python package). The previous behaviour echoed the
    # program's *facts* as a single fabricated answer set — but that ignores the
    # rules entirely (e.g. "a.\nb :- a." would return {a}, silently dropping the
    # derived "b"). That is exactly the silent-degradation theatre #1019 forbids.
    # Fail loud: report an honest, empty, degraded result — no fabricated atoms.
    logger.error(
        "ASP reasoning: no genuine Clingo solver available "
        "(JVM Tweety binding + clingo Python package both unavailable). "
        "Returning a degraded result — install the 'clingo' package or a "
        "Tweety-compatible clingo binary to decide answer sets."
    )
    degraded: Dict[str, Any] = {
        "answer_sets": [],
        "num_models": 0,
        "solver": "unavailable",
        "degraded": True,
        "error": "no genuine ASP solver available (clingo JVM + python both absent)",
        "program": str(program)[:500],
    }
    if jvm_refusal:
        degraded["jvm_refused"] = jvm_refusal
    return degraded


# --- Hierarchical taxonomy-guided fallacy detection (#84) ---


class FallacyDetectionFailed(RuntimeError):
    """The detector ran, and none of its LLM runs gave an answer (#2540).

    Not "no fallacy found", and not ``FALLACY_DETECTION_UNAVAILABLE`` (no
    detector for the tier). The message starts with ``FALLACY_DETECTION_FAILED``.
    """


def _unanswered(run: Dict[str, Any]) -> Optional[str]:
    """Why one guided-analysis run gave no answer, or ``None`` if it answered.

    ``FallacyWorkflowPlugin.run_guided_analysis`` does not raise: a failed LLM
    call comes back as ``{"error": ..., "fallacies": []}`` (#2540). The two
    timeout markers are set by the callers below.
    """
    if run.get("error"):
        return str(run["error"])
    if run.get("wide_net_timed_out"):
        return "wide-net descent timed out (>300s)"
    if run.get("timed_out"):
        return "timed out, one-shot retry included"
    return None


def _merge_label_refusals(into: Dict[str, int], run: Dict[str, Any]) -> int:
    """Add one run's one-shot label refusals to ``into`` (#3789).

    The plugin counts, on its answer, the one-shot replies whose label was
    not text (``unreadable_label_refusals``: type received → how many).
    Returns how many refusals this run contributed, so a caller can tell a
    walk that concluded nothing from one that concluded. A malformed entry
    (not a mapping, a key or a count of another type, a boolean, a
    non-positive count) contributes nothing: it is not a measurement
    (#1019).
    """
    raw = run.get("unreadable_label_refusals")
    if not isinstance(raw, dict):
        return 0
    added = 0
    for received, count in raw.items():
        if (
            isinstance(received, str)
            and received
            and isinstance(count, int)
            and not isinstance(count, bool)
            and count > 0
        ):
            into[received] = into.get(received, 0) + count
            added += count
    return added


def _name_label_refusals(
    status: Dict[str, Any], refusals: Dict[str, int], phase: str
) -> None:
    """Name label refusals in a phase's status (#3789).

    The status is the canonical ``degraded``/``last_error`` pair both lanes
    read. A refusal is named for what it is — a reply that stated no text
    label, so nothing was filed and no verdict was recorded — never folded
    into ``failed_runs``/``failed_walks`` (those mean "got no answer"; this
    reply came) nor read as "no fallacy found" (the model stated none
    either way). The count is by type received; the value is model output
    and is never copied. A no-op when there is no refusal.
    """
    if not refusals:
        return
    total = sum(refusals.values())
    by_type = ", ".join(f"{t} : {n}" for t, n in sorted(refusals.items()))
    note = (
        f"{phase}: {total} one-shot repl{'y' if total == 1 else 'ies'} refused "
        f"a non-text fallacy label ({by_type}) — nothing filed, no verdict recorded"
    )
    status["unreadable_label_refusals"] = dict(refusals)
    status["degraded"] = True
    status["last_error"] = "; ".join(e for e in [status.get("last_error"), note] if e)
    logger.warning("Fallacy phase degraded (#3789): %s", note)


async def _invoke_hierarchical_fallacy(
    input_text: str, context: Dict[str, Any]
) -> Dict[str, Any]:
    """Invoke hierarchical taxonomy-guided fallacy detection.

    Uses FallacyWorkflowPlugin with iterative deepening (master-slave kernel)
    and one-shot fallback. Requires a Semantic Kernel service + taxonomy CSV.
    Falls back to heuristic extraction if SK/API is unavailable.

    After the wide-net pass, runs per-argument enrichment to lift recall on
    dense text. Results are merged and deduplicated by taxonomy_pk, keeping
    the highest-confidence entry for each unique fallacy.

    The ``fallacy_tier`` context key selects the detection depth:
      - ``taxonomy``: lexical-only via TaxonomySophismDetector (no LLM, CI-safe)
      - ``hybrid``: FrenchFallacyAdapter with LLM disabled (neural+symbolic)
      - ``llm``: full LLM iterative deepening (default, current behavior)
      - ``full``: LLM pass + hybrid pass, merged
    """
    # Tier dispatch — select detection depth via context parameter
    tier = context.get("fallacy_tier", "llm")

    if tier == "taxonomy":
        return await _invoke_taxonomy_only_fallacy(input_text, context)
    elif tier == "hybrid":
        return await _invoke_hybrid_fallacy(input_text, context)
    elif tier == "full":
        return await _invoke_full_fallacy(input_text, context)
    # else: "llm" (default) — continue with existing LLM-based detection below

    taxonomy_path = os.path.join(
        os.path.dirname(os.path.dirname(__file__)),
        "data",
        "argumentum_fallacies_taxonomy.csv",
    )
    if not os.path.isfile(taxonomy_path):
        logger.warning(
            "Taxonomy CSV not found at %s — hierarchical fallacy detection skipped",
            taxonomy_path,
        )
        return {
            "fallacies": [],
            "exploration_method": "skipped",
            "reason": "taxonomy file not found",
        }

    try:
        from semantic_kernel.kernel import Kernel
        from argumentation_analysis.core.llm_service import create_llm_service
        from argumentation_analysis.plugins.fallacy_workflow_plugin import (
            FallacyWorkflowPlugin,
        )

        # Route through create_llm_service so the OpenRouter toggle applies:
        # OPENROUTER_BASE_URL + OPENROUTER_API_KEY -> OpenRouter (OpenAI-compatible),
        # else the official OpenAI endpoint. Building OpenAIChatCompletion directly
        # here bypassed the toggle and kept hitting OpenAI's quota even when
        # OpenRouter was configured. force_authentic=True preserves the prior
        # always-real-service behavior (never a mock under PYTEST_CURRENT_TEST).
        llm_service = create_llm_service(
            service_id="fallacy_widenet",
            force_authentic=True,
        )
        master_kernel = Kernel()
        master_kernel.add_service(llm_service)

        plugin = FallacyWorkflowPlugin(
            master_kernel=master_kernel,
            llm_service=llm_service,
            taxonomy_file_path=taxonomy_path,
            # #2850 lot 7 — document-path construction: the plugin's windows
            # (wide-net head, descent prompts, one-shot fallback) record
            # into the #1737 table so the acts can say them.
            reading_state=reading_state_from_context(context),
            widenet_occurrences=str(context.get("widenet_occurrences") or "off"),
        )

        # RA-4 #1049 item 3: inject strategic directives into LLM prompt
        _strat_text, _strat_ids = _get_strategic_directives(context)
        _effective_text = (
            f"{_strat_text}\n\n{input_text}" if _strat_text else input_text
        )

        # Bounded wide-net descent (#1087). The wide-net ``run_guided_analysis``
        # on the FULL source text is unbounded here — on a dense corpus it explodes
        # (iterative deepening over the taxonomy with no wall-clock cap) and the
        # per-run LLM budget does not count SK-kernel calls made inside the plugin,
        # so the only backstop is this timeout. 300s is generous: a healthy
        # wide-net completes in ~250s on a 46K corpus; on timeout we fall back to
        # the per-argument enrichment below (already bounded: 10 args x 165s) — a
        # REAL alternate method, not a heuristic. ``wide_net_timed_out`` flags the
        # partial so the report is honest (anti-theater #1019): the run completes,
        # but wide-net coverage is absent for that corpus.
        try:
            result_json = await asyncio.wait_for(
                plugin.run_guided_analysis(argument_text=_effective_text),
                timeout=scaled(300.0),
            )
            result = json.loads(result_json)
        except asyncio.TimeoutError:
            logger.warning(
                "Wide-net fallacy descent timed out (>%.0fs) on input of %d chars "
                "— falling back to per-argument enrichment only (#1087)",
                scaled(300.0),
                len(_effective_text),
            )
            result = {
                "fallacies": [],
                "exploration_method": "widenet_timeout",
                "wide_net_timed_out": True,
            }
        # #2540: read the plugin's failure channel here, once. From here on the
        # failure travels as ``degraded``/``last_error``, or the call raises.
        widenet_failure = _unanswered(result)
        # #3789 — a reply whose label was not text filed nothing; the plugin
        # counts it on the answer, and this phase's status names it below.
        _label_refusals: Dict[str, int] = {}
        _merge_label_refusals(_label_refusals, result)
        result.pop("error", None)
        result["extraction_method"] = result.get("exploration_method", "unknown")
        if _strat_ids:
            result["strategic_objective_ids"] = _strat_ids

        # Per-argument enrichment pass: run _invoke_hierarchical_fallacy_per_argument
        # and merge extras into the wide-net results to lift recall on dense text.
        perarg_answered = False
        perarg_failure: Optional[str] = None
        try:
            per_arg_result = await _invoke_hierarchical_fallacy_per_argument(
                input_text, context
            )
            wide_fallacies = result.get("fallacies", [])
            per_arg_fallacies = per_arg_result.get("fallacies", [])
            # #3105: tag each retained fallacy with the path that produced it.
            # The document pass is the descent unless its own result says it
            # ran one-shot — the reading record then credits each site with
            # its own share instead of repeating the total under the descent.
            _document_site = (
                "fallacy_one_shot"
                if str(result.get("exploration_method", "")).startswith("one_shot")
                else "fallacy_descent"
            )
            merged = _merge_fallacy_results(
                wide_fallacies, per_arg_fallacies, document_site=_document_site
            )
            result["fallacies"] = merged
            # #2920 (R1063 review): the merged list above stays EXACTLY as on
            # main (pk-only dedup) — 11 handlers, the state writer and the
            # sherlock orchestrator consume it on every real run. #3105 adds
            # one provenance key per entry (``detection_paths``) and nothing
            # else: no entry is added, dropped or reordered. The
            # per-argument detections ALSO leave under their own key so a
            # consumer that needs the per-argument locations (the Dung
            # arbitration stage) can read them without touching the merged
            # list's shape or counts. Absent key = no targeted detections
            # (honest-absent for that consumer).
            result["per_argument_fallacies"] = per_arg_fallacies
            # FB-36 (#1123): label honestly. When the per-argument pass was
            # skipped fail-loud (no extractable arguments — recursion fix), this
            # is wide-net-only, NOT a union; surface the skip at the result
            # level too so the report/state layer sees the per-arg lift was
            # lost (fail-loud, anti-theater #1019).
            if per_arg_result.get("per_argument_skipped"):
                result["extraction_method"] = "widenet_only_no_perarg_args"
                result["degraded"] = True
                _existing_err = result.get("last_error")
                result["last_error"] = (
                    ("; " + _existing_err if _existing_err else "")
                    + "per-argument fallacy lift skipped (no extractable arguments)"
                ).lstrip("; ")
                logger.warning(
                    "Per-argument fallacy lift skipped (FB-36 #1123): no "
                    "extractable arguments — wide-net result only, per-arg "
                    "recall lift lost (widenet=%d fallacies retained)",
                    len(wide_fallacies),
                )
            else:
                result["extraction_method"] = "widenet+perarg_union"
                perarg_answered = True
                # #2540: some per-argument runs got no answer.
                # #3789: the per-argument pass names its own label refusals in
                # its own ``last_error``; when that is all it has to report
                # (no failed run), the line still has to reach this status.
                if per_arg_result.get("failed_runs") or per_arg_result.get(
                    "unreadable_label_refusals"
                ):
                    perarg_failure = per_arg_result.get("last_error")
            logger.info(
                "Fallacy recall lift: widenet=%d, perarg=%d, merged=%d",
                len(wide_fallacies),
                len(per_arg_fallacies),
                len(merged),
            )
        except Exception as enrich_err:
            perarg_failure = f"per-argument fallacy pass failed: {enrich_err}"
            logger.warning(
                "Per-argument enrichment failed, keeping wide-net results only: %s",
                enrich_err,
            )

        # #2540: no run answered, so there is no result to report, not an
        # empty one. With a wide-net answer, a per-argument failure only
        # degrades it, and the other way round.
        if widenet_failure and not perarg_answered:
            raise FallacyDetectionFailed(
                f"FALLACY_DETECTION_FAILED: tier=llm, reason={widenet_failure}"
                + (f"; {perarg_failure}" if perarg_failure else "")
            )
        _run_failures: List[str] = []
        if widenet_failure:
            _run_failures.append(
                f"wide-net fallacy pass got no answer: {widenet_failure}"
            )
        if perarg_failure:
            _run_failures.append(perarg_failure)
        if _run_failures:
            result["degraded"] = True
            result["last_error"] = "; ".join(
                [e for e in [result.get("last_error"), *_run_failures] if e]
            )
        # #3789 — this pass's own label refusals, named beside the "got no
        # answer" ones. The per-argument pass's line travelled in
        # ``perarg_failure`` above, so only the document count is named here.
        _name_label_refusals(result, _label_refusals, "document fallacy pass")

        # FB-35 (#1121): translate the descent budget-exceeded marker (from the
        # wide-net run and/or the per-argument enrichment) into the canonical
        # degraded/last_error signal so the report + state layer marks the phase
        # degraded. Fail-loud (anti-theater #1019): the fallacy list may be
        # PARTIAL — the agentic descent was cost-capped, never silently truncated.
        _widenet_capped = bool(result.get("descent_budget_exceeded"))
        _perarg_capped = bool(
            "per_arg_result" in locals()
            and isinstance(per_arg_result, dict)
            and per_arg_result.get("descent_budget_exceeded")
        )
        if _widenet_capped or _perarg_capped:
            result["degraded"] = True
            _capped_sources = []
            if _widenet_capped:
                _capped_sources.append("wide-net")
            if _perarg_capped:
                _capped_sources.append("per-argument")
            result["last_error"] = "; ".join(
                e
                for e in [
                    result.get("last_error"),
                    "descent budget exceeded ("
                    + "+".join(_capped_sources)
                    + " capped)",
                ]
                if e
            )
            logger.warning(
                "Fallacy descent cost-capped (FB-35 #1121): %s — results are partial",
                "+".join(_capped_sources),
            )

        # Trace entry for hierarchical fallacy specialist
        _state = context.get("_state_object")
        if _state is not None and result.get("fallacies"):
            _fallacies = result.get("fallacies", [])
            _top_family = ""
            if _fallacies and isinstance(_fallacies[0], dict):
                _top_family = str(
                    _fallacies[0].get("fallacy_type", _fallacies[0].get("type", ""))
                )
            _degraded_note = (
                f" [DEGRADED: {result.get('last_error')} — partial coverage]"
                if result.get("degraded")
                else ""
            )
            _state.add_trace_entry(
                phase="hierarchical_fallacy",
                agent="FallacyDetector",
                reacts_to=["extract"],
                summary=f"{len(_fallacies)} sophismes détectés — famille dominante: {_top_family or 'mixte'}. Analyse taxonomique hiérarchique avec enrichissement per-argument.{_degraded_note}",
            )
        return result  # type: ignore[no-any-return]

    except FallacyDetectionFailed:
        raise
    except (ImportError, RuntimeError, ValueError) as e:
        # Anti-theater mandate (#1019 / RA-1 #1046): fail loud, do NOT silently
        # return empty results that look like "no fallacies found". Callers must
        # handle the absence explicitly (skip the phase, mark degraded, etc.)
        # rather than treating an empty list as a legitimate analysis outcome.
        logger.error(
            "Hierarchical fallacy detection unavailable (tier=%s): %s — FAILING LOUD per #1019/#1046",
            context.get("fallacy_tier", "llm"),
            e,
        )
        raise RuntimeError(
            f"FALLACY_DETECTION_UNAVAILABLE: tier={context.get('fallacy_tier', 'llm')}, reason={e}"
        ) from e
    except Exception as e:
        # Unexpected failures: log full traceback and re-raise so the executor
        # marks this phase as FAILED instead of silently returning empty results.
        # This makes debugging possible when the phase produces 0 fallacies.
        import traceback

        logger.error(
            "Hierarchical fallacy detection failed with unexpected error:\n%s",
            traceback.format_exc(),
        )
        raise


def _merge_fallacy_results(
    wide_fallacies: List[Dict[str, Any]],
    per_arg_fallacies: List[Dict[str, Any]],
    document_site: str = "fallacy_descent",
    second_site: Optional[str] = "fallacy_per_argument",
) -> List[Dict[str, Any]]:
    """Merge wide-net and per-argument results by leaf, or by leaf occurrence.

    #4066: the key is (taxonomy_pk, occurrence), so the arm's two passages of
    one leaf are two entries. With no occurrence key on either side this is
    the old by-PK merge: highest confidence wins, and an unmeasured one (#3029)
    loses but never crashes. An unlocated per-unit answer joins the leaf's
    first passage — it adds its detection path, and never evicts a located
    document entry: the state's occurrence key follows the retained record,
    so that eviction would strip the branch's identity after it survived the
    funnel's own dedup.

    #3105 — each retained fallacy carries ``detection_paths``, the path(s)
    that produced it: ``document_site`` (the descent, or the one-shot when
    that is what the document pass ran) and/or ``second_site``. A fallacy
    both paths found carries both, so the reading record can state each
    site's own share instead of repeating the total under every site.

    ``second_site`` is ``None`` in the full merge: its second list is the
    hybrid tier, which records no reading window — labelling it
    ``fallacy_per_argument`` credited the per-argument pass with findings it
    never made (CI caught it on the #2540 witness). An untagged finding is
    the honest state; the record says « sans origine enregistrée ».

    Tagging is idempotent: an entry that already carries
    ``detection_paths`` was settled by a nested merge (the full tier merges
    the already-merged hierarchical result) and keeps its own provenance.
    Re-tagging it from the caller's list would credit a path that did not
    produce it — the #3105 defect one merge higher.

    #4284 — between two records of one leaf, the one that names its argument
    is kept, whichever is the surer: the document pass names none, and on c30
    it evicted the per-argument finding five times out of seven — the reader
    was left with a fault the run had placed and could no longer say where.
    Confidence decides between two records that both name one, or both none.
    """

    def _names_its_argument(entry: Dict[str, Any]) -> bool:
        source = str(entry.get("source_arg_id") or "")
        return bool(entry.get("target_argument_id")) or (
            bool(source) and source != "whole_text"
        )

    def _outranks(new: Dict[str, Any], kept: Dict[str, Any]) -> bool:
        placed, was_placed = _names_its_argument(new), _names_its_argument(kept)
        if placed != was_placed:
            return placed
        return confidence_outranks(new.get("confidence"), kept.get("confidence"))

    def _settle(entry: Dict[str, Any], path: Optional[str]) -> None:
        """Tag an entry this merge is meeting for the first time."""
        if path and "detection_paths" not in entry:
            entry["detection_paths"] = [path]

    def _absorb(entry: Dict[str, Any], paths: Any) -> None:
        """Union tags onto a winner; never drops an existing path."""
        if not paths:
            return
        current = entry.setdefault("detection_paths", [])
        for path in paths:
            if path not in current:
                current.append(path)

    seen: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for f in wide_fallacies:
        if not isinstance(f, dict):
            continue
        pk, occurrence = merge_identity(f)
        if not pk:
            continue
        key = (pk, occurrence)
        _settle(f, document_site)
        if key not in seen:
            seen[key] = f
        elif _outranks(f, seen[key]):
            # The winner replaces the entry; the loser's tags move with it.
            _absorb(f, seen[key].get("detection_paths"))
            seen[key] = f

    for f in per_arg_fallacies:
        if not isinstance(f, dict):
            continue
        pk, occurrence = merge_identity(f)
        if not pk:
            continue
        key = (pk, occurrence)
        _settle(f, second_site)
        # #4066 — a second-list entry that names no passage (the per-argument
        # walk is never armed) is placed by LEAF, as before the arm: it meets
        # the leaf's first entry, whichever passage that entry names. An entry
        # that names a passage is keyed by that passage alone: aliased to the
        # leaf's first entry, one passage would be filed under another's key.
        if not occurrence and key not in seen:
            key = next((known for known in seen if known[0] == pk), key)
        if key not in seen:
            seen[key] = f
            continue
        prev = seen[key]
        if occurrence or not key[1]:
            outranks = _outranks(f, prev)
        else:
            # A passage-keyed entry is a document occurrence: one that names
            # no passage never replaces it — it adds its path and nothing more.
            outranks = False
        if outranks:
            # The winner replaces the entry; the loser's tags move with it.
            _absorb(f, prev.get("detection_paths"))
            seen[key] = f
        else:
            _absorb(prev, f.get("detection_paths"))

    for entry in seen.values():
        if "detection_paths" in entry:
            entry["detection_paths"] = sorted(set(entry["detection_paths"]))

    return list(seen.values())


# ---------------------------------------------------------------------------
# Fallacy-tier invoke callables (taxonomy / hybrid / full)
# ---------------------------------------------------------------------------


async def _invoke_taxonomy_only_fallacy(
    input_text: str, context: Dict[str, Any]
) -> Dict[str, Any]:
    """Taxonomy-only fallacy detection — no LLM, CI-safe.

    Uses TaxonomySophismDetector for lexical matching against the 400-entry
    CSV taxonomy. Zero API cost. Suitable for quick scans and CI pipelines.
    """
    taxonomy_path = os.path.join(
        os.path.dirname(os.path.dirname(__file__)),
        "data",
        "argumentum_fallacies_taxonomy.csv",
    )
    if not os.path.isfile(taxonomy_path):
        return {
            "fallacies": [],
            "extraction_method": "skipped",
            "reason": "taxonomy file not found",
        }

    try:
        from argumentation_analysis.agents.core.informal.taxonomy_sophism_detector import (
            get_global_detector,
        )

        detector = get_global_detector()
        sophisms = detector.detect_sophisms_from_taxonomy(input_text)

        fallacies = []
        for s in sophisms:
            # The detector writes the row's PK as ``taxonomy_key``. This used to
            # read ``key``, which it never writes, and fell back to the popular
            # name, so ``taxonomy_pk`` carried a name, or "" for the rows that
            # have none. Only 40 of the 1408 rows have a popular name; the
            # others are named by ``text_fr``, which the detector returns as
            # ``description``.
            name = s["nom_vulgarise"] or s["description"]
            fallacies.append(
                {
                    "fallacy_type": name,
                    "type": name,
                    "confidence": s["confidence"],
                    "description": s["description"],
                    "taxonomy_pk": s["taxonomy_key"],
                    "family": s["famille"] or None,
                }
            )

        return {
            "fallacies": fallacies,
            "extraction_method": "taxonomy_lexical",
            "tier": "taxonomy",
        }

    except Exception as e:
        logger.warning("Taxonomy-only fallacy detection failed: %s", e)
        return {
            "fallacies": [],
            "extraction_method": "unavailable",
            "error": str(e),
        }


async def _invoke_hybrid_fallacy(
    input_text: str, context: Dict[str, Any]
) -> Dict[str, Any]:
    """Hybrid fallacy detection — neural+symbolic, optional NLI, no OpenAI.

    Uses FrenchFallacyAdapter with LLM layers disabled. Leverages symbolic
    pattern matching (spaCy) and optionally the NLI zero-shot model.
    """
    try:
        from argumentation_analysis.adapters.french_fallacy_adapter import (
            FrenchFallacyAdapter,
        )

        adapter = FrenchFallacyAdapter(
            enable_symbolic=True,
            enable_nli=False,  # NLI needs model download — keep off for CI
            enable_llm=False,
            enable_self_hosted_llm=False,
            enable_camembert=False,
        )
        # #2806: with no tier able to run (no spaCy French model), an empty
        # list would read as "ran and found nothing".
        if not adapter.get_available_tiers():
            return {
                "fallacies": [],
                "extraction_method": "unavailable",
                "error": "no hybrid tier can run (symbolic tier needs a spaCy French model)",
            }
        result = adapter.detect(input_text)

        # #2806: the adapter's contract (``FallacyAnalysisResult.to_dict``) puts
        # its detections under ``detected_fallacies``, a dict keyed by fallacy
        # type. This used to read ``fallacies``/``detections``, keys the adapter
        # never produces, so the hybrid tier answered 0 on every input.
        fallacies = [
            {
                "fallacy_type": fallacy_type,
                "type": fallacy_type,
                "confidence": detection["confidence"],
                "description": detection.get("description") or "",
                "taxonomy_pk": detection.get("taxonomy_pk"),
                "matched_rule": detection.get("matched_rule"),
                "source_tier": detection.get("source", "hybrid"),
            }
            for fallacy_type, detection in result["detected_fallacies"].items()
        ]

        return {
            "fallacies": fallacies,
            "extraction_method": "hybrid_neural_symbolic",
            "tier": "hybrid",
        }

    except ImportError as e:
        logger.warning("FrenchFallacyAdapter unavailable: %s", e)
        return {
            "fallacies": [],
            "extraction_method": "unavailable",
            "error": str(e),
        }
    except Exception as e:
        logger.warning("Hybrid fallacy detection failed: %s", e)
        return {
            "fallacies": [],
            "extraction_method": "unavailable",
            "error": str(e),
        }


async def _invoke_full_fallacy(
    input_text: str, context: Dict[str, Any]
) -> Dict[str, Any]:
    """Full fallacy detection — all strategies merged, deduplicated.

    Runs the LLM iterative deepening pass (default) + hybrid pass, then
    merges results by taxonomy_pk, keeping highest confidence per unique
    fallacy. Maximum recall at maximum cost.
    """
    # Run LLM pass (default tier) — may raise RuntimeError if unavailable
    llm_context = {**context, "fallacy_tier": "llm"}
    llm_result: Dict[str, Any] = {}
    llm_failure: Optional[str] = None
    try:
        llm_result = await _invoke_hierarchical_fallacy(input_text, llm_context)
        llm_fallacies = llm_result.get("fallacies", [])
    except RuntimeError as e:
        llm_failure = str(e)
        logger.warning(
            "LLM tier did not run in full merge — proceeding with hybrid only: %s",
            e,
        )
        llm_fallacies = []

    # Run hybrid pass
    hybrid_result = await _invoke_hybrid_fallacy(input_text, context)
    hybrid_fallacies = hybrid_result.get("fallacies", [])
    hybrid_failure: Optional[str] = None
    if hybrid_result.get("extraction_method") == "unavailable":
        hybrid_failure = str(hybrid_result.get("error") or "unavailable")

    # #2540: neither tier ran, so there is nothing to merge.
    if llm_failure and hybrid_failure:
        reason = f"tier=full, llm: {llm_failure}; hybrid: {hybrid_failure}"
        if llm_failure.startswith("FALLACY_DETECTION_UNAVAILABLE"):
            raise RuntimeError(f"FALLACY_DETECTION_UNAVAILABLE: {reason}")
        raise FallacyDetectionFailed(f"FALLACY_DETECTION_FAILED: {reason}")

    # Merge by taxonomy_pk (or fallacy_type as fallback), keep highest confidence.
    # #3105: ``second_site=None`` — the hybrid tier records no reading window,
    # so its findings stay untagged (« sans origine enregistrée » in the
    # record) instead of being credited to the per-argument pass. The LLM
    # entries arrive already tagged by the nested hierarchical merge and keep
    # their own provenance.
    merged = _merge_fallacy_results(llm_fallacies, hybrid_fallacies, second_site=None)

    logger.info(
        "Full fallacy merge: llm=%d, hybrid=%d, merged=%d",
        len(llm_fallacies),
        len(hybrid_fallacies),
        len(merged),
    )

    # FB-35 (#1121): propagate the descent budget-exceeded / degraded signal
    # from the LLM tier into the full-merged result so the report + state layer
    # sees it (the hybrid pass is bounded and cannot trip the agentic descent
    # breaker; only the LLM tier can).
    full_result: Dict[str, Any] = {
        "fallacies": merged,
        "extraction_method": "full_merged",
        "tier": "full",
        "llm_count": len(llm_fallacies),
        "hybrid_count": len(hybrid_fallacies),
    }
    _degradations: List[str] = []
    if llm_result.get("descent_budget_exceeded") or llm_result.get("degraded"):
        full_result["descent_budget_exceeded"] = bool(
            llm_result.get("descent_budget_exceeded")
        )
        _degradations.append(llm_result.get("last_error", "descent budget exceeded"))
    # #2540: a tier that did not run is named, with its reason.
    if llm_failure:
        _degradations.append(f"llm tier did not run: {llm_failure}")
    if hybrid_failure:
        _degradations.append(f"hybrid tier did not run: {hybrid_failure}")
    if _degradations:
        full_result["degraded"] = True
        full_result["last_error"] = "; ".join(_degradations)
    # FB-35 (#1121): propagate the descent-call diagnostic so verification can
    # confirm the breaker's margin on normal corpora (calls made vs budget).
    if "descent_calls_made" in llm_result:
        full_result["descent_calls_made"] = llm_result["descent_calls_made"]
    return full_result


def _record_per_argument_reading(
    context: Dict[str, Any],
    arguments: List[Tuple[str, str]],
) -> None:
    """#3105 — record the per-argument pass as its own reading site.

    This pass reads whole UNITS, never a document head: recording a
    unit-relative window as a document bound would be false (the reason the
    plugin instances above stay stateless, #2850 lot 7). The site therefore
    carries what it read — units read out of the population, and the span
    the read units cover — so the reading record credits these detections to
    this path instead of the descent line absorbing the union.

    #3393 — the span is computed in DOCUMENT coordinates, from the offsets
    the state's own locate rule recorded. It used to ``find`` each needle in
    the phase's ``input_text``, which is a WINDOW of the document: the
    offsets were window-relative, and the record rendered « 0.00–0.03 »
    next to the other sites' 0.00–1.00 for the same units (measured on the
    panel). A unit without a recorded offset claims no position (#3099) —
    no fallback to a search, the state's offsets are the only truth here.

    Silent when no state is reachable, the same rule as every reading site
    (``_record_window`` no-ops without a state).
    """
    state: Any = reading_state_from_context(context)
    if state is None:
        return
    prov = getattr(state, "argument_provenance", None)
    # #4115 — out of how many: the population the selection drew from, which
    # the coverage recorded just before. It holds the units anchored on named
    # moves, the provenance table does not: a report said « 15 units out of
    # 11 ». The table answers when no coverage exists, never below what was read.
    coverage = getattr(state, "analysis_coverage", None)
    selection = (
        coverage.get("fallacy_per_argument") if isinstance(coverage, dict) else None
    )
    population = selection.get("N") if isinstance(selection, dict) else None
    if not isinstance(population, int) or isinstance(population, bool):
        population = len(prov) if isinstance(prov, dict) else 0
    unit_total = max(population, len(arguments))
    source_total = len(getattr(state, "raw_text", "") or "")
    spans: List[Tuple[int, int]] = []
    for arg_id, arg_text in arguments:
        entry = prov.get(arg_id) if isinstance(prov, dict) else None
        if not isinstance(entry, dict):
            continue
        off = entry.get("offset")
        if isinstance(off, int) and not isinstance(off, bool) and off >= 0:
            end = off + len((arg_text or "").strip())
            if source_total:
                end = min(end, source_total)
            spans.append((off, end))
    extra: Dict[str, Any] = {
        "units": len(arguments),
        "unit_total": unit_total,
    }
    if spans:
        extra["span_lo"] = min(s for s, _ in spans)
        extra["span_hi"] = max(e for _, e in spans)
    span_lo = int(extra.get("span_lo", 0) or 0)
    state.record_reading_window(
        "fallacy_per_argument",
        WindowSelection(
            offset=span_lo,
            window=max(int(extra.get("span_hi", 0) or 0) - span_lo, 0),
            status=STATUS_SELECTED,
        ),
        extra=extra,
    )


def _record_per_argument_outcomes(
    context: Dict[str, Any], outcomes: Dict[str, int]
) -> None:
    """#3558 — the pass's per-unit conclusion, beside the units it selected.

    The selection record (#2966) says WHICH units the pass submitted; this
    key says what it CONCLUDED on each — the findings it kept, ``0`` meaning
    examined and clean, a recorded judgment the render and the tracer read.
    Without it the conclusions lived only in ``identified_fallacies``, keyed
    by target, so an examined unit with no finding left no trace that it was
    judged at all.

    Set directly on the coverage entry the selection wrote (same units, same
    run — no geometry to recompute), NOT through ``record_analysis_coverage``
    which rebuilds the entry from scratch; the one writer that rebuilds it
    (#3326, the winner reading) carries the key through its rebuild.

    Silent when no state is reachable or the selection left no record — the
    same rule as every reading site.
    """
    state: Any = context.get("_state_object")
    if state is None:
        return
    coverage = getattr(state, "analysis_coverage", None)
    record = (
        coverage.get("fallacy_per_argument") if isinstance(coverage, dict) else None
    )
    if not isinstance(record, dict) or not outcomes:
        return
    record["per_unit_outcomes"] = {str(k): int(v) for k, v in outcomes.items()}


def _record_walk_outcomes(
    context: Dict[str, Any], walk_record: WalkRecord, pass_name: str
) -> None:
    """#3948 — how the branches of the pass's walks ended, on the coverage entry.

    The per-unit walks are the only ones that read the document's statements
    (#3416), and a branch the document refutes ends as ``refuted_by_document``
    with the cited sentence. That end used to stay in the plugin's answer.

    The pass replaces its own measure and keeps the other pass's — the rule
    of its sibling ``per_unit_outcomes`` — set directly on the entry for the
    same reason: no geometry to recompute, and the one writer that rebuilds
    the entry (#3326) carries both keys through its rebuild.

    Silent when no state is reachable, the selection left no record, or no
    walk named an outcome — the same rule as every reading site.
    """
    state: Any = context.get("_state_object")
    if state is None:
        return
    coverage = getattr(state, "analysis_coverage", None)
    record = (
        coverage.get("fallacy_per_argument") if isinstance(coverage, dict) else None
    )
    if not isinstance(record, dict) or not walk_record:
        return
    merged = WalkRecord.from_mapping(record).without_pass(pass_name)
    merged.merge(walk_record)
    record.update(merged.fields())


def _record_logic_units_reading(state_obj: Any, site: str, selection: Any) -> None:
    """#3136 — the logic arms' formulas come from k stratified UNITS.

    The head reading (pass 1) only fixed the vocabulary; the formulas cite
    ``formula_sources`` over units spread across the whole text, which the
    4000-char head cannot have produced. Mirrors ``_record_per_argument_reading``
    (#3105): the site carries how many units were translated, out of how
    many, and the span those units cover — computed from the offsets the
    selector resolved, never from the head. Silent when the state cannot
    record, the same rule as every reading site.
    """
    if state_obj is None:
        return
    if not hasattr(state_obj, "record_reading_window"):
        return
    offsets = [
        u.offset
        for u in selection.selected
        if isinstance(u.offset, int) and not isinstance(u.offset, bool)
    ]
    span_hi = 0
    for unit in selection.selected:
        if isinstance(unit.offset, int) and not isinstance(unit.offset, bool):
            span_hi = max(span_hi, unit.offset + len(unit.text or ""))
    span_lo = min(offsets) if offsets else 0
    extra: Dict[str, Any] = {
        "units": selection.k,
        "unit_total": selection.n_total,
    }
    # The offsets live in the STATE's text coordinates — the record renders
    # them as fractions of ``state.raw_text``, so clamp to that same length
    # (#1737: the phase payload may carry a prepended directive).
    source_total = len(getattr(state_obj, "raw_text", "") or "")
    if offsets:
        extra["span_lo"] = span_lo
        extra["span_hi"] = min(span_hi, source_total) if source_total else span_hi
    state_obj.record_reading_window(
        site,
        WindowSelection(
            offset=span_lo,
            window=max(extra.get("span_hi", 0) - span_lo, 0),
            status=STATUS_SELECTED,
        ),
        extra=extra,
    )


def _positioned_unit_entry(state: Any, unit_id: str) -> Optional[Dict[str, Any]]:
    """#3741 — the entry that PLACES ``unit_id`` in the document, or ``None``.

    The state's provenance entry when it carries an integer offset; else the
    record of an anchored unit (#3518), whose position the ONE producer
    carries instead of provenance. A reader that must not read an anchored
    unit as unplaced reads THIS, so the frame readers below and the coverage
    route cannot disagree on where a unit is.

    ``None`` — no state, no entry of either kind — keeps every caller's
    pre-#3741 prompt byte for byte.
    """
    if state is None:
        return None
    provenance = getattr(state, "argument_provenance", None)
    entry = provenance.get(unit_id) if isinstance(provenance, dict) else None
    if isinstance(entry, dict):
        offset = entry.get("offset")
        if isinstance(offset, int) and not isinstance(offset, bool):
            return entry
    try:
        return anchored_unit_record(state, unit_id)
    except (AttributeError, KeyError, TypeError, ValueError) as exc:
        # A malformed STATE (a field of the wrong shape) must never sink the
        # walk: the unit then reads as unplaced, and the warning names the
        # field. Anything else is a defect of the reader itself and raises —
        # a blanket ``except Exception`` here would file a broken producer
        # under "no record" and the walk would go on without its frame.
        logger.warning(
            "anchored unit record unavailable for %s: %s: %s",
            unit_id,
            type(exc).__name__,
            exc,
        )
        return None


def _document_statements_for_unit(
    state: Any, unit_id: str, unit_text: str
) -> List[Dict[str, str]]:
    """#3416 — the document's own words about ONE unit's claim, or ``[]``.

    Reads the first reading's recorded concessions (``state.defining_moves``)
    against the unit's PROVENANCE entry — offset AND source quote, the one
    extent rule of #3502 — and keeps the ones that overlap the unit's passage
    or sit immediately after it (``document_statements_for_unit``).
    Offsets come from ``state.argument_provenance`` — never from a search of
    the unit text in the document: repeated phrases would cite the wrong
    sentence, and a wrong citation is worse than none (#1019).

    No state, no provenance, no offset ⇒ ``[]``, and the descent then emits
    its pre-#3416 prompts byte for byte.

    #3741 — an anchored unit (#3518) still reads ``[]`` here, and that is
    NAMED, not fixed: the record's position answers the same question
    (``_positioned_unit_entry``), but ``document_statements_for_unit`` has no
    identity exclusion — an anchored unit IS its move, so a concession at the
    same span would be handed to the walk as « the document itself says,
    from outside the unit above » while quoting the unit. The ordinary path
    has the same edge (a unit overlapping its own concession). Own issue,
    measured before any change here.
    """
    if state is None:
        return []
    provenance = getattr(state, "argument_provenance", None)
    entry = provenance.get(unit_id) if isinstance(provenance, dict) else None
    offset = entry.get("offset") if isinstance(entry, dict) else None
    if not isinstance(offset, int) or isinstance(offset, bool):
        return []
    try:
        from argumentation_analysis.agents.core.reading.first_reading import (
            document_statements_for_unit,
        )

        return document_statements_for_unit(state, entry, unit_text=unit_text)
    except Exception as exc:  # a reading helper must never sink the walk
        logger.warning(
            "document statements unavailable for %s: %s: %s",
            unit_id,
            type(exc).__name__,
            exc,
        )
        return []


def _document_frame_for_unit(
    state: Any, unit_id: str, unit_text: str
) -> Dict[str, str]:
    """#3428 — the document's frame AROUND one unit, or ``{}``.

    The per-unit descent reads the extracted unit alone; cycle 2 measured
    what that loses (a unit cut from its sentence drops the antecedent and
    the premises around it; a paraphrase drops the document's own
    modality). This wrapper reads the unit's PROVENANCE — offset AND
    ``source_quote``, the verbatim passage a paraphrase restates — and
    hands ``first_reading.document_frame_for_unit`` the local cut: the
    sentences before it (whole ones, up to the frame's cap — #3741), the
    sentence after, the verbatim quote. Deterministic
    and local, no second call (#3428 anti-pendulum).

    No state, no provenance, no offset ⇒ ``{}``, and the descent then emits
    its pre-#3428 prompts byte for byte (the #3416 convention).

    #3741 — an anchored unit (#3518) has no provenance entry: its position
    rides the unit the ONE producer builds, and ``_positioned_unit_entry``
    reads it from there. Measured on the panel: before this, the frame was
    empty for EVERY anchored unit — #3428's premise window, #3557's speaker
    tag and #3742's editorial note were all silent on exactly the units the
    inventory supplied.
    """
    if state is None:
        return {}
    entry = _positioned_unit_entry(state, unit_id)
    if entry is None:
        return {}
    offset = entry.get("offset")
    if not isinstance(offset, int) or isinstance(offset, bool):
        return {}
    source_quote = entry.get("source_quote") if isinstance(entry, dict) else None
    try:
        from argumentation_analysis.agents.core.reading.first_reading import (
            document_frame_for_unit,
        )

        return document_frame_for_unit(
            state,
            unit_text=unit_text,
            offset=offset,
            source_quote=str(source_quote).strip() if source_quote else None,
        )
    except Exception as exc:  # a reading helper must never sink the walk
        logger.warning(
            "document frame unavailable for %s: %s: %s",
            unit_id,
            type(exc).__name__,
            exc,
        )
        return {}


def _stated_author_for_unit(state: Any, unit_id: Any) -> Optional[str]:
    """#3747 — whose move the unit's EXTRACTION says the unit is, or ``None``.

    The per-unit fallacy walk attributes; the extraction pass had already read
    whose move each unit is (``argument_provenance[unit]["move_author"]``,
    #3754), and the walk was never told it. Measured on cycle 25: the two
    readings diverged on 20 of 21 records, with nothing naming it. This hands
    the walk that one reading — as #3416 and #3428 handed it the document's
    statements and its frame — and the walk keeps the right to answer another
    author (anti-pendule: the extraction is a reading too).

    Read through the closed vocabulary's gate, and from the ONE place the
    state's door reads it when it writes ``author_disagreement``
    (``add_fallacy``): the field and the count must not decide on two
    sources. An anchored unit (#3518) has no provenance entry and states no
    author: it is told nothing and counted nowhere. No state, no entry, no
    author or a value outside the table ⇒ ``None`` — the walk is then told
    nothing, never a default, and its prompts do not move.
    """
    if state is None:
        return None
    provenance = getattr(state, "argument_provenance", None)
    entry = provenance.get(unit_id) if isinstance(provenance, dict) else None
    if not isinstance(entry, dict):
        return None
    return normalize_move_author(entry.get("move_author")) or None


async def _walk_single_fallacy_unit(
    arg_text: str,
    arg_id: str,
    shared_llm_service: Any,
    taxonomy_path: str,
    document_statements: Any = None,
    document_frame: Any = None,
    stated_author: Optional[str] = None,
) -> Dict[str, Any]:
    """Walk ONE unit through the hierarchical fallacy plugin (#3310 #3326).

    Extracted from the per-argument harness so the post-vote winner reading
    (#3326) runs the SAME walk — one implementation of "read this unit for
    fallacies", two callers. A walk that gets no answer returns its error
    payload, and the CALLER decides what that means for its record (a
    targeted reading never lands a failed walk in the coverage record).

    On timeout, retry once with the fast one-shot path before giving up
    (#652 Track II). The full guided analysis (wide-net + iterative
    deepening) is several LLM calls and exceeds budget under API latency;
    returning empty here directly starves the report's fallacy section AND
    the convergence layer (fallacy is one of its inputs). The one-shot is a
    single taxonomy-mapped call, so it recovers recall cheaply when the API
    is slow.

    #3416 — ``document_statements`` carries the document's OWN words about
    the unit's claim (a concession the first reading recorded, or the
    passage that follows the unit), verbatim. The descent reads them before
    confirming a guarded family, and cites them when they refute the
    attribution. Computing them is the CALLER's job: only the caller holds
    the state (offsets, provenance, defining moves), and a walk that guessed
    its own offsets would cite the wrong sentence. ``None`` keeps every
    prompt byte-identical to the pre-#3416 path.

    #3428 — ``document_frame`` carries the document's frame AROUND the unit
    (the whole sentences before the unit, up to the frame's cap (#3741),
    the sentence after, and the verbatim passage a
    paraphrase restates, from the unit's provenance). The descent reads it
    with the unit and judges the claim AS STATED — its modality, a
    conditional frame, irony, a pronoun's antecedent. Same rule as the
    statements: the CALLER computes it (only the caller holds the state),
    and ``None`` keeps every prompt byte-identical to the pre-#3428 path.

    #3747 — ``stated_author`` is whose move the unit's EXTRACTION says the
    unit is (:func:`_stated_author_for_unit`). It rides both calls — the
    guided one and the one-shot retry — as one reading, not a ruling: the
    walk may answer another author, and says so by the ``move_author`` it
    states. Given, it is stamped on the answer as
    :data:`~argumentation_analysis.orchestration.walk_outcomes.STATED_MOVE_AUTHOR_KEY`,
    so the pass folds the disagreement from the answer alone (the walk's
    findings state the author they answered). ``None`` — untold — stamps
    nothing and keeps every prompt byte-identical.

    D1a (#1167): enrich every emitted fallacy with the grounded arg link so
    the state writer (_write_hierarchical_fallacy_to_state) can attach it to
    arg_1..N. The plugin's IdentifiedFallacy model has ``problematic_quote``
    but the descent never populates it and the confirm_fallacy tool emits no
    quote; without this enrichment the fallacies arrive orphaned ({type,
    justification} only) and the writer's text-match fallbacks cannot link
    them. We attach:
      - ``target_argument`` = arg_id (a real id from state.identified_
        arguments, or "arg_N" from the extract phase) — the writer resolves
        it by direct ID match;
      - ``problematic_quote`` = a verbatim span capped from the argument
        text (privacy: stays in-memory in the state, results are gitignored)
        — the writer's text-match fallback anchor.
    This surfaces what the descent already grounded (which argument it
    analyzed) — it does NOT fabricate family/target (anti-pendule).

    #1633 — TRAP, read before adding a consumer of this field: the
    ``target_argument`` written here is an IDENTIFIER, while the
    ``target_argument`` of ``phase_counter_output`` is FREE TEXT (see the
    counter-argument system prompt: ``"target_argument": "which argument"``).
    Same name, two meanings, two payloads. A consumer that feeds this value
    to a substring match silently matches nothing — that is exactly how the
    #289 quality penalty went unapplied from its introduction until #1633,
    and how the Dung attack graph was built by positional pairing until
    #1629. Resolve it with ``_resolve_target_argument_index`` /
    ``_resolve_target_argument_id``; do not text-match it.
    """

    def _enrich_fallacies(res: Dict[str, Any]) -> None:
        """Attach grounded arg link to each fallacy dict in-place."""
        fallacies = res.get("fallacies")
        if not isinstance(fallacies, list):
            return
        # Verbatim span: cap to keep the quote a tight anchor (privacy +
        # match precision — the writer matches on desc[:60] prefixes).
        # NB: the field name ``problematic_quote`` matches the
        # IdentifiedFallacy schema, but here it is NOT the exact
        # fallacious phrase — it is a match anchor (the argument's
        # leading text) used by the writer for ID resolution only, and
        # is never persisted into the narrated report.
        quote_span = arg_text.strip()[:200]
        for f in fallacies:
            if not isinstance(f, dict):
                continue
            # Do not overwrite an explicit plugin-provided target.
            if not f.get("target_argument"):
                f["target_argument"] = arg_id
            if not f.get("problematic_quote") and quote_span:
                f["problematic_quote"] = quote_span

    plugin = None
    try:
        from semantic_kernel.kernel import Kernel
        from argumentation_analysis.plugins.fallacy_workflow_plugin import (
            FallacyWorkflowPlugin,
        )

        master_kernel = Kernel()
        master_kernel.add_service(shared_llm_service)

        plugin = FallacyWorkflowPlugin(
            master_kernel=master_kernel,
            llm_service=shared_llm_service,
            taxonomy_file_path=taxonomy_path,
            # #2850 lot 7 — deliberately stateless: this instance
            # reads ONE unit, and the reading record is
            # document-scoped (every line renders "k of N chars"
            # against the document) — a unit-relative read recorded
            # there would render as a false document bound.
            # #4066 — this walk reads ONE unit, and the arm's occurrence
            # keys are document-absolute: a unit's occurrence must not
            # pretend to be one. Pinned here for every caller (the
            # per-argument pass and the vote winners' reading alike), never
            # read from the environment.
            widenet_occurrences="off",
        )

        result_json = await asyncio.wait_for(
            plugin.run_guided_analysis(
                argument_text=arg_text,
                document_statements=document_statements,
                document_frame=document_frame,
                # #3584 — this is the per-argument pass: a unit may hold no
                # proposition at all, so its one-shot fallback is allowed to
                # answer "none" (the document pass keeps its byte-identical
                # pre-#3584 prompt).
                allow_no_proposition=True,
                # #3747 — the unit's stated author, as one reading.
                stated_author=stated_author,
            ),
            timeout=scaled(120.0),
        )
        result: Dict[str, Any] = json.loads(result_json)
        result["source_arg_id"] = arg_id
        if stated_author is not None:
            # #3747 — what this walk was told, for the pass to fold against
            # what the walk answered.
            result[STATED_MOVE_AUTHOR_KEY] = stated_author
        _enrich_fallacies(result)
        return result
    except asyncio.TimeoutError:
        logger.warning(
            "Timeout analyzing argument %s — retrying with fast one-shot",
            arg_id,
        )
        if plugin is not None:
            try:
                oneshot_json = await asyncio.wait_for(
                    plugin.run_guided_analysis(
                        argument_text=arg_text,
                        use_one_shot=True,
                        document_statements=document_statements,
                        document_frame=document_frame,
                        # #3584 — per-argument timeout fallback: same
                        # abstention offer as the guided call above.
                        allow_no_proposition=True,
                        # #3747 — the same reading, on the fallback.
                        stated_author=stated_author,
                    ),
                    timeout=scaled(45.0),
                )
                oneshot: Dict[str, Any] = json.loads(oneshot_json)
                oneshot["source_arg_id"] = arg_id
                if stated_author is not None:
                    oneshot[STATED_MOVE_AUTHOR_KEY] = stated_author  # #3747
                oneshot["timed_out_fallback"] = True
                _enrich_fallacies(oneshot)
                return oneshot
            except Exception as e:
                logger.warning(
                    "One-shot fallback also failed for argument %s: %s",
                    arg_id,
                    e,
                )
        return {"fallacies": [], "source_arg_id": arg_id, "timed_out": True}
    except Exception as e:
        logger.warning("Error analyzing argument %s: %s", arg_id, e)
        return {"fallacies": [], "source_arg_id": arg_id, "error": str(e)}


async def _invoke_fallacy_winner_reading(
    input_text: str, context: Dict[str, Any]
) -> Dict[str, Any]:
    """#3326 — walk the vote winners the fallacy pass never examined.

    The vote's options (quality, k=8) and the per-argument fallacy sample
    (k=10) are two stratified draws sharing a constant 3 units; the winner
    came from the vote's population and fell outside the fallacy sample on
    every measured pass — the conclusion leaned on the one unit whose
    soundness the run never checked. This phase runs AFTER the vote
    (``depends_on=["governance"]``, measured one to five DAG levels later
    depending on the workflow) and walks each CITED winner — the leader
    plus the divergents, the same set Act III names (#2969) — that is
    outside ``analysis_coverage["fallacy_per_argument"]["unit_ids"]``.

    Honesty rules (#1019):
    - a winner already in the sample is NEVER read twice (issue DoD
      control) — it lands in ``already_examined``;
    - a walk that got no answer never lands in the record: only answered
      walks populate ``examined_ids``, and only ``examined_ids`` grow the
      coverage record (in the state writer);
    - the walk count is capped at 3 (the measured divergence bound, 1–3
      cited winners per run): a wider divergence is a vote anomaly to
      surface (``capped_winners``), not a reading mandate;
    - a winner with no unit text is ``untracked`` — never fabricated;
    - no vote at all ⇒ a no-op output, not a degraded one: the phase is
      optional and its absence of work is honest;
    - #3948 — every ANSWERED walk's branch outcomes ride the output
      (``branch_outcomes``, ``branch_refutations``): a refusal that cites
      the document reaches the state by this route, not by ``examined_ids``.
    """
    state = context.get("_state_object")
    output: Dict[str, Any] = {
        "fallacies": [],
        "examined_ids": [],
        "already_examined": [],
        "cited_winners": [],
        "capped_winners": [],
        "untracked_winners": [],
        "exploration_method": "winner_targeted",
        "extraction_method": "winner_targeted",
    }
    if state is None:
        output["skipped_reason"] = "no state object"
        return output

    # The cited winners: leader + divergents, from the LAST non-trivial
    # decision — the same projection Act III frames on (#2969).
    cited: List[str] = []
    for d in getattr(state, "governance_decisions", None) or []:
        if not isinstance(d, dict):
            continue
        leader = str(d.get("winner", "")).strip()
        if leader and leader != "N/A":
            cited = [leader]
            for w in d.get("winners") or []:
                ws = str(w).strip()
                if ws and ws != "N/A" and ws not in cited:
                    cited.append(ws)
    output["cited_winners"] = cited
    if not cited:
        return output

    record = state.analysis_coverage.get("fallacy_per_argument")
    examined = (
        {str(u) for u in record.get("unit_ids") or []}
        if isinstance(record, dict)
        else set()
    )
    output["already_examined"] = [w for w in cited if w in examined]
    missing = [w for w in cited if w not in examined]
    output["capped_winners"] = missing[3:]
    to_read = missing[:3]

    taxonomy_path = os.path.join(
        os.path.dirname(os.path.dirname(__file__)),
        "data",
        "argumentum_fallacies_taxonomy.csv",
    )
    if not os.path.isfile(taxonomy_path):
        output["degraded"] = True
        output["last_error"] = "taxonomy file not found"
        return output

    untracked = [
        w
        for w in to_read
        if not str(getattr(state, "identified_arguments", {}).get(w, "")).strip()
    ]
    output["untracked_winners"] = untracked
    walkable = [w for w in to_read if w not in untracked]
    if not walkable:
        if untracked:
            output["degraded"] = True
            output["last_error"] = f"{len(untracked)} cited winner(s) have no unit text"
        return output

    from argumentation_analysis.core.llm_service import create_llm_service

    shared_llm_service = create_llm_service(
        service_id="fallacy_winner_reading",
        force_authentic=True,
    )
    walks = await asyncio.gather(
        *(
            _walk_single_fallacy_unit(
                str(state.identified_arguments[w]).strip(),
                w,
                shared_llm_service,
                taxonomy_path,
                # #3416 — the same document words the per-argument sample
                # gets: the winner reading is the same walk, so it must not
                # read a different caveat for the same document.
                document_statements=_document_statements_for_unit(
                    state, w, str(state.identified_arguments[w]).strip()
                ),
                # #3428 — the same document frame the per-argument sample
                # gets: the winner reading is the same walk, so it must not
                # read a different window for the same unit.
                document_frame=_document_frame_for_unit(
                    state, w, str(state.identified_arguments[w]).strip()
                ),
                # #3747 — the unit's stated author, as one reading: the
                # winner reading is the same walk, so it is told the same.
                stated_author=_stated_author_for_unit(state, w),
            )
            for w in walkable
        ),
        return_exceptions=True,
    )

    failures: List[str] = []
    examined_now: List[str] = []
    all_fallacies: List[Dict[str, Any]] = []
    # #3789 — the walks whose reply stated no text label, by type received.
    label_refusals: Dict[str, int] = {}
    # #3948 — how the branches of the answered walks ended.
    walk_record = WalkRecord()
    for w, result in zip(walkable, walks):
        if isinstance(result, BaseException):
            failures.append(f"{w}: {type(result).__name__}: {result}")
            continue
        why = _unanswered(result)
        if why:
            failures.append(f"{w}: {why}")
            continue
        # #3948 — the walk answered: its branches' ends are recorded, the
        # refusals that cite the document above all (#3416) — whether or not
        # its reply filed a finding.
        walk_record.fold(w, PASS_WINNER_READING, result)
        if _merge_label_refusals(label_refusals, result):
            # #3789 — the walk answered, and its reply stated no text label:
            # nothing was filed and nothing was concluded. Not ``failures``
            # (those mean "got no answer"; this reply came), and not
            # ``examined_now`` either: every id there concludes "examined, no
            # finding" in the coverage record (#3326, #3558), and ``0`` is a
            # judgment the render prints as "examinée, aucun procédé retenu".
            # The unit stays without a verdict, and the status names why.
            logger.warning(
                "Winner walk %s: the one-shot reply stated no text label (#3789)",
                w,
            )
        else:
            examined_now.append(w)
        for f in result.get("fallacies", []):
            if isinstance(f, dict):
                f["source_arg_id"] = w
                # #3105 — the same walk, the same site vocabulary: this IS
                # the per-argument reading, targeted after the vote.
                f["detection_paths"] = ["fallacy_per_argument"]
                all_fallacies.append(f)
    output["fallacies"] = all_fallacies
    output["examined_ids"] = examined_now
    # #3948 — the branches of the answered walks, for the writer to merge
    # into the coverage entry. #3747 — written through the record's own
    # ``fields()``, one key per measure actually held: gated on the record
    # alone, a disagreement with no branch outcome would have written an
    # EMPTY ``branch_outcomes`` beside it (the witness caught it). Each key
    # is absent when nothing was measured: the output then reads exactly as
    # before #3948, and a disagreement alone rides alone.
    walk_fields = walk_record.fields()
    if walk_fields:
        output.update(walk_fields)
    if failures:
        output["degraded"] = True
        output["failed_walks"] = len(failures)
        output["last_error"] = (
            f"{len(failures)}/{len(walkable)} winner walk(s) got no answer: "
            f"{failures[0]}"
        )
    # #3789 — named for what it is, not counted as a walk without an answer.
    _name_label_refusals(output, label_refusals, "winner fallacy reading")
    if examined_now or failures or untracked or label_refusals:
        logger.info(
            "Winner-targeted fallacy reading: %d walked (%d findings), "
            "%d already examined, %d failed, %d untracked, %d capped",
            len(examined_now),
            len(all_fallacies),
            len(output["already_examined"]),
            len(failures),
            len(untracked),
            len(output["capped_winners"]),
        )
    return output


async def _invoke_hierarchical_fallacy_per_argument(
    input_text: str, context: Dict[str, Any]
) -> Dict[str, Any]:
    """Parent harness: run hierarchical fallacy detection per-argument in parallel (#578 tier 3).

    Extracts individual arguments from the input text, then invokes
    FallacyWorkflowPlugin.run_guided_analysis() in parallel via asyncio.gather
    for each argument. This is the tier 3 parent harness that complements
    tier 1 (wide-net Phase 1) and tier 2 (parallel deepening Phase 2) inside
    the plugin itself.

    Falls back to single-text analysis if argument extraction is unavailable.
    """
    taxonomy_path = os.path.join(
        os.path.dirname(os.path.dirname(__file__)),
        "data",
        "argumentum_fallacies_taxonomy.csv",
    )
    if not os.path.isfile(taxonomy_path):
        logger.warning(
            "Taxonomy CSV not found at %s — per-argument fallacy detection skipped",
            taxonomy_path,
        )
        return {
            "fallacies": [],
            "exploration_method": "skipped",
            "reason": "taxonomy file not found",
        }

    try:
        from argumentation_analysis.core.llm_service import create_llm_service

        # #3416 — the state is the only holder of the unit offsets and of the
        # first reading's moves; read it ONCE, so every walk of this pass
        # computes its document statements the same way.
        state_obj = context.get("_state_object")

        # Extract individual arguments from context or input text
        arguments = _extract_arguments_for_parallel(input_text, context)

        if not arguments:
            # FB-36 (#1123): do NOT recurse into _invoke_hierarchical_fallacy
            # here. This per-argument pass is invoked AFTER the wide-net "llm"
            # descent already ran (its results are merged by the caller at the
            # ``_merge_fallacy_results`` site), so re-entering the wide-net path
            # is redundant — and worse, that path calls THIS function again, so
            # with no extractable arguments (no state args, no
            # ``phase_extract_output``, no ``\n\n`` paragraph breaks — e.g. an
            # encrypted corpus loaded as a single block) it recurses
            # indefinitely. That infinite loop is the doc_A spectacular+full
            # >2h hang (ruled out of the descent by FB-35, isolated here).
            # Return fail-loud instead: the caller keeps the wide-net fallacies
            # and the per-arg pass is marked degraded (anti-theater #1019).
            logger.warning(
                "Per-argument fallacy harness found no extractable arguments "
                "(no state args / no phase_extract_output / no \\n\\n paragraph "
                "breaks) — skipping per-argument pass fail-loud (FB-36 #1123, "
                "no recursion). In a full pipeline this means the extract "
                "phase produced no splittable arguments for this input; the "
                "wide-net result is retained by the caller."
            )
            return {
                "fallacies": [],
                "exploration_method": "per_argument_skipped_no_args",
                "per_argument_skipped": True,
                "degraded": True,
                "last_error": (
                    "no arguments extracted for per-argument fallacy "
                    "(wide-net result retained by caller)"
                ),
            }

        logger.info(
            "Parent harness: running parallel fallacy detection on %d arguments",
            len(arguments),
        )

        # Route through create_llm_service so the OpenRouter toggle applies (see
        # _invoke_hierarchical_fallacy). Build the service once and share it across
        # the per-argument plugin instances; each keeps its own master_kernel for
        # isolation. force_authentic=True preserves the always-real behavior.
        shared_llm_service = create_llm_service(
            service_id="fallacy_widenet_perarg",
            force_authentic=True,
        )

        # Create plugin instances — one per argument for isolation.
        # #3326: the walk itself is module-level (_walk_single_fallacy_unit)
        # so the post-vote winner reading runs the SAME walk — one
        # implementation, two callers. The closure keeps its timeout /
        # one-shot semantics and enrichment contract unchanged.
        async def _analyze_single_arg(arg_text: str, arg_id: str) -> Dict[str, Any]:
            # #3416 — the document's own words about this unit's claim ride
            # the walk when the state carries the first reading and the
            # unit's provenance offset. No state (extraction-only context) ⇒
            # [], and the prompt stays the pre-#3416 one.
            # #3428 — the document's frame AROUND the unit rides the same
            # walk, from the same provenance (offset + source_quote): the
            # whole sentences before the unit (up to the cap — #3741), the
            # sentence after, the verbatim passage a
            # paraphrase restates. No offset ⇒ {}, pre-#3428 prompt.
            # #3747 — and the unit's stated author rides the same walk, from
            # the same provenance: the extraction's reading of whose move
            # the unit is, told as one reading. None stated ⇒ untold.
            return await _walk_single_fallacy_unit(
                arg_text,
                arg_id,
                shared_llm_service,
                taxonomy_path,
                document_statements=_document_statements_for_unit(
                    state_obj, arg_id, arg_text
                ),
                document_frame=_document_frame_for_unit(state_obj, arg_id, arg_text),
                stated_author=_stated_author_for_unit(state_obj, arg_id),
                # #4066 — the walk reads a unit and pins the control arm
                # itself (``_walk_single_fallacy_unit``): the arm's
                # occurrence keys are document-absolute.
            )

        # Parallel execution via asyncio.gather
        tasks = [
            _analyze_single_arg(arg_text, arg_id) for arg_id, arg_text in arguments
        ]
        per_arg_results = await asyncio.gather(*tasks, return_exceptions=True)

        # Aggregate: collect all fallacies with source arg metadata
        all_fallacies = []
        total_iterations = 0
        methods_used = set()
        # FB-35 (#1121): surface if ANY per-argument descent tripped the global
        # call budget (each per-arg plugin instance has its own budget).
        any_descent_budget_exceeded = False
        # #2540: a run that got no answer is counted, not read as "none found".
        run_failures: List[str] = []
        # #3789 — the walks whose reply stated no text label, by type
        # received, and the units they read: counted, named in the status
        # below, and left out of the per-unit conclusions.
        label_refusals: Dict[str, int] = {}
        refused_units: Set[str] = set()
        for result in per_arg_results:
            if isinstance(result, Exception):
                logger.warning("Per-argument analysis error: %s", result)
                run_failures.append(f"{type(result).__name__}: {result}")
                continue
            if isinstance(result, dict):
                _why = _unanswered(result)
                if _why:
                    run_failures.append(_why)
                    continue
                if _merge_label_refusals(label_refusals, result):
                    refused_units.add(str(result.get("source_arg_id") or ""))
                if result.get("descent_budget_exceeded"):
                    any_descent_budget_exceeded = True
                fallacies = result.get("fallacies", [])
                source_arg_id = result.get("source_arg_id", "unknown")
                for f in fallacies:
                    if isinstance(f, dict):
                        f["source_arg_id"] = source_arg_id
                all_fallacies.extend(fallacies)
                total_iterations += result.get("total_iterations", 0)
                method = result.get("exploration_method", "")
                if method:
                    methods_used.add(method)

        # Dedup by (taxonomy_pk, source_arg_id) — keep highest confidence
        # (#3029: None-safe ordering — an unmeasured entry never crashes the
        # dedup nor evicts a measured one; confidence_outranks).
        seen: Dict[tuple[str, str], Dict[str, Any]] = {}
        deduped: List[Dict[str, Any]] = []
        for f in all_fallacies:
            if not isinstance(f, dict):
                continue
            key: tuple[str, str] = (
                str(f.get("taxonomy_pk") or f.get("fallacy_type") or ""),
                str(f.get("source_arg_id") or ""),
            )
            if key in seen and not confidence_outranks(
                f.get("confidence"), seen[key].get("confidence")
            ):
                continue
            seen[key] = f
            deduped = [
                x
                for x in deduped
                if (
                    str(x.get("taxonomy_pk") or x.get("fallacy_type") or ""),
                    str(x.get("source_arg_id") or ""),
                )
                != key
            ]
            deduped.append(f)

        if run_failures and len(run_failures) == len(per_arg_results):
            raise FallacyDetectionFailed(
                f"FALLACY_DETECTION_FAILED: all {len(run_failures)} per-argument "
                f"fallacy runs got no answer: {run_failures[0]}"
            )

        # #3558 — the pass's own conclusion, per examined unit: the findings
        # it kept on each, or none. Only ANSWERED walks conclude — a walk
        # that got no answer was selected, not examined (#3326's
        # ``examined_ids`` rule) — and the dedup above already decided what
        # the pass keeps, so the counts agree with the findings it returns.
        # Without this, an examined unit with no finding left no trace that
        # it was judged at all: the render could let a judgment of « propre »
        # read as « jamais examiné » (panel c7, the doc_E judge note).
        per_unit_outcomes: Dict[str, int] = {}
        # #3948 — how every branch of those walks ended, folded in the same
        # loop: the walks that answered are the walks whose branches were
        # recorded, and the refusals that cite the document (#3416) reach a
        # state here for the first time.
        walk_record = WalkRecord()
        for result in per_arg_results:
            if isinstance(result, dict) and not _unanswered(result):
                arg_id = str(result.get("source_arg_id") or "")
                if arg_id:
                    walk_record.fold(arg_id, PASS_PER_ARGUMENT, result)
                # #3789 — a walk whose reply stated no text label answered,
                # but concluded nothing: ``0`` here is a recorded judgment
                # ("examined, clean", #3558) that the model did not make. The
                # unit stays out of the key — "sans verdict enregistré" — and
                # the phase status names the refusal.
                if arg_id and arg_id not in refused_units:
                    per_unit_outcomes[arg_id] = 0
        for f in deduped:
            if not isinstance(f, dict):
                continue
            arg_id = str(f.get("source_arg_id") or "")
            if arg_id in per_unit_outcomes:
                per_unit_outcomes[arg_id] += 1

        exploration_method = (
            "+".join(sorted(methods_used)) if methods_used else "per_argument_parallel"
        )

        logger.info(
            "Parent harness: %d fallacies from %d arguments (deduped to %d)",
            len(all_fallacies),
            len(arguments),
            len(deduped),
        )

        per_arg_output: Dict[str, Any] = {
            "fallacies": deduped,
            "total_iterations": total_iterations,
            "exploration_method": exploration_method,
            "extraction_method": exploration_method,
            "per_argument_count": len(arguments),
            "parallel_executed": True,
            "descent_budget_exceeded": any_descent_budget_exceeded,
            "per_unit_outcomes": per_unit_outcomes,
        }
        if run_failures:
            per_arg_output["degraded"] = True
            per_arg_output["failed_runs"] = len(run_failures)
            per_arg_output["last_error"] = (
                f"{len(run_failures)}/{len(per_arg_results)} per-argument fallacy "
                f"runs got no answer: {run_failures[0]}"
            )
        # #3789 — the refusals this pass saw, named in its own status: the
        # pipeline merges this line into the document pass's, and the
        # conversational lane reads it here.
        _name_label_refusals(
            per_arg_output, label_refusals, "per-argument fallacy pass"
        )
        # #3105 — the reading this pass actually did, on its own site.
        _record_per_argument_reading(context, arguments)
        # #3558 — and what it concluded on each unit, beside the units the
        # selection recorded. Written by the invoker like the reading
        # record: both lanes (pipeline and conversational) reach the state
        # through this one seam.
        _record_per_argument_outcomes(context, per_unit_outcomes)
        # #3948 — and how the branches of those walks ended: the cited
        # refusals above all, the only place they reach a state.
        _record_walk_outcomes(context, walk_record, PASS_PER_ARGUMENT)
        return per_arg_output

    except FallacyDetectionFailed:
        raise
    except (ImportError, RuntimeError, ValueError) as e:
        # Anti-theater (#1019/#1046): fail loud. The caller (wide-net merge)
        # handles this gracefully — do not return empty that looks like "found nothing".
        logger.error(
            "Per-argument hierarchical fallacy unavailable (tier=%s): %s — FAILING LOUD",
            context.get("fallacy_tier", "llm"),
            e,
        )
        raise RuntimeError(
            f"PER_ARG_FALLACY_UNAVAILABLE: tier={context.get('fallacy_tier', 'llm')}, reason={e}"
        ) from e
    except Exception as e:
        import traceback

        logger.error(
            "Per-argument hierarchical fallacy detection failed:\n%s",
            traceback.format_exc(),
        )
        raise


def _selection_priority_spans(state_obj: Any) -> List[Tuple[int, int]]:
    """The ranges the budget selector should examine first (#3395, #3387).

    Two hints of the SAME kind — ranges the report can already name:

    - the first reading's positioned moves (``defining_move_spans``, #3395);
    - the passages the document-scale retrieval ranked against that same
      reading (#3387), recorded as offsets on the state.

    They are concatenated, not merged or re-ranked: the selector decides.
    """
    from argumentation_analysis.agents.core.reading import defining_move_spans

    spans: List[Tuple[int, int]] = list(defining_move_spans(state_obj))
    for span in getattr(state_obj, "semantic_priority_spans", []) or []:
        if not isinstance(span, (list, tuple)) or len(span) != 2:
            continue
        start, end = span
        if isinstance(start, bool) or isinstance(end, bool):
            continue
        if not isinstance(start, int) or not isinstance(end, int):
            continue
        if end <= start:
            continue
        spans.append((start, end))
    return spans


#: #3511 (2n) — name of the environment variable that turns the rests-on
#: variant (#3595) on in PRODUCTION selection. Same shape as #3377's
#: ``ARGUMENTATION_SKIP_PHASES``: a RUN-TIME option, not a code fork — the
#: two arms of the paired draw differ by the value of this variable, and
#: the code is the same. Unset or blank keeps today's selection
#: byte-identical (the variant stays a replay variant until its paid draw).
RESTS_ON_ENV_VAR = "ARGUMENTATION_RESTS_ON"

#: The recognised values, lowercased. An unrecognised NON-EMPTY value is a
#: CALLER ERROR (see ``parse_rests_on_value``): a typo would silently run
#: the control arm as if it were the variant, and the paired draw would
#: measure nothing while believing it measures the variant.
_RESTS_ON_TRUTHY = frozenset({"1", "true", "yes", "on"})
_RESTS_ON_FALSY = frozenset({"0", "false", "no", "off"})


def parse_rests_on_value(raw: str, env_var: str = RESTS_ON_ENV_VAR) -> bool:
    """Parse ONE candidate value of the run-time switch (#3511).

    Pure parser — no environment read. ``_resolve_rests_on``
    (unified_pipeline) calls it once per run, at setup, for the context
    override and (through :func:`rests_on_enabled`) the environment.

    :param raw: the candidate value (a context entry, or the variable's).
    :return: ``True`` only for an explicit yes; absent, blank and the
        explicit no values return ``False`` — the default arm is today's
        selection, byte-identical.
    :raises ValueError: on a non-empty value that is neither a yes nor a
        no. Fail loud, never a silent no — and fail at SETUP, before the
        DAG (PR #3621 review, point 1): mid-phase the error would only
        kill the per-argument pass while the run still spent its cycle,
        a third arm no draw asked for.
    """
    value = (raw or "").strip().lower()
    if not value:
        return False
    if value in _RESTS_ON_TRUTHY:
        return True
    if value in _RESTS_ON_FALSY:
        return False
    raise ValueError(
        f"{env_var}={value!r} is not a recognised switch value "
        f"(yes: {sorted(_RESTS_ON_TRUTHY)}, no: {sorted(_RESTS_ON_FALSY)}) — "
        "refusing to run an ambiguous arm of the paired draw"
    )


def rests_on_enabled(env_var: str = RESTS_ON_ENV_VAR) -> bool:
    """Read the run-time switch from the environment (#3511) — the parser's
    environment half.

    Called ONCE per run, at pipeline setup (``_resolve_rests_on`` in
    unified_pipeline), so an unrecognised value raises BEFORE any phase
    runs. The selection seam does NOT call this: it reads the resolved
    value from the state (``rests_on_armed``), never the environment
    mid-phase (PR #3621 review, point 1).
    """
    return parse_rests_on_value(os.environ.get(env_var, ""), env_var=env_var)


#: #3903 — name of the environment variable that arms the formal lenses'
#: shared priority set in PRODUCTION selection (``formal_lens_selection``):
#: the units the speaker's own sophismes target. Same shape as
#: ``ARGUMENTATION_RESTS_ON``: a RUN-TIME option with a closed vocabulary.
#: Unset or blank keeps today's selection byte-identical.
FORMAL_PRIORITY_ENV_VAR = "ARGUMENTATION_FORMAL_PRIORITY"

#: The values that keep the selection unarmed, lowercased. A blank value is
#: unarmed too.
_FORMAL_PRIORITY_UNARMED = frozenset({"0", "false", "no", "off"})

#: The arms and their accepted spellings, lowercased. A bare yes is NOT an
#: accepted spelling: with two arms it names neither, and guessing one would
#: run an arm nobody asked for.
_FORMAL_PRIORITY_ARMS_BY_VALUE = {
    FORMAL_PRIORITY_HALF_SEATS: FORMAL_PRIORITY_HALF_SEATS,
    "half": FORMAL_PRIORITY_HALF_SEATS,
    FORMAL_PRIORITY_EVERY_TARGET: FORMAL_PRIORITY_EVERY_TARGET,
    "every": FORMAL_PRIORITY_EVERY_TARGET,
    FORMAL_PRIORITY_PILLARS: FORMAL_PRIORITY_PILLARS,
}


def parse_formal_priority_value(
    raw: str, env_var: str = FORMAL_PRIORITY_ENV_VAR
) -> str:
    """Parse ONE candidate value of the formal-priority switch (#3903).

    Pure parser — no environment read. ``_resolve_formal_priority``
    (unified_pipeline) calls it once per run, at setup, for the context
    override and (through :func:`formal_priority_from_env`) the environment.

    :param raw: the candidate value (a context entry, or the variable's).
    :return: the arm's name — ``FORMAL_PRIORITY_OFF`` for absent, blank and
        the explicit no values, so the default arm is today's selection.
    :raises ValueError: on a value that is neither a no nor an arm. Fail
        loud at SETUP, before the DAG, for the reason of
        ``parse_rests_on_value``: mid-phase the error would kill one formal
        phase while the run still spent its cycle.
    """
    value = (raw or "").strip().lower()
    if not value or value in _FORMAL_PRIORITY_UNARMED:
        return FORMAL_PRIORITY_OFF
    arm = _FORMAL_PRIORITY_ARMS_BY_VALUE.get(value)
    if arm is None:
        raise ValueError(
            f"{env_var}={value!r} is not a recognised arm "
            f"(arms: {sorted(FORMAL_PRIORITY_ARMS)}, no: "
            f"{sorted(_FORMAL_PRIORITY_UNARMED)}) — refusing to run an "
            "ambiguous arm of the paired draw"
        )
    return arm


def formal_priority_from_env(env_var: str = FORMAL_PRIORITY_ENV_VAR) -> str:
    """Read the formal-priority switch from the environment (#3903) — the
    parser's environment half.

    Called ONCE per run, at pipeline setup (``_resolve_formal_priority`` in
    unified_pipeline). The selection seam does NOT call this: it reads the
    resolved arm from the state (``formal_priority_armed``), never the
    environment mid-phase.
    """
    return parse_formal_priority_value(os.environ.get(env_var, ""), env_var=env_var)


def _extract_arguments_for_parallel(
    input_text: str, context: Dict[str, Any]
) -> List[tuple[str, str]]:
    """Extract individual argument texts from context for parallel processing.

    Looks for arguments in:
    1. context['_state_object'].identified_arguments (from pipeline state)
    2. context['extracted_arguments'] (from extraction phase output)
    3. Falls back to splitting input_text by paragraph breaks

    Returns list of (arg_id, arg_text) tuples. Max 10 arguments.

    #2850 slice A — the max-10 is a real budget and stays, but the 10 are
    now STRATIFIED over the text (select_for_budget), not the first 10 in
    insertion order: the tail units of a long document enter the per-
    argument pass instead of being silently dropped. The >20-char gate is
    a population property and filters BEFORE selection, so the coverage
    figure counts only analysable units.
    """
    # Source 1: pipeline state object with identified_arguments
    state_obj = context.get("_state_object")
    if state_obj and hasattr(state_obj, "identified_arguments"):
        args = state_obj.identified_arguments
        if isinstance(args, dict) and args:
            population = [
                u
                for u in merged_population_units(state_obj)
                if len(u.text.strip()) > 20
            ]
            # #3518 — the inventory supplies a unit where the extraction cut
            # none. A named move no unit of THIS population overlaps could
            # never be examined (the residue filed it no_overlapping_unit);
            # its verbatim, located anchor (#3516) becomes the unit — the
            # budget already reserves room for every named move (#3516's
            # max(k(L), named)), the population just never carried anything
            # at that span. The predicate is the selector's own, read on the
            # population the selector actually uses (post-filter), and a
            # passage already carrying a unit — or an anchored unit — gets
            # no second one. States without such moves keep a byte-identical
            # population, selection and record.
            population = population + anchored_units_for_named_moves(
                state_obj, population
            )
            # #3395 — the units that overlap a defining move from the first
            # reading are examined first: the report has already named them, so
            # the units the descent reads should be the ones that matter. No
            # reading (no LLM, or a document with no defining move) leaves the
            # selection byte-identical. #3387 adds the retrieval's passages to
            # the same hint: see ``_selection_priority_spans``.

            # #2850 lot 10 — the budget is k(L), not a flat 10: two units per
            # capacity-chunk, floored at 10, ceilinged at 45 (#3523: the c6
            # same-side replay put 45 at 12/33 against 7.6 expected, with the
            # added units at chance past it — the ceiling, not an unbounded
            # k(L); declared in ``reading_window.PER_ARGUMENT_CEILING``). The
            # stratification and the priority spans still decide WHICH units —
            # this only says how many, so a long document's tail enters the
            # pass instead of being rationed away by a number picked in March.
            # The selection is NESTED (#3523): a raise adds units and never
            # drops an examined one.
            #
            # #3511 (R1164) — k_eff: the examination FOLLOWS the inventory
            # (``min(N, max(k(L), named))``, ``examined_unit_budget`` in
            # first_reading — a function of the state so the coordinator
            # replays panel states through the one seam). Every named move
            # must be examined; the residue this still leaves is recorded
            # (« nommé, non examiné » with its reason) by the ONE producer
            # in selection.py — the selector's own overlap rule, shared
            # with the winner-reading writer (#3326) so a second coverage
            # write cannot erase it.
            #
            # #4138 — ``per_argument_selection`` sizes and draws the pick: the
            # passages of « À lire d'abord » are seated first and widen the
            # budget by their number. The panel replay calls the same
            # function. On the passages the lens had never examined, it found
            # what holds on 14 of 30, against 6 of 30 on others.
            #
            # #3511 (2n) — the rests-on variant, armed only through the
            # switch resolved ONCE at pipeline setup
            # (``_resolve_rests_on``, unified_pipeline): the resolved arm
            # rides the state as ``rests_on_armed`` and this seam reads
            # THAT — never the environment mid-phase (a mid-phase raise
            # would only kill the per-argument pass while the run still
            # spent its cycle, PR #3621 review point 1). Unarmed (the
            # default), no ids are passed and the selection is
            # byte-identical to today's; armed, the units a named claim
            # rests on join the priority set — the same ids
            # ``scripts/panel/_common.py`` replays, so the paired draw
            # runs both arms through this one seam.
            selection = per_argument_selection(
                state_obj,
                population,
                doc_length=state_text_length(state_obj) or len(input_text),
                priority_spans=_selection_priority_spans(state_obj),
                priority_unit_ids=(
                    rests_on_unit_ids(state_obj, population)
                    if getattr(state_obj, "rests_on_armed", False)
                    else None
                ),
            )
            if hasattr(state_obj, "record_analysis_coverage"):
                state_obj.record_analysis_coverage(
                    "fallacy_per_argument",
                    selection.k,
                    selection.n_total,
                    selection.bands_covered,
                    selection.bands_total,
                    span=selection.span,
                    largest_uncovered_stretch=selection.largest_uncovered_stretch,
                    unit_ids=[u.unit_id for u in selection.selected],
                    extra_fields=named_move_residue(
                        state_obj, selection.selected, population
                    ),
                )
            result = [(u.unit_id, u.text.strip()) for u in selection.selected]
            if result:
                return result

    # Source 2: extraction phase output (key matches phase_extract_output used by all other callables)
    extraction_output = context.get("phase_extract_output")
    if extraction_output and isinstance(extraction_output, dict):
        arguments = extraction_output.get("arguments", [])
        if arguments:
            population = [
                u
                for u in merged_population_units(None, fallback_args=arguments)
                if len(u.text.strip()) > 20
            ]
            # #2850 lot 10 — same k(L) budget as the state source.
            selection = select_for_budget(
                population, per_argument_unit_budget(len(input_text))
            )
            result = [(u.unit_id, u.text.strip()) for u in selection.selected]
            if result:
                return result

    # Source 3: split by paragraph breaks (heuristic fallback)
    paragraphs = [p.strip() for p in input_text.split("\n\n") if p.strip()]
    if len(paragraphs) >= 2:
        # #2850 lot 10 — the heuristic fallback's cap follows the same k(L)
        # budget, never a flat 10.
        _budget = per_argument_unit_budget(len(input_text))
        return [
            (f"paragraph_{i+1}", p)
            for i, p in enumerate(paragraphs[:_budget])
            if len(p) > 20
        ]

    return []


def _normalize_items_with_quotes(items: list[Any]) -> list[Dict[str, Any]]:
    """Normalize argument/claim items: accept both str and dict with source_quote.

    #3513 — a stated ``move_author`` survives the rebuild. This normalizer is
    the k-window merge's door: it used to keep ``text`` and ``source_quote``
    only, so the field the extraction prompt asks for (#3265) and the writer
    passes (#3162) was stripped one hop before either — measured 0 of 1,487
    ``argument_provenance`` entries carrying it in the 10 c5 states. The
    vocabulary gate stays where it was: ``add_argument`` drops an
    out-of-vocabulary value, never this rebuild.
    """
    result = []
    for item in items:
        if isinstance(item, str):
            result.append({"text": item, "source_quote": ""})
        elif isinstance(item, dict):
            entry = {
                "text": str(item.get("text", item.get("content", ""))),
                "source_quote": str(item.get("source_quote", "")),
            }
            author = item.get("move_author")
            if isinstance(author, str) and author.strip():
                entry["move_author"] = author.strip()
            for key in ("move_type", "staged_claim"):
                value = item.get(key)
                if isinstance(value, str) and value.strip():
                    entry[key] = value.strip()
            result.append(entry)
    return result


def _normalize_fallacies_with_quotes(items: list[Any]) -> list[Dict[str, Any]]:
    """Normalize fallacy items to include source_quote."""
    result = []
    for item in items:
        if isinstance(item, dict):
            result.append(
                {
                    "type": str(item.get("type", "unknown")),
                    "justification": str(item.get("justification", "")),
                    "source_quote": str(item.get("source_quote", "")),
                }
            )
        elif isinstance(item, str):
            result.append({"type": item, "justification": "", "source_quote": ""})
    return result


def _cross_window_unique(
    items: List[Dict[str, Any]],
    seen: Set[Tuple[str, str]],
    text_field: str,
) -> List[Dict[str, Any]]:
    """The items an EARLIER window had not already read (#2850 lot 8 R1135).

    Two properties, both load-bearing:

    * ``seen`` is the caller's own set — one per category — so a claim keyed
      exactly like an argument is not swallowed by the arguments' merge;
    * the window's keys join ``seen`` only AFTER its items are returned, so a
      duplicate INSIDE one answer survives. The stratified windows overlap by
      construction (they tile below 3 × window): a unit read twice is the
      plan's duplication and collapses, while a double report inside a single
      answer is the model's own output and is kept as reported.
    """

    def _key_of(item: Dict[str, Any]) -> Tuple[str, str]:
        return (
            str(item.get(text_field, "")),
            str(item.get("source_quote", "")),
        )

    kept = [item for item in items if _key_of(item) not in seen]
    seen.update(_key_of(item) for item in kept)
    return kept


# #1745 — pole-coverage instruction, appended VERBATIM to the extraction
# system prompt. Measured against hand-annotated real-prose ground truth
# (issue #1745): without it the model folds cited/adversarial positions
# into single evaluative items, so every downstream attack axis faces a
# one-pole inventory (famine_proposal at extraction).
_OPPOSING_POSITIONS_INSTRUCTION = (
    " An argumentative text also CONTAINS the positions it argues against - "
    "quoted, paraphrased, or reformulated. Extract each of those cited or "
    "opposing positions as a standalone item of the same rank as the "
    "positions the text defends: one item per position, stated NEUTRALLY "
    "(the assertion as its holder would state it, not as the author "
    "disqualifies it). Do NOT fold an opposing position inside the "
    "description of another item."
)

# #3162 item 2 — WHOSE position each extracted item carries. #1745 (above)
# says *which* positions to extract; it never says to mark them, so the
# restitution acts could not tell the speaker's units from the positions the
# text reports/rebuts (the Act III writer inverted a defeat of an opponent
# position into a weakness of the speaker). Omitting the key is the honest
# answer when the text does not let us tell (#1019 — never a default).
# #3754 — the vocabulary and its definition are the table's (#3390, #3429:
# ``MOVE_AUTHOR_DEFINITIONS_FR``), read here as #3747 made the fallacy walk
# read them. This ask used to spell two values and to define them in its own
# English words — a hand copy, and a two-value one after #3390 made the
# vocabulary four. It reads the VALUES' sentences only: the unit's door
# (``add_argument``) holds no ``move_author_label``, so the clause's label
# rule would name a key nothing stores. Offering the table's values to a unit
# is a behaviour change; how many units carry ``character``, ``audience`` or
# ``editorial`` (#3741 — a unit extracted from an editor's note) is the paid
# run's to measure.
_MOVE_AUTHOR_INSTRUCTION = (
    " For each extracted item, state WHOSE position it carries with "
    f"'move_author': {move_author_value_definitions_fr()} "
    "Omit the key when the text does not let you tell."
)

# #3491 — a question keeps its FORCE, never its bare content. Measured on
# the panel (`5075cd82/arg_3`): the extractor restates a rhetorical question
# as the declarative assertion of its CONTENT, the answer sits right after
# the (verbatim, correct) source_quote so it stays outside it, and the
# inverted unit feeds ~80 downstream fields — Act III listed among the
# speaker's certainties a proposition he explicitly DENIES right after
# asking. Same family as #3428 (a paraphrase changed the modality at the
# descent); this one changes the polarity at the extractor. The writer's
# deterministic half (``ends_as_question`` + the answer window) marks the
# form from the QUOTE alone; this instruction is the model's half: say the
# position the speaker actually holds, which for an answered question is
# the ANSWER's polarity, not the question's content.
_QUESTION_FORCE_INSTRUCTION = (
    " A question in the text is a position the speaker asserts BY ASKING "
    "it, never a flat assertion of the question's content. When an item's "
    "source is a question: state in 'text' the position the speaker "
    "actually holds - when the text answers its own question, that answer "
    "IS the position (a question answered with a negative is a DENIAL, "
    "never an affirmation of what the question asks); when the text does "
    "not answer it, keep the item AS a question (interrogative form). "
    "NEVER restate a question's content as the speaker's declarative "
    "assertion. Make 'source_quote' the verbatim question, extended with "
    "the answer's first sentence ONLY when that answer is the SAME "
    "speaker's, in the same speech turn - never the next speaker's line, "
    "never a stage direction or a reaction of the audience."
)

# #3590 — un document peut DÉCLARER une partie de lui-même non établie : une
# note entre crochets qui dit que le passage n'a pas de transcription
# canonique, ou que sa langue est délibérément inventée. Mesuré au cycle 13 :
# l'extracteur fabrique une paraphrase DÉTERMINÉE pour une ligne que le
# document lui-même appelle charabia, et chaque lentille en aval hérite de la
# précision. Cette instruction NOMME la déclaration du document (ask 1) ; la
# moitié déterministe est le post-check du writer (#3590).
# R1170 (rework) — l'instruction porte les DÉCLARATIONS (les phrases du
# document), pas les zones : l'échange que la note d'ouverture annonce
# ÉTABLI ne porte aucune marque, et l'ancre « une ligne que la déclaration
# NOMME » interdit au modèle d'étendre la lecture à la ligne en clair de
# l'autre parti, que le document ne déclare pas.
_INDETERMINATE_DECLARATION_INSTRUCTION = (
    " The document itself carries declarations about its own lines; its own "
    "words: {declarations}. For a line such a declaration names (deliberate "
    "invented language, or no canonical transcript), do NOT paraphrase it "
    "into a determinate proposition and do NOT attribute a precise thesis to "
    "it: quote the line as it stands, and say in its 'text' field what the "
    "document declares about it, in the document's own terms. A line no "
    "declaration names keeps its normal reading."
)
_INDETERMINATE_DECLARATION_CAP = 200
_INDETERMINATE_DECLARATION_MAX = 3


def _indeterminate_declaration_instruction(declared: Sequence[Any]) -> str:
    """#3590 — l'instruction qui nomme les déclarations du document.

    Vide quand le document ne déclare rien : le prompt d'extraction reste
    alors BYTE-IDENTIQUE sur tout autre document (ask 5).
    """
    if not declared:
        return ""
    named = "; ".join(
        f'"{str(span.quote)[:_INDETERMINATE_DECLARATION_CAP]}"'
        for span in declared[:_INDETERMINATE_DECLARATION_MAX]
    )
    return _INDETERMINATE_DECLARATION_INSTRUCTION.format(declarations=named)


def _fact_extraction_system_content(lang_clause: str, declared: Sequence[Any]) -> str:
    """#3590 — le prompt système d'extraction, construit en UN lieu.

    Construit ici et non au call site pour que la non-régression du ask 5
    (aucune déclaration ⇒ prompt byte-identique) soit une assertion : la
    concaténation des constantes module est la référence, et la seule
    différence admise est l'instruction d'indétermination.
    """
    return (
        "You are an expert argument analyst. Extract the key arguments "
        "and verifiable claims from the text. "
        "For each argument and claim, include the exact quote from the "
        "source text that supports it (verbatim, max 150 chars). "
        "Do NOT detect fallacies — that is handled by a separate specialist. "
        "Focus on: (1) identifying distinct argumentative positions, "
        "(2) extracting factual claims that can be verified, "
        "(3) noting rhetorical strategies used (without labeling them as fallacies). "
        + _OPPOSING_POSITIONS_INSTRUCTION
        + _MOVE_AUTHOR_INSTRUCTION
        + _QUESTION_FORCE_INSTRUCTION
        + _indeterminate_declaration_instruction(declared)
        + lang_clause
        + " Respond with ONLY a JSON object:\n"
        '{"arguments": [{"text": "arg description", "source_quote": "exact quote...", '
        f'"move_author": "{move_author_values()}"}}], '
        '"claims": [{"text": "claim description", "source_quote": "exact quote..."}], '
        '"summary": "brief analysis summary"}'
    )


async def _extraction_call_one_window(
    client: Any,
    model_id: str,
    det_params: Dict[str, Any],
    system_content: str,
    extraction_fmt: Optional[Any],
    reading: str,
    flags: Dict[str, Any],
) -> Optional[Dict[str, Any]]:
    """One reading window through the #1290 retry loop.

    #2850 lot 8 moved the loop here so every stratified window shares it
    unchanged: same bounded retries, same parse-failure reasons, same
    config-rejection drops. ``flags`` is the SHARED dict — ``use_json_mode``
    / ``use_max_tokens`` a config rejection turned off stay off for the
    later windows (one endpoint, one rejection), and ``last_reason`` always
    names the most recent failure for the caller's fail-loud fallback.
    Returns the parsed payload, or None when every attempt failed; a window
    that fails never takes the others down (#2850 lot 8: the merge counts
    what succeeded).
    """
    # #3755: a rejected recording is re-drawn only for the request that drew
    # it. The flag rides the request, never the loop: a config rejection
    # changes the request, and the cassette under the new key was not the
    # one that failed to parse.
    rejected_request: Optional[Dict[str, Any]] = None
    for attempt in range(1, _EXTRACTION_MAX_ATTEMPTS + 1):
        try:
            llm_kwargs: Dict[str, Any] = dict(det_params)
            if flags["use_json_mode"]:
                # #3096: the decision's format (``json_object`` on
                # openai-compatible routes — unchanged, cassette keys
                # stable), never a re-spelled literal here.
                llm_kwargs["response_format"] = extraction_fmt
            if flags["use_max_tokens"]:
                # #1936 sampling policy: reasoning families (gpt-5*, o1*,
                # o3*) reject the max_tokens spelling with a 400. Before
                # this, every extraction call on gpt-5.6-luna died as
                # BadRequestError and silently degraded through the #1290
                # heuristic fallback (measured #1603: unrecordable in
                # replay, and the degraded chain starves belief_sets).
                if _is_reasoning_model(model_id):
                    llm_kwargs["max_completion_tokens"] = _EXTRACTION_MAX_TOKENS
                else:
                    llm_kwargs["max_tokens"] = _EXTRACTION_MAX_TOKENS
            # ``dict(...)`` keeps the call's own contract: a parameter that
            # collides with ``model`` / ``messages`` is still an error.
            request: Dict[str, Any] = dict(
                model=model_id,
                messages=[
                    {"role": "system", "content": system_content},
                    {
                        "role": "user",
                        "content": reading,
                    },
                ],
                **llm_kwargs,
            )
            response = await _guarded_chat_completion(
                client,
                cache_refresh=rejected_request == request,
                **request,
            )
            raw = response.choices[0].message.content or ""
            data = _parse_json_from_llm(raw)
            if data:
                return data
            # No parseable JSON — retry (the LLM is nondeterministic; a
            # fresh call frequently parses cleanly). Distinguish the two
            # silent-fallback paths so the fail-loud reason is
            # diagnostically useful (po-2023 diagnostic, chemin B):
            #   - no JSON braces at all → "no-json-object" (the model
            #   ignored the JSON instruction entirely — latent hole)
            #   - braces present but unparseable → "unparseable-json"
            #   (truncation M1 when max_tokens is still too low, or a
            #   malformed structure)
            rejected_request = request
            has_braces = "{" in raw and "}" in raw
            flags["last_reason"] = (
                f"llm_{'unparseable-json' if has_braces else 'no-json-object'}"
                f"(attempt={attempt},len={len(raw)})"
            )
            logger.warning(
                f"fact extraction: LLM returned no parseable JSON "
                f"(attempt {attempt}/{_EXTRACTION_MAX_ATTEMPTS}, "
                f"{flags['last_reason']})"
            )
        except LLMCacheMiss:
            # Replay-only (#2320): a cache miss is DETERMINISTIC — the key
            # derives from the request content, so retrying the identical
            # request re-misses identically. Retrying burned
            # _EXTRACTION_MAX_ATTEMPTS misses per extraction and the
            # #1290 heuristic fallback then masked the broken lane
            # (extraction_status=failed is loud, but the lane verdict said
            # green — constat D, #1603). The miss traverses.
            raise
        except Exception as e:
            msg = str(e)
            low = msg.lower()
            # Config-rejection handling: response_format / max_tokens are
            # not supported by every endpoint/model. Drop the offending
            # param(s) and continue the retry loop (config issue, not a
            # transient LLM failure — the retry is still worthwhile). Each
            # param is dropped at most once, so the budget is not spent on
            # the same config rejection repeatedly.
            dropped = False
            if flags["use_json_mode"] and (
                "response_format" in low or "json_object" in low
            ):
                logger.info(
                    "fact extraction: response_format json_mode rejected by "
                    "endpoint, retrying without it"
                )
                flags["use_json_mode"] = False
                dropped = True
            if flags["use_max_tokens"] and (
                "max_tokens" in low or "max_completion_tokens" in low
            ):
                logger.info(
                    "fact extraction: max_tokens rejected by endpoint, "
                    "retrying without it"
                )
                flags["use_max_tokens"] = False
                dropped = True
            if dropped:
                continue
            flags["last_reason"] = (
                f"llm_call_error(attempt={attempt},"
                f"type={type(e).__name__},msg={msg[:120]})"
            )
            logger.warning(
                f"fact extraction: LLM call failed "
                f"(attempt {attempt}/{_EXTRACTION_MAX_ATTEMPTS}): {e}"
            )
    return None


async def _invoke_fact_extraction(
    input_text: str, context: Dict[str, Any]
) -> Dict[str, Any]:
    """Extract verifiable claims and arguments from text via LLM.

    #1290 — reliability, not theatre: the LLM occasionally emits malformed JSON
    (``Expecting value (char 3033)``). Previously that fell straight through to
    a *silent* heuristic fallback (``arguments:[]`` with no signal), starving
    every downstream layer (FOL/Dung/Modal/Acte II/III) while looking like an
    empty corpus. Now: (1) strict-JSON-mode (``response_format`` json_object)
    where the endpoint allows it, (2) a bounded deterministic retry on parse
    failure, and (3) on total failure an explicit
    ``extraction_status="failed:<reason>"`` instead of a bare ``[]``. The
    heuristic fallback still supplies *claims* (it never fabricated
    *arguments*), but the failure is now loud (#1019).
    """
    import re

    # #3590 — le lecteur de déclaration vit dans le cœur (à côté de la garde
    # de forme #3584) : import local, le graphe d'imports module reste intact.
    # R1170 — le prompt porte les DÉCLARATIONS, pas les zones : l'échange
    # annoncé établi ne porte aucune marque, la déclaration de langue reste.
    from argumentation_analysis.core.shared_state import (
        declared_indeterminate_declarations,
    )

    # #2850 lot 8 — one flag dict shared by the k windows AND the fallback:
    # a param the endpoint rejects stays dropped across windows (same
    # endpoint), and ``last_reason`` names the last failure whatever the
    # branch that reached the heuristic path.
    _extraction_flags: Dict[str, Any] = {"last_reason": "no-client"}
    client, model_id = _get_openai_client()

    if client:
        det_params = _get_determinism_params()
        # JJ #699: non-English dense text under-recalls (corpus B/DE extracts
        # ~2 args vs ~7/5 for A/C-EN), starving every downstream layer. The
        # English-only prompt gives the model no cue to analyze in the source
        # language. Detect the language (reusing the tested heuristic) and add
        # a language-aware instruction so non-English extraction reaches parity.
        lang_clause = ""
        try:
            from argumentation_analysis.orchestration.conversational_orchestrator import (
                _detect_language,
            )

            # #3425 — the clause is written only for a language the detector
            # NAMED. ``unknown`` (too thin a probe) and ``unlisted`` (a long
            # probe no list covers) get no clause at all: a prompt that
            # asserts "The source text is in French" about a document in a
            # third language is a false statement inside the prompt.
            _lang = _detect_language(input_text)
            _lang_names = {"de": "German", "fr": "French", "en": "English"}
            if _lang in _lang_names and _lang != "en":
                lang_clause = (
                    f" The source text is in {_lang_names[_lang]}. Analyze it in "
                    f"its original language and extract ALL distinct arguments and "
                    f"claims with the SAME thoroughness as you would for English — "
                    f"do not under-extract because the text is non-English. Keep "
                    f"the 'text' descriptions in {_lang_names[_lang]}."
                )
        except Exception:
            lang_clause = ""
        system_content = _fact_extraction_system_content(
            lang_clause, declared_indeterminate_declarations(input_text)
        )
        # #1290 — strict-JSON-mode where the endpoint supports it. Some
        # OpenRouter-backed models reject response_format; on such a rejection
        # we retry without it (the parse-retry loop still applies).
        # #3096 — the initial value now comes from the ONE per-provider JSON
        # decision instead of an unconditional ``json_object``: endpoints that
        # reject it (measured: Anthropic's compatible endpoint, 400) start
        # prompt-only, so the run no longer spends one rejected request to
        # discover what the decision table already knows. The adapt-retry
        # below stays for providers the table does not cover.
        _extraction_fmt, _extraction_base_url = resolved_json_response_format()
        # #1290 M1 (po-2023 diagnostic) — explicit max_tokens so a dense
        # corpus's JSON output is not silently truncated by the default
        # completion ceiling (the root cause of ``Expecting value (char ~3033)``).
        # #2850 lot 8 — the flags live in one dict SHARED by the k windows:
        # a param the endpoint rejects stays dropped for the later windows
        # (same endpoint, same rejection), and ``last_reason`` feeds the
        # fail-loud fallback whatever the last window saw.
        _extraction_flags.update(
            {
                "use_json_mode": _extraction_fmt is not None,
                "use_max_tokens": _EXTRACTION_MAX_TOKENS > 0,
            }
        )
        # #2850 lot 4 — the window is selected ONCE per call (same site and
        # same selection as before: the retry loop re-computed an identical
        # slice) so the payload and the trace can name the k of N the reader
        # actually saw. Counts only downstream: no source text (#2908).
        _extraction_state = reading_state_from_context(context)
        # #2850 lot 9 — above one window and within one call's measured
        # capacity, the extraction reads the DOCUMENT, once. Lot 8 stitched
        # k = ceil(L/3000) windows to produce the same text in two or three
        # calls, and recorded a k-of-N read for a document it had not lost a
        # character of. The two paths below are untouched: the selector's
        # single call at or below one window (byte-identical, #1737), and the
        # lot-8 sample beyond the capacity — which is where the dispatch
        # keeps it, as the fallback.
        _integral_read = reads_whole_text_in_one_call(
            len(input_text), _EXTRACTION_MAX_TOKENS
        )
        # #2850 lot 10 — the planned spans, one per reading, so the loop's
        # answered-span bookkeeping is the same whatever plan produced the
        # readings (integral, k chunks, or the lot-8 fallback).
        _planned_spans: List[Tuple[int, int]] = []
        if _integral_read:
            _extraction_reading = input_text
            # Nothing was selected: the window IS the text. Recorded through
            # the same seam every site uses, so the acts read it the same way.
            _extraction_selection = WindowSelection(0, len(input_text), STATUS_SELECTED)
            _extraction_recorder = getattr(
                _extraction_state, "record_reading_window", None
            )
            if _extraction_recorder is not None:
                _extraction_recorder("fact_extraction", _extraction_selection)
            _offsets = [0]
            _readings = [input_text]
            _planned_spans = [(0, len(input_text))]
        else:
            _extraction_reading, _extraction_selection = selected_text_and_selection(
                input_text,
                LLM_EXTRACTION_WINDOW,
                "fact_extraction",
                state=_extraction_state,
            )
            # #2850 lot 10 (dispatch R1144): beyond one call's capacity the
            # read is the WHOLE TEXT in k = ceil(L / capacity) calls that tile
            # [selector offset, end) — contiguous chunks at the measured
            # capacity, the #1737 head selection still choosing where reading
            # starts. Lot 8's three-window sample survives only where no
            # capacity is known (completion knob off): the fallback is named
            # in the record, never presented as a choice.
            _capacity = one_call_extraction_capacity(_EXTRACTION_MAX_TOKENS)
            if _capacity > LLM_EXTRACTION_WINDOW:
                _offsets = chunked_reading_offsets(
                    len(input_text), _capacity, start=_extraction_selection.offset
                )
                _readings = [input_text[o : o + _capacity] for o in _offsets]
                _planned_spans = [
                    (o, min(o + _capacity, len(input_text))) for o in _offsets
                ]
            else:
                _offsets = stratified_window_offsets(
                    len(input_text), LLM_EXTRACTION_WINDOW
                )
                # #2850 lot 8 — k = min(3, ceil(L/3000)) stratified windows
                # (head/middle/end), the FIRST staying the selector's
                # (#1737). Kept as the no-capacity fallback, named above.
                _readings = [_extraction_reading] + [
                    input_text[o : o + LLM_EXTRACTION_WINDOW] for o in _offsets[1:]
                ]
                _planned_spans = [
                    (
                        _extraction_selection.offset,
                        _extraction_selection.offset + len(_extraction_reading),
                    )
                ] + [
                    (
                        o,
                        min(o + LLM_EXTRACTION_WINDOW, len(input_text)),
                    )
                    for o in _offsets[1:]
                ]
        arguments: List[Dict[str, Any]] = []
        claims: List[Dict[str, Any]] = []
        fallacies: List[Dict[str, Any]] = []
        # #2850 lot 8 R1135 — the merge sets are PER CATEGORY and the dedup
        # runs ACROSS windows only. One set shared by the three categories
        # made a claim worded like an argument vanish (arguments merge first,
        # the claim's identical (text, quote) pair was read as a repeat), and
        # keying each item the moment it was read also collapsed two
        # identical units of the SAME answer. The windows overlap by
        # construction — a unit read twice is the plan's duplication and
        # collapses; a double report inside one answer is the model's own
        # output and is kept as reported.
        _seen_arguments: Set[Tuple[str, str]] = set()
        _seen_claims: Set[Tuple[str, str]] = set()
        _seen_fallacies: Set[Tuple[str, str]] = set()
        _summary = ""
        _windows_ok = 0
        # #2850 lot 8 — the spans of the windows that ACTUALLY answered. A
        # window that failed read nothing: counting its span would state a
        # figure stronger than its measurement (#3099/#1019).
        _read_spans: List[Tuple[int, int]] = []
        # #3446 — the k calls fly CONCURRENTLY under one bound, then the
        # merge below walks their answers in PLAN order: the cross-window
        # dedup, the first-quote-wins and the answered-span union read the
        # same sequence the sequential loop read, whatever order the calls
        # completed in. A stalled window no longer freezes the axis (#3435
        # measured one stalled call costing a whole phase).
        from argumentation_analysis.agents.core.context.nonverbal_cues import (
            classify_document_cues,
            fit_cues_to_windows,
            interpreted_moves,
            window_prompt,
        )

        _scene_cues = classify_document_cues(input_text)
        _cues = _scene_cues["gestures"]
        _readings, _planned_spans = fit_cues_to_windows(
            input_text, _readings, _planned_spans, _cues
        )
        _seen_cue_offsets: Set[int] = set()
        _window_cues = [
            [cue for cue in _cues if lo <= cue["offset"] and cue["end"] <= hi]
            for lo, hi in _planned_spans
        ]
        _window_answers = await gather_k_calls(
            [
                _extraction_call_one_window(
                    client=client,
                    model_id=model_id,
                    det_params=det_params,
                    system_content=window_prompt(
                        system_content,
                        _window_cues[_index],
                        _window_reading,
                        _planned_spans[_index][0],
                    ),
                    extraction_fmt=_extraction_fmt,
                    reading=_window_reading,
                    flags=_extraction_flags,
                )
                for _index, _window_reading in enumerate(_readings)
            ]
        )
        for _window_index, _data in enumerate(_window_answers):
            if not _data:
                continue
            _windows_ok += 1
            # #2850 lot 10 — the answered span is the PLANNED span of this
            # reading, whatever plan produced it: integral, k chunks at the
            # capacity, or lot 8's stratified windows.
            _read_spans.append(_planned_spans[_window_index])
            # A staged move must refer to a code-selected cue, not an
            # unsolicited entry in the ordinary arguments array.
            _window_arguments = [
                item
                for item in _normalize_items_with_quotes(_data.get("arguments", []))
                if item.get("move_type") != "non_verbal"
            ]
            arguments.extend(
                _cross_window_unique(_window_arguments, _seen_arguments, "text")
            )
            for move in interpreted_moves(_data, _window_cues[_window_index]):
                cue_offset = move["source_offset"]
                if cue_offset not in _seen_cue_offsets:
                    arguments.append(move)
                    _seen_cue_offsets.add(cue_offset)
            claims.extend(
                _cross_window_unique(
                    _normalize_items_with_quotes(_data.get("claims", [])),
                    _seen_claims,
                    "text",
                )
            )
            fallacies.extend(
                _cross_window_unique(
                    _normalize_fallacies_with_quotes(_data.get("fallacies", [])),
                    _seen_fallacies,
                    "type",
                )
            )
            if not _summary and _data.get("summary"):
                _summary = str(_data.get("summary"))
        if _windows_ok:
            # #2850 lot 8 — chars read is the UNION of the spans that
            # ANSWERED: below 3×3000 chars the windows tile and overlap, so a
            # sum of slice lengths would overcount what the reader saw, and a
            # failed window's span would overcount what it never saw.
            _chars_read = 0
            _span_end = -1
            for _lo, _hi in sorted(_read_spans):
                if _hi <= _lo:
                    continue
                _chars_read += max(0, _hi - max(_lo, _span_end))
                _span_end = max(_span_end, _hi)
            _chars_read = min(_chars_read, len(input_text))
            if _windows_ok > 1 and _extraction_state is not None:
                # The record says k windows and the union read — counts only
                # (#2908), in the #3105 ``extra`` shape. One answered window
                # keeps today's entry untouched: there is nothing to stratify
                # that the single-window form does not already say. The
                # recorder is reached through getattr like every other site:
                # ``reading_state_from_context`` types as ``object``.
                _recorder = getattr(_extraction_state, "record_reading_window", None)
                if _recorder is not None:
                    _recorder(
                        "fact_extraction",
                        _extraction_selection,
                        extra={
                            "windows": _windows_ok,
                            "chars_read": _chars_read,
                        },
                    )
            _extract_result = {
                "arguments": arguments,
                "claims": claims,
                "fallacies": fallacies,
                "scene_cues": {
                    "gesture_count": _scene_cues["gesture_count"],
                    "audience": _scene_cues["audience"],
                },
                "summary": _summary,
                "claim_count": len(claims),
                "argument_count": len(arguments),
                "source_length": len(input_text),
                # #2850 lot 4 — the k of the k-of-N pair: how many
                # characters of the source the extraction read. Lot 8 —
                # the UNION of the k windows, never the first alone.
                "reading_window_chars": _chars_read,
                "extraction_method": "llm",
                "extraction_status": "ok",
            }
            # Trace entry for fact extraction specialist
            _state = context.get("_state_object")
            if _state is not None:
                _n_args = _extract_result.get("argument_count", 0)
                _n_claims = _extract_result.get("claim_count", 0)
                # #2850 lot 4 — a window that read less than the
                # document says so, in counts (no source text). Lot 8 —
                # the note names the k windows when there are several;
                # a tiled read that covered everything says nothing, as
                # before.
                if _chars_read < len(input_text) and _windows_ok > 1:
                    _extract_window_note = (
                        f" Lecture : {_chars_read} des "
                        f"{len(input_text)} caractères en "
                        f"{_windows_ok} fenêtres. (#2850)"
                    )
                elif _chars_read < len(input_text):
                    _extract_window_note = (
                        f" Lecture : {_chars_read} des "
                        f"{len(input_text)} caractères. (#2850)"
                    )
                else:
                    _extract_window_note = ""
                _state.add_trace_entry(
                    phase="extract",
                    agent="FactExtractor",
                    reacts_to=[],
                    summary=f"{_n_args} arguments et {_n_claims} claims identifiés — extraction LLM. Phase fondatrice du pipeline.{_extract_window_note}",
                )
            return _extract_result
        logger.error(
            f"LLM fact extraction FAILED after {_EXTRACTION_MAX_ATTEMPTS} attempts "
            f"(last_reason={_extraction_flags['last_reason']}) — falling back to "
            f"heuristic claims with explicit extraction_status (#1290)"
        )
    else:
        _extraction_flags["last_reason"] = "no-openai-client"
        logger.warning("fact extraction: no OpenAI client configured")

    # Heuristic fallback — supplies *claims* (sentence split) but NEVER
    # fabricates *arguments* (arguments:[]). #1290: the failure is now loud via
    # ``extraction_status`` rather than a silent ``[]`` masquerading as an empty
    # corpus. Anti-pendule (#1019): reliability, not maquillage — we do NOT
    # invent arguments here.
    sentences = re.split(r"(?<=[.!?])\s+", input_text.strip())
    _heuristic_claims = [s.strip() for s in sentences if len(s.strip()) > 20]
    _heuristic_result = {
        "arguments": [],
        "claims": _heuristic_claims,
        "fallacies": [],
        "summary": "",
        "claim_count": len(_heuristic_claims),
        "argument_count": 0,
        "source_length": len(input_text),
        "extraction_method": "heuristic",
        "extraction_status": f"failed:{_extraction_flags['last_reason']}",
    }
    # Trace entry for heuristic fact extraction
    _state = context.get("_state_object")
    if _state is not None and _heuristic_claims:
        _n_claims = len(_heuristic_claims)
        _state.add_trace_entry(
            phase="extract",
            agent="FactExtractor",
            reacts_to=[],
            summary=f"0 arguments, {_n_claims} claims — extraction heuristique (fallback, extraction_status=failed). Pipeline initialisé sans LLM exploitable.",
        )
    return _heuristic_result


def _parse_json_from_llm(raw: str) -> Dict[str, Any]:
    """Extract JSON from LLM response, handling markdown fences and noise."""
    text = raw.strip()
    if "```json" in text:
        text = text.split("```json")[1].split("```")[0]
    elif "```" in text:
        text = text.split("```")[1].split("```")[0]
    start = text.find("{")
    end = text.rfind("}") + 1
    if start >= 0 and end > start:
        try:
            parsed: Dict[str, Any] = json.loads(text[start:end])
            return parsed
        except json.JSONDecodeError:
            pass
    return {}


async def _invoke_propositional_logic(
    input_text: str, context: Dict[str, Any]
) -> Dict[str, Any]:
    """Invoke propositional logic analysis — translate arguments to propositions.

    Uses a 2-pass coordinated pipeline when possible (#547):
      Pass 1: Extract shared atom inventory from the run's reading window
      Pass 2: Generate per-argument formulas using ONLY shared atoms
    Falls back to on-the-fly NL translation, then template variables.

    If NL-to-logic translations are available from an upstream phase, uses
    those validated formulas. Otherwise falls back to template generation.
    (#208-H: wire NL-to-logic as pre-processing)
    """
    # Build propositional formulas from upstream arguments
    # #2850 lot 5 — the stateless population basis (filled by the helper).
    _pl_basis: Dict[str, Any] = {}
    args = _extract_arguments_from_context(input_text, context, basis=_pl_basis)
    # #705 Track LL: upstream formulas (DAG path: context["formulas"] or the
    # nl_to_logic phase) are whole-text/complex and frequently fail Tweety. We
    # capture them separately and run the robust 2-pass coordinated generator
    # ALWAYS, then UNION the upstream extras on top — instead of letting the
    # upstream formulas short-circuit the generator. That short-circuit was the
    # asymmetry that made the sequential/DAG path lose PL/FOL to the zero-shot
    # baseline; the conversational path already wins because it always runs the
    # 2-pass. Per-formula Tweety isolation below keeps only parseable survivors,
    # so unioning the upstream extras can only add verified count, never lower it.
    # Guard a non-list (e.g. a bare string formula) the same way the main path
    # does below (``if not isinstance(formulas, list): formulas = [str(formulas)]``)
    # — otherwise iterating a string silently char-splits it into garbage atoms.
    _raw_upstream = context.get("formulas")
    if isinstance(_raw_upstream, str):
        _raw_upstream = [_raw_upstream]
    upstream_formulas: List[str] = [str(f).strip() for f in (_raw_upstream or []) if f]
    formulas: Optional[List[str]] = None
    argument_mapping: Dict[str, str] = {}
    # #3122 — aligned with ``formulas``: the source unit id(s) each formula
    # was translated from, the PL twin of FOL's ``formula_units`` (#3107). A
    # translation batch names all its texts (the model was not asked to
    # separate them); a whole-text or upstream formula names none — the
    # absence is recorded, never invented.
    formula_units: List[List[str]] = []
    shared_atoms: List[str] = []

    # Retrieve state object for atomic_propositions storage
    state_obj = context.get("_state_object")

    # #3030 — ONE selection for every arm. The Pass 2 gate used to compute
    # the stratified selection (from the merged state population) while the
    # degraded arms below (NL fallback, template) formalised the EXTRACTION
    # WINDOW — a run whose Pass 2 yields no formula recorded a coverage it
    # never translated. The selection is computed once, before the arms, so
    # Pass 2 batches, the NL fallback and the template all read the same
    # ``_pl_targets`` the coverage record names. Cheap by construction:
    # state reads + a deterministic pick, no LLM. Stateless fallback: the
    # args chain minted as units (stable head, stated).
    _pl_merged = merged_population_units(state_obj)
    _pl_units = _pl_merged or [
        SelectableUnit(unit_id=f"arg_{i + 1}", text=str(a)) for i, a in enumerate(args)
    ]
    # #3537 (R1224, item 21a) — the budget follows the document's length, as
    # the per-argument pass's does: the flat 10 was a March count, and a long
    # document's tail was rationed away by it. Floored at 10, so a document
    # at or under five capacity-chunks draws the same units as before, byte
    # for byte. The stratified pick still decides WHICH units; nothing here
    # steers by the first reading (#3511's seam is untouched), except under
    # the budget-priority arm (#4081): ``budgeted_selection`` then seats the
    # central claims first, at the same budget.
    _pl_selection = budgeted_selection(
        state_obj,
        _pl_units,
        logic_unit_budget(state_text_length(state_obj) or len(input_text)),
    )
    _pl_targets = [u.text for u in _pl_selection.selected]

    # Track formula pipeline metrics (#655 Track MM)
    pl_metrics: Dict[str, Any] = {
        "upstream_nl": 0,
        "pass1_atoms": 0,
        "pass2_candidates": 0,
        "fallback_nl": 0,
        "template": 0,
        "pre_sanitize": 0,
        "post_sanitize": 0,
        "post_tweety": 0,
        "wide_net_extras": 0,
        "isolation_survivors": 0,
    }
    # #2850 lot 5 — on the STATELESS arm (no merged population: the helper's
    # caps are the only narrowing between extract and the translation), the
    # metrics name where the translated population came from. A state run
    # reads its units from the state and gets no stateless basis.
    if not _pl_merged and _pl_basis:
        pl_metrics["arguments_basis"] = dict(_pl_basis)

    if not formulas:
        # Ensure formulas is a list for mypy
        formulas = []
        # (#208-H) Check if NL-to-logic phase already produced PL translations
        nl_output = context.get("phase_nl_to_logic_output", {})
        nl_translations = (
            nl_output.get("translations", []) if isinstance(nl_output, dict) else []
        )
        pl_translations = [
            t
            for t in nl_translations
            if isinstance(t, dict)
            and t.get("logic_type") == "propositional"
            and t.get("is_valid")
        ]

        if pl_translations:
            # #705: capture upstream NL-to-logic formulas; do NOT short-circuit
            # the 2-pass — they are unioned in after the robust generator runs.
            # #2960: conjoin RENAMED formulas. Each translation's atom names
            # only mean something inside its own ``variables`` map; the raw
            # conjoin put two meanings under one ``p`` and produced a
            # mechanical UNSAT the report pinned on the first formulas.
            pl_renamed = rename_atoms_apart(pl_translations)
            upstream_formulas.extend(f.strip() for f in pl_renamed if f)
            argument_mapping.update(
                {
                    f[:30]: t.get("original_text", "")[:60]
                    for t, f in zip(pl_translations, pl_renamed)
                    if f
                }
            )
            pl_metrics["upstream_nl"] = len(upstream_formulas)
            logger.info(
                f"Captured {len(upstream_formulas)} upstream NL-to-logic PL "
                f"formulas (unioned after 2-pass) (#705)"
            )
        # ── 2-pass coordinated pipeline (#547) — always runs now (#705 LL).
        # Pass 1 (atom inventory) → Pass 2 (formulas using only shared atoms).
        if not formulas:
            try:
                import json as _json

                # Honors the OpenRouter toggle via _get_openai_client.
                client, model_id = _get_openai_client()
                if client is not None and input_text and len(input_text) > 100:
                    # #1737: the phase's reading window — one selection, two
                    # feeds (pass 1 inventory + the wide-net pass below).
                    # #3136 — the selection is kept: the wide-net pass amends
                    # the same head entry with the formulas it produced, so
                    # the record credits the head with what it actually did.
                    pl_reading, _pl_head_selection = selected_text_and_selection(
                        input_text,
                        LOGIC_READING_WINDOW,
                        "propositional_logic",
                        state=reading_state_from_context(context),
                    )
                    # #3537 — head-first, tiled beyond it (coordinator
                    # decision, 2026-11-20: tiled in full, no cap on k).
                    # Below one call's capacity the plan IS this selection,
                    # so the pass-1 prompt is byte-identical and no cassette
                    # key moves (ask 3). Above it the atom inventory reads
                    # the WHOLE text in k contiguous chunks at the measured
                    # capacity, from the selector's offset — the #2850 lot-10
                    # plan. LOGIC_READING_WINDOW is NOT raised: the head-first
                    # order and every downstream slice stay as measured.
                    _pl_offset = _pl_head_selection.offset
                    if len(input_text) - _pl_offset <= LOGIC_READING_WINDOW:
                        _pl_spans: List[Tuple[int, int]] = [
                            (_pl_offset, _pl_offset + len(pl_reading))
                        ]
                        _pl_readings = [pl_reading]
                    else:
                        _pl_spans = [
                            (o, min(o + WHOLE_TEXT_CALL_CAPACITY, len(input_text)))
                            for o in chunked_reading_offsets(
                                len(input_text),
                                WHOLE_TEXT_CALL_CAPACITY,
                                start=_pl_offset,
                            )
                        ]
                        _pl_readings = [input_text[_lo:_hi] for _lo, _hi in _pl_spans]
                    det_params = _get_determinism_params()

                    async def _pl_atoms_one_reading(
                        _reading: str,
                    ) -> Optional[List[str]]:
                        """One atom-inventory call over one planned reading."""
                        _prompt = (
                            "You are an expert in propositional logic. Your task is to identify "
                            "atomic propositions (basic facts) in the given text.\n\n"
                            "Output a JSON object with a single key 'propositions' mapping to a "
                            "list of strings. Each string is an atomic proposition name in "
                            "lowercase snake_case (e.g. 'is_mortal', 'foreign_threat').\n\n"
                            f"Text:\n{_reading}"
                        )
                        try:
                            _resp = await _guarded_chat_completion(
                                client,
                                model=model_id,
                                messages=[{"role": "user", "content": _prompt}],
                                **det_params,
                            )
                        except LLMCacheMiss:
                            raise  # #2320 — a replay miss traverses
                        except Exception as _atom_err:  # noqa: BLE001
                            logger.warning(
                                f"PL atom inventory reading failed: {_atom_err}"
                            )
                            return None
                        _data = _parse_json_from_llm(
                            _resp.choices[0].message.content or ""
                        )
                        # Validate atoms: alphanumeric + underscore.
                        return [
                            a
                            for a in _data.get("propositions", [])
                            if isinstance(a, str)
                            and re.match(r"^[a-zA-Z_][a-zA-Z0-9_]*$", a)
                        ]

                    # ── Pass 1: atom inventory over every planned reading ──
                    _pl_atom_answers = await gather_k_calls(
                        [_pl_atoms_one_reading(_r) for _r in _pl_readings]
                    )
                    _pl_windows_ok = 0
                    _pl_read_spans: List[Tuple[int, int]] = []
                    valid_atoms: List[str] = []
                    _seen_atoms: Set[str] = set()
                    # #3537 (R1199 decision) — per-window yield: the atoms
                    # each call RETURNED, plan order, None for a call that
                    # never answered. ``reading_calls`` says the whole text
                    # was SENT; this says what each window brought BACK, so
                    # the next panel cycle reads the extra windows' yield
                    # from the state instead of estimating it.
                    _pl_yields: List[Optional[int]] = [None] * len(_pl_readings)
                    # #3537 (R1202 item 27b) — per-window NEW yield: the atoms
                    # no earlier ANSWERED window returned, same plan order and
                    # None semantics as the yields. The merge loop below is
                    # where a name is first sighted, so the window that
                    # contributes each name is counted where it happens.
                    _pl_new_yields: List[Optional[int]] = [None] * len(_pl_readings)
                    for _pl_index, _pl_atoms in enumerate(_pl_atom_answers):
                        if _pl_atoms is None:
                            continue  # this window never answered: it read nothing
                        _pl_windows_ok += 1
                        _pl_yields[_pl_index] = len(_pl_atoms)
                        _pl_read_spans.append(_pl_spans[_pl_index])
                        _pl_new_this_window = 0
                        for _a in _pl_atoms:
                            if _a not in _seen_atoms:
                                _seen_atoms.add(_a)
                                valid_atoms.append(_a)
                                _pl_new_this_window += 1
                        _pl_new_yields[_pl_index] = _pl_new_this_window
                    # #2850 lot 4 — the document window's k of N on the
                    # payload, the UNION of the spans that ANSWERED (a failed
                    # window's span would overcount what it never saw).
                    _pl_chars_read = 0
                    _pl_span_end = -1
                    for _lo, _hi in sorted(_pl_read_spans):
                        if _hi <= _lo:
                            continue
                        _pl_chars_read += max(0, _hi - max(_lo, _pl_span_end))
                        _pl_span_end = max(_pl_span_end, _hi)
                    _pl_chars_read = min(_pl_chars_read, len(input_text))
                    pl_metrics["reading_window_chars"] = _pl_chars_read
                    # #3537 ask 1 — the reading calls ISSUED next to the k of
                    # N: a document's cost is the calls it paid for, answered
                    # or not (the coordinator asked for this figure in
                    # pl_metrics beside the character count).
                    pl_metrics["reading_calls"] = len(_pl_readings)
                    # #3537 (R1199) — the per-window yield beside the call
                    # count (see the loop above for the None semantics).
                    pl_metrics["reading_yields"] = _pl_yields
                    # #3537 (R1202 item 27b) — the NEW yield beside the yield:
                    # what each window added, not what it repeated.
                    pl_metrics["new_reading_yields"] = _pl_new_yields
                    pl_metrics["source_total"] = len(input_text)
                    if _pl_windows_ok > 1:
                        # The record says k windows and the union read —
                        # counts only (#2908), in the #3105 ``extra`` shape.
                        # One answered window keeps today's entry untouched.
                        _pl_recorder = getattr(
                            reading_state_from_context(context),
                            "record_reading_window",
                            None,
                        )
                        if _pl_recorder is not None:
                            _pl_recorder(
                                "propositional_logic",
                                _pl_head_selection,
                                extra={
                                    "windows": _pl_windows_ok,
                                    "chars_read": _pl_chars_read,
                                },
                            )
                    if valid_atoms:
                        shared_atoms = valid_atoms
                        pl_metrics["pass1_atoms"] = len(shared_atoms)
                        logger.info(
                            f"PL 2-pass Pass 1: {len(shared_atoms)} atoms extracted "
                            f"from the reading window"
                        )

                        # Store in state
                        if state_obj is not None and hasattr(
                            state_obj, "atomic_propositions"
                        ):
                            source_id = context.get("source_metadata", {}).get(
                                "opaque_id", "default"
                            )
                            state_obj.atomic_propositions[source_id] = shared_atoms

                    # ── Pass 2: Parallel batched formula generation (#729 Track XX) ──
                    # #3030 — the gate reads the population, not the window:
                    # `_extract_arguments_from_context` is non-empty on every
                    # branch except the degenerate `scores: {}` dict (measured
                    # in test_logic_arms_share_selection_3030), so the old
                    # `and args` half only guarded that one path — which the
                    # emptiness of `_pl_targets` subsumes (no population AND
                    # no window = nothing to formalise).
                    if shared_atoms and _pl_targets:
                        atoms_json = _json.dumps(
                            {"propositions": shared_atoms}, indent=2
                        )
                        _pl_batch_size = 3
                        # #2850 slice A — the target budget selects
                        # STRATIFIED units from the merged population
                        # (computed once above, #3030: every arm reads it) —
                        # the tail of a long document gets its formulas too.
                        # #3537 (item 21a): the budget is k(L) since the
                        # selection above, no longer the flat 10.
                        if state_obj is not None and hasattr(
                            state_obj, "record_analysis_coverage"
                        ):
                            state_obj.record_analysis_coverage(
                                "propositional_logic",
                                _pl_selection.k,
                                _pl_selection.n_total,
                                _pl_selection.bands_covered,
                                _pl_selection.bands_total,
                                span=_pl_selection.span,
                                largest_uncovered_stretch=(
                                    _pl_selection.largest_uncovered_stretch
                                ),
                                unit_ids=[u.unit_id for u in _pl_selection.selected],
                                extra_fields=budget_priority_record(
                                    state_obj, _pl_selection.priority_taken
                                ),
                            )
                            # #3136 — the formulas below come from these
                            # units, not from the head: record the units
                            # reading as its own site (the #3105 shape).
                            _record_logic_units_reading(
                                state_obj,
                                "propositional_logic_units",
                                _pl_selection,
                            )

                        # #2850 lot 4 — two capped reads touch this
                        # population: the document window feeding Pass 1, and
                        # the per-argument window a single-unit batch reads
                        # through. Both are named — payload counts plus ONE
                        # trace entry (the phase wrote none before: a reader
                        # could not see that its formalisation read a head).
                        _pl_over_cap = [
                            t for t in _pl_targets if len(t) > LOGIC_ARGUMENT_WINDOW
                        ]
                        pl_metrics["argument_window_cap"] = LOGIC_ARGUMENT_WINDOW
                        pl_metrics["argument_window_population"] = len(_pl_targets)
                        pl_metrics["argument_window_over_cap"] = len(_pl_over_cap)
                        _pl_window_bits = []
                        # #3537 — the note names what the pass-1 inventory
                        # actually read (the union of the answered windows),
                        # never the head slice it replaced.
                        if _pl_chars_read < len(input_text):
                            if _pl_windows_ok > 1:
                                _pl_window_bits.append(
                                    f"lecture {_pl_chars_read} des "
                                    f"{len(input_text)} caractères en "
                                    f"{_pl_windows_ok} fenêtres"
                                )
                            else:
                                _pl_window_bits.append(
                                    f"lecture {_pl_chars_read} des "
                                    f"{len(input_text)} caractères"
                                )
                        if _pl_over_cap:
                            _pl_window_bits.append(
                                f"fenêtre par argument ({LOGIC_ARGUMENT_WINDOW} car.) "
                                f"dépassée par {len(_pl_over_cap)} des "
                                f"{len(_pl_targets)} unités formalisées"
                            )
                        if (
                            _pl_window_bits
                            and state_obj is not None
                            and hasattr(state_obj, "add_trace_entry")
                        ):
                            state_obj.add_trace_entry(
                                phase="propositional_logic",
                                agent="PropositionalLogicAgent",
                                reacts_to=["extract"],
                                summary=(
                                    "Lecture limitée : "
                                    + ", ".join(_pl_window_bits)
                                    + ". (#2850)"
                                ),
                            )

                        async def _pl_batch_coro(_batch: list[str]) -> list[str]:
                            if len(_batch) == 1:
                                _texts_block = f"Text:\n{selected_text(_batch[0], LOGIC_ARGUMENT_WINDOW, 'propositional_batch_atoms')}"
                            else:
                                _parts = [
                                    f"Text {_i+1}:\n{_a[:1500]}"
                                    for _i, _a in enumerate(_batch)
                                ]
                                _texts_block = "\n\n".join(_parts)
                            _prompt = (
                                "You are an expert in propositional logic. Translate the "
                                f"{'texts' if len(_batch) > 1 else 'text'} below into logical "
                                "formulas using ONLY the provided atomic propositions.\n\n"
                                "Rules:\n"
                                "- Use ONLY the propositions from the list below. Do NOT invent new ones.\n"
                                "- Operators: ! (not), && (and), || (or), => (implies), <=> (iff)\n"
                                "- Output a JSON object with a single key 'formulas' mapping to a "
                                "list of formula strings.\n\n"
                                f"{_texts_block}\n\n"
                                f"Allowed propositions:\n{atoms_json}"
                            )
                            _resp = await _guarded_chat_completion(
                                client,
                                model=model_id,
                                messages=[{"role": "user", "content": _prompt}],
                                **det_params,
                            )
                            _raw = _resp.choices[0].message.content or ""
                            _pl_out: list[str] = _parse_json_from_llm(_raw).get(
                                "formulas", []
                            )
                            return _pl_out

                        _pl_coros = [
                            _pl_batch_coro(_pl_targets[_bi : _bi + _pl_batch_size])
                            for _bi in range(0, len(_pl_targets), _pl_batch_size)
                        ]
                        _pl_results = await asyncio.gather(
                            *_pl_coros, return_exceptions=True
                        )
                        for _idx, _res in enumerate(_pl_results):
                            if isinstance(_res, LLMCacheMiss):
                                raise _res  # #2320 — a replay miss traverses
                            if isinstance(_res, BaseException):
                                logger.debug(f"PL Pass 2 batch {_idx} failed: {_res}")
                                continue
                            # #3122 — the batch's unit ids, named for every
                            # formula it produced (FOL parity: coarse on
                            # purpose, the batch was one prompt).
                            _batch_units = [
                                u.unit_id
                                for u in _pl_selection.selected[
                                    _idx * _pl_batch_size : (_idx + 1) * _pl_batch_size
                                ]
                            ]
                            for f in _res:
                                if f and f not in formulas:
                                    formulas.append(f)
                                    formula_units.append(list(_batch_units))
                                    _src = _pl_targets[_idx * _pl_batch_size][:60]
                                    argument_mapping[f[:30]] = _src

                        if formulas:
                            pl_metrics["pass2_candidates"] = len(formulas)
                            logger.info(
                                f"PL 2-pass Pass 2: {len(formulas)} formulas generated "
                                f"with {len(shared_atoms)} shared atoms"
                            )

                        # ── Wide-net formula pass over the reading window ──
                        # Generate formulas from the run's bounded window to
                        # capture structural/tonal patterns missed per-arg.
                        # #3136 — this pass feeds on ``pl_reading``, the same
                        # 4000-char head as pass 1, so its prompt says
                        # EXCERPT: calling a bounded head "the FULL text" is a
                        # mislabel aimed at the model (the reader-side twin
                        # of the record defect).
                        per_arg_set = set(formulas)
                        try:
                            wt_prompt = (
                                "You are an expert in propositional logic. "
                                "Translate the EXCERPT below into logical "
                                "formulas using ONLY the provided atomic "
                                "propositions. The excerpt is this run's "
                                "reading window and may be shorter than the "
                                "document; do not assume it is the whole "
                                "text.\n\n"
                                "Focus on overarching logical structure: implications "
                                "between major claims, contradictions, conditional chains.\n"
                                "Rules:\n"
                                "- Use ONLY the propositions from the list below.\n"
                                "- Operators: ! (not), && (and), || (or), => (implies), <=> (iff)\n"
                                "- Output JSON with key 'formulas' (list of strings).\n\n"
                                f"Text:\n{pl_reading}\n\n"
                                f"Allowed propositions:\n{_json.dumps({'propositions': shared_atoms}, indent=2)}"
                            )
                            wt_resp = await _guarded_chat_completion(
                                client,
                                model=model_id,
                                messages=[{"role": "user", "content": wt_prompt}],
                                **det_params,
                            )
                            wt_raw = wt_resp.choices[0].message.content or ""
                            wt_data = _parse_json_from_llm(wt_raw)
                            wt_formulas = wt_data.get("formulas", [])
                            wide_net_extras = 0
                            for f in wt_formulas:
                                if f and f not in per_arg_set and f not in formulas:
                                    formulas.append(f)
                                    # #3122 — whole-document formula: no one
                                    # unit to name, and none is invented.
                                    formula_units.append([])
                                    argument_mapping[f[:30]] = input_text[:60]
                                    wide_net_extras += 1
                            if wide_net_extras:
                                pl_metrics["wide_net_extras"] = wide_net_extras
                                # #3136 — these formulas came from the HEAD:
                                # the head site says so, so the units line
                                # never absorbs them and the head line is not
                                # silent about what it produced.
                                if state_obj is not None and hasattr(
                                    state_obj, "record_reading_window"
                                ):
                                    # #3537 — this re-record REPLACES the
                                    # entry (#1737): the tiled pass-1's
                                    # ``windows``/``chars_read`` are carried
                                    # forward, or the head's formula count
                                    # would erase the k-of-N it just gained.
                                    _wt_extra: Dict[str, Any] = {
                                        "head_formulas": wide_net_extras
                                    }
                                    _wt_prev = getattr(
                                        state_obj, "reading_window_status", {}
                                    ).get("propositional_logic", {})
                                    for _wt_key in ("windows", "chars_read"):
                                        if _wt_key in _wt_prev:
                                            _wt_extra[_wt_key] = _wt_prev[_wt_key]
                                    state_obj.record_reading_window(
                                        "propositional_logic",
                                        _pl_head_selection,
                                        extra=_wt_extra,
                                    )
                                logger.info(
                                    f"PL wide-net pass: {wide_net_extras} extra formulas"
                                )
                        except LLMCacheMiss:
                            raise  # #2320 — replay miss traverses
                        except Exception as wt_err:
                            logger.debug(f"PL wide-net pass unavailable: {wt_err}")
            except LLMCacheMiss:
                raise  # #2320 — replay miss traverses
            except Exception as e:
                logger.debug(f"PL 2-pass pipeline unavailable: {e}")

            # #705 Track LL: union upstream complex formulas (nl_to_logic /
            # context["formulas"]) on top of the robust 2-pass formulas. The
            # per-formula Tweety isolation below keeps only parseable ones, so
            # this can only add verified survivors, never lower the count.
            if formulas is None:
                formulas = []
            for f in upstream_formulas:
                if f and f not in formulas:
                    formulas.append(f)
                    # #3122 — upstream NL-to-logic names no unit here (FOL
                    # parity): the absence is recorded, not invented.
                    formula_units.append([])

            # Fallback: on-the-fly NL translation only if nothing produced yet
            if not formulas:
                try:
                    from argumentation_analysis.services.nl_to_logic import (
                        NLToLogicTranslator,
                    )

                    translator = NLToLogicTranslator(
                        max_retries=2, logic_type="propositional"
                    )
                    batch = await translator.translate_batch(
                        # #3030 — the selection's head, not the window's:
                        # the coverage record names this population.
                        _pl_targets[:4],
                        logic_type="propositional",
                        check_consistency=False,
                    )
                    valid = [t for t in batch.translations if t.is_valid]
                    if valid:
                        formulas = [t.formula for t in valid]
                        # #3122 — this arm translates the 4-unit head as one
                        # batch; every formula names all attempted units (the
                        # FOL NL-fallback rule — coarse beats a false single).
                        _nl_batch_units = [
                            u.unit_id for u in _pl_selection.selected[:4]
                        ]
                        formula_units = [list(_nl_batch_units) for _ in valid]
                        argument_mapping = {
                            t.formula[:30]: t.original_text[:60] for t in valid
                        }
                        pl_metrics["fallback_nl"] = len(valid)
                        # The batch can be heuristic without a route; retain
                        # that provenance even when there is no state object.
                        pl_metrics["fallback_nl_method"] = getattr(
                            batch, "method", "unknown"
                        )
                        # #3030 residual (coord review R1088): when THIS arm
                        # is the producer, the record written at the Pass 2
                        # gate over-claims (k=10 attempted by Pass 2's empty
                        # batches, ≤4 attempted here). Re-record over the
                        # units this arm ATTEMPTED — the 4-unit head — bands
                        # and span recomputed by the selector's identity
                        # pass over the subset; n_total stays the population
                        # (record_analysis_coverage overwrites by design).
                        # Attempted, not validly translated: same counting
                        # rule as Pass 2's batches.
                        _pl_attempted = _pl_selection.selected[:4]
                        _pl_attempted_sel = select_for_budget(
                            list(_pl_attempted),
                            len(_pl_attempted),
                            text_length=state_text_length(state_obj),
                        )
                        if state_obj is not None and hasattr(
                            state_obj, "record_analysis_coverage"
                        ):
                            state_obj.record_analysis_coverage(
                                "propositional_logic",
                                _pl_attempted_sel.k,
                                _pl_selection.n_total,
                                _pl_attempted_sel.bands_covered,
                                _pl_attempted_sel.bands_total,
                                span=_pl_attempted_sel.span,
                                largest_uncovered_stretch=(
                                    _pl_attempted_sel.largest_uncovered_stretch
                                ),
                                unit_ids=[
                                    u.unit_id for u in _pl_attempted_sel.selected
                                ],
                                extra_fields={
                                    "fallback_nl_method": pl_metrics[
                                        "fallback_nl_method"
                                    ]
                                },
                            )
                        logger.info(
                            f"NL-to-logic translated {len(valid)}/{len(_pl_targets)} "
                            f"arguments to PL"
                        )
                except Exception as e:
                    logger.debug(f"NL-to-logic PL translation unavailable: {e}")

        if not formulas:
            # Final fallback: meaning-preserving readable atoms (#1260).
            # Previously opaque p1,p2 — now derive a readable slug per argument
            # via the existing _pl_atom() so the belief set stays interpretable.
            # #3030 — over the SELECTION, not the window: the recorded
            # coverage (k units) and the template's atom count now agree.
            prop_vars = [_pl_atom(a) for a in _pl_targets]
            formulas = list(prop_vars)
            # #3122 — the template mints one atom per selected unit: the
            # alignment is exact, one unit id per formula.
            formula_units = [[u.unit_id] for u in _pl_selection.selected]
            pl_metrics["template"] = len(prop_vars)
            argument_mapping = {prop_vars[i]: a[:60] for i, a in enumerate(_pl_targets)}
            # #1637: the belief set is built from the source arguments ONLY.
            # This fallback used to append `!{prop_vars[-1]}` whenever the
            # upstream fallacy axis had detected anything — planting a
            # contradiction on the LAST atom (unrelated to whatever argument the
            # fallacy actually targeted) and turning `satisfiable` into False.
            # That made the SAT verdict a function of the fallacy axis rather
            # than of the propositional structure, and it fired exactly on the
            # path where NL→PL translation had produced nothing, i.e. where the
            # axis has nothing to say. Same family as the FOL template
            # fabrication removed in #1278 (see the note in
            # _invoke_fol_reasoning); this PL one was one line, so the sweep
            # missed it. A fallacy is a rhetorical defect, not a propositional
            # contradiction: re-aiming the negation at the targeted argument
            # would be a better-aimed fabrication, not a fix (#1019 fail-loud).

    if not isinstance(formulas, list):
        formulas = [str(formulas)]

    # Sanitize formulas for Tweety compatibility (#537)
    pl_metrics["pre_sanitize"] = len(formulas)
    # #3122 — snapshot for the alignment re-map below: the sanitizer rewrites
    # formula text and drops some, so the unit each formula came from is read
    # back by re-sanitizing its input (deterministic), never guessed.
    _pl_pre_sanitized = [str(f) for f in formulas]
    try:
        from argumentation_analysis.agents.core.logic.pl_formula_sanitizer import (
            PLFormulaSanitizer,
        )

        sanitizer = PLFormulaSanitizer()
        san_result = sanitizer.sanitize_batch(formulas)
        if san_result.sanitized_formulas:
            pl_metrics["post_sanitize"] = len(san_result.sanitized_formulas)
            logger.info(
                f"PL sanitizer: {san_result.total_sanitized}/{san_result.total_input} "
                f"formulas sanitized"
            )
            formulas = san_result.sanitized_formulas
            if len(formula_units) == len(_pl_pre_sanitized):
                _san_units: Dict[str, List[str]] = {}
                for _f, _u in zip(_pl_pre_sanitized, formula_units):
                    try:
                        _s = sanitizer.sanitize_formula(_f)
                    except Exception:
                        _s = None
                    if _s is not None:
                        _san_units.setdefault(str(_s), list(_u))
                formula_units = [_san_units.get(str(f), []) for f in formulas]
            # Store symbol mapping for interpretation
            if san_result.symbol_mapping:
                argument_mapping.update(
                    {v: k for k, v in san_result.symbol_mapping.items()}
                )
    except Exception as san_err:
        logger.debug(f"PL sanitizer unavailable ({san_err}), using raw formulas")

    # Bind bridge outside the try so the except isolation loop can reference it
    # even if TweetyBridge import/construction itself raises (#697 Track HH).
    bridge = None

    def _pl_cause_for(
        _checked: List[str],
        _checked_units: List[List[str]],
        _verdict: Optional[bool],
        _bridge: Any,
    ) -> Dict[str, Any]:
        """#3122 — the cause of an UNSAT verdict, from facts in hand.

        The PL twin of #3107's ``_cause_for``: nothing for a satisfiable or
        undecided theory. The conflict site is a minimal unsatisfiable core by
        deletion (≤ one solver call per formula, the issue's bound); a solver
        hiccup mid-sweep degrades to the whole theory (``mus`` False) — a
        coarser honest boundary, never a silent absence.
        """
        if _verdict is not False:
            return {}
        _speakers: Dict[str, Any] = {}
        _prov = getattr(state_obj, "argument_provenance", None)
        if isinstance(_prov, dict):
            for _uid, _entry in _prov.items():
                if isinstance(_entry, dict) and isinstance(_entry.get("speaker"), str):
                    _speakers[str(_uid)] = _entry["speaker"]

        def _oracle(_subset: Sequence[Any]) -> bool:
            _v, _m = _bridge.check_consistency(
                "\n".join(str(f) for f in _subset), "propositional"
            )
            return _v is False  # a None (degraded) verdict confirms nothing

        try:
            _core = mus_by_deletion(_checked, _oracle)
            return {
                "consistency_cause": classify_pl_inconsistency(
                    _checked, _checked_units, _speakers, core_indices=_core
                )
            }
        except Exception as _mus_err:
            logger.warning(
                f"PL MUS sweep unavailable ({_mus_err}) — classifying the "
                "whole theory as the honest boundary."
            )
            return {
                "consistency_cause": classify_pl_inconsistency(
                    _checked, _checked_units, _speakers
                )
            }

    try:
        from argumentation_analysis.agents.core.logic.tweety_bridge import TweetyBridge

        bridge = TweetyBridge()
        belief_set_str = "\n".join(str(f) for f in formulas)
        # #1208 (FP-10): use the detailed consistency API so the REAL PySAT
        # model (named proposition -> bool assignment) is persisted, not the
        # fabricated ``{p1: True, ...}`` placeholder that silently dropped the
        # solver witness. Also exposes the axiom/query counts the state
        # contract expects.
        is_consistent, sat_model, msg = await asyncio.to_thread(
            bridge.check_consistency_detailed, belief_set_str, "propositional"
        )
        pl_metrics["post_tweety"] = len(formulas)
        # Fallback model only when PySAT returned no structured witness (e.g.
        # Tweety-fallback path or UNSAT). Empty dict is honest for UNSAT.
        persisted_model = sat_model if isinstance(sat_model, dict) else {}
        # FP-20 #1244: opt-in multi-backend cross-validation. ADDITIVE — only
        # runs when the caller passes context["compare_backends"], leaving the
        # default path (single configured PySAT solver) untouched. Surfaces every
        # available PL/SAT backend's verdict + timing + agreement flag so
        # disagreement is visible, never silently reconciled (mandate R468,
        # #1019). Failure here must not break the primary verdict, so best-effort.
        pl_backend_comparison: Optional[Dict[str, Any]] = None
        if context.get("compare_backends") and bridge is not None:
            try:
                pl_backend_comparison = await bridge.compare_pl_backends(belief_set_str)
                logger.info(
                    "PL backend comparison: agreement=%s, decided=%s",
                    pl_backend_comparison.get("agreement"),
                    pl_backend_comparison.get("decided"),
                )
                for _dis in pl_backend_comparison.get("disagreement", []):
                    logger.warning("PL backend %s", _dis)
            except Exception as _cmp_err:
                logger.warning(f"PL backend comparison skipped ({_cmp_err}).")
        # #3122 — an UNSAT verdict states its cause (minimal core by deletion,
        # classified with the shared fol_cause vocabulary) and the theory
        # carries its per-formula sources whatever the verdict.
        pl_cause: Dict[str, Any] = {}
        if is_consistent is False:
            pl_cause = await asyncio.to_thread(
                _pl_cause_for, formulas, formula_units, False, bridge
            )
        return {
            "formulas": formulas,
            "satisfiable": bool(is_consistent),
            "model": persisted_model,
            "axiom_count": len(formulas),
            "query_count": 0,  # PL consistency is a satisfiability check (no entailment query)
            "message": msg,
            "logic_type": "propositional",
            "argument_mapping": argument_mapping
            or {_pl_atom(a): a[:60] for a in _pl_targets},
            "pl_metrics": pl_metrics,
            **(
                {"pl_backend_comparison": pl_backend_comparison}
                if pl_backend_comparison is not None
                else {}
            ),
            **(
                {"formula_sources": [list(u) for u in formula_units]}
                if len(formula_units) == len(formulas) and any(formula_units)
                else {}
            ),
            **(
                {"consistency_cause": pl_cause["consistency_cause"]} if pl_cause else {}
            ),
        }
    except Exception as e:
        # Per-formula isolation retry: one bad formula should not kill the batch.
        # Parse each formula individually and keep only those accepted by Tweety.
        logger.warning(
            f"PL Tweety batch parse failed ({e}). "
            f"Attempting per-formula isolation with {len(formulas)} formulas."
        )
        valid_formulas = []
        if bridge is not None:
            for formula in formulas:
                try:
                    single_bs = str(formula)
                    await asyncio.to_thread(
                        bridge.check_consistency, single_bs, "propositional"
                    )
                    valid_formulas.append(formula)
                except Exception:
                    logger.debug(f"PL formula rejected by Tweety: {formula}")
        # #3122 — the survivors keep their units, matched by text captured
        # before any later rewrite (FOL parity with its ``_unit_of``).
        _unit_of = (
            {str(f): list(u) for f, u in zip(formulas, formula_units)}
            if len(formula_units) == len(formulas)
            else {}
        )
        survivor_units = [_unit_of.get(str(f), []) for f in valid_formulas]

        # Survivors imply a bridge; the second test only narrows its type.
        if valid_formulas and bridge is not None:
            pl_metrics["post_tweety"] = len(valid_formulas)
            pl_metrics["isolation_survivors"] = len(valid_formulas)
            logger.info(
                f"PL per-formula isolation: {len(valid_formulas)}/{len(formulas)} "
                f"formulas accepted by Tweety"
            )
            # #2499: the survivors are checked together, and the verdict and the
            # model come from that check only. The net used to publish
            # ``satisfiable: True`` with an all-True model built from the
            # argument texts, so {p, !p} plus one unparsable formula came out
            # satisfiable. Same motif as the FOL net (_attempt_isolation): a
            # combined check that fails reports None (unverified), never True.
            iso_satisfiable: Optional[bool] = None
            iso_model: Dict[str, Any] = {}
            iso_msg = "combined consistency unverified"
            try:
                iso_consistent, iso_sat_model, iso_msg = await asyncio.to_thread(
                    bridge.check_consistency_detailed,
                    "\n".join(str(f) for f in valid_formulas),
                    "propositional",
                )
                iso_satisfiable = bool(iso_consistent)
                iso_model = iso_sat_model if isinstance(iso_sat_model, dict) else {}
            except Exception as iso_err:
                logger.warning(
                    "PL isolation: combined consistency check failed (%s) — "
                    "reporting unverified (None), not fabricated True.",
                    iso_err,
                )
                iso_msg = f"combined consistency unverified: {iso_err}"
            # #3122 — same contract as the main path: an UNSAT survivors'
            # verdict states its cause, and the theory carries its sources.
            iso_cause: Dict[str, Any] = {}
            if iso_satisfiable is False:
                iso_cause = await asyncio.to_thread(
                    _pl_cause_for, valid_formulas, survivor_units, False, bridge
                )
            return {
                "formulas": valid_formulas,
                "satisfiable": iso_satisfiable,
                "model": iso_model,
                "axiom_count": len(valid_formulas),
                "query_count": 0,
                "message": iso_msg,
                "logic_type": "propositional",
                "argument_mapping": argument_mapping
                or {_pl_atom(a): a[:60] for a in _pl_targets},
                "isolation_retry": True,
                "rejected_count": len(formulas) - len(valid_formulas),
                "pl_metrics": pl_metrics,
                **(
                    {"formula_sources": [list(u) for u in survivor_units]}
                    if any(survivor_units)
                    else {}
                ),
                **(
                    {"consistency_cause": iso_cause["consistency_cause"]}
                    if iso_cause
                    else {}
                ),
            }

        # All formulas failed — fail-loud (#1019, RA-8 #1053)
        pl_metrics["post_tweety"] = 0
        raise RuntimeError(
            "Propositional logic analysis unavailable: all Tweety solvers failed "
            f"for {len(formulas)} formulas. JVM/Tweety required."
        )


#: #3545 — sentence-initial conclusion markers, a closed list (the languages
#: the corpus and the translator work in). The split is the production rule;
#: the planted texts of the witness merely carry it.
_FOL_CONCLUSION_MARKERS: Tuple[str, ...] = (
    "so ",
    "therefore ",
    "thus ",
    "hence ",
    "donc ",
    "par conséquent ",
    "d'où ",
    "ainsi ",
    "alors ",
)


def _split_conclusion_span(text: str) -> Optional[Tuple[str, str]]:
    """Split a unit at its LAST sentence-initial conclusion marker (#3545).

    Sentence-initial: at the start of the text, or after sentence punctuation
    with only whitespace between. The marker belongs to neither span — it is
    scaffolding, not a premise. Returns ``(premises, conclusion)`` or ``None``
    when no marker fires or either span is empty: no honest query can be
    minted from the remainder.
    """

    def _sentence_initial(lowered: str, idx: int) -> bool:
        if idx == 0:
            return True
        j = idx - 1
        while j >= 0 and lowered[j].isspace():
            j -= 1
        return j < 0 or lowered[j] in ".!?;:"

    lowered = text.lower()
    best: Optional[Tuple[int, int]] = None
    for marker in _FOL_CONCLUSION_MARKERS:
        search_from = 0
        while True:
            idx = lowered.find(marker, search_from)
            if idx < 0:
                break
            if _sentence_initial(lowered, idx) and (best is None or idx > best[0]):
                best = (idx, idx + len(marker))
            search_from = idx + 1
    if best is None:
        return None
    premises = text[: best[0]].strip()
    conclusion = text[best[1] :].strip()
    if not premises or not conclusion:
        return None
    return premises, conclusion


def _conclusion_marked(units: Sequence[Any]) -> List[Tuple[Any, str, str]]:
    """The units the marker rule keeps, as ``(unit, premises, conclusion)``.

    #3545 — the rule is applied in ONE place: the query loop and the
    ``no_formula`` early return of ``_invoke_fol_reasoning`` both count through
    it, so the census's ``marked`` is measured on every path that has a
    selection, never left at a zero that would read as a measurement.
    """

    marked: List[Tuple[Any, str, str]] = []
    for unit in units:
        split = _split_conclusion_span(str(getattr(unit, "text", "") or ""))
        if split is not None:
            marked.append((unit, split[0], split[1]))
    return marked


#: #3545 — the tri-state verdict as a record's one word. ``None`` keeps its
#: own name (#2447): a query the reasoner never answered is not "not entailed".
_FOL_VERDICT_NAMES: Dict[Optional[bool], str] = {
    True: "entailed",
    False: "not_entailed",
    None: "no_verdict",
}


#: #3545 — the conclusion query's own account of its absence: a closed
#: vocabulary naming the FIRST gate that emptied ``inferences``. The c22 panel
#: read the same empty list for three weeks and no field could tell "no selected
#: unit carries the marker" (measured on c22: 0 of 78) from "the spans did not
#: translate" — the translator was never reached there, and the reading said
#: "designed absence". The census below is counts plus one of these words, never
#: text: it is what turns the zero into a measurement.
_FOL_CONCLUSION_STOPS: FrozenSet[str] = frozenset(
    {
        # the phase never handed the query anything (earlier arm failed first)
        "not_run",
        # the phase returned before the query: its NL→FOL arms produced no
        # formula, so the consistency leg was declared unavailable (#1278)
        "no_formula",
        # the query was handed an empty selection
        "no_unit",
        # no selected unit carries the sentence-initial marker the rule needs
        "no_marked_unit",
        # marked units exist, but a premise or conclusion span is no formula
        "spans_untranslated",
        # the premise signature could not be built for the marked units
        "signature_error",
        # the query call raised (its class name is recorded, never its text)
        "unavailable",
        # at least one query was minted; its verdict may still be ``no_verdict``
        "minted",
    }
)


def _empty_conclusion_census(stop: str) -> Dict[str, Any]:
    """#3545 — the conclusion-query census, empty. Counts and one closed word.

    Keys are stable (the panel read and the export tests name them):
    ``units`` handed over, ``marked`` kept by the marker rule, ``spans_submitted``
    to the translator, ``spans_with_formula`` that came back valid — both counted
    per submission, so a span two units share counts twice —
    ``untranslated`` and ``signature_errors`` marked units lost per step,
    ``minted`` records written, and ``stop`` — the first gate that emptied the
    list. ``error_type`` is added only on ``unavailable``.
    """
    if stop not in _FOL_CONCLUSION_STOPS:  # pragma: no cover - caller's bug
        raise ValueError(f"unknown conclusion-query stop: {stop!r}")
    return {
        "units": 0,
        "marked": 0,
        "spans_submitted": 0,
        "spans_with_formula": 0,
        "untranslated": 0,
        "signature_errors": 0,
        "minted": 0,
        "stop": stop,
    }


async def _fol_entailment_inferences(
    units: List[Any],
    *,
    fol_handler: Any = None,
    situation_note: str = "",
    stats: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    """Mint one conclusion query per marked unit, answer it, record it (#3545).

    The chain the panel never had: text → persona → KB → query → solver → act
    sentence. Per unit whose text carries a conclusion marker:

    * the KB is that unit's STATED premises — the spans come from the unit's
      own text, and the historian's note never adds a premise formula of its
      own; when the note was in the translation context the record names it
      (``minted_under``, #3377) so model knowledge is never counted as the
      speaker's (``premise_texts_source`` stays ``stated`` for the SPANS);
    * the query is the conclusion span's first formula, renamed to the KB
      signature's declared names;
    * the answer comes from ``FOLHandler.execute_fol_query`` ->
      ``_in_jvm_entailment`` (#2502): tri-state, and ``None`` records
      ``no_verdict`` with its message — never "not entailed" (#2447).

    Units without a marker, or whose spans do not translate, yield no record:
    #1631's bar for what ``inferences`` carries stands.

    ``stats``, when the caller passes a dict, becomes the live census
    (``_empty_conclusion_census``): the counts above plus ONE word of
    ``_FOL_CONCLUSION_STOPS`` naming the first gate that emptied the list. The
    empty ``inferences`` alone never said which gate it was (#3545). On an
    exception the dict keeps what was measured up to the raise.
    """
    census = _empty_conclusion_census("no_unit")
    census["units"] = len(units)
    # When the caller lends a dict, it BECOMES the census: an exception below
    # leaves in it everything measured up to the raise (the caller then names
    # the gate ``unavailable``), instead of an all-zero dict that would read
    # as "nothing was handed over".
    if stats is not None:
        stats.clear()
        stats.update(census)
        census = stats
    marked = _conclusion_marked(units)
    census["marked"] = len(marked)
    records: List[Dict[str, Any]] = []
    spans: List[str] = []
    formulas_by_text: Dict[str, List[str]] = {}
    untranslated = 0
    signature_errors = 0
    if marked:
        from argumentation_analysis.services.nl_to_logic import (
            NLToLogicTranslator,
            TranslationResult,
        )

        translator = NLToLogicTranslator(max_retries=2, logic_type="fol")
        for _unit, premises_text, conclusion_text in marked:
            spans.extend((premises_text, conclusion_text))
        batch = await translator.translate_batch(
            spans,
            logic_type="fol",
            check_consistency=False,
            context_note=situation_note,
        )
        for item in batch.translations:
            key = " ".join(str(getattr(item, "original_text", "") or "").split())
            if not bool(getattr(item, "is_valid", False)):
                continue
            for formula in TranslationResult.split_formulas(
                str(getattr(item, "formula", "") or "")
            ):
                text = str(formula).strip()
                if text:
                    formulas_by_text.setdefault(key, []).append(text)

        from argumentation_analysis.agents.core.logic.fol_logic_agent import (
            FOLLogicAgent,
        )

        minted_under = (
            "historian_note" if str(situation_note).strip() else "document_text"
        )
        for unit, premises_text, conclusion_text in marked:
            key_p = " ".join(premises_text.split())
            key_c = " ".join(conclusion_text.split())
            premise_formulas = formulas_by_text.get(key_p, [])
            conclusion_formulas = formulas_by_text.get(key_c, [])
            if not premise_formulas or not conclusion_formulas:
                untranslated += 1
                continue
            try:
                # Declare symbols used by either side, but never assert the
                # conclusion as a premise: doing so would make entailment trivial.
                meta = FOLLogicAgent.extract_fol_metadata(
                    premise_formulas + [conclusion_formulas[0]]
                )
                kb_text = "\n".join(
                    str(line)
                    for line in list(meta["signature_lines"])
                    + [""]
                    + list(meta["formulas"][: len(premise_formulas)])
                )
                # Read the same single-pass renaming as the premises; the
                # final formula is the query, not an asserted KB formula.
                query = meta["formulas"][-1]
            except Exception as signature_err:
                signature_errors += 1
                logger.warning(
                    "FOL conclusion query: the premise signature could not be "
                    "built for %s (%s); no record.",
                    getattr(unit, "unit_id", "?"),
                    signature_err,
                )
                continue
            # Compare the original predicate names before the common signature
            # legalises them. Independent translations can invent disjoint names;
            # a solver answer in that case would describe the translation only.
            try:
                premise_predicates = set(
                    FOLLogicAgent.extract_fol_metadata(premise_formulas)[
                        "predicate_map"
                    ]
                )
                query_predicates = set(
                    FOLLogicAgent.extract_fol_metadata([conclusion_formulas[0]])[
                        "predicate_map"
                    ]
                )
            except Exception:
                # The joint signature may succeed while a separate extraction
                # fails. Without both sets there is no justified comparison.
                reason = "query_predicates_unidentified"
            else:
                if not query_predicates:
                    # Even a logical constant may be decidable by a solver; this
                    # predicate-overlap gate cannot justify a verdict for it.
                    reason = "query_predicates_unidentified"
                elif not query_predicates.intersection(premise_predicates):
                    reason = "query_predicate_absent_from_premises"
                else:
                    reason = ""
            verdict: Optional[bool] = None
            message = reason or "no handler; no query verdict"
            if fol_handler is not None and not reason:
                try:
                    verdict, message = await asyncio.to_thread(
                        fol_handler.execute_fol_query, kb_text, query
                    )
                except Exception as solver_err:
                    verdict, message = None, f"FOL query error: {solver_err}"
            records.append(
                {
                    "unit_ids": [str(getattr(unit, "unit_id", "") or "")],
                    "premises": premise_formulas,
                    "premise_texts_source": "stated",
                    "minted_under": minted_under,
                    "query": query,
                    "verdict": _FOL_VERDICT_NAMES.get(verdict, "no_verdict"),
                    **({"reason": reason} if reason else {}),
                    "message": str(message or "")[:200],
                }
            )
    # #3545 — the census. The first gate that emptied the list, named; the
    # counts beside it say how far the chain went.
    census["spans_submitted"] = len(spans)
    # A span is a SUBMISSION, counted once per unit that submits it: two marked
    # units sharing a premise span submitted four spans and four came back with
    # a formula. Counting the distinct texts instead read a lost span where the
    # translator had lost none (cross-review of #3839).
    census["spans_with_formula"] = sum(
        1 for span in spans if " ".join(str(span).split()) in formulas_by_text
    )
    census["untranslated"] = untranslated
    census["signature_errors"] = signature_errors
    census["minted"] = len(records)
    if not units:
        census["stop"] = "no_unit"
    elif not marked:
        census["stop"] = "no_marked_unit"
    elif records:
        census["stop"] = "minted"
    elif signature_errors and not untranslated:
        census["stop"] = "signature_error"
    else:
        census["stop"] = "spans_untranslated"
    return records


async def _invoke_fol_reasoning(
    input_text: str, context: Dict[str, Any]
) -> Dict[str, Any]:
    """Invoke first-order logic analysis — translate arguments to FOL predicates.

    If NL-to-logic translations are available from an upstream phase, uses
    those validated formulas. Otherwise falls back to template generation.
    (#208-H: wire NL-to-logic as pre-processing)
    """
    # #1737: keep the untouched document for reading-window selection — the
    # directive prepend below would otherwise have the selector judge the
    # directives (punctuated prose) and read them instead of the corpus.
    _doc_text_fol = input_text
    # RA-4 #1049 item 3: inject strategic directives for LLM-guided FOL translation
    _strat_text_fol, _strat_ids_fol = _get_strategic_directives(context)
    if _strat_text_fol:
        input_text = f"{_strat_text_fol}\n\n{input_text}"

    # #2850 lot 5 — the stateless population basis (filled by the helper).
    _fol_basis: Dict[str, Any] = {}
    args = _extract_arguments_from_context(input_text, context, basis=_fol_basis)
    # #705 Track LL: capture upstream FOL formulas (DAG nl_to_logic /
    # context["formulas"]) separately and run the robust 2-pass generator
    # ALWAYS, then UNION the upstream extras — mirrors the PL fix so the
    # sequential/DAG path stops losing FOL to the zero-shot baseline. Per-formula
    # Tweety isolation keeps only parseable survivors.
    upstream_formulas: List[str] = [
        str(f).strip() for f in (context.get("formulas") or []) if f
    ]
    formulas: Optional[List[str]] = None
    # #3107 — where each formula came from, aligned with ``formulas``: the
    # source unit id(s) of the translation batch that produced it. A batch of
    # several texts names them ALL (the model returns one flat list per batch,
    # so a single unit would be a fabrication); formulas whose origin this
    # phase does not know (upstream NL-to-logic) keep an empty entry.
    formula_units: List[List[str]] = []
    fol_metadata_shared: Dict[str, Any] = {}
    # #900/#939: Default to eprover (robust), tweety is fallback of last resort
    fol_solver_choice = context.get("fol_solver", "eprover")
    fol_metadata_shared["fol_solver"] = fol_solver_choice
    if fol_solver_choice != "eprover":
        logger.info(
            f"FOL solver override: {fol_solver_choice} (parametric selector --fol-solver)"
        )

    # Retrieve state object for fol_shared_signature storage
    state_obj = context.get("_state_object")

    # #3030 — ONE selection for every arm, mirroring the PL hoist: the
    # stratified selection is computed once, before the arms, so the Pass 2
    # batches and the NL fallback below read the same ``_fol_targets`` the
    # coverage record names. Cheap by construction: state reads + a
    # deterministic pick, no LLM. Stateless fallback: the args chain minted
    # as units (stable head, stated).
    _fol_merged = merged_population_units(state_obj)
    _fol_units = _fol_merged or [
        SelectableUnit(unit_id=f"arg_{i + 1}", text=str(a)) for i, a in enumerate(args)
    ]
    # #3537 (R1224, item 21a) — same k(L) budget as the PL selection above,
    # on the document's own length (``input_text`` may carry the retrieval's
    # stratified head here; ``_doc_text_fol`` is the document).
    # #4081 — through ``budgeted_selection``: the stratified pick, unless the
    # budget-priority arm seats the central claims first (same budget).
    _fol_selection = budgeted_selection(
        state_obj,
        _fol_units,
        logic_unit_budget(state_text_length(state_obj) or len(_doc_text_fol)),
    )
    _fol_targets = [u.text for u in _fol_selection.selected]

    # Track FOL formula pipeline metrics (#655 Track MM)
    # #1630: widened from Dict[str, int] to carry the rejected-formula NAMES
    # (isolation_rejected_count stays int; rejected_formulas is List[str]) so a
    # parse-poison is diagnosable from the artefact without a re-run (DoD item 4).
    fol_metrics: Dict[str, Any] = {
        "upstream_nl": 0,
        "pass1_sorts": 0,
        "pass1_predicates": 0,
        "pass2_candidates": 0,
        "fallback_nl": 0,
        "template": 0,
        "pre_sanitize": 0,
        "post_sanitize": 0,
        "pre_tweety": 0,
        "post_tweety": 0,
        "isolation_survivors": 0,
        # #4290: the rejected formulas are named on EVERY path that returns a
        # result — empty when nothing was rejected. The net was the only
        # writer, and it runs only when the combined check fails: a formula
        # the sanitizer now leaves out before the net left the field ABSENT
        # on the paths the net never reaches. Absent is not "nothing was
        # rejected"; the two are different readings of the same artefact.
        "isolation_rejected_count": 0,
        "rejected_formulas": [],
    }
    # #2850 lot 5 — same stateless disclosure as the PL arm (see there).
    if not _fol_merged and _fol_basis:
        fol_metrics["arguments_basis"] = dict(_fol_basis)

    if not formulas:
        # Ensure formulas is a list for mypy
        formulas = []
        # (#208-H) Check if NL-to-logic phase already produced FOL translations
        nl_output = context.get("phase_nl_to_logic_output", {})
        nl_translations = (
            nl_output.get("translations", []) if isinstance(nl_output, dict) else []
        )
        fol_translations = [
            t
            for t in nl_translations
            if isinstance(t, dict)
            and t.get("logic_type") == "fol"
            and t.get("is_valid")
        ]

        if fol_translations:
            # #705: capture upstream NL-to-logic formulas; do NOT short-circuit
            # the 2-pass — they are unioned in after the robust generator runs.
            # #2960: rename apart BEFORE splitting — every fragment of one
            # translation shares its variables map, so the renaming applies
            # per translation, not per fragment.
            for f_renamed in rename_atoms_apart(fol_translations):
                # FOL formulas may be semicolon-separated
                for f in f_renamed.split(";"):
                    f = f.strip()
                    if f and f not in upstream_formulas:
                        upstream_formulas.append(f)
            logger.info(
                f"Captured {len(upstream_formulas)} upstream NL-to-logic FOL "
                f"formulas (unioned after 2-pass) (#705)"
            )
        # ── FOL 2-pass coordinated pipeline (#544) — always runs (#705 LL).
        # Pass 1: shared signature (sorts/predicates/constants) from the
        # run's reading window — the vocabulary only, never the formulas.
        # Pass 2: per-argument formulas using ONLY the shared signature.
        if not formulas:
            try:
                # Honors the OpenRouter toggle via _get_openai_client.
                client, model_id = _get_openai_client()
                if client is not None and input_text and len(input_text) > 100:
                    # #1737: reading window on the ORIGINAL document (not the
                    # directive-prepended input_text).
                    fol_reading, _fol_head_selection = selected_text_and_selection(
                        _doc_text_fol,
                        LOGIC_READING_WINDOW,
                        "fol_reasoning",
                        state=reading_state_from_context(context),
                    )
                    # #3537 — the FOL lens tiles exactly like the PL one:
                    # below one call's capacity the plan IS this selection
                    # (byte-identical prompt, ask 3); above it the signature
                    # pass reads the WHOLE original document in k contiguous
                    # chunks at the measured capacity, from the selector's
                    # offset (#2850 lot-10 plan). LOGIC_READING_WINDOW is not
                    # raised.
                    _fol_offset = _fol_head_selection.offset
                    if len(_doc_text_fol) - _fol_offset <= LOGIC_READING_WINDOW:
                        _fol_spans: List[Tuple[int, int]] = [
                            (_fol_offset, _fol_offset + len(fol_reading))
                        ]
                        _fol_readings = [fol_reading]
                    else:
                        _fol_spans = [
                            (
                                o,
                                min(o + WHOLE_TEXT_CALL_CAPACITY, len(_doc_text_fol)),
                            )
                            for o in chunked_reading_offsets(
                                len(_doc_text_fol),
                                WHOLE_TEXT_CALL_CAPACITY,
                                start=_fol_offset,
                            )
                        ]
                        _fol_readings = [
                            _doc_text_fol[_lo:_hi] for _lo, _hi in _fol_spans
                        ]
                    det_params = _get_determinism_params()
                    # #3658 item 36c — both FOL passes (shared signature and
                    # per-argument formulas) called _guarded_chat_completion
                    # with determinism only, so an uncapped answer stopped at
                    # the route's ingress default (measured 3 stops on 7 calls,
                    # R1206). The ONE shared ceiling rides both passes; a cap
                    # the site already set wins, and 0 omits the key.
                    if _PHASE_MAX_TOKENS and not (
                        det_params.get("max_completion_tokens")
                        or det_params.get("max_tokens")
                    ):
                        det_params = {
                            **det_params,
                            "max_completion_tokens": _PHASE_MAX_TOKENS,
                        }

                    async def _fol_signature_one_reading(
                        _reading: str,
                    ) -> Optional[Dict[str, Any]]:
                        """One signature call over one planned reading."""
                        _prompt = (
                            "You are a formal logic expert. Analyze the text and extract a "
                            "first-order logic signature.\n\n"
                            "Output a JSON object with:\n"
                            '- "sorts": dict mapping sort_name -> list of constant names '
                            '(e.g. {"Person": ["socrates", "plato"]})\n'
                            '- "predicates": dict mapping pred_name -> list of arg sort names '
                            '(e.g. {"Mortal": ["Person"], "Human": ["Person"]})\n'
                            '- "constants": dict mapping const_name -> description '
                            '(e.g. {"socrates": "the philosopher"})\n\n'
                            "Rules:\n"
                            "- Sorts: group related constants (Person, Country, etc.)\n"
                            "- Predicates: CamelCase, list arg sorts\n"
                            "- Constants: lowercase\n"
                            '- If unsure about sort, use "Thing"\n\n'
                            f"Text:\n{_reading}"
                        )
                        try:
                            _resp = await _guarded_chat_completion(
                                client,
                                model=model_id,
                                messages=[{"role": "user", "content": _prompt}],
                                **det_params,
                            )
                        except LLMCacheMiss:
                            raise  # #2320 — a replay miss traverses
                        except Exception as _sig_err:  # noqa: BLE001
                            logger.warning(f"FOL signature reading failed: {_sig_err}")
                            return None
                        return _parse_json_from_llm(
                            _resp.choices[0].message.content or ""
                        )

                    # ── Pass 1: shared signature over every planned reading ──
                    _fol_sig_answers = await gather_k_calls(
                        [_fol_signature_one_reading(_r) for _r in _fol_readings]
                    )
                    _fol_windows_ok = 0
                    _fol_read_spans: List[Tuple[int, int]] = []
                    sorts: Dict[str, List[str]] = {}
                    predicates: Dict[str, List[str]] = {}
                    constants_raw: Dict[str, Any] = {}
                    # #3537 (R1199 decision) — per-window yield, FOL arm: the
                    # PREDICATES each call returned (the R1199 table's unit),
                    # plan order, None for a call that never answered.
                    _fol_yields: List[Optional[int]] = [None] * len(_fol_readings)
                    # #3537 (R1202 item 27b) — per-window NEW predicates, same
                    # plan order and None semantics: a name first sighted HERE
                    # counts for THIS window, and a failed window's names never
                    # enter the merge, so a later window that answers them
                    # counts them as new.
                    _fol_new_yields: List[Optional[int]] = [None] * len(_fol_readings)
                    for _fol_index, _sig in enumerate(_fol_sig_answers):
                        if _sig is None:
                            continue  # this window never answered: it read nothing
                        _fol_windows_ok += 1
                        _fol_yields[_fol_index] = len(_sig.get("predicates") or {})
                        _fol_read_spans.append(_fol_spans[_fol_index])
                        _fol_new_this_window = 0
                        # Merge in plan order, first sighting wins — the
                        # cross-window rule of #2850 lot 10.
                        for _s, _names in (_sig.get("sorts") or {}).items():
                            if not isinstance(_names, list):
                                continue
                            _merged = sorts.setdefault(_s, [])
                            for _n in _names:
                                if _n not in _merged:
                                    _merged.append(_n)
                        for _p, _args in (_sig.get("predicates") or {}).items():
                            if not isinstance(_args, list):
                                continue
                            if _p not in predicates:
                                _fol_new_this_window += 1
                            _merged_p = predicates.setdefault(_p, [])
                            for _arg in _args:
                                if _arg not in _merged_p:
                                    _merged_p.append(_arg)
                        for _c, _desc in (_sig.get("constants") or {}).items():
                            constants_raw.setdefault(_c, _desc)
                        _fol_new_yields[_fol_index] = _fol_new_this_window
                    # #2850 lot 4 — same k-of-N pair as the PL arm, over the
                    # ORIGINAL document, the union of the spans that ANSWERED.
                    _fol_chars_read = 0
                    _fol_span_end = -1
                    for _lo, _hi in sorted(_fol_read_spans):
                        if _hi <= _lo:
                            continue
                        _fol_chars_read += max(0, _hi - max(_lo, _fol_span_end))
                        _fol_span_end = max(_fol_span_end, _hi)
                    _fol_chars_read = min(_fol_chars_read, len(_doc_text_fol))
                    fol_metrics["reading_window_chars"] = _fol_chars_read
                    # #3537 ask 1 — the reading calls ISSUED beside the k of N.
                    fol_metrics["reading_calls"] = len(_fol_readings)
                    # #3537 (R1199) — the per-window yield beside the call
                    # count (see the loop above for the None semantics).
                    fol_metrics["reading_yields"] = _fol_yields
                    # #3537 (R1202 item 27b) — the NEW predicates beside the
                    # yield: what each window added, not what it repeated.
                    fol_metrics["new_reading_yields"] = _fol_new_yields
                    fol_metrics["source_total"] = len(_doc_text_fol)
                    if _fol_windows_ok > 1:
                        _fol_recorder = getattr(
                            reading_state_from_context(context),
                            "record_reading_window",
                            None,
                        )
                        if _fol_recorder is not None:
                            _fol_recorder(
                                "fol_reasoning",
                                _fol_head_selection,
                                extra={
                                    "windows": _fol_windows_ok,
                                    "chars_read": _fol_chars_read,
                                },
                            )

                    if sorts or constants_raw:
                        if not sorts and constants_raw:
                            sorts = {"Thing": list(constants_raw.keys())}
                        # #3537 — pass 2 reads the MERGED signature: the
                        # windows' union, in the shape the prompt builder
                        # expects, exactly the parsed dict a single call
                        # used to hand it.
                        sig_data = {
                            "sorts": sorts,
                            "predicates": predicates,
                            "constants": constants_raw,
                        }
                        fol_metrics["pass1_sorts"] = len(sorts)
                        fol_metrics["pass1_predicates"] = len(predicates)
                        fol_metadata_shared = {
                            "sorts": sorts,
                            "predicates": predicates,
                            "constants_raw": constants_raw,
                            "fol_solver": fol_solver_choice,
                        }
                        logger.info(
                            f"FOL 2-pass Pass 1: {len(sorts)} sorts, "
                            f"{len(predicates)} predicates, "
                            f"{sum(len(v) for v in sorts.values())} constants extracted"
                        )

                        # Store in state
                        if state_obj is not None and hasattr(
                            state_obj, "fol_shared_signature"
                        ):
                            source_id = context.get("source_metadata", {}).get(
                                "opaque_id", "default"
                            )
                            state_obj.fol_shared_signature[source_id] = (
                                fol_metadata_shared
                            )

                        # ── Pass 2: Parallel batched FOL formula generation (#729) ──
                        # #3030 — the gate reads the population, not the
                        # window: `_extract_arguments_from_context` is
                        # non-empty on every branch except the degenerate
                        # `scores: {}` dict (measured in
                        # test_logic_arms_share_selection_3030), which the
                        # emptiness of `_fol_targets` subsumes.
                        if _fol_targets:
                            sig_json = json.dumps(sig_data, indent=2)
                            _fol_batch_size = 3
                            # #2850 slice A — same gesture as the PL pass: the
                            # budget selects stratified units from the merged
                            # population (computed once above, #3030: every
                            # arm reads it). #3537 (item 21a): that budget is
                            # k(L) since the selection above, no longer the
                            # flat 10.
                            if state_obj is not None and hasattr(
                                state_obj, "record_analysis_coverage"
                            ):
                                state_obj.record_analysis_coverage(
                                    "fol_reasoning",
                                    _fol_selection.k,
                                    _fol_selection.n_total,
                                    _fol_selection.bands_covered,
                                    _fol_selection.bands_total,
                                    span=_fol_selection.span,
                                    largest_uncovered_stretch=(
                                        _fol_selection.largest_uncovered_stretch
                                    ),
                                    unit_ids=[
                                        u.unit_id for u in _fol_selection.selected
                                    ],
                                    extra_fields=budget_priority_record(
                                        state_obj, _fol_selection.priority_taken
                                    ),
                                )
                                # #3136 — every FOL formula below comes from
                                # these units; pass 1 only fixed the
                                # signature. Record the units reading as its
                                # own site (the #3105 shape).
                                _record_logic_units_reading(
                                    state_obj, "fol_reasoning_units", _fol_selection
                                )

                            # #2850 lot 4 — same disclosure as the PL arm:
                            # document window and per-argument window, on the
                            # payload and in one trace entry.
                            _fol_over_cap = [
                                t
                                for t in _fol_targets
                                if len(t) > LOGIC_ARGUMENT_WINDOW
                            ]
                            fol_metrics["argument_window_cap"] = LOGIC_ARGUMENT_WINDOW
                            fol_metrics["argument_window_population"] = len(
                                _fol_targets
                            )
                            fol_metrics["argument_window_over_cap"] = len(_fol_over_cap)
                            _fol_window_bits = []
                            # #3537 — the note names what the signature pass
                            # actually read (union of answered windows), never
                            # the head slice it replaced.
                            if _fol_chars_read < len(_doc_text_fol):
                                if _fol_windows_ok > 1:
                                    _fol_window_bits.append(
                                        f"lecture {_fol_chars_read} des "
                                        f"{len(_doc_text_fol)} caractères en "
                                        f"{_fol_windows_ok} fenêtres"
                                    )
                                else:
                                    _fol_window_bits.append(
                                        f"lecture {_fol_chars_read} des "
                                        f"{len(_doc_text_fol)} caractères"
                                    )
                            if _fol_over_cap:
                                _fol_window_bits.append(
                                    f"fenêtre par argument "
                                    f"({LOGIC_ARGUMENT_WINDOW} car.) dépassée par "
                                    f"{len(_fol_over_cap)} des "
                                    f"{len(_fol_targets)} unités formalisées"
                                )
                            if (
                                _fol_window_bits
                                and state_obj is not None
                                and hasattr(state_obj, "add_trace_entry")
                            ):
                                state_obj.add_trace_entry(
                                    phase="fol_reasoning",
                                    agent="FOLLogicAgent",
                                    reacts_to=["extract"],
                                    summary=(
                                        "Lecture limitée : "
                                        + ", ".join(_fol_window_bits)
                                        + ". (#2850)"
                                    ),
                                )

                            async def _fol_batch_coro(_batch: list[str]) -> list[str]:
                                if len(_batch) == 1:
                                    _texts_block = f"Text:\n{selected_text(_batch[0], LOGIC_ARGUMENT_WINDOW, 'fol_batch_signature')}"
                                else:
                                    _parts = [
                                        f"Text {_i+1}:\n{_a[:1500]}"
                                        for _i, _a in enumerate(_batch)
                                    ]
                                    _texts_block = "\n\n".join(_parts)
                                _prompt = (
                                    "You are a formal logic expert. Translate the "
                                    f"{'texts' if len(_batch) > 1 else 'text'} below into "
                                    "first-order logic formulas using ONLY the "
                                    "provided signature.\n\n"
                                    "Rules:\n"
                                    "- Use ONLY the predicates and constants from the signature\n"
                                    "- Predicates: CamelCase, constants: lowercase\n"
                                    "- Quantifiers: forall X: (...), exists X: (...)\n"
                                    "- Operators: ! (not), && (and), || (or), => (implies)\n"
                                    "- Output JSON with key 'formulas' (list of formula strings)\n\n"
                                    f"{_texts_block}\n\n"
                                    f"Signature:\n{sig_json}"
                                )
                                _resp = await _guarded_chat_completion(
                                    client,
                                    model=model_id,
                                    messages=[{"role": "user", "content": _prompt}],
                                    **det_params,
                                )
                                _raw = _resp.choices[0].message.content or ""
                                _fol_out: list[str] = _parse_json_from_llm(_raw).get(
                                    "formulas", []
                                )
                                return _fol_out

                            _fol_coros = [
                                _fol_batch_coro(
                                    _fol_targets[_bi : _bi + _fol_batch_size]
                                )
                                for _bi in range(0, len(_fol_targets), _fol_batch_size)
                            ]
                            _fol_results = await asyncio.gather(
                                *_fol_coros, return_exceptions=True
                            )
                            for _idx, _res in enumerate(_fol_results):
                                if isinstance(_res, LLMCacheMiss):
                                    raise _res  # #2320 — a replay miss traverses
                                if isinstance(_res, BaseException):
                                    logger.debug(
                                        f"FOL Pass 2 batch {_idx} failed: {_res}"
                                    )
                                    continue
                                # #3107 — the batch this answer came from: its
                                # texts are the provenance of its formulas.
                                _batch_units = [
                                    u.unit_id
                                    for u in _fol_selection.selected[
                                        _idx
                                        * _fol_batch_size : (_idx + 1)
                                        * _fol_batch_size
                                    ]
                                ]
                                for f in _res:
                                    f = (
                                        f.strip()
                                        if isinstance(f, str)
                                        else str(f).strip()
                                    )
                                    if f and f not in formulas:
                                        formulas.append(f)
                                        formula_units.append(list(_batch_units))

                            if formulas:
                                fol_metrics["pass2_candidates"] = len(formulas)
                                logger.info(
                                    f"FOL 2-pass Pass 2: {len(formulas)} formulas generated "
                                    f"with shared signature"
                                )
            except LLMCacheMiss:
                raise  # #2320 — replay miss traverses
            except Exception as e:
                logger.debug(f"FOL 2-pass pipeline unavailable: {e}")

            # #705 Track LL: union upstream complex FOL formulas on top of the
            # robust 2-pass formulas. Per-formula Tweety isolation (below) keeps
            # only parseable survivors, so this can only add verified count.
            if formulas is None:
                formulas = []
            for f in upstream_formulas:
                if f and f not in formulas:
                    formulas.append(f)
                    # #3107 — upstream NL-to-logic names no unit here: the
                    # absence is recorded, not invented.
                    formula_units.append([])

            # Fallback: on-the-fly NL translation only if nothing produced yet
            if not formulas:
                try:
                    from argumentation_analysis.services.nl_to_logic import (
                        NLToLogicTranslator,
                    )

                    translator = NLToLogicTranslator(max_retries=2, logic_type="fol")
                    batch = await translator.translate_batch(
                        # #3030 — the selection's head, not the window's:
                        # the coverage record names this population.
                        _fol_targets[:4],
                        logic_type="fol",
                        check_consistency=False,
                    )
                    valid = [t for t in batch.translations if t.is_valid]
                    if valid:
                        formulas = []
                        fol_metrics["fallback_nl"] = len(valid)
                        fol_metrics["fallback_nl_method"] = getattr(
                            batch, "method", "unknown"
                        )
                        # #3107 — the NL translator answers one batch for its
                        # head of texts; the batch is the provenance boundary,
                        # and the cause names it as coarse rather than
                        # pretending to know which text produced which formula.
                        _nl_batch_units = [
                            u.unit_id for u in _fol_selection.selected[:4]
                        ]
                        from argumentation_analysis.services.nl_to_logic import (
                            TranslationResult as _NLTranslationResult,
                        )

                        for t in valid:
                            # R1158 — the ONE reader of the joined contract.
                            for f in _NLTranslationResult.split_formulas(t.formula):
                                formulas.append(f)
                                formula_units.append(list(_nl_batch_units))
                        # #3030 residual (coord review R1088): mirror of the
                        # PL gesture — when this arm produces, re-record the
                        # coverage over the units it ATTEMPTED (the 4-unit
                        # head), bands and span recomputed; n_total stays the
                        # population. Attempted, not validly translated.
                        _fol_attempted = _fol_selection.selected[:4]
                        _fol_attempted_sel = select_for_budget(
                            list(_fol_attempted),
                            len(_fol_attempted),
                            text_length=state_text_length(state_obj),
                        )
                        if state_obj is not None and hasattr(
                            state_obj, "record_analysis_coverage"
                        ):
                            state_obj.record_analysis_coverage(
                                "fol_reasoning",
                                _fol_attempted_sel.k,
                                _fol_selection.n_total,
                                _fol_attempted_sel.bands_covered,
                                _fol_attempted_sel.bands_total,
                                span=_fol_attempted_sel.span,
                                largest_uncovered_stretch=(
                                    _fol_attempted_sel.largest_uncovered_stretch
                                ),
                                unit_ids=[
                                    u.unit_id for u in _fol_attempted_sel.selected
                                ],
                                extra_fields={
                                    "fallback_nl_method": fol_metrics[
                                        "fallback_nl_method"
                                    ]
                                },
                            )
                        logger.info(
                            f"NL-to-logic translated {len(valid)}/{len(_fol_targets)} "
                            f"arguments to FOL"
                        )
                except Exception as e:
                    logger.debug(f"NL-to-logic FOL translation unavailable: {e}")

        # Track B #1278 (anti-théâtre #1019): the template fabrication fallback
        # that lived here (Asserted(argN), Undermines(fallacyN, argM),
        # Fallacious(argM), ``forall X: Fallacious(X)->!FullySupported(X)``) is
        # REMOVED. Those predicates are not translated from the source — they
        # are fabricated to make the FOL axis "look alive". Downstream they
        # produced a "consistent" verdict on meaningless formulas (or, when no
        # arguments were extracted, an empty belief set that
        # fol_handler.check_consistency reports as "trivially consistent sur
        # vide"), masking NL→FOL starvation as a confident result. The honest
        # fail-loud early-return below now handles the no-translation case.

    if not isinstance(formulas, list):
        formulas = [str(formulas)]
        formula_units = [[]]

    # #1631: `inferences` carries what the FOL reasoning produced — nothing
    # else. It used to be filled, BEFORE any formula reached Tweety, with one
    # "Argument undermined by <type> fallacy" line per fallacy detected by the
    # upstream hierarchical axis, and returned on every exit path including the
    # ones where the prover decided nothing. Three things were wrong with it:
    # none of those lines is an inference (no derivation from the KB, a purely
    # lexical restatement); none names the argument concerned, so it was a
    # LOSSY copy of the fallacy axis (the source record carries a target id);
    # and it survived prover failure, so an artefact could carry
    # `consistent: None` + "Degraded: no verdict" alongside a list of claims
    # rendered under a heading announcing a Tweety verification.
    # Reader census before removal (DoD item 1, #1631): zero readers, by name
    # or by whole-dict serialization — the removal cannot change the deliverable.
    # Tweety can do deduction; wiring it is a separate question. Until then the
    # honest value is the empty list, and the field marks the place.
    # #3545 answers that question: the conclusion-query wiring below fills
    # ``inferences`` with one RECORD per marked unit (premises, query, verdict,
    # unit ids). The empty list stays the honest value on every path the
    # wiring does not reach (no translation, no bridge).
    inferences: List[Dict[str, Any]] = []
    # #3545 — the conclusion query's census, live from here so every return
    # path carries it: a phase that never reached the query says "not_run",
    # one whose arms produced no formula says "no_formula", and so on.
    conclusion_census: Dict[str, Any] = _empty_conclusion_census("not_run")

    def _cause_for(
        _checked: List[str],
        _checked_units: List[List[str]],
        _verdict: Optional[bool],
    ) -> Dict[str, Any]:
        """#3107 — the cause of an INCONSISTENT verdict, from facts in hand.

        Nothing is returned for a consistent or undecided theory: there is no
        cause to state, and an empty cause on a consistent theory would read
        as one. Speakers come only from what an extractor recorded
        (``argument_provenance[unit]["speaker"]``) — the branch is never
        invented, and a missing speaker lowers the claim to source units.
        """
        if _verdict is not False:
            return {}
        _speakers: Dict[str, Any] = {}
        _prov = getattr(state_obj, "argument_provenance", None)
        if isinstance(_prov, dict):
            for _uid, _entry in _prov.items():
                if isinstance(_entry, dict) and isinstance(_entry.get("speaker"), str):
                    _speakers[str(_uid)] = _entry["speaker"]
        return {
            "consistency_cause": classify_inconsistency(
                _checked, _checked_units, _speakers
            )
        }

    # Track B #1278: gate fol_handler.py:830 from the caller. When NO real FOL
    # formula was translated from the source arguments, do NOT hand an empty
    # belief set to the prover — check_consistency treats the empty theory as
    # "trivially consistent" (mathematically sound; see
    # test_empty_belief_set_still_consistent), which downstream reads as a
    # confident "FOL consistent" verdict on a corpus the pipeline failed to
    # formalize. Fail loud: mark the axis unavailable with the honest reason.
    # (#1019; coordinator R479: gate the empty case — do not fabricate FOL nor
    # over-engineer the NL→FOL prompt.)
    if not formulas:
        logger.warning(
            "FOL reasoning: no formulas translated from %d argument(s) — "
            "marking axis unavailable:no-translation (not 'trivially "
            "consistent sur vide', #1278/#1019).",
            # #3030 — the selection is what the run tried to translate.
            len(_fol_targets),
        )
        # #3545 — the early return is the gate: fill its census before
        # leaving, from the same selection and the same marker rule.
        conclusion_census["units"] = len(_fol_selection.selected)
        conclusion_census["marked"] = len(_conclusion_marked(_fol_selection.selected))
        conclusion_census["stop"] = "no_formula"
        return {
            "formulas": [],
            "fol_signature": [],
            "fol_metadata": {},
            "consistent": None,
            "inferences": inferences,
            # #3545 — the query was not reached; the selection's marker count
            # is still measured, so the census says whether a marked unit
            # existed under this gate.
            "conclusion_query": conclusion_census,
            "confidence": 0.0,
            "message": (
                "unavailable:no-translation — NL→FOL produced no valid "
                "formulas from the source arguments; the belief set is empty "
                "and is NOT reported as 'trivially consistent' (#1278/#1019)."
            ),
            "fol_status": "unavailable:no-translation",
            "logic_type": "first_order",
            "argument_count": len(args),
            "fol_metrics": fol_metrics,
            **({"strategic_objective_ids": _strat_ids_fol} if _strat_ids_fol else {}),
        }

    # Bind bridge outside the try so the except isolation loop can reference it
    # even if TweetyBridge import/construction itself raises (#697 Track HH).
    bridge = None

    # #1630: per-formula isolation net. Two defects made it dead code:
    #   (1) the handler (fol_handler.check_consistency, FP-3 #1192) signals a
    #       parse/reasoner failure by RETURNING (None, "Degraded ..."), not by
    #       raising. So the combined check completes without exception and the
    #       except below never armed — the net was unreachable on the very
    #       failure mode it was built for.
    #   (2) the per-formula loop triaged on absence-of-exception, which accepted
    #       every formula under the None-return mode (handler returns, doesn't
    #       raise) → valid_formulas == formulas → the net was empty even when it
    #       ran.
    # The fix: trigger the net on the combined-check None-verdict too (wired
    # after the combined check), and triage on the RETURNED verdict — None ⇒ the
    # formula did not parse / could not be reasoned about in isolation ⇒ the
    # poison, rejected; True/False ⇒ it parses (decidable on its own) ⇒ kept.
    # FP-6 #1197 still holds for the survivors combined check: parse ≠ decide,
    # the tri-state passes through; never fabricate True from parse-success.
    async def _attempt_isolation(trigger: str) -> Optional[Dict[str, Any]]:
        """Return the survivor-result dict, or None when no formula survives.

        Never raises: per-formula and combined failures are caught internally so
        the caller can fall through to its own honest degraded return.
        """
        # formulas is non-None at every call site (assigned in the try before
        # either branch calls this), but the closure captures the declared
        # Optional type — guard once to narrow it for the whole body.
        if formulas is None:
            return None
        valid_formulas: List[str] = []
        rejected_formulas: List[str] = []
        if bridge is not None:
            # #2492: each formula is checked over the SET's constants. Its
            # own constants alone leave a universal rule without any and
            # declare ``thing = {}``, which Tweety refuses: the rule was
            # rejected as a poison and the survivors' verdict published
            # without it. The predicates stay the formula's own, so an arity
            # another formula contradicts is not charged to this one.
            try:
                set_domain = FOLLogicAgent.extract_fol_metadata(formulas)["constants"]
            except Exception as domain_err:
                logger.warning(
                    "FOL isolation: the set's constants could not be read "
                    "(%s); each formula is checked over its own.",
                    domain_err,
                )
                set_domain = None
            for formula in formulas:
                try:
                    single_meta = FOLLogicAgent.extract_fol_metadata(
                        [formula], domain=set_domain
                    )
                    single_bs = "\n".join(
                        str(f)
                        for f in single_meta["signature_lines"]
                        + [""]
                        + single_meta["formulas"]
                    )
                    f_verdict, _f_msg = await asyncio.to_thread(
                        bridge.check_consistency, single_bs, "first_order"
                    )
                except SolverInputDefect:
                    # #2489: Prover9 refused the input our builder made. The
                    # formula is not Tweety's poison, and dropping it would
                    # hide the defect.
                    raise
                except Exception as single_err:
                    logger.debug(
                        "FOL formula rejected by Tweety (exception): %s — %s",
                        formula,
                        single_err,
                    )
                    rejected_formulas.append(formula)
                    continue
                # None ⇒ did not parse / could not reason about the formula in
                # isolation ⇒ the poison. True/False ⇒ it parses (decidable on
                # its own) ⇒ keep. (#1630 triage on verdict, not on absence of
                # exception; FP-3 #1192 tri-state.)
                if f_verdict is None:
                    logger.debug(
                        "FOL formula rejected by Tweety (None verdict): %s",
                        formula,
                    )
                    rejected_formulas.append(formula)
                else:
                    valid_formulas.append(formula)
        fol_metrics["isolation_survivors"] = len(valid_formulas)
        # DoD item 4: the rejected formulas are NAMED in the metrics artefact,
        # not only logged at debug — diagnosable without a re-run.
        fol_metrics["isolation_rejected_count"] = len(rejected_formulas)
        fol_metrics["rejected_formulas"] = rejected_formulas
        if not valid_formulas:
            logger.info(
                "FOL per-formula isolation (%s): 0/%d survived.",
                trigger,
                len(formulas),
            )
            return None
        logger.info(
            "FOL per-formula isolation (%s): %d/%d formulas accepted by Tweety.",
            trigger,
            len(valid_formulas),
            len(formulas),
        )
        # #3107 — the survivors' provenance, read BEFORE the renaming below
        # rewrites their text: the alignment is by formula, and the formulas
        # are unique (the merge dedups on the string).
        _unit_of = {str(_f): _u for _f, _u in zip(formulas or [], formula_units)}
        survivor_units = [_unit_of.get(str(_f), []) for _f in valid_formulas]
        surv_meta = FOLLogicAgent.extract_fol_metadata(valid_formulas)
        surv_signature = surv_meta["signature_lines"]
        # #2468: the belief set and the report pair the signature with the
        # formulas renamed to it.
        valid_formulas = surv_meta["formulas"]
        iso_consistent: Optional[bool] = None
        iso_msg = "combined consistency unverified"
        if bridge is not None:
            try:
                combined_bs = "\n".join(
                    str(f) for f in surv_signature + [""] + valid_formulas
                )
                iso_consistent, iso_msg = await asyncio.to_thread(
                    bridge.check_consistency, combined_bs, "first_order"
                )
            except SolverInputDefect:
                raise
            except Exception as iso_err:
                logger.warning(
                    "FOL isolation: combined consistency check failed (%s) — "
                    "reporting unverified (None), not fabricated True.",
                    iso_err,
                )
                iso_consistent = None
        return {
            "formulas": valid_formulas,
            "fol_signature": surv_signature,
            "fol_metadata": surv_meta,
            "consistent": iso_consistent,
            "inferences": inferences,
            # #3545 — the query runs before the consistency check, so the
            # isolation path carries its census like the main return.
            "conclusion_query": conclusion_census,
            "confidence": (
                0.6
                if iso_consistent is True
                else (0.0 if iso_consistent is None else 0.4)
            ),
            "message": iso_msg,
            # Track B #1278: real formulas survived per-formula isolation;
            # "decided" only on a definite prover verdict (#1019).
            "fol_status": (
                "decided" if iso_consistent in (True, False) else "unverified"
            ),
            "logic_type": "first_order",
            "argument_count": len(args),
            "isolation_retry": True,
            "rejected_count": len(rejected_formulas),
            "fol_metrics": fol_metrics,
            # #3107 — each surviving formula keeps the unit(s) it came from.
            "formula_sources": [list(_u) for _u in survivor_units],
            # #3107 — an inconsistent survivor set states its cause too;
            # dropping it here would silence exactly the path taken when the
            # combined theory failed to parse.
            **_cause_for(valid_formulas, survivor_units, iso_consistent),
            **({"strategic_objective_ids": _strat_ids_fol} if _strat_ids_fol else {}),
        }

    try:
        from argumentation_analysis.agents.core.logic.tweety_bridge import TweetyBridge
        from argumentation_analysis.agents.core.logic.fol_logic_agent import (
            FOLLogicAgent,
        )

        bridge = TweetyBridge()

        # #3545 — the conclusion query. One per marked unit of the same
        # selection the arms formalised (#3030's one-selection doctrine):
        # the unit's stated premises are the KB, its conclusion the query,
        # answered by the same JVM the consistency check uses. Guarded: a
        # query that cannot be minted or answered records its own absence —
        # it never degrades the consistency verdict this phase exists to
        # produce.
        try:
            from argumentation_analysis.agents.core.context.historian import (
                context_note as _fol_historian_note,
            )

            _fol_note = _fol_historian_note(state_obj) if state_obj is not None else ""
        except Exception:
            _fol_note = ""
        try:
            inferences = await _fol_entailment_inferences(
                list(_fol_selection.selected),
                fol_handler=getattr(bridge, "fol_handler", None),
                situation_note=_fol_note,
                stats=conclusion_census,
            )
        except Exception as _infer_err:
            logger.warning(
                "FOL conclusion query unavailable (%s); inferences stays " "empty.",
                _infer_err,
            )
            inferences = []
            # #3545 — the census names this gate too (the class, never the
            # text: a translator error can quote corpus spans).
            conclusion_census["stop"] = "unavailable"
            conclusion_census["error_type"] = type(_infer_err).__name__

        # Convert Unicode FOL operators to ASCII before signature extraction (#677)
        fol_metrics["pre_sanitize"] = len(formulas)
        formulas = [FOLLogicAgent.unicode_to_ascii_fol(f) for f in formulas]

        # Identifiers renamed to the signature's names (#677). #2468: the
        # renaming is extract_fol_metadata's, the one the agent uses too; this
        # phase no longer carries its own loop.
        meta = FOLLogicAgent.extract_fol_metadata(formulas)
        fol_signature = meta["signature_lines"]
        formulas = meta["formulas"]
        fol_metrics["post_sanitize"] = len(formulas)

        # #4290 — the #1278 gate above reads the formulas BEFORE the
        # sanitizer. A formula the sanitizer cannot read is left out, never
        # silently: a set whose EVERY formula was left out arrives here
        # empty. Handed to the prover, the empty theory reads as "trivially
        # consistent" — a confident FOL verdict on a set that holds no
        # formula at all (#1278/#1019). The gate runs a second time, on what
        # survived the sanitizer.
        if not formulas:
            _skipped = meta.get("sanitization", {}).get("skipped_formulas", [])
            logger.warning(
                "FOL reasoning: every formula was left out by the FOL "
                "sanitizer (%d skipped) — marking axis unavailable:parse-fail "
                "(not 'trivially consistent sur vide', #4290/#1278/#1019).",
                len(_skipped),
            )
            return {
                "formulas": [],
                # The signature of a theory that holds no formula is not a
                # finding: nothing is declared for an empty belief set.
                "fol_signature": [],
                "fol_metadata": meta,
                "consistent": None,
                "inferences": inferences,
                "conclusion_query": conclusion_census,
                "confidence": 0.0,
                "message": (
                    "unavailable:parse-fail — every formula the FOL phase "
                    "produced was left out by the FOL sanitizer "
                    f"({len(_skipped)} skipped); no formula could be read "
                    "into a verifiable belief set, so no consistency verdict "
                    "(#4290/#1278/#1019)."
                ),
                "fol_status": "unavailable:parse-fail",
                "logic_type": "first_order",
                "argument_count": len(args),
                "fol_metrics": fol_metrics,
                **(
                    {"strategic_objective_ids": _strat_ids_fol}
                    if _strat_ids_fol
                    else {}
                ),
            }

        belief_set_str = "\n".join(str(f) for f in fol_signature + [""] + formulas)
        fol_metrics["pre_tweety"] = len(formulas)
        is_consistent, msg = await asyncio.to_thread(
            bridge.check_consistency, belief_set_str, "first_order"
        )
        fol_metrics["post_tweety"] = len(formulas)
        # #4290: the reason names what the FOL sanitizer repaired, so a state
        # never carries the parser's abort alone.
        _fol_sanitize_note = FOLLogicAgent._sanitization_note(meta)
        if _fol_sanitize_note:
            msg = f"{msg} ({_fol_sanitize_note})"
        # #1630: the handler returns (None, "Degraded ...") on parse failure since
        # FP-3 #1192 — the combined check completes WITHOUT raising, so the except
        # below never arms on this failure mode. Trigger the per-formula net here
        # on the None-verdict so isolation is reachable (DoD item 1). If isolation
        # yields no survivors, fall through to the honest None-return below (the
        # combined check's own None stays unverified — never fabricated, #1019).
        if is_consistent is None:
            _iso = await _attempt_isolation(
                "degraded: combined KB returned None verdict (#1192)"
            )
            if _iso is not None:
                return _iso
        # FP-19 #1243: opt-in multi-prover cross-validation. ADDITIVE — only runs
        # when the caller passes context["compare_backends"], leaving the default
        # path (single configured solver) untouched. Surfaces every available FOL
        # backend's verdict + timing + agreement flag so disagreement is visible,
        # never silently reconciled (mandate R468, #1019). Failure here must not
        # break the primary verdict, so it is best-effort — except a defect of
        # our own solver input, which fails the phase as the primary check does
        # (#2491).
        fol_backend_comparison: Optional[Dict[str, Any]] = None
        if context.get("compare_backends"):
            try:
                fol_backend_comparison = await bridge.compare_fol_backends(
                    belief_set_str
                )
                logger.info(
                    "FOL backend comparison: agreement=%s, decided=%s",
                    fol_backend_comparison.get("agreement"),
                    fol_backend_comparison.get("decided"),
                )
                for _dis in fol_backend_comparison.get("disagreement", []):
                    logger.warning("FOL backend %s", _dis)
            except SolverInputDefect:
                raise
            except Exception as _cmp_err:
                logger.warning(f"FOL backend comparison skipped ({_cmp_err}).")
        # FP-6 #1197: pass the handler's tri-state through unchanged. The handler
        # (fol_handler.check_consistency, FP-3 #1192) returns None on reasoner OOM /
        # failure = "could not compute". `bool(None)` would fabricate that into a
        # definite `consistent: False` ("KB is inconsistent") — théâtre regrowing one
        # layer above the handler (R405). None ⇒ unverified (confidence 0.0), True ⇒
        # consistent (0.8), False ⇒ a real inconsistency verdict (0.4). (#1019 fail-loud)
        return {
            "formulas": formulas,
            "fol_signature": fol_signature,
            "fol_metadata": meta,
            "consistent": is_consistent,
            "inferences": inferences,
            # #3545 — counts + one closed word: which gate the query reached.
            "conclusion_query": conclusion_census,
            "confidence": (
                0.8
                if is_consistent is True
                else (0.0 if is_consistent is None else 0.4)
            ),
            "message": msg,
            # Track B #1278: real formulas reached the prover. "decided" only
            # when the prover returned a definite True/False; None stays
            # "unverified" (degraded), never fabricated (#1019).
            "fol_status": (
                "decided" if is_consistent in (True, False) else "unverified"
            ),
            "logic_type": "first_order",
            "argument_count": len(args),
            "fol_metrics": fol_metrics,
            # #3107 — each formula keeps the unit(s) it came from.
            "formula_sources": [list(_u) for _u in formula_units],
            # #3107 — an inconsistent theory states WHY, from its own
            # formulas and their source units: the acts then write the cause
            # instead of inferring "quantifier scope" from the verdict.
            **_cause_for(formulas, formula_units, is_consistent),
            **(
                {"fol_backend_comparison": fol_backend_comparison}
                if fol_backend_comparison is not None
                else {}
            ),
            **({"strategic_objective_ids": _strat_ids_fol} if _strat_ids_fol else {}),
        }
    except SolverInputDefect:
        # #2489: with PROVER9 configured, a refused input is the builder's
        # defect. Read as a Tweety parse failure, it sent every formula to
        # isolation, where each one was dropped as "rejected by Tweety".
        raise
    except Exception as tweety_err:
        logger.warning(
            f"FOL Tweety parse failed ({tweety_err}). "
            f"Attempting per-formula isolation with {len(formulas)} formulas."
        )
        # #1630: this branch reaches isolation on a genuine RAISE (Track HH
        # import/construction failure, or a true Tweety exception). The same
        # _attempt_isolation helper is ALSO reached on the None-verdict path
        # above — both modes coexist, the except is NOT removed (DoD item 2).
        # The helper triages on the RETURNED verdict (None ⇒ rejected), not on
        # absence-of-exception, so the net is non-empty under the #1192
        # None-return mode (DoD item 1). If no formula survives, fall through to
        # the honest all-failed return below.
        _iso = await _attempt_isolation(f"exception: {tweety_err}")
        if _iso is not None:
            return _iso

        # All formulas failed — no heuristic fallback (#1019)
        # Tweety is the solver; if it cannot parse the formulas, report
        # honest failure rather than fabricating a consistency result.
        fol_signature = []
        fol_metrics["post_tweety"] = 0
        fol_metrics["isolation_survivors"] = 0
        try:
            meta = FOLLogicAgent.extract_fol_metadata(formulas)
            fol_signature = meta.get("signature_lines", [])
        except Exception:
            pass
        logger.warning(
            "FOL reasoning: all formulas failed Tweety parsing (%s). "
            "Reporting unverified status (no heuristic fallback).",
            tweety_err,
        )
        return {
            "formulas": formulas,
            "fol_signature": fol_signature,
            "consistent": None,
            "inferences": inferences,
            # #3545 — the query ran before the parse failure; its census
            # stays attached, so a minted query is not lost with the verdict.
            "conclusion_query": conclusion_census,
            "confidence": 0.0,
            "message": (
                "unavailable:parse-fail — NL→FOL produced formulas but none "
                "parsed into a verifiable belief set; no consistency verdict "
                "(#1278/#1019)."
            ),
            "logic_type": "first_order",
            "argument_count": len(args),
            "solver": "none",
            "fol_status": "unavailable:parse-fail",
            "diagnostic": str(tweety_err),
            "fol_metrics": fol_metrics,
            **({"strategic_objective_ids": _strat_ids_fol} if _strat_ids_fol else {}),
        }


async def _invoke_nl_to_logic(
    input_text: str, context: Dict[str, Any]
) -> Dict[str, Any]:
    """Translate extracted NL arguments to formal logic with validation (#173).

    Uses LLM to generate propositional/FOL formulas, validates via Tweety
    (or Python fallback), and retries on failure with error feedback.
    Bridges the gap between informal LLM analysis and formal reasoning.
    """
    from argumentation_analysis.services.nl_to_logic import NLToLogicTranslator

    # #2850 lot 5 — the stateless population basis (filled by the helper).
    _ntl_basis: Dict[str, Any] = {}
    args = _extract_arguments_from_context(input_text, context, basis=_ntl_basis)
    logic_type = context.get("logic_type", "propositional")

    # #2850 slice A — the translation budget (6, unchanged) selects
    # stratified units from the merged population instead of the first 6:
    # formulas now span the text. Stateless fallback: the args chain minted
    # as units (stable head, stated).
    _ntl_state = context.get("_state_object")
    _ntl_merged = merged_population_units(_ntl_state)
    _ntl_units = _ntl_merged or [
        SelectableUnit(unit_id=f"arg_{i+1}", text=str(a)) for i, a in enumerate(args)
    ]
    # #4081 — same entry point: with the budget-priority arm the central
    # claims are seated first, at the same budget of 6.
    _ntl_selection = budgeted_selection(_ntl_state, _ntl_units, 6)
    if _ntl_state is not None and hasattr(_ntl_state, "record_analysis_coverage"):
        _ntl_state.record_analysis_coverage(
            "nl_to_logic",
            _ntl_selection.k,
            _ntl_selection.n_total,
            _ntl_selection.bands_covered,
            _ntl_selection.bands_total,
            span=_ntl_selection.span,
            largest_uncovered_stretch=_ntl_selection.largest_uncovered_stretch,
            unit_ids=[u.unit_id for u in _ntl_selection.selected],
            extra_fields=budget_priority_record(
                _ntl_state, _ntl_selection.priority_taken
            ),
        )
    translator = NLToLogicTranslator(max_retries=3, logic_type=logic_type)
    # #3377 — the KB is built by a reader that knows the situation. The note is
    # produced by ONE function (the historian's wording lives with the persona),
    # and it is empty when the historian did not run: the prompt then stays the
    # one every earlier run sent.
    from argumentation_analysis.agents.core.context.historian import context_note

    _situation_note = context_note(_ntl_state) if _ntl_state is not None else ""
    batch_result = await translator.translate_batch(
        [u.text for u in _ntl_selection.selected],
        logic_type=logic_type,
        check_consistency=True,
        context_note=_situation_note,
    )

    translations = []
    for t in batch_result.translations:
        translations.append(
            {
                "original_text": t.original_text[:200],
                "formula": t.formula,
                "logic_type": t.logic_type,
                "is_valid": t.is_valid,
                "validation_message": t.validation_message,
                "attempts": t.attempts,
                "variables": t.variables,
                "confidence": t.confidence,
            }
        )

    valid_count = sum(1 for t in translations if t["is_valid"])
    payload: Dict[str, Any] = {
        "translations": translations,
        "total": len(translations),
        "valid_count": valid_count,
        "overall_consistency": batch_result.overall_consistency,
        "consistency_message": batch_result.consistency_message,
        "method": batch_result.method,
        "logic_type": logic_type,
    }
    # #2850 lot 5 — stateless arm: the payload names where the translated
    # population came from (the helper's caps are the only narrowing).
    if not _ntl_merged and _ntl_basis:
        payload["arguments_basis"] = dict(_ntl_basis)
    return payload


async def _invoke_modal_logic(
    input_text: str, context: Dict[str, Any]
) -> Dict[str, Any]:
    """Invoke modal logic consistency via the configured Tweety reasoner.

    Primary path: ``ModalHandler.is_modal_kb_consistent`` — the #1212
    query-based consistency probe (the KB is inconsistent iff it entails a
    ground contradiction), run with the **configured** modal solver. The
    default ``settings.modal_solver`` is ``TWEETY`` → ``SimpleMlReasoner``
    (pure Java, decides without any external binary — #1205, firsthand-
    verified). SPASS remains opt-in via ``settings.modal_solver = SPASS``
    (honored by ``ModalHandler._get_active_reasoner``), useful once a real
    SPASS CLI build is vendored.

    #1219 (anti-pendule): the previous implementation force-set
    ``settings.modal_solver = SPASS`` *unconditionally* on every call. With
    the SPASS binary absent (the current state), ``_get_active_reasoner``
    raised ``RuntimeError`` *before* ``is_modal_kb_consistent`` could run,
    so the #1212 ``SimpleMlReasoner`` fix — proven in unit tests
    (``test_fp11_modal_kb_roundtrip``) — was **never reached in the
    pipeline**: every spectacular ``modal`` phase fell through to the
    no-solver path (``valid=None``). That phase has since left the spectacular
    workflow (#4301 — the modal question had no conflict to decide on the
    panel texts); the workflows that still request this callable
    (``formal_extended``) run the configured solver. The force-set was the
    bug; subtracting it lets the configured ``TWEETY`` default decide.
    ``ModalSolverChoice``
    is no longer imported here (no per-call override → config is the single
    source of truth, mirroring ``ModalHandler``'s own design).

    ``valid`` is ``Optional[bool]``: a real ``True``/``False`` when the
    solver decided, ``None`` when it could not (parse error, undecidable
    signature) — honest, never fabricated (#1019). Falls back to
    ``TweetyBridge.execute_modal_query`` then to an honest ``unavailable``
    report (#961) — no heuristic that fabricates a verdict.
    """
    # #1224: build the modal KB from the nl_to_logic translations (as PL/FOL
    # do), NOT from the raw corpus. The spectacular DAG executor never populates
    # ``context["formulas"]`` (``_store_phase_result`` sets only
    # ``phase_*_output``/``_result`` and does not merge output keys), so the
    # prior ``context.get("formulas", [input_text])`` fallback fed ``MlParser``
    # the raw corpus paragraph → ``ParserException`` on URL fragments /
    # prose-as-sort-declarations → ``valid=None`` (degraded) on every corpus.
    # When nl_to_logic produced formulas, mirror PL: keep the valid ones,
    # sanitize them to clean propositional atoms (``PLFormulaSanitizer``,
    # #537), and declare ``type(<atom>)`` per FP-11 #1214 so the modal parser
    # (an extension of FOL) accepts the KB. The hand-written-KB / direct
    # ``formulas`` path (tests, pre-typed KBs) stays as-is — never re-declare
    # atoms an existing KB already declared (MlParser rejects duplicates).
    nl_out = context.get("phase_nl_to_logic_output") or {}
    nl_translations = nl_out.get("translations", []) if isinstance(nl_out, dict) else []
    # #2960: rename atoms apart BEFORE conjoining — the modal KB unions every
    # valid translation regardless of logic_type, so a PL atom colliding with
    # a modal atom matters here too. Same helper as the PL and FOL sites.
    nl_valid = [
        t
        for t in nl_translations
        if isinstance(t, dict) and t.get("is_valid") and t.get("formula")
    ]
    nl_formulas = [f for f in rename_atoms_apart(nl_valid) if f]

    if nl_formulas:
        # Real-pipeline path (#1224): the modal KB comes from nl_to_logic.
        # The propositional sanitiser does not run here: it turned the modal
        # operator into a piece of an atom (``[]heavy_rain`` became
        # ``__heavy_rain``, #4307), and a base without an operator is recorded
        # "not asked" below (#4301). Fail-loud: if the KB does not parse,
        # ``is_modal_kb_consistent`` returns ``(None, "parse error")``, never a
        # fabricated verdict (#1019). nl_to_logic formulas never carry
        # ``type(...)`` so there is no duplicate-declaration risk here.
        formulas = nl_formulas
        # FP-11 #1214: declare type(prop) for each atom the modal parser will
        # reference. #1227: MlParser identifiers must match ``[a-zA-Z][a-zA-Z0-9]*``
        # (no underscores, stricter than Tweety PL), and ``nl_to_logic`` emits
        # compound atoms such as ``heavy_rain``; #1260 made the renaming
        # meaning-preserving (``HeavyRain``). #2471: the inline closure that did
        # it here merged two illegal atoms with the same stem (``heavy_rain``,
        # ``heavy__rain``: a consistent KB decided inconsistent, measured). The
        # one legaliser of the modal paths builds the KB now.
        from argumentation_analysis.agents.core.logic.modal_kb_identifier_normalizer import (
            build_modal_kb,
        )

        _declarations, kb_formulas = build_modal_kb(nl_formulas)
        belief_set_str = "\n".join(_declarations + kb_formulas)
    else:
        # Direct-formulas / hand-written-KB path (tests, pre-typed KBs like
        # ``type(rain), [](rain => wet), rain``): use the formulas verbatim so
        # existing declarations/modal operators are not duplicated.
        _direct_formulas = context.get("formulas")
        if not _direct_formulas:
            # Track C #1279 (cohérent Track B #1278): no nl_to_logic modal
            # translation AND no direct formulas → the KB would be the raw
            # corpus paragraph (MlParser parse fail → silent degraded None on
            # every corpus, the pre-#1224 trap). Fail loud at this boundary
            # instead: mark the axis unavailable:no-translation, never feed
            # raw prose to the modal parser (#1019).
            logger.warning(
                "Modal reasoning: no nl_to_logic translation and no direct "
                "formulas — marking axis unavailable:no-translation (#1279/#1019)."
            )
            return {
                "formulas": [],
                "valid": None,
                "modalities": ["none_detected"],
                "logic_type": "modal",
                "solver": "unavailable",
                "message": (
                    "unavailable:no-translation — NL→modal produced no valid "
                    "formulas and no direct KB was supplied; the modal axis is "
                    "honestly absent, not degraded on raw corpus (#1279/#1019)."
                ),
                "modal_status": "unavailable:no-translation",
            }
        formulas = _direct_formulas
        if not isinstance(formulas, list):
            formulas = [str(formulas)]
        belief_set_str = "\n".join(str(f) for f in formulas)

    # Modality detection runs on the source formulas: modal operators ([]/<>)
    # live in the untranslated input, not in sanitized propositional atoms.
    modalities = []
    for f in formulas:
        f_str = str(f)
        if "[]" in f_str or "necessarily" in f_str.lower():
            modalities.append("necessity")
        if "<>" in f_str or "possibly" in f_str.lower():
            modalities.append("possibility")
    modalities = list(set(modalities)) or ["none_detected"]

    # #4301: a lens that is given a base with no modal operator has not been
    # asked a modal question. ``nl_to_logic`` translates propositionally in the
    # main workflow (nothing sets its ``logic_type``), so this phase re-checked
    # up to six propositional sentences a second time: on the recorded panel
    # states the lens answered 297 times and never once about a modal base,
    # and the report told the reader that the document carries no modal
    # operator. The question is recorded as NOT ASKED, with the reason — never
    # as a verdict, a consistency or an absence. The predicate is the one
    # every reader uses (``core.modal_axis``).
    if not has_modal_operator(formulas):
        logger.warning(
            "Modal reasoning: the base holds no modal operator ([] / <>) — no "
            "modal question was asked; recorded as not asked, never as a "
            "modal verdict (#4301)."
        )
        return {
            "formulas": formulas,
            "valid": None,
            "modalities": ["none_detected"],
            "logic_type": "modal",
            "solver": "not-asked",
            "message": (
                "not-asked:no-modal-operator — the base holds no modal "
                "operator ([] / <>), so no modal question was asked and no "
                "verdict was decided (#4301)."
            ),
            "modal_status": "not-asked:no-modal-operator",
        }

    # Track C #1279: prefer the vendored SPASS binary when detected — the solver
    # that DÉCIDE without OOM. SimpleMlReasoner (TWEETY default) OOMs on real
    # modal KBs (~12 propositionnel atoms, FP-16 #1231); SPASSMlReasoner decides
    # them (#1239/#1242, firsthand 4/4). Anti-pendule: *route* to the solver
    # that can decide rather than catch the OOM and report degraded. The flip is
    # conditional on (a) a detected vendored SPASS path, (b) the prefer flag,
    # (c) ``modal_solver == TWEETY``.
    #
    # Restored in ``finally`` so the global choice never leaks past this call
    # (#1219 lesson: no unconditional, leaked force-set).
    #
    # ⚠ #1339 — this comment used to add "an explicit ``modal_solver`` choice is
    # always respected". That is true for SPASS and FALSE for TWEETY, and the
    # condition just above shows why, AS IMPLEMENTED: the test is
    # ``_prev_modal_solver == TWEETY``, which compares the field's VALUE — and
    # an explicit TWEETY carries the same value as the default TWEETY. (The
    # provenance is available — ``model_fields_set`` tells an explicit pin from
    # the default, measured — this site simply does not consult it. Read this as
    # "not done", not as "cannot be done".) To pin TWEETY *against this site*
    # you must set BOTH ``modal_solver = TWEETY`` and
    # ``modal_prefer_spass_when_available = False``; pinning the solver alone
    # lets this site route to SPASS around the pin, and every ``"tweety" in msg``
    # traceability assert downstream reddens. The old sentence produced exactly
    # that defect in several test fixtures (#1831, #1834).
    #
    # ⚠ That recipe is NOT a whole-process guarantee — it protects against THIS
    # site only. ``_invoke_external_modal_solver`` (same file) ignores it, by the
    # #1845 decision: that lane is INCONDITIONAL on binary presence — requesting
    # the ``external_modal_solving`` capability is the consent to run an external
    # solver, so ``modal_prefer_spass_when_available`` governs routing, not that
    # lane. What it does not do is leak: it reads ``settings.modal_solver``,
    # borrows SPASS through ``object.__setattr__`` and gives it back in a
    # ``finally`` (``_loaned`` / ``_prev_modal_solver``), so ``model_fields_set``
    # stays intact and the override ends with the call. Availability comes from
    # ``jvm_setup.EXTERNAL_TOOL_PATHS`` (#982/#2971), never from
    # ``shutil.which`` alone. (This note was corrected against the code, #3835.)
    from argumentation_analysis.core.config import settings as _modal_settings
    from argumentation_analysis.core.config import ModalSolverChoice
    from argumentation_analysis.agents.core.logic.modal_handler import (
        ModalHandler as _ModalHandler,
        _get_spass_path,
    )

    _spass_path = _get_spass_path()
    _prev_modal_solver = _modal_settings.modal_solver
    _spass_routed = (
        _spass_path is not None
        and bool(_modal_settings.modal_prefer_spass_when_available)
        and _prev_modal_solver == ModalSolverChoice.TWEETY
    )
    _modal_failure_reasons: List[str] = []
    if _spass_routed:
        object.__setattr__(_modal_settings, "modal_solver", ModalSolverChoice.SPASS)
        logger.info(
            f"Track C #1279: routing modal to vendored SPASS ({_spass_path}) — "
            f"avoids SimpleMlReasoner OOM on real KBs."
        )

    try:
        # Primary: ModalHandler.is_modal_kb_consistent (#1212 query-based
        # consistency) via the CONFIGURED solver (TWEETY, or SPASS when routed
        # above). valid is Optional[bool] (None = undecidable, honest, #1019).
        try:
            from argumentation_analysis.core.config import settings
            from argumentation_analysis.agents.core.logic.tweety_initializer import (
                TweetyInitializer,
            )

            initializer = TweetyInitializer()  # type: ignore[no-untyped-call]
            # #1219: bare TweetyInitializer() does NOT initialize the modal parser/
            # reasoner — those are class attrs that start None and are set only by
            # ``initialize_modal_components`` (which ``TweetyBridge.__init__`` calls
            # via ``ensure_jvm_and_components_are_ready``). Without this call,
            # ``ModalHandler.__init__`` raises "Modal Parser not initialized" and the
            # #1212 ``SimpleMlReasoner`` fix is never reached. The original code
            # masked this construction bug behind the SPASS force-set cascade.
            initializer.initialize_modal_components()  # type: ignore[no-untyped-call]
            handler = _ModalHandler(initializer_instance=initializer)
            is_consistent, msg = await asyncio.to_thread(
                handler.is_modal_kb_consistent, belief_set_str
            )
            return {
                "formulas": formulas,
                "valid": is_consistent,
                "modalities": modalities,
                "logic_type": "modal",
                "solver": settings.modal_solver.value,
                "message": msg,
                # Track C #1279: a real verdict from the active solver (SPASS
                # when routed, else SimpleMlReasoner). "decided" only on a
                # definite True/False; None stays "unverified" (#1019).
                "modal_status": (
                    "decided" if is_consistent in (True, False) else "unverified"
                ),
                # #3121: this branch decides KB CONSISTENCY — the property is
                # named so no reader has to trust the ``valid`` key's name.
                "decided_property": "kb_consistency",
            }
        except Exception as e:
            _modal_failure_reasons.append(f"ModalHandler: {e}")
            logger.info(f"ModalHandler unavailable ({e}), falling back to TweetyBridge")

        # Fallback: TweetyBridge.execute_modal_query (genuine modal query via JVM)
        try:
            from argumentation_analysis.agents.core.logic.tweety_bridge import (
                TweetyBridge,
            )

            bridge = TweetyBridge()
            logic_type = context.get("modal_logic_type", "K")
            accepted, msg = await asyncio.to_thread(
                bridge.execute_modal_query,
                belief_set_str,
                belief_set_str,
                logic_type=logic_type,
            )
            return {
                "formulas": formulas,
                "valid": accepted,
                "modalities": modalities,
                "logic_type": "modal",
                "solver": "tweety",
                "message": msg,
                "modal_status": (
                    "decided" if accepted in (True, False) else "unverified"
                ),
                # #3121: this fallback decides KB ⊨ KB query ACCEPTANCE, not
                # consistency — named as such, never narrated as validity.
                "decided_property": "modal_query_acceptance",
            }
        except Exception as e:
            _modal_failure_reasons.append(f"TweetyBridge: {e}")
            logger.debug(f"Modal TweetyBridge unavailable ({e})")

        # No solver available — report honest failure (#1019, #961).
        # No heuristic fallback that could fabricate a verdict.
        _reason = "; ".join(_modal_failure_reasons) or "no solver could be loaded"
        logger.warning(
            "Modal analysis unavailable (%s). Reporting unverified status "
            "(no heuristic fallback, #1279/#1019).",
            _reason,
        )
        return {
            "formulas": formulas,
            "valid": None,
            "modalities": modalities,
            "logic_type": "modal",
            "solver": "unavailable",
            "message": f"Modal analysis unavailable: {_reason}.",
            # Track C #1279: surface the honest reason (OOM / no-solver) instead
            # of a silent None — the reader sees the axis tried and failed, not
            # "indisponible" with no cause.
            "modal_status": "unavailable:no-solver",
        }
    finally:
        # Restore the prior solver choice (no leaked global side-effect, #1219).
        if _spass_routed:
            object.__setattr__(_modal_settings, "modal_solver", _prev_modal_solver)


# #4059: the frame's node budget is the translator's inventory cap
# (``_MAX_INVENTORY``), imported above — one constant, so the frame can never
# offer more units than the translators read (or vice versa).
_AF_FRAME_COVERAGE_SITE = "af_family_frame"


def _af_frame_pairs(units: List[SelectableUnit], state: Any) -> List[Tuple[str, str]]:
    """#3536 — the AF frame's nodes, spanning the text's position bands.

    At or under the budget the frame keeps insertion order — byte-identical
    to the pre-#3536 frame (same ids, same order, same payload): a
    population the cap does not cut sees no reordering pass, and the
    selector returns TEXT order, which is not that contract (the #3536
    control plants insertion order away from text order to catch one).

    Over the budget the cut goes through ``select_for_budget``
    (``stratified_position``), so the held nodes cover the text's bands
    instead of its head; ``population_total`` (#3014, the payload) still
    names the size BEFORE the cap. The head-only cut was measured on the
    synthetic state: 120 units at even offsets over 60,000 characters held
    one third of three.

    Whatever the size, the state records which units the frame holds — k
    of N with the bands covered, under ONE site name for the family —
    through ``record_analysis_coverage``; every family member builds the
    same deterministic frame, so the last writer records the same
    selection. A state without the recorder (no unit population of its
    own, or a bare context) is skipped, never crashed.

    #3903 — over the budget, the cut goes through the formal lenses' one
    selection seam: armed, the units the speaker's own sophismes target
    take seats first (``selection.formal_lens_selection``); unarmed, the
    call below is the one this frame always made. At or under the budget
    the frame holds every unit, so every target is in it whatever the arm
    — the insertion-order branch does not change.
    """
    record: Optional[Dict[str, Any]] = None
    if len(units) <= _AF_FRAME_NODE_BUDGET:
        # #4064 — at or under the budget the frame is insertion order whatever
        # the arm; only the record differs: it names the claims' units, which
        # here are all in the frame by construction.
        if getattr(state, "formal_priority_armed", "") == FORMAL_PRIORITY_PILLARS:
            record = pillar_record_for_selection(
                formal_pillar_record(state, units), units
            )
        kept = list(units)
        bands_covered, bands_total, span, stretch = coverage_figure(
            kept, state_text_length(state)
        )
    else:
        result, record = pillar_seat_selection(state, units, _AF_FRAME_NODE_BUDGET)
        kept = list(result.selected)
        bands_covered = result.bands_covered
        bands_total = result.bands_total
        span = result.span
        stretch = result.largest_uncovered_stretch
    if state is not None and hasattr(state, "record_analysis_coverage"):
        state.record_analysis_coverage(
            _AF_FRAME_COVERAGE_SITE,
            len(kept),
            len(units),
            bands_covered,
            bands_total,
            span=span,
            largest_uncovered_stretch=stretch,
            unit_ids=[str(u.unit_id) for u in kept],
            extra_fields=record,
        )
    return [(str(u.unit_id), str(u.text)) for u in kept]


def _population_node_units(
    input_text: str, context: Dict[str, Any]
) -> Tuple[List[Tuple[str, str]], Optional[str], int]:
    """#3008 — the AF frame's nodes as ``(unit_id, label)`` pairs.

    #3014: renamed from ``_dung_node_units`` — five AF-family members
    (Dung, SETAF, weighted, social, EAF) now build their nodes here; it is
    the family builder, not Dung's private helper.

    The id is minted by the SAME builder that mints the population every
    other axis joins on (``merged_population_units``): the state's
    ``identified_arguments`` ids first, the extract output's positional
    ``arg_N`` enumeration second (the #1629 arithmetic — never a text join).
    The label — the argument's text — travels beside the id, never AS the
    identity: the frame's members, its extensions and every
    ``rejected_by_arg`` key are ``arg_N``, which is the reader contract
    ``native_dung`` documents. Before #3008 the ids were discarded at the
    source (``_extract_arguments_from_context`` returns texts) and the graph
    was built over free text: 0/7 exact joins to the units on the measured
    real state, rejections that quote prose where the id should be.

    Returns ``(pairs, no_id_reason, population_total)``. ``no_id_reason`` is
    set only when no population minted any id and the historical text
    extractor's fallback built the nodes: the nodes then carry real content
    but NO unit identity, and the record says so explicitly (never a guessed
    id). ``population_total`` (#3014 body item 2) is the size of the
    population the frame was built from, BEFORE the 40-node budget cap — the
    payload carries it beside the (capped) frame so a reader can say
    "40 of 94" instead of letting the cap bite silently.
    """
    state = context.get("_state_object")
    units = merged_population_units(state)
    if not units:
        extract_out = context.get("phase_extract_output")
        fallback = (
            extract_out.get("arguments") if isinstance(extract_out, dict) else None
        )
        units = merged_population_units(None, fallback_args=fallback)
    if units:
        # Budget parity with the previous extraction (its lists were capped
        # at 40 too). #3536: over the budget the cut spans the text's
        # position bands instead of its insertion-order head, and the state
        # records k of N under the family's site name.
        return _af_frame_pairs(units, state), None, len(units)
    # Last resort: delegate to the HISTORICAL text extractor's own tail
    # (claims, then real sentences, then the whole input) — one fallback
    # implementation, and its #2850 census windows stay where they are
    # registered. #3008 mints ids; it does not fork the tail fallback. The
    # nodes then carry real content but NO unit identity, and the record
    # says so explicitly (never a guessed id).
    # #2850 lot 5 — the tail also names the population basis the helper
    # applied (counts only), so the frame's echo says k de N, not just "no id".
    _tail_basis: Dict[str, Any] = {}
    texts = _extract_arguments_from_context(input_text, context, basis=_tail_basis)
    _tail_note = (
        "no identified_arguments population — fallback nodes carry no unit id (#3008)"
    )
    if _tail_basis:
        _tail_note += (
            f"; population {_tail_basis.get('path')} : "
            f"{_tail_basis.get('selected')} de {_tail_basis.get('available')}"
        )
    return (
        [(text, text) for text in texts],
        _tail_note,
        len(texts),
    )


def _af_family_frame(
    input_text: str, context: Dict[str, Any]
) -> Tuple[List[str], List[str], Dict[str, str], Dict[str, Any]]:
    """#3014 — the AF family's frame: unit ids as nodes, texts as labels.

    Shaping over :func:`_population_node_units`, shared by every family
    member that reasons over the corpus (one builder, never a copy — the
    copy was what reddened #3009's first CI). Returns, in order:

    - ``node_ids`` — the frame's nodes (``arg_N`` unit ids);
    - ``labels`` — the argument texts, for every text-consuming seam
      (translators, derivation) that must keep reading prose;
    - ``node_by_label`` — the exact label→id map for translating whatever
      those seams return back into node ids;
    - ``identity_payload`` — the ``argument_labels`` (+ absence reason)
      dict every return site carries, so the writer curates labels the way
      #3009's Dung entry does. #3014 body item 2: it also carries
      ``population_total``, the population size before the frame's 40-node
      budget cap — the frame can silently hold 40 of 94 units, the payload
      never may.
    """
    pairs, no_id_reason, population_total = _population_node_units(input_text, context)
    if no_id_reason is not None:
        # The family's historical caller seam: before #3014 every member read
        # ``context["arguments"]`` FIRST (naked texts). When neither the state
        # population nor the extract output minted ids, honor that seam before
        # the sentence tail — the caller's list feeds the same builder, which
        # mints positional ``arg_N`` ids over it (labels = the texts).
        caller_args = context.get("arguments")
        if isinstance(caller_args, list) and caller_args:
            units = merged_population_units(None, fallback_args=caller_args)
            if units:
                pairs = [
                    (str(u.unit_id), str(u.text)) for u in units[:_AF_FRAME_NODE_BUDGET]
                ]
                no_id_reason = None
                population_total = len(units)
    node_by_label: Dict[str, str] = {}
    for unit_id, label in pairs:
        # R1084 review item 1: the join key is the STRIPPED label. Every
        # ``translate_to_*`` inventory strips its texts
        # (``_build_inventory``), so an unstripped key here silently dropped
        # every edge touching a unit whose text carries boundary whitespace.
        node_by_label.setdefault(label.strip(), unit_id)
    payload: Dict[str, Any] = {
        "argument_labels": (
            {unit_id: label for unit_id, label in pairs} if no_id_reason is None else {}
        ),
        "population_total": population_total,
    }
    if no_id_reason is not None:
        payload["argument_ids_absent_reason"] = no_id_reason
    return (
        [unit_id for unit_id, _ in pairs],
        [label for _, label in pairs],
        node_by_label,
        payload,
    )


def _node_id_for(node_by_label: Dict[str, str], name: Any) -> Optional[str]:
    """THE single label→id join of the AF family (#3014, R1084 review item 1).

    Normalization lives here and nowhere else: the frame keys
    ``node_by_label`` by the stripped label, and this lookup strips the
    incoming name — both sides go through the same rule, so a unit whose
    text carries boundary whitespace keeps its edges. An endpoint that
    already IS a node id (``arg_N``) passes through unchanged: a context
    key an earlier run persisted as ids must survive a second translation
    (idempotent round trip, review item 2). A name that is neither a label
    nor a node id resolves to nothing — never a prefix/substring guess.
    """
    key = str(name).strip()
    node = node_by_label.get(key)
    if node is not None:
        return node
    return key if key in set(node_by_label.values()) else None


def _edges_labels_to_ids(
    node_by_label: Dict[str, str], edges: Any
) -> Tuple[List[List[str]], int]:
    """Exact label→id edge translation (#3009/#3014).

    Both sides come from the same in-memory pairs list, by construction —
    an edge whose endpoint is not a member NEVER joins by prefix or
    substring, it is dropped, through :func:`_node_id_for` (the single
    join, stripped on both sides since the R1084 review). The #1698
    retention accounting downstream counts what is submitted to the
    handler; the translation happens before it, as in #3009's Dung site —
    and the caller-supplied endpoints that resolved to nothing are
    COUNTED, never silent (#3014 follow-up, review item 3): the return is
    ``(resolved_pairs, dropped_endpoint_count)``.
    """
    out: List[List[str]] = []
    dropped = 0
    if not isinstance(edges, list):
        return out, dropped
    for edge in edges:
        if isinstance(edge, (list, tuple)) and len(edge) >= 2:
            src = _node_id_for(node_by_label, edge[0])
            tgt = _node_id_for(node_by_label, edge[1])
            if src is not None and tgt is not None:
                out.append([src, tgt])
            else:
                dropped += (src is None) + (tgt is None)
    return out, dropped


def _dialogue_endpoint(node_by_label: Dict[str, str], name: Any) -> str:
    """Resolve-or-keep join for ONE dialogue endpoint (#3014).

    A dialogue runs over TWO populations: the proponent's units (id-joinable
    through :func:`_node_id_for`, the family's single resolver) and the
    opponent's counters (free text — no unit exists to join). An endpoint that
    names a unit becomes its id (label→id, or an id already carried); every
    other endpoint is kept verbatim — a counter IS a dialogue member, so the
    family's drop-unresolvable rule would delete every counter→unit edge, and
    with it the dialogue itself.
    """
    node_id = _node_id_for(node_by_label, name)
    return node_id if node_id is not None else str(name)


def _dialogue_edges(node_by_label: Dict[str, str], edges: Any) -> List[List[str]]:
    """Translate a dialogue edge list's endpoints, member by member (#3014).

    Same resolve-or-keep contract as :func:`_dialogue_endpoint` on both
    endpoints (the family's ``_edges_labels_to_ids`` drops an edge whose
    endpoint joins no unit; a dialogue edge may legitimately name a counter,
    so it resolves-or-keeps instead). A malformed edge (not a pair) is
    skipped, never guessed into one. The handler's own membership filter (it
    keeps an edge only when both endpoints name dialogue members) then decides
    what enters the theory, exactly as it did before the keying change.
    """
    out: List[List[str]] = []
    if not isinstance(edges, list):
        return out
    for edge in edges:
        if isinstance(edge, (list, tuple)) and len(edge) >= 2:
            out.append(
                [
                    _dialogue_endpoint(node_by_label, edge[0]),
                    _dialogue_endpoint(node_by_label, edge[1]),
                ]
            )
    return out


async def _invoke_dung_extensions(
    input_text: str, context: Dict[str, Any]
) -> Dict[str, Any]:
    """Invoke Dung framework extension computation via AFHandler (JVM required).

    Builds attack graph from extracted arguments and detected fallacies,
    then computes all available Dung semantics via Tweety: grounded, preferred,
    stable, complete, admissible, conflict_free, semi_stable, stage, ideal,
    naive. (cf2 is NOT shipped in the vendored Tweety build — #1215.)
    Falls back to pure-Python computation when JVM is unavailable.

    #3008 — the frame's nodes are the units' ``arg_N`` ids (see
    :func:`_population_node_units`), with the argument texts travelling as
    ``argument_labels``; every extension and rejection the payload carries is
    keyed by the unit id, which is the reader contract ``native_dung``
    documents.

    #908: If ``context["dung_provider_hint"]`` is set to
    ``"abs_arg_dung_student"``, delegates to the student Dung provider
    instead of the native AFHandler.

    I5 #1430: If ``context["dung_mode"]`` is set to ``"compare"``, runs EVERY
    available backend on the same AF and surfaces per-semantics agreement /
    disagreement (never auto-reconciled, anti-pendule #1019). Backends that
    cannot run are reported ``unavailable`` (fail-loud), never omitted. See
    :func:`_compare_dung_backends`.
    """
    # 1. Extract arguments from upstream phases — the family frame's nodes
    #    (#3008): the frame's nodes are the unit IDS minted by the same
    #    builder as ``identified_arguments``; the texts travel as labels. The
    #    old extraction returned bare texts and the whole chain keyed on
    #    prose the readers could never join back to a unit.
    #    #3014 (R1084 review item 1): Dung goes through ``_af_family_frame``
    #    — ONE label→id join for the whole AF family. This site's private
    #    ``node_by_label`` builder was the second of the two, and it keyed
    #    the unstripped text like the helper's, so an edge touching a unit
    #    with boundary whitespace dropped silently (#3009 exposure). The
    #    frame also honors the family's caller seam (``context["arguments"]``
    #    → positional ids) exactly like every other member.
    arguments, labels, node_by_label, identity_payload = _af_family_frame(
        input_text, context
    )

    def _identity_payload() -> Dict[str, Any]:
        """#3008 — the node identity fields every return site carries."""
        return dict(identity_payload)

    # 2. Build attack relations from the text, cited by id (#1698). Every edge
    #    has both endpoints in ``arguments``; the previous producer minted
    #    sources that were never nodes, so the frame was inert on 3/3 corpora.
    #    ``context["attacks"]`` is deliberately NOT consulted here — this site
    #    has never read it, and making it do so is a separate decision.
    #    #3008: the translator reads TEXTS (its inventory is LLM-facing and
    #    its validator returns canonical text pairs), then the edges map back
    #    to node ids EXACTLY — both sides come from the same in-memory list,
    #    by construction, never a prefix/substring heuristic. A duplicate
    #    label joins the first node that carries it (deterministic; before
    #    #3008 duplicates collapsed into ONE node named by the text).
    text_edges = await _derive_dung_attacks(
        input_text,
        labels,
        context,
        capability="dung_extensions",
    )
    attacks, dropped = _edges_labels_to_ids(node_by_label, text_edges)
    # #3014 follow-up: a translator edge endpoint that resolves to nothing is
    # counted, never dropped silently (this site reads no caller attacks, so
    # the count can only come from the translator's own output).
    identity_payload["dropped_unresolved"] = dropped
    # #4059: carry the translator's prompt/relation counts on every Dung
    # return site (counts only, never document text).
    _dung_cached = context.get(_DUNG_ATTACKS_DERIVED_KEY)
    if (
        isinstance(_dung_cached, tuple)
        and len(_dung_cached) >= 5
        and isinstance(_dung_cached[4], dict)
    ):
        identity_payload["dung_counts"] = _dung_cached[4]

    # I5 #1430: compare mode — run every available backend on the same AF and
    # surface agreement / disagreement (never auto-reconciled). Short-circuits
    # the single-backend selection below; a backend that cannot run is reported
    # ``unavailable`` (fail-loud) inside the comparison payload.
    dung_mode = context.get("dung_mode")
    if dung_mode == "compare":
        comparison = await _compare_dung_backends(arguments, attacks)
        logger.info(
            "Dung extensions computed in compare mode (%d backend(s)) — "
            "overall_agreement=%s",
            comparison["statistics"]["backends_count"],
            comparison["comparison"]["overall_agreement"],
        )
        return {
            "semantics": "multi_compare",
            "comparison": comparison["comparison"],
            "backends": comparison["backends"],
            "arguments": arguments,
            "attacks": attacks,
            "statistics": comparison["statistics"],
            "note": (
                "I5 #1430: multi-backend comparison. Disagreements are surfaced "
                "per-semantics and NEVER auto-reconciled (anti-pendule #1019); "
                "unavailable backends are reported, never omitted."
            ),
            **_identity_payload(),
        }

    # #908: Provider selection — delegate to student provider if hinted
    provider_hint = context.get("dung_provider_hint")
    if provider_hint == "abs_arg_dung_student":
        try:
            from argumentation_analysis.adapters.dung_student_provider import (
                DungStudentProvider,
            )

            student_provider = DungStudentProvider()  # type: ignore[no-untyped-call]
            # attacks is List[List[str]] from _derive_dung_attacks (#1698 —
            # this site stopped reading _generate_attacks_from_args there);
            # compute_extensions expects List[Tuple[str, str]] — convert
            _typed_attacks = [(a[0], a[1]) for a in attacks if len(a) >= 2]
            result = await student_provider.compute_extensions(
                arguments, _typed_attacks
            )
            if result.get("status") == "unavailable":
                logger.warning(
                    "DungStudentProvider unavailable, falling back to native AFHandler"
                )
            else:
                # Add trace entry for student provider
                _state = context.get("_state_object")
                if _state is not None and result.get("arguments"):
                    _n_args = len(result.get("arguments", []))
                    _stats = result.get("statistics", {})
                    _n_sem = (
                        _stats.get("semantics_computed", 0)
                        if isinstance(_stats, dict)
                        else 0
                    )
                    _state.add_trace_entry(
                        phase="dung",
                        agent="DungStudentProvider",
                        reacts_to=["extract", "counter"],
                        summary=f"Cadre Dung (student provider): {_n_args} arguments. {_n_sem} sémantiques calculées.",
                    )
                logger.info(
                    "Dung extensions computed via abs_arg_dung_student provider"
                )
                # #3008: the provider's payload carries the node identity it
                # was handed (ids) — the labels travel with it.
                result.update(_identity_payload())
                return result
        except Exception as e:
            logger.warning(f"DungStudentProvider failed ({e}), falling back to native")

    # 3. Compute extensions via Tweety (or Python fallback)
    try:
        from argumentation_analysis.agents.core.logic.af_handler import (
            AFHandler,
            SEMANTICS_REASONERS,
        )
        from argumentation_analysis.agents.core.logic.tweety_initializer import (
            ready_initializer,
        )

        initializer = ready_initializer()
        handler = AFHandler(initializer)

        # Compute all 11 semantics in one pass (framework built once).
        # Timeout protection (#992): preferred/stable on large graphs can hang
        # indefinitely — fall back to grounded-only Python on timeout.
        all_semantics = list(SEMANTICS_REASONERS.keys())
        try:
            if _DUNG_TIMEOUT_S > 0:
                result = await asyncio.wait_for(
                    asyncio.to_thread(
                        handler.analyze_multi_semantics,
                        arguments,
                        attacks,
                        all_semantics,
                    ),
                    timeout=_DUNG_TIMEOUT_S,
                )
            else:
                result = await asyncio.to_thread(
                    handler.analyze_multi_semantics, arguments, attacks, all_semantics
                )
        except asyncio.TimeoutError:
            logger.warning(
                f"Dung Tweety computation timed out after {_DUNG_TIMEOUT_S}s "
                f"({len(arguments)} args, {len(attacks)} attacks) — "
                f"degraded: no extensions computed (#1019, FP-22 #1249)"
            )
            return {
                "degraded": True,
                "semantics": "unavailable",
                "extensions": {},
                "arguments": arguments,
                "attacks": attacks,
                "note": (
                    f"Tweety Dung computation timed out after {_DUNG_TIMEOUT_S}s. "
                    "Dung extensions require a JVM reasoner — honest-absent (#1019)."
                ),
                "statistics": {
                    "arguments_count": len(arguments),
                    "attacks_count": len(attacks),
                },
                **_identity_payload(),
            }

        raw_extensions = result.get("extensions", {})

        # Enrich: for each semantics, add sizes and argument membership
        enriched_extensions = {}
        for sem, ext_data in raw_extensions.items():
            if isinstance(ext_data, dict) and "error" in ext_data:
                enriched_extensions[sem] = ext_data
                continue
            extensions_list = ext_data if isinstance(ext_data, list) else []
            enriched_extensions[sem] = {
                "extensions": extensions_list,
                "count": len(extensions_list),
                "sizes": [len(ext) for ext in extensions_list],
                "all_members": sorted({arg for ext in extensions_list for arg in ext}),
            }

        # Use preferred as primary, fallback to grounded
        primary = enriched_extensions.get(
            "preferred", enriched_extensions.get("grounded", {})
        )

        _dung_result = {
            "semantics": "multi",
            "extensions": primary,
            "all_extensions": enriched_extensions,
            "arguments": arguments,
            # ``attacks`` is set by _annotate_attack_retention below (#1698):
            # the edges actually in the frame, not the submitted input.
            "statistics": {
                "arguments_count": len(arguments),
                "semantics_computed": len(
                    [v for v in enriched_extensions.values() if "count" in v]
                ),
            },
            **_identity_payload(),
        }
        # Trace entry for Dung extensions specialist
        _state = context.get("_state_object")
        # #1698: make the attack echo honest (retained edges + submitted/
        # retained/dropped accounting) before the result trace reads it.
        _annotate_attack_retention(
            _dung_result,
            arguments,
            attacks,
            framework_name="verification",
            state=_state,
        )
        _dung_args = _dung_result.get("arguments")
        if _state is not None and _dung_args:
            _n_args = len(_dung_args)
            _stats = _dung_result.get("statistics")
            _n_retained = (
                _stats.get("attacks_count", 0) if isinstance(_stats, dict) else 0
            )
            _n_submitted = (
                _stats.get("attacks_submitted", _n_retained)
                if isinstance(_stats, dict)
                else _n_retained
            )
            _ext_block = _dung_result.get("extensions")
            _grounded = (
                _ext_block.get("extensions", []) if isinstance(_ext_block, dict) else []
            )
            _g_size = len(_grounded[0]) if _grounded else 0
            _state.add_trace_entry(
                phase="dung",
                agent="DungAnalyzer",
                reacts_to=["extract", "counter"],
                summary=(
                    f"Cadre Dung: {_n_args} arguments, {_n_retained}/"
                    f"{_n_submitted} arêtes retenues — extension fondée: "
                    f"{_g_size} arguments acceptés. 11 sémantiques calculées."
                ),
            )
        return _dung_result
    except Exception as e:
        logger.info(
            f"Dung AFHandler unavailable ({e}) — "
            f"degraded: no extensions computed (#1019, FP-22 #1249)"
        )
        return {
            "degraded": True,
            "semantics": "unavailable",
            "extensions": {},
            "arguments": arguments,
            "attacks": attacks,
            "note": (
                f"JVM/Tweety unavailable: {e}. "
                "Dung extensions require a JVM reasoner — honest-absent (#1019)."
            ),
            "statistics": {
                "arguments_count": len(arguments),
                "attacks_count": len(attacks),
            },
            **_identity_payload(),
        }


def _python_dung_fallback(
    arguments: List[str], attacks: List[List[str]]
) -> Dict[str, Any]:
    """Fail-loud stub — Dung extensions require JVM/Tweety (#1019, FP-22 #1249).

    Previous pure-Python combinatorial enumeration produced non-empty extension
    sets without a genuine Tweety reasoner call — anti-theatre violation (#1019).
    Call sites in _invoke_dung_extensions now return honest-absent degraded dicts
    instead of invoking this function. This stub raises to prevent any accidental
    call from entering fabricated results into state.
    """
    raise RuntimeError(
        "Dung extension computation unavailable: JVM/Tweety required. "
        "Install JVM and ensure Tweety JARs are on the classpath."
    )


# --- I5 #1430: multi-backend Dung comparison (pattern compare_fol_backends) ---
#
# The Dung axis already selects a backend by hint (student vs Tweety) but the
# outputs are never COMPARED. ``_compare_dung_backends`` runs every available
# backend on the SAME abstract framework and surfaces agreement / disagreement
# PER SEMANTICS. Disagreement is NEVER auto-reconciled — it is the result
# (anti-pendule #1019, mirroring the FOL multi-prover frame #1243). A backend
# that cannot run (no JVM / library missing) is reported ``unavailable``
# (fail-loud), never silently omitted (DoD #1019).

# Semantics common to both the student library (4) and the native engine
# (subset of 11) — the only ones a cross-backend verdict is meaningful for.
_COMPARE_DUNG_SEMANTICS: Tuple[str, ...] = (
    "grounded",
    "preferred",
    "stable",
    "complete",
)

# #2930 — the ceiling that stops the measured blow-up. On an AF whose
# preferred-extension count provably explodes, BOTH engines cost minutes and
# nothing stopped them: the measurement (po-2025, 2026-10-04) puts the knee
# between 512 and 1024 preferred extensions on the disjoint-mutual-pair family
# (512 -> 2.7 s, 1024 -> 46.7 s student / 78.2 s tweety at N=20). The ceiling
# therefore sits AT the measured blow-up, and the 2.7 s case is deliberately
# left to run. Raise it (pass the parameter) to run a bigger framework anyway —
# the refusal names itself either way.
_DUNG_PROVABLE_EXTENSION_CEILING = 1024

# A backend fn: (arguments, attacks) -> {"extensions": {sem: [[arg,...],...]},
# "available": bool, "note": str}. Fakes injected for unit tests (no JVM).
_DungBackendFn = Callable[[List[str], List[List[str]]], Awaitable[Dict[str, Any]]]


class DungAttacksNotMaterializedError(ValueError):
    """``attacks`` reached the Dung comparator as ``None`` (#2921).

    ``None`` means the attack relations were never materialized upstream —
    it is NOT "no attacks": ``[]`` is a materially different (and valid)
    framework where every argument is accepted. Silent coercion of ``None``
    to ``[]`` would present that degenerate AF as a genuine comparison, so
    the comparator refuses before any backend runs, naming where the list
    must be derived (``_derive_dung_attacks``).
    """


def _normalize_extensions(raw: Any, semantics: Tuple[str, ...]) -> List[List[str]]:
    """Coerce a backend's per-semantics extension payload to a flat list.

    Tolerates the two producer shapes (``analyze_multi_semantics`` returns
    ``{sem: [[args]] | {"error": ...}}``; ``compute_extensions`` returns
    ``{"extensions": {sem: [...]}}``). Drops error / non-list entries so a
    failed semantics is treated as "no extension decided" (honest-absent), not
    a fabricated empty agreement.
    """
    if isinstance(raw, dict):
        # compute_extensions nests under "extensions".
        candidate = raw.get("extensions", raw)
    else:
        candidate = raw
    if not isinstance(candidate, dict):
        return []
    flat: List[List[str]] = []
    for sem in semantics:
        val = candidate.get(sem)
        if isinstance(val, list):
            flat.extend(v for v in val if isinstance(v, list))
    return flat


def _extensions_key(extensions: List[List[str]]) -> frozenset[frozenset[str]]:
    """Order-independent canonical key for a set of extensions.

    A Dung extension SET is compared as a set of sets, so ``[[a,b],[c]]`` and
    ``[[c],[b,a]]`` are equal (genuine agreement), independent of listing order.
    """
    return frozenset(frozenset(ext) for ext in extensions)


async def _default_tweety_dung_backend(
    arguments: List[str], attacks: List[List[str]]
) -> Dict[str, Any]:
    """Native AFHandler (Tweety) as a comparison backend (lazy import)."""
    start = time.perf_counter()
    try:
        from argumentation_analysis.agents.core.logic.af_handler import (
            AFHandler,
            SEMANTICS_REASONERS,
        )
        from argumentation_analysis.agents.core.logic.tweety_initializer import (
            ready_initializer,
        )

        initializer = ready_initializer()
        handler = AFHandler(initializer)
        sem_list = [s for s in _COMPARE_DUNG_SEMANTICS if s in SEMANTICS_REASONERS]
        result = await asyncio.to_thread(
            handler.analyze_multi_semantics, arguments, attacks, sem_list
        )
        elapsed = (time.perf_counter() - start) * 1000.0
        return {
            "extensions": result.get("extensions", {}),
            "available": True,
            "note": "tweety AFHandler",
            "elapsed_ms": round(elapsed, 1),
        }
    except Exception as e:
        elapsed = (time.perf_counter() - start) * 1000.0
        return {
            "extensions": {},
            "available": False,
            "note": f"unavailable: {e}",
            "elapsed_ms": round(elapsed, 1),
        }


async def _default_student_dung_backend(
    arguments: List[str], attacks: List[List[str]]
) -> Dict[str, Any]:
    """abs_arg_dung student provider as a comparison backend (lazy import).

    The student library is a SANCTUARY (never modified, #893); this only wraps
    its public ``compute_extensions`` adapter from the outside.
    """
    start = time.perf_counter()
    try:
        from argumentation_analysis.adapters.dung_student_provider import (
            DungStudentProvider,
        )

        provider = DungStudentProvider()  # type: ignore[no-untyped-call]
        _typed_attacks = [(a[0], a[1]) for a in attacks if len(a) >= 2]
        result = await provider.compute_extensions(arguments, _typed_attacks)
        elapsed = (time.perf_counter() - start) * 1000.0
        if result.get("status") == "unavailable":
            return {
                "extensions": {},
                "available": False,
                "note": f"unavailable: {result.get('error', 'student provider')}",
                "elapsed_ms": round(elapsed, 1),
            }
        # Normalize the student payload to the {sem: [[args]]} contract the
        # comparison expects. ``compute_extensions`` returns per-semantics
        # extensions nested under ``all_extensions`` (each value a
        # ``{extensions:[[args]], count, sizes, all_members}`` wrapper); the
        # top-level ``extensions`` is only the DEFAULT set, also wrapped. Reading
        # the wrapper raw makes _normalize_extensions extract [] → a SPURIOUS
        # disagreement even when both backends compute the same set (PR3
        # firsthand probe, anti-théâtre #1019).
        normalized: Dict[str, List[List[str]]] = {}
        all_ext = result.get("all_extensions")
        if isinstance(all_ext, dict):
            for _sem, _payload in all_ext.items():
                if isinstance(_payload, dict):
                    _exts = _payload.get("extensions", [])
                elif isinstance(_payload, list):
                    _exts = _payload
                else:
                    _exts = []
                if isinstance(_exts, list):
                    normalized[_sem] = [e for e in _exts if isinstance(e, list)]
        return {
            "extensions": normalized,
            "available": True,
            "note": "abs_arg_dung_student",
            "elapsed_ms": round(elapsed, 1),
        }
    except Exception as e:
        elapsed = (time.perf_counter() - start) * 1000.0
        return {
            "extensions": {},
            "available": False,
            "note": f"unavailable: {e}",
            "elapsed_ms": round(elapsed, 1),
        }


def _provable_preferred_extension_floor(
    arguments: List[str], attacks: List[List[str]]
) -> int:
    """Lower bound on the preferred-extension count, proved from the AF's shape.

    The preferred extensions of an AF are the cartesian product of its weakly
    connected components' preferred extensions, and a component that is exactly
    one mutual pair ``a <-> b`` has exactly two of them (``{a}``, ``{b}``) —
    unless one of the two attacks itself: a self-attacking argument enters no
    conflict-free set, so the pair then has a single preferred extension and
    proves nothing (the engines keep self-attacks; the floor must too, #2935
    R1065). So ``p`` disjoint mutual-pair components free of self-attacks PROVE
    at least ``2**p`` preferred extensions — the family that measured minutes
    (#2921, #2930). Shapes the argument does not prove leave the floor at 1 (a
    complete graph is a single component with a single preferred extension), so
    the ceiling refuses only what it can prove, never a cheap framework.
    """
    index = {arg: i for i, arg in enumerate(arguments)}
    parent = list(range(len(arguments)))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)

    directed: set[Tuple[int, int]] = set()
    self_attacking: set[int] = set()
    for attack in attacks:
        if len(attack) < 2:
            continue
        src, dst = index.get(attack[0]), index.get(attack[1])
        if src is None or dst is None:
            continue
        if src == dst:
            self_attacking.add(src)
            continue
        directed.add((src, dst))
        union(src, dst)

    sizes: Dict[int, int] = {}
    for i in range(len(arguments)):
        root = find(i)
        sizes[root] = sizes.get(root, 0) + 1

    pairs = 0
    for src, dst in directed:
        if (
            src < dst
            and (dst, src) in directed
            and sizes[find(src)] == 2
            and src not in self_attacking
            and dst not in self_attacking
        ):
            pairs += 1
    # 2**62 is far past any framework whose cost a wall clock could hold; cap
    # the shift so a pathological input cannot build an enormous integer.
    return 1 << min(pairs, 62)


async def _compare_dung_backends(
    arguments: List[str],
    attacks: List[List[str]],
    *,
    backends: Optional[Dict[str, _DungBackendFn]] = None,
    semantics: Optional[Tuple[str, ...]] = None,
    max_provable_preferred_extensions: Optional[int] = _DUNG_PROVABLE_EXTENSION_CEILING,
) -> Dict[str, Any]:
    """Run every available Dung backend on the same AF and compare (I5 #1430).

    Mirrors :meth:`compare_fol_backends` (fol_handler.py:963): each backend
    reasons INDEPENDENTLY over the same framework and the per-semantics
    agreement is surfaced, **never auto-reconciled**. A backend that cannot run
    is reported ``available=False`` (fail-loud), never silently dropped.

    ``backends`` defaults to the two real providers (Tweety ``AFHandler`` +
    student ``DungStudentProvider``); inject fakes (``{name: async_fn}``) for
    JVM-free unit tests. Each backend fn returns ``{"extensions": {sem: [...]},
    "available": bool, "note": str}``.

    ``max_provable_preferred_extensions`` (#2930) is a ceiling on the number of
    preferred extensions the framework PROVABLY admits, computed from the AF's
    shape before any engine runs. At or above it, every backend is reported
    ``available=False`` with a note naming the ceiling, ``elapsed_ms`` 0.0, and
    **no engine is called at all** — the only bound that cuts the measured cost
    instead of hiding it (an in-thread ``asyncio.wait_for`` would leave the
    JPype thread running and hang the process at exit, family #2080). Pass
    ``None`` to run such a framework anyway; the measured basis of the default
    is on the constant above.

    Returns::

        {
          "backends": {name: {"extensions": {sem: [[args]]}, "available": bool,
                              "note": str, "elapsed_ms": float}},
          "comparison": {
            "semantics": [sem, ...],
            "per_semantics": {sem: {"agreement": Optional[bool],
                                    "decided": [name, ...],
                                    "disagreement": [str, ...]}},
            "overall_agreement": Optional[bool],   # None if <2 backends decided
          },
          "statistics": {"arguments_count", "attacks_count", "backends_count"},
        }
    """
    sem_tuple = semantics if semantics is not None else _COMPARE_DUNG_SEMANTICS

    # #2921: a None attacks list is a missing input, not an empty AF — refuse
    # it with the named error before any backend runs (the previous shape was
    # a bare ``TypeError`` from ``len(NoneType)`` deep inside a backend).
    if attacks is None:
        raise DungAttacksNotMaterializedError(
            "attacks is None: the Dung comparison needs a materialized attack "
            "list — derive it upstream (e.g. _derive_dung_attacks) or pass [] "
            "explicitly for a no-attack framework. None is not 'no attacks'."
        )

    if backends is None:
        backends = {
            "tweety": _default_tweety_dung_backend,
            "abs_arg_dung_student": _default_student_dung_backend,
        }

    # #2930 — refuse before paying, when the shape proves the blow-up. The
    # floor is a LOWER bound on the preferred-extension count, so a framework
    # whose cost is not proved (complete graph, sparse creux) is never refused.
    provable_floor = _provable_preferred_extension_floor(arguments, attacks)
    precondition_refused = (
        max_provable_preferred_extensions is not None
        and provable_floor >= max_provable_preferred_extensions
    )
    refusal_note = (
        f"refused before running (#2930): the framework provably admits at "
        f"least {provable_floor} preferred extensions, at or above the ceiling "
        f"{max_provable_preferred_extensions} — the measured blow-up (1024 -> "
        f"46.7 s student / 78.2 s tweety, po-2025 2026-10-04). Raise "
        f"max_provable_preferred_extensions to run it anyway."
    )

    backend_results: Dict[str, Dict[str, Any]] = {}
    for name, fn in backends.items():
        if precondition_refused:
            backend_results[name] = {
                "extensions": {},
                "available": False,
                "note": refusal_note,
                "elapsed_ms": 0.0,
            }
            continue
        try:
            res = await fn(arguments, attacks)
        except Exception as e:  # a buggy backend never poisons the comparison
            res = {"extensions": {}, "available": False, "note": f"unavailable: {e}"}
        backend_results[name] = {
            "extensions": res.get("extensions", {}),
            "available": bool(res.get("available", False)),
            "note": str(res.get("note", "")),
            "elapsed_ms": float(res.get("elapsed_ms", 0.0)),
        }

    # Per-semantics agreement over the decided backends.
    per_sem: Dict[str, Dict[str, Any]] = {}
    any_disagree = False
    any_decided_pair = False
    for sem in sem_tuple:
        keys_by_backend: Dict[str, frozenset[frozenset[str]]] = {}
        for name, res in backend_results.items():
            if not res["available"]:
                continue
            ext = _normalize_extensions({"extensions": res["extensions"]}, (sem,))
            keys_by_backend[name] = _extensions_key(ext)
        decided = list(keys_by_backend.keys())
        distinct = set(keys_by_backend.values())
        if len(decided) >= 2:
            any_decided_pair = True
        if len(decided) < 2:
            agreement: Optional[bool] = None
            disagreement: List[str] = []
        elif len(distinct) == 1:
            agreement = True
            disagreement = []
        else:
            agreement = False
            any_disagree = True
            disagreement = [
                f"{a}: {sorted(sorted(e) for e in keys_by_backend[a])} vs "
                f"{b}: {sorted(sorted(e) for e in keys_by_backend[b])}"
                for a, b in _pairs(decided)
                if keys_by_backend[a] != keys_by_backend[b]
            ]
        per_sem[sem] = {
            "agreement": agreement,
            "decided": decided,
            "disagreement": disagreement,
        }

    if not any_decided_pair:
        overall: Optional[bool] = None
    elif any_disagree:
        overall = False
    else:
        overall = True

    return {
        "backends": backend_results,
        "comparison": {
            "semantics": list(sem_tuple),
            "per_semantics": per_sem,
            "overall_agreement": overall,
        },
        "statistics": {
            "arguments_count": len(arguments),
            "attacks_count": len(attacks),
            "backends_count": len(backend_results),
            "provable_preferred_floor": provable_floor,
            "precondition_refused": precondition_refused,
        },
    }


def _pairs(items: List[str]) -> List[Tuple[str, str]]:
    """Yield unordered pairs for cross-backend disagreement notes."""
    return [
        (items[i], items[j])
        for i in range(len(items))
        for j in range(i + 1, len(items))
    ]


# --------------------------------------------------------------------------- #
# I6 #1437 — Unified multi-axis comparison harness (NORTH-STAR consolidation)  #
# --------------------------------------------------------------------------- #
#
# We now have THREE independent multi-backend comparison axes:
#   * fol     — compare_fol_backends (fol_handler.py, multi-prover FOL)
#   * dung    — _compare_dung_backends (this module, Tweety vs student Dung)
#   * sophism — compare_sophism_backends (neuro_symbolic_arbitrator.py,
#                neural vs neuro-symbolic Walton-CQ arbitrage)
#
# The NORTH-STAR wants them selectable/comparable from a SINGLE point. This
# harness is a ROUTER + UNIFORM-SHAPE AGGREGATOR only — it never re-implements a
# comparator, never invents cross-axis translation (each axis reasons over a
# different input shape), and NEVER auto-reconciles a disagreement (a
# disagreement is a result, anti-pendule #1019, mirroring all 3 axes). An axis
# or backend that cannot run is reported ``available=False`` (fail-loud), never
# silently omitted.
#
# The 3 comparators are injected (DI) so unit tests run JVM/LLM-free with
# deterministic fakes; the defaults lazy-import the real comparators.

_AXIS_NAMES = ("fol", "dung", "sophism")

# An injected comparator fn for an axis: returns the axis's NATIVE payload (the
# raw dict/dataclass the real comparator returns). The harness then normalizes
# it to the uniform shape via the per-axis _normalize_* helper below.
_AxisFn = Callable[..., Awaitable[Any]]


async def _default_fol_axis(
    belief_set: Any, compare_fn: Optional[_AxisFn] = None
) -> Any:
    """Lazy route to compare_fol_backends. Returns its native payload.

    ``compare_fn`` lets a test inject a fake FOL comparison without a JVM.
    """
    if compare_fn is not None:
        return await compare_fn(belief_set)
    from argumentation_analysis.agents.core.logic.fol_handler import FOLHandler

    handler = FOLHandler()
    return await handler.compare_fol_backends(belief_set)


async def _default_dung_axis(
    arguments: List[str],
    attacks: List[List[str]],
    compare_fn: Optional[_AxisFn] = None,
) -> Any:
    """Lazy route to _compare_dung_backends. Returns its native payload."""
    if compare_fn is not None:
        return await compare_fn(arguments, attacks)
    return await _compare_dung_backends(arguments, attacks)


async def _default_sophism_axis(
    candidates: Any,
    span_text_for: Any,
    compare_fn: Optional[_AxisFn] = None,
    **kwargs: Any,
) -> Dict[str, Any]:
    """Lazy route to compare_sophism_backends. Returns its NATIVE payload cast to
    a plain dict (the real comparator returns a SophismComparison dataclass)."""
    if compare_fn is not None:
        res = await compare_fn(candidates, span_text_for=span_text_for, **kwargs)
    else:
        from argumentation_analysis.agents.core.informal.neuro_symbolic_arbitrator import (
            compare_sophism_backends,
        )

        res = compare_sophism_backends(  # sync comparator
            candidates, span_text_for=span_text_for, **kwargs
        )
    # Normalize the SophismComparison dataclass to a plain dict so the harness
    # treats every axis uniformly downstream.
    if isinstance(res, dict):
        return res
    # dataclass-like: read the known public fields by name.
    return {
        "neural_ids": getattr(res, "neural_ids", frozenset()),
        "neuro_symbolic_ids": getattr(res, "neuro_symbolic_ids", frozenset()),
        "eliminated_ids": getattr(res, "eliminated_ids", frozenset()),
        "arbitrated": getattr(res, "arbitrated", None),
        "span_coverage": getattr(res, "span_coverage", None),
        "neural_reachable": getattr(res, "neural_reachable", True),
    }


def _normalize_fol_payload(payload: Any) -> Dict[str, Any]:
    """FolHandler.compare_fol_backends → uniform axis shape.

    Native: {backends:{name:{verdict,note,elapsed_ms,available}},
             decided:{name:bool}, agreement:bool|None, disagreement:[str]}.
    """
    if not isinstance(payload, dict):
        return {
            "available": False,
            "agreement": None,
            "disagreements": [],
            "backends": {},
            "timings_ms": {},
        }
    backends = payload.get("backends", {}) or {}
    available = any(
        isinstance(b, dict) and b.get("available") for b in backends.values()
    )
    timings = {
        n: float(b.get("elapsed_ms", 0.0))
        for n, b in backends.items()
        if isinstance(b, dict)
    }
    return {
        "available": available,
        "agreement": payload.get("agreement"),
        "disagreements": list(payload.get("disagreement", []) or []),
        "backends": backends,
        "timings_ms": timings,
    }


def _normalize_dung_payload(payload: Any) -> Dict[str, Any]:
    """_compare_dung_backends → uniform axis shape.

    Native: {backends:{name:{extensions,available,note,elapsed_ms}},
             comparison:{semantics,per_semantics:{sem:{agreement,decided,
             disagreement}}, overall_agreement}, statistics}.
    Disagreements are gathered per-semantics (verbatim, never reconciled).
    """
    if not isinstance(payload, dict):
        return {
            "available": False,
            "agreement": None,
            "disagreements": [],
            "backends": {},
            "timings_ms": {},
        }
    backends = payload.get("backends", {}) or {}
    available = any(
        isinstance(b, dict) and b.get("available") for b in backends.values()
    )
    timings = {
        n: float(b.get("elapsed_ms", 0.0))
        for n, b in backends.items()
        if isinstance(b, dict)
    }
    comparison = payload.get("comparison", {}) or {}
    per_sem = comparison.get("per_semantics", {}) or {}
    disagreements: List[str] = []
    for sem, per in per_sem.items():
        if isinstance(per, dict):
            for note in per.get("disagreement", []) or []:
                disagreements.append(f"[{sem}] {note}")
    return {
        "available": available,
        "agreement": comparison.get("overall_agreement"),
        "disagreements": disagreements,
        "backends": backends,
        "timings_ms": timings,
    }


def _normalize_sophism_payload(payload: Any) -> Dict[str, Any]:
    """compare_sophism_backends → uniform axis shape.

    Native: {neural_ids, neuro_symbolic_ids, eliminated_ids, arbitrated,
             span_coverage}. The axis's "disagreement" is the set of candidates
    the symbolic layer ELIMINATED relative to the neural baseline (a genuine
    divergence in detection outcome, surfaced verbatim, never reconciled).
    Agreement = True when nothing was eliminated (neuro-symbolic == neural);
    None when the symbolic layer was honest-absent (no genuine CQ evaluation).
    """
    if not isinstance(payload, dict):
        return {
            "available": False,
            "agreement": None,
            "disagreements": [],
            "backends": {},
            "timings_ms": {},
        }
    neural = payload.get("neural_ids", frozenset()) or frozenset()
    neuro = payload.get("neuro_symbolic_ids", frozenset()) or frozenset()
    eliminated = payload.get("eliminated_ids", frozenset()) or frozenset()
    # GE-3 (#1456): neural_reachable records whether the NEURAL tier genuinely
    # decided. When False (no LLM configured / detection failed) the comparison
    # is unilateral theatre — the axis is NOT genuinely available as a
    # comparison, agreement is indeterminate, and the neural backend is
    # unavailable with a proven cause (fail-loud #1019, anti-théâtre). A
    # reachable tier that detected zero fallacies stays reachable: an
    # empty-but-reachable verdict is an honest negative, not a degraded failure.
    neural_reachable = payload.get("neural_reachable", True)
    if not neural_reachable:
        return {
            "available": False,
            "agreement": None,
            "disagreements": [],
            "backends": {
                "neural": {
                    "available": False,
                    "note": (
                        "neural tier unreachable (no LLM configured / detection "
                        "failed) — comparison NOT run (degraded, #1456)"
                    ),
                },
                "neuro_symbolic": {"available": False},
            },
            "timings_ms": {},
            "note": (
                "sophism axis degraded: neural tier did not decide — no genuine "
                "comparison (anti-théâtre #1019)"
            ),
        }
    # honest-absent = the symbolic layer had no genuine signal (arbitrated is
    # None or its honest_absent flag is True) → agreement indeterminate, not a
    # fabricated agreement.
    arbitrated = payload.get("arbitrated")
    honest_absent = True
    if arbitrated is not None and isinstance(arbitrated, dict):
        honest_absent = bool(arbitrated.get("honest_absent", True))
    elif arbitrated is not None:
        honest_absent = bool(getattr(arbitrated, "honest_absent", True))
    if honest_absent:
        agreement: Optional[bool] = None
    elif eliminated:
        agreement = False
    else:
        agreement = True
    disagreements = [f"eliminated: {cid}" for cid in sorted(eliminated)]
    backends = {
        "neural": {"available": True},
        "neuro_symbolic": {"available": not honest_absent},
    }
    return {
        "available": True,  # the axis ran with a reachable neural tier
        "agreement": agreement,
        "disagreements": disagreements,
        "backends": backends,
        "timings_ms": {},  # sync comparator has no per-backend timing
    }


_AXIS_NORMALIZERS: Dict[str, Callable[[Any], Dict[str, Any]]] = {
    "fol": _normalize_fol_payload,
    "dung": _normalize_dung_payload,
    "sophism": _normalize_sophism_payload,
}


async def compare_all_axes(
    *,
    axes: Optional[List[str]] = None,
    fol_belief_set: Any = None,
    fol_compare_fn: Optional[_AxisFn] = None,
    dung_arguments: Optional[List[str]] = None,
    dung_attacks: Optional[List[List[str]]] = None,
    dung_compare_fn: Optional[_AxisFn] = None,
    sophism_candidates: Any = None,
    sophism_span_text_for: Any = None,
    sophism_compare_fn: Optional[_AxisFn] = None,
    sophism_kwargs: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Run 1..N comparison axes from a single point and report uniformly (I6).

    The NORTH-STAR consolidation: route each selected axis to its EXISTING
    comparator (no re-implementation), and return a report of uniform shape per
    axis. Disagreements are surfaced **verbatim and NEVER auto-reconciled** (a
    disagreement is a result, anti-pendule #1019). An axis that cannot run is
    reported ``available=False`` (fail-loud), never silently omitted. A
    ``SolverInputDefect`` from an axis is not an axis that cannot run: the
    input our code built was refused, so the harness raises it (#2491).

    Each axis reasons over a DIFFERENT input shape (FOL belief set, Dung
    arguments+attacks, sophism candidates+span_text_for) — there is no invented
    cross-axis translation. A caller supplies the inputs for the axes it wants
    run; axes with no input are skipped (unless explicitly listed, then reported
    available=False).

    The 3 comparators are injectable (``*_compare_fn``) so unit tests run
    JVM/LLM-free with deterministic fakes; the defaults lazy-import the real
    comparators.

    Args:
        axes: subset of {"fol","dung","sophism"} to run. Defaults to every axis
            whose input was supplied (``fol_belief_set`` / ``dung_arguments`` /
            ``sophism_candidates``).
        fol_belief_set: FOL belief set (string or Java object) for the fol axis.
        fol_compare_fn: injected FOL comparator (test override).
        dung_arguments / dung_attacks: Dung arguments / attacks for the dung
            axis.
        dung_compare_fn: injected Dung comparator (test override).
        sophism_candidates: sequence of sophism candidates for the sophism axis.
        sophism_span_text_for: callable(candidate) -> span text for the bridge.
        sophism_compare_fn: injected sophism comparator (test override).
        sophism_kwargs: extra kwargs forwarded to the sophism comparator
            (classifier / cq_evaluator / solver / semantics / conflict_policy).

    Returns::

        {
          "axes": {
            axis: {
              "available": bool,
              "agreement": Optional[bool],   # all-agree/disagree/<2 decided
              "disagreements": [str, ...],   # verbatim, never reconciled
              "backends": {...},             # native per-backend detail
              "timings_ms": {backend: float},
            }
          },
          "overall": {
            "axes_run": [axis, ...],
            "any_disagreement": bool,        # True if ANY axis disagrees
          },
        }
    """
    # Resolve which axes to run.
    supplied = {
        "fol": fol_belief_set is not None,
        "dung": dung_arguments is not None,
        "sophism": sophism_candidates is not None,
    }
    if axes is None:
        selected = [a for a in _AXIS_NAMES if supplied[a]]
    else:
        bad = [a for a in axes if a not in _AXIS_NAMES]
        if bad:
            raise ValueError(
                f"Unknown axis name(s) {bad}; expected subset of {_AXIS_NAMES}"
            )
        selected = list(axes)

    report_axes: Dict[str, Dict[str, Any]] = {}
    any_disagree = False

    for axis in selected:
        normalizer = _AXIS_NORMALIZERS[axis]
        try:
            if axis == "fol":
                if fol_belief_set is None and fol_compare_fn is None:
                    payload: Any = None
                else:
                    payload = await _default_fol_axis(
                        fol_belief_set, compare_fn=fol_compare_fn
                    )
            elif axis == "dung":
                if dung_arguments is None and dung_compare_fn is None:
                    payload = None
                else:
                    payload = await _default_dung_axis(
                        dung_arguments or [],
                        dung_attacks or [],
                        compare_fn=dung_compare_fn,
                    )
            else:  # sophism
                if sophism_candidates is None and sophism_compare_fn is None:
                    payload = None
                else:
                    payload = await _default_sophism_axis(
                        sophism_candidates,
                        sophism_span_text_for,
                        compare_fn=sophism_compare_fn,
                        **(sophism_kwargs or {}),
                    )
            if payload is None:
                report_axes[axis] = {
                    "available": False,
                    "agreement": None,
                    "disagreements": [],
                    "backends": {},
                    "timings_ms": {},
                    "note": f"axis '{axis}' selected but no input supplied",
                }
                continue
            normalized = normalizer(payload)
            report_axes[axis] = normalized
            if normalized["agreement"] is False:
                any_disagree = True
        except SolverInputDefect:
            # #2491: a defect of our solver input, not an unavailable axis.
            raise
        except Exception as e:
            # A buggy comparator never poisons the harness — the axis is
            # reported unavailable (fail-loud), other axes still run.
            report_axes[axis] = {
                "available": False,
                "agreement": None,
                "disagreements": [],
                "backends": {},
                "timings_ms": {},
                "note": f"unavailable: {e}",
            }

    return {
        "axes": report_axes,
        "overall": {
            "axes_run": list(report_axes.keys()),
            "any_disagreement": any_disagree,
        },
    }


async def _invoke_dung_arbitration(
    input_text: str, context: Dict[str, Any]
) -> Dict[str, Any]:
    """Pipeline-selectable Dung-arbitration stage over fallacy candidates (I1 #1501 PR2).

    A PRODUCTION STAGE — distinct from ``_invoke_dung_extensions`` (which computes
    extensions over the global argument AF). This stage consumes
    sophism CANDIDATES, derives attacks from same-span rivalry (the declared
    Walton-Krabbe relations channel was retired — no producer ever fed it; see
    below), and lets the grounded extension decide which candidates
    survive — ALTERING the detection verdict when ``dung_arbitration`` is selected.

    Selectable (default OFF, backward-compat): gated by ``context["dung_arbitration"]``.
    OFF ⇒ passthrough verdict (surviving == input). ON ⇒ grounded arbitration.

    Rule-vs-ML provenance: candidates are collected from the hierarchical
    fallacy phase (``phase_hierarchical_fallacy_output``), reading ONLY its
    ``per_argument_fallacies`` field — the per-argument detections that carry
    ``target_argument``, i.e. the only ones that can anchor into a rivalry
    group. The phase's merged ``fallacies`` list is deliberately NOT a source
    (R1063 review): it is consumed on every real run by 11 handlers, the state
    writer and the sherlock orchestrator, and its pk-only shape stays
    byte-identical to main. #2920 retired the former ``rule_taxonomy``
    source: it read a rule-taxonomy phase key naming a phase
    (``taxonomy_sophisms``) that no workflow defines — the taxonomy tier runs
    INSIDE ``hierarchical_fallacy`` — a reader with no writer. The source
    label names the tier that really produced the batch
    (``per_argument::<extraction_method>``); detections are bridged to opaque
    ``SophismCandidate`` atoms. A detection carrying ``target_argument``
    is anchored on its target, so same-target
    different-family rivalry CAN fire — across families and provenances; an
    anchorless detection (lexical taxonomy tier, wide-net) cannot rival by
    construction. The declared Walton-Krabbe relations channel was retired
    (#1649 R1065): no production writer ever fed ``walton_krabbe_relations``,
    so the stage arbitrates on same-span rivalry alone.

    Honest-absent (anti-#1019): with no same-span rivalry, the enabled stage
    returns surviving == input (no fabricated attack).
    """
    # Lazy imports — mirror the camembert handler pattern to avoid churning the
    # top-level import block of this large module.
    from argumentation_analysis.agents.core.informal.detection_candidate_bridge import (
        combine_candidate_sources,
        taxonomy_detections_to_candidates,
    )
    from argumentation_analysis.agents.core.informal.dung_arbitration_stage import (
        arbitrate_detections,
    )

    enabled = bool(context.get("dung_arbitration", False))

    sources: Dict[str, List[Any]] = {}
    hierarchical = context.get("phase_hierarchical_fallacy_output") or {}
    per_arg: List[Any] = []
    if isinstance(hierarchical, dict):
        per_arg = list(hierarchical.get("per_argument_fallacies") or [])
        if per_arg:
            # #2920 (R1063 review): the stage reads ONLY the per-argument
            # detections — the ones carrying ``target_argument``, i.e. the
            # only ones that can anchor into a rivalry group. The merged
            # ``fallacies`` list (pk-only, consumed by 11 handlers + the
            # state writer + sherlock on every real run) is deliberately NOT
            # a source: feeding it here would re-introduce the anchorless
            # whole-text detections that cannot rival by construction.
            # The label names the tier that produced the batch; the phase's
            # ``extraction_method`` says which method ran. Provenance rides
            # the candidate ids.
            method = str(hierarchical.get("extraction_method") or "per_argument")
            sources[f"per_argument::{method}"] = taxonomy_detections_to_candidates(
                per_arg, detector="per_argument"
            )

    candidates = combine_candidate_sources(sources) if sources else []

    verdict = arbitrate_detections(
        candidates,
        dung_arbitration=enabled,
    )

    surviving = sorted(verdict.surviving_ids)
    eliminated = {str(k): str(v) for k, v in verdict.eliminated_ids.items()}
    attack_pairs = [[str(a), str(b)] for a, b in sorted(verdict.attacks)]

    # #2928 — the verdict speaks in opaque candidate ids; the statement the
    # acts render names FAMILIES and UNITS. Provenance joins each candidate
    # id back to its source detection (family + target argument) over the
    # same enumeration the bridge minted the ids in — the join is made only
    # while the single-source invariant holds (candidates == the per_argument
    # batch), so a second source added later yields an empty provenance, never
    # a mis-join. Family labels are taxonomy vocabulary and targets are
    # opaque unit ids — never corpus text.
    provenance: List[Dict[str, Any]] = []
    if per_arg and len(candidates) == len(per_arg):
        provenance = [
            {
                "id": cand.candidate_id,
                "family": str(cand.family),
                "fallacy_type": str(per_arg[i].get("fallacy_type") or "").strip(),
                "taxonomy_path": str(per_arg[i].get("taxonomy_path") or "").strip(),
                "target_argument": str(per_arg[i].get("target_argument") or "").strip(),
            }
            for i, cand in enumerate(candidates)
        ]

    return {
        "verdict": {
            "enabled": verdict.enabled,
            "surviving_ids": surviving,
            "eliminated_ids": eliminated,
            "attacks": attack_pairs,
            "honest_absent": verdict.honest_absent,
            "input_count": verdict.input_count,
            "surviving_count": verdict.surviving_count,
        },
        "dung_arbitration": enabled,
        "candidate_count": len(candidates),
        "candidates_provenance": provenance,
        "degraded": False,
    }


_VERDICT_FIELDS: Final[Tuple[str, ...]] = ("consistent", "satisfiable", "valid")


def _formal_verdict(res: Dict[str, Any]) -> Optional[Tuple[str, Optional[bool]]]:
    """The verdict a single phase output carries (#2970 item 2).

    Returns ``(field, value)`` for the first verdict field the output names.
    One formal computation decides one thing, so a phase contributes at most
    one result even if it named two fields. ``value is None`` is the honest
    tri-state (#1634, #1650): the producer ran without deciding. A non-boolean
    value is not a decision either — it is never coerced through ``bool()``.
    """
    for field in _VERDICT_FIELDS:
        if field in res:
            value = res[field]
            return field, value if isinstance(value, bool) else None
    return None


def _formula_population(res: Dict[str, Any]) -> Optional[str]:
    """Fingerprint of the formula population a producer decided over (#2970).

    Two producers that named the same formulas under the same logic ran the
    SAME measurement: on the 06/10 doc_A run ``fol`` and ``fol_solver`` each
    reported the same 4 formulas and were counted twice. Whitespace-only
    differences do not make a different population. The fingerprint is short
    and one-way, so the population can be compared without republishing the
    text (the formulas themselves already live under ``phase_results``, whose
    non-scrubbing is a deliberate, documented decision — ``sanitize_state``).
    """
    formulas = res.get("formulas")
    if not isinstance(formulas, list) or not formulas:
        return None
    normalized = sorted({" ".join(str(f).split()) for f in formulas if str(f).strip()})
    if not normalized:
        return None
    return hashlib.sha1("\n".join(normalized).encode("utf-8")).hexdigest()[:12]


def _count_extensions(value: Any) -> Optional[int]:
    """Extensions across every shape the producers emit (#2970 item 2).

    ``None`` = not computed (bipolar's honest-degraded path, #1645), never a
    fabricated zero; a bare list = one extension per element (bipolar, ABA,
    ASPIC); a dict = Dung's semantics map, or its enriched
    ``{"extensions": [...], "count": n}`` entry whose own ``count`` is
    authoritative. A computed-empty set is a real zero and stays ``0``.
    """
    if value is None:
        return None
    if isinstance(value, dict):
        count = value.get("count")
        if isinstance(count, int) and not isinstance(count, bool):
            return count
        counted = [
            c for c in (_count_extensions(v) for v in value.values()) if c is not None
        ]
        return sum(counted) if counted else None
    if isinstance(value, list):
        return len(value)
    return None


async def _invoke_formal_synthesis(
    input_text: str, context: Dict[str, Any]
) -> Dict[str, Any]:
    """Aggregate all formal analysis results from upstream phases into a unified report.

    #2970 item 2: a decided result is ONE tri-state verdict on ONE formula
    population. Producers that decided over the same formulas under the same
    logic (``fol`` / ``fol_solver`` on the 06/10 doc_A run) are one result, not
    two; "not evaluated" is named instead of being averaged in; and the
    population ``overall_validity`` was computed over is returned so the figure
    can be re-derived — ``overall_validity`` is exactly the mean of
    ``decided_scores``.
    """
    phase_results = {}

    for key, val in context.items():
        if (
            key.startswith("phase_")
            and key.endswith("_output")
            and isinstance(val, dict)
        ):
            phase_results[key[len("phase_") : -len("_output")]] = val

    decided: Dict[Tuple[str, str, str, bool], Dict[str, Any]] = {}
    not_evaluated: List[str] = []

    for name, res in phase_results.items():
        verdict = _formal_verdict(res)
        if verdict is None:
            # No verdict field at all: this is not a verdict axis (an extension
            # axis, a synthesis phase, a phase that carried only an error). The
            # summary reports its state; `not_evaluated` stays exactly "named a
            # verdict field and decided nothing" (#2970).
            continue
        field, value = verdict
        if value is None:
            not_evaluated.append(name)
            continue
        logic_type = str(res.get("logic_type") or "")
        fingerprint = _formula_population(res)
        # Formula-carrying producers dedup by (logic, verdict field, formulas,
        # verdict): the same measurement twice is one result, while two
        # producers that DISAGREE over the same population stay two results —
        # collapsing them would hide a real conflict. A producer that named no
        # formulas is its own result: nothing proves it measured what another
        # one did.
        if fingerprint:
            dedup_key = (logic_type, field, fingerprint, value)
        else:
            dedup_key = (f"producer:{name}", field, "", value)
        entry = decided.get(dedup_key)
        if entry is None:
            decided[dedup_key] = {
                "producers": [name],
                "logic_type": logic_type or None,
                "field": field,
                "verdict": value,
                "score": 1.0 if value else 0.0,
                "formula_fingerprint": fingerprint,
            }
        else:
            entry["producers"].append(name)

    # Two producers that decided the same population differently stay two
    # results, deliberately: collapsing them would hide a real disagreement,
    # and the population already carries it — same ``formula_fingerprint`` and
    # same ``field``, opposite ``verdict``. No dedicated key is added for it: a
    # field nothing reads is the debt #1842/#1604 exists to catch.
    decided_results = list(decided.values())
    overall_validity = (
        sum(entry["score"] for entry in decided_results) / len(decided_results)
        if decided_results
        else 0.5
    )

    summary_parts = []
    for name, res in phase_results.items():
        if "error" in res:
            summary_parts.append(f"{name}: error ({str(res['error'])[:50]})")
            continue
        verdict = _formal_verdict(res)
        if verdict is not None:
            field, value = verdict
            summary_parts.append(
                f"{name}: {field}={value if value is not None else 'not evaluated'}"
            )
            continue
        if "extensions" in res:
            ext_count = _count_extensions(res["extensions"])
            summary_parts.append(
                f"{name}: {ext_count} extensions"
                if ext_count is not None
                else f"{name}: extensions not computed"
            )

    return {
        "summary": (
            "; ".join(summary_parts) if summary_parts else "No formal results collected"
        ),
        "phase_results": phase_results,
        "overall_validity": overall_validity,
        "phase_count": len(phase_results),
        # #2970 item 2: the population the figure was computed over. A reader
        # re-derives it: ``overall_validity`` is the mean of
        # ``decided_results[*]["score"]``, and ``not_evaluated`` names the
        # producers that carried a verdict field without deciding, so an empty
        # population is not mistaken for "everything agreed".
        "decided_results": decided_results,
        "not_evaluated": not_evaluated,
    }


async def _invoke_narrative_synthesis(
    input_text: str, context: Dict[str, Any]
) -> Dict[str, Any]:
    """Invoke narrative synthesis to produce readable prose from all phase outputs (#351).

    Reads state from context (populated by prior phases) and calls
    build_narrative to generate 1-2 paragraphs weaving together quality,
    fallacies, JTMS, ATMS, Dung, and formal logic results.

    #1019: No template-rebuild fallback.  If the state is empty, the
    narrative phase returns the sentinel as-is — the root cause (missing
    state, phase failures) must be fixed upstream, not papered over.
    """
    from argumentation_analysis.plugins.narrative_synthesis_plugin import (
        build_narrative,
    )
    from argumentation_analysis.core.shared_state import UnifiedAnalysisState
    from argumentation_analysis.orchestration.state_writers import (
        CAPABILITY_STATE_WRITERS,
    )

    _FALLBACK_SENTINEL = (
        "L'analyse n'a pas produit suffisamment de donnees pour generer "
        "une synthese narrative"
    )

    # Resolve state: prefer _state_object (set by WorkflowExecutor since
    # workflow_dsl.py writes both unified_state and _state_object), then
    # fall back to unified_state for backward compatibility.
    state = context.get("_state_object") or context.get("unified_state")

    if not isinstance(state, UnifiedAnalysisState):
        # No state was passed — reconstruct from context phase outputs
        # so that build_narrative() has something to work with.
        # #2850 lot 6 — unseeded (was input_text[:200], lot-5-measured
        # constructor ballast): no consumer reads the seeded head's content;
        # the anchor find turned it into wrong offset claims and Act II's
        # source_length misdocumented the document. The reconstruction never
        # knew the document — empty raw_text is the honest value.
        state = UnifiedAnalysisState("")
        populated = 0
        for key, value in context.items():
            if key.startswith("phase_") and key.endswith("_output"):
                cap = key[len("phase_") : -len("_output")]
                writer = CAPABILITY_STATE_WRITERS.get(cap)
                if writer and isinstance(value, dict):
                    try:
                        writer(value, state, context)
                        populated += 1
                    except Exception:
                        logger.warning(
                            "State writer for '%s' failed during narrative reconstruction",
                            cap,
                            exc_info=True,
                        )
        logger.info(
            "Narrative: no UnifiedAnalysisState in context, reconstructed "
            "from %d phase outputs",
            populated,
        )

    narrative = build_narrative(state)

    if not narrative or _FALLBACK_SENTINEL in narrative:
        # #1019: Fail explicit — no template rebuild.
        # Log diagnostic info so the root cause can be identified.
        phase_keys = [
            k for k in context if k.startswith("phase_") and k.endswith("_output")
        ]
        state_fields = [
            attr
            for attr in (
                "argument_quality_scores",
                "identified_fallacies",
                "counter_arguments",
                "jtms_beliefs",
                "dung_frameworks",
                "fol_analysis_results",
                "propositional_analysis_results",
                "modal_analysis_results",
                "atms_contexts",
            )
            if getattr(state, attr, None)
        ]
        logger.warning(
            "Narrative synthesis produced empty/fallback result. "
            "Available phase outputs: %s. Populated state fields: %s. "
            "Root cause: upstream phases did not produce enough data "
            "for narrative synthesis.",
            phase_keys,
            state_fields,
        )

    paragraph_count = (narrative.count("\n\n") + 1) if narrative else 0

    return {
        "narrative": narrative,
        "paragraph_count": paragraph_count,
        "referenced_fields": _count_referenced_fields(state),
    }


def _opening_asker() -> Optional[Callable[[str], Awaitable[str]]]:
    """The caller of the question on an act's openings (#4090)."""
    from argumentation_analysis.reporting.restitution.opening_check import (
        CHECK_MAX_TOKENS,
    )

    ask, _reason = _build_persona_callable(
        "opening_check", max_completion_tokens=CHECK_MAX_TOKENS
    )
    return ask


async def _invoke_act2_narrative(
    input_text: str, context: Dict[str, Any]
) -> Dict[str, Any]:
    """Invoke the Acte II dialectical-narrative generator (Epic #1134 / R3 #1137).

    Builds the deterministic movement evidence from the shared state, then
    conducts the narrative via the LLM (fail-loud, no template — #1108/#405).
    The result populates ``state.act2_narrative``, the key the R6 renderer
    consumes for ``RestitutionActs.act2_narrative``.

    The LLM is resolved into an async callable from a kernel + default service
    (same idiom as ``_invoke_deep_synthesis``). If no service is available the
    generator returns ``status="unavailable"`` fail-loud — the renderer reports
    the gap honestly (anti-pendule #1019/#369).
    """
    from argumentation_analysis.reporting.restitution.opening_check import (
        checked_act,
    )
    from argumentation_analysis.reporting.restitution.act2_narrative_plugin import (
        Act2Result,
        build_act2_narrative,
    )
    from argumentation_analysis.core.shared_state import UnifiedAnalysisState
    from argumentation_analysis.orchestration.state_writers import (
        CAPABILITY_STATE_WRITERS,
    )

    # Resolve state (same precedence as _invoke_narrative_synthesis).
    state = context.get("_state_object") or context.get("unified_state")
    if not isinstance(state, UnifiedAnalysisState):
        # #2850 lot 6 — unseeded (was input_text[:200], lot-5-measured
        # constructor ballast): no consumer reads the seeded head's content;
        # the anchor find turned it into wrong offset claims and Act II's
        # source_length misdocumented the document. The reconstruction never
        # knew the document — empty raw_text is the honest value.
        state = UnifiedAnalysisState("")
        populated = 0
        for key, value in context.items():
            if key.startswith("phase_") and key.endswith("_output"):
                cap = key[len("phase_") : -len("_output")]
                writer = CAPABILITY_STATE_WRITERS.get(cap)
                if writer and isinstance(value, dict):
                    try:
                        writer(value, state, context)
                        populated += 1
                    except Exception:
                        logger.warning(
                            "State writer for '%s' failed during Acte II "
                            "reconstruction",
                            cap,
                            exc_info=True,
                        )
        logger.info(
            "Acte II: no UnifiedAnalysisState in context, reconstructed from "
            "%d phase outputs",
            populated,
        )

    # Resolve an async LLM callable from a kernel + default service (FB-32
    # idiom: service_id="default" activates the LLM path). Absent service →
    # fail-loud unavailable (passed as None → generator records the status).
    llm_service_id: Optional[str] = None
    kernel: Any = None
    try:
        from semantic_kernel import Kernel

        kernel = Kernel()
        try:
            from argumentation_analysis.core.llm_service import create_llm_service

            llm = create_llm_service(service_id="default")
            if llm:
                kernel.add_service(llm)
                llm_service_id = "default"
        except Exception:
            llm_service_id = None
    except Exception:
        llm_service_id = None

    # #3936 item 4 — the settlings of a settled cap-spelling refusal, one per
    # act invocation: the calls this act makes share it, and a spelling that
    # was refused once is the one the next call starts on.
    flipped: Dict[str, Any] = {}

    async def _llm(prompt: str) -> str:
        # Conducted LLM call bound to the resolved kernel/service.
        if not llm_service_id or kernel is None:
            return ""
        settings = _with_phase_max_tokens(
            kernel.get_prompt_execution_settings_from_service_id(llm_service_id),
            cap=_ACT_MAX_TOKENS,
        )
        settings = pin_settled_cap_spelling(settings, flipped)

        async def _ask(settings_obj: Any) -> Any:
            return await kernel.invoke_prompt(
                function_name="act2_narrative_conducted",
                plugin_name="restitution",
                prompt=prompt,
                settings=settings_obj,
            )

        # A model that refuses the cap's SPELLING is retried once, per call
        # (#3936): before this, the 400 travelled out and the act's own
        # handler read it as a mute model.
        result = await call_with_cap_refusal(
            _ask,
            settings,
            label="act2_narrative_conducted",
            logger=logger,
            flipped=flipped,
        )
        # #3658 item 46a - Acte II records its OWN finish reason, so a
        # length stop names the cut instead of reading as a mute model.
        _expose_finish_reason(_llm, result, settings)
        return str(result) if result else ""

    await _speaker_party_checked(state)
    result: Act2Result = await build_act2_narrative(
        state, llm_callable=_llm if llm_service_id else None
    )

    gate_band = result.gate_verdict.band if result.gate_verdict is not None else None
    if result.status != "woven":
        state_fields = [
            attr
            for attr in (
                "identified_arguments",
                "argument_quality_scores",
                "identified_fallacies",
                "counter_arguments",
                "dung_frameworks",
                "fol_analysis_results",
                "propositional_analysis_results",
            )
            if getattr(state, attr, None)
        ]
        logger.warning(
            "Acte II narrative status=%s (fail-loud). llm_service_id=%s. "
            "Populated state fields: %s.",
            result.status,
            llm_service_id,
            state_fields,
        )

    return {
        "act2_narrative": await checked_act(
            state, "act2_narrative", result.narrative, _opening_asker
        ),
        "status": result.status,
        "gate_band": gate_band,
        "degraded": bool(result.degraded),
        "degraded_reasons": dict(result.degraded),
        # #3123/R1105c — the act's own reading-license check, carried out of
        # the act so the run's trace shows what Act II read without a license.
        # Flags only: nothing beside this key is rewritten from it.
        "read_license": dict(result.read_license or {}),
    }


# --- #3377 (Epic #3374) — the two personas that read the situation first ---
#
# One seam, two producers. The invoke owns what the orchestrator owns — the
# route, the #708 runaway guard, the discriminated degraded status — and the
# persona module owns the prompt and the MODEL-KNOWLEDGE labelling. That split
# is the one ``_invoke_stakes_extractor`` already uses; it is repeated here as a
# named helper rather than a third inline copy so the two personas cannot drift
# on sampling or on the guard.
#
# It takes one prompt, or a whole conversation (#4138).
_PersonaCallable = Callable[[Any], Awaitable[str]]


def _build_persona_callable(
    site: str,
    max_completion_tokens: Optional[int] = None,
    json_answer: bool = True,
) -> Tuple[Optional[_PersonaCallable], str]:
    """Resolve the route once; return ``(prompt -> str callable, reason)``.

    ``reason`` is non-empty when no callable could be built (no route): the
    personas then return their ``no_llm`` status, which is an honest empty — not
    a degraded phase. The callable funnels through ``_guarded_chat_completion``
    so a persona call counts against the per-run ceiling like every other.

    ``max_completion_tokens`` (#3511) is the site's OWN output cap — the first
    reading passes one so its inventory's end is a DECISION, not the
    provider's default. ``None`` now falls to the shared ``PHASE_MAX_TOKENS``
    ceiling (#3658 item 36b): the measured doc_J re-run showed where an
    uncapped persona call lands — the strategist (2 calls on 2),
    ``coverage_review`` and ``cross_passage_consistency`` all stopped at
    exactly 4 096, the route's ingress default, and the strategist's two
    stops left the phase in ``parse_error``. ``PHASE_MAX_TOKENS=0`` omits the
    key entirely (the pre-fix wire form).

    ``response_format`` (#3600) is NOT spelled here: the ONE per-provider
    decision of #3096 owns it. All five personas ask for JSON in their
    prompts (the openai ``json_object`` mode requires the word in the
    messages), so the mode is what the prompt already asks for; on the
    anthropic endpoint the decision answers ``None`` — the key is then
    ABSENT, since ``response_format=None`` is a different request than no
    key. The decision is read once, where the route is resolved.
    ``json_answer=False`` (#4138) is for a call whose answer is prose: the
    JSON mode would refuse it, or bend it.
    """
    try:
        llm_client, model_id = _get_openai_client()
    except Exception as e:  # pragma: no cover - defensive
        return None, f"{type(e).__name__}: {e}"
    if llm_client is None:
        return None, "no LLM route resolved"

    sampling = sampling_kwargs(_resolve_llm_route()[1], dict(_get_determinism_params()))
    if max_completion_tokens:
        sampling = {**sampling, "max_completion_tokens": max_completion_tokens}
    elif _PHASE_MAX_TOKENS:
        # #3658 item 36b — a persona call without its OWN cap sent none at
        # all, and the measured doc_J re-run shows where that lands: the three
        # sites above stopped at exactly 4 096 (the route's ingress default)
        # and the strategist's two stops left the phase in parse_error. The
        # #3670 doctrine applies to this seam unchanged: the ONE shared
        # ceiling rides every call site that had none.
        sampling = {**sampling, "max_completion_tokens": _PHASE_MAX_TOKENS}

    # #3600 — the ONE decision (#3096), read from the endpoint the client was
    # built from. ``None`` means prompt-only JSON: the key is not sent.
    response_format, _base_url = resolved_json_response_format()
    if json_answer and response_format is not None:
        sampling = {**sampling, "response_format": response_format}

    async def _call(prompt: Any) -> str:
        response = await _guarded_chat_completion(
            llm_client,
            model=model_id,
            # #4138: a conversation goes through as it is, turn by turn.
            messages=(
                prompt
                if isinstance(prompt, list)
                else [{"role": "user", "content": prompt}]
            ),
            **sampling,
        )
        # #3658 item 36d — expose the call's OWN finish reason (and the cap it
        # spent) so the first reading can NAME a length stop in its record:
        # the signal is the envelope's finish_reason, never an inference from
        # the token count. Read on the callable by build_first_reading.
        try:
            _call.last_finish_reason = response.choices[0].finish_reason  # type: ignore[attr-defined]
        except Exception:  # pragma: no cover - defensive: an envelope without it
            _call.last_finish_reason = None  # type: ignore[attr-defined]
        _call.last_max_tokens = sampling.get("max_completion_tokens")  # type: ignore[attr-defined]
        return response.choices[0].message.content or ""

    logger.debug("%s persona: route resolved, model=%s", site, model_id)
    return _call, ""


async def _invoke_historical_context(
    input_text: str, context: Dict[str, Any]
) -> Dict[str, Any]:
    """Produce ``state.historical_context`` — the historian's read (#3377).

    Read downstream by the NL→KB translator (``nl_to_logic``), so the KB is
    built by a reader that knows what was at stake when the text was said.
    Every item is stamped ``basis="model_knowledge"`` by the producer: the
    render says so, and a historian sentence never reads as the text's own.
    """
    from argumentation_analysis.agents.core.context.historian import (
        build_historical_context,
    )

    state = context.get("_state_object") or context.get("unified_state")
    if state is None:
        return {"error": "No shared state available for the historian"}

    llm, reason = _build_persona_callable("historian")
    if llm is None:
        logger.info("Historian: %s — empty read.", reason)

    result = await build_historical_context(state, llm)
    payload = result.to_state()
    if result.status in ("llm_error", "parse_error"):
        detail = f"historian {result.status}: {result.error or 'unspecified error'}"
        payload["degraded"] = True
        payload["degraded_reason"] = detail
        log_error = getattr(state, "log_error", None)
        if callable(log_error):
            log_error("Historian", detail)
        logger.warning("Historian read failed loudly: %s", detail)
    return payload


async def _invoke_first_reading(
    input_text: str, context: Dict[str, Any]
) -> Dict[str, Any]:
    """Produce ``state.defining_moves`` — the document read once, whole (#3395).

    One call, on the same model, over the whole text when it fits: the reader
    the panel's M1 gap asked for, made a producer instead of an adversary.
    Every move's quote is verified against the text in memory by the producer;
    a quote the document does not carry is dropped and counted, so the payload
    can state what it lost.

    Consumed by (1) the per-argument unit selection, which prefers the units
    overlapping a move (``defining_move_spans``), and (2) the writers, which
    print the moves or state that the reading is missing
    (``first_reading_note``). Nothing here is a verdict: the lenses still
    decide.
    """
    from argumentation_analysis.agents.core.reading import build_first_reading

    state = context.get("_state_object") or context.get("unified_state")
    if state is None:
        return {"error": "No shared state available for the first reading"}

    # #3511 — the reading's OWN completion cap, not the extraction capacity
    # constant: the inventory's end is decided here, and the panel witness
    # reads ``finish_reason`` per document against it.
    llm, reason = _build_persona_callable(
        "first_reading", max_completion_tokens=_FIRST_READING_MAX_TOKENS or None
    )
    if llm is None:
        logger.info("FirstReading: %s — empty read.", reason)

    result = await build_first_reading(state, llm)
    payload = result.to_state()
    if result.status in ("llm_error", "parse_error"):
        detail = f"first_reading {result.status}: {result.error or 'unspecified error'}"
        # #3658 item 41c — the producer's cut reason survives the invoke's own
        # detail: a length-stopped parse_error names the cut (the i1207 record
        # read as a bare parse_error line, with the stop only in llm_usage).
        if result.degraded and result.degraded_reason:
            detail = f"{detail}; {result.degraded_reason}"
        payload["degraded"] = True
        payload["degraded_reason"] = detail
        log_error = getattr(state, "log_error", None)
        if callable(log_error):
            log_error("FirstReading", detail)
        logger.warning("First reading failed loudly: %s", detail)
    return payload


async def _invoke_cross_passage_consistency(
    input_text: str, context: Dict[str, Any]
) -> Dict[str, Any]:
    """Produce ``state.cross_passage_consistency`` (#3432 ask 6b).

    The KB is built from the FIRST READING's slots (thesis, mechanism,
    pillars), never from the opening's extracted units; the propositional
    reasoner decides whether two distant passages contradict one another,
    and the render reports the two quotes with their positions — or states
    that the check was not reached (#1941).
    """
    from argumentation_analysis.agents.core.reading import (
        build_cross_passage_consistency,
    )

    state = context.get("_state_object") or context.get("unified_state")
    if state is None:
        return {
            "status": "unreachable",
            "reason": "no_shared_state",
            "findings": [],
            "basis": "cross_passage_consistency",
        }

    llm, reason = _build_persona_callable("cross_passage_consistency")
    if llm is None:
        logger.info("CrossPassageConsistency: %s — check not reached.", reason)

    return await build_cross_passage_consistency(state, llm)


def _coverage_document_frame(item: Any, state: Any) -> Any:
    """#3492 ask 5 — the #3428 frame around the PASSAGE the review named.

    The walk reads the unit's provenance (offset, the verbatim passage a
    paraphrase restates) and gets the whole sentences before the passage
    (up to the frame's cap — #3741) and the sentence after, so the
    descent judges the passage AS STATED. ``None`` when the passage maps to no
    unit: the pre-#3428 prompt, byte for byte, rather than a frame guessed
    around a passage the run cannot place.
    """
    if state is None:
        return None
    unit_id = str(getattr(item, "unit_id", "") or "")
    if not unit_id:
        return None
    arguments = getattr(state, "identified_arguments", None)
    unit_text = arguments.get(unit_id) if isinstance(arguments, dict) else None
    if not isinstance(unit_text, str) or not unit_text.strip():
        # #3741 — an anchored unit (#3518) is not in ``identified_arguments``
        # either: its record carries the text AND the position, so the
        # passage still maps to a unit. No record ⇒ no frame, as before.
        record = anchored_unit_record(state, unit_id)
        unit_text = str(record.get("source_quote") or "") if record else ""
        if not unit_text.strip():
            return None
    return _document_frame_for_unit(state, unit_id, unit_text) or None


#: #3496 — the two classes whose arm can now be reached PER PASSAGE, and the
#: logic each one's arm consumes. ``inferential`` points at FOL, ``modal`` at
#: the modal handler: the same two arms the phases already run.
#: #3500/R1157 — the value handed to ``NLToLogicTranslator`` is the
#: TRANSLATOR's vocabulary ("fol"), never the bridge's "first_order": the
#: translator's prompt selection maps every out-of-vocabulary value onto the
#: MODAL system prompt, so "first_order" silently translated FOL passages
#: under the modal contract — 35/35 untranslatable on the replay. The bridge
#: keeps its own word where the bridge is called.
_COVERAGE_LENS_LOGIC: Dict[str, str] = {"modal": "modal", "fol": "fol"}


async def _coverage_translate_passage(
    quote: str,
    lens: str,
    *,
    shared_atoms: Optional[List[str]] = None,
    context_note: str = "",
) -> Dict[str, Any]:
    """One passage → the formula the class's arm consumes (#3496, #3500).

    Composes what the phases already use — ``NLToLogicTranslator`` — on a
    SINGLE passage instead of the stratified six-unit selection, UNDER the
    run's own vocabulary: the modal arm constrains its atoms to the KB's
    (``shared_atoms``, #1396's coherence lever), the FOL arm carries the run's
    signature in the system prompt (``context_note``). No verdict here: a
    translation that fails validation is NAMED, never coerced into a formula
    the solver would then "answer" (#1019).
    """
    logic_type = _COVERAGE_LENS_LOGIC[lens]
    from argumentation_analysis.services.nl_to_logic import NLToLogicTranslator

    translator = NLToLogicTranslator(max_retries=2, logic_type=logic_type)
    result = await translator.translate(
        quote,
        logic_type=logic_type,
        shared_atoms=shared_atoms,
        context_note=context_note,
    )
    formula = str(getattr(result, "formula", "") or "").strip()
    if not bool(getattr(result, "is_valid", False)) or not formula:
        reason = str(getattr(result, "validation_message", "") or "").strip()
        return {
            "status": "untranslatable",
            "reason": (reason or "no valid formula")[:200],
        }
    return {"status": "translated", "formula": formula, "logic_type": logic_type}


def _coverage_run_kb_formulas(state: Any, logic_type: str) -> List[str]:
    """The run's OWN valid formulas of that logic — the phase's KB (#3496, #3500).

    Read where the phases RECORD it: ``fol_analysis_results[*].formulas`` and
    ``modal_analysis_results[*].formulas`` — on the 10 recorded panel states
    these carry the 93 FOL and 52 modal formulas (9/10 states each), while
    ``nl_to_logic_translations`` is propositional only (52/52). The
    translations list stays a source: it is a recorded formula of that logic
    when it carries one. The passage-level arm composes the run's own material
    instead of translating the document a second time, and a formula the run
    itself rejected (``is_valid is False`` where the entry carries it) never
    enters the KB it contradicts.
    """
    formulas: List[str] = []
    seen: Dict[str, None] = {}
    results_field = (
        "modal_analysis_results" if logic_type == "modal" else "fol_analysis_results"
    )
    results = getattr(state, results_field, None)
    if isinstance(results, (list, tuple)):
        for entry in results:
            if not isinstance(entry, dict):
                continue
            if entry.get("is_valid") is False:
                continue
            # R1157 — only what the run DECIDED enters the KB: an entry whose
            # own recorded verdict is None ("Constant … has not been
            # declared") carried its refusal into the whole concatenated base
            # — 9/9 FOL states rendered undecided. An entry that records no
            # verdict key (the modal shape) stays: its own probe decides.
            if "consistent" in entry and not isinstance(entry["consistent"], bool):
                continue
            entry_formulas = entry.get("formulas")
            if not isinstance(entry_formulas, (list, tuple)):
                continue
            for formula in entry_formulas:
                text = str(formula or "").strip()
                if text:
                    seen.setdefault(text, None)
    translations = getattr(state, "nl_to_logic_translations", None)
    if isinstance(translations, list):
        wanted = "modal" if logic_type == "modal" else "first_order"
        for entry in translations:
            if not isinstance(entry, dict):
                continue
            kind = str(entry.get("logic_type") or "").strip().lower()
            if kind in ("fol", "first_order"):
                kind = "first_order"
            if kind != wanted:
                continue
            if entry.get("is_valid") is False:
                continue
            formula = str(entry.get("formula") or "").strip()
            if formula:
                seen.setdefault(formula, None)
    formulas = list(seen)
    return formulas


def _coverage_modal_atoms(formulas: List[str]) -> List[str]:
    """The atoms of modal formulas under ``build_modal_kb``'s normalisation.

    The declarations the KB builder emits are one ``type(atom)`` per atom, in
    first-seen order — so the declarations ARE the atom inventory, under the
    same normalisation the solver probe applies (#3500).
    """
    from argumentation_analysis.agents.core.logic.modal_kb_identifier_normalizer import (
        build_modal_kb,
    )

    declarations, _renamed = build_modal_kb(list(formulas))
    prefix = "type("
    return [d[len(prefix) : -1] for d in declarations if d.startswith(prefix)]


def _coverage_fol_signature_note(state: Any) -> str:
    """The run's FOL signature, said to the translator (#3500).

    ``fol_shared_signature`` carries the sorts, predicates and constants the
    run's own FOL pass extracted. Without them in the prompt, the passage's
    formula invents its own vocabulary and shares no symbol with the KB —
    under which « does not contradict » holds by construction. Empty when the
    run carries no signature: the prompt stays byte for byte.
    """
    signature = getattr(state, "fol_shared_signature", None)
    if not isinstance(signature, dict) or not signature:
        return ""
    predicates: Set[str] = set()
    constants: Set[str] = set()
    for data in signature.values():
        if not isinstance(data, dict):
            continue
        preds = data.get("predicates")
        if isinstance(preds, dict):
            predicates.update(str(name) for name in preds if name)
        raw = data.get("constants_raw")
        if isinstance(raw, dict):
            constants.update(str(name) for name in raw if name)
        sorts = data.get("sorts")
        if isinstance(sorts, dict):
            for members in sorts.values():
                if isinstance(members, (list, tuple)):
                    constants.update(str(name) for name in members if name)
    if not predicates and not constants:
        return ""
    parts: List[str] = []
    if predicates:
        parts.append("prédicats : " + ", ".join(sorted(predicates)[:24]))
    if constants:
        parts.append("constantes : " + ", ".join(sorted(constants)[:24]))
    return (
        "Signature FOL du run — réutilise ces symboles quand le passage en "
        "parle, pour que la formule partage le vocabulaire de la base ("
        + " ; ".join(parts)
        + ")."
    )


def _coverage_fol_symbols(formulas: List[str]) -> Set[str]:
    """The declared predicates and constants of FOL formulas, one normalisation.

    ``extract_fol_metadata`` is the phases' own extractor and the ONE function
    that renames (#2468: no call site reads the renaming maps); its declared
    ``predicates`` and ``constants`` are the vocabulary the formulas use under
    that normalisation (#3500). Deterministic per surface name, so the same
    symbol on both sides of the count lands on the same declared name.
    """
    from argumentation_analysis.agents.core.logic.fol_logic_agent import (
        FOLLogicAgent,
    )

    meta = FOLLogicAgent.extract_fol_metadata(
        [FOLLogicAgent.unicode_to_ascii_fol(f) for f in formulas]
    )
    names: Set[str] = set()
    predicates = meta.get("predicates")
    if isinstance(predicates, dict):
        names.update(str(name) for name in predicates if name)
    constants = meta.get("constants")
    if isinstance(constants, (set, frozenset, list, tuple)):
        names.update(str(name) for name in constants if name)
    return names


async def _coverage_check_logic_kb(formulas: List[str], lens: str) -> Dict[str, Any]:
    """The run's own consistency probe on the passage plus its KB (#3496).

    The modal arm builds its KB with ``build_modal_kb`` (the legaliser #2471
    gave the modal paths) and probes ``ModalHandler.is_modal_kb_consistent``;
    the FOL arm pairs the signature ``extract_fol_metadata`` derives with
    ``TweetyBridge.check_consistency`` — the two routes the phases themselves
    take, composed rather than forked.

    The verdict is the solver's and stays tri-state: ``None`` is "undecided",
    never a fabricated ``True`` (#1019).
    """
    if lens == "modal":
        from argumentation_analysis.agents.core.logic.modal_handler import (
            ModalHandler,
        )
        from argumentation_analysis.agents.core.logic.modal_kb_identifier_normalizer import (
            build_modal_kb,
        )
        from argumentation_analysis.agents.core.logic.tweety_initializer import (
            TweetyInitializer,
        )

        declarations, kb_formulas = build_modal_kb(list(formulas))
        belief_set = "\n".join(declarations + kb_formulas)
        from argumentation_analysis.agents.core.logic.tweety_bridge import (
            TweetyBridge,
        )

        # The pipeline usually arrives with the JVM already up (the FOL arm
        # built a bridge before this pass). The coverage pass may be the FIRST
        # Tweety caller on a short run, so the bridge is constructed here —
        # that is what starts the JVM (#1219: ``TweetyInitializer()`` alone
        # leaves the modal parser None, and ``ModalHandler`` cannot be built).
        TweetyBridge()
        initializer = TweetyInitializer()  # type: ignore[no-untyped-call]
        initializer.initialize_modal_components()  # type: ignore[no-untyped-call]
        handler = ModalHandler(initializer_instance=initializer)
        verdict, message = await asyncio.to_thread(
            handler.is_modal_kb_consistent, belief_set
        )
    else:
        from argumentation_analysis.agents.core.logic.fol_logic_agent import (
            FOLLogicAgent,
        )
        from argumentation_analysis.agents.core.logic.tweety_bridge import (
            TweetyBridge,
        )

        meta = FOLLogicAgent.extract_fol_metadata(
            [FOLLogicAgent.unicode_to_ascii_fol(f) for f in formulas]
        )
        belief_set = "\n".join(meta["signature_lines"] + [""] + meta["formulas"])
        bridge = TweetyBridge()
        verdict, message = await asyncio.to_thread(
            bridge.check_consistency, belief_set, "first_order"
        )
    return {"consistent": verdict, "message": str(message or "")[:300]}


async def _coverage_run_logic_lens(item: Any, state: Any, lens: str) -> Dict[str, Any]:
    """A modal or inferential passage gets a solver answer (#3496).

    The question this arm can answer honestly is the one a passage-level
    consistency probe asks: does the passage, translated, CONTRADICT the run's
    own KB of that logic? A passage alone cannot be contradicted, so an empty
    run KB is a NAMED absence — never the vacuous "consistent" a KB of one
    formula would return. It does NOT answer entailment: no conclusion formula
    is translated, and the note says so rather than borrowing the FOL arm's
    prestige for a verdict it did not compute.
    """
    logic_type = _COVERAGE_LENS_LOGIC[lens]
    run_kb = _coverage_run_kb_formulas(state, logic_type)
    if not run_kb:
        return {
            "lens": lens,
            "status": "lens_no_finding",
            "reason": (
                f"{logic_type}: the run translated no formula of this logic — "
                "a passage alone cannot be contradicted"
            ),
        }
    # R1157 — the KB-alone control, BEFORE any passage verdict: a base
    # inconsistent on its own (one panel state: 26 formulas, recorded False)
    # makes every passage "contradict" by construction, and an undecided base
    # answers nothing. Both are named absences, and the passage is not even
    # translated.
    try:
        kb_alone_check = await _coverage_check_logic_kb(list(run_kb), lens)
    except Exception as e:  # pragma: no cover - JVM/solver failures
        return {
            "lens": lens,
            "status": "lens_error",
            "reason": f"{type(e).__name__}: {e}",
        }
    kb_alone_verdict = kb_alone_check.get("consistent")
    if kb_alone_verdict is False:
        return {
            "lens": lens,
            "status": "lens_no_finding",
            "reason": (
                f"{logic_type}: the run's base is already inconsistent on "
                "its own — no passage can readably contradict it"
            ),
            "kb_alone": "inconsistent",
        }
    if kb_alone_verdict is None:
        return {
            "lens": lens,
            "status": "lens_no_finding",
            "reason": (
                f"{logic_type}: the run's base is undecided on its own — no "
                "consistency verdict can be read"
            ),
            "kb_alone": "undecided",
        }
    # #3500 — the passage is translated UNDER the run's vocabulary, so the
    # formula it yields can actually meet the KB's symbols.
    shared_atoms: Optional[List[str]] = None
    context_note = ""
    if logic_type == "modal":
        shared_atoms = _coverage_modal_atoms(run_kb)
    else:
        context_note = _coverage_fol_signature_note(state)
    try:
        translation = await _coverage_translate_passage(
            str(getattr(item, "quote", "")),
            lens,
            shared_atoms=shared_atoms,
            context_note=context_note,
        )
    except Exception as e:  # pragma: no cover - provider failures
        return {
            "lens": lens,
            "status": "lens_error",
            "reason": f"{type(e).__name__}: {e}",
        }
    if translation.get("status") != "translated":
        return {
            "lens": lens,
            "status": "lens_no_finding",
            "reason": f"passage untranslatable: {translation.get('reason')}",
            "untranslatable": True,
        }
    passage_formula = str(translation["formula"])
    from argumentation_analysis.services.nl_to_logic import TranslationResult

    # R1158 — the translator's FOL contract is a JOINED string ("; ".join):
    # a passage can carry several statements. The shared-symbol count and the
    # probe both read the SPLIT list, never the whole string as one formula
    # (7/7 multi-formula translations were refused by the parser as one).
    passage_formulas = TranslationResult.split_formulas(passage_formula)
    if logic_type == "modal":
        kb_symbols = set(_coverage_modal_atoms(run_kb))
        passage_symbols = set(_coverage_modal_atoms(passage_formulas))
    else:
        kb_symbols = _coverage_fol_symbols(run_kb)
        passage_symbols = _coverage_fol_symbols(passage_formulas)
    shared = len(kb_symbols & passage_symbols)
    if shared == 0:
        # #3500 — a formula with no symbol in common with the KB cannot
        # contradict it: the solver's « consistent » would hold by
        # construction. That is a named absence, never a verdict, and the
        # solver is not asked a vacuous question.
        return {
            "lens": lens,
            "status": "lens_no_finding",
            "reason": (
                f"{logic_type}: the passage shares no symbol with the run's "
                "base, so no consistency verdict can be read"
            ),
            "formula": passage_formula,
            "shared_symbols": 0,
            "no_shared_symbols": True,
        }
    try:
        check = await _coverage_check_logic_kb(run_kb + passage_formulas, lens)
    except Exception as e:  # pragma: no cover - JVM/solver failures
        return {
            "lens": lens,
            "status": "lens_error",
            "reason": f"{type(e).__name__}: {e}",
        }
    consistent = check.get("consistent")
    check_message = str(check.get("message") or "")
    if consistent is None and check_message.startswith("Degraded:"):
        # R1158 — a REFUSAL of the run's route is not a verdict: the parser
        # rejected the belief base, or the reasoner is absent (#1634's
        # contract — no structured signal at the handler, the prefix is the
        # only one, pinned by a witness). Never `answered`: the message stays
        # in the finding as its trace, the note says in French what happened,
        # and « verdict indécis » stays reserved to a solver that RAN.
        return {
            "lens": lens,
            "status": "lens_no_finding",
            "reason": (
                f"{logic_type}: the consistency route refused to answer — "
                "a solver did not decide"
            ),
            "route_error": True,
            "formula": passage_formula,
            "message": check_message,
        }
    if consistent is False:
        verdict = "contradicts_run_kb"
    elif consistent is True:
        verdict = "consistent_with_run_kb"
    else:
        verdict = "undecided"
    return {
        "lens": lens,
        "status": "answered",
        "logic_type": logic_type,
        "formula": passage_formula,
        "consistent": consistent,
        "verdict": verdict,
        "shared_symbols": shared,
        "message": str(check.get("message") or ""),
    }


async def _coverage_route_to_lens(item: Any, state: Any = None) -> Dict[str, Any]:
    """Run the lens an item's class points at, on the passage it named (#3492).

    Three arms today: the fallacy descent has the walk the per-argument pass
    and the #3326 winner reading already share (``_walk_single_fallacy_unit``);
    the modal and FOL arms reach the passage through the entry points #3496
    added (``_coverage_run_logic_lens``), which translate ONE passage and probe
    it against the run's own KB of that logic. A lens with no passage-level
    entry point stays a named absence — never a verdict nothing computed
    (#1019).

    ``state`` is what the #3428 frame needs (the unit's provenance: offset and
    the verbatim passage a paraphrase restates). The walk then reads the
    document AROUND the named passage, not the bare quote — the coordinator's
    reprise ask 5. No state ⇒ ``document_frame=None`` and the pre-#3428
    prompts byte for byte.
    """
    lens = getattr(item, "lens", "")
    if lens in _COVERAGE_LENS_LOGIC:
        # #3496 — the modal and FOL arms now have passage-level entry points;
        # the named absence they used to record is closed here.
        return await _coverage_run_logic_lens(item, state, lens)
    if lens != "fallacy_descent":
        return {
            "status": "lens_not_wired",
            "reason": f"{lens or '?'}: no passage-level entry point for this lens",
        }
    taxonomy_path = os.path.join(
        os.path.dirname(os.path.dirname(__file__)),
        "data",
        "argumentum_fallacies_taxonomy.csv",
    )
    if not os.path.isfile(taxonomy_path):
        return {"status": "lens_not_wired", "reason": "taxonomy file not found"}
    try:
        from argumentation_analysis.core.llm_service import create_llm_service

        service = create_llm_service(
            service_id="coverage_review_route", force_authentic=True
        )
    except Exception as e:  # pragma: no cover - provider construction
        return {"status": "lens_error", "reason": f"{type(e).__name__}: {e}"}
    finding = await _walk_single_fallacy_unit(
        str(getattr(item, "quote", "")),
        str(getattr(item, "unit_id", "")),
        service,
        taxonomy_path,
        document_frame=_coverage_document_frame(item, state),
        # #3747 — the passage's unit carries its stated author like any
        # walked unit. Handed, not folded: this route files no coverage
        # record, so a disagreement here reaches the fallacy's own field
        # (the door derives it) and no count.
        stated_author=_stated_author_for_unit(
            state, str(getattr(item, "unit_id", "") or "")
        ),
    )
    if not isinstance(finding, dict):
        return {"status": "lens_no_finding", "reason": "walk returned no dict"}
    if finding.get("error") or finding.get("timed_out"):
        return {
            "status": "lens_error",
            "reason": str(finding.get("error") or "timeout"),
        }
    return {"status": "answered", "fallacies": finding.get("fallacies") or []}


async def _invoke_coverage_review(
    input_text: str, context: Dict[str, Any]
) -> Dict[str, Any]:
    """Produce ``state.coverage_review`` (#3492).

    After the deep phases, ONE whole-document pass reads the document with the
    first reading's own window (``FIRST_READING_WINDOW = 0``) and is given the
    coverage map PER CLASS — the replay of v1's selection on the recorded c4b
    states showed its 24-candidate sample could not reach any of the three
    anchors. It names at most three supports or qualifiers of the thesis whose
    OWN question's lens did not read them, each with a quote verified against
    ``raw_text``. Each is routed to the lens its class points at, with the
    #3428 frame around the passage; a lens with no passage-level entry point is
    a named absence.
    """
    from argumentation_analysis.agents.core.reading import extract_coverage_review

    state = context.get("_state_object") or context.get("unified_state")
    if state is None:
        return {
            "status": "unreachable",
            "reason": "no_shared_state",
            "items": [],
            "basis": "coverage_review",
        }

    llm, reason = _build_persona_callable("coverage_review")
    if llm is None:
        logger.info("CoverageReview: %s — review not reached.", reason)

    async def _route(item: Any) -> Dict[str, Any]:
        return await _coverage_route_to_lens(item, state)

    return await extract_coverage_review(
        state=state, llm_callable=llm, dispatcher=_route
    )


async def _invoke_read_first(
    input_text: str, context: Dict[str, Any]
) -> Dict[str, Any]:
    """Produce ``state.read_first``: what a reader must be warned about (#4138).

    Off unless the run was set to it (``read_first_armed``, resolved once at
    pipeline setup). Two turns of one conversation over the whole document: a
    free analysis with its own output cap, then at most six passages. Printed
    before Act I by the renderers; no act reads it, and the per-argument
    fallacy lens seats its passages first.
    """
    from argumentation_analysis.agents.core.reading.read_first import (
        FREE_READING_MAX_TOKENS,
        READ_FIRST_ON,
        ReadFirst,
        build_read_first,
    )

    state = context.get("_state_object") or context.get("unified_state")
    if state is None or getattr(state, "read_first_armed", "") != READ_FIRST_ON:
        return ReadFirst(status="off").to_state()

    free_reading, reason = _build_persona_callable(
        "read_first", max_completion_tokens=FREE_READING_MAX_TOKENS, json_answer=False
    )
    listing, _ = _build_persona_callable("read_first")
    if free_reading is None:
        logger.info("ReadFirst: %s, no section.", reason)

    result = await build_read_first(
        str(getattr(state, "raw_text", "") or ""), free_reading, listing
    )
    payload = result.to_state()
    if result.status in ("llm_error", "parse_error"):
        detail = f"read_first {result.status}: {result.reason or 'unspecified error'}"
        payload["degraded"] = True
        payload["degraded_reason"] = detail
        log_error = getattr(state, "log_error", None)
        if callable(log_error):
            log_error("ReadFirst", detail)
        logger.warning("Read-first pass failed loudly: %s", detail)
    return payload


async def _invoke_strategic_read(
    input_text: str, context: Dict[str, Any]
) -> Dict[str, Any]:
    """Produce ``state.strategic_read`` — the strategist's read (#3377).

    The model states the configuration (players, options, full rankings); the
    governance engine computes the outcome and the manipulability
    (``game``). Consumed by ``act1_framing``, which no longer derives a
    game-theoretic read of its own: the read now exists before the act, and a
    downstream phase orients on it.
    """
    from argumentation_analysis.agents.core.context.strategist import (
        build_strategic_read,
    )

    state = context.get("_state_object") or context.get("unified_state")
    if state is None:
        return {"error": "No shared state available for the strategist"}

    llm, reason = _build_persona_callable("strategist")
    if llm is None:
        logger.info("Strategist: %s — empty read, no computation.", reason)

    result = await build_strategic_read(state, llm)
    payload = result.to_state()
    if result.status in ("llm_error", "parse_error"):
        detail = f"strategist {result.status}: {result.error or 'unspecified error'}"
        payload["degraded"] = True
        payload["degraded_reason"] = detail
        log_error = getattr(state, "log_error", None)
        if callable(log_error):
            log_error("Strategist", detail)
        logger.warning("Strategist read failed loudly: %s", detail)
    return payload


#: #3556 — the check of a state that is being asked right now, by ``id(state)``.
_SPEAKER_PARTY_RUNNING: Dict[int, "asyncio.Task[Dict[str, Any]]"] = {}


async def _speaker_party_checked(state: Any) -> Optional[Dict[str, Any]]:
    """#3556 — the document check, asked once and awaited by every reader.

    ``None`` when the arm is off. Act I used to be the only section that ran
    it, and the others read what it left on the state. In the main workflow Act
    I is several levels upstream; in the replay of the acts the synthesis starts
    beside Act I, and wrote « inferred, never verified » on a name the check
    was still locating. The first section that needs the answer asks for it,
    the others wait for the same answer: one call per document, one text.

    The call is a task of its own: a section cancelled by its time limit does
    not take away the answer the others are waiting for.
    """
    if getattr(state, "speaker_party_check_armed", "") != "on":
        return None
    checked = getattr(state, "speaker_party_check", None)
    if isinstance(checked, dict) and checked:
        if checked.get("status") != "in_progress":
            return checked
    running = _SPEAKER_PARTY_RUNNING.get(id(state))
    if running is None:

        async def _ask() -> Dict[str, Any]:
            from argumentation_analysis.agents.core.context.speaker_party_check import (
                CHECK_MAX_TOKENS,
                check_document,
            )

            check_llm, _reason = _build_persona_callable(
                "speaker_party_check", max_completion_tokens=CHECK_MAX_TOKENS
            )
            try:
                answer = await asyncio.wait_for(
                    check_document(state, check_llm), timeout=scaled(180.0)
                )
            except asyncio.TimeoutError:
                answer = {"status": "timeout"}
            state.speaker_party_check = answer
            logger.info("Speaker/party check status=%s", answer.get("status"))
            return answer

        state.speaker_party_check = {"status": "in_progress"}
        running = asyncio.create_task(_ask())
        key = id(state)
        _SPEAKER_PARTY_RUNNING[key] = running
        running.add_done_callback(lambda _task: _SPEAKER_PARTY_RUNNING.pop(key, None))
    return await asyncio.shield(running)


async def _invoke_act1_framing(
    input_text: str, context: Dict[str, Any]
) -> Dict[str, Any]:
    """Invoke the Acte I framing generator (Epic #1134 / R2 #1136).

    Builds the deterministic framing evidence (metadata + enjeux + derived
    spectrum + game-theoretic read), then conducts the narrative via the LLM
    (fail-loud, no template — #1108/#405). The result populates
    ``state.act1_framing``, the key the R6 renderer consumes for
    ``RestitutionActs.act1_framing``.

    Mirrors ``_invoke_act2_narrative``: the LLM is resolved into an async
    callable from a kernel + default service. Absent service → fail-loud
    unavailable (anti-pendule #1019/#369).
    """
    from argumentation_analysis.reporting.restitution.opening_check import (
        checked_act,
    )
    from argumentation_analysis.reporting.restitution.act1_framing_plugin import (
        Act1Result,
        build_act1_framing,
    )
    from argumentation_analysis.core.shared_state import UnifiedAnalysisState
    from argumentation_analysis.orchestration.state_writers import (
        CAPABILITY_STATE_WRITERS,
    )

    state = context.get("_state_object") or context.get("unified_state")
    if not isinstance(state, UnifiedAnalysisState):
        # #2850 lot 6 — unseeded (was input_text[:200], lot-5-measured
        # constructor ballast): no consumer reads the seeded head's content;
        # the anchor find turned it into wrong offset claims and Act II's
        # source_length misdocumented the document. The reconstruction never
        # knew the document — empty raw_text is the honest value.
        state = UnifiedAnalysisState("")
        populated = 0
        for key, value in context.items():
            if key.startswith("phase_") and key.endswith("_output"):
                cap = key[len("phase_") : -len("_output")]
                writer = CAPABILITY_STATE_WRITERS.get(cap)
                if writer and isinstance(value, dict):
                    try:
                        writer(value, state, context)
                        populated += 1
                    except Exception:
                        logger.warning(
                            "State writer for '%s' failed during Acte I "
                            "reconstruction",
                            cap,
                            exc_info=True,
                        )
        logger.info(
            "Acte I: no UnifiedAnalysisState in context, reconstructed from "
            "%d phase outputs",
            populated,
        )

    llm_service_id: Optional[str] = None
    kernel: Any = None
    try:
        from semantic_kernel import Kernel

        kernel = Kernel()
        try:
            from argumentation_analysis.core.llm_service import create_llm_service

            llm = create_llm_service(service_id="default")
            if llm:
                kernel.add_service(llm)
                llm_service_id = "default"
        except Exception:
            llm_service_id = None
    except Exception:
        llm_service_id = None

    # #3936 item 4 — the settlings of a settled cap-spelling refusal, one per
    # act invocation: the calls this act makes share it, and a spelling that
    # was refused once is the one the next call starts on.
    flipped: Dict[str, Any] = {}

    async def _llm(prompt: str) -> str:
        if not llm_service_id or kernel is None:
            return ""
        settings = _with_phase_max_tokens(
            kernel.get_prompt_execution_settings_from_service_id(llm_service_id),
            cap=_ACT_MAX_TOKENS,
        )
        settings = pin_settled_cap_spelling(settings, flipped)

        async def _ask(settings_obj: Any) -> Any:
            return await kernel.invoke_prompt(
                function_name="act1_framing_conducted",
                plugin_name="restitution",
                prompt=prompt,
                settings=settings_obj,
            )

        # A model that refuses the cap's SPELLING is retried once, per call
        # (#3936): before this, the 400 travelled out and the act's own
        # handler read it as a mute model.
        result = await call_with_cap_refusal(
            _ask,
            settings,
            label="act1_framing_conducted",
            logger=logger,
            flipped=flipped,
        )
        # #3658 item 46a - Acte I records its OWN finish reason, so a
        # length stop names the cut instead of reading as a mute model.
        _expose_finish_reason(_llm, result, settings)
        return str(result) if result else ""

    # The check and its source passages are retained for cycle audit.
    checked = await _speaker_party_checked(state)
    speaker_party_status = str(checked.get("status") or "unknown") if checked else ""
    result: Act1Result = await build_act1_framing(
        state,
        llm_callable=_llm if llm_service_id else None,
        **({"speaker_party_check": checked} if checked else {}),
    )

    gate_band = result.gate_verdict.band if result.gate_verdict is not None else None
    if result.status != "woven":
        logger.warning(
            "Acte I framing status=%s (fail-loud). llm_service_id=%s.",
            result.status,
            llm_service_id,
        )

    return {
        "act1_framing": await checked_act(
            state, "act1_framing", result.narrative, _opening_asker
        ),
        "status": result.status,
        "gate_band": gate_band,
        "degraded": bool(result.degraded),
        "degraded_reasons": dict(result.degraded),
        # #1914 — the interpretive question the framing closed on; the act1
        # state writer persists it onto the state for Acte III to read.
        "interpretive_question": result.interpretive_question,
        # #3432 (ask 3) — the points the framing announced as needing to be
        # settled; the same writer persists them so Acte III can close each one.
        "announced_checks": list(result.announced_checks),
        **(
            {"speaker_party_check_status": speaker_party_status}
            if speaker_party_status
            else {}
        ),
    }


async def _invoke_act3_conclusion(
    input_text: str, context: Dict[str, Any]
) -> Dict[str, Any]:
    """Invoke the Acte III conclusion generator (Epic #1134 / R4 #1138).

    Builds the deterministic conclusion evidence (gated verdict band + balanced
    appréciations + actionable que-faire: counters / structuring weak points /
    game-theoretic what-next), then conducts it via the LLM (fail-loud, no
    template — #1108/#405). Gated on G1–G4 (#1008 §3). The result populates
    ``state.act3_conclusion``, the key the R6 renderer consumes for
    ``RestitutionActs.act3_conclusion``.

    Mirrors ``_invoke_act2_narrative`` / ``_invoke_act1_framing``: the LLM is
    resolved into an async callable from a kernel + default service (FB-32
    idiom). Absent service → fail-loud unavailable (anti-pendule #1019/#369).
    """
    from argumentation_analysis.reporting.restitution.opening_check import (
        checked_act,
    )
    from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
        Act3Result,
        build_act3_conclusion,
    )
    from argumentation_analysis.core.shared_state import UnifiedAnalysisState
    from argumentation_analysis.orchestration.state_writers import (
        CAPABILITY_STATE_WRITERS,
    )

    state = context.get("_state_object") or context.get("unified_state")
    if not isinstance(state, UnifiedAnalysisState):
        # #2850 lot 6 — unseeded (was input_text[:200], lot-5-measured
        # constructor ballast): no consumer reads the seeded head's content;
        # the anchor find turned it into wrong offset claims and Act II's
        # source_length misdocumented the document. The reconstruction never
        # knew the document — empty raw_text is the honest value.
        state = UnifiedAnalysisState("")
        populated = 0
        for key, value in context.items():
            if key.startswith("phase_") and key.endswith("_output"):
                cap = key[len("phase_") : -len("_output")]
                writer = CAPABILITY_STATE_WRITERS.get(cap)
                if writer and isinstance(value, dict):
                    try:
                        writer(value, state, context)
                        populated += 1
                    except Exception:
                        logger.warning(
                            "State writer for '%s' failed during Acte III "
                            "reconstruction",
                            cap,
                            exc_info=True,
                        )
        logger.info(
            "Acte III: no UnifiedAnalysisState in context, reconstructed from "
            "%d phase outputs",
            populated,
        )

    llm_service_id: Optional[str] = None
    kernel: Any = None
    try:
        from semantic_kernel import Kernel

        kernel = Kernel()
        try:
            from argumentation_analysis.core.llm_service import create_llm_service

            llm = create_llm_service(service_id="default")
            if llm:
                kernel.add_service(llm)
                llm_service_id = "default"
        except Exception:
            llm_service_id = None
    except Exception:
        llm_service_id = None

    # #3936 item 4 — the settlings of a settled cap-spelling refusal, one per
    # act invocation: the calls this act makes share it, and a spelling that
    # was refused once is the one the next call starts on.
    flipped: Dict[str, Any] = {}

    async def _llm(prompt: str) -> str:
        if not llm_service_id or kernel is None:
            return ""
        settings = _with_phase_max_tokens(
            kernel.get_prompt_execution_settings_from_service_id(llm_service_id),
            cap=_ACT_MAX_TOKENS,
        )
        settings = pin_settled_cap_spelling(settings, flipped)

        async def _ask(settings_obj: Any) -> Any:
            return await kernel.invoke_prompt(
                function_name="act3_conclusion_conducted",
                plugin_name="restitution",
                prompt=prompt,
                settings=settings_obj,
            )

        # A model that refuses the cap's SPELLING is retried once, per call
        # (#3936): before this, the 400 travelled out and the act's own
        # handler read it as a mute model.
        result = await call_with_cap_refusal(
            _ask,
            settings,
            label="act3_conclusion_conducted",
            logger=logger,
            flipped=flipped,
        )
        # #3658 item 46a - Acte III records its OWN finish reason, so a
        # length stop names the cut instead of reading as a mute model.
        _expose_finish_reason(_llm, result, settings)
        return str(result) if result else ""

    # #3748 — the personas' blind spots are read against the whole document
    # before the act prints them. Here, not in the persona phases: their 180 s
    # belong to the read itself, and a re-draw of the acts on a recorded state
    # then runs the check too. The check is bounded and never raises; whatever
    # it could not read stays as the persona wrote it.
    from argumentation_analysis.agents.core.context.blind_spot_check import (
        CHECK_MAX_TOKENS,
        blind_spot_check_armed,
        run_blind_spot_check,
    )

    if blind_spot_check_armed(state):
        check_llm, _reason = _build_persona_callable(
            "blind_spot_check", max_completion_tokens=CHECK_MAX_TOKENS
        )
        checked = {"blind_spot_checks": await run_blind_spot_check(state, check_llm)}
    else:
        checked = {}

    await _speaker_party_checked(state)
    result: Act3Result = await build_act3_conclusion(
        state, llm_callable=_llm if llm_service_id else None
    )

    gate_band = result.gate_verdict.band if result.gate_verdict is not None else None
    if result.status != "woven":
        logger.warning(
            "Acte III conclusion status=%s (fail-loud). llm_service_id=%s.",
            result.status,
            llm_service_id,
        )

    return {
        "act3_conclusion": await checked_act(
            state, "act3_conclusion", result.narrative, _opening_asker
        ),
        "status": result.status,
        "gate_band": gate_band,
        "degraded": bool(result.degraded),
        "degraded_reasons": dict(result.degraded),
        **checked,
    }


def _count_referenced_fields(state: Any) -> int:
    """Count how many state fields have data (used as references in narrative)."""
    count = 0
    for field_name in [
        "argument_quality_scores",
        "identified_fallacies",
        "neural_fallacy_scores",
        "counter_arguments",
        "jtms_beliefs",
        "jtms_retraction_chain",
        "atms_contexts",
        "dung_frameworks",
        "fol_analysis_results",
        "propositional_analysis_results",
        "modal_analysis_results",
    ]:
        val = getattr(state, field_name, None)
        if val and (isinstance(val, (list, dict)) and len(val) > 0):
            count += 1
    return count


# --- State writers: map capability → (output, state, ctx) → None ---
# Each writer extracts relevant data from phase output and writes to
# UnifiedAnalysisState via its typed add_*() methods.
# Writers are defensive: guard with isinstance checks and .get() everywhere.


# ---------------------------------------------------------------------------
# TextToKB / KBToTweety / TweetyInterpretation invoke callables (#506)
# ---------------------------------------------------------------------------


async def _invoke_text_to_kb(
    input_text: str, context: Dict[str, Any]
) -> Dict[str, Any]:
    """Extract a knowledge base from NL text via TextToKBPlugin (#474).

    Uses extract_kb for structured extraction (arguments, beliefs, FOL signature).
    extract_kb is heuristic: no LLM is called on this path (each argument
    carries confidence 0.3), so there is no LLM-unavailable fallback either.
    An LLM reaches the plugin only when an SK agent calls extract_kb as a
    kernel function.
    """
    if not input_text or not input_text.strip():
        return {"error": "empty input", "arguments": [], "belief_candidates": []}

    try:
        from argumentation_analysis.plugins.text_to_kb_plugin import TextToKBPlugin

        # #4093 — the arm that places the units' borders, resolved at setup.
        # A direct call carries no such key: the plugin reads the environment.
        plugin = TextToKBPlugin(unit_cut=(context or {}).get("unit_cut"))
        result_json = await plugin.extract_kb(input_text, target_logic="fol")
        result = (
            json.loads(result_json) if isinstance(result_json, str) else result_json
        )

        arguments = result.get("arguments", [])
        belief_candidates = result.get("belief_candidates", [])
        fol_signature = result.get("fol_signature")

        return {
            "arguments": arguments,
            "belief_candidates": belief_candidates,
            "fol_signature": fol_signature,
            "count": result.get("count", len(arguments)),
            "source_length": len(input_text),
        }
    except Exception as e:
        logger.warning(f"TextToKB extraction failed: {e}")
        return {"error": str(e), "arguments": [], "belief_candidates": []}


async def _invoke_kb_to_tweety(
    input_text: str, context: Dict[str, Any]
) -> Dict[str, Any]:
    """Translate KB entries to Tweety formulas via KBToTweetyPlugin (#475, #1643).

    Reads upstream text_to_kb output from ``context["phase_text_to_kb_output"]``
    and translates each belief candidate into a Tweety-compatible formula.

    Three defects repaired (#1643, R761):
    1. The function previously never read ``context`` — it parsed ``input_text``
       (raw prose) as JSON, which always failed silently and dropped the upstream
       KB output that was sitting in context.
    2. Phantom key: it read ``"results"`` while the plugin writes ``"translations"``
       (kb_to_tweety_plugin.py:328-333) — formulas was always [].
    3. The Dung/ASPIC methods return ``{"error": ...}`` (a non-empty dict, hence
       truthy) on bad input. ``if dung_result:`` passed that error dict through
       and stored it under ``dung_framework`` / ``aspic_system`` — same family as
       #1634 (an error serialized in the domain vocabulary).

    Anti-pendule #1643: correcting only one of these three is a false-fix —
    the entry remains prose, ``json.loads`` still raises, and the phantom key
    is still absent. They are fixed together or not at all.
    """
    if not input_text or not input_text.strip():
        return {"error": "empty input", "formulas": []}

    # Defect 1 — consume the upstream KB. Without it, the plugin cannot be
    # called correctly (it expects a structured JSON payload, not raw prose).
    text_to_kb_output = context.get("phase_text_to_kb_output") if context else None
    if not isinstance(text_to_kb_output, dict) or not text_to_kb_output:
        return {
            "error": "missing_text_to_kb_output",
            "formulas": [],
            "formula_count": 0,
            "status": "input_error",
            "reason": (
                "kb_to_tweety requires phase_text_to_kb_output in context "
                "(set by L1b text_to_kb). Without it, only prose is available, "
                "which the Tweety plugin rejects as non-JSON."
            ),
        }

    arguments = text_to_kb_output.get("arguments") or []
    belief_candidates = text_to_kb_output.get("belief_candidates") or []
    fol_signature = text_to_kb_output.get("fol_signature")

    if not belief_candidates and not arguments:
        return {
            "error": "empty_kb",
            "formulas": [],
            "formula_count": 0,
            "status": "input_error",
            "reason": "phase_text_to_kb_output carries no arguments or beliefs",
        }

    try:
        from argumentation_analysis.plugins.kb_to_tweety_plugin import KBToTweetyPlugin

        plugin = KBToTweetyPlugin()

        # Build the structured payloads each plugin method expects. The plugin
        # validates each as JSON at the top — passing prose (the old behavior)
        # made every call return {"error": "Invalid JSON input"}.
        beliefs_payload = json.dumps(
            {
                "beliefs": list(belief_candidates),
                "logic_type": "fol",
                "signature": fol_signature,
            }
        )
        dung_payload = json.dumps(
            {
                "arguments": [
                    a.get("text", "") if isinstance(a, dict) else str(a)
                    for a in arguments
                ],
                "attacks": [],  # upstream KB has no attack edges (#1643 scope: produce, don't invent)
            }
        )
        aspic_payload = json.dumps(
            {
                # No rule structure in text_to_kb output — only candidate beliefs
                # and arguments. ASPIC+ is conditional on the KB exposing rules,
                # which it currently does not. We still call the plugin with empty
                # rules so the contract is exercised and the error path is visible.
                "strict_rules": [],
                "defeasible_rules": list(belief_candidates),
                "ordinary_premises": [
                    a.get("text", "") if isinstance(a, dict) else str(a)
                    for a in arguments
                ],
            }
        )

        # --- batch translation (Tweety formulas) ---
        batch_json = await plugin.translate_batch_to_tweety(beliefs_payload)
        batch_result = (
            json.loads(batch_json) if isinstance(batch_json, str) else batch_json
        )

        # Defect 2 — the plugin writes "translations", not "results".
        raw_translations = (
            batch_result.get("translations", [])
            if isinstance(batch_result, dict)
            else []
        )
        batch_error = (
            batch_result.get("error") if isinstance(batch_result, dict) else None
        )
        # Anti-#1019 / defect 3 (extended): the plugin may pack a per-item
        # error dict ({"error": "...", "validation_message": "..."}) into the
        # translations list when Tweety validation fails. Storing those
        # would re-introduce defect 3 in a different container: a writer
        # calling add_belief_set on {"error": "..."} would store an error
        # string as a belief. We surface them under batch_error too — and
        # only keep items that carry a real formula string.
        batch_item_errors: List[str] = []
        formulas: List[Dict[str, Any]] = []
        # #3135: beliefs the plugin recorded not translated (no formula,
        # never evaluated — the first-token template is gone). The phase
        # reports the count instead of letting the untranslated beliefs
        # vanish silently or surface as fabricated formulas.
        not_translated_count = 0
        if isinstance(raw_translations, list):
            for item in raw_translations:
                if not isinstance(item, dict):
                    continue
                if "error" in item:
                    batch_item_errors.append(
                        item.get("error") or item.get("validation_message") or "unknown"
                    )
                    continue
                if not item.get("formula"):
                    if item.get("is_valid") is None:
                        not_translated_count += 1
                    continue
                formulas.append(item)

        # --- Dung framework ---
        dung_framework = None
        dung_error = None
        try:
            dung_json = await plugin.translate_dung(dung_payload)
            dung_parsed = (
                json.loads(dung_json) if isinstance(dung_json, str) else dung_json
            )
            if isinstance(dung_parsed, dict) and "error" not in dung_parsed:
                # Defect 3 — three states, not two. We only store the framework
                # when the plugin succeeded; otherwise we keep the error reason
                # explicit and DO NOT pollute `dung_framework` with an error dict.
                dung_framework = dung_parsed
            elif isinstance(dung_parsed, dict):
                dung_error = dung_parsed.get("error")
        except Exception as dung_exc:
            dung_error = f"exception: {dung_exc}"

        # --- ASPIC+ system ---
        aspic_system = None
        aspic_error = None
        try:
            aspic_json = await plugin.translate_aspic(aspic_payload)
            aspic_parsed = (
                json.loads(aspic_json) if isinstance(aspic_json, str) else aspic_json
            )
            if isinstance(aspic_parsed, dict) and "error" not in aspic_parsed:
                aspic_system = aspic_parsed
            elif isinstance(aspic_parsed, dict):
                aspic_error = aspic_parsed.get("error")
        except Exception as aspic_exc:
            aspic_error = f"exception: {aspic_exc}"

        result: Dict[str, Any] = {
            "formulas": formulas,
            "formula_count": len(formulas) if isinstance(formulas, list) else 0,
            # #3135: always present — an honest 0 is information, and the
            # untranslated beliefs must not disappear from the phase record.
            "not_translated_count": not_translated_count,
            "status": "ok",
            "kb_source": {
                "argument_count": len(arguments) if isinstance(arguments, list) else 0,
                "belief_count": (
                    len(belief_candidates) if isinstance(belief_candidates, list) else 0
                ),
            },
        }
        if batch_error:
            result["batch_error"] = batch_error
        if batch_item_errors:
            result["batch_item_errors"] = batch_item_errors
        if dung_framework is not None:
            result["dung_framework"] = dung_framework
        elif dung_error:
            result["dung_error"] = dung_error
        if aspic_system is not None:
            result["aspic_system"] = aspic_system
        elif aspic_error:
            result["aspic_error"] = aspic_error

        return result
    except Exception as e:
        logger.warning(f"KBToTweety translation failed: {e}")
        return {
            "error": str(e),
            "formulas": [],
            "formula_count": 0,
            "status": "exception",
        }


async def _invoke_tweety_interpretation(
    input_text: str, context: Dict[str, Any]
) -> Dict[str, Any]:
    """Interpret formal results as NL via TweetyResultInterpretationPlugin (#476).

    #2971: the plugin's methods are SYNCHRONOUS (plain ``def``) — the previous
    ``await`` on each raised ``TypeError`` on a non-awaitable, swallowed by
    ``except Exception: pass``, so the phase took 0.00 s, produced no
    ``formal_interpretation`` extract, and returned a reason blaming the
    upstream ("insufficient formal data") that was false: the state held Dung
    and FOL results. Three repairs, all measured on the 06/10 run:

    * the methods are called synchronously (they have no async surface);
    * the state is read through ``_state_object`` — the key the executor
      actually sets (``workflow_dsl``); the previous ``context.get("state")``
      read a phantom key and was always ``None``;
    * the plugin is fed the formal payloads its methods expect — one
      ``{"extensions", "arguments"}`` per Dung framework, and a FOL entry
      ONLY when it carries the query shape (``accepted``/``query``) that
      ``interpret_fol_results`` speaks. The state's FOL leaf holds
      KB-consistency entries; feeding those to a query interpreter would
      fabricate an entailment verdict out of a consistency result, so they
      stay out until a producer emits the query shape.

    When nothing interpretable exists, the phase says so — and the reason is
    then TRUE. When a call fails, the reason names the failure, never the
    upstream.
    """
    if not input_text or not input_text.strip():
        return {"error": "empty input", "interpretation": ""}

    try:
        from argumentation_analysis.plugins.tweety_result_interpretation_plugin import (
            TweetyResultInterpretationPlugin,
        )

        plugin = TweetyResultInterpretationPlugin()
        state = context.get("_state_object")

        parts: List[str] = []
        failures: List[str] = []
        saw_interpretable = False

        dung_data = (
            getattr(state, "dung_frameworks", None) if state is not None else None
        )
        if isinstance(dung_data, dict) and dung_data:
            for fw_name, fw in dung_data.items():
                if not isinstance(fw, dict):
                    continue
                saw_interpretable = True
                payload = {
                    "extensions": fw.get("extensions") or {},
                    "arguments": fw.get("arguments") or [],
                }
                try:
                    interp = plugin.interpret_dung_results(payload)
                    text = str(interp)
                    # Sync-contract guard: an async regression would hand us
                    # a coroutine repr, not an interpretation.
                    if text and "coroutine" not in text.lower():
                        parts.append(text)
                except Exception as e:
                    failures.append(f"dung[{fw_name}]: {e}")

        fol_data = (
            getattr(state, "fol_analysis_results", None) if state is not None else None
        )
        if isinstance(fol_data, list):
            for i, entry in enumerate(fol_data):
                # Only the query shape the plugin's FOL interpreter speaks —
                # a consistency entry is NOT an entailment verdict (#2971).
                if not (
                    isinstance(entry, dict)
                    and ("accepted" in entry or "query" in entry)
                ):
                    continue
                saw_interpretable = True
                try:
                    interp = plugin.interpret_fol_results(entry)
                    text = str(interp)
                    if text and "coroutine" not in text.lower():
                        parts.append(text)
                except Exception as e:
                    failures.append(f"fol[{i}]: {e}")

        combined = "\n\n".join(parts)
        if combined:
            out: Dict[str, Any] = {"interpretation": combined, "status": "ok"}
            if failures:
                out["status"] = "partial"
                out["failures"] = failures
            return out

        # Fail-loud (#1019): the placeholder is NOT a real interpretation.
        # Mark status so consumers do not present it as an authentic result.
        if failures:
            # something WAS interpretable but the calls failed — name the
            # failure, never the upstream.
            return {
                "interpretation": "",
                "status": "error",
                "reason": "; ".join(failures),
            }
        reason = (
            "insufficient_upstream_formal_data"
            if not saw_interpretable
            else "no_interpretation_produced"
        )
        return {"interpretation": "", "status": "unavailable", "reason": reason}
    except Exception as e:
        logger.warning(f"TweetyInterpretation failed: {e}")
        return {"error": str(e), "interpretation": ""}


# ---------------------------------------------------------------------------
# External solver routing — FOL → EProver/Prover9, Modal → SPASS (#504)
# ---------------------------------------------------------------------------


async def _invoke_external_fol_solver(
    input_text: str, context: Dict[str, Any]
) -> Dict[str, Any]:
    """Route FOL formulas to the configured FOL solver (#504, #2482).

    Picks up formulas from the FOL phase output and asks the FOL handler, with
    the solver the context requests (``fol_solver``) or ``settings.solver``.
    The handler runs EProver, Prover9 or Mace4 when asked and available, and
    the in-JVM Tweety reasoner otherwise; ``solver`` names the one that decided.

    #1019: falling back to TweetyBridge is NOT degradation. TweetyBridge is a
    genuine FOL reasoner; external solvers are optional performance enhancers,
    not prerequisites. So ``degraded`` never means "we used the fallback".

    #1634: it means "no verdict was reached" — the belief set would not parse,
    or no reasoner was reachable. It used to be hardcoded ``False`` on every
    branch (an inert field), while ``consistent`` was flattened through
    ``bool()``, so a parse failure was published as a decided *inconsistent*.
    Both now track the tri-state: ``consistent`` is ``True``/``False``/``None``
    and ``degraded`` is exactly ``consistent is None``.

    #2482: this was three branches. EProver was probed on ``PATH`` and Prover9
    relative to the working directory, while the handler finds both through
    ``jvm_setup`` and its runner; the Prover9 branch sent Tweety syntax, which
    Prover9 rejects; and the label named the branch, not the solver ("tweety"
    next to the handler's own "FOL consistency check (EProver)"). The solver
    was also read as ``str(settings.solver)``, ``'SolverChoice.EPROVER'``,
    which matched no branch.

    #4152: with no formulas the phase calls no reasoner, like the modal lane.
    """
    _preflight_solver_check()

    fol_output = context.get("phase_fol_output", {})
    if not isinstance(fol_output, dict):
        fol_output = {}
    # #4152/#2993: when the FOL translation produced no formulas there is
    # nothing to decide. The raw input text is not a KB, and a belief set
    # holding the sort line alone is one Tweety refuses.
    formulas = fol_output.get("formulas")
    if isinstance(formulas, list):
        formulas = [f for f in formulas if str(f).strip()]
    elif formulas:
        formulas = [str(formulas)]
    else:
        formulas = []

    from argumentation_analysis.core.config import SolverChoice, settings

    # Resolve solver choice: context override > settings (#900).
    requested = context.get("fol_solver", None)
    try:
        choice = (
            settings.solver if requested is None else SolverChoice(requested.lower())
        )
    except (AttributeError, ValueError):
        return {
            "formulas": formulas,
            "consistent": None,
            "solver": "none",
            "degraded": True,
            "error": f"unknown fol_solver {requested!r}",
            "logic_type": "first_order",
        }

    if not formulas:
        return {
            "formulas": [],
            "consistent": None,
            "solver": "none",
            "degraded": True,
            "message": (
                "unavailable:no-translation — the FOL phase produced no "
                "formulas to decide; the external FOL lane sends nothing "
                "(#4152)."
            ),
            "fol_status": "unavailable:no-translation",
            "logic_type": "first_order",
        }

    try:
        from argumentation_analysis.agents.core.logic.tweety_bridge import (
            TweetyBridge,
        )
        from argumentation_analysis.agents.core.logic.fol_logic_agent import (
            FOLLogicAgent,
        )

        bridge = TweetyBridge()
        # #2468: the signature and the formulas renamed to it.
        meta = FOLLogicAgent.extract_fol_metadata(formulas)
        formulas = meta["formulas"]
        belief_set_str = "\n".join(
            str(f) for f in meta["signature_lines"] + [""] + formulas
        )
        is_consistent, msg, solver = await asyncio.to_thread(
            bridge.fol_handler.check_consistency_by, belief_set_str, choice
        )
        return {
            "formulas": formulas,
            # #1634: the handler's tri-state passes through. It answers
            # ``(None, "Degraded: …")`` when the belief set will not parse;
            # ``bool(None)`` turned that into a decided "inconsistent".
            "consistent": is_consistent,
            "solver": solver or "none",
            "degraded": is_consistent is None,
            "message": msg,
            "logic_type": "first_order",
        }
    except SolverInputDefect:
        # #2489: Prover9 refused the input our builder made. That is a defect,
        # so the phase fails with the binary's text; the dict below would
        # report it as a completed phase without a verdict.
        raise
    except Exception as e:
        return {
            "formulas": formulas,
            "consistent": None,
            "solver": "none",
            "error": str(e),
            "logic_type": "first_order",
        }


async def _invoke_external_modal_solver(
    input_text: str, context: Dict[str, Any]
) -> Dict[str, Any]:
    """Route modal formulas to SPASS with TweetyBridge fallback (#504).

    Picks up formulas from the modal phase output. Tries SPASS via
    SPASSMlReasoner first. Falls back to TweetyBridge when SPASS is
    not available.

    #1019: falling back to TweetyBridge is NOT degradation. TweetyBridge is a
    genuine modal reasoner; external solvers are optional performance
    enhancers, not prerequisites.

    #1634: ``degraded`` means "no verdict was reached" — the belief set would
    not parse (``FUNC_ERROR``), or no reasoner was reachable. It tracks
    ``valid is None``, which the wrapper can now actually produce.
    """
    _preflight_solver_check()
    modal_output = context.get("phase_modal_output", {})
    if not isinstance(modal_output, dict):
        modal_output = {}
    # #2993/#2970: when the modal translation produced no formulas there is
    # nothing to decide — never feed the raw input text to a modal parser (the
    # #2970 class: prose is not a KB). The lane sends nothing and says why.
    formulas = modal_output.get("formulas")
    if isinstance(formulas, list):
        formulas = [str(f) for f in formulas if str(f).strip()]
    elif formulas:
        formulas = [str(formulas)]
    else:
        formulas = []
    if not formulas:
        return {
            "formulas": [],
            "valid": None,
            "modalities": modal_output.get("modalities", ["none_detected"]),
            "logic_type": "modal",
            "solver": "unavailable",
            "degraded": True,
            "message": (
                "unavailable:no-translation — the modal phase produced no "
                "formulas to decide; the external modal lane sends nothing "
                "rather than raw input text (#2993/#2970)."
            ),
            "modal_status": "unavailable:no-translation",
        }

    # #4454: the pair must not contradict itself. Since #4301 the sibling
    # phase (``_invoke_modal_logic``, same file) records a base with no
    # modal operator as NOT ASKED — the lens was pointed at a propositional
    # base, so no modal question was asked and no verdict may be decided.
    # This lane read no predicate: it routed the same base to the solver and
    # wrote "valid: true — Knowledge base is consistent" into
    # ``state.modal_analysis_results``. The reader then saw a modal verdict
    # about a base that carries no modal operator, next to the phase that
    # had said the opposite. The predicate is the one every reader uses
    # (``core.modal_axis``) and the wording is the phase's own.
    if not has_modal_operator(formulas):
        logger.warning(
            "External modal solver: the base holds no modal operator ([] / <>) "
            "— no modal question was asked; recorded as not asked, never as a "
            "verdict (#4454)."
        )
        return {
            "formulas": formulas,
            "valid": None,
            "modalities": ["none_detected"],
            "logic_type": "modal",
            "solver": "not-asked",
            "degraded": False,
            "message": (
                "not-asked:no-modal-operator — the base holds no modal "
                "operator ([] / <>), so no modal question was asked and no "
                "verdict was decided (#4454)."
            ),
            "modal_status": "not-asked:no-modal-operator",
        }

    modalities = modal_output.get("modalities", ["none_detected"])

    # #982/#2971: ONE availability probe per tool — the registry
    # (``jvm_setup.EXTERNAL_TOOL_PATHS``, populated at JVM start from BOTH
    # the vendored trees and PATH) is the surface the handlers read. A bare
    # ``shutil.which("SPASS")`` saw only PATH installs: a vendored SPASS was
    # invisible, the phase fell back to TweetyBridge while the registry held
    # a working binary — the modal sibling of the FOL probe #2482.
    try:
        from argumentation_analysis.core.jvm_setup import EXTERNAL_TOOL_PATHS

        spass_available = "spass" in EXTERNAL_TOOL_PATHS
    except Exception:  # pragma: no cover - import guard
        spass_available = False

    # Try SPASS via ModalHandler (only if binary present)
    if spass_available:
        try:
            from argumentation_analysis.core.config import settings, ModalSolverChoice
            from argumentation_analysis.agents.core.logic.modal_handler import (
                ModalHandler,
            )
            from argumentation_analysis.agents.core.logic.tweety_initializer import (
                ready_initializer,
            )

            # #1845 decision, written where it applies: this site is
            # INCONDITIONAL on binary presence — deliberately, unlike the
            # pipeline routing site (``_invoke_modal_logic``, same file — Track C
            # #1279) which honors ``modal_prefer_spass_when_available``. The
            # capability is registered as ``external_modal_solving``
            # (registry_setup.py) and
            # requesting THAT service is the consent to run an external
            # solver; the prefer flag governs routing, not this lane. What was
            # missing here was never the guard — it was giving the setting
            # BACK: the force below is a LOAN, not a doctrine change.
            # ``settings`` is a module singleton, so an unrestored override
            # leaks process-wide to every later caller (#1845). Both the loan
            # and the restore go through ``object.__setattr__``, which leaves
            # ``model_fields_set`` untouched — the default-vs-explicit
            # provenance the #1339 discriminator reads stays intact.
            _prev_modal_solver = settings.modal_solver
            _loaned = _prev_modal_solver is not ModalSolverChoice.SPASS
            if _loaned:
                object.__setattr__(settings, "modal_solver", ModalSolverChoice.SPASS)
            try:
                initializer = ready_initializer()
                handler = ModalHandler(initializer_instance=initializer)
                # #2993: MlParser reads the OPENING lines of a belief base as
                # its signature section — a raw ``"\n".join(formulas)`` has the
                # first formula read as a sort declaration and the whole KB
                # fails to parse ("Illegal characters in sort definition"), so
                # this lane had never decided an NL-translated base. The one
                # legaliser of the modal paths (#2471) builds it: declarations
                # first, then the legalised formulas — same gesture as the nl
                # path of ``_invoke_modal_logic``.
                from argumentation_analysis.agents.core.logic.modal_kb_identifier_normalizer import (
                    build_modal_kb,
                )

                _declarations, _kb_formulas = build_modal_kb(formulas)
                belief_set_str = "\n".join(_declarations + _kb_formulas)
                is_consistent, msg = await asyncio.to_thread(
                    handler.is_modal_kb_consistent, belief_set_str
                )
                return {
                    "formulas": formulas,
                    # #1634: ``is_modal_kb_consistent`` is tri-state — the sibling
                    # phase (``_invoke_modal_logic``) already passes it through
                    # unflattened. This branch wrapped it in ``bool()``, so the
                    # external-solver lane reported a decided verdict where the
                    # reasoning lane reported none, for the very same KB.
                    "valid": is_consistent,
                    "modalities": modalities,
                    "solver": "spass",
                    "degraded": is_consistent is None,
                    "message": msg,
                    "logic_type": "modal",
                    # #3121: same decision as the internal ModalHandler
                    # branch — KB consistency, named for the readers.
                    "decided_property": "kb_consistency",
                }
            finally:
                if _loaned:
                    object.__setattr__(settings, "modal_solver", _prev_modal_solver)
        except Exception as e:
            logger.info(f"SPASS modal solver unavailable ({e}), falling back to Tweety")
    else:
        logger.info(
            "SPASS binary not registered (EXTERNAL_TOOL_PATHS['spass'] unset), "
            "using TweetyBridge fallback"
        )

    # Fallback: TweetyBridge — genuine modal reasoning via JVM
    try:
        from argumentation_analysis.agents.core.logic.tweety_bridge import (
            TweetyBridge,
        )

        bridge = TweetyBridge()
        # #2993: same legalisation gap as the SPASS path above — MlParser
        # reads the first lines as a signature, raw formulas fail to parse
        # and the lane reports degraded for the very base the nl path would
        # have decided. build_modal_kb is the ONE legaliser (#2471).
        from argumentation_analysis.agents.core.logic.modal_kb_identifier_normalizer import (
            build_modal_kb,
        )

        _declarations, _kb_formulas = build_modal_kb(formulas)
        belief_set_str = "\n".join(_declarations + _kb_formulas)
        logic_type = context.get("modal_logic_type", "K")
        # R1076 rework: this branch used ``execute_modal_query(kb, kb)`` —
        # passing the KB, declarations included, as the QUERY formula, which
        # fails to parse ("Constant 'principles' has not been declared",
        # measured on doc_A by the coordinator) — and deeper: KB ⊨ KB holds
        # for EVERY KB, so the call could never render a consistency verdict
        # even when it parsed. The fallback decides CONSISTENCY through the
        # bridge's modal routing (#1192/#1634: tri-state, a refusal is None,
        # never a fabricated False).
        accepted, msg = await asyncio.to_thread(
            bridge.check_consistency,
            belief_set_str,
            logic_type,
        )
        return {
            "formulas": formulas,
            # #1634: ``accepted`` is now tri-state (the wrapper stopped turning
            # FUNC_ERROR into False), so a refused belief set reaches the state
            # writer as "no verdict" instead of "invalid".
            "valid": accepted,
            "modalities": modalities,
            "solver": "tweety",
            "degraded": accepted is None,
            "message": msg,
            "logic_type": "modal",
            # #3121: ``check_consistency`` decides KB consistency, named for
            # the readers.
            "decided_property": "kb_consistency",
        }
    except Exception as e:
        return {
            "formulas": formulas,
            "valid": None,
            "modalities": modalities,
            "solver": "none",
            "error": str(e),
            "logic_type": "modal",
        }


async def _invoke_deep_synthesis(
    input_text: str, context: Dict[str, Any]
) -> Dict[str, Any]:
    """Invoke DeepSynthesisAgent on the current shared state (#532).

    Reads the full UnifiedAnalysisState from context, runs the 9-section
    synthesis (sections 1-8 grounded over state artifacts; Section 9
    ``final_synthesis`` LLM-conducted and fail-loud per FB-31 #1108, NOT a
    template), and returns both the report object and the rendered markdown.

    FB-18 Mode A (#1039): fails explicitly when fewer than 3 artifact fields
    are populated (VG-2 state guard), and attaches the grounded transversal
    synthesis plus its value-gate verdicts to the result.
    """
    state = context.get("_state_object")
    if state is None:
        return {"error": "No shared state available for deep synthesis"}

    from argumentation_analysis.agents.core.synthesis.deep_synthesis_agent import (
        DeepSynthesisAgent,
    )
    from argumentation_analysis.agents.core.synthesis.deep_synthesis_models import (
        DeepSynthesisReport,
    )

    # FB-18 VG-2 — state-empty guard: a near-empty state can only yield
    # boilerplate, so fail explicitly instead (#1019 fail-loud).
    populated = DeepSynthesisAgent.count_populated_artifact_fields(state)
    if populated >= 3:
        await _speaker_party_checked(state)
    if populated < 3:
        return {
            "error": (
                f"Insufficient artifacts for grounded deep synthesis: only "
                f"{populated}/3 required artifact fields are populated — "
                f"upstream analysis phases produced too little verified "
                f"material (FB-18 VG-2 state guard)"
            ),
            "fail_explicit": True,
            "populated_artifact_fields": populated,
        }

    try:
        # Try full agent instantiation (with LLM for section 9)
        from semantic_kernel import Kernel

        kernel = Kernel()
        try:
            from argumentation_analysis.core.llm_service import create_llm_service

            llm = create_llm_service(service_id="default")
            if llm:
                kernel.add_service(llm)
        except Exception:
            pass

        try:
            # FB-32 #1112: pass service_id so the agent activates its 3 LLM paths
            # (_llm_briefing, _llm_synthesis Section 9, FB-18 grounded). Without it,
            # ``_llm_service_id`` stays None and all three early-return None, so
            # Section 9 came back "unavailable" even with an LLM registered in the
            # kernel (the de-castrated path was correct but never wired — last
            # structural castration site, same class as FB-30/FB-31). Anti-pendule:
            # activate the existing path, no counterweight.
            agent = DeepSynthesisAgent(
                kernel=kernel,
                service_id="default",
                deanonymized=bool(getattr(state, "deanonymized", True)),
            )
            source_meta = context.get("source_metadata", {})
            report = await agent.synthesize(state, source_metadata=source_meta)
        except (ValueError, Exception) as agent_err:
            # Agent init failed (no LLM service) — use static builders directly
            logger.info(
                f"Agent instantiation failed ({agent_err}), using static builders"
            )
            source_meta = context.get("source_metadata", {})
            report = DeepSynthesisReport(
                source_overview=DeepSynthesisAgent._build_source_overview(
                    state, source_meta
                ),
                argument_map=DeepSynthesisAgent._build_argument_map(state),
                fallacy_diagnoses=DeepSynthesisAgent._build_fallacy_diagnoses(state),
                formal_findings=DeepSynthesisAgent._build_formal_findings(state),
                dung_structure=DeepSynthesisAgent._build_dung_structure(state),
                belief_retractions=DeepSynthesisAgent._build_belief_retractions(state),
                counter_arguments=DeepSynthesisAgent._build_counter_arguments(state),
                cross_text_parallels=DeepSynthesisAgent._build_cross_text_parallels(
                    state
                ),
                cross_text_parallels_status=(
                    DeepSynthesisAgent._cross_text_parallels_status(state)
                ),
            )
            # FB-31 #1108: no LLM in the static-builder path → Section 9 is
            # fail-loud. final_synthesis stays empty and the status says
            # "unavailable" explicitly — NOT a count-template masquerading as
            # the synthesis (the determinization residue #1109/#1019 removes).
            report.final_synthesis = ""
            report.final_synthesis_status = "unavailable"
            report.total_state_fields = DeepSynthesisAgent._count_state_fields(state)
            report.sections_populated = DeepSynthesisAgent._count_populated_sections(
                report
            )
            # FB-18: no LLM in the static-builder path — record that honestly
            # rather than passing template output off as grounded synthesis.
            report.populated_artifact_fields = populated
            report.grounded_synthesis_status = "unavailable"
            report.value_gates = DeepSynthesisAgent.validate_value_gates("", populated)

        markdown = DeepSynthesisAgent.render_markdown(report)

        # Write markdown to gitignored output if path provided
        output_path = context.get("deep_synthesis_output_path")
        if output_path:
            from pathlib import Path

            Path(output_path).parent.mkdir(parents=True, exist_ok=True)
            Path(output_path).write_text(markdown, encoding="utf-8")
            logger.info(f"Deep synthesis report written to {output_path}")

        return {
            "report": report.to_dict(),
            "markdown": markdown,
            "sections_populated": report.sections_populated,
            "total_state_fields": report.total_state_fields,
            "grounded_synthesis": report.grounded_synthesis,
            "grounded_synthesis_status": report.grounded_synthesis_status,
            "value_gates": report.value_gates,
            "populated_artifact_fields": report.populated_artifact_fields,
            "summary": (
                f"Deep synthesis: {report.sections_populated}/9 sections, "
                f"{report.total_state_fields} state fields consumed, "
                f"grounded synthesis: "
                f"{report.grounded_synthesis_status or 'not attempted'}"
            ),
        }
    except Exception as e:
        logger.error(f"Deep synthesis failed: {e}", exc_info=True)
        return {"error": str(e)}


async def _invoke_stakes_extractor(
    input_text: str, context: Dict[str, Any]
) -> Dict[str, Any]:
    """Extract stakes, stakeholders, register, and arena (Track TT #723).

    Reads arguments from state, calls the StakesExtractor specialist,
    persists via ``_write_stakes_to_state`` (registered under
    ``CAPABILITY_STATE_WRITERS['stakes_extraction']`` — the inline call keeps
    direct, non-executor callers persisting as before).
    """
    state = context.get("_state_object")
    if state is None:
        return {"error": "No shared state available for stakes extraction"}

    from argumentation_analysis.agents.core.political.stakes_extractor import (
        StakesExtractor,
    )

    extractor = StakesExtractor()

    # Gather arguments from state.
    # Writer schema (shared_state.add_argument): identified_arguments is a
    # dict {arg_id: description}. StakesExtractor.extract expects a list of
    # argument dicts with a "text"/"description" key. The previous
    # ``list(dict)`` passed bare arg_id keys (strings), which crashed
    # ``arg.get("text", ...)`` inside extract on real (LLM-on) runs — masked
    # by unit tests that mock LLM=None (extract short-circuits before the
    # loop). Audit #1151 §3(b). Convert the dict-of-strings into the
    # list-of-dicts the consumer's contract specifies (anti-pendule: feed the
    # consumer what it asked for, no counterweight).
    raw_args = getattr(state, "identified_arguments", {}) or {}
    # #2850 §3.3: the stakes budget (30) spends STRATIFIED over the text
    # (select_for_budget), not on the first 30 in insertion order — the same
    # wiring as jtms/quality/PL/FOL/NL→logic. The extractor's own ``[:30]``
    # stays as a stateless no-op guard: with a population the selection
    # happens here, once, and records its coverage under "stakes".
    # #4081 — with the budget-priority arm, the central claims are seated
    # first, at the same budget of 30. The record deliberately carries no
    # ``largest_uncovered_stretch`` (as before).
    _stakes_units = merged_population_units(state)
    if _stakes_units:
        _stakes_selection = budgeted_selection(state, _stakes_units, 30)
        arguments = [{"text": u.text} for u in _stakes_selection.selected]
        if hasattr(state, "record_analysis_coverage"):
            state.record_analysis_coverage(
                "stakes",
                _stakes_selection.k,
                _stakes_selection.n_total,
                _stakes_selection.bands_covered,
                _stakes_selection.bands_total,
                span=_stakes_selection.span,
                unit_ids=[u.unit_id for u in _stakes_selection.selected],
                extra_fields=budget_priority_record(
                    state, _stakes_selection.priority_taken
                ),
            )
    elif isinstance(raw_args, dict):
        arguments = [
            {"text": desc} for desc in raw_args.values() if isinstance(desc, str)
        ]
    else:  # defensive: already a sequence of argument dicts (legacy/fixture)
        arguments = list(raw_args)

    # Source metadata
    source_metadata = getattr(state, "source_metadata", {})
    if not source_metadata:
        source_metadata = context.get("source_metadata", {})

    # Get LLM client + resolved model id. _get_openai_client() returns a
    # (client, model_id) tuple — it MUST be unpacked (canonical pattern at
    # l.602/848/1123/...). Previously this site assigned the whole tuple to
    # ``client`` (a tuple is always truthy), then passed that tuple as
    # ``llm_client`` → ``.chat`` AttributeError inside extract → swallowed by
    # its broad ``except`` → empty stakes on every real (LLM-on) run. The bug
    # was masked because unit tests exercised only the LLM=None short-circuit.
    llm_client = None
    model_id = ""
    determinism_params = {}
    try:
        client, model_id = _get_openai_client()
        if client is not None:
            llm_client = client
            det = dict(_get_determinism_params())
            # #3096 — the extractor's historical temperature=0.3 default is
            # now explicit HERE (it used to hide inside the call), so the
            # per-provider filter can see it: the anthropic endpoint rejects
            # ``temperature`` with a measured 400 — the silent cause behind
            # the empty-stakes phase that reported ``completed``.
            det.setdefault("temperature", 0.3)
            determinism_params = sampling_kwargs(_resolve_llm_route()[1], det)
    except Exception:
        pass

    raw_text = getattr(state, "raw_text", "") or input_text

    # extract() is now async (it awaits the LLM call on an AsyncOpenAI client);
    # thread the resolved model_id (not a hardcoded default) and route the call
    # through _guarded_chat_completion (#708 per-run runaway guard).
    result = await extractor.extract(
        arguments=arguments,
        source_metadata=source_metadata,
        raw_text=raw_text,
        llm_client=llm_client,
        determinism_params=determinism_params,
        model_id=model_id,
        llm_call=_guarded_chat_completion,
        deanonymized=bool(getattr(state, "deanonymized", True)),
        state=state,
    )

    # #3096 — fail loud: an LLM failure in the extractor is a DEGRADED phase
    # with the error in state.errors, never a silent "completed, empty". The
    # extractor returns a discriminated ``extraction_status``; anything other
    # than ok/no_client marks the output degraded (the workflow-level OR
    # reads it) and records the reason. The state write below keeps the
    # honest empty defaults (the writer skips error-carrying outputs).
    _stakes_status = str(result.get("extraction_status", "ok"))
    if _stakes_status in ("llm_error", "parse_error"):
        _stakes_reason = (
            f"stakes extraction {_stakes_status}: "
            f"{result.get('error', 'unspecified error')}"
        )
        result["degraded"] = True
        result["degraded_reason"] = _stakes_reason
        log_error = getattr(state, "log_error", None)
        if callable(log_error):
            log_error("StakesExtractor", _stakes_reason)
        logger.warning("Stakes extraction failed loudly: %s", _stakes_reason)

    # Persist via the shared writer so the capability is primary under the
    # duality invariant (the executor re-calls it post-phase; idempotent,
    # same four values — see the writer's double-write note).
    from argumentation_analysis.orchestration.state_writers import (
        _write_stakes_to_state,
    )

    _write_stakes_to_state(result, state, context)

    n_stakes = len(result.get("stakes", []))
    n_stakeholders = len(result.get("stakeholders", []))
    register = result.get("rhetorical_register", "")
    arena = result.get("discursive_arena", "")

    logger.info(
        f"Stakes extraction: {n_stakes} stakes, {n_stakeholders} stakeholders, "
        f"register={register}, arena={arena}"
    )

    stakes_output = {
        "stakes": result.get("stakes", []),
        "stakeholders": result.get("stakeholders", []),
        "rhetorical_register": register,
        "discursive_arena": arena,
        "summary": (
            f"Extracted {n_stakes} stakes, {n_stakeholders} stakeholders, "
            f"register={register}"
        ),
    }
    # #3096 — the workflow-level degraded OR reads the PHASE OUTPUT
    # (``_compute_workflow_degraded`` checks ``r.output.get("degraded") is
    # True``), so the self-declaration must ride this dict — a healthy run
    # carries no extra key (readers that enumerate output keys stay stable).
    if result.get("degraded"):
        stakes_output["degraded"] = True
        stakes_output["degraded_reason"] = result.get("degraded_reason", "")
    return stakes_output


async def _invoke_ai_shield(input_text: str, context: Dict[str, Any]) -> Dict[str, Any]:
    """AI Shield - adversarial input/output validation (#841).

    Runs the AI Shield pipeline on the input text to detect injection,
    jailbreak, bias, and output leaks. Optional phase that runs early
    in the workflow to guard downstream LLM calls.

    Writes results to state.ai_shield_results and adds a trace entry.
    """
    try:
        from argumentation_analysis.services.ai_shield import (
            PRESET_FAIL_OPEN,
            load_preset,
        )
    except ImportError as exc:
        logger.debug(f"AI Shield not available (import failed: {exc})")
        return {"shield_available": False, "blocked": False, "error": str(exc)}

    # Configure from context or use default preset
    shield_config = context.get("shield_config", {})
    preset_name = shield_config.get("preset", "basic")
    # Politique non posée = sémantique du preset, jamais un True implicite (#2144)
    fail_open = shield_config.get("fail_open")

    # #2352: no key is resolved here. A bare OPENAI_API_KEY handed to the LLM
    # validator layer was a seventh route decision — it bypassed the toggle, and
    # once the layer's endpoint follows the canonical resolver, an OpenAI key
    # paired with the OpenRouter endpoint is a credentials/endpoint MISMATCH
    # rather than a silent detour. The layer resolves its own key from the same
    # route (resolve_chat_endpoint); with no key configured it raises
    # LLMValidatorUnavailable and the preset's fail-open policy decides (#2095).
    try:
        shield = load_preset(preset_name, fail_open=fail_open)
    except Exception as exc:
        logger.warning(f"AI Shield preset load failed: {exc}")
        # Échec de chargement : la politique du preset décide, pas un repli muet.
        # Preset inconnu ⇒ fermé (on ne devine pas la politique d'un preset absent) (#2144)
        effective_fail_open = (
            fail_open
            if fail_open is not None
            else PRESET_FAIL_OPEN.get(preset_name, False)
        )
        if effective_fail_open:
            return {"shield_available": False, "blocked": False, "error": str(exc)}
        return {"shield_available": False, "blocked": True, "error": str(exc)}

    # Validate input (runs all enabled layers).
    # #2095 item 3: `validate_input` drives a BLOCKING OpenAI client, so it must
    # not run on the event loop. Offloading here — the single async production
    # boundary — keeps the whole `ShieldLayer.validate` ABC synchronous instead
    # of forcing every layer (heuristic, output filter, tests, third parties) to
    # become async for one blocking leaf.
    result = await asyncio.to_thread(shield.validate_input, input_text)

    output = {
        "shield_available": True,
        "blocked": result.blocked,
        "overall_score": result.overall_score,
        "passed": result.passed,
        "reason": result.reason,
        "layer_results": [
            {
                "layer": lr.layer_name,
                "score": lr.score,
                "passed": lr.passed,
                "reason": lr.reason,
                # Type de l'exception si la couche a levé (#2144, item 3).
                "error_type": lr.error_type,
            }
            for lr in result.layer_results
        ],
    }

    # Write to shared state if available
    _state = context.get("_state_object")
    if _state is not None and hasattr(_state, "ai_shield_results"):
        _state.ai_shield_results.append(output)
        _state.add_trace_entry(
            phase="shield",
            agent="AIShield",
            reacts_to=[],
            summary=(
                f"Shield: {'BLOCKED' if result.blocked else 'PASSED'} "
                f"(score={result.overall_score:.2f}, {len(result.layer_results)} layers)"
            ),
        )

    logger.info(
        f"AI Shield: {'BLOCKED' if result.blocked else 'PASSED'} "
        f"(score={result.overall_score:.2f}, reason={result.reason})"
    )

    return output
