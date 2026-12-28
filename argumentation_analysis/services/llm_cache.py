"""LLM response caching layer for deterministic tests and CI cost reduction.

Wraps Semantic Kernel's ChatCompletionClientBase to cache responses on disk.
Supports three modes controlled by LLM_CACHE_MODE env var:
- record: cache miss → API call → store response (default for live runs)
- replay: cache miss → raise LLMCacheMiss (CI determinism)
- off: pass-through, no caching

Cache key: sha256(model_id + messages_json + temperature + tools_json)
Cache backend: diskcache (mature, cross-platform)
Cache location: .cache/llm_responses/ (gitignored)
"""

import hashlib
import json
import logging
import os
from pathlib import Path
from typing import (
    Any,
    AsyncGenerator,
    ClassVar,
    Dict,
    FrozenSet,
    List,
    Mapping,
    Optional,
    cast,
)

from semantic_kernel.contents.chat_history import ChatHistory
from semantic_kernel.contents.chat_message_content import ChatMessageContent
from semantic_kernel.contents.function_call_content import FunctionCallContent
from semantic_kernel.contents.streaming_chat_message_content import (
    StreamingChatMessageContent,
)
from semantic_kernel.connectors.ai.chat_completion_client_base import (
    ChatCompletionClientBase,
)
from semantic_kernel.connectors.ai.open_ai import (
    AzureChatCompletion,
    OpenAIChatCompletion,
)
from semantic_kernel.connectors.ai.open_ai.services.open_ai_chat_completion_base import (
    OpenAIChatCompletionBase,
)
from semantic_kernel.connectors.ai.prompt_execution_settings import (
    PromptExecutionSettings,
)

from argumentation_analysis.services.model_prices import (
    price_tokens,
    resolve_price_row,
)

logger = logging.getLogger("LLMCache")

CACHE_DIR = Path(os.getenv("LLM_CACHE_DIR", ".cache/llm_responses"))
REPLAY = "replay"
RECORD = "record"
OFF = "off"


class LLMCacheMiss(Exception):
    """Raised in replay mode when a cache key is not found."""

    pass


# ──── Cache monitoring (BO-3 #1473 PR3 — profiling/batch/monitoring) ────
#
# Thread-safe counters shared by BOTH cache layers (CachedChatCompletion for the
# SK-native path, cached_raw_chat_completion for the direct path). Exposes a
# single truthful view of how many calls were served from cache vs. hit the API,
# so a replay batch can be proven to make ZERO live calls (anti-théâtre #1019:
# a silent live fallback on a cache miss is exactly the theater this measures).
# PR3 measures the cache wired in PR1/PR2 — it does NOT add caching logic.

import threading


class CacheStats:
    """Counters for cache hit/miss/live across both layers (BO-3 #1473 PR3).

    - ``hit``: served from cache (record or replay mode)
    - ``miss_record``: record-mode miss → API call + store
    - ``miss_replay``: replay-mode miss → ``LLMCacheMiss`` raised (never live)
    - ``live``: actual API round-trip made (off passthrough OR record miss)

    ``miss_keys`` records the 16-hex prefix of every replay-miss key, in miss
    order (#2320): the counter says HOW MANY cassettes are missing, the
    prefixes say WHICH — pytest captures the raiser's log line on green tests,
    so the only reliable CI-side diagnostic is the one harvested from here.

    ``live`` is the anti-theatre metric: at replay it MUST stay 0 — any non-zero
    value means a cache miss silently fell through to the API.
    """

    __slots__ = ("_lock", "hit", "miss_record", "miss_replay", "live", "miss_keys")

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.hit = 0
        self.miss_record = 0
        self.miss_replay = 0
        self.live = 0
        self.miss_keys: List[str] = []

    def as_dict(self) -> Dict[str, int]:
        with self._lock:
            return {
                "hit": self.hit,
                "miss_record": self.miss_record,
                "miss_replay": self.miss_replay,
                "live": self.live,
            }

    def reset(self) -> None:
        with self._lock:
            self.hit = 0
            self.miss_record = 0
            self.miss_replay = 0
            self.live = 0
            self.miss_keys.clear()

    def get_miss_keys(self) -> List[str]:
        """Copy of the recorded replay-miss key prefixes (#2320)."""
        with self._lock:
            return list(self.miss_keys)

    def count(self, counter: str, key: Optional[str] = None) -> None:
        """Account one outcome of either layer (#3766).

        Every move of these counters goes through here, so that the outcome
        is also reported to the replay band when this process is a child of
        the band's pytest session (``_child_event_file``). ``key`` is the
        16-hex prefix of a replay miss: the counter says how many cassettes
        are missing, the prefixes say which.
        """
        if key is not None:
            self.miss_keys.append(key)
        setattr(self, counter, getattr(self, counter) + 1)
        event_file = _child_event_file()
        if event_file is not None:
            event = [counter] if key is None else [counter, key]
            with self._lock:  # threads of one child never tear a line
                _append_event(event_file, event)


_cache_stats = CacheStats()


# ──── Band events for child processes (#3766) ────
#
# The replay band reads these counters in ONE process: the pytest session that
# loads ``scripts.cassettes.replay_stats_plugin``. A test that runs the real
# CLI in a child interpreter counts its outcomes in that child, and nothing
# read them back — on the head of #3765 the band said ``miss_replay=1`` while
# two more misses had been raised in CLI children. Under the band, a process
# that is not the session appends each outcome to its own event file as it is
# counted, so a child that is killed or crashes keeps what it already
# reported. The session itself writes no event: the plugin reads its counters.

CHILD_EVENTS_DIR_ENV = "REPLAY_CHILD_EVENTS_DIR"
SESSION_PID_ENV = "REPLAY_SESSION_PID"
_event_file_unwritable: Optional[str] = None


def _child_event_file() -> Optional[str]:
    """This process's band event file, or ``None`` when it is not a band child."""
    directory = os.environ.get(CHILD_EVENTS_DIR_ENV)
    if not directory:
        return None
    try:
        session_pid = int(os.environ.get(SESSION_PID_ENV, ""))
    except ValueError:
        return None
    if os.getpid() == session_pid:
        return None
    return os.path.join(directory, f"{os.getpid()}.jsonl")


def _append_event(path: str, event: List[str]) -> None:
    global _event_file_unwritable
    try:
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(event) + "\n")
    except OSError as exc:
        # The observer never changes the caller's outcome. Said once per
        # process: an outcome the band cannot read is a blind spot.
        if _event_file_unwritable is None:
            _event_file_unwritable = path
            logger.warning(
                "LLM cache: band event not written to %s (%s) — the replay "
                "band will not count what this process reported",
                path,
                exc,
            )


def get_cache_stats() -> Dict[str, int]:
    """Snapshot of the shared cache counters (both layers, BO-3 #1473 PR3)."""
    return _cache_stats.as_dict()


def reset_cache_stats() -> None:
    """Zero the shared cache counters (test isolation / per-batch measurement)."""
    _cache_stats.reset()


def get_cache_miss_keys() -> List[str]:
    """Replay-miss key prefixes since the last reset (#2320)."""
    return _cache_stats.get_miss_keys()


# ──── Token-usage accounting (#2849 — one accounting point per run) ────
#
# The #2841 pass (49 docs) logged usage for only 44 client-direct calls: SK
# calls logged nothing, so the token total of a full analysis was unknowable.
# This section is the single accounting point every LIVE chat completion
# passes through, whichever path it takes:
#
# - SK path:      ``CachedChatCompletion.get_chat_message_contents`` (the SK
#                 service is wrapped in every cache mode since #2849 — in off
#                 mode, a real paid run, the wrapper is an inert passthrough
#                 that still accounts).
# - direct path:  ``cached_raw_chat_completion`` (async) and its sync twin,
#                 already the funnel of every direct ``chat.completions.create``.
#
# Only LIVE round-trips count (off passthrough and record-mode misses): a
# replayed response was paid at record time, not by this run — counting it
# would report a cost this run did not incur. Two dollar figures are kept
# apart (#3095): ``computed_cost_usd`` prices the run's own tokens through
# the dated table in ``model_prices``; ``cost_usd`` sums the provider's
# ``usage.cost`` as reported, and a reported 0 (the BYOK shape) is labelled
# by the renderer instead of being shown as the run's cost. An unknown model
# is named, never priced at 0 (#1019).
#
# Phase attribution rides a ContextVar set by the workflow executor around
# each phase (``llm_usage_phase``); a call outside any phase lands under
# ``(unattributed)`` rather than being silently dropped.

import contextvars

UNATTRIBUTED_PHASE = "(unattributed)"

_current_phase: "contextvars.ContextVar[Optional[str]]" = contextvars.ContextVar(
    "llm_usage_current_phase", default=None
)


class _PhaseScope:
    """Context manager naming the accounting bucket for calls made inside it."""

    def __init__(self, name: str) -> None:
        self._name = name
        self._token: Optional[object] = None

    def __enter__(self) -> "_PhaseScope":
        self._token = _current_phase.set(self._name)
        return self

    def __exit__(self, *exc_info: object) -> None:
        if self._token is not None:
            _current_phase.reset(self._token)  # type: ignore[arg-type]


def llm_usage_phase(name: str) -> _PhaseScope:
    """Attribute every live LLM call made inside this scope to phase ``name``."""
    return _PhaseScope(name)


class UsageStats:
    """Thread-safe per-phase tally of the LIVE token spend of one run (#2849).

    ``{phase: {"prompt_tokens", "completion_tokens", "calls"}}`` plus three
    run-level cost fields, deliberately kept apart (#3095):

    - ``computed_cost_usd`` — the run's price, from its own measured tokens
      and the dated table in ``model_prices``; ``None`` when no call could be
      priced (every call on an unknown model), never a fabricated 0.
    - ``cost_usd`` — the provider-reported figure, summed as reported. On a
      BYOK route every call reports 0; that zero is the route's shape, not
      the run's cost, and the renderer labels it.
    - ``unpriced_calls`` — ``{model_id: call count}`` for calls the table
      cannot price, so "not priced: <id>" names the model rather than
      silently shrinking the total.
    - ``unverified_price_calls`` — ``{model_id: call count}`` for priced
      calls whose row was never reconciled with a provider bill (#3102).
      The price still counts; the line says which models it rests on an
      unpublished check for, so a computed total is not read as a billed one.
    - ``models`` — ``{model_id: call count}`` for EVERY recorded call,
      priced or not (#3816): the blind judge's family guard reads the model
      its arm ran on from here, and before this a priced run left no model
      id in the signature at all (only ``unpriced_calls`` named one).
      Whether the response reported usage is orthogonal — a streamed call
      still resolved to a model. A call whose caller named no model lands
      under ``(model inconnu)``, the placeholder the price path already uses.
    """

    __slots__ = (
        "_lock",
        "_phases",
        "_cost_usd",
        "_computed_usd",
        "_unpriced",
        "_unverified",
        "_models",
    )

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._phases: Dict[str, Dict[str, int]] = {}
        self._cost_usd: Optional[float] = None
        self._computed_usd: Optional[float] = None
        self._unpriced: Dict[str, int] = {}
        self._unverified: Dict[str, int] = {}
        self._models: Dict[str, int] = {}

    def record(
        self,
        prompt_tokens: int,
        completion_tokens: int,
        cost: Optional[float],
        usage_reported: bool = True,
        model: Optional[str] = None,
        finish_reason: Optional[str] = None,
    ) -> None:
        """Tally one live round-trip.

        ``usage_reported=False`` marks a call whose response carried NO usage
        (streamed chunks, providers that omit the field): the call is counted
        (its tokens are unknown, not zero — never merge "0 tokens" with
        "not reported", #2853 review item 3) and tallied apart so the runner
        can print "not reported for k of n calls".

        ``finish_reason`` (#3658 ask 1): ``"length"`` counts the reply as cut
        at the token cap (``length_stops``); ``None`` means the response
        reported no finish reason and is counted apart
        (``calls_without_finish_reason``) — never merged into 0, the same
        rule ``calls_without_usage`` applies (#2853). Any other value is a
        whole reply: 0 stops, a measurement. A cut reply is model output: it
        is recorded, never raised (value-provenance rule).
        """
        phase = _current_phase.get() or UNATTRIBUTED_PHASE
        finish = _finish_str(finish_reason)
        with self._lock:
            bucket = self._phases.setdefault(
                phase,
                {
                    "prompt_tokens": 0,
                    "completion_tokens": 0,
                    "calls": 0,
                    "calls_without_usage": 0,
                    "length_stops": 0,
                    "calls_without_finish_reason": 0,
                },
            )
            bucket["prompt_tokens"] += prompt_tokens
            bucket["completion_tokens"] += completion_tokens
            bucket["calls"] += 1
            if not usage_reported:
                bucket["calls_without_usage"] += 1
            if finish is None:
                bucket["calls_without_finish_reason"] += 1
            elif finish == "length":
                bucket["length_stops"] += 1
            if cost is not None:
                self._cost_usd = (self._cost_usd or 0.0) + cost
            # #3816 — the id the call resolved to, for every call. The
            # price path below drops it for a priced model, and the blind
            # judge needs it: "the judge is another family" is a claim about
            # the arm that wrote the text it grades.
            model_key = str(model or "").strip() or "(model inconnu)"
            self._models[model_key] = self._models.get(model_key, 0) + 1
            # #3095 — the run's own price. A call whose usage was not reported
            # has unknown tokens (already named by calls_without_usage); it is
            # not "unpriced on a model". Every other call either prices from
            # the table or names its model in unpriced_calls — never 0 (#1019).
            if usage_reported:
                priced = price_tokens(
                    str(model or ""), prompt_tokens, completion_tokens
                )
                if priced is None:
                    self._unpriced[model_key] = self._unpriced.get(model_key, 0) + 1
                else:
                    self._computed_usd = (self._computed_usd or 0.0) + priced
                    # #3102: the price stands, but the line must be able to
                    # say which models it rests on a row no bill confirmed.
                    row = resolve_price_row(str(model or ""), prompt_tokens)
                    if row is not None and not row.verified_against_bill:
                        self._unverified[model_key] = (
                            self._unverified.get(model_key, 0) + 1
                        )

    def as_dict(self) -> Dict[str, Any]:
        with self._lock:
            out: Dict[str, Any] = {k: dict(v) for k, v in self._phases.items()}
            out["cost_usd"] = self._cost_usd
            out["computed_cost_usd"] = self._computed_usd
            out["unpriced_calls"] = dict(self._unpriced)
            out["unverified_price_calls"] = dict(self._unverified)
            out["models"] = dict(self._models)
            return out

    def reset(self) -> None:
        with self._lock:
            self._phases.clear()
            self._cost_usd = None
            self._computed_usd = None
            self._unpriced.clear()
            self._unverified.clear()
            self._models.clear()


_usage_stats = UsageStats()


def get_usage_stats() -> Dict[str, Any]:
    """Snapshot of the per-run token counters (live spend only, #2849)."""
    return _usage_stats.as_dict()


def reset_usage_stats() -> None:
    """Zero the per-run usage counters (one run = one accounting window)."""
    _usage_stats.reset()


def _int_or_zero(value: Any) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _finish_str(value: Any) -> Optional[str]:
    """A finish reason as a plain string — SK's is a str-enum, the raw SDK's
    already a string (#3658 ask 1). ``None``/empty stays ``None``: "reported
    no finish reason" and "reported 0 stops" are different facts."""
    if value is None:
        return None
    raw = getattr(value, "value", value)
    return str(raw) if raw else None


def _usage_fields(usage: Any) -> "tuple[int, int, Optional[float]]":
    """(prompt, completion, cost) from a pydantic or dict usage object."""
    if isinstance(usage, dict):
        prompt = usage.get("prompt_tokens")
        completion = usage.get("completion_tokens")
        cost = usage.get("cost")
    else:
        prompt = getattr(usage, "prompt_tokens", None)
        completion = getattr(usage, "completion_tokens", None)
        cost = getattr(usage, "cost", None)
    return (
        _int_or_zero(prompt),
        _int_or_zero(completion),
        float(cost) if isinstance(cost, (int, float)) else None,
    )


def _account_sk_usage(response: Any, model: Optional[str] = None) -> None:
    """Account the live usage of an SK response (#2849). Never raises into the call.

    #2853 review item 3 — a round-trip without usage is STILL a live call:
    streamed chunks and some providers carry no ``metadata.usage``. Record the
    call with ``usage_reported=False`` instead of dropping it, so "unknown
    tokens" never merges with "0 tokens".

    #3095 — ``model`` is the id the call resolved to (settings first, the
    inner service's default second): the accounting point prices the call
    from it.

    #3658 ask 1 — the stop reason rides the same round-trip: SK's
    ``ChatMessageContent.finish_reason`` (a str-enum comparing equal to
    ``"length"``), last non-None across the messages — on a streamed reply
    the verdict arrives with the final chunk. A response reporting none is
    counted apart by ``record``, never as 0 stops.

    #3658 follow-up (R1203 review): the finish pass must COMPLETE before
    any usage return — an early ``return`` at the first usage-carrying
    chunk dropped a ``length`` arriving on a later chunk, and the call was
    counted under ``calls_without_finish_reason`` instead. The finish
    reason is now read over ALL messages first, then usage is recorded.
    """
    try:
        messages = response if isinstance(response, list) else [response]
        finish: Optional[str] = None
        for msg in messages:
            raw_finish = getattr(msg, "finish_reason", None)
            if raw_finish is not None:
                finish = _finish_str(raw_finish)
        for msg in messages:
            metadata = getattr(msg, "metadata", None) or {}
            usage = None
            if hasattr(metadata, "get"):
                usage = metadata.get("usage")
            elif hasattr(metadata, "usage"):
                usage = metadata.usage
            if usage is None:
                continue
            prompt, completion, _cost = _usage_fields(usage)
            _usage_stats.record(
                prompt, completion, None, model=model, finish_reason=finish
            )
            return  # one usage per round-trip, carried by the first message
        _usage_stats.record(
            0, 0, None, usage_reported=False, model=model, finish_reason=finish
        )
    except Exception as exc:  # noqa: BLE001 — instrument must not break the call
        logger.warning("Usage accounting (SK path) skipped: %r", exc)


def _account_raw_usage(response: Any, model: Optional[str] = None) -> None:
    """Account the live usage of a raw chat.completions response (#2849).

    #3095 — ``model`` is the ``model=`` the direct call sent; the reported
    ``usage.cost`` is kept apart from the price the table computes.

    #3658 ask 1 — the stop reason of the first choice rides the same
    round-trip; a response without one (no choices, or ``finish_reason:
    None``) is counted apart by ``record``, never as 0 stops.
    """
    try:
        finish: Optional[str] = None
        choices = getattr(response, "choices", None)
        if choices:
            finish = _finish_str(getattr(choices[0], "finish_reason", None))
        usage = getattr(response, "usage", None)
        if usage is None:
            _usage_stats.record(
                0, 0, None, usage_reported=False, model=model, finish_reason=finish
            )
            return
        prompt, completion, cost = _usage_fields(usage)
        _usage_stats.record(prompt, completion, cost, model=model, finish_reason=finish)
    except Exception as exc:  # noqa: BLE001 — instrument must not break the call
        logger.warning("Usage accounting (raw path) skipped: %r", exc)


# ──── One entry per MODEL REQUEST (#4239) ─────────────────────────────────
#
# SK 1.44 runs the auto-invoke loop INSIDE the connector
# (``ChatCompletionClientBase.get_chat_message_contents``): a kernel call that
# lets the model ask for a tool issues SEVERAL model requests, and only the
# LAST one's usage reaches the caller. Counting the kernel call therefore
# under-counted the spend — measured on the #3378 conversational pass: 422
# calls recorded for 799 model requests, 28 % of the prompt tokens never
# reached the counter.
#
# The accounting moves DOWN to the request. SK's connector calls its inner
# method once per model request, so the service below records one entry per
# request; the wrapper — which only ever sees the kernel call — steps aside
# when the service it wraps already accounted, so nothing is counted twice.


def _model_of(settings: Any, fallback: Optional[str]) -> Optional[str]:
    """The model id the request carries (the per-call setting, the service's
    default second) — the same precedence SK applies."""
    return getattr(settings, "ai_model_id", None) or fallback


class AccountsEachModelRequest(OpenAIChatCompletionBase):
    """The per-request accounting, shared by the OpenAI and Azure services.

    ``_inner_get_chat_message_contents`` is SK's per-request seam: the
    auto-invoke loop calls it once per model request, so one call of it is one
    request on the wire.
    """

    accounts_each_model_request: ClassVar[bool] = True

    async def _inner_get_chat_message_contents(
        self,
        chat_history: "ChatHistory",
        settings: "PromptExecutionSettings",
    ) -> List["ChatMessageContent"]:
        response = cast(
            List["ChatMessageContent"],
            await super()._inner_get_chat_message_contents(chat_history, settings),
        )
        _account_sk_usage(response, _model_of(settings, self.ai_model_id))
        return response

    async def _inner_get_streaming_chat_message_contents(
        self,
        chat_history: "ChatHistory",
        settings: "PromptExecutionSettings",
        function_invoke_attempt: int = 0,
    ) -> AsyncGenerator[List["StreamingChatMessageContent"], Any]:
        # The chunks of ONE request: the usage rides the last chunk of that
        # request, and the request is over when the generator ends.
        chunks: List[Any] = []
        async for group in super()._inner_get_streaming_chat_message_contents(
            chat_history, settings, function_invoke_attempt
        ):
            chunks.extend(group)
            yield group
        _account_sk_usage(chunks, _model_of(settings, self.ai_model_id))


class AccountedOpenAIChatCompletion(AccountsEachModelRequest, OpenAIChatCompletion):
    """The OpenAI service, counting one usage entry per model request (#4239).

    The constructor is spelled out here instead of inherited: the pydantic
    plugin synthesises a constructor out of the FIELDS, and the fields know
    nothing of ``async_client`` — the argument every production site passes.
    """

    def __init__(
        self,
        ai_model_id: Optional[str] = None,
        service_id: Optional[str] = None,
        api_key: Optional[str] = None,
        org_id: Optional[str] = None,
        default_headers: Optional[Mapping[str, str]] = None,
        async_client: Optional[Any] = None,
        env_file_path: Optional[str] = None,
        env_file_encoding: Optional[str] = None,
        instruction_role: Optional[str] = None,
    ) -> None:
        OpenAIChatCompletion.__init__(
            self,
            ai_model_id=ai_model_id,
            service_id=service_id,
            api_key=api_key,
            org_id=org_id,
            default_headers=default_headers,
            async_client=async_client,
            env_file_path=env_file_path,
            env_file_encoding=env_file_encoding,
            instruction_role=instruction_role,
        )


class AccountedAzureChatCompletion(AccountsEachModelRequest, AzureChatCompletion):
    """The Azure service, counting one usage entry per model request (#4239).

    Same constructor story as the OpenAI twin.
    """

    def __init__(
        self,
        service_id: Optional[str] = None,
        api_key: Optional[str] = None,
        deployment_name: Optional[str] = None,
        endpoint: Optional[str] = None,
        base_url: Optional[str] = None,
        api_version: Optional[str] = None,
        ad_token: Optional[str] = None,
        ad_token_provider: Optional[Any] = None,
        token_endpoint: Optional[str] = None,
        default_headers: Optional[Mapping[str, str]] = None,
        async_client: Optional[Any] = None,
        env_file_path: Optional[str] = None,
        env_file_encoding: Optional[str] = None,
        instruction_role: Optional[str] = None,
        credential: Optional[Any] = None,
    ) -> None:
        AzureChatCompletion.__init__(
            self,
            service_id=service_id,
            api_key=api_key,
            deployment_name=deployment_name,
            endpoint=endpoint,
            base_url=base_url,
            api_version=api_version,
            ad_token=ad_token,
            ad_token_provider=ad_token_provider,
            token_endpoint=token_endpoint,
            default_headers=default_headers,
            async_client=async_client,
            env_file_path=env_file_path,
            env_file_encoding=env_file_encoding,
            instruction_role=instruction_role,
            credential=credential,
        )


# ──── Reasoning-effort knob (#3096 item 5) ────
#
# Measured on the doc_A pass: Claude completion tokens run 3-8× the GPT
# figure for comparable rendered output; the endpoint accepts
# ``reasoning_effort`` (probe 20/10). ONE run-wide knob rides both funnels —
# the SK path sets SK's own ``reasoning_effort`` setting, the raw path sends
# ``extra_body`` — an explicit caller setting always wins, an unknown value
# fails loud at the first call (never a whole pass at the endpoint default),
# and the value is stamped in the run's environment manifest.

_REASONING_EFFORT_ENV = "LLM_REASONING_EFFORT"
_REASONING_EFFORTS = ("low", "medium", "high")
_effort_unannounced = True
_effort_barren_types: List[str] = []
# ``reasoning_effort_override`` itself lives with the thinking knob below
# (R1126): on the Anthropic route the effort is measured inert, and the
# decision not to apply it there belongs next to the control that does act.


def _apply_effort_to_settings(settings: Any, effort: Optional[str]) -> None:
    """Carry the knob onto an SK settings object (declared field since SK
    exposes ``reasoning_effort`` natively). Never overrides an explicit
    caller choice; a settings class that cannot carry it is named once."""
    if not effort or settings is None:
        return
    if getattr(settings, "reasoning_effort", None) is not None:
        return
    type_name = type(settings).__name__
    try:
        settings.reasoning_effort = effort
    except (ValueError, AttributeError) as exc:
        if type_name not in _effort_barren_types:
            _effort_barren_types.append(type_name)
            logger.warning(
                "#3096 item 5: settings class %s cannot carry "
                "reasoning_effort (%s) — its calls run at the endpoint default",
                type_name,
                exc,
            )


def _apply_effort_to_raw_kwargs(
    kwargs: Dict[str, Any], effort: Optional[str]
) -> Dict[str, Any]:
    """Carry the knob into a raw ``chat.completions.create(**kwargs)`` call.

    ``extra_body`` rides the JSON body on every SDK version; a caller that
    already chose an effort keeps it."""
    if not effort:
        return kwargs
    extra = dict(kwargs.get("extra_body") or {})
    if extra.get("reasoning_effort") is None:
        extra["reasoning_effort"] = effort
    out = dict(kwargs)
    out["extra_body"] = extra
    return out


# ──── Anthropic thinking knob (#3096 item 5, R1126) ────
#
# Measured (comment 6527232924): on Anthropic's OpenAI-compatible endpoint
# thinking is ON by default and 44 % of billed completion tokens are hidden
# reasoning; ``reasoning_effort`` does not move it (measured inert — low and
# high sit in default's noise). The control the endpoint exposes is
# ``extra_body={"thinking": {"type": "between_tools"}}``: the hidden share
# drops to ~0. ``{"type": "disabled"}`` is refused by the endpoint (400).
#
# ONE run-wide knob (``LLM_ANTHROPIC_THINKING``) rides both funnels the same
# way ``LLM_REASONING_EFFORT`` rides them (#3104): the SK path sets the
# declared ``extra_body`` field, the raw path sends ``extra_body`` — an
# explicit caller setting always wins, an unknown or endpoint-refused value
# fails loud at the first call, the value is stamped in the run manifest and
# joins the cassette key. The knob COMMANDS, it does not decide: whether the
# passes should run with thinking off is a rendering question for the
# coordinator's paired pass, not a default this file picks (anti-pendulum).

_ANTHROPIC_THINKING_ENV = "LLM_ANTHROPIC_THINKING"
# Measured on the OpenAI-compatible endpoint, not transferable across models:
# Sonnet: #3096 comment 6527232924 and #4025 (19/12); Haiku: #3658 comment 7230855064.
#
# What an entry here says: the endpoint MEASUREDLY ACCEPTS that value on
# that model (it answers, it does not refuse with a 400). Acceptance is
# the endpoint's answer — it is NOT a promise about the hidden share: on
# Haiku, ``enabled`` with a budget is measured accepted and the budget is
# NOT honoured (R1224, one draw per arm: Act II spent the whole cap
# before its first word, exactly like the default). The dictionary
# therefore names what the endpoint accepts, and promises nothing beyond
# that (item 57, R1224).
_ANTHROPIC_THINKING_TYPES = {
    "claude-sonnet-5-5": ("enabled", "between_tools"),
    "claude-haiku-5-5": ("disabled", "enabled"),
}
# #3907 — the phases the pin applies to. The R1224 probe measured
# ``disabled`` on the ACTS (Act II spent its cap on hidden reasoning before
# its first word). The knob being run-wide, the c24 launcher carried that
# decision to every analysis phase, where nothing had measured it: the
# extraction then read the panel's header document as argumentative in 6
# draws of 6, against 0 of 6 at the endpoint default (paired draws, R1269).
# A comma-separated list of the phase names ``llm_usage`` attributes calls
# to (``_current_phase``): when it is set, the pin applies inside a listed
# phase and nowhere else — a call outside any phase included — and every
# other call runs at the endpoint default, exactly as if the pin were unset.
# Which phases a series pins stays the coordinator's decision: the scope
# COMMANDS, like the knob, it does not decide.
_ANTHROPIC_THINKING_PHASES_ENV = "LLM_ANTHROPIC_THINKING_PHASES"
_thinking_unannounced = True
_thinking_barren_types: List[str] = []
_thinking_misrouted = False
_thinking_scope_unannounced = True
_effort_inert_warned = False


def anthropic_route(model_id: Optional[str]) -> bool:
    """True when the call resolves to Anthropic's OpenAI-compatible route.

    Both route forms put a ``claude-*`` model id in the call: the named
    route (#3103) through ``ANTHROPIC_CHAT_MODEL_ID``, the legacy overwrite
    through ``OPENAI_CHAT_MODEL_ID``. Namespaced ids (OpenRouter's
    ``anthropic/claude-…``) never match."""
    return bool(model_id) and str(model_id).startswith("claude-")


def reasoning_effort_override(model_id: Optional[str] = None) -> Optional[str]:
    """The run-wide ``LLM_REASONING_EFFORT`` knob, or ``None`` when unset.

    R1126: on the Anthropic route the effort is measured INERT (comment
    6527232924 — ``low`` and ``high`` sit in default's noise and the hidden
    thinking share does not move). A knob that is recorded as a pin while
    moving nothing is the defect class this repairs, so on that route the
    call layer does not apply it, says so once here, and the manifest
    carries the verdict (``env_manifest``). The unknown-value check stays
    FIRST: a typo'd value fails loud whatever the route."""
    global _effort_unannounced, _effort_inert_warned
    raw = (os.environ.get(_REASONING_EFFORT_ENV) or "").strip().lower()
    if not raw:
        return None
    if raw not in _REASONING_EFFORTS:
        raise ValueError(
            f"{_REASONING_EFFORT_ENV}={raw!r} — expected one of "
            f"{'/'.join(_REASONING_EFFORTS)} (#3096 item 5). Fix the value or "
            "unset the variable; a typo must not run a pass at the endpoint "
            "default."
        )
    if model_id is not None and anthropic_route(model_id):
        if not _effort_inert_warned:
            _effort_inert_warned = True
            logger.warning(
                "#3096 item 5 (R1126): %s=%s is measured INERT on the "
                "Anthropic route (model %s) — not applied; "
                "%s is the control that acts there (comment 6527232924).",
                _REASONING_EFFORT_ENV,
                raw,
                model_id,
                _ANTHROPIC_THINKING_ENV,
            )
        return None
    if _effort_unannounced:
        _effort_unannounced = False
        logger.info("#3096 item 5: reasoning effort set explicitly: %s", raw)
    return raw


def anthropic_thinking_override(
    model_id: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """The run-wide ``LLM_ANTHROPIC_THINKING`` knob as an extra_body payload.

    ``None`` when unset. Fails loud on a value outside the measured
    dictionary — a typo must not run a pass with thinking silently at the
    endpoint default. When the knob is set but the call is NOT on the
    Anthropic route, it is not applied and that is SAID once: silently
    skipping a set control is the very defect this knob exists to repair.
    A missing or unmeasured model fails explicitly rather than assuming that
    a measurement on another model applies."""
    global _thinking_unannounced, _thinking_misrouted, _thinking_scope_unannounced
    raw = (os.environ.get(_ANTHROPIC_THINKING_ENV) or "").strip().lower()
    scope = anthropic_thinking_scope()
    if not raw:
        if scope is not None:
            # #3907 — a scope names where a pin applies; with no pin it
            # commands nothing, and a run launched that way believes its
            # listed phases are pinned while every call runs at the default.
            raise ValueError(
                f"{_ANTHROPIC_THINKING_PHASES_ENV} is set but "
                f"{_ANTHROPIC_THINKING_ENV} is not: a scope with no pin "
                "commands nothing. Set the pin, or unset the scope."
            )
        return None
    if model_id is not None and not anthropic_route(model_id):
        if not _thinking_misrouted:
            _thinking_misrouted = True
            logger.warning(
                "#3096 item 5: %s=%s is set but model %r is not on the "
                "Anthropic route — not applied to this call.",
                _ANTHROPIC_THINKING_ENV,
                raw,
                model_id,
            )
        return None
    accepted = _ANTHROPIC_THINKING_TYPES.get(model_id or "")
    if accepted is None:
        raise ValueError(
            f"No thinking measurement for model {model_id!r}; run "
            f"python scripts/probe_anthropic_thinking.py --model {model_id or '<model>'}"
        )
    if raw not in accepted:
        raise ValueError(
            f"{_ANTHROPIC_THINKING_ENV}={raw!r} is not measured accepted for "
            f"{model_id}; measured accepted: {', '.join(accepted)}."
        )
    if _thinking_unannounced:
        _thinking_unannounced = False
        logger.info("#3096 item 5: Anthropic thinking set explicitly: %s", raw)
    payload: Dict[str, Any] = {"type": raw}
    budget = (os.environ.get("LLM_ANTHROPIC_THINKING_BUDGET") or "").strip()
    if raw == "enabled" and not budget:
        raise ValueError("LLM_ANTHROPIC_THINKING=enabled requires a measured budget")
    if budget:
        if raw != "enabled" or not budget.isdecimal() or int(budget) <= 0:
            raise ValueError(
                "LLM_ANTHROPIC_THINKING_BUDGET requires enabled and a positive integer"
            )
        payload["budget_tokens"] = int(budget)
    if scope is not None:
        # #3907 — checked AFTER every validation above: a typo'd value or
        # budget must fail at the run's first call, not at the first call
        # of a listed phase, after the unlisted ones have spent.
        phase = _current_phase.get()
        if phase not in scope:
            if _thinking_scope_unannounced:
                _thinking_scope_unannounced = False
                logger.info(
                    "#3907: %s=%s applies to phases %s only; phase %r and "
                    "every other unlisted phase run at the endpoint default.",
                    _ANTHROPIC_THINKING_ENV,
                    raw,
                    ",".join(sorted(scope)),
                    phase if phase is not None else UNATTRIBUTED_PHASE,
                )
            return None
    return payload


def anthropic_thinking_scope() -> Optional[FrozenSet[str]]:
    """The phases ``LLM_ANTHROPIC_THINKING`` applies to, or ``None``.

    #3907. ``None`` when ``LLM_ANTHROPIC_THINKING_PHASES`` is unset or
    blank: the pin, when set, applies to every call (the run-wide behaviour
    every cycle before the scope ran under). A value that names no phase
    (``","``) fails loud: it would read as a scope and pin nothing.
    """
    raw = os.environ.get(_ANTHROPIC_THINKING_PHASES_ENV)
    if raw is None or not raw.strip():
        return None
    names = frozenset(part.strip() for part in raw.split(",") if part.strip())
    if not names:
        raise ValueError(
            f"{_ANTHROPIC_THINKING_PHASES_ENV}={raw!r} names no phase: a scope "
            "is a comma-separated list of the phase names llm_usage "
            "attributes calls to (e.g. act2_narrative)."
        )
    return names


def _apply_thinking_to_settings(
    settings: Any, thinking: Optional[Dict[str, Any]]
) -> None:
    """Carry the knob onto an SK settings object — ``extra_body`` is a
    declared field on ``OpenAIChatPromptExecutionSettings`` (measured on this
    SK version). Never overrides an explicit caller choice; a settings class
    that cannot carry it is named once."""
    if not thinking or settings is None:
        return
    extra = getattr(settings, "extra_body", None)
    if isinstance(extra, dict) and extra.get("thinking") is not None:
        return
    type_name = type(settings).__name__
    try:
        settings.extra_body = {
            **(extra if isinstance(extra, dict) else {}),
            "thinking": thinking,
        }
    except (ValueError, AttributeError) as exc:
        if type_name not in _thinking_barren_types:
            _thinking_barren_types.append(type_name)
            logger.warning(
                "#3096 item 5: settings class %s cannot carry thinking (%s) "
                "— its calls run with the endpoint's default thinking",
                type_name,
                exc,
            )


def _apply_thinking_to_raw_kwargs(
    kwargs: Dict[str, Any], thinking: Optional[Dict[str, Any]]
) -> Dict[str, Any]:
    """Carry the knob into a raw ``chat.completions.create(**kwargs)`` call.

    ``extra_body`` rides the JSON body on every SDK version and is part of
    the cassette key (R1227), so a cassette recorded with thinking off never
    answers a call with it on; a caller that already chose keeps it."""
    if not thinking:
        return kwargs
    extra = dict(kwargs.get("extra_body") or {})
    if extra.get("thinking") is None:
        extra["thinking"] = thinking
    out = dict(kwargs)
    out["extra_body"] = extra
    return out


# ──── OpenAI-compatible thinking switch (#3658 ask 3) ────
#
# Measured (issue #3658, R1202, doc_J on the claudish/MiniMax route): a reply
# cut at the cap reads as a whole reply — ``finish_reason: "length"`` means
# the model spent ``max_tokens`` reasoning before it finished writing. The
# control the route exposes is ``extra_body={"enable_thinking": false}``
# (a two-call probe answered in both modes). ``LLM_ANTHROPIC_THINKING`` above
# is Anthropic-route-only by design; this knob is its OpenAI-compatible twin:
# ONE run-wide variable riding both funnels, with NO route gate — the value
# is never inferred from the model name, an explicit caller ``extra_body``
# value always wins, an unknown value fails loud at the first call, and the
# payload rides the cassette keys automatically (``extra_body`` already
# serializes into both key builders, R1227 parity). The knob COMMANDS, it
# does not decide: whether a pass should run with thinking off is the
# coordinator's call, not a default this file picks (anti-pendulum).

_ENABLE_THINKING_ENV = "LLM_ENABLE_THINKING"
_ENABLE_THINKING_VALUES = ("true", "false")
_enable_thinking_unannounced = True
_enable_thinking_barren_types: List[str] = []


def enable_thinking_override() -> Optional[bool]:
    """The run-wide ``LLM_ENABLE_THINKING`` knob, or ``None`` when unset.

    Fails loud on a value outside the probed dictionary — a typo must not
    run a pass with the route's default thinking. Applies to every
    OpenAI-compatible call, whatever the model id: the knob commands, it
    never infers from the model name (#3658 ask 3)."""
    global _enable_thinking_unannounced
    raw = (os.environ.get(_ENABLE_THINKING_ENV) or "").strip().lower()
    if not raw:
        return None
    if raw not in _ENABLE_THINKING_VALUES:
        raise ValueError(
            f"{_ENABLE_THINKING_ENV}={raw!r} — expected one of "
            f"{'/'.join(_ENABLE_THINKING_VALUES)} (#3658 ask 3). Fix the value "
            "or unset the variable; a typo must not run a pass at the route "
            "default."
        )
    value = raw == "true"
    if _enable_thinking_unannounced:
        _enable_thinking_unannounced = False
        logger.info("#3658: OpenAI-compatible thinking switch set explicitly: %s", raw)
    return value


def _apply_enable_thinking_to_settings(settings: Any, enabled: Optional[bool]) -> None:
    """Carry the switch onto an SK settings object — ``extra_body`` is a
    declared field on ``OpenAIChatPromptExecutionSettings`` (measured on this
    SK version). Never overrides an explicit caller choice; a settings class
    that cannot carry it is named once."""
    if enabled is None or settings is None:
        return
    extra = getattr(settings, "extra_body", None)
    if isinstance(extra, dict) and extra.get("enable_thinking") is not None:
        return
    type_name = type(settings).__name__
    try:
        settings.extra_body = {
            **(extra if isinstance(extra, dict) else {}),
            "enable_thinking": enabled,
        }
    except (ValueError, AttributeError) as exc:
        if type_name not in _enable_thinking_barren_types:
            _enable_thinking_barren_types.append(type_name)
            logger.warning(
                "#3658 ask 3: settings class %s cannot carry enable_thinking "
                "(%s) — its calls run with the route's default thinking",
                type_name,
                exc,
            )


def _apply_enable_thinking_to_raw_kwargs(
    kwargs: Dict[str, Any], enabled: Optional[bool]
) -> Dict[str, Any]:
    """Carry the switch into a raw ``chat.completions.create(**kwargs)`` call.

    ``extra_body`` rides the JSON body on every SDK version and is part of
    the cassette key (R1227), so a cassette recorded at one switch position
    never answers a call at the other; a caller that already chose keeps it."""
    if enabled is None:
        return kwargs
    extra = dict(kwargs.get("extra_body") or {})
    if extra.get("enable_thinking") is None:
        extra["enable_thinking"] = enabled
    out = dict(kwargs)
    out["extra_body"] = extra
    return out


def get_cache_mode() -> str:
    """Read LLM_CACHE_MODE env var. Defaults to 'off'."""
    mode = os.getenv("LLM_CACHE_MODE", OFF).lower()
    if mode not in (REPLAY, RECORD, OFF):
        raise ValueError(
            f"Invalid LLM_CACHE_MODE={mode!r}. Must be one of: replay, record, off"
        )
    return mode


def _serialize_messages(chat_history: ChatHistory) -> list:
    """Extract serializable message dicts from ChatHistory."""
    messages = []
    for msg in chat_history.messages:
        role = getattr(msg, "role", None)
        role_str = getattr(role, "value", str(role)) if role is not None else "unknown"
        entry = {"role": role_str}
        content = getattr(msg, "content", None)
        if content is not None:
            entry["content"] = str(content)
        # Include tool calls if present
        items = getattr(msg, "items", None)
        if items:
            serialized_items = []
            for item in items:
                item_data = {"type": type(item).__name__}
                if hasattr(item, "function_name"):
                    item_data["function_name"] = item.function_name
                if hasattr(item, "plugin_name"):
                    item_data["plugin_name"] = item.plugin_name
                if hasattr(item, "arguments"):
                    item_data["arguments"] = str(item.arguments)
                # Serialize tool call results for FunctionResultContent items
                if hasattr(item, "result"):
                    try:
                        item_data["result"] = json.dumps(item.result, default=str)
                    except (TypeError, ValueError):
                        item_data["result"] = str(item.result)
                serialized_items.append(item_data)
            entry["items"] = serialized_items
        messages.append(entry)
    return messages


def _serialize_settings(settings) -> dict:
    """Extract deterministic fields from PromptExecutionSettings."""
    result = {}
    if settings is None:
        return result
    for attr in (
        "ai_model_id",
        "temperature",
        "max_tokens",
        "top_p",
        "presence_penalty",
        "frequency_penalty",
        "service_id",
        # #3685 — the completion cap, in the spelling the two SK sites pass it
        # (``max_completion_tokens``: the Sherlock enquiry agent, the logic
        # assistant). It reaches the wire, but ``max_tokens`` above never saw
        # it: two caps — or capped and uncapped — shared one cassette. Unset
        # adds nothing (cassette keys unchanged); set, the key must differ.
        "max_completion_tokens",
        # #3096 item 5 — unset adds nothing (cassette keys unchanged); set,
        # the key must differ: two efforts are two different requests.
        "reasoning_effort",
        # #3096 item 5 (R1227 parity, R1126): the thinking knob rides
        # ``extra_body`` on the SK path; a cassette recorded with thinking
        # off must never answer a call with it on. Unset adds nothing.
        "extra_body",
    ):
        val = getattr(settings, attr, None)
        if val is None and attr == "max_completion_tokens":
            # #3718 — base-class settings handed straight to the wrapper skip
            # the kernel's conversion, so the cap stays in ``extension_data``
            # and ``getattr`` reads ``None``: the key was the uncapped one and
            # the #3685 collision returned with no signal. Declared first, so
            # every ``OpenAIChatPromptExecutionSettings`` call keeps its key.
            extension_data = getattr(settings, "extension_data", None)
            if isinstance(extension_data, dict):
                val = extension_data.get(attr)
        if val is not None:
            result[attr] = val
    # Include tool_choice if present
    tool_choice = getattr(settings, "tool_choice", None)
    if tool_choice is not None:
        result["tool_choice"] = str(tool_choice)
    # Include tool definitions (function schemas) — critical for agentic workflows
    # where different tool configs with same tool_choice would collide
    tools = getattr(settings, "tools", None)
    if tools is not None:
        try:
            result["tools"] = json.dumps(tools, sort_keys=True, default=str)
        except (TypeError, ValueError):
            result["tools"] = str(tools)
    return result


def compute_cache_key(chat_history: ChatHistory, settings=None) -> str:
    """Generate a stable SHA-256 cache key from messages + settings."""
    key_data = {
        "messages": _serialize_messages(chat_history),
        "settings": _serialize_settings(settings),
    }
    raw = json.dumps(key_data, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _jsonable_metadata(value: Any) -> Any:
    """Forme JSON d'une valeur de métadonnée que ``json.dumps`` refuse.

    #2324 : un modèle pydantic (``CompletionUsage`` de SK) garde sa structure
    via ``model_dump`` au lieu d'être réduit à son ``str()``. Le ``str()``
    rendait ``"prompt_tokens=1964 completion_tokens=..."`` : l'audit de
    confidentialité de l'export lit alors les compteurs de tokens comme des
    années du corpus et refuse la cassette (run ``35786207835`` : 2 cassettes
    refusées, 4 indices, tous à ``[0].metadata.usage``). Des entiers dans une
    structure restent des nombres ; l'audit ne lit que le texte.
    """
    dump = getattr(value, "model_dump", None)
    if callable(dump):
        try:
            dumped = dump(mode="json")
            json.dumps(dumped)
            return dumped
        except (TypeError, ValueError):
            pass
    return str(value)


def _serialize_response(response: List[ChatMessageContent]) -> list:
    """Serialize a list of ChatMessageContent to JSON-compatible structure."""
    serialized = []
    for msg in response:
        role = getattr(msg, "role", "assistant")
        role_str = getattr(role, "value", str(role))
        entry = {"role": role_str}
        content = getattr(msg, "content", None)
        entry["content"] = str(content) if content is not None else ""
        reason = getattr(msg, "finish_reason", None)
        if reason is not None:
            entry["finish_reason"] = getattr(reason, "value", reason)
        model = getattr(getattr(msg, "inner_content", None), "model", None)
        if isinstance(model, str) and model:
            entry["served_model"] = model
        # #2324 : les items ``FunctionCallContent`` sont le CHOIX D'OUTIL de
        # l'assistant — la réponse entière d'un agent à outils vit là (le
        # ``content`` texte est vide). Les perdre enregistrait une réponse de
        # navigation comme un silence (``content=''``, zéro item) : au rejeu,
        # chaque branche de la descente mourrait en croyant que le LLM n'avait
        # rien choisi, et la marche divergeait avant même le premier pas.
        for item in getattr(msg, "items", None) or []:
            if isinstance(item, FunctionCallContent):
                entry.setdefault("function_calls", []).append(
                    {
                        "id": item.id,
                        "name": item.name,
                        "arguments": item.arguments,
                    }
                )
        # Metadata (usage stats, model, etc.)
        metadata = getattr(msg, "metadata", None)
        if metadata:
            safe_meta = {}
            for k, v in metadata.items():
                try:
                    json.dumps(v)
                    safe_meta[k] = v
                except (TypeError, ValueError):
                    safe_meta[k] = _jsonable_metadata(v)
            entry["metadata"] = safe_meta
        serialized.append(entry)
    return serialized


def _deserialize_response(serialized: list) -> List[ChatMessageContent]:
    """Reconstruct ChatMessageContent list from cached JSON."""
    results = []
    for entry in serialized:
        msg = ChatMessageContent(
            role=entry.get("role", "assistant"),
            content=entry.get("content", ""),
            finish_reason=entry.get("finish_reason"),
        )
        calls = entry.get("function_calls") or []
        if calls:
            msg.items = [
                FunctionCallContent(
                    id=c.get("id"),
                    name=c.get("name") or "",
                    arguments=c.get("arguments") or "{}",
                )
                for c in calls
            ]
        if "metadata" in entry:
            msg.metadata = entry["metadata"]
        if isinstance(entry.get("served_model"), str) and entry["served_model"]:
            msg.metadata = dict(msg.metadata or {})
            msg.metadata["cached_served_model"] = entry["served_model"]
        results.append(msg)
    return results


class CachedChatCompletion(ChatCompletionClientBase):
    """Wraps a ChatCompletionClientBase with disk-backed response caching.

    In 'record' mode, passes calls through to the inner service and caches results.
    In 'replay' mode, reads from cache only — raises LLMCacheMiss on unknown keys.
    In 'off' mode, passes through without caching.
    """

    def __init__(
        self,
        inner: ChatCompletionClientBase,
        cache_dir: Optional[Path] = None,
        mode: Optional[str] = None,
    ):
        self._inner = inner
        self._mode = mode or get_cache_mode()
        self._cache_dir = cache_dir or CACHE_DIR
        self._cache = None
        if self._mode in (RECORD, REPLAY):
            self._cache_dir.mkdir(parents=True, exist_ok=True)
            try:
                import diskcache

                self._cache = diskcache.Cache(str(self._cache_dir))
            except ImportError:
                logger.warning("diskcache not installed, caching disabled")
                self._mode = OFF

    @property
    def mode(self) -> str:
        return self._mode

    def _call_model(self, settings: Any) -> Optional[str]:
        """The model id this SK call resolves to (#3095 pricing needs it).

        Per-call settings win over the inner service's default — the same
        precedence SK applies — so a phase overriding ``ai_model_id`` is
        priced as the model it actually called."""
        return getattr(settings, "ai_model_id", None) or getattr(
            self._inner, "ai_model_id", None
        )

    def _accounts_each_request(self) -> bool:
        """#4239 — does the service behind the wrapper already count requests?

        The service counts one entry per MODEL REQUEST (SK runs the
        auto-invoke loop inside the connector, so one kernel call can hold
        several requests). Counting the kernel call here as well would count
        the run twice — once per request, once per call — and the kernel call
        is the one that hides the requests.
        """
        return getattr(self._inner, "accounts_each_model_request", False) is True

    async def get_chat_message_contents(
        self,
        chat_history: ChatHistory,
        settings=None,
        **kwargs,
    ) -> List[ChatMessageContent]:
        """Intercept LLM calls with caching logic."""
        if self._mode == OFF or self._cache is None:
            _cache_stats.count("live")
            _apply_effort_to_settings(
                settings, reasoning_effort_override(self._call_model(settings))
            )
            _apply_thinking_to_settings(
                settings, anthropic_thinking_override(self._call_model(settings))
            )
            _apply_enable_thinking_to_settings(settings, enable_thinking_override())
            response = await self._inner.get_chat_message_contents(
                chat_history=chat_history, settings=settings, **kwargs
            )
            if not self._accounts_each_request():
                _account_sk_usage(
                    response, self._call_model(settings)
                )  # #2849 — live round-trip
            return response

        # #3096 item 5 (R1227 review): the effort is part of the request's
        # identity — applying it AFTER the key let a replay at another effort
        # read the cassette recorded under this one. Unset still adds nothing
        # (_serialize_settings skips None), so existing cassettes stay valid.
        _apply_effort_to_settings(
            settings, reasoning_effort_override(self._call_model(settings))
        )
        _apply_thinking_to_settings(
            settings, anthropic_thinking_override(self._call_model(settings))
        )
        # #3658 ask 3 — applied BEFORE the key: the switch is part of the
        # request's identity, exactly like the effort above (R1227).
        _apply_enable_thinking_to_settings(settings, enable_thinking_override())
        key = compute_cache_key(chat_history, settings)

        if self._mode == REPLAY:
            cached = self._cache.get(key)
            if cached is None:
                _cache_stats.count("miss_replay", key[:16])
                raise LLMCacheMiss(
                    f"Cache miss in replay mode for key {key[:16]}... "
                    f"model={self._call_model(settings)!r} — "
                    f"Record fixtures first with LLM_CACHE_MODE=record"
                )
            _cache_stats.count("hit")
            logger.debug("Cache HIT (replay): %s...", key[:16])
            return _deserialize_response(cached)

        # RECORD mode: check cache, fall back to API
        cached = self._cache.get(key)
        if cached is not None:
            _cache_stats.count("hit")
            logger.debug("Cache HIT (record): %s...", key[:16])
            return _deserialize_response(cached)

        logger.debug("Cache MISS (record): %s..., calling API", key[:16])
        _cache_stats.count("miss_record")
        response = await self._inner.get_chat_message_contents(
            chat_history=chat_history, settings=settings, **kwargs
        )
        _cache_stats.count("live")
        if not self._accounts_each_request():
            _account_sk_usage(
                response, self._call_model(settings)
            )  # #2849 — live round-trip (record miss)
        # Record is an observer: it must never change the caller's outcome.
        # A response that cannot be serialized/pickled (mock responses in
        # unit tests) is passed through unrecorded rather than failing the
        # call — proven live by the #1603 CI record run (PicklingError on
        # MagicMock broke 6 budget-guard tests and, swallowed upstream,
        # emptied 16 counter/extract assertions).
        try:
            self._cache.set(key, _serialize_response(response))
        except Exception as exc:  # noqa: BLE001 — best-effort recording
            logger.warning(
                "Cache RECORD: response not storable (key %s..., %s) — "
                "passed through unrecorded",
                key[:16],
                type(exc).__name__,
            )
        return response

    # Delegate attribute access to inner service
    def __getattr__(self, name):
        return getattr(self._inner, name)

    # #2853 review item 2 — the class-level contract the agents read must not
    # flip behind the wrapper. ``ChatCompletionClientBase.SUPPORTS_FUNCTION_CALLING``
    # resolves on the wrapper's own class (False) before ``__getattr__`` is ever
    # consulted, and a conversational/cluedo run deciding tool calling on it
    # would lose the ability with no error. A NON-DATA descriptor forwards the
    # read to the inner's value while still yielding to an instance assignment
    # (``wrapper.SUPPORTS_FUNCTION_CALLING = ...`` shadows it — a @property
    # would raise AttributeError on that write, mypy flags the override).
    class _ForwardClassAttr:  # noqa: D401 — internal forwarding descriptor
        def __init__(self, name: str) -> None:
            self._name = name

        def __set_name__(self, owner: type, name: str) -> None:
            self._attr = name

        def __get__(self, instance: object, owner: type) -> Any:
            if instance is None:
                return getattr(
                    owner, "__forwarded_default__", False
                )  # class access without instance
            return getattr(instance._inner, self._name, False)

    SUPPORTS_FUNCTION_CALLING = _ForwardClassAttr(  # noqa: N815 — SK's attr name
        "SUPPORTS_FUNCTION_CALLING"
    )

    def get_prompt_execution_settings_class(self):
        """#2853 review item 2 — forward the inner's settings class, not the
        generic base-class one (``ChatCompletionAgent`` instantiates it)."""
        return self._inner.get_prompt_execution_settings_class()

    # #2853 review item 1 — the wrapper must stream. Without this override the
    # call resolves on ``ChatCompletionClientBase`` (before ``__getattr__``) and
    # raises NotImplementedError, breaking every off-mode run that streams
    # (Sherlock ``kernel.invoke_stream``, the agent channels).
    async def get_streaming_chat_message_contents(
        self,
        chat_history: ChatHistory,
        settings=None,
        **kwargs,
    ):
        """Stream through the inner service, accounting the call (#2849)."""
        _apply_effort_to_settings(
            settings, reasoning_effort_override(self._call_model(settings))
        )
        _apply_thinking_to_settings(
            settings, anthropic_thinking_override(self._call_model(settings))
        )
        _apply_enable_thinking_to_settings(settings, enable_thinking_override())
        chunks: List[Any] = []
        async for group in self._inner.get_streaming_chat_message_contents(
            chat_history=chat_history, settings=settings, **kwargs
        ):
            chunks.extend(group)
            yield group
        if not self._accounts_each_request():
            _account_sk_usage(
                chunks, self._call_model(settings)
            )  # usage often absent on streamed chunks — still counts as a call

    def close(self):
        """Close the diskcache and release resources."""
        if self._cache is not None:
            self._cache.close()
            self._cache = None


# ──── Raw-path cache (direct OpenAI calls via _guarded_chat_completion) ────
#
# CachedChatCompletion above wraps the SK service (kernel/agents path). But the
# direct path — ``_guarded_chat_completion`` → ``client.chat.completions.create``
# (extract/governance/quality/fallacy/counter-arg) — never touches an SK service,
# so it needs its own cache at the raw OpenAI-kwargs level. Both share the same
# diskcache backend + CACHE_DIR so a single record run seeds every call site,
# and a single replay run replays every call site (BO-3 #1473, determinism DoD).

_RAW_CACHE_KEY_FIELDS = (
    "temperature",
    "max_tokens",
    "top_p",
    "presence_penalty",
    "frequency_penalty",
    "response_format",
    "tool_choice",
    "tools",
    # #3096 item 5 (R1227 review): the effort rides in extra_body; without it
    # in the key, two efforts shared one cassette. An unset effort never
    # creates the field, so pre-existing cassettes keep their keys.
    "extra_body",
    # #3679 ask 3: the completion cap under its reasoning-model spelling
    # (the first reading, the personas and the shield validator send this
    # one). Only ``max_tokens`` was in the key, so a call capped at 200 read
    # the cassette of the same call capped at 1024 (measured on main
    # de05227f3: uncapped and capped at 64 hashed to one key). Same rule as
    # extra_body: unset adds nothing.
    "max_completion_tokens",
)


def compute_raw_cache_key(**kwargs: Any) -> str:
    """SHA-256 over the deterministic part of a raw chat.completions.create call.

    The cache key captures the fields that affect the LLM output: model,
    messages, and the deterministic sampling/tooling kwargs. Non-deterministic
    kwargs (e.g. ``user``, ``seed`` if unset) are ignored. The ``client`` is
    NOT part of the key (two clients with the same provider → same answer).
    Takes the full ``client.chat.completions.create`` kwargs and extracts the
    relevant fields itself, so callers never risk a double-arg collision.
    """
    key_data: Dict[str, Any] = {
        "model": kwargs.get("model"),
        "messages": kwargs.get("messages", []),
    }
    for field in _RAW_CACHE_KEY_FIELDS:
        if field in kwargs and kwargs[field] is not None:
            key_data[field] = kwargs[field]
    raw = json.dumps(key_data, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _serialize_chat_completion(response: Any) -> Dict[str, Any]:
    """Serialize an OpenAI ChatCompletion to a JSON-safe dict (diskcache-storable).

    Uses pydantic ``model_dump`` (OpenAI v1+ SDK). The dict round-trips via
    ``ChatCompletion.model_validate`` (probed firsthand: content + tool_calls +
    JSON-string all survive).
    """
    if hasattr(response, "model_dump"):
        return cast(Dict[str, Any], response.model_dump())
    # Fallback: already a dict-like.
    return {"_fallback": str(response)}


def _deserialize_chat_completion(data: Any) -> Any:
    """Reconstruct an OpenAI ChatCompletion from a cached dict."""
    if isinstance(data, dict) and "_fallback" in data:
        return data["_fallback"]
    from openai.types.chat import ChatCompletion

    return ChatCompletion.model_validate(data)


# Module-level singleton diskcache for the raw path (shared with CACHE_DIR).
_raw_cache: Any = None
_raw_cache_dir: Optional[str] = None


def get_raw_cache(cache_dir: Optional[Path] = None) -> Any:
    """Return the shared raw-path diskcache, or None when caching is off.

    Lazily initialized so importing the module never opens a cache. Reuses one
    diskcache across calls within a process; a different ``cache_dir`` re-opens.
    """
    mode = get_cache_mode()
    if mode == OFF:
        return None
    env_cache_dir: Optional[str] = os.getenv("LLM_CACHE_DIR")
    target = str(cache_dir or env_cache_dir or CACHE_DIR)
    global _raw_cache, _raw_cache_dir
    if _raw_cache is None or _raw_cache_dir != target:
        Path(target).mkdir(parents=True, exist_ok=True)
        try:
            import diskcache

            _raw_cache = diskcache.Cache(target)
            _raw_cache_dir = target
        except ImportError:
            logger.warning("diskcache not installed, raw cache disabled")
            return None
    return _raw_cache


def reset_raw_cache() -> None:
    """Close + drop the module-level raw cache singleton (test isolation)."""
    global _raw_cache, _raw_cache_dir
    if _raw_cache is not None:
        try:
            _raw_cache.close()
        except Exception as exc:  # noqa: BLE001 — teardown continues, named
            # The singleton is dropped either way; a cache that could not be
            # closed is said, not swallowed (#2346).
            logger.warning("Raw LLM cache at %s did not close: %r", _raw_cache_dir, exc)
    _raw_cache = None
    _raw_cache_dir = None


async def cached_raw_chat_completion(
    client: Any, *, cache_refresh: bool = False, **kwargs: Any
) -> Any:
    """Cache-aware wrapper for ``client.chat.completions.create(**kwargs)``.

    Mirrors ``CachedChatCompletion`` but for the direct (non-SK) path. In replay
    mode a miss raises ``LLMCacheMiss`` (fail-loud — never a silent live call,
    BO-3 #1473 anti-theatre); in record mode a miss calls the API and caches the
    response; in off mode it passes through. The cache key is computed from the
    deterministic kwargs only (see ``compute_raw_cache_key``).

    ``cache_refresh`` is the caller's assertion that the reply recorded under
    this request's key was rejected (#3755): under ``record`` the hit is
    skipped, the request is drawn again and the key is overwritten. It is
    meaningless under ``replay``, which stays deterministic and ignores it.
    """
    mode = get_cache_mode()
    kwargs = _apply_effort_to_raw_kwargs(
        kwargs, reasoning_effort_override(kwargs.get("model"))
    )
    kwargs = _apply_thinking_to_raw_kwargs(
        kwargs, anthropic_thinking_override(kwargs.get("model"))
    )
    # #3658 ask 3 — the OpenAI-compatible switch has no route gate; applied
    # before the key so it is part of the request's identity (R1227).
    kwargs = _apply_enable_thinking_to_raw_kwargs(kwargs, enable_thinking_override())
    if mode == OFF:
        _cache_stats.count("live")
        response = await client.chat.completions.create(**kwargs)
        _account_raw_usage(response, kwargs.get("model"))  # #2849 — live round-trip
        return response
    cache = get_raw_cache()
    if cache is None:  # diskcache unavailable
        _cache_stats.count("live")
        response = await client.chat.completions.create(**kwargs)
        _account_raw_usage(response, kwargs.get("model"))  # #2849 — live round-trip
        return response
    key = compute_raw_cache_key(**kwargs)
    if mode == REPLAY:
        cached = cache.get(key)
        if cached is None:
            _cache_stats.count("miss_replay", key[:16])
            raise LLMCacheMiss(
                f"Raw cache miss in replay mode for key {key[:16]}... "
                f"model={kwargs.get('model')!r} — "
                f"Record fixtures first with LLM_CACHE_MODE=record"
            )
        _cache_stats.count("hit")
        logger.debug("Raw cache HIT (replay): %s...", key[:16])
        return _deserialize_chat_completion(cached)
    # Refresh replaces a rejected recording under the same request key.
    cached = None if cache_refresh else cache.get(key)
    if cached is not None:
        _cache_stats.count("hit")
        logger.debug("Raw cache HIT (record): %s...", key[:16])
        return _deserialize_chat_completion(cached)
    logger.debug("Raw cache MISS (record): %s..., calling API", key[:16])
    _cache_stats.count("miss_record")
    response = await client.chat.completions.create(**kwargs)
    _cache_stats.count("live")
    _account_raw_usage(
        response, kwargs.get("model")
    )  # #2849 — live round-trip (record miss)
    # Same observer contract as the SK path: an unstorable response (mock
    # objects in tests) passes through unrecorded instead of raising from
    # inside the cache (#1603).
    try:
        cache.set(key, _serialize_chat_completion(response))
    except Exception as exc:  # noqa: BLE001 — best-effort recording
        logger.warning(
            "Raw cache RECORD: response not storable (key %s..., %s) — "
            "passed through unrecorded",
            key[:16],
            type(exc).__name__,
        )
    return response


def cached_raw_chat_completion_sync(client: Any, **kwargs: Any) -> Any:
    """#2324 — jumeau SYNCHRONE de ``cached_raw_chat_completion``.

    Les détecteurs de vertu agentic (#2331) exigent un callable
    ``llm(prompt) -> str`` synchrone sur un client ``openai.OpenAI`` ; leur
    chemin partait en direct, contournant le seam BO-3 (#1473) — mesuré sur
    le replay du test de délégation : 12-14 POSTs /v1/chat/completions en
    live par run, egress non-nul dans une bande qui attend 0. Mêmes clés
    (``compute_raw_cache_key``), même cache que le chemin async : une
    session d'enregistrement couvre les deux, et le rejeu est déterministe
    pour les deux. En replay un miss lève ``LLMCacheMiss`` — jamais d'appel
    live silencieux, même contrat que l'async.
    """
    mode = get_cache_mode()
    kwargs = _apply_effort_to_raw_kwargs(
        kwargs, reasoning_effort_override(kwargs.get("model"))
    )
    kwargs = _apply_thinking_to_raw_kwargs(
        kwargs, anthropic_thinking_override(kwargs.get("model"))
    )
    kwargs = _apply_enable_thinking_to_raw_kwargs(kwargs, enable_thinking_override())
    if mode == OFF:
        _cache_stats.count("live")
        response = client.chat.completions.create(**kwargs)
        _account_raw_usage(response, kwargs.get("model"))  # #2849 — live round-trip
        return response
    cache = get_raw_cache()
    if cache is None:  # diskcache unavailable
        _cache_stats.count("live")
        response = client.chat.completions.create(**kwargs)
        _account_raw_usage(response, kwargs.get("model"))  # #2849 — live round-trip
        return response
    key = compute_raw_cache_key(**kwargs)
    if mode == REPLAY:
        cached = cache.get(key)
        if cached is None:
            _cache_stats.count("miss_replay", key[:16])
            raise LLMCacheMiss(
                f"Raw cache miss (sync) in replay mode for key {key[:16]}... "
                f"model={kwargs.get('model')!r} — "
                f"Record fixtures first with LLM_CACHE_MODE=record"
            )
        _cache_stats.count("hit")
        logger.debug("Raw cache HIT (sync replay): %s...", key[:16])
        return _deserialize_chat_completion(cached)
    # RECORD mode
    cached = cache.get(key)
    if cached is not None:
        _cache_stats.count("hit")
        logger.debug("Raw cache HIT (sync record): %s...", key[:16])
        return _deserialize_chat_completion(cached)
    logger.debug("Raw cache MISS (sync record): %s..., calling API", key[:16])
    _cache_stats.count("miss_record")
    response = client.chat.completions.create(**kwargs)
    _cache_stats.count("live")
    _account_raw_usage(
        response, kwargs.get("model")
    )  # #2849 — live round-trip (record miss)
    try:
        cache.set(key, _serialize_chat_completion(response))
    except Exception as exc:  # noqa: BLE001 — best-effort recording
        logger.warning(
            "Raw cache RECORD (sync): response not storable (key %s..., %s) — "
            "passed through unrecorded",
            key[:16],
            type(exc).__name__,
        )
    return response
