"""The judge names its seat to the loopback sidecar, and to no provider.

The claudish lane measured on 06/12 that 24 judge requests sent through the
seat's sidecar (``127.0.0.1:3002``) reached the hub with no
``X-Claudish-Machine`` header, so the hub could not attribute them to a seat.
No network: the HTTP client is a recording double.
"""

from __future__ import annotations

import asyncio
import socket
import sys
from pathlib import Path
from typing import Any, Dict, List

import httpx
import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT))

from scripts.dataset import judge_panel as jp  # noqa: E402
from tests.unit.scripts.test_judge_panel_failover_3852 import (  # noqa: E402
    _chat_body,
    _Client,
    _Response,
)


def _sent_headers(monkeypatch: pytest.MonkeyPatch, endpoint: Dict[str, Any]):
    sent: List[Dict[str, str]] = []

    class _Recording(_Client):
        async def post(self, url, json=None, headers=None):
            sent.append(dict(headers or {}))
            return _Response(_chat_body("deepseek-v4-pro"))

    monkeypatch.setattr(httpx, "AsyncClient", _Recording)
    asyncio.run(jp.call_judge(endpoint, "a prompt"))
    return sent[0]


def _endpoint(base_url: str, family: str = "deepseek") -> Dict[str, Any]:
    return {
        "family": family,
        "base_url": base_url,
        "model_id": "deepseek-v4-pro",
        "api_key": "not-a-key",
    }


def test_the_sidecar_call_names_the_declared_seat(monkeypatch) -> None:
    monkeypatch.setenv(jp.CLAUDISH_MACHINE_ENV, "MyIA-Seat-01")
    headers = _sent_headers(monkeypatch, _endpoint("http://127.0.0.1:3002/v1"))
    assert headers[jp.CLAUDISH_MACHINE_HEADER] == "myia-seat-01"


def test_without_a_declared_seat_the_hostname_names_it(monkeypatch) -> None:
    monkeypatch.delenv(jp.CLAUDISH_MACHINE_ENV, raising=False)
    monkeypatch.setattr(socket, "gethostname", lambda: "MyIA-Host-02")
    headers = _sent_headers(monkeypatch, _endpoint("http://localhost:3002/v1"))
    assert headers[jp.CLAUDISH_MACHINE_HEADER] == "myia-host-02"


def test_a_provider_route_gets_no_seat_name(monkeypatch) -> None:
    monkeypatch.setenv(jp.CLAUDISH_MACHINE_ENV, "myia-seat-01")
    headers = _sent_headers(monkeypatch, _endpoint("https://example.invalid/v1"))
    assert jp.CLAUDISH_MACHINE_HEADER not in headers
    assert headers["Authorization"] == "Bearer not-a-key"


@pytest.mark.parametrize(
    "route_url, expected",
    [
        ("http://127.0.0.1:3002/v1", True),
        ("http://[::1]:3002/v1", True),
        ("http://LOCALHOST:3002", True),
        ("https://api.anthropic.com/v1", False),
        ("https://openrouter.ai/api/v1", False),
        ("", False),
    ],
)
def test_only_a_loopback_route_is_named(monkeypatch, route_url, expected) -> None:
    monkeypatch.setenv(jp.CLAUDISH_MACHINE_ENV, "myia-seat-01")
    assert bool(jp.sidecar_headers(route_url)) is expected
