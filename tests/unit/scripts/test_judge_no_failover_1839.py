"""A strict judge asks the claudish sidecar for no substitute (claudish #1839).

A strict judge refuses any record that a model other than the requested one
served (#3887). The claudish hub's failover still ran the substitute to the
end. On 21/12, 9 of 10 g5 calls were answered by another model, about 6
minutes each, and the strict rule refused all 9. With the header
``x-claudish-no-failover: 1``, the hub serves the call by the requested model
or refuses it at once, with the nominal's own status.

The header rides only on a strict judge's call to the loopback sidecar. A
provider route never gets it, as it never gets the seat name. The route probe
sends the pass's own request, so it asks the same.

No network: the HTTP client is a recording double.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Any, Dict, List

import httpx
import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT))

from scripts.dataset import judge_panel as jp  # noqa: E402
from scripts.panel import judge_route_probe as probe  # noqa: E402
from tests.unit.scripts.panel.test_judge_route_probe import (  # noqa: E402
    G5,
    _fake_route,
    _record,
)
from tests.unit.scripts.test_judge_panel_3375 import (  # noqa: E402,F401
    _argv,
    _no_named_route,
    _synthetic_documents,
    _with_panel_file,
    make_world,
)
from tests.unit.scripts.test_judge_panel_failover_3852 import (  # noqa: E402
    _chat_body,
    _Client,
    _open_route,
    _Response,
)
from tests.unit.scripts.test_judge_stream_3942 import (  # noqa: E402
    _measured_stream,
    _StreamContext,
    _StreamResponse,
)
from tests.unit.scripts.test_judge_strict_3887 import (  # noqa: E402
    SERIES_JUDGE,
    _served,
)

SIDECAR = "http://127.0.0.1:3002/v1"
PROVIDER = "https://example.invalid/v1"


def _endpoint(base_url: str, **extra: Any) -> Dict[str, Any]:
    return {
        "family": "zhipu",
        "base_url": base_url,
        "model_id": "glm-5.4",
        "api_key": "not-a-key",
        **extra,
    }


def _plain_headers(monkeypatch: pytest.MonkeyPatch, endpoint: Dict[str, Any]):
    sent: List[Dict[str, str]] = []

    class _Recording(_Client):
        async def post(self, url, json=None, headers=None):
            sent.append(dict(headers or {}))
            return _Response(_chat_body("glm-5.4"))

    monkeypatch.setattr(httpx, "AsyncClient", _Recording)
    asyncio.run(jp.call_judge(endpoint, "a prompt"))
    return sent[0]


def _streamed_headers(monkeypatch: pytest.MonkeyPatch, endpoint: Dict[str, Any]):
    sent: List[Dict[str, str]] = []

    class _Wire:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        async def __aenter__(self) -> "_Wire":
            return self

        async def __aexit__(self, *exc: Any) -> bool:
            return False

        def stream(self, method, url, json=None, headers=None):
            sent.append(dict(headers or {}))
            finished = _measured_stream("glm-5.4", "A.")
            return _StreamContext(_StreamResponse(finished))

    monkeypatch.setattr(httpx, "AsyncClient", _Wire)
    record = asyncio.run(jp.call_judge(endpoint, "a prompt"))
    assert record["status_code"] == 200
    return sent[0]


# --- the call -------------------------------------------------------------


def test_a_strict_sidecar_call_asks_for_no_substitute(monkeypatch) -> None:
    headers = _plain_headers(monkeypatch, _endpoint(SIDECAR, no_failover=True))
    assert headers[jp.CLAUDISH_NO_FAILOVER_HEADER] == "1"


def test_a_strict_streamed_sidecar_call_asks_for_no_substitute(monkeypatch) -> None:
    endpoint = _endpoint(SIDECAR, no_failover=True, stream=True)
    headers = _streamed_headers(monkeypatch, endpoint)
    assert headers[jp.CLAUDISH_NO_FAILOVER_HEADER] == "1"


def test_a_judge_that_is_not_strict_sends_no_such_header(monkeypatch) -> None:
    headers = _plain_headers(monkeypatch, _endpoint(SIDECAR))
    assert jp.CLAUDISH_NO_FAILOVER_HEADER not in headers
    headers = _plain_headers(monkeypatch, _endpoint(SIDECAR, no_failover=False))
    assert jp.CLAUDISH_NO_FAILOVER_HEADER not in headers


def test_a_provider_route_never_gets_the_header(monkeypatch) -> None:
    headers = _plain_headers(monkeypatch, _endpoint(PROVIDER, no_failover=True))
    assert jp.CLAUDISH_NO_FAILOVER_HEADER not in headers
    assert headers["Authorization"] == "Bearer not-a-key"


# --- the pass: the flag follows --strict-judge -----------------------------


class _Capturing:
    """A judge double that keeps the endpoint each call received."""

    def __init__(self) -> None:
        self.endpoints: List[Dict[str, Any]] = []

    async def __call__(self, endpoint, prompt, timeout=600):
        self.endpoints.append(dict(endpoint))
        return _served(SERIES_JUDGE)


@pytest.mark.parametrize("strict", [True, False])
def test_the_pass_endpoint_carries_the_strict_flag(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, strict: bool
) -> None:
    _open_route(monkeypatch)
    world = _with_panel_file(make_world(tmp_path))
    judge = _Capturing()
    extra = ("--strict-judge",) if strict else ()

    asyncio.run(
        jp.run(_argv(world, judge_model=SERIES_JUDGE, extra=extra), judge_call=judge)
    )

    assert judge.endpoints, "the pass made no call"
    assert {endpoint["no_failover"] for endpoint in judge.endpoints} == {strict}


# --- the probe sends the pass's own request --------------------------------


def test_the_probe_of_a_strict_judge_asks_for_no_substitute(monkeypatch) -> None:
    seen = _fake_route(monkeypatch, _record())
    assert ",strict," in G5
    assert probe.main(["--judge", G5]) == 0
    assert seen["endpoint"]["no_failover"] is True


def test_the_probe_of_a_judge_that_is_not_strict_does_not(monkeypatch) -> None:
    seen = _fake_route(monkeypatch, _record())
    assert probe.main(["--judge", G5.replace(",strict", "")]) == 0
    assert seen["endpoint"]["no_failover"] is False
