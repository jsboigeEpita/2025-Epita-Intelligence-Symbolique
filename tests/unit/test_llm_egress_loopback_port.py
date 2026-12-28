"""On loopback the egress counter watches a port, not the whole machine.

A seat that runs a local model declares it in ``.env`` as
``http://127.0.0.1:<port>``. The counter kept the host only, so any test that
opened its own server on 127.0.0.1 was read as a live call to that model: the
guard of #3069 failed the test and stopped the run, on that seat alone.
"""

import pytest

from tests.llm_egress_counter import (
    _ENV_URL_VARS,
    CLASS_LLM,
    CLASS_UNKNOWN,
    LLMEgressCounter,
    llm_hosts_from_env,
)


@pytest.fixture
def seat(monkeypatch):
    """A counter built from a seat whose local model has this endpoint."""

    def _build(endpoint):
        for var in _ENV_URL_VARS:
            monkeypatch.delenv(var, raising=False)
        monkeypatch.setenv("SELF_HOSTED_LLM_ENDPOINT", endpoint)
        return LLMEgressCounter(llm_hosts_from_env())

    return _build


def _class_of(counter, url):
    return counter.observe_request(url, "POST")["class"]


def test_a_test_server_on_another_port_is_not_the_seat_model(seat):
    counter = seat("http://127.0.0.1:3002/v1")
    assert _class_of(counter, "http://127.0.0.1:56932/v1/x") == CLASS_UNKNOWN
    assert counter.total() == 0


@pytest.mark.parametrize("name", ["127.0.0.1", "localhost", "[::1]"])
def test_the_seat_model_is_watched_under_every_loopback_name(seat, name):
    counter = seat("http://127.0.0.1:3002/v1")
    assert _class_of(counter, f"http://{name}:3002/v1/x") == CLASS_LLM


def test_an_endpoint_without_a_port_is_watched_on_its_default_port(seat):
    counter = seat("http://localhost/v1")
    assert _class_of(counter, "http://127.0.0.1:80/v1/x") == CLASS_LLM
    assert _class_of(counter, "http://127.0.0.1:8080/v1/x") == CLASS_UNKNOWN


def test_a_malformed_port_still_watches_the_host(seat):
    counter = seat("http://localhost:PORT/v1")
    assert _class_of(counter, "http://localhost:3002/v1/x") == CLASS_LLM


def test_a_remote_endpoint_is_watched_on_every_port(seat):
    counter = seat("https://models.example.test:8443/v1")
    assert _class_of(counter, "https://models.example.test/v1/x") == CLASS_LLM
    assert _class_of(counter, "https://api.openai.com/v1/x") == CLASS_LLM
