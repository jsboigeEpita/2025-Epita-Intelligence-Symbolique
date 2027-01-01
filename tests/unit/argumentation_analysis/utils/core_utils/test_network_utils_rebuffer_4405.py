"""#4405 — le corps que le transport journalise est le corps que le suivant envoie.

Mesuré le 01/01 sur ce siège (httpx 0.28.1, la version qu'épingle
``conda-lock``) :

- ``httpx.Request.content`` lève ``RequestNotRead`` quand le corps est un
  flux qui n'a pas encore été lu — un corps généré. Le transport demandait
  le corps **avant** de le lire : il mourait là, sans rien envoyer.
- ``await request.aread()`` lit le corps et le rend au transport suivant :
  httpx remplace un flux consommé par un ``ByteStream``, qui se réitère.
- la ligne ``request.stream._buffer = [content_bytes]`` écrivait un
  attribut que rien ne lit (``httpx.ByteStream`` porte ``_stream``) ; le
  re-buffering que fait httpx rendait la ligne inutile.

Le témoin pousse la requête à travers ``LoggingHttpTransport`` dans un
transport qui lit le corps comme httpcore le lit — en itérant
``request.stream`` — et vérifie que le corps entier arrive, pour un corps
JSON et pour un corps généré.

Revue de #4413 — le corps n'est lu que si la ligne doit être écrite.
Depuis #4392 cette ligne est à DEBUG ; le transport la lisait, la parsait
et la mettait en forme à chaque appel quand même. Les deux témoins du corps
entier tournent une fois à chaque niveau, et un troisième lit le flux que
le transport suivant reçoit : celui qu'on lui a donné (INFO — le corps
n'a pas été touché), ou un ``ByteStream`` (DEBUG — il a été lu).
"""

import json
import logging

import httpx
import pytest

from argumentation_analysis.core.utils.network_utils import LoggingHttpTransport

_URL = "http://127.0.0.1:1/v1/chat/completions"
_PAYLOAD = {"model": "gpt-5-mini", "messages": [{"role": "user", "content": "x"}]}
_BODY = json.dumps(_PAYLOAD).encode("utf-8")
_HEADERS = {"content-type": "application/json"}
_LOGGER = "test_4405"
# Le niveau où la ligne du corps est écrite, et celui juste au-dessus.
_LEVELS = (logging.DEBUG, logging.INFO)


class _ReadingTransport(httpx.AsyncBaseTransport):
    """Transport de fond qui lit le corps comme httpcore le lit : il itère
    ``request.stream``. C'est de ce flux que le corps part sur le fil. Il
    garde le flux qu'il a reçu — celui d'origine, ou celui que httpx a mis
    à la place après une lecture."""

    def __init__(self) -> None:
        self.body = b""
        self.stream_seen = None

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.stream_seen = request.stream
        self.body = b"".join([part async for part in request.stream])
        return httpx.Response(200, json={"ok": True}, request=request)


def _transport() -> tuple[LoggingHttpTransport, _ReadingTransport]:
    inner = _ReadingTransport()
    return (
        LoggingHttpTransport(logging.getLogger(_LOGGER), wrapped_transport=inner),
        inner,
    )


def _logged(caplog) -> list:
    """Les lignes du journal du transport — celles des autres journaliers
    ne disent rien du corps."""
    return [record.getMessage() for record in caplog.records if record.name == _LOGGER]


async def _generated_body():
    """Un corps généré, en deux morceaux : le transport doit le lire et le
    rendre entier au suivant."""
    yield b'{"model": "gpt-5-mini", '
    yield b'"messages": [{"role": "user", "content": "x"}]}'


@pytest.mark.parametrize("level", _LEVELS)
async def test_the_json_body_reaches_the_next_transport(caplog, level):
    """Le corps JSON part entier : le transport ne le consomme pas, qu'il
    le journalise (DEBUG) ou non (INFO)."""
    transport, inner = _transport()
    request = httpx.Request("POST", _URL, content=_BODY, headers=_HEADERS)

    with caplog.at_level(level, logger=_LOGGER):
        response = await transport.handle_async_request(request)

    assert response.status_code == 200
    assert (
        inner.body == _BODY
    ), f"le corps parti sur le fil est autre chose : {inner.body!r}"


@pytest.mark.parametrize("level", _LEVELS)
async def test_the_generated_body_reaches_the_next_transport(caplog, level):
    """Né-rouge #4405 : avant réparation, ``request.content`` lève
    ``RequestNotRead`` — le transport meurt avant d'envoyer quoi que ce soit,
    et le corps généré n'arrive jamais."""
    transport, inner = _transport()
    request = httpx.Request("POST", _URL, content=_generated_body(), headers=_HEADERS)

    with caplog.at_level(level, logger=_LOGGER):
        response = await transport.handle_async_request(request)

    assert response.status_code == 200
    assert (
        inner.body == _BODY
    ), f"le corps généré n'est pas arrivé entier : {inner.body!r}"


@pytest.mark.parametrize(
    ("level", "read"), [(logging.DEBUG, True), (logging.INFO, False)]
)
async def test_the_body_is_read_only_when_its_line_is_written(caplog, level, read):
    """Revue de #4413 — à DEBUG le transport lit le corps, et httpx met un
    ``ByteStream`` à la place du flux ; à INFO il ne le touche pas, et le
    transport suivant reçoit le flux d'origine.

    Corps généré : un corps donné en octets porte déjà un ``ByteStream``
    à la construction, et ``aread()`` ne remplace alors rien — l'identité
    du flux ne dirait rien. C'est le flux consommé qui est remplacé."""
    transport, inner = _transport()
    request = httpx.Request("POST", _URL, content=_generated_body(), headers=_HEADERS)
    original = request.stream

    with caplog.at_level(level, logger=_LOGGER):
        await transport.handle_async_request(request)

    assert inner.body == _BODY
    if read:
        assert inner.stream_seen is not original
        assert isinstance(inner.stream_seen, httpx.ByteStream)
    else:
        assert inner.stream_seen is original
    logged = "\n".join(_logged(caplog))
    assert ('"model": "gpt-5-mini"' in logged) is read


async def test_the_body_is_read_before_it_is_logged(caplog):
    """Le journaliser reste le travail du transport — à DEBUG (#4392)."""
    transport, _ = _transport()
    request = httpx.Request("POST", _URL, content=_BODY, headers=_HEADERS)

    with caplog.at_level(logging.DEBUG, logger=_LOGGER):
        await transport.handle_async_request(request)

    logged = "\n".join(_logged(caplog))
    assert (
        '"model": "gpt-5-mini"' in logged
    ), f"le corps n'est pas journalisé : {logged!r}"


async def test_a_request_without_a_body_logs_no_body(caplog):
    """Accord : une requête sans corps ne journalise pas de corps — et le
    transport suivant ne reçoit rien."""
    transport, inner = _transport()
    request = httpx.Request("GET", _URL)

    with caplog.at_level(logging.DEBUG, logger=_LOGGER):
        response = await transport.handle_async_request(request)

    assert response.status_code == 200
    assert inner.body == b""
    assert not [line for line in _logged(caplog) if "Body" in line]


async def test_a_body_that_is_not_json_is_logged_as_such(caplog):
    """Accord : un corps binaire ne fait pas tomber le transport — il est
    journalisé comme tel."""
    transport, inner = _transport()
    request = httpx.Request("POST", _URL, content=b"\xff\xfe not json")

    with caplog.at_level(logging.DEBUG, logger=_LOGGER):
        response = await transport.handle_async_request(request)

    assert response.status_code == 200
    assert inner.body == b"\xff\xfe not json"
    assert any("non-JSON" in line for line in _logged(caplog))
