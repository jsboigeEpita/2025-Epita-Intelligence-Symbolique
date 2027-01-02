"""#4396: the API says at startup what it will refuse.

Measured on 01/01: an API started without ``SHIELD_ENDPOINT_TOKEN`` answered
503 to every model-backed request, and nothing said so until a visitor
submitted a text. ``GET /health`` answered that the API was healthy. The
guard is right to refuse; the defect was *when* the operator learns it.

The sentence is written once (``api.auth.token_not_configured_detail``), so
that the log at startup and the 503 carry the same words.
"""

import logging

import pytest
from fastapi import HTTPException

from api import auth as api_auth
from api import main as api_main

TOKEN_ENV = api_auth._TOKEN_ENV
ANONYMOUS_ENV = api_auth._ANONYMOUS_ENV


@pytest.fixture
def refusing_seat(monkeypatch):
    """A seat with neither variable set: the guard turns away everything."""
    monkeypatch.delenv(TOKEN_ENV, raising=False)
    monkeypatch.delenv(ANONYMOUS_ENV, raising=False)
    return monkeypatch


@pytest.fixture
def quiet_startup(monkeypatch):
    """The startup routine, without the project's own boot."""
    monkeypatch.setattr(api_main, "_JTMS_AVAILABLE", False)
    monkeypatch.setattr(api_main, "initialize_project_environment", lambda: object())
    return monkeypatch


def _warnings(caplog):
    return [record for record in caplog.records if record.levelno >= logging.WARNING]


async def test_the_startup_says_what_the_first_request_would_say(
    refusing_seat, quiet_startup, caplog
):
    """The DoD: started with neither variable, the API logs one WARNING
    naming both of them."""
    with caplog.at_level(logging.WARNING):
        await api_main.startup_event()

    refusals = _warnings(caplog)
    assert len(refusals) == 1, [record.getMessage() for record in caplog.records]
    message = refusals[0].getMessage()
    assert TOKEN_ENV in message
    assert ANONYMOUS_ENV in message
    assert api_auth.token_not_configured_detail() in message


async def test_a_seat_with_a_token_is_told_nothing(
    refusing_seat, quiet_startup, caplog
):
    """With a token set, the server will serve: it has nothing to announce."""
    refusing_seat.setenv(TOKEN_ENV, "a-token")
    with caplog.at_level(logging.WARNING):
        await api_main.startup_event()

    assert _warnings(caplog) == []


async def test_a_seat_that_serves_anonymously_is_told_nothing(
    refusing_seat, quiet_startup, caplog
):
    """The development opt-in is an answer too: the server will serve."""
    refusing_seat.setenv(ANONYMOUS_ENV, "1")
    with caplog.at_level(logging.WARNING):
        await api_main.startup_event()

    assert _warnings(caplog) == []


def test_the_refusal_carries_the_same_sentence(refusing_seat):
    """The 503 says what the startup said."""
    with pytest.raises(HTTPException) as refusal:
        api_auth.require_api_token(None)

    assert refusal.value.status_code == 503
    assert refusal.value.detail == api_auth.token_not_configured_detail()
    assert TOKEN_ENV in refusal.value.detail
    assert ANONYMOUS_ENV in refusal.value.detail


def test_the_guard_still_refuses_and_still_serves(refusing_seat):
    """The refusal is unchanged: 503 without a token, and the anonymous
    opt-in still opens the door."""
    with pytest.raises(HTTPException) as refusal:
        api_auth.require_api_token(None)
    assert refusal.value.status_code == 503

    refusing_seat.setenv(ANONYMOUS_ENV, "yes")
    assert api_auth.require_api_token(None) is None

    refusing_seat.delenv(ANONYMOUS_ENV, raising=False)
    refusing_seat.setenv(TOKEN_ENV, "the-token")
    assert api_auth.require_api_token("the-token") is None
    with pytest.raises(HTTPException) as rejection:
        api_auth.require_api_token("another-token")
    assert rejection.value.status_code == 401


def test_the_question_is_asked_at_the_moment_it_is_asked(refusing_seat):
    """A token set after the startup is seen: the rule is read live."""
    assert api_auth.refuses_every_request() is True
    refusing_seat.setenv(TOKEN_ENV, "a-token")
    assert api_auth.refuses_every_request() is False
    assert api_auth.warn_when_refusing_every_request() is False
