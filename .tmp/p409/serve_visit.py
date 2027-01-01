# -*- coding: utf-8 -*-
"""Row 409 — the servers of the visit, on the LOCAL model only.

Started from the checkout root, in the seat's environment:

    python .tmp/p409/serve_visit.py preflight   # measures the route, starts nothing
    python .tmp/p409/serve_visit.py serve       # preflight, then relay + API + page
    python .tmp/p409/serve_visit.py stop        # everything « serve » started

What is true of these processes, said exactly:

- **They load the checkout's ``.env``**, because the application does so at
  import (``argumentation_analysis/core/environment.py``, #2130) and needs it
  (the dataset's passphrase among other names). So they carry the names that
  file declares, as every run of the application on this seat does. This
  launcher does not copy, move or print any of its values.
- **No paid route is reachable from them.** A variable set here wins over
  ``.env`` (the loader fills what is absent only, #3116): the OpenAI-compatible
  route — and the self-hosted triple — point at a loopback relay, while the
  OpenRouter, Anthropic and Azure names are EMPTY. The key held for the route
  is a word.
- **The relay admits the local model only.** ``swift_proxy.py`` here is a byte
  copy of the lane's relay of the c30 night (same sha256): it passes every call
  to the hub with the hub's own credential — read from the checkout's ``.env``
  by name, never on a command line, never logged — and answers 400 to any
  request whose model is not ``swift-1.5-27b``.
- **Two vetoes stand between the processes and the outside**, both recorded
  (method and host only):

  1. *In the process* (``guard/sitecustomize.py``, first on ``PYTHONPATH``):
     every httpx request to a host that is not loopback is refused, whatever
     its transport — the application's clients are built with an explicit
     transport, which is the case httpx builds no proxy for — and no name
     that is not loopback is resolved. The preflight measures this with the
     kernel path's own service and with the constructor the other OpenAI
     clients go through.
  2. *The proxy listener* (loopback, port 3919): for the clients that read
     the environment's proxies (``requests``, ``urllib``, default httpx).

  Not covered, said plainly: a socket opened from inside the JVM (the
  application makes no model call from Java), and a non-loopback IP-literal
  host reached without httpx and without a name resolution.
- **The wall clock** follows ``LLM_WALL_CLOCK_SCALE`` (100 by default, the
  factor the lane's panel runs use on this seat): the local model writes about
  35 tokens a second, and under limits set for hosted models its phases are
  cut, which reads like a missing analysis
  (``argumentation_analysis/core/wall_clock.py``). ``P409_WALL_CLOCK_SCALE``
  overrides it, to visit the page under another factor.
- **The guards**: a local development instance — anonymous by the guide's
  explicit opt-in, bound to 127.0.0.1; the request budget is per process.

The preflight runs in a child that carries exactly the servers' environment and
measures by the application's resolver and the application's clients.
``serve`` starts nothing unless it passes. What a child writes on stderr is
never printed raw (the loader's divergence notices carry a masked fingerprint
of a key): it stays in ``logs/child_stderr.log``.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import socketserver
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

# The checkout that holds this folder (``<checkout>/.tmp/p409/``): read from the
# file's own place, so the folder travels; ``P409_ROOT`` names another checkout.
ROOT = Path(os.environ.get("P409_ROOT") or Path(os.path.abspath(__file__)).parents[2])
HERE = Path(os.path.abspath(__file__)).parent
GUARD = HERE / "guard"
LOGS = HERE / "logs"
PIDS = HERE / "pids.json"
VETO_LOG = LOGS / "proxy_veto.jsonl"
GUARD_LOG = LOGS / "egress_guard.jsonl"

MODEL = "swift-1.5-27b"
RELAY_PORT = 3912
RELAY = f"http://127.0.0.1:{RELAY_PORT}/v1"
API_PORT, PAGE_PORT = 8095, 5103
HUB = os.environ.get("P409_HUB", "http://127.0.0.1:3000")   # the hub of the local model
VETO_HOST, VETO_PORT = "127.0.0.1", 3919
SCALE = os.environ.get("P409_WALL_CLOCK_SCALE", "100")
# A reserved, never-routed address (RFC 5737, TEST-NET-1): a probe that was
# not refused would reach nothing.
OUTSIDE = "http://192.0.2.1/"

# The system's own names, and only those: nothing the seat's shell holds
# beyond them is passed on (no harness variable).
SYSTEM_NAMES = (
    "PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "COMSPEC", "TEMP", "TMP",
    "USERPROFILE", "APPDATA", "LOCALAPPDATA", "PROGRAMDATA", "HOMEDRIVE",
    "HOMEPATH", "USERNAME", "HOSTNAME", "OS", "PROCESSOR_ARCHITECTURE",
    "NUMBER_OF_PROCESSORS", "SSL_CERT_FILE", "SSL_CERT_DIR",
    "REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE", "MSYSTEM",
)

ROUTE = {
    # The route the application uses: the relay, and a word for a key.
    "OPENAI_API_KEY": "relay-local-only",
    "OPENAI_BASE_URL": RELAY,
    "OPENAI_CHAT_MODEL_ID": MODEL,
    "SELF_HOSTED_LLM_ENDPOINT": RELAY,
    "SELF_HOSTED_LLM_API_KEY": "relay-local-only",
    "SELF_HOSTED_LLM_MODEL": MODEL,
    # The paid routes, empty in the process — not absent (#2281): the
    # resolvers skip them and say so, they never fall back to them.
    "OPENROUTER_API_KEY": "",
    "OPENROUTER_BASE_URL": "",
    "ANTHROPIC_API_KEY": "",
    "ANTHROPIC_CHAT_MODEL_ID": "",
    "ANTHROPIC_BASE_URL": "",
    "AZURE_OPENAI_API_KEY": "",
    # Veto 2 — for the clients that read the environment's proxies.
    "HTTP_PROXY": f"http://{VETO_HOST}:{VETO_PORT}",
    "HTTPS_PROXY": f"http://{VETO_HOST}:{VETO_PORT}",
    "NO_PROXY": "127.0.0.1,localhost",
    # The seat's local model: every time limit around a model call follows it.
    "LLM_WALL_CLOCK_SCALE": SCALE,
    # A local development instance (DEPLOYMENT.md: never on a public interface).
    "SHIELD_ALLOW_ANONYMOUS": "1",
    "BILLED_REQUEST_BUDGET": "12",
}

PAID = (
    "OPENROUTER_API_KEY", "OPENROUTER_BASE_URL",
    "ANTHROPIC_API_KEY", "ANTHROPIC_CHAT_MODEL_ID", "ANTHROPIC_BASE_URL",
    "AZURE_OPENAI_API_KEY",
)
WORDS = ("OPENAI_API_KEY", "SELF_HOSTED_LLM_API_KEY")

PROBE = r"""
import asyncio, json, os, sys
import sitecustomize
from argumentation_analysis.core.llm_service import resolve_chat_endpoint
key, base, model = resolve_chat_endpoint()

def refused(call):
    # The witness is the guard's own counter: it is incremented before the
    # guard raises, so a request that moved it never reached a transport. The
    # exception's text is no witness — the kernel path's resilient chain
    # replays the refusal and raises its own RetryError (measured 01/01).
    before = sitecustomize.state["refused"]
    try:
        call()
    except Exception as exc:
        left = sitecustomize.state["refused"] - before
        if left > 0:
            return "refused by the in-process guard"
        return "failed elsewhere (%s)" % type(exc).__name__
    return "NOT REFUSED — the request went through"

# 1 — the kernel path's own service, built by the application's factory with
# the servers' environment: the address its client really holds, and whether
# the client that carries every model call of the kernel is covered.
from argumentation_analysis.core.llm_service import create_llm_service
import httpx, openai
def find(obj, depth=0, seen=None):
    seen = set() if seen is None else seen
    if id(obj) in seen or depth > 4:
        return None
    seen.add(id(obj))
    if isinstance(obj, openai.AsyncOpenAI):
        return obj
    items = []
    if hasattr(obj, "__dict__"):
        items = list(vars(obj).values())
    if isinstance(obj, dict):
        items += list(obj.values())
    for value in items:
        if value is None or isinstance(value, (str, bytes, int, float, bool)) or callable(value):
            continue
        found = find(value, depth + 1, seen)
        if found is not None:
            return found
    return None
service = create_llm_service()
sdk = find(service)
kernel = {{"service_built": sdk is not None}}
if sdk is not None:
    mounts = sorted(str(getattr(pattern, "pattern", pattern)) for pattern in sdk._client._mounts)
    kernel["base_url"] = str(sdk.base_url)
    kernel["proxy_mounts"] = [m for m in mounts if m != "all://*"]
    def kernel_call():
        asyncio.run(sdk._client.get({outside!r}))
    before_kernel = sitecustomize.state["refused"]
    kernel["request_outside"] = refused(kernel_call)
    kernel["attempts_refused"] = sitecustomize.state["refused"] - before_kernel

# 2 — the constructor every other OpenAI client goes through (#2391).
from argumentation_analysis.core.utils.network_utils import build_async_openai_client
other = build_async_openai_client(api_key="probe")
def other_call():
    asyncio.run(other._client.get({outside!r}))
constructor = {{"base_url": str(other.base_url), "request_outside": refused(other_call)}}

out = {{
    "endpoint": base, "model": model,
    "route_is_the_relay": base == {relay!r} and model == {model!r},
    "route_keys_are_a_word": all(os.environ.get(n) == "relay-local-only" for n in {words!r}),
    "paid_route_names_empty": {{n: not os.environ.get(n) for n in {paid!r}}},
    "kernel_path": kernel,
    "other_clients_constructor": constructor,
    "wall_clock_scale": os.environ.get("LLM_WALL_CLOCK_SCALE"),
    "semantic_pair_present": bool(os.environ.get("SEMANTIC_INDEX_EMBEDDING_API_KEY")),
    "names_in_process": len(os.environ),
    "guard_refusals_so_far": sitecustomize.state["refused"],
}}
print("PREFLIGHT_JSON " + json.dumps(out))
"""


# ── the proxy listener (veto 2) ────────────────────────────────────────────

_veto = {"server": None, "count": 0, "lock": threading.Lock()}


class _VetoHandler(socketserver.BaseRequestHandler):
    """One connection: record method and host (never a URL, never a body), close."""

    def handle(self) -> None:
        try:
            first = self.request.recv(1024).split(b"\r\n")[0].decode("latin-1")
        except Exception:  # noqa: BLE001 — a veto records what it can read
            first = ""
        parts = first.split(" ")
        method, target = (parts + ["", ""])[:2]
        host = target.split("://")[-1].split("/")[0] if "://" in target else target
        with _veto["lock"]:
            _veto["count"] += 1
        if VETO_LOG.parent.exists():
            with VETO_LOG.open("a", encoding="utf-8") as log:
                log.write(json.dumps({
                    "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                    "pid": os.getpid(), "method": method[:16], "host": host[:80],
                }) + "\n")


class _VetoServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


def veto_start() -> bool:
    """Own the proxy listener's port; False when another process owns it."""
    if _veto["server"] is not None:
        return True
    try:
        server = _VetoServer((VETO_HOST, VETO_PORT), _VetoHandler)
    except OSError:
        return False
    _veto["server"] = server
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return True


def veto_count() -> int:
    with _veto["lock"]:
        return _veto["count"]


# ── environment, preflight, serve ──────────────────────────────────────────

def environment() -> dict:
    """The servers' environment: the system's names, the interpreter's own
    directories first on PATH (what the environment's activation does), the
    route, the two vetoes."""
    env = {name: os.environ[name] for name in SYSTEM_NAMES if os.environ.get(name)}
    home = Path(sys.executable).parent
    first = [str(home)] + [
        str(home / part)
        for part in ("Library/mingw-w64/bin", "Library/usr/bin", "Library/bin", "Scripts")
        if (home / part).is_dir()
    ]
    env["PATH"] = os.pathsep.join(first + [env.get("PATH", "")])
    env.update(ROUTE)
    # Veto 1 — inside every child: the guard is imported by the interpreter
    # itself, before the application's first line.
    env["PYTHONPATH"] = os.pathsep.join([str(GUARD), str(ROOT), str(HERE)])
    env["P409_EGRESS_GUARD_LOG"] = str(GUARD_LOG)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUNBUFFERED"] = "1"
    env["FASTAPI_PORT"] = str(API_PORT)
    return env


def reportable(stderr: str) -> str:
    """What of a child's stderr may reach the launcher's output — never the
    text itself. The application's loader prints a masked fingerprint of a
    key when a caller's value differs from a ``.env`` (measured 01/01: a
    failure path that printed the raw tail of stderr carried that fingerprint
    into a session's output). The full stderr stays in ``logs/child_stderr.log``
    (gitignored, this seat); here: its line count, and the trace's own lines,
    each with any ``abc...def`` shape blanked.
    """
    LOGS.mkdir(parents=True, exist_ok=True)
    (LOGS / "child_stderr.log").write_text(stderr, encoding="utf-8")
    kept = []
    for raw in stderr.splitlines():
        text = raw.strip()
        if "EnvironmentManager" in text or "divergence" in text:
            continue
        if not (text.startswith("Traceback") or text.startswith('File "')
                or "Error" in text.split(":")[-1][:40]):
            continue
        text = re.sub(r"\S*\.\.\.\S*", "<masked>", text)
        kept.append(text[:200])
    return f"({len(stderr.splitlines())} line(s) of stderr kept in the log; the trace:)\n" + \
        "\n".join(kept[-12:])


def preflight() -> int:
    """Measure the route and the two vetoes in a child carrying the servers'
    environment. Starts nothing. Prints what it measured."""
    LOGS.mkdir(parents=True, exist_ok=True)
    out = subprocess.run(
        [sys.executable, str(HERE / "serve_visit.py"), "_probe"],
        cwd=str(ROOT), env=environment(), capture_output=True, text=True,
        encoding="utf-8",
    )
    line = [l for l in out.stdout.splitlines() if l.startswith("PREFLIGHT_JSON ")]
    if out.returncode != 0 or not line:
        print("PREFLIGHT FAILED TO MEASURE — nothing is started.", flush=True)
        print(reportable(out.stderr), flush=True)
        return 1
    answer = json.loads(line[-1][len("PREFLIGHT_JSON "):])
    print(json.dumps(answer, ensure_ascii=False, indent=2), flush=True)
    kernel = answer.get("kernel_path", {})
    other = answer.get("other_clients_constructor", {})
    ok = (
        answer["route_is_the_relay"]
        and answer["route_keys_are_a_word"]
        and all(answer["paid_route_names_empty"].values())
        and kernel.get("service_built") is True
        and kernel.get("base_url", "").rstrip("/") == RELAY
        and kernel.get("request_outside") == "refused by the in-process guard"
        and other.get("request_outside") == "refused by the in-process guard"
    )
    print("PREFLIGHT:", "OK — the local model, no paid route, the kernel path's "
          "client is covered" if ok else "REFUSED", flush=True)
    return 0 if ok else 1


def probe() -> int:
    """The preflight's child (``_probe``): carries the servers' environment,
    owns the proxy listener's port, and measures in this very process — a
    second listener on the same port (SO_REUSEADDR lets it bind on Windows)
    would make the count a matter of luck."""
    if not veto_start():
        print("PREFLIGHT_JSON " + json.dumps({"error": "the proxy listener's port is taken"}))
        return 0
    code = PROBE.format(relay=RELAY, model=MODEL, paid=PAID, words=WORDS, outside=OUTSIDE)
    try:
        exec(compile(code, "<probe>", "exec"), {"__name__": "__probe__"})
        return 0
    except Exception:  # noqa: BLE001 — the preflight reports, it never hides
        import traceback

        traceback.print_exc()
        return 1


def relay_is_the_lanes() -> bool:
    original = (ROOT / ".tmp" / "p359" / "swift_proxy.py").read_bytes()
    copy = (HERE / "swift_proxy.py").read_bytes()
    return hashlib.sha256(original).digest() == hashlib.sha256(copy).digest()


def _get(url: str, timeout: float = 4.0) -> int:
    """A loopback GET, never proxied: opener built without the environment."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(url, timeout=timeout) as response:
            return response.status
    except Exception:  # noqa: BLE001 — not up yet is one answer among others
        return 0


def wait_for(name: str, url: str, seconds: float) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if _get(url) == 200:
            print(f"READY {name} {url}", flush=True)
            return True
        time.sleep(1.0)
    print(f"NOT READY {name} {url} after {seconds:.0f} s", flush=True)
    return False


def serve() -> int:
    LOGS.mkdir(parents=True, exist_ok=True)
    if preflight() != 0:
        return 1
    if not veto_start():
        print(f"the proxy listener's port {VETO_PORT} is taken: another process of the "
              "visit owns it. Stopping here instead of guessing.", flush=True)
        return 1
    print(f"proxy listener: {VETO_HOST}:{VETO_PORT} (this process, pid {os.getpid()})", flush=True)
    print(f"in-process guard: {GUARD / 'sitecustomize.py'}, log {GUARD_LOG}", flush=True)
    same = relay_is_the_lanes()
    print("relay copy is the lane's relay (same sha256):", same, flush=True)
    if not same:
        return 1

    children: dict = {}
    commands = {
        "relay": [sys.executable, str(HERE / "swift_proxy.py"), str(RELAY_PORT),
                  str(HERE / "relay_log.jsonl"), HUB, str(ROOT / ".env")],
        "api": [sys.executable, "-m", "uvicorn", "api.main:app",
                "--host", "127.0.0.1", "--port", str(API_PORT)],
        "page": [sys.executable, "-m", "uvicorn", "interface_web.app:app",
                 "--host", "127.0.0.1", "--port", str(PAGE_PORT)],
    }
    try:
        with (LOGS / "relay.log").open("ab") as log:
            children["relay"] = subprocess.Popen(
                commands["relay"], cwd=str(ROOT), env=environment(), stdout=log, stderr=log)
        # The relay's own proof: it answers on its port.
        if not wait_for("relay models", f"http://127.0.0.1:{RELAY_PORT}/v1/models", 30):
            return 1
        with (LOGS / "api.log").open("ab") as log:
            children["api"] = subprocess.Popen(
                commands["api"], cwd=str(ROOT), env=environment(), stdout=log, stderr=log)
        if not wait_for("api", f"http://127.0.0.1:{API_PORT}/api/health", 240):
            return 1
        with (LOGS / "page.log").open("ab") as log:
            children["page"] = subprocess.Popen(
                commands["page"], cwd=str(ROOT), env=environment(), stdout=log, stderr=log)
        # Through the page: the proxy to the API must not be caught by a veto.
        if not wait_for("page", f"http://127.0.0.1:{PAGE_PORT}/api/health", 120):
            return 1
        if not wait_for("page shell", f"http://127.0.0.1:{PAGE_PORT}/", 30):
            return 1
        PIDS.write_text(json.dumps({name: child.pid for name, child in children.items()}
                                   | {"launcher": os.getpid()}), encoding="utf-8")
        print("SERVING " + json.dumps({name: child.pid for name, child in children.items()}),
              flush=True)
        while True:
            for name, child in children.items():
                if child.poll() is not None:
                    print(f"{name} exited with {child.returncode}", flush=True)
                    return child.returncode or 1
            time.sleep(2.0)
    except KeyboardInterrupt:
        return 0
    finally:
        stop_children(children)


def stop_children(children: dict) -> None:
    for name, child in children.items():
        if child.poll() is None:
            subprocess.run(["taskkill", "/PID", str(child.pid), "/T", "/F"],
                           capture_output=True)
            print(f"{name} (pid {child.pid}): stopped", flush=True)


def stop() -> int:
    pids = json.loads(PIDS.read_text(encoding="utf-8")) if PIDS.exists() else {}
    launcher = pids.get("launcher")
    for name, pid in pids.items():
        result = subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)
        print(f"{name} (pid {pid}): {'stopped' if result.returncode == 0 else 'already gone'}",
              flush=True)
    if launcher:
        subprocess.run(["taskkill", "/PID", str(launcher), "/T", "/F"], capture_output=True)
    PIDS.write_text("{}", encoding="utf-8")
    return 0


def main() -> int:
    mode = sys.argv[1] if len(sys.argv) > 1 else "preflight"
    if mode == "_probe":
        return probe()
    if mode == "preflight":
        return preflight()
    if mode == "serve":
        return serve()
    if mode == "stop":
        return stop()
    print("unknown mode", mode, flush=True)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
