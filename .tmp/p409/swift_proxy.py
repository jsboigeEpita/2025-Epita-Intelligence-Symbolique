# -*- coding: utf-8 -*-
"""Loopback pass-through to the hub, for the LOCAL model only (item 337 — the d9 night, 28/12).

The d6 relay (.tmp/relay_c29a/swift_proxy.py): at most N calls at once (N read from
parallel.txt at each call), one count line per call. Never logs a prompt nor an answer.

Two additions for this night:

1. The hub credential. The hub answers only when the request carries `x-proxy-key`, so the
   relay injects that header itself. The key is read from the .env file given as argument 4
   (the value of OPENAI_API_KEY_4, else SELF_HOSTED_LLM_API_KEY; never from the command line,
   never logged); it replaces whatever the client sent.

2. The local model only. What the d6 log measured, and what it adds:
   - 1253 chat requests; 1243 asked `swift-1.5-27b`, 10 asked `qwen3.6-35b-a3b`
     (SELF_HOSTED_LLM_MODEL) and were served by the local model; 1251 answers name
     `swift-1.5-27b`. So the two names the engines ask are admitted.
   - a request for any OTHER name is refused (HTTP 400) and logged `refused_model`:
     the hub can carry a paid upstream, and "nothing paid" must not rest on hope.
   - the alias is sent as the local model (what d6 was served).
   - if an answer names another served model, the relay LATCHES: every later call is
     refused (502) and the fact is logged. A stream is read on its first chunk for the
     same check. `/v1/models` is not a chat completion: it carries no model name and is
     passed through unchecked.

usage: swift_proxy.py <port> <log.jsonl> [hub] [env-file]
"""
import asyncio
import collections
import json
import os
import re
import sys
import time
from pathlib import Path

import aiohttp
from aiohttp import web

LOCAL = "swift-1.5-27b"
ALIASES = {"qwen3.6-35b-a3b"}
MACHINE = os.environ.get("CLAUDISH_MACHINE", "myia-po-2025")
WORKSPACE = os.environ.get("CLAUDISH_WORKSPACE", "2025-Epita-Intelligence-Symbolique")
HUB = sys.argv[3] if len(sys.argv) > 3 else "http://127.0.0.1:3000"
HERE = Path(__file__).parent
PORT, LOG = int(sys.argv[1]), Path(sys.argv[2])
STATE = {"busy": 0, "foreign": None}
DROP = ("host", "content-length", "connection", "accept-encoding")
MODEL_RE = re.compile(r'"model"\s*:\s*"([^"]+)"')
CHAT_PATHS = ("/chat/completions",)
PEEK_BYTES = 262144


def hub_key():
    """The hub's key, read from the .env file. Printed nowhere, logged nowhere."""
    if len(sys.argv) > 4:
        values = {}
        for line in Path(sys.argv[4]).read_text(encoding="utf-8-sig").splitlines():
            name, sep, value = line.partition("=")
            if sep and not name.lstrip().startswith("#"):
                values[name.strip()] = value.strip().strip('"').strip("'")
        key = values.get("OPENAI_API_KEY_4") or values.get("SELF_HOSTED_LLM_API_KEY") or ""
        if key:
            return key
    return os.environ.get("HUB_KEY", "")


KEY = hub_key()


class Refused(Exception):
    """The request never leaves: its name is not admitted, or the relay is latched."""


class Foreign(Exception):
    """An answer named a model that is not the local one."""


def limit():
    try:
        return max(1, int((HERE / "parallel.txt").read_text().strip()))
    except Exception:
        return 2


WAITING = collections.deque()


async def enter():
    """First come, first served: a slot goes to the oldest call still waiting (26/12, c29a: with a free-for-all
    the median wait was 0.5 s and 21 calls were forgotten for 3,000 s)."""
    ticket = object()
    WAITING.append(ticket)
    try:
        while WAITING[0] is not ticket or STATE["busy"] >= limit():
            await asyncio.sleep(0.05)
        STATE["busy"] += 1
    finally:
        WAITING.remove(ticket)


def describe(raw):
    rec = {"at": time.strftime("%d %H:%M:%SZ", time.gmtime())}
    try:
        q = json.loads(raw) if raw else {}
    except Exception:
        q = {}
    rf = q.get("response_format")
    rec.update(
        model=q.get("model"),
        stream=bool(q.get("stream")),
        rf=rf.get("type") if isinstance(rf, dict) else None,
        tools=len(q.get("tools") or []),
        max_tokens=q.get("max_tokens") or q.get("max_completion_tokens"),
        chars=sum(len(str(m.get("content") or "")) for m in q.get("messages") or [] if isinstance(m, dict)),
    )
    return rec, q


def admitted(path, raw, rec, q):
    """The local model only. Returns the body to send."""
    if not path.endswith(CHAT_PATHS):
        return raw
    if STATE["foreign"] is not None:
        rec["status"] = "refused: relay latched"
        rec["latched_on"] = STATE["foreign"]
        raise Refused()
    name = rec.get("model")
    if name == LOCAL:
        return raw
    if name in ALIASES:
        q["model"] = LOCAL
        rec["rewritten_from"] = name
        return json.dumps(q, ensure_ascii=False).encode("utf-8")
    rec["status"] = "refused_model"
    rec["refused_model"] = name if name is not None else "(unreadable body)"
    raise Refused()


def read_answer(rec, status, body, check_model=True):
    """`check_model` is False for a path that is not a chat completion: `/v1/models`
    answers a list, which carries no `model` name (it would latch the relay for nothing)."""
    try:
        j = json.loads(body)
    except Exception:
        rec["error"] = "unreadable body"
        if status < 400 and check_model:
            # an answer that cannot be read cannot be proven local: the run stops here
            rec["served"] = "(unreadable answer)"
            rec["http"] = status
            STATE["foreign"] = "(unreadable answer)"
            raise Foreign()
        return
    if status >= 400:
        rec["error"] = str(j.get("error") or j)[:200]
        return
    if not check_model:
        return
    served = j.get("model")
    rec["served"] = served
    if served != LOCAL:
        rec["http"] = status
        STATE["foreign"] = served or "(no model in the answer)"
        raise Foreign()
    if not j.get("choices"):
        return
    c = j["choices"][0]
    message = c.get("message") or {}
    text = message.get("content") or ""
    u = j.get("usage") or {}
    rec.update(
        finish=c.get("finish_reason"),
        pt=u.get("prompt_tokens"),
        ct=u.get("completion_tokens"),
        out=len(text),
        calls=len(message.get("tool_calls") or []),
    )
    if rec["rf"]:
        try:
            json.loads(text)
            rec["json"] = True
        except Exception:
            rec["json"] = False


async def checked_stream(req, r, rec, kind):
    """A stream is judged on its first chunk: the model name is in the first `data:` line."""
    pieces, buf, served = [], "", None
    async for piece in r.content.iter_any():
        pieces.append(piece)
        buf += piece.decode("utf-8", "replace")
        m = MODEL_RE.search(buf)
        if m:
            served = m.group(1)
            break
        if len(buf) > PEEK_BYTES:
            break
    rec["served"] = served
    if served != LOCAL:
        rec["http"] = 200
        STATE["foreign"] = served or "(no model in the first chunk)"
        raise Foreign()
    out = web.StreamResponse(status=200, headers={"Content-Type": kind})
    await out.prepare(req)
    for piece in pieces:
        await out.write(piece)
    async for piece in r.content.iter_any():
        await out.write(piece)
    await out.write_eof()
    return out


def upstream_headers(req):
    headers = {k: v for k, v in req.headers.items() if k.lower() not in DROP}
    if KEY:
        # The relay owns the hub credential: it replaces whatever the client sent.
        for name in [k for k in headers if k.lower() == "authorization"]:
            headers.pop(name)
        headers["x-proxy-key"] = KEY
        headers["Authorization"] = "Bearer " + KEY
    # 29/12 (the hub's owner asked): the hub cannot warn a lane it cannot name.
    # Every call says which seat it leaves from; a caller that already names
    # itself is left as it is.
    # (the dict built above keeps the caller's case: look by lower-case name)
    sent = {k.lower() for k in headers}
    if "x-claudish-machine" not in sent:
        headers["X-Claudish-Machine"] = MACHINE
    if "x-claudish-workspace" not in sent:
        headers["X-Claudish-Workspace"] = WORKSPACE
    return headers


async def handle(req):
    raw = await req.read()
    rec, q = describe(raw)
    rec["path"] = req.path
    is_chat = req.path.endswith(CHAT_PATHS)
    t0 = time.time()
    try:
        body = admitted(req.path, raw, rec, q)
        await enter()
    except asyncio.CancelledError:
        rec.update(status="client gone while waiting", waited=round(time.time() - t0, 1))
        write(rec)
        raise
    except Refused:
        rec["secs"] = round(time.time() - t0, 1)
        write(rec)
        return web.json_response(
            {"error": {"message": "relay: the local model only — " + str(rec.get("status")), "type": "relay_refused"}},
            status=400,
        )
    t1 = time.time()
    rec["waited"] = round(t1 - t0, 1)
    rec["behind"] = len(WAITING)
    try:
        async with req.app["s"].request(req.method, HUB + req.raw_path, data=body, headers=upstream_headers(req)) as r:
            rec["status"] = r.status
            kind = r.headers.get("Content-Type", "application/json")
            if rec["stream"] and r.status == 200:
                return await checked_stream(req, r, rec, kind)
            out = await r.read()
            read_answer(rec, r.status, out, check_model=is_chat)
            return web.Response(status=r.status, body=out, headers={"Content-Type": kind})
    except asyncio.CancelledError:
        rec["status"] = "client gone"
        raise
    except Foreign:
        rec["status"] = "FOREIGN served model"
        rec["latched_on"] = STATE["foreign"]
        return web.json_response(
            {"error": {"message": "relay: an answer named another model; latched", "type": "relay_latched"}},
            status=502,
        )
    except Exception as e:
        rec["status"] = type(e).__name__
        return web.json_response({"error": {"message": "proxy: " + type(e).__name__, "type": "proxy_error"}}, status=502)
    finally:
        STATE["busy"] -= 1
        rec["secs"] = round(time.time() - t1, 1)
        write(rec)


def write(rec):
    with LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


async def start(app):
    app["s"] = aiohttp.ClientSession(
        timeout=aiohttp.ClientTimeout(total=2400), connector=aiohttp.TCPConnector(limit=0)
    )


async def stop(app):
    await app["s"].close()


app = web.Application(client_max_size=64 * 2**20)
app.on_startup.append(start)
app.on_cleanup.append(stop)
app.router.add_route("*", "/{path:.+}", handle)
print("starting", PORT, "->", HUB, "local model only:", LOCAL, "| hub key:", "injected from file" if (KEY and len(sys.argv) > 4) else ("injected from HUB_KEY" if KEY else "none"), flush=True)
web.run_app(app, host="127.0.0.1", port=PORT, print=None, handler_cancellation=True)
