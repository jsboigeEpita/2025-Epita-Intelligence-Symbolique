"""#4247 — the raw SDK call sites of the tracked tree.

The accounting point (``argumentation_analysis/services/llm_cache.py``)
counts the model requests that go through it. A site that calls the OpenAI
SDK directly — ``client.chat.completions.create(...)`` — bypasses it: no
counter, no usage, no cost. #4245 closed the SK-service half of this
population (a service built outside the package reached no counter); this is
the other half: the call sites that never build an SK service at all.

The census walks the **tracked** tree (the git INDEX, never the filesystem:
a filesystem walk reads seat-local untracked files CI never runs), outside
``tests/``, and requires every raw create site and every bare SDK client to be
either

- **routed** through the accounting point (no raw create site is left, and the
  accounting point is what answers), or
- **declared** in ``SDK_DECLARATIONS``, by file, by count, with its reason.

Precedent #1787: "0 clean" must be distinguishable from "0 unplugged". The
walker's own non-vacuity control asserts it SEES the funnel's create calls,
and a witness asserts that a raw call through the accounting point is
COUNTED (``get_usage_stats()``).

The population is pinned by file and by count: a site added to a declared
file, a site converted, a file removed — each reddens the pin below.
"""

import ast
from pathlib import Path
from typing import Dict, Iterator, List, Tuple

import pytest

from tests.support.tree_walk import iter_tracked_files

REPO_ROOT = Path(__file__).resolve().parents[4]
FUNNEL = "argumentation_analysis/services/llm_cache.py"

#: The bare SDK clients: building one is not a spend, but it is the way a raw
#: create site is reached — a client built and never asked spends nothing,
#: and one asked spends what nobody counted.
CLIENT_NAMES = {"OpenAI", "AsyncOpenAI", "AzureOpenAI"}

#: The accounting point's two entry points — the only ones that count.
ACCOUNTING_NAMES = {"cached_raw_chat_completion", "cached_raw_chat_completion_sync"}

# ─── The declarations ─────────────────────────────────────────────────────
#
# Each entry is ``file -> {"creates": n, "clients": [names], "kind": str,
# "reason": str}``. The counts are exact: a site added to a declared file
# reddens the pin.
#
# The student projects are STANDALONE: their directory is not an importable
# package (its name starts with a digit) and the file imports nothing from
# ``argumentation_analysis`` (measured: no ``argumentation_analysis`` token
# in the four files). Building the accounting point there would make a
# standalone project depend on a sibling directory it cannot import when it
# is run on its own. The trunk's integrated copy of each project goes through
# the factory, which the package guards already cover (#4245 pinned the same
# population for the SK services).
#
# The adversarial validator calls the MODULE-LEVEL API
# (``openai.chat.completions.create``), not a client: the accounting point
# takes a client, so routing it would mean rewriting the tool's shape. It is
# a manual validation tool, run on demand, not an instrument of the panel.
#
# The key probe builds a client and asks nothing: it checks that the key
# works, and its answer is the check itself.
#
# The package's own clients are declared too: each is handed to the accounted
# path, except the embeddings one — the embedding endpoint is not a chat
# completion, so it is outside this census and carries its own issue.
SDK_DECLARATIONS: Dict[str, Dict[str, object]] = {
    "1_2_7_argumentation_dialogique/enhanced_argumentation_main.py": {
        "creates": 1,
        "clients": ["OpenAI"],
        "kind": "standalone",
        "reason": "standalone student project — imports nothing from the trunk",
    },
    "1_2_7_argumentation_dialogique/first_try/argumentation_main.py": {
        "creates": 1,
        "clients": ["OpenAI"],
        "kind": "standalone",
        "reason": "standalone student project — imports nothing from the trunk",
    },
    "2.3.2-detection-sophismes/classify_with_chatgpt.py": {
        "creates": 1,
        "clients": [],
        "kind": "standalone",
        "reason": "standalone student project — imports nothing from the trunk",
    },
    "2.3.3-generation-contre-argument/counter_agent/llm/llm_generator.py": {
        "creates": 6,
        "clients": ["AsyncOpenAI", "OpenAI"],
        "kind": "standalone",
        "reason": "standalone student project — imports nothing from the trunk",
    },
    "argumentation_analysis/core/llm_service.py": {
        "creates": 0,
        "clients": ["AsyncOpenAI"],
        "kind": "accounted_client",
        "reason": "the client is handed to AccountedOpenAIChatCompletion (#4239)",
    },
    "argumentation_analysis/core/utils/network_utils.py": {
        "creates": 0,
        "clients": ["AsyncOpenAI"],
        "kind": "accounted_client",
        "reason": "the builder; every consumer routes its call through the seam",
    },
    "argumentation_analysis/nlp/embedding_utils.py": {
        "creates": 0,
        "clients": ["OpenAI"],
        "kind": "embeddings",
        "reason": "the embedding endpoint, not a chat completion — outside this census",
    },
    "argumentation_analysis/orchestration/invoke_callables.py": {
        "creates": 0,
        "clients": ["OpenAI", "OpenAI"],
        "kind": "accounted_client",
        "reason": "both clients feed cached_raw_chat_completion_sync (#2324)",
    },
    "argumentation_analysis/services/ai_shield/layers/llm_validator.py": {
        "creates": 0,
        "clients": ["OpenAI"],
        "kind": "accounted_client",
        "reason": "the validator calls cached_raw_chat_completion_sync",
    },
    "argumentation_analysis/services/llm_cache.py": {
        "creates": 6,
        "clients": [],
        "kind": "funnel",
        "reason": "the accounting point itself — the live calls it counts",
    },
    "scripts/validation/adversarial_validator/llm.py": {
        "creates": 1,
        "clients": [],
        "kind": "module_level_api",
        "reason": "manual validation tool — calls the module-level API",
    },
    "scripts/validation/adversarial_validator/presets/basic.py": {
        "creates": 1,
        "clients": [],
        "kind": "module_level_api",
        "reason": "manual validation tool — calls the module-level API",
    },
    "scripts/validation/adversarial_validator/presets/complex_prompts.py": {
        "creates": 1,
        "clients": [],
        "kind": "module_level_api",
        "reason": "manual validation tool — calls the module-level API",
    },
    "scripts/validation/validate_openai_key.py": {
        "creates": 0,
        "clients": ["OpenAI"],
        "kind": "probe",
        "reason": "key probe — builds a client, asks nothing",
    },
}

#: The routed sites: the scripts of the trunk that spend the cluster's key.
#: Their raw call is routed through the accounting point, so the census must
#: find NO raw create site in them, and the accounting point must be what
#: answers — the number of its calls is pinned.
ROUTED_SITES: Dict[str, int] = {
    "project_core/rhetorical_analysis_from_scripts/unified_production_analyzer.py": 1,
    "scripts/baseline_0shot.py": 1,
    "scripts/compare_fallacy_detection_modes.py": 2,
    "scripts/panel/reader_alone.py": 1,
    "scripts/panel/run_reason_witness_4272.py": 2,
    "scripts/probe_anthropic_thinking.py": 1,
    "scripts/run_capstone_c1.py": 1,
    "scripts/run_fb28_quality_headtohead.py": 1,
    "scripts/run_fb29_agentic_headtohead.py": 2,
    "scripts/run_fb32_decast_variance.py": 1,
    "scripts/scda_deepsynthesis_vs_baseline.py": 2,
}

#: A floor, not a figure: 1352 tracked files outside ``tests/`` measured on
#: 2026-12-28 (the tree counted, the package included).
TRACKED_FILES_MIN = 1200


def _parse_loud(py: Path) -> ast.Module:
    """Parse a tracked file, FAILING the census on a SyntaxError.

    A census that cannot read a file it counts in its population must say
    so, not measure a smaller tree.
    """
    return ast.parse(py.read_text(encoding="utf-8-sig"), filename=str(py))


def _create_sites(tree: ast.Module) -> List[int]:
    """The lines of the ``<client>.chat.completions.create`` calls of a file."""
    lines: List[int] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        chain: List[str] = []
        while isinstance(func, ast.Attribute):
            chain.append(func.attr)
            func = func.value
        if isinstance(func, ast.Name):
            chain.append(func.id)
        if (
            len(chain) >= 4
            and chain[0] == "create"
            and chain[1] == "completions"
            and chain[2] == "chat"
        ):
            lines.append(node.lineno)
    return sorted(lines)


def _client_constructions(tree: ast.Module) -> List[str]:
    """The bare SDK clients a file builds."""
    return sorted(
        node.func.id
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id in CLIENT_NAMES
    )


def _accounting_calls(tree: ast.Module) -> int:
    """The calls a file makes to the accounting point."""
    return sum(
        1
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id in ACCOUNTING_NAMES
    )


def _tracked_outside_tests(root: Path) -> Iterator[Path]:
    """The tracked ``.py`` files of the tree, minus ``tests/``."""
    for py in iter_tracked_files(root, "*.py"):
        if py.relative_to(root).parts[0] == "tests":
            continue
        yield py


_CENSUS: Dict[str, Tuple[List[int], List[str]]] = {}


def _census() -> Dict[str, Tuple[List[int], List[str]]]:
    """``{file: (create lines, bare clients)}`` of the tracked tree."""
    if not _CENSUS:
        for py in _tracked_outside_tests(REPO_ROOT):
            tree = _parse_loud(py)
            creates = _create_sites(tree)
            clients = _client_constructions(tree)
            if creates or clients:
                _CENSUS[py.relative_to(REPO_ROOT).as_posix()] = (creates, clients)
    return _CENSUS


class TestEveryRawSiteIsRoutedOrDeclared:
    def test_no_undeclared_raw_create_site(self) -> None:
        """A raw create site spends tokens no counter sees — fail, naming
        file and line."""
        undeclared = {
            path: creates
            for path, (creates, _clients) in _census().items()
            if creates and path not in SDK_DECLARATIONS
        }
        assert not undeclared, (
            "chat.completions.create call site(s) that bypass the accounting "
            "point (#4247 — route them through cached_raw_chat_completion / "
            "_sync), or declare the file in SDK_DECLARATIONS with its reason: "
            f"{undeclared}"
        )

    def test_no_undeclared_bare_client(self) -> None:
        """A bare SDK client is the way a raw site is reached: it must be
        declared too, even when the file asks nothing (a probe). A routed
        file is declared by its routing."""
        undeclared = {
            path: clients
            for path, (_creates, clients) in _census().items()
            if clients and path not in SDK_DECLARATIONS and path not in ROUTED_SITES
        }
        assert not undeclared, (
            "bare SDK client construction(s) that are not declared (#4247): "
            f"{undeclared}"
        )

    def test_the_declarations_are_exact(self) -> None:
        """The pin is exact: a declared file holds the sites it declares, and
        only those. A site added, converted or removed leaves a dead pin."""
        census = _census()
        for path, declared in SDK_DECLARATIONS.items():
            creates, clients = census.get(path, ([], []))
            assert len(creates) == int(declared["creates"]), (
                f"{path} holds {len(creates)} raw create site(s), the pin "
                f"declares {declared['creates']} — update SDK_DECLARATIONS "
                "(#4247)"
            )
            assert clients == list(declared["clients"]), (
                f"{path} builds {clients}, the pin declares "
                f"{declared['clients']} — update SDK_DECLARATIONS (#4247)"
            )

    def test_every_declaration_carries_its_reason(self) -> None:
        """An exemption without a reason is a hole with a name."""
        for path, declared in SDK_DECLARATIONS.items():
            reason = str(declared.get("reason", "")).strip()
            assert reason, f"{path} is declared without a reason (#4247)"
            kind = str(declared.get("kind", "")).strip()
            assert kind, f"{path} is declared without a kind (#4247)"

    def test_the_routed_sites_hold_no_raw_call(self) -> None:
        """The routed files must hold no raw create site: the accounting
        point is what answers now."""
        census = _census()
        for path in ROUTED_SITES:
            creates, _clients = census.get(path, ([], []))
            assert not creates, (
                f"{path} still calls chat.completions.create at {creates} — "
                "route it through the accounting point (#4247)"
            )

    def test_every_routed_site_calls_the_accounting_point(self) -> None:
        """No raw call is not enough: the file must actually ASK the
        accounting point, or it spends nothing and counts nothing."""
        for path, expected in ROUTED_SITES.items():
            py = REPO_ROOT / path
            assert py.exists(), f"{path} is not in the tree (#4247)"
            calls = _accounting_calls(_parse_loud(py))
            assert calls == expected, (
                f"{path} calls the accounting point {calls} time(s), the pin "
                f"declares {expected} — update ROUTED_SITES (#4247)"
            )

    def test_the_census_sees_the_funnel(self) -> None:
        """Non-vacuity (#1787 precedent): the walker must SEE the funnel's
        own create calls, or the counts above are a false 0."""
        funnel = [
            path
            for path in iter_tracked_files(REPO_ROOT, "*.py")
            if path.relative_to(REPO_ROOT).as_posix() == FUNNEL
        ]
        assert funnel, f"the funnel ({FUNNEL}) is not in the tracked index"
        creates = _create_sites(_parse_loud(funnel[0]))
        assert len(creates) >= 2, (
            f"the funnel holds {len(creates)} create call(s), expected its "
            "async + sync live calls — the walker reads a different shape"
        )

    def test_the_walk_walked(self) -> None:
        """An absence is worth what the walk that produced it is worth."""
        walked = sum(1 for _ in _tracked_outside_tests(REPO_ROOT))
        assert walked > TRACKED_FILES_MIN, (
            f"walk amputated: {walked} tracked files outside tests/, "
            f"floor {TRACKED_FILES_MIN}"
        )


class TestARoutedRawCallIsCounted:
    """DoD 3 — a raw call outside the package is counted."""

    def test_a_raw_call_through_the_accounting_point_is_counted(self) -> None:
        from argumentation_analysis.services.llm_cache import (
            cached_raw_chat_completion_sync,
            get_usage_stats,
            reset_usage_stats,
        )

        class _Usage:
            prompt_tokens = 11
            completion_tokens = 7
            cost = None

        class _Message:
            content = "OK"

        class _Choice:
            message = _Message()
            finish_reason = "stop"

        class _Response:
            usage = _Usage()
            choices = [_Choice()]

        class _Completions:
            def create(self, **_kwargs: object) -> _Response:
                return _Response()

        class _Chat:
            completions = _Completions()

        class _Client:
            chat = _Chat()

        reset_usage_stats()
        cached_raw_chat_completion_sync(
            _Client(), model="fake-model", messages=[{"role": "user", "content": "x"}]
        )
        stats = get_usage_stats()
        calls = sum(
            int(bucket.get("calls", 0))
            for bucket in stats.values()
            if isinstance(bucket, dict)
        )
        assert calls == 1, (
            "the raw call reached the accounting point but no counter saw it: "
            f"{stats}"
        )
        tokens = sum(
            int(bucket.get("prompt_tokens", 0))
            for bucket in stats.values()
            if isinstance(bucket, dict)
        )
        assert tokens == 11, f"the prompt tokens were not accounted: {stats}"
        reset_usage_stats()

    def test_the_reader_of_4203_is_counted(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """DoD 3 on a real routed site: the reader of #4203 asks its client
        through the accounting point, the counter sees the request, and the
        client receives the parameters it received before the routing."""
        import sys
        import types

        from argumentation_analysis.services import llm_cache
        from scripts.panel import reader_alone

        seen: Dict[str, object] = {}

        class _Message:
            content = '{"ok": true}'

        class _Choice:
            finish_reason = "stop"
            message = _Message()

        class _Response:
            usage = None
            choices = [_Choice()]

        def _create(**kwargs: object) -> _Response:
            seen["create"] = kwargs
            return _Response()

        client = types.SimpleNamespace(
            chat=types.SimpleNamespace(
                completions=types.SimpleNamespace(create=_create)
            )
        )
        monkeypatch.setitem(
            sys.modules, "openai", types.SimpleNamespace(OpenAI=lambda **_kw: client)
        )
        monkeypatch.setenv("SYNTHETIC_KEY", "unused")
        monkeypatch.setenv("LLM_CACHE_MODE", "off")
        routes = {"remote": ("https://example.invalid/v1", "SYNTHETIC_KEY")}

        llm_cache.reset_usage_stats()
        answer = reader_alone.live_call("remote", "p", routes=routes)
        assert answer == {"ok": True}, "the reader's answer changed shape"
        sent = seen["create"]
        assert (
            isinstance(sent, dict) and sent.get("max_tokens") == 20000
        ), f"the client did not receive the reader's parameters: {sent}"
        assert (
            isinstance(sent, dict) and "temperature" not in sent
        ), f"a remote model was asked with a temperature: {sent}"
        stats = llm_cache.get_usage_stats()
        calls = sum(
            int(bucket.get("calls", 0))
            for bucket in stats.values()
            if isinstance(bucket, dict)
        )
        assert calls == 1, (
            "the reader's request reached the client but no counter saw it: " f"{stats}"
        )
        llm_cache.reset_usage_stats()


class TestTheRoutedReaderStaysLive:
    """The routing sends the reader through the accounting point, which reads
    the LLM cassette when one is set. A reading taken from a cassette is not
    a live reading: the experiment is refused, never answered from a
    recording."""

    def test_a_set_cassette_refuses_the_reading(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from scripts.panel import reader_alone

        monkeypatch.setenv("LLM_CACHE_MODE", "record")
        routes = {"remote": ("https://example.invalid/v1", "SYNTHETIC_KEY")}
        with pytest.raises(reader_alone.InvalidExperiment) as refusal:
            reader_alone.live_call("remote", "p", routes=routes)
        assert "cassette" in str(refusal.value), (
            "the refusal does not say why: " f"{refusal.value}"
        )

    def test_an_unset_cassette_reads_live(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The control: with the mode off the reader asks its client."""
        import sys
        import types

        from argumentation_analysis.services import llm_cache
        from scripts.panel import reader_alone

        class _Message:
            content = '{"ok": true}'

        class _Choice:
            finish_reason = "stop"
            message = _Message()

        class _Response:
            usage = None
            choices = [_Choice()]

        client = types.SimpleNamespace(
            chat=types.SimpleNamespace(
                completions=types.SimpleNamespace(create=lambda **_kw: _Response())
            )
        )
        monkeypatch.setitem(
            sys.modules, "openai", types.SimpleNamespace(OpenAI=lambda **_kw: client)
        )
        monkeypatch.setenv("SYNTHETIC_KEY", "unused")
        monkeypatch.setenv("LLM_CACHE_MODE", "off")
        routes = {"remote": ("https://example.invalid/v1", "SYNTHETIC_KEY")}

        llm_cache.reset_usage_stats()
        answer = reader_alone.live_call("remote", "p", routes=routes)
        assert answer == {"ok": True}
        llm_cache.reset_usage_stats()


if __name__ == "__main__":  # pragma: no cover
    pytest.main([__file__])
