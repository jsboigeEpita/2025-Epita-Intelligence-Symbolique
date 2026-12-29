"""Offline controls for the local #4272 paired-draw driver."""

import asyncio
import io
import json
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from scripts.panel import reason_witness_4272 as witness
from scripts.panel import run_reason_witness_4272 as runner


class Daytime(datetime):
    @classmethod
    def now(cls, tz=None):
        return cls(2026, 12, 29, 10, tzinfo=timezone.utc)


class Nighttime(datetime):
    @classmethod
    def now(cls, tz=None):
        return cls(2026, 12, 29, 2, tzinfo=timezone.utc)


def test_daytime_gate_refuses_night(monkeypatch):
    monkeypatch.setattr(runner, "datetime", Nighttime)
    with pytest.raises(RuntimeError, match="day window"):
        runner.require_daytime()


@pytest.mark.asyncio
async def test_failed_health_stops_before_draws(monkeypatch):
    monkeypatch.setattr(runner, "datetime", Daytime)
    calls = []

    async def create(**kwargs):
        calls.append(kwargs)
        raise RuntimeError("synthetic refusal")

    client = SimpleNamespace(
        chat=SimpleNamespace(
            completions=SimpleNamespace(
                create=create, with_raw_response=SimpleNamespace(create=create)
            )
        )
    )
    output = io.StringIO()
    with pytest.raises(RuntimeError, match="health call failed"):
        await runner.run("local-model", output, client)
    assert len(calls) == 1
    assert json.loads(output.getvalue())["draws"] == []


@pytest.mark.asyncio
async def test_five_sequential_pairs_preserve_seeds_and_failures(monkeypatch):
    monkeypatch.setattr(runner, "datetime", Daytime)
    calls = []
    active = 0
    peak = 0

    async def create(**kwargs):
        nonlocal active, peak
        if kwargs["messages"][0]["content"] == "Reply with OK.":
            return SimpleNamespace(status_code=200, parse=lambda: SimpleNamespace())
        active += 1
        peak = max(peak, active)
        calls.append(kwargs)
        await asyncio.sleep(0)
        active -= 1
        if len(calls) == 4:
            raise RuntimeError("synthetic failure")
        return SimpleNamespace(
            id=f"id-{len(calls)}",
            model="local-model",
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(content='{"A": {}}'), finish_reason="stop"
                )
            ],
        )

    client = SimpleNamespace(
        chat=SimpleNamespace(
            completions=SimpleNamespace(
                create=create, with_raw_response=SimpleNamespace(create=create)
            )
        )
    )
    output = io.StringIO()
    result = await runner.run("local-model", output, client)
    assert peak == 1
    assert len(calls) == 10
    assert [call["seed"] for call in calls] == [
        seed for seed in runner.SEEDS for _ in range(2)
    ]
    assert result["draws"][1]["twin"] is None
    assert "synthetic failure" in result["draws"][1]["calls"]["twin"]["error"]
    assert result["draws"][0]["full"] == {"A": {}}
    assert json.loads(output.getvalue()) == result
    _, provenance = witness.unpack_draws(result)
    assert provenance is False


@pytest.mark.asyncio
async def test_manifest_provenance_rejects_repeated_ids_and_changed_prompts(
    monkeypatch,
):
    monkeypatch.setattr(runner, "datetime", Daytime)
    count = 0

    async def create(**kwargs):
        nonlocal count
        if kwargs["messages"][0]["content"] == "Reply with OK.":
            return SimpleNamespace(status_code=200, parse=lambda: SimpleNamespace())
        count += 1
        twin = kwargs["messages"][0]["content"] == witness.prompt(True)
        answer = {
            key: value
            for key, value in witness.ORACLE.items()
            if not (twin and key == "A")
        }
        return SimpleNamespace(
            id=f"id-{count}",
            model="local-model",
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(content=json.dumps(answer)),
                    finish_reason="stop",
                )
            ],
        )

    client = SimpleNamespace(
        chat=SimpleNamespace(
            completions=SimpleNamespace(
                create=create, with_raw_response=SimpleNamespace(create=create)
            )
        )
    )
    result = await runner.run("local-model", io.StringIO(), client)
    draws, provenance = witness.unpack_draws(result)
    assert provenance is True
    assert witness.score(draws) == (5, True)
    result["draws"][0]["calls"]["full"]["finish_reason"] = "length"
    truncated, valid = witness.unpack_draws(result)
    assert valid is False
    assert truncated[0]["full"] is None
    assert witness.score(truncated) == (4, False)
    result["draws"][0]["calls"]["full"]["finish_reason"] = "stop"
    original_id = result["draws"][1]["calls"]["full"]["response_id"]
    result["draws"][1]["calls"]["full"]["response_id"] = result["draws"][0]["calls"][
        "full"
    ]["response_id"]
    assert witness.unpack_draws(result)[1] is False
    result["draws"][1]["calls"]["full"]["response_id"] = original_id
    result["prompt_sha256"]["full"] = "changed"
    assert witness.unpack_draws(result)[1] is False
