# -*- coding: utf-8 -*-
"""sitecustomize — the visit's egress veto, inside each server process (row 409).

Loaded by the interpreter of every child the launcher starts with its guard
directory first on ``PYTHONPATH``. It is INERT unless ``P409_EGRESS_GUARD_LOG``
names a file, so it can never bite a process the launcher did not start.

Why a second veto. The launcher also points ``HTTP(S)_PROXY`` at a loopback
listener — but httpx reads the environment's proxies only when it builds its
own transports. The application's clients are built with an explicit
``transport`` (``get_sdk_facing_async_client``, ``build_async_openai_client``:
``network_utils.py``), so that listener does not see them (read in the code
on 01/01, then measured: the mounts of the kernel-path client hold no proxy).
This module acts below the transports instead:

- ``httpx.AsyncHTTPTransport.handle_async_request`` and
  ``httpx.HTTPTransport.handle_request`` — the base every network transport of
  the application ends in — refuse a request whose host is not loopback;
- ``socket.getaddrinfo`` refuses to resolve a name that is not loopback (the
  road of ``requests``, ``urllib``, ``http.client``, and of httpx itself).

A refusal raises ``ConnectError`` / ``gaierror``: the call fails loudly, it is
never answered. Each refusal is recorded (method and host only — never a URL,
a header or a body), and the counters are written when the process exits.

What it does not cover, said plainly: a socket opened from a language other
than Python inside the process (the JVM's own — the application makes no model
call from Java), and an IP-literal host reached without httpx.
"""

import atexit
import ipaddress
import json
import os
import socket
import sys
import threading
import time

LOG = os.environ.get("P409_EGRESS_GUARD_LOG", "").strip()
INERT = not LOG
_state = {"loopback_httpx": 0, "loopback_resolved": 0, "refused": 0}
_lock = threading.Lock()


def _loopback(host) -> bool:
    if host is None:
        return True
    if isinstance(host, bytes):
        try:
            host = host.decode("idna" if b"-" not in host and not host.isdigit() else "ascii")
        except Exception:  # noqa: BLE001 — undecodable is not loopback
            return False
    text = str(host).strip("[]").lower()
    if text in ("", "localhost"):
        return True
    try:
        return ipaddress.ip_address(text).is_loopback
    except ValueError:
        return False


def _write(record: dict) -> None:
    if INERT:
        return
    record["at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    record["pid"] = os.getpid()
    try:
        with open(LOG, "a", encoding="utf-8") as log:
            log.write(json.dumps(record, ensure_ascii=False) + "\n")
    except Exception:  # noqa: BLE001 — a veto never fails on its own log
        pass


def _refuse(kind: str, method: str, host) -> None:
    with _lock:
        _state["refused"] += 1
    _write({"event": "refused", "kind": kind, "method": str(method)[:16],
            "host": str(host)[:80]})


@atexit.register
def _exit() -> None:
    _write({"event": "exit", "counters": dict(_state)})


def _install() -> None:
    _write({"event": "installed", "argv0": os.path.basename(sys.argv[0])[:40]})

    original = socket.getaddrinfo

    def getaddrinfo(host, port, *args, **kwargs):
        if not _loopback(host):
            _refuse("resolve", "DNS", host)
            raise socket.gaierror(f"egress veto: {host!s} is not loopback")
        with _lock:
            _state["loopback_resolved"] += 1
        return original(host, port, *args, **kwargs)

    socket.getaddrinfo = getaddrinfo

    try:
        import httpx
    except Exception as exc:  # noqa: BLE001 — recorded, the resolver veto stays
        _write({"event": "httpx_not_importable", "error": type(exc).__name__})
        return

    async def handle_async_request(self, request):
        if not _loopback(request.url.host):
            _refuse("httpx", request.method, request.url.host)
            raise httpx.ConnectError(
                f"egress veto: {request.url.host} is not loopback", request=request
            )
        with _lock:
            _state["loopback_httpx"] += 1
        return await httpx.AsyncHTTPTransport.__dict__["_p409_original_async"](self, request)

    def handle_request(self, request):
        if not _loopback(request.url.host):
            _refuse("httpx", request.method, request.url.host)
            raise httpx.ConnectError(
                f"egress veto: {request.url.host} is not loopback", request=request
            )
        with _lock:
            _state["loopback_httpx"] += 1
        return httpx.HTTPTransport.__dict__["_p409_original_sync"](self, request)

    httpx.AsyncHTTPTransport._p409_original_async = httpx.AsyncHTTPTransport.handle_async_request
    httpx.HTTPTransport._p409_original_sync = httpx.HTTPTransport.handle_request
    httpx.AsyncHTTPTransport.handle_async_request = handle_async_request
    httpx.HTTPTransport.handle_request = handle_request
    # What the interpreter will tell a reader of the process's environment.
    sys.modules[__name__].state = _state


if not INERT:
    try:
        _install()
    except Exception as exc:  # noqa: BLE001 — a broken veto must be visible
        try:
            _write({"event": "install_failed", "error": type(exc).__name__})
        except Exception:  # noqa: BLE001
            pass
