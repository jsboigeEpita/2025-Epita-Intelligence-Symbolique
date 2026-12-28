"""Selection for the paired quote-tail probe (#3741).

This first increment only selects recorded units. It makes no model calls and
is not yet the plan/paid instrument requested by the dispatch.
"""

import argparse
import asyncio
import hashlib
import json
import os
import re
import sqlite3
import subprocess
import sys
from decimal import Decimal, InvalidOperation
from fractions import Fraction
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple, TypeVar
from urllib.parse import urlsplit

_T = TypeVar("_T")

from scripts.panel import _common, replay_quote_tail_3741 as replay
from scripts.panel.replay_quote_tail_3741 import RUN_READ, TAIL, _norm, longest_run


class SelectionError(ValueError):
    """The record cannot supply the requested comparison population."""


def watched_spec(spec: Optional[str]) -> Dict[str, str]:
    """Parse opaque panel labels and watched finding IDs, rejecting ambiguity."""
    if spec is None:
        return {}
    result: Dict[str, str] = {}
    for item in spec.split(","):
        match = re.fullmatch(r"\s*(doc_[A-Z]):(fallacy_[0-9]+)\s*", item)
        if match is None or match.group(1) in result:
            raise SelectionError("invalid or duplicate watched finding specification")
        result[match.group(1)] = match.group(2)
    return result


def compare_arms(arm_a: List[Dict[str, Any]], arm_b: List[Dict[str, Any]]) -> None:
    """Refuse an empty, unpaired, or observationally identical comparison.

    Input digests must cover the complete input, including unit text and author;
    prompt digests cover the ordered sequence of asks.
    """
    if not arm_a or not arm_b:
        raise SelectionError("empty comparison population")
    try:
        for unit in arm_a + arm_b:
            if any(
                not isinstance(unit[field], str) or not unit[field]
                for field in ("key", "inputs_sha", "prompt_sha")
            ):
                raise SelectionError("malformed comparison record")
        keys_a = [unit["key"] for unit in arm_a]
        keys_b = [unit["key"] for unit in arm_b]
        if len(set(keys_a)) != len(keys_a) or len(set(keys_b)) != len(keys_b):
            raise SelectionError("duplicate comparison unit")
        if keys_a != keys_b:
            raise SelectionError("arms do not read the same ordered units")
        if any(a["inputs_sha"] != b["inputs_sha"] for a, b in zip(arm_a, arm_b)):
            raise SelectionError("arms do not read the same inputs")
        if all(a["prompt_sha"] == b["prompt_sha"] for a, b in zip(arm_a, arm_b)):
            raise SelectionError("arms build the same asks")
    except (KeyError, TypeError) as exc:
        raise SelectionError("malformed comparison record") from exc


def fingerprint_unit(
    key: str, inputs: Dict[str, Any], requests: List[Dict[str, Any]]
) -> Dict[str, str]:
    """Digest complete inputs and ordered captured requests, never their text.

    Callers capture requests at the transport boundary; a fabricated request
    list cannot establish that the real producer built those requests.
    """
    if not isinstance(key, str) or not key or not inputs or not requests:
        raise SelectionError("empty comparison inputs or captured requests")
    try:

        def digest(value: Any) -> str:
            encoded = json.dumps(
                value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
            ).encode("utf-8")
            return hashlib.sha256(encoded).hexdigest()

        return {
            "key": key,
            "inputs_sha": digest(inputs),
            "prompt_sha": digest(requests),
        }
    except (TypeError, ValueError) as exc:
        raise SelectionError("comparison inputs or requests are not JSON") from exc


class CallBudget:
    """Reserve every attempted request before calling the underlying transport.

    Share one instance across concurrent tasks; failed requests still consume a
    slot. This does not account for retries hidden inside the transport, which
    therefore must be disabled separately before a paid run.
    """

    def __init__(self, limit: int) -> None:
        if isinstance(limit, bool) or not isinstance(limit, int) or limit <= 0:
            raise SelectionError("call limit must be a positive integer")
        self.limit = limit
        self.attempted = 0
        self._lock = asyncio.Lock()

    async def invoke(self, call: Callable[[], Awaitable[_T]]) -> _T:
        async with self._lock:
            if self.attempted >= self.limit:
                raise SelectionError("request budget exhausted")
            self.attempted += 1
        return await call()


class BudgetedTransport:
    """Guard both chat entry points; use a fresh walk budget for each walk.

    The wrapped service must have its own retries disabled. This wrapper limits
    service invocations, not internal HTTP attempts or monetary expenditure.
    """

    def __init__(self, service: Any, total: CallBudget, walk: CallBudget) -> None:
        self._service = service
        self._total = total
        self._walk = walk

    async def _invoke(self, method: str, *args: Any, **kwargs: Any) -> Any:
        async def reserve_total() -> Any:
            async def transport_call() -> Any:
                return await getattr(self._service, method)(*args, **kwargs)

            return await self._total.invoke(transport_call)

        return await self._walk.invoke(reserve_total)

    async def get_chat_message_content(self, *args: Any, **kwargs: Any) -> Any:
        return await self._invoke("get_chat_message_content", *args, **kwargs)

    async def get_chat_message_contents(self, *args: Any, **kwargs: Any) -> Any:
        return await self._invoke("get_chat_message_contents", *args, **kwargs)


class PersistentSpendLedger:
    """Reserve whole runs in one local SQLite ledger, including failed runs.

    This is not a provider-side limit. Its scope is this one trusted local file;
    separate ledgers and provider-side charges remain outside its accounting.
    """

    @staticmethod
    def _amount(value: str) -> int:
        try:
            amount = Decimal(value)
        except (InvalidOperation, ValueError, TypeError) as exc:
            raise SelectionError("invalid ledger amount") from exc
        if not amount.is_finite() or not 0 < amount <= Decimal("1000000"):
            raise SelectionError("invalid ledger amount")
        _, digits, exponent = amount.as_tuple()
        if len(digits) > 64 or not isinstance(exponent, int) or abs(exponent) > 64:
            raise SelectionError("invalid ledger amount precision")
        coefficient: int = int("".join(str(digit) for digit in digits))
        scale: int = int(exponent) + 12
        if scale >= 0:
            return int(coefficient * 10**scale)
        divisor: int = 10 ** (-scale)
        units, remainder = divmod(coefficient, divisor)
        if remainder:
            raise SelectionError("ledger amount exceeds twelve decimal places")
        return units

    @classmethod
    def create(cls, path: Path, limit: str) -> None:
        ceiling = cls._amount(limit)
        # Never replace an existing ledger, even an incomplete one.
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(fd)
        with sqlite3.connect(path) as db:
            db.execute("CREATE TABLE policy (limit_units TEXT NOT NULL)")
            db.execute(
                "CREATE TABLE reservations (run_id TEXT PRIMARY KEY, units TEXT NOT NULL)"
            )
            db.execute(
                "CREATE TABLE observations (run_id TEXT NOT NULL, arm INTEGER NOT NULL, "
                "attempts INTEGER NOT NULL, PRIMARY KEY (run_id, arm))"
            )
            db.execute("INSERT INTO policy VALUES (?)", (str(ceiling),))

    @classmethod
    def reserve(cls, path: Path, run_id: str, amount: str) -> None:
        if re.fullmatch(r"[0-9a-f]{32}", run_id) is None:
            raise SelectionError("invalid run identifier")
        requested = cls._amount(amount)
        if not path.is_file():
            raise SelectionError("ledger not found")
        try:
            with sqlite3.connect(
                path.resolve().as_uri() + "?mode=rw", timeout=30, uri=True
            ) as db:
                db.execute("BEGIN IMMEDIATE")
                policies = db.execute("SELECT limit_units FROM policy").fetchall()
                if len(policies) != 1:
                    raise SelectionError("invalid ledger policy")
                stored = [policies[0][0]] + [
                    row[0] for row in db.execute("SELECT units FROM reservations")
                ]
                if any(
                    not isinstance(value, str)
                    or re.fullmatch(r"[1-9][0-9]{0,18}", value) is None
                    for value in stored
                ):
                    raise SelectionError("invalid ledger amounts")
                ceiling = int(stored[0])
                reserved = sum(int(value) for value in stored[1:])
                if reserved + requested > ceiling:
                    raise SelectionError("persistent ledger ceiling exhausted")
                db.execute(
                    "INSERT INTO reservations VALUES (?, ?)", (run_id, str(requested))
                )
        except sqlite3.IntegrityError as exc:
            raise SelectionError("run identifier already reserved") from exc
        except sqlite3.Error as exc:
            raise SelectionError("persistent ledger unavailable") from exc

    @classmethod
    def record_arm(cls, path: Path, run_id: str, arm: int, attempts: int) -> None:
        """Persist completed-arm counts; unknown charges retain the full reservation."""
        if (
            re.fullmatch(r"[0-9a-f]{32}", run_id) is None
            or isinstance(arm, bool)
            or arm not in (0, 1)
            or isinstance(attempts, bool)
            or not isinstance(attempts, int)
            or attempts <= 0
        ):
            raise SelectionError("invalid arm observation")
        try:
            with sqlite3.connect(
                path.resolve().as_uri() + "?mode=rw", timeout=30, uri=True
            ) as db:
                db.execute("BEGIN IMMEDIATE")
                reserved = db.execute(
                    "SELECT 1 FROM reservations WHERE run_id = ?", (run_id,)
                ).fetchone()
                earlier = db.execute(
                    "SELECT arm FROM observations WHERE run_id = ?", (run_id,)
                ).fetchall()
                if reserved is None or sorted(row[0] for row in earlier) != list(
                    range(arm)
                ):
                    raise SelectionError("invalid ledger arm sequence")
                db.execute(
                    "INSERT INTO observations VALUES (?, ?, ?)", (run_id, arm, attempts)
                )
        except sqlite3.Error as exc:
            raise SelectionError("persistent ledger unavailable") from exc


class DeclaredSpendBudget:
    """Reserve a declared worst-case provider charge before each SDK attempt.

    This ceiling is conditional on the supplied model context limit, token
    prices and extra per-call charge actually bounding the provider's billing.
    It is not a provider-side spending limit.
    """

    def __init__(
        self,
        model: str,
        max_input_tokens: int,
        max_output_tokens: int,
        input_per_million: str,
        output_per_million: str,
        extra_per_call: str,
        limit: str,
    ) -> None:
        if not isinstance(model, str) or not model:
            raise SelectionError("model must be specified")
        for value in (max_input_tokens, max_output_tokens):
            if (
                isinstance(value, bool)
                or not isinstance(value, int)
                or not 0 < value <= 1_000_000_000
            ):
                raise SelectionError("token ceilings must be positive integers")
        raw_prices = (input_per_million, output_per_million, extra_per_call, limit)
        if any(not isinstance(value, str) or len(value) > 128 for value in raw_prices):
            raise SelectionError("invalid spending parameters")
        try:
            prices = [Decimal(value) for value in raw_prices]
        except (InvalidOperation, ValueError) as exc:
            raise SelectionError("invalid spending parameters") from exc
        if any(
            not price.is_finite()
            or not 0 <= price <= Decimal("1000000")
            or len(price.as_tuple().digits) > 64
            or not isinstance(price.as_tuple().exponent, int)
            or abs(int(price.as_tuple().exponent)) > 64
            for price in prices
        ):
            raise SelectionError("invalid spending parameters")
        self.limit_units = PersistentSpendLedger._amount(limit)
        charge = (
            Fraction(prices[0]) * max_input_tokens / 1_000_000
            + Fraction(prices[1]) * max_output_tokens / 1_000_000
            + Fraction(prices[2])
        ) * 10**12
        self.per_attempt_units = (
            charge.numerator + charge.denominator - 1
        ) // charge.denominator
        if self.per_attempt_units <= 0:
            raise SelectionError("attempt charge bound must be positive")
        self.model = model
        self.max_output_tokens = max_output_tokens
        self.reserved_units = 0
        self._lock = asyncio.Lock()

    @staticmethod
    def _dollars(units: int) -> Decimal:
        """Convert integer picodollars exactly, without decimal-context rounding."""
        exponent = -12
        while units and units % 10 == 0:
            units //= 10
            exponent += 1
        return Decimal((0, tuple(int(digit) for digit in str(units)), exponent))

    @property
    def reserved(self) -> Decimal:
        return self._dollars(self.reserved_units)

    @property
    def per_attempt(self) -> Decimal:
        return self._dollars(self.per_attempt_units)

    async def invoke(
        self, request: Dict[str, Any], call: Callable[[], Awaitable[_T]]
    ) -> _T:
        if request.get("model") != self.model:
            raise SelectionError("request model differs from declared billing model")
        caps = [
            request[k]
            for k in ("max_tokens", "max_completion_tokens")
            if request.get(k) is not None
        ]
        if (
            len(caps) != 1
            or isinstance(caps[0], bool)
            or not isinstance(caps[0], int)
            or not 0 < caps[0] <= self.max_output_tokens
        ):
            raise SelectionError("request output cap is missing or exceeds the ceiling")
        if request.get("n", 1) != 1:
            raise SelectionError("multiple choices are not supported")
        async with self._lock:
            if self.reserved_units + self.per_attempt_units > self.limit_units:
                raise SelectionError("declared spending ceiling exhausted")
            self.reserved_units += self.per_attempt_units
        return await call()


class GuardedCompletions:
    """Count non-streaming SDK attempts at the create boundary, not service calls.

    This is only one part of a paid runner: it does not enforce a monetary cap.
    The client must be dedicated to this guard and have SDK retries disabled.
    The caller must not bypass the guard through another client or endpoint.
    """

    def __init__(
        self,
        client: Any,
        total: CallBudget,
        walk: CallBudget,
        spend: Optional[DeclaredSpendBudget] = None,
    ) -> None:
        self._client = client
        self._create = client.chat.completions.create
        self._total = total
        self._walk = walk
        self._spend = spend
        self.request_hashes: List[str] = []
        self.refused = False
        self.failed = False

    async def create(self, **kwargs: Any) -> Any:
        try:
            return await self._create_checked(**kwargs)
        except SelectionError:
            self.refused = True
            raise
        except BaseException:
            # Cancellation and transport failures may be swallowed by the walker.
            self.failed = True
            raise

    async def _create_checked(self, **kwargs: Any) -> Any:
        if self._client.max_retries != 0:
            raise SelectionError("SDK retries must be disabled")
        if kwargs.get("stream", False) is not False:
            raise SelectionError("streaming is not supported")
        try:
            payload = json.dumps(
                kwargs, ensure_ascii=False, sort_keys=True, separators=(",", ":")
            ).encode("utf-8")
        except (TypeError, ValueError) as exc:
            raise SelectionError("SDK request is not JSON") from exc
        digest = hashlib.sha256(payload).hexdigest()

        async def reserve_total() -> Any:
            async def send() -> Any:
                async def transport() -> Any:
                    self.request_hashes.append(digest)
                    return await self._create(**kwargs)

                if self._spend is not None:
                    return await self._spend.invoke(kwargs, transport)
                return await transport()

            return await self._total.invoke(send)

        return await self._walk.invoke(reserve_total)


def _request_bound(units: int, draws: int, per_walk: int, maximum: int) -> int:
    if not units:
        raise SelectionError("empty comparison population")
    for value in (draws, per_walk, maximum):
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            raise SelectionError("draws and call limits must be positive integers")
    bound = 2 * units * draws * per_walk
    if bound > maximum:
        raise SelectionError("planned request bound exceeds the call limit")
    return bound


def build_plan(
    arm_a: List[Dict[str, Any]],
    arm_b: List[Dict[str, Any]],
    draws: int,
    max_calls_per_walk: int,
    max_calls: int,
) -> Dict[str, int]:
    """Validate paired asks and state a hard upper bound before any paid run.

    The arithmetic assumes one live walk per unit, arm and draw; the several
    scripted paths explored for comparison are not live walks. A future runner
    must enforce that assumption and ``max_calls_per_walk`` at the transport.
    The plan carries no source text or model responses.
    """
    compare_arms(arm_a, arm_b)
    bound = _request_bound(len(arm_a), draws, max_calls_per_walk, max_calls)
    return {
        "units": len(arm_a),
        "arms": 2,
        "draws_per_arm": draws,
        "max_calls_per_walk": max_calls_per_walk,
        "max_calls": max_calls,
        "request_bound": bound,
    }


async def scripted_arm(
    cls: Any, population: List[Dict[str, Any]]
) -> List[Dict[str, Any]]:
    """Fingerprint one arm's real walk with scripted replies, without model calls.

    Captures the service boundary and the OpenAI SDK create arguments produced
    by a synthetic connector and scripted replies. The model and transport are
    synthetic; live requests and other providers are not observed. A caller must
    isolate revision imports before invoking this for each arm.
    """
    records: List[Dict[str, Any]] = []
    for unit in population:
        try:
            key = unit["key"]
            inputs = {
                name: unit[name] for name in ("text", "statements", "frame", "author")
            }
            text = inputs["text"]
            if not isinstance(text, str) or not text:
                raise SelectionError("invalid unit text")
            requests: List[Dict[str, Any]] = []
            for path, options in replay.paths_for(text).items():
                captured: List[Dict[str, Any]] = []
                sdk_requests: List[Dict[str, Any]] = []
                with replay._quiet_plugin():
                    prompts, error = await replay.walk(
                        cls,
                        text,
                        inputs["statements"],
                        inputs["frame"],
                        inputs["author"],
                        captured_requests=captured,
                        captured_sdk_requests=sdk_requests,
                        **options,
                    )
                if (
                    error
                    or not prompts
                    or len(captured) != len(prompts)
                    or not sdk_requests
                ):
                    raise SelectionError("scripted walk failed or capture incomplete")
                requests.append(
                    {
                        "path": path,
                        "service_requests": captured,
                        "sdk_requests": sdk_requests,
                    }
                )
            records.append(fingerprint_unit(key, inputs, requests))
        except (KeyError, TypeError) as exc:
            raise SelectionError("malformed scripted population") from exc
    return records


_CHILD_SCRIPT = r"""
import asyncio, json, pathlib, sys
root = pathlib.Path(sys.argv[1]).resolve()
repo = pathlib.Path(sys.argv[2]).resolve()
sys.path.insert(0, str(repo))
try:
    # The comparator and scripted transport belong to this checkout, not the
    # revision: only the production package is varied between the arms.
    from scripts.panel.quote_tail_probe_3741 import scripted_arm, hydrate_population
    if any(n == "argumentation_analysis" or n.startswith("argumentation_analysis.") for n in sys.modules):
        raise ValueError("production package loaded before selecting revision")
    sys.path.insert(0, str(root))
    from argumentation_analysis.plugins.fallacy_workflow_plugin import FallacyWorkflowPlugin
    payload = json.load(sys.stdin)
    population = hydrate_population(payload["states"], payload["watched"]) if isinstance(payload, dict) else payload
    result = asyncio.run(scripted_arm(FallacyWorkflowPlugin, population))
    for name, module in list(sys.modules.items()):
        if name == "argumentation_analysis" or name.startswith("argumentation_analysis."):
            source = getattr(module, "__file__", None)
            paths = [source] if source else list(getattr(module, "__path__", ()))
            if not paths or any(not pathlib.Path(p).resolve().is_relative_to(root) for p in paths):
                raise ValueError("revision isolation failed")
    print(json.dumps(result, ensure_ascii=True))
except Exception:
    sys.exit(3)
"""


def isolated_scripted_arm(
    tree: Path, population: Any, timeout: int = 120
) -> List[Dict[str, Any]]:
    """Run one scripted arm in a separate interpreter without exposing its logs.

    ``tree`` is an existing trusted revision tree. This function never creates
    an archive. Input text travels over stdin; child diagnostics stay private.
    """
    root = tree.resolve()
    if not (root / "argumentation_analysis" / "__init__.py").is_file():
        raise SelectionError("revision tree has no package")
    try:
        payload = json.dumps(population, ensure_ascii=True)
        result = subprocess.run(
            [
                sys.executable,
                "-I",
                "-c",
                _CHILD_SCRIPT,
                str(root),
                str(_common.REPO_ROOT),
            ],
            input=payload,
            capture_output=True,
            text=True,
            cwd=_common.REPO_ROOT,
            timeout=timeout,
            check=False,
        )
        if result.returncode:
            raise SelectionError("isolated scripted arm failed")
        records = json.loads(result.stdout)
        if not isinstance(records, list):
            raise SelectionError("isolated scripted arm returned invalid records")
        return records
    except (OSError, TypeError, ValueError, subprocess.TimeoutExpired) as exc:
        if isinstance(exc, SelectionError):
            raise
        raise SelectionError("isolated scripted arm failed") from exc


def isolated_plan(
    tree_a: Path,
    tree_b: Path,
    population: List[Dict[str, Any]],
    draws: int,
    max_calls_per_walk: int,
    max_calls: int,
) -> Dict[str, int]:
    """Compare scripted service inputs from two separately loaded package trees.

    This is not a paid runner. The caller supplies both already-materialized
    trees and the same hydrated population; HTTP requests are not captured.
    """
    _request_bound(len(population), draws, max_calls_per_walk, max_calls)
    first = isolated_scripted_arm(tree_a, population)
    second = isolated_scripted_arm(tree_b, population)
    return build_plan(first, second, draws, max_calls_per_walk, max_calls)


async def scripted_plan(
    arm_a: Any,
    arm_b: Any,
    population: List[Dict[str, Any]],
    draws: int,
    max_calls_per_walk: int,
    max_calls: int,
) -> Dict[str, int]:
    """In-process comparison only; revision isolation is not provided here."""
    _request_bound(len(population), draws, max_calls_per_walk, max_calls)
    first = await scripted_arm(arm_a, population)
    second = await scripted_arm(arm_b, population)
    return build_plan(first, second, draws, max_calls_per_walk, max_calls)


async def paid_arm(
    walker: Any,
    service: Any,
    taxonomy_path: str,
    population: List[Dict[str, Any]],
    draws: int,
    total: CallBudget,
    max_calls_per_walk: int,
    spend: DeclaredSpendBudget,
    warning_count: Optional[Callable[[], int]] = None,
) -> List[Dict[str, Any]]:
    """Run one revision's real per-unit walker; return private-text-free measures.

    This is a building block, not a stand-alone spending authorization. The
    dedicated service must use the configured OpenAI-compatible client only.
    Caller verifies both arms' inputs, provider pricing/limits and the plan first.
    """
    _request_bound(len(population), draws, max_calls_per_walk, total.limit * 2)
    client = service.client
    endpoint = client.chat.completions
    original = endpoint.create
    rows: List[Dict[str, Any]] = []
    try:
        for unit in population:
            key = unit["key"]
            if not isinstance(key, str) or "/" not in key:
                raise SelectionError("invalid unit key")
            for draw in range(draws):
                guard = GuardedCompletions(
                    client, total, CallBudget(max_calls_per_walk), spend
                )
                endpoint.create = guard.create
                warnings_before = warning_count() if warning_count is not None else 0
                try:
                    result = await walker(
                        unit["text"],
                        key.split("/", 1)[1],
                        service,
                        taxonomy_path,
                        document_statements=unit["statements"],
                        document_frame=unit["frame"],
                        stated_author=unit["author"],
                    )
                finally:
                    endpoint.create = original
                if warning_count is not None and warning_count() != warnings_before:
                    raise SelectionError("walk emitted a warning or error")
                if guard.refused:
                    raise SelectionError("SDK guard refused a walk request")
                if guard.failed:
                    raise SelectionError("SDK request failed during the walk")
                if not guard.request_hashes:
                    raise SelectionError("walk produced no SDK request")
                if not isinstance(result, dict):
                    raise SelectionError("walker returned an invalid result")
                if any(
                    result.get(key)
                    for key in (
                        "error",
                        "timed_out",
                        "timed_out_fallback",
                        "descent_budget_exceeded",
                    )
                ):
                    raise SelectionError("walker reported an incomplete result")
                findings = result.get("fallacies")
                if not isinstance(findings, list):
                    raise SelectionError("walker returned no finding list")
                measures = []
                for finding in findings:
                    if not isinstance(finding, dict):
                        raise SelectionError("walker returned a malformed finding")
                    text = finding.get("justification") or ""
                    measures.append(measure_justification(unit["text"], text))
                rows.append(
                    {
                        "key": key,
                        "draw": draw,
                        "attempts": len(guard.request_hashes),
                        "request_hashes": guard.request_hashes,
                        "findings": measures,
                        "error": bool(result.get("error") or result.get("timed_out")),
                        "timeout_fallback": bool(result.get("timed_out_fallback")),
                    }
                )
    finally:
        endpoint.create = original
    return rows


def select_units(
    state: Dict[str, Any], watched_record: Optional[str] = None
) -> List[str]:
    """Return deduplicated recorded unit ids, without exposing their text.

    A selected finding carries at least RUN_READ consecutive characters from
    its stored quote tail. The watched finding is included regardless of that
    screen; a missing watched finding or unit is an error, never a silent skip.
    """
    arguments = state.get("identified_arguments")
    findings = state.get("identified_fallacies")
    if not isinstance(arguments, dict) or not isinstance(findings, dict):
        raise SelectionError("state lacks arguments or findings")
    if watched_record is not None and watched_record not in findings:
        raise SelectionError("watched finding is missing")
    selected: List[str] = []
    seen = set()
    for key, finding in findings.items():
        if not isinstance(finding, dict):
            if key == watched_record:
                raise SelectionError("watched finding is malformed")
            continue
        unit = finding.get("target_argument_id")
        text = arguments.get(unit) if isinstance(unit, str) else None
        if not isinstance(unit, str) or not isinstance(text, str) or not text:
            if key == watched_record:
                raise SelectionError("watched unit is missing")
            continue
        match = TAIL.search(text)
        passage = _norm(match.group(1)) if match else ""
        justification = _norm(str(finding.get("justification") or ""))
        hit = bool(passage and longest_run(passage, justification) >= RUN_READ)
        if (hit or key == watched_record) and unit not in seen:
            selected.append(unit)
            seen.add(unit)
    if selected:
        require_recorded_units(state, selected)
    return selected


def select_panel_inputs(
    states: Dict[str, Dict[str, Any]], watched: Dict[str, str]
) -> Dict[str, Dict[str, str]]:
    """Resolve each document's selection, refusing unused watched findings.

    Keys are opaque panel labels. Returned unit texts are private: callers must
    never put them in a report or a tracked artifact.
    """
    if not states:
        raise SelectionError("empty panel")
    if not set(watched).issubset(states):
        raise SelectionError("watched document absent from panel")
    result = {}
    for label, state in states.items():
        if not re.fullmatch(r"doc_[A-Z]", label):
            raise SelectionError("invalid panel label")
        result[label] = resolve_selected_inputs(state, watched.get(label))
    if not any(result.values()):
        raise SelectionError("empty comparison population")
    return result


def hydrate_population(
    states: Dict[str, Dict[str, Any]], watched: Dict[str, str]
) -> List[Dict[str, Any]]:
    """Build paired private walk inputs using this checkout's production wrappers.

    Returned text is private. Both arms receive these same inputs; this does
    not prove that two revisions' own context wrappers produce equal inputs.
    """
    from argumentation_analysis.orchestration import invoke_callables as ic

    selected = select_panel_inputs(states, watched)
    population: List[Dict[str, Any]] = []
    for label, units in selected.items():
        if not units:
            continue
        state = replay._hydrate(states[label])
        for unit_id, text in units.items():
            population.append(
                {
                    "key": f"{label}/{unit_id}",
                    "text": text,
                    "statements": ic._document_statements_for_unit(
                        state, unit_id, text
                    ),
                    "frame": ic._document_frame_for_unit(state, unit_id, text),
                    "author": ic._stated_author_for_unit(state, unit_id),
                }
            )
    return population


def plan_from_states(
    states: Dict[str, Dict[str, Any]],
    watched: Dict[str, str],
    tree_a: Path,
    tree_b: Path,
    draws: int,
    max_calls_per_walk: int,
    max_calls: int,
) -> Dict[str, int]:
    """Select recorded units and hydrate each arm in its isolated revision.

    This plan reads no model response or HTTP payload and establishes no spend
    limit. Input fingerprints must agree before request differences are used.
    """
    plan, _, _ = _paired_states(
        states, watched, tree_a, tree_b, draws, max_calls_per_walk, max_calls
    )
    return plan


def _paired_states(
    states: Dict[str, Dict[str, Any]],
    watched: Dict[str, str],
    tree_a: Path,
    tree_b: Path,
    draws: int,
    max_calls_per_walk: int,
    max_calls: int,
) -> Tuple[Dict[str, int], List[Dict[str, Any]], List[Dict[str, Any]]]:
    selected = select_panel_inputs(states, watched)
    count = sum(len(units) for units in selected.values())
    _request_bound(count, draws, max_calls_per_walk, max_calls)
    payload = {"states": states, "watched": watched}
    first = isolated_scripted_arm(tree_a, payload)
    second = isolated_scripted_arm(tree_b, payload)
    return (
        build_plan(first, second, draws, max_calls_per_walk, max_calls),
        first,
        second,
    )


def measure_justification(unit_text: str, justification: str) -> Dict[str, Any]:
    """Measure a reply without returning either the quotation or the reply.

    Use the record-side screen's normalization and threshold, so an observation
    has the same meaning as the screen used to select the population. Length is
    the raw justification length; a missing tail is reported as unmeasured.
    """
    if not isinstance(unit_text, str) or not isinstance(justification, str):
        raise SelectionError("unit text and justification must be strings")
    match = TAIL.search(unit_text)
    passage = _norm(match.group(1)) if match else ""
    if not passage:
        return {"length": len(justification), "run": None, "whole": None}
    run = longest_run(passage, _norm(justification))
    return {
        "length": len(justification),
        "run": run >= RUN_READ,
        "whole": len(passage) >= RUN_READ and run == len(passage),
    }


_PAID_CHILD_SCRIPT = r"""
import asyncio, json, logging, os, pathlib, sys
root = pathlib.Path(sys.argv[1]).resolve()
repo = pathlib.Path(sys.argv[2]).resolve()
sys.path.insert(0, str(repo))
logging.disable(logging.CRITICAL)
try:
    from scripts.panel.quote_tail_probe_3741 import (
        CallBudget, DeclaredSpendBudget, fingerprint_unit, hydrate_population, paid_arm,
    )
    if any(n == "argumentation_analysis" or n.startswith("argumentation_analysis.") for n in sys.modules):
        raise ValueError("production loaded before revision")
    sys.path.insert(0, str(root))
    from argumentation_analysis.orchestration import invoke_callables
    from argumentation_analysis.plugins import fallacy_workflow_plugin
    payload = json.load(sys.stdin)
    population = hydrate_population(payload["states"], payload["watched"])
    actual = [
        {"key": unit["key"], "inputs_sha": fingerprint_unit(
            unit["key"], {k: unit[k] for k in ("text", "statements", "frame", "author")},
            [{"preflight": True}],
        )["inputs_sha"]}
        for unit in population
    ]
    expected = [{"key": r["key"], "inputs_sha": r["inputs_sha"]} for r in payload["expected"]]
    if actual != expected:
        raise ValueError("paid inputs differ from scripted plan")
    for name, module in list(sys.modules.items()):
        if name == "argumentation_analysis" or name.startswith("argumentation_analysis."):
            source = getattr(module, "__file__", None)
            paths = [source] if source else list(getattr(module, "__path__", ()))
            if not paths or any(not pathlib.Path(p).resolve().is_relative_to(root) for p in paths):
                raise ValueError("revision isolation failed")
    taxonomy = root / "argumentation_analysis" / "data" / "argumentum_fallacies_taxonomy.csv"
    if not taxonomy.is_file():
        raise ValueError("revision taxonomy missing")
    from openai import AsyncOpenAI
    from semantic_kernel.connectors.ai.open_ai import OpenAIChatCompletion
    async def run():
        key = os.environ.get("OPENAI_API_KEY")
        if not key:
            raise ValueError("API key missing")
        client = AsyncOpenAI(api_key=key, base_url=payload["base_url"], max_retries=0)
        try:
            settings = payload["pricing"]
            service = OpenAIChatCompletion(ai_model_id=settings["model"], async_client=client)
            spend = DeclaredSpendBudget(**settings)
            total = CallBudget(payload["arm_max_calls"])
            warnings = [0]
            def count_without_emitting(logger, record):
                if record.levelno >= logging.WARNING:
                    warnings[0] += 1
            # Never render records: their message may contain private input.
            logging.Logger.handle = count_without_emitting
            logging.disable(logging.NOTSET)
            rows = await paid_arm(
                invoke_callables._walk_single_fallacy_unit, service, str(taxonomy),
                population, payload["draws"], total, payload["max_calls_per_walk"], spend,
                warning_count=lambda: warnings[0],
            )
            return {"rows": rows, "attempts": total.attempted, "reserved_usd": str(spend.reserved)}
        finally:
            await client.close()
    print(json.dumps(asyncio.run(run()), ensure_ascii=True))
except Exception:
    sys.exit(3)
"""


def _require_paid_safeguards() -> None:
    """Keep the live path closed while accounting and pairing are incomplete."""
    raise SelectionError(
        "paid execution disabled: accounting and pairing safeguards are incomplete"
    )


def isolated_paid_arm(
    tree: Path, payload: Dict[str, Any], timeout: int
) -> Dict[str, Any]:
    """Run a planned arm in a trusted tree; never expose child diagnostics."""
    _require_paid_safeguards()
    root = tree.resolve()
    if not (root / "argumentation_analysis" / "__init__.py").is_file():
        raise SelectionError("revision tree has no package")
    try:
        result = subprocess.run(
            [
                sys.executable,
                "-I",
                "-c",
                _PAID_CHILD_SCRIPT,
                str(root),
                str(_common.REPO_ROOT),
            ],
            input=json.dumps(payload, ensure_ascii=True),
            capture_output=True,
            text=True,
            cwd=_common.REPO_ROOT,
            timeout=timeout,
            check=False,
        )
        if result.returncode:
            raise SelectionError("paid arm failed; attempts may have been billed")
        output = json.loads(result.stdout)
        if not isinstance(output, dict) or not isinstance(output.get("rows"), list):
            raise SelectionError("paid arm returned invalid output")
        return output
    except (OSError, TypeError, ValueError, subprocess.TimeoutExpired) as exc:
        if isinstance(exc, SelectionError):
            raise
        raise SelectionError("paid arm failed; attempts may have been billed") from exc


def _validate_paid_rows(
    arm: Dict[str, Any], planned: List[Dict[str, Any]], draws: int, per_walk: int
) -> None:
    """Refuse partial, reordered or internally inconsistent arm outputs."""
    expected = [(item["key"], draw) for item in planned for draw in range(draws)]
    rows = arm.get("rows")
    if not isinstance(rows, list) or len(rows) != len(expected):
        raise SelectionError("paid arm rows do not match the plan")
    attempts = 0
    for row, (key, draw) in zip(rows, expected):
        if (
            not isinstance(row, dict)
            or row.get("key") != key
            or row.get("draw") != draw
        ):
            raise SelectionError("paid arm rows do not match the plan")
        hashes = row.get("request_hashes")
        count = row.get("attempts")
        if (
            isinstance(count, bool)
            or not isinstance(count, int)
            or not 1 <= count <= per_walk
            or not isinstance(hashes, list)
            or len(hashes) != count
            or any(
                not isinstance(h, str) or re.fullmatch(r"[0-9a-f]{64}", h) is None
                for h in hashes
            )
            or not isinstance(row.get("findings"), list)
            or row.get("error") is not False
            or row.get("timeout_fallback") is not False
        ):
            raise SelectionError("paid arm has incomplete or invalid measurements")
        attempts += count
    if arm.get("attempts") != attempts:
        raise SelectionError("paid arm attempt totals differ")


def paid_from_states(
    states: Dict[str, Dict[str, Any]],
    watched: Dict[str, str],
    tree_a: Path,
    tree_b: Path,
    draws: int,
    max_calls_per_walk: int,
    max_calls: int,
    pricing: Dict[str, Any],
    timeout: int,
    ledger_path: Path,
    run_id: str,
    base_url: str,
    context_window: int,
) -> Dict[str, Any]:
    """Preflight both arms before the first call, then execute sequentially.

    Monetary reservations assume declared provider rates and context limits are
    correct upper bounds. They are not a provider-side hard spending limit.
    """
    _require_paid_safeguards()
    if isinstance(timeout, bool) or not isinstance(timeout, int) or timeout <= 0:
        raise SelectionError("timeout must be positive")
    if not isinstance(base_url, str):
        raise SelectionError("provider endpoint must be explicit")
    try:
        endpoint = urlsplit(base_url)
        port = endpoint.port
    except ValueError as exc:
        raise SelectionError("invalid provider endpoint") from exc
    if (
        endpoint.scheme != "https"
        or any(char.isspace() or char == "\\" for char in base_url)
        or not endpoint.hostname
        or endpoint.username is not None
        or endpoint.password is not None
        or endpoint.query
        or endpoint.fragment
        or (port is not None and not 1 <= port <= 65535)
    ):
        raise SelectionError("invalid provider endpoint")
    policy = DeclaredSpendBudget(**pricing)
    if (
        isinstance(context_window, bool)
        or not isinstance(context_window, int)
        or context_window <= 0
        or pricing["max_input_tokens"] < context_window
    ):
        raise SelectionError("input allowance must cover the declared context window")
    taxonomy = Path("argumentation_analysis/data/argumentum_fallacies_taxonomy.csv")
    try:
        hashes = [
            hashlib.sha256((tree / taxonomy).read_bytes()).digest()
            for tree in (tree_a, tree_b)
        ]
    except OSError as exc:
        raise SelectionError("revision taxonomy missing") from exc
    if hashes[0] != hashes[1]:
        raise SelectionError("revision taxonomies differ")
    plan, first, second = _paired_states(
        states, watched, tree_a, tree_b, draws, max_calls_per_walk, max_calls
    )
    maximum_units = policy.per_attempt_units * plan["request_bound"]
    if maximum_units > policy.limit_units:
        raise SelectionError("declared maximum cost exceeds spending ceiling")
    maximum_usd = str(policy._dollars(maximum_units))
    PersistentSpendLedger.reserve(ledger_path, run_id, maximum_usd)
    arm_max = plan["request_bound"] // 2
    arm_pricing = {
        **pricing,
        "limit": str(policy._dollars(policy.per_attempt_units * arm_max)),
    }
    common = {
        "states": states,
        "watched": watched,
        "draws": draws,
        "max_calls_per_walk": max_calls_per_walk,
        "arm_max_calls": arm_max,
        "pricing": arm_pricing,
        "base_url": base_url,
    }
    arm_a = isolated_paid_arm(tree_a, {**common, "expected": first}, timeout)
    _validate_paid_rows(arm_a, first, draws, max_calls_per_walk)
    PersistentSpendLedger.record_arm(ledger_path, run_id, 0, arm_a["attempts"])
    arm_b = isolated_paid_arm(tree_b, {**common, "expected": second}, timeout)
    _validate_paid_rows(arm_b, second, draws, max_calls_per_walk)
    PersistentSpendLedger.record_arm(ledger_path, run_id, 1, arm_b["attempts"])
    if all(
        left["request_hashes"] == right["request_hashes"]
        for left, right in zip(arm_a["rows"], arm_b["rows"])
    ):
        raise SelectionError("paid arms emitted identical SDK request sequences")
    return {
        "plan": plan,
        "arms": [arm_a, arm_b],
        "declared_max_usd": maximum_usd,
    }


def require_recorded_units(state: Dict[str, Any], selected: List[str]) -> None:
    """Reject units absent from the recorded per-argument walk.

    This is a population guard, not a guarantee that a unit can be hydrated:
    callers must also resolve and validate the actual input text before a run.
    """
    coverage = state.get("analysis_coverage")
    record = (
        coverage.get("fallacy_per_argument") if isinstance(coverage, dict) else None
    )
    unit_ids = record.get("unit_ids") if isinstance(record, dict) else None
    if not isinstance(unit_ids, list) or not all(
        isinstance(unit_id, str) and unit_id for unit_id in unit_ids
    ):
        raise SelectionError("recorded walk units are missing or malformed")
    if len(set(unit_ids)) != len(unit_ids):
        raise SelectionError("recorded walk contains duplicate units")
    if len(set(selected)) != len(selected):
        raise SelectionError("selected units contain duplicates")
    if not set(selected).issubset(unit_ids):
        raise SelectionError("selected unit was not in the recorded walk")


def resolve_selected_inputs(
    state: Dict[str, Any], watched_record: Optional[str] = None
) -> Dict[str, str]:
    """Resolve selected units against the reconstructed recorded population.

    Returned text is private and must stay in memory or a gitignored artifact.
    A population that does not reproduce the recorded selector is not evidence.
    """
    selected = select_units(state, watched_record)
    if not selected:
        return {}
    population, kind = _common.resolve_population(state)
    if kind not in (_common.POPULATION_PRODUCTION, _common.POPULATION_MERGED_ONLY):
        raise SelectionError("recorded population cannot be reproduced")
    texts: Dict[str, str] = {}
    for unit in population:
        unit_id = getattr(unit, "unit_id", None)
        text = getattr(unit, "text", None)
        if unit_id in selected:
            if unit_id in texts or not isinstance(text, str) or not text.strip():
                raise SelectionError("selected unit is ambiguous or has no text")
            texts[unit_id] = text.strip()
    if len(texts) != len(selected):
        raise SelectionError("selected unit absent from reconstructed population")
    return {unit_id: texts[unit_id] for unit_id in selected}


def main(argv: Optional[List[str]] = None) -> int:
    """Run the offline plan or an explicitly requested guarded paid comparison."""
    parser = argparse.ArgumentParser(description="Paired quote-tail probe")
    parser.add_argument("mode", choices=["plan", "paid"])
    parser.add_argument("--states-dir", type=Path, required=True)
    parser.add_argument("--panel-file", type=Path, required=True)
    parser.add_argument("--tree-a", type=Path, required=True)
    parser.add_argument("--tree-b", type=Path, required=True)
    parser.add_argument("--watched", default=None)
    parser.add_argument("--draws", type=int, default=3)
    parser.add_argument("--max-calls-per-walk", type=int, required=True)
    parser.add_argument("--max-calls", type=int, required=True)
    parser.add_argument("--model")
    parser.add_argument("--max-input-tokens", type=int)
    parser.add_argument("--context-window", type=int)
    parser.add_argument("--max-output-tokens", type=int)
    parser.add_argument("--input-per-million")
    parser.add_argument("--output-per-million")
    parser.add_argument("--extra-per-call", default="0")
    parser.add_argument("--max-usd")
    parser.add_argument("--ledger", type=Path)
    parser.add_argument("--run-id")
    parser.add_argument("--base-url")
    parser.add_argument("--timeout", type=int, default=3600)
    args = parser.parse_args(argv)
    if args.mode == "paid":
        print(
            "paid execution disabled: accounting and pairing safeguards are incomplete",
            file=sys.stderr,
        )
        return 2
    try:
        panel, _ = _common.resolve_panel(args.states_dir, args.panel_file)
        if not panel or len(panel) > 26 or len(set(panel)) != len(panel):
            raise SelectionError("invalid panel population")
        states = {
            f"doc_{chr(ord('A') + index)}": _common.load_state(args.states_dir, doc)
            for index, doc in enumerate(panel)
        }
        watched = watched_spec(args.watched)
        if args.mode == "plan":
            plan = plan_from_states(
                states,
                watched,
                args.tree_a,
                args.tree_b,
                args.draws,
                args.max_calls_per_walk,
                args.max_calls,
            )
            output: Dict[str, Any] = {"mode": "scripted_plan", **plan}
        else:
            if (
                args.ledger is None
                or args.run_id is None
                or args.base_url is None
                or args.context_window is None
            ):
                raise SelectionError(
                    "ledger, run identifier, endpoint and context required"
                )
            pricing = {
                "model": args.model,
                "max_input_tokens": args.max_input_tokens,
                "max_output_tokens": args.max_output_tokens,
                "input_per_million": args.input_per_million,
                "output_per_million": args.output_per_million,
                "extra_per_call": args.extra_per_call,
                "limit": args.max_usd,
            }
            result = paid_from_states(
                states,
                watched,
                args.tree_a,
                args.tree_b,
                args.draws,
                args.max_calls_per_walk,
                args.max_calls,
                pricing,
                args.timeout,
                args.ledger,
                args.run_id,
                args.base_url,
                args.context_window,
            )
            output = {"mode": "paid", **result}
    except (OSError, ValueError, TypeError):
        # Exceptions can include private document identifiers or input text.
        message = (
            "paid comparison failed; attempts may have been billed"
            if args.mode == "paid"
            else "plan refused: invalid inputs or scripted comparison failed"
        )
        print(message, file=sys.stderr)
        return 2
    print(json.dumps(output, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
