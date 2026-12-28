"""Selection contract for the unfinished paired probe (#3741)."""

import asyncio
from types import SimpleNamespace

import pytest

from scripts.panel import _common

from scripts.panel.quote_tail_probe_3741 import (
    BudgetedTransport,
    CallBudget,
    DeclaredSpendBudget,
    GuardedCompletions,
    SelectionError,
    build_plan,
    compare_arms,
    fingerprint_unit,
    hydrate_population,
    isolated_plan,
    isolated_scripted_arm,
    main,
    measure_justification,
    paid_arm,
    paid_from_states,
    plan_from_states,
    require_recorded_units,
    resolve_selected_inputs,
    select_units,
    scripted_plan,
    select_panel_inputs,
    watched_spec,
)


def test_comparison_requires_paired_inputs_and_distinct_asks():
    first = {"key": "unit1", "inputs_sha": "input", "prompt_sha": "a"}
    second = {**first, "prompt_sha": "b"}
    compare_arms([first], [second])
    for left, right, reason in [
        ([], [], "empty"),
        ([first, first], [second, second], "duplicate"),
        ([first], [{**second, "key": "unit2"}], "ordered units"),
        ([first], [{**second, "inputs_sha": "other"}], "same inputs"),
        ([first], [first], "same asks"),
        ([{"key": "unit1"}], [{"key": "unit1"}], "malformed"),
    ]:
        with pytest.raises(SelectionError, match=reason):
            compare_arms(left, right)


def test_request_fingerprints_are_order_sensitive_and_hide_text():
    inputs = {"unit": "private synthetic unit", "author": "speaker"}
    requests = [{"role": "system", "content": "a"}, {"role": "user", "content": "b"}]
    first = fingerprint_unit("doc_A/unit1", inputs, requests)
    reversed_asks = fingerprint_unit("doc_A/unit1", inputs, list(reversed(requests)))
    assert first["inputs_sha"] == reversed_asks["inputs_sha"]
    assert first["prompt_sha"] != reversed_asks["prompt_sha"]
    assert "private synthetic unit" not in repr(first)
    with pytest.raises(SelectionError, match="empty"):
        fingerprint_unit("doc_A/unit1", inputs, [])
    with pytest.raises(SelectionError, match="not JSON"):
        fingerprint_unit("doc_A/unit1", {"x": object()}, requests)


def test_service_capture_includes_roles_content_and_settings():
    from semantic_kernel.connectors.ai.open_ai import OpenAIChatPromptExecutionSettings
    from semantic_kernel.contents import ChatHistory

    from scripts.panel.replay_quote_tail_3741 import _capture_chat_request

    history = ChatHistory()
    history.add_system_message("synthetic system")
    history.add_user_message("synthetic user")
    settings = OpenAIChatPromptExecutionSettings(max_tokens=32)
    captured = _capture_chat_request("get_chat_message_content", history, settings, {})
    assert [message["role"] for message in captured["messages"]] == ["system", "user"]
    assert "synthetic system" in str(captured["messages"])
    assert captured["settings"]["max_tokens"] == 32
    altered = _capture_chat_request(
        "get_chat_message_content",
        history,
        OpenAIChatPromptExecutionSettings(max_tokens=64),
        {},
    )
    assert (
        fingerprint_unit("u", {"x": 1}, [captured])["prompt_sha"]
        != fingerprint_unit("u", {"x": 1}, [altered])["prompt_sha"]
    )
    with pytest.raises(ValueError, match="unsupported"):
        _capture_chat_request("method", history, object(), {})


async def test_capture_walk_uses_real_settings_and_registered_functions():
    from argumentation_analysis.plugins.fallacy_workflow_plugin import (
        FallacyWorkflowPlugin,
    )
    from scripts.panel.replay_quote_tail_3741 import walk

    requests = []
    sdk_requests = []
    prompts, error = await walk(
        FallacyWorkflowPlugin,
        "A synthetic argument.",
        [],
        {},
        None,
        captured_requests=requests,
        captured_sdk_requests=sdk_requests,
    )
    assert not error
    assert prompts and len(requests) == len(prompts)
    assert requests[0]["function_choice_behavior"]["type_"] == "none"
    descent = [r for r in requests if r["method"] == "get_chat_message_contents"]
    assert descent
    assert all(r["function_choice_behavior"]["type_"] == "auto" for r in descent)
    assert all(r["kernel_functions"] for r in descent)
    assert all(r["configured_settings"]["tools"] for r in descent)
    assert requests[0]["configured_settings"]["tools"] is None
    assert len(sdk_requests) == len(requests)
    assert sdk_requests[0]["model"] == "synthetic"
    assert sdk_requests[0]["messages"]
    assert all(r.get("tools") for r in sdk_requests[1:])


async def test_declared_spend_reserves_worst_case_even_on_failure():
    attempts = []

    async def transport():
        attempts.append(1)
        raise RuntimeError("failed attempt")

    budget = DeclaredSpendBudget("synthetic", 1000, 100, "10", "20", "0.001", "0.026")
    request = {"model": "synthetic", "max_tokens": 100}
    for invalid in (
        {"model": "other", "max_tokens": 100},
        {"model": "synthetic"},
        {"model": "synthetic", "max_tokens": 101},
        {"model": "synthetic", "max_tokens": 1, "n": 2},
    ):
        with pytest.raises(SelectionError):
            await budget.invoke(invalid, transport)
    results = await asyncio.gather(
        *(budget.invoke(request, transport) for _ in range(3)), return_exceptions=True
    )
    assert sum(isinstance(result, RuntimeError) for result in results) == 2
    assert sum(isinstance(result, SelectionError) for result in results) == 1
    assert len(attempts) == 2
    assert str(budget.reserved) == "0.026"
    with pytest.raises(SelectionError):
        DeclaredSpendBudget("synthetic", 1000, 100, "NaN", "1", "0", "1")
    with pytest.raises(SelectionError):
        DeclaredSpendBudget("synthetic", 1000, 100, 1.0, "1", "0", "1")

    from decimal import localcontext

    with localcontext() as context:
        context.prec = 3
        exact = DeclaredSpendBudget("synthetic", 1, 1, "0.0000001", "0", "0", "1")
        assert exact.per_attempt_units == 1
        await exact.invoke(
            {"model": "synthetic", "max_tokens": 1}, lambda: asyncio.sleep(0)
        )
        assert exact.reserved_units == 1


def test_persistent_reservations_survive_retry_and_serialize_concurrency(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    from scripts.panel.quote_tail_probe_3741 import PersistentSpendLedger

    path = tmp_path / "ledger.sqlite"
    PersistentSpendLedger.create(path, "0.03")
    with pytest.raises(FileExistsError):
        PersistentSpendLedger.create(path, "1")

    def reserve(index):
        try:
            PersistentSpendLedger.reserve(path, f"{index:032x}", "0.02")
            return True
        except SelectionError:
            return False

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(reserve, [1, 2])) == [False, True]
    with pytest.raises(SelectionError, match="ceiling"):
        PersistentSpendLedger.reserve(path, "f" * 32, "0.011")
    PersistentSpendLedger.reserve(path, "e" * 32, "0.01")
    with pytest.raises(SelectionError):
        PersistentSpendLedger.reserve(path, "e" * 32, "0.01")
    for value in ("NaN", "0", "0.0000000000001", "0.010000000000000000000000000001"):
        with pytest.raises(SelectionError):
            PersistentSpendLedger._amount(value)
    from decimal import localcontext

    with localcontext() as context:
        context.prec = 3
        assert PersistentSpendLedger._amount("0.012345678901") == 12345678901


def test_paid_preflight_refuses_before_launch_and_splits_budget(tmp_path, monkeypatch):
    from scripts.panel import quote_tail_probe_3741 as probe

    compile(probe._PAID_CHILD_SCRIPT, "<paid-child>", "exec")
    monkeypatch.setattr(probe, "_require_paid_safeguards", lambda: None)
    ledger = tmp_path / "ledger.sqlite"
    probe.PersistentSpendLedger.create(ledger, "1")
    trees = [tmp_path / "a", tmp_path / "b"]
    for tree in trees:
        data = tree / "argumentation_analysis" / "data"
        data.mkdir(parents=True)
        (data / "argumentum_fallacies_taxonomy.csv").write_text("synthetic")
    records = [{"key": "doc_A/unit1", "inputs_sha": "same", "prompt_sha": "x"}]
    plan = {"units": 1, "request_bound": 4}
    monkeypatch.setattr(probe, "_paired_states", lambda *args: (plan, records, records))
    calls = []

    def isolated(tree, payload, timeout):
        calls.append((tree, payload, timeout))
        return {
            "rows": [
                {
                    "key": "doc_A/unit1",
                    "draw": 0,
                    "attempts": 1,
                    "request_hashes": [("a" if len(calls) == 1 else "b") * 64],
                    "findings": [],
                    "error": False,
                    "timeout_fallback": False,
                }
            ],
            "attempts": 1,
            "reserved_usd": "0.013",
        }

    monkeypatch.setattr(probe, "isolated_paid_arm", isolated)
    pricing = {
        "model": "synthetic",
        "max_input_tokens": 1000,
        "max_output_tokens": 100,
        "input_per_million": "10",
        "output_per_million": "20",
        "extra_per_call": "0.001",
        "limit": "0.051",
    }
    with pytest.raises(SelectionError, match="maximum cost"):
        paid_from_states(
            {},
            {},
            *trees,
            1,
            2,
            4,
            pricing,
            60,
            ledger,
            "1" * 32,
            "https://example.invalid/v1",
            1000,
        )
    assert calls == []
    with pytest.raises(SelectionError, match="context window"):
        paid_from_states(
            {},
            {},
            *trees,
            1,
            2,
            4,
            pricing,
            60,
            ledger,
            "1" * 32,
            "https://example.invalid/v1",
            1001,
        )
    assert calls == []
    pricing["limit"] = "0.052"
    result = paid_from_states(
        {},
        {},
        *trees,
        1,
        2,
        4,
        pricing,
        60,
        ledger,
        "1" * 32,
        "https://example.invalid/v1",
        1000,
    )
    assert len(calls) == 2
    assert all(call[1]["arm_max_calls"] == 2 for call in calls)
    assert all(call[1]["pricing"]["limit"] == "0.026" for call in calls)
    assert all(call[1]["base_url"] == "https://example.invalid/v1" for call in calls)
    assert result["declared_max_usd"] == "0.052"
    for endpoint in (
        "http://example.invalid",
        "https://user:secret@example.invalid",
        "https://example.invalid/?key=secret",
    ):
        with pytest.raises(SelectionError, match="endpoint"):
            paid_from_states(
                {}, {}, *trees, 1, 2, 4, pricing, 60, ledger, "3" * 32, endpoint, 1000
            )
    calls.clear()
    with pytest.raises(SelectionError, match="already reserved"):
        paid_from_states(
            {},
            {},
            *trees,
            1,
            2,
            4,
            pricing,
            60,
            ledger,
            "1" * 32,
            "https://example.invalid/v1",
            1000,
        )
    assert calls == []

    def fail_second(tree, payload, timeout):
        if calls:
            raise SelectionError("synthetic timeout")
        return isolated(tree, payload, timeout)

    monkeypatch.setattr(probe, "isolated_paid_arm", fail_second)
    with pytest.raises(SelectionError, match="timeout"):
        paid_from_states(
            {},
            {},
            *trees,
            1,
            2,
            4,
            pricing,
            60,
            ledger,
            "2" * 32,
            "https://example.invalid/v1",
            1000,
        )
    with probe.sqlite3.connect(ledger) as db:
        assert db.execute(
            "SELECT arm, attempts FROM observations WHERE run_id = ?", ("2" * 32,)
        ).fetchall() == [(0, 1)]
        assert db.execute(
            "SELECT count(*) FROM reservations WHERE run_id = ?", ("2" * 32,)
        ).fetchone() == (1,)
    (
        trees[1]
        / "argumentation_analysis"
        / "data"
        / "argumentum_fallacies_taxonomy.csv"
    ).write_text("different")
    calls.clear()
    with pytest.raises(SelectionError, match="taxonomies differ"):
        paid_from_states(
            {},
            {},
            *trees,
            1,
            2,
            4,
            pricing,
            60,
            ledger,
            "1" * 32,
            "https://example.invalid/v1",
            1000,
        )
    assert calls == []


def test_paid_rows_refuse_partial_reordered_and_inconsistent_results():
    from scripts.panel import quote_tail_probe_3741 as probe

    row = {
        "key": "doc_A/unit1",
        "draw": 0,
        "attempts": 1,
        "request_hashes": ["a" * 64],
        "findings": [],
        "error": False,
        "timeout_fallback": False,
    }
    planned = [{"key": "doc_A/unit1"}]
    probe._validate_paid_rows({"rows": [row], "attempts": 1}, planned, 1, 2)
    for arm in (
        {"rows": [], "attempts": 0},
        {"rows": [{**row, "draw": 1}], "attempts": 1},
        {"rows": [{**row, "error": True}], "attempts": 1},
        {"rows": [{**row, "request_hashes": ["bad"]}], "attempts": 1},
        {"rows": [row], "attempts": 2},
    ):
        with pytest.raises(SelectionError):
            probe._validate_paid_rows(arm, planned, 1, 2)


async def test_paid_arm_returns_measures_and_detects_swallowed_guard_refusal():
    attempts = []

    async def create(**kwargs):
        attempts.append(kwargs)
        return "ok"

    endpoint = SimpleNamespace(create=create)
    service = SimpleNamespace(
        client=SimpleNamespace(
            max_retries=0, chat=SimpleNamespace(completions=endpoint)
        )
    )
    passage = "a synthetic passage with enough words to reach the run threshold"
    population = [
        {
            "key": "doc_A/unit1",
            "text": f'claim [quote: "{passage}"]',
            "statements": [],
            "frame": {},
            "author": None,
        }
    ]
    spend = DeclaredSpendBudget("synthetic", 1000, 100, "10", "20", "0.001", "1")

    async def walker(text, unit_id, svc, taxonomy, **kwargs):
        await svc.client.chat.completions.create(model="synthetic", max_tokens=10)
        return {"fallacies": [{"justification": passage}]}

    rows = await paid_arm(
        walker, service, "synthetic", population, 2, CallBudget(2), 1, spend
    )
    assert len(attempts) == len(rows) == 2
    assert all(row["findings"][0]["whole"] for row in rows)
    assert passage not in repr(rows)
    assert endpoint.create is create

    async def swallowing_walker(text, unit_id, svc, taxonomy, **kwargs):
        for _ in range(2):
            try:
                await svc.client.chat.completions.create(
                    model="synthetic", max_tokens=10
                )
            except SelectionError:
                pass
        return {"fallacies": []}

    with pytest.raises(SelectionError, match="guard refused"):
        await paid_arm(
            swallowing_walker,
            service,
            "synthetic",
            population,
            1,
            CallBudget(1),
            1,
            spend,
        )
    assert endpoint.create is create

    async def failing_create(**kwargs):
        raise RuntimeError("synthetic transport failure")

    endpoint.create = failing_create

    async def swallowing_transport_failure(text, unit_id, svc, taxonomy, **kwargs):
        try:
            await svc.client.chat.completions.create(model="synthetic", max_tokens=10)
        except RuntimeError:
            pass
        return {"fallacies": []}

    with pytest.raises(SelectionError, match="SDK request failed"):
        await paid_arm(
            swallowing_transport_failure,
            service,
            "synthetic",
            population,
            1,
            CallBudget(1),
            1,
            spend,
        )
    assert endpoint.create is failing_create
    endpoint.create = create

    async def incomplete_walker(text, unit_id, svc, taxonomy, **kwargs):
        await svc.client.chat.completions.create(model="synthetic", max_tokens=10)
        return {"fallacies": [], "timed_out_fallback": True}

    with pytest.raises(SelectionError, match="incomplete"):
        await paid_arm(
            incomplete_walker,
            service,
            "synthetic",
            population,
            1,
            CallBudget(1),
            1,
            spend,
        )

    warnings = [0]

    async def warning_walker(text, unit_id, svc, taxonomy, **kwargs):
        await svc.client.chat.completions.create(model="synthetic", max_tokens=10)
        warnings[0] += 1
        return {"fallacies": []}

    with pytest.raises(SelectionError, match="warning"):
        await paid_arm(
            warning_walker,
            service,
            "synthetic",
            population,
            1,
            CallBudget(1),
            1,
            spend,
            warning_count=lambda: warnings[0],
        )

    async def capped_walker(text, unit_id, svc, taxonomy, **kwargs):
        await svc.client.chat.completions.create(model="synthetic", max_tokens=10)
        return {"fallacies": [], "descent_budget_exceeded": True}

    with pytest.raises(SelectionError, match="incomplete"):
        await paid_arm(
            capped_walker, service, "synthetic", population, 1, CallBudget(1), 1, spend
        )


async def test_sdk_guard_counts_attempts_and_refuses_unsafe_requests():
    attempts = []

    async def create(**kwargs):
        attempts.append(kwargs)
        raise RuntimeError("failed attempt")

    client = SimpleNamespace(
        max_retries=0,
        chat=SimpleNamespace(completions=SimpleNamespace(create=create)),
    )
    total = CallBudget(2)
    guard = GuardedCompletions(client, total, CallBudget(2))
    for kwargs in ({"stream": True}, {"messages": [object()]}):
        with pytest.raises(SelectionError):
            await guard.create(**kwargs)
    assert total.attempted == 0
    client.max_retries = 1
    with pytest.raises(SelectionError, match="retries"):
        await guard.create(messages=[])
    client.max_retries = 0
    results = await asyncio.gather(
        *(guard.create(messages=[{"content": "private"}]) for _ in range(3)),
        return_exceptions=True,
    )
    assert sum(isinstance(result, RuntimeError) for result in results) == 2
    assert sum(isinstance(result, SelectionError) for result in results) == 1
    assert len(attempts) == total.attempted == len(guard.request_hashes) == 2
    assert "private" not in repr(guard.request_hashes)


async def test_sdk_guard_wraps_real_connector_without_network(monkeypatch):
    import httpx2
    from openai import AsyncOpenAI
    from semantic_kernel.connectors.ai.open_ai import (
        OpenAIChatCompletion,
        OpenAIChatPromptExecutionSettings,
    )
    from semantic_kernel.contents import ChatHistory
    from semantic_kernel.exceptions.service_exceptions import ServiceResponseException

    received = []

    async def respond(request):
        received.append(request)
        return httpx2.Response(
            200,
            json={
                "id": "synthetic",
                "object": "chat.completion",
                "created": 0,
                "model": "synthetic",
                "choices": [
                    {
                        "index": 0,
                        "finish_reason": "stop",
                        "message": {"role": "assistant", "content": "ok"},
                    }
                ],
            },
        )

    async with httpx2.AsyncClient(transport=httpx2.MockTransport(respond)) as http:
        client = AsyncOpenAI(
            api_key="synthetic",
            base_url="https://example.invalid/v1",
            max_retries=0,
            http_client=http,
        )
        endpoint = client.chat.completions
        guard = GuardedCompletions(client, CallBudget(1), CallBudget(1))
        monkeypatch.setattr(endpoint, "create", guard.create)
        service = OpenAIChatCompletion(ai_model_id="synthetic", async_client=client)
        history = ChatHistory()
        history.add_user_message("private synthetic message")
        settings = OpenAIChatPromptExecutionSettings(max_tokens=10)
        response = await service.get_chat_message_contents(history, settings)
        assert str(response[0]) == "ok"
        assert len(received) == len(guard.request_hashes) == 1
        assert "private" not in repr(guard.request_hashes)
        with pytest.raises(ServiceResponseException) as failure:
            await service.get_chat_message_contents(history, settings)
        assert isinstance(failure.value.__cause__, SelectionError)
        assert len(received) == 1


async def test_call_budget_reserves_attempts_before_concurrent_transport_calls():
    budget = CallBudget(2)
    calls = []

    async def transport():
        calls.append(1)
        await asyncio.sleep(0)
        raise RuntimeError("failed attempt")

    results = await asyncio.gather(
        *(budget.invoke(transport) for _ in range(3)), return_exceptions=True
    )
    assert len(calls) == budget.attempted == 2
    assert sum(isinstance(result, RuntimeError) for result in results) == 2
    assert sum(isinstance(result, SelectionError) for result in results) == 1
    with pytest.raises(SelectionError, match="positive integer"):
        CallBudget(True)


async def test_budgeted_transport_guards_both_methods_and_shared_total():
    calls = []

    class Service:
        async def get_chat_message_content(self, value):
            calls.append(value)
            return value

        async def get_chat_message_contents(self, value):
            calls.append(value)
            raise RuntimeError("failed attempt")

    total = CallBudget(2)
    first = BudgetedTransport(Service(), total, CallBudget(2))
    second = BudgetedTransport(Service(), total, CallBudget(2))
    assert await first.get_chat_message_content("one") == "one"
    with pytest.raises(RuntimeError):
        await second.get_chat_message_contents("two")
    with pytest.raises(SelectionError, match="exhausted"):
        await first.get_chat_message_contents("three")
    assert calls == ["one", "two"]
    assert total.attempted == 2

    limited = BudgetedTransport(Service(), CallBudget(4), CallBudget(1))
    await limited.get_chat_message_content("four")
    with pytest.raises(SelectionError, match="exhausted"):
        await limited.get_chat_message_contents("five")
    assert calls == ["one", "two", "four"]


def test_isolated_scripted_arm_runs_checkout_without_exposing_text(tmp_path):
    population = [
        {
            "key": "unit1",
            "text": "A synthetic private claim.",
            "statements": [],
            "frame": {},
            "author": None,
        }
    ]
    result = isolated_scripted_arm(_common.REPO_ROOT, population)
    assert len(result) == 1
    assert result[0]["key"] == "unit1"
    assert "synthetic private" not in repr(result)
    with pytest.raises(SelectionError, match="no package"):
        isolated_scripted_arm(tmp_path, population)
    with pytest.raises(SelectionError, match="isolated scripted arm failed"):
        isolated_scripted_arm(_common.REPO_ROOT, [{"object": object()}])


def test_isolated_plan_rejects_identical_real_walks():
    population = [
        {
            "key": "unit1",
            "text": "A synthetic claim.",
            "statements": [],
            "frame": {},
            "author": None,
        }
    ]
    with pytest.raises(SelectionError, match="same asks"):
        isolated_plan(_common.REPO_ROOT, _common.REPO_ROOT, population, 3, 4, 24)


def test_isolated_plan_rejects_identical_checkout(monkeypatch):
    calls = []

    def run(tree, population):
        calls.append(tree)
        return [{"key": "unit1", "inputs_sha": "same", "prompt_sha": "same"}]

    monkeypatch.setattr(
        "scripts.panel.quote_tail_probe_3741.isolated_scripted_arm", run
    )
    with pytest.raises(SelectionError, match="same asks"):
        isolated_plan(_common.REPO_ROOT, _common.REPO_ROOT, [{}], 3, 4, 24)
    assert len(calls) == 2
    calls.clear()
    for draws, maximum in ((0, 24), (3, 23)):
        with pytest.raises(SelectionError):
            isolated_plan(_common.REPO_ROOT, _common.REPO_ROOT, [{}], draws, 4, maximum)
    assert not calls


async def test_scripted_plan_checks_actual_walk_and_refuses_identical_arms():
    from argumentation_analysis.plugins.fallacy_workflow_plugin import (
        FallacyWorkflowPlugin,
    )

    population = [
        {
            "key": "unit1",
            "text": "A synthetic claim.",
            "statements": [],
            "frame": {},
            "author": None,
        }
    ]
    with pytest.raises(SelectionError, match="same asks"):
        await scripted_plan(
            FallacyWorkflowPlugin, FallacyWorkflowPlugin, population, 3, 4, 24
        )


async def test_scripted_plan_handles_differences_and_failed_walk(monkeypatch):
    from scripts.panel import replay_quote_tail_3741 as replay

    async def walk(cls, *args, **kwargs):
        if cls:
            kwargs["captured_requests"].append({"message": cls})
            kwargs["captured_sdk_requests"].append({"model": cls})
            return [cls], ""
        return None, "failure"

    monkeypatch.setattr(replay, "walk", walk)
    population = [
        {
            "key": "unit1",
            "text": "synthetic",
            "statements": [],
            "frame": {},
            "author": None,
        }
    ]
    plan = await scripted_plan("a", "b", population, 3, 4, 24)
    assert plan["request_bound"] == 24
    assert "synthetic" not in repr(plan)
    with pytest.raises(SelectionError, match="scripted walk failed"):
        await scripted_plan("a", None, population, 3, 4, 24)


def test_plan_reports_bounded_calls_and_refuses_identical_arms():
    a = [{"key": "unit1", "inputs_sha": "input", "prompt_sha": "a"}]
    b = [{**a[0], "prompt_sha": "b"}]
    plan = build_plan(a, b, draws=3, max_calls_per_walk=4, max_calls=24)
    assert plan["request_bound"] == 24
    assert plan["units"] == 1
    with pytest.raises(SelectionError, match="same asks"):
        build_plan(a, a, 3, 4, 24)
    with pytest.raises(SelectionError, match="exceeds"):
        build_plan(a, b, 3, 4, 23)
    for invalid in (0, -1, True, 1.5):
        with pytest.raises(SelectionError, match="positive integers"):
            build_plan(a, b, invalid, 4, 24)


def test_plan_cli_reports_only_aggregate_and_hides_failure(monkeypatch, capsys):
    from scripts.panel import quote_tail_probe_3741 as probe

    monkeypatch.setattr(_common, "resolve_panel", lambda *args: (["private-doc"], None))
    monkeypatch.setattr(_common, "load_state", lambda *args: {"text": "private-text"})
    monkeypatch.setattr(probe, "plan_from_states", lambda *args: {"request_bound": 24})
    args = [
        "plan",
        "--states-dir",
        ".",
        "--panel-file",
        "panel",
        "--tree-a",
        ".",
        "--tree-b",
        ".",
        "--max-calls-per-walk",
        "4",
        "--max-calls",
        "24",
    ]
    assert main(args) == 0
    output = capsys.readouterr()
    assert '"request_bound": 24' in output.out
    assert "private" not in output.out + output.err

    def fail(*args):
        raise ValueError("private-doc private-text")

    monkeypatch.setattr(probe, "plan_from_states", fail)
    assert main(args) == 2
    output = capsys.readouterr()
    assert "refused" in output.err
    assert "private" not in output.out + output.err


def test_paid_entry_points_fail_closed_before_reading_or_launching(monkeypatch, capsys):
    from scripts.panel import quote_tail_probe_3741 as probe

    def forbidden(*args, **kwargs):
        pytest.fail("paid entry point attempted work")

    monkeypatch.setattr(_common, "resolve_panel", forbidden)
    monkeypatch.setattr(probe.subprocess, "run", forbidden)
    args = [
        "paid",
        "--states-dir",
        ".",
        "--panel-file",
        "panel",
        "--tree-a",
        ".",
        "--tree-b",
        ".",
        "--max-calls-per-walk",
        "4",
        "--max-calls",
        "24",
    ]
    assert main(args) == 2
    assert "disabled" in capsys.readouterr().err
    with pytest.raises(SelectionError, match="disabled"):
        probe.isolated_paid_arm(probe.Path("."), {}, 1)


def test_plan_from_states_connects_hydration_to_isolated_arms(monkeypatch):
    from scripts.panel import quote_tail_probe_3741 as probe

    states = {"doc_A": {"private": "text"}}
    watched = {"doc_A": "fallacy_1"}
    monkeypatch.setattr(
        probe, "select_panel_inputs", lambda s, w: {"doc_A": {"u": "x"}}
    )
    observed = []

    def isolated(tree, payload):
        observed.append((tree, payload))
        return [{"key": "u", "inputs_sha": "same", "prompt_sha": str(len(observed))}]

    monkeypatch.setattr(probe, "isolated_scripted_arm", isolated)
    result = plan_from_states(
        states, watched, _common.REPO_ROOT, _common.REPO_ROOT, 3, 4, 24
    )
    assert result["request_bound"] == 24
    assert len(observed) == 2
    assert observed[0][1] == {"states": states, "watched": watched}
    assert "private" not in repr(result)


def test_isolated_arm_hydrates_recorded_state_in_child():
    from tests.unit.scripts.panel.test_replay_quote_tail_3741 import _recorded_state

    state = _recorded_state()
    payload = {"states": {"doc_A": state}, "watched": {}}
    first = isolated_scripted_arm(_common.REPO_ROOT, payload)
    second = isolated_scripted_arm(_common.REPO_ROOT, payload)
    assert first and first == second
    with pytest.raises(SelectionError, match="same asks"):
        build_plan(first, second, 1, 4, len(first) * 8)


def test_isolated_paid_arm_with_scripted_sdk_and_network_denied(monkeypatch, tmp_path):
    from scripts.panel import quote_tail_probe_3741 as probe
    from tests.unit.scripts.panel.test_replay_quote_tail_3741 import _recorded_state

    payload = {"states": {"doc_A": _recorded_state()}, "watched": {}}
    payload["expected"] = isolated_scripted_arm(_common.REPO_ROOT, payload)
    payload.update(
        {
            "draws": 1,
            "max_calls_per_walk": 30,
            "arm_max_calls": 30 * len(payload["expected"]),
            "pricing": {
                "model": "synthetic",
                "max_input_tokens": 100000,
                "max_output_tokens": 100000,
                "input_per_million": "1",
                "output_per_million": "1",
                "extra_per_call": "0",
                "limit": "1000",
            },
            "base_url": "https://example.invalid/v1",
        }
    )
    synthetic_client = """
        import socket, httpx2
        from scripts.panel.replay_quote_tail_3741 import _script, _call, _root_answer, _one_shot_answer
        from openai.types.chat import ChatCompletion
        def no_connect(*args, **kwargs):
            raise AssertionError("network forbidden")
        socket.socket.connect = no_connect
        socket.create_connection = no_connect
        def no_http(request):
            raise AssertionError("unexpected HTTP")
        http = httpx2.AsyncClient(transport=httpx2.MockTransport(no_http))
        client = AsyncOpenAI(api_key="synthetic", base_url=payload["base_url"], max_retries=0, http_client=http)
        scripted = _script()
        async def fake_create(**kwargs):
            if kwargs.get("tools"):
                call = scripted.pop(0) if scripted else _call("conclude_no_fallacy", reason="script exhausted")
                message = {"role": "assistant", "content": None, "tool_calls": [{"id": "synthetic", "type": "function", "function": {"name": call.name, "arguments": call.arguments}}]}
                finish = "tool_calls"
            else:
                prompt = "\\n".join(str(m.get("content", "")) for m in kwargs.get("messages", []) if m.get("role") == "user")
                content = _root_answer() if prompt.startswith("Analyze this text exhaustively") else _one_shot_answer()
                message = {"role": "assistant", "content": content}
                finish = "stop"
            return ChatCompletion.model_validate({"id": "synthetic", "object": "chat.completion", "created": 0, "model": "synthetic", "choices": [{"index": 0, "finish_reason": finish, "message": message}]})
        client.chat.completions.create = fake_create
"""
    original = '        client = AsyncOpenAI(api_key=key, base_url=payload["base_url"], max_retries=0)'
    assert probe._PAID_CHILD_SCRIPT.count(original) == 1
    monkeypatch.setattr(
        probe,
        "_PAID_CHILD_SCRIPT",
        probe._PAID_CHILD_SCRIPT.replace(original, synthetic_client.rstrip()),
    )
    monkeypatch.setattr(probe, "_require_paid_safeguards", lambda: None)
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic")
    result = probe.isolated_paid_arm(_common.REPO_ROOT, payload, 120)
    probe._validate_paid_rows(result, payload["expected"], 1, 30)
    assert result["attempts"] > 0

    # Simulate different planned prompts while both children use this checkout.
    # This exercises orchestration, not historical-revision comparability.
    planned = payload["expected"]
    seen = []

    def planned_arm(*args):
        seen.append(1)
        return [
            {**record, "prompt_sha": record["prompt_sha"] + str(len(seen))}
            for record in planned
        ]

    monkeypatch.setattr(probe, "isolated_scripted_arm", planned_arm)
    ledger = tmp_path / "ledger.sqlite"
    probe.PersistentSpendLedger.create(ledger, "1000")
    with pytest.raises(SelectionError, match="identical SDK request"):
        paid_from_states(
            payload["states"],
            {},
            _common.REPO_ROOT,
            _common.REPO_ROOT,
            1,
            30,
            60 * len(planned),
            payload["pricing"],
            120,
            ledger,
            "a" * 32,
            payload["base_url"],
            100000,
        )
    with probe.sqlite3.connect(ledger) as db:
        assert db.execute("SELECT arm FROM observations ORDER BY arm").fetchall() == [
            (0,),
            (1,),
        ]

    monkeypatch.setattr(
        probe,
        "_PAID_CHILD_SCRIPT",
        probe._PAID_CHILD_SCRIPT.replace(
            "async def fake_create(**kwargs):",
            'async def fake_create(**kwargs):\n            logging.getLogger("synthetic").warning("private warning")',
        ),
    )
    with pytest.raises(SelectionError, match="paid arm failed"):
        probe.isolated_paid_arm(_common.REPO_ROOT, payload, 120)


def test_hydrate_population_calls_document_wrappers(monkeypatch):
    from argumentation_analysis.orchestration import invoke_callables as ic
    from scripts.panel import quote_tail_probe_3741 as probe

    monkeypatch.setattr(
        probe,
        "select_panel_inputs",
        lambda states, watched: {"doc_A": {"u1": "private"}},
    )
    marker = object()
    monkeypatch.setattr(probe.replay, "_hydrate", lambda state: marker)
    calls = []

    def statements(state, unit, text):
        calls.append((state, unit, text))
        return [{"text": "synthetic"}]

    monkeypatch.setattr(ic, "_document_statements_for_unit", statements)
    monkeypatch.setattr(
        ic, "_document_frame_for_unit", lambda *args: {"frame": "synthetic"}
    )
    monkeypatch.setattr(ic, "_stated_author_for_unit", lambda *args: "speaker")
    result = hydrate_population({"doc_A": {}}, {})
    assert calls == [(marker, "u1", "private")]
    assert result == [
        {
            "key": "doc_A/u1",
            "text": "private",
            "statements": [{"text": "synthetic"}],
            "frame": {"frame": "synthetic"},
            "author": "speaker",
        }
    ]


def test_justification_measurement_matches_record_screen_without_text():
    passage = "a synthetic passage with enough words to reach the run threshold"
    unit = f'claim [quote: "{passage}"]'
    result = measure_justification(unit, passage.upper())
    assert result == {"length": len(passage), "run": True, "whole": True}
    assert passage not in str(result)
    assert measure_justification(unit, "unrelated") == {
        "length": 9,
        "run": False,
        "whole": False,
    }
    assert measure_justification("no quotation", "reply") == {
        "length": 5,
        "run": None,
        "whole": None,
    }
    assert measure_justification('claim [quote: "short"]', "short")["whole"] is False
    with pytest.raises(SelectionError, match="must be strings"):
        measure_justification(unit, None)


def test_watched_spec_accepts_opaque_labels():
    assert watched_spec(None) == {}
    assert watched_spec("doc_E:fallacy_13, doc_A:fallacy_2") == {
        "doc_E": "fallacy_13",
        "doc_A": "fallacy_2",
    }


@pytest.mark.parametrize(
    "spec", ["", "doc_E", "doc_E:fallacy_1,doc_E:fallacy_2", "doc_E:other"]
)
def test_watched_spec_rejects_malformed_or_ambiguous_values(spec):
    with pytest.raises(SelectionError):
        watched_spec(spec)


def test_selects_long_run_and_deduplicates_watched_unit():
    passage = "a synthetic passage with enough words to reach the run threshold"
    state = {
        "identified_arguments": {
            "unit1": f'claim [quote: "{passage}"]',
            "unit2": 'other [quote: "not a copied passage"]',
        },
        "analysis_coverage": {"fallacy_per_argument": {"unit_ids": ["unit1", "unit2"]}},
        "identified_fallacies": {
            "finding1": {"target_argument_id": "unit1", "justification": passage},
            "finding2": {"target_argument_id": "unit1", "justification": passage},
            "watched": {"target_argument_id": "unit2", "justification": "other"},
        },
    }
    assert select_units(state, "watched") == ["unit1", "unit2"]
    state["analysis_coverage"]["fallacy_per_argument"]["unit_ids"] = ["unit1"]
    with pytest.raises(SelectionError, match="not in the recorded walk"):
        select_units(state, "watched")


def test_panel_selection_binds_watched_finding_to_its_document(monkeypatch):
    states = {
        "doc_A": {"identified_arguments": {}, "identified_fallacies": {}},
        "doc_B": {
            "identified_arguments": {"b": "synthetic input"},
            "identified_fallacies": {"fallacy_2": {"target_argument_id": "b"}},
            "analysis_coverage": {"fallacy_per_argument": {"unit_ids": ["b"]}},
        },
    }
    monkeypatch.setattr(
        _common,
        "resolve_population",
        lambda _: (
            [SimpleNamespace(unit_id="b", text="synthetic input")],
            _common.POPULATION_PRODUCTION,
        ),
    )
    assert select_panel_inputs(states, {"doc_B": "fallacy_2"}) == {
        "doc_A": {},
        "doc_B": {"b": "synthetic input"},
    }
    with pytest.raises(SelectionError, match="finding is missing"):
        select_panel_inputs(states, {"doc_A": "fallacy_2"})
    with pytest.raises(SelectionError, match="document absent"):
        select_panel_inputs(states, {"doc_C": "fallacy_2"})
    with pytest.raises(SelectionError, match="empty comparison"):
        select_panel_inputs({"doc_A": states["doc_A"]}, {})


def test_short_overlap_is_not_selected():
    state = {
        "identified_arguments": {"unit": 'claim [quote: "a short passage"]'},
        "identified_fallacies": {
            "finding": {
                "target_argument_id": "unit",
                "justification": "a short passage",
            }
        },
    }
    assert select_units(state) == []


def test_missing_watched_finding_or_unit_refuses():
    state = {"identified_arguments": {}, "identified_fallacies": {}}
    with pytest.raises(SelectionError, match="finding is missing"):
        select_units(state, "watched")
    state["identified_fallacies"]["watched"] = {"target_argument_id": "missing"}
    with pytest.raises(SelectionError, match="unit is missing"):
        select_units(state, "watched")


def test_selected_units_must_belong_to_recorded_walk():
    state = {"analysis_coverage": {"fallacy_per_argument": {"unit_ids": ["a", "b"]}}}
    require_recorded_units(state, ["b"])
    with pytest.raises(SelectionError, match="not in the recorded walk"):
        require_recorded_units(state, ["missing"])
    with pytest.raises(SelectionError, match="selected units contain duplicates"):
        require_recorded_units(state, ["a", "a"])


@pytest.mark.parametrize("unit_ids", [None, "a", ["a", "a"], ["a", None]])
def test_recorded_walk_must_be_well_formed(unit_ids):
    state = {"analysis_coverage": {"fallacy_per_argument": {"unit_ids": unit_ids}}}
    with pytest.raises(SelectionError, match="recorded walk"):
        require_recorded_units(state, ["a"])


def test_resolved_inputs_reproduce_a_real_recorded_selection():
    from tests.unit.scripts.panel.test_replay_quote_tail_3741 import _recorded_state

    state = _recorded_state()
    unit_id = state["identified_fallacies"]["fallacy_1"]["target_argument_id"]
    population, kind = _common.resolve_population(state)
    assert kind == _common.POPULATION_PRODUCTION
    expected = next(unit.text.strip() for unit in population if unit.unit_id == unit_id)
    assert resolve_selected_inputs(state) == {unit_id: expected}

    state["analysis_coverage"]["fallacy_per_argument"]["N"] += 1
    with pytest.raises(SelectionError, match="cannot be reproduced"):
        resolve_selected_inputs(state)


def test_resolved_inputs_refuse_drift_and_missing_or_ambiguous_units(monkeypatch):
    passage = "a synthetic passage with enough words to reach the run threshold"
    state = {
        "identified_arguments": {"a": f'claim [quote: "{passage}"]'},
        "identified_fallacies": {
            "f": {"target_argument_id": "a", "justification": passage}
        },
        "analysis_coverage": {"fallacy_per_argument": {"unit_ids": ["a"]}},
    }
    unit = SimpleNamespace(unit_id="a", text="  reconstructed input  ")
    monkeypatch.setattr(
        _common, "resolve_population", lambda _: ([unit], _common.POPULATION_PRODUCTION)
    )
    assert resolve_selected_inputs(state) == {"a": "reconstructed input"}
    monkeypatch.setattr(
        _common, "resolve_population", lambda _: ([unit], _common.POPULATION_UNFAITHFUL)
    )
    with pytest.raises(SelectionError, match="cannot be reproduced"):
        resolve_selected_inputs(state)
    monkeypatch.setattr(
        _common, "resolve_population", lambda _: ([], _common.POPULATION_PRODUCTION)
    )
    with pytest.raises(SelectionError, match="absent"):
        resolve_selected_inputs(state)
    monkeypatch.setattr(
        _common,
        "resolve_population",
        lambda _: ([unit, unit], _common.POPULATION_PRODUCTION),
    )
    with pytest.raises(SelectionError, match="ambiguous"):
        resolve_selected_inputs(state)
