"""Row 409 — the visit of the three pages with a real run.

The report, the debate and « Spectacular », on a public text of ``examples/``
(``scenarios/media.txt``, the shortest), against the page and the API the
launcher of the visit started (``.tmp/p409/serve_visit.py``): the local model
through the loopback relay, nothing paid, nothing out.

For each page: what the page showed, one capture at each step, and the time
each step took, read on the clock of this machine. The machine also reads
what the page draws (the run's identifier, the progress, the report's length,
the sections and their titles, any sentence about the semantic lens); the
eye reads the captures afterwards.

The browser is headless Edge with an isolated profile — the shared MCP
browser profile belongs to another lane.
"""

import ctypes
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from playwright.sync_api import sync_playwright

# This folder is ``<checkout>/.tmp/p409/``: everything is read from the file's own
# place. ``P409_ATTEMPT`` keeps the captures of one visit apart from another's.
P409 = Path(os.path.abspath(__file__)).parent
ROOT = Path(os.environ.get("P409_ROOT") or P409.parents[1])
ATTEMPT = os.environ.get("P409_ATTEMPT", "attempt1")
CAP = P409 / "captures" / ATTEMPT
OUT = P409 / f"visit_report_{ATTEMPT}.json"
PHASES_OUT = P409 / f"phases_{ATTEMPT}.txt"
PAGE_URL = "http://127.0.0.1:%s/" % os.environ.get("P409_PAGE_PORT", "5103")
API = "http://127.0.0.1:%s" % os.environ.get("P409_API_PORT", "8095")
# The shortest public text of ``examples/scenarios``: the first attempt (345
# words) was still running at 57 minutes.
TEXT = (ROOT / "examples" / "scenarios" / "media.txt").read_text(encoding="utf-8")

# How long each page is followed before the visit records « not finished ».
CAP_SUBMIT = 90        # s — the page must answer a submission (identifier or cause)
CAP_REPORT = 90 * 60   # s — the report's run
CAP_SECTIONS = 180     # s — « Spectacular » reads the finished run
CAP_DEBATE = 60 * 60   # s — the debate's run
POLL = 5               # s — between two readings of a run's state
MIN_FREE_GB = 10       # the first attempt was killed by the harness at 0.91 GB free

report = {"attempt": ATTEMPT, "started_utc": None,
         "text": {"file": "examples/scenarios/media.txt",
                  "characters": len(TEXT), "words": len(TEXT.split())},
         "report": {}, "spectacular": {}, "debate": {}, "captures": [], "memory": []}


class _MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]


def memory() -> dict:
    """The seat's memory: free physical, and the commit left."""
    state = _MEMORYSTATUSEX()
    state.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(state))
    gib = 2 ** 30
    return {"free_gb": round(state.ullAvailPhys / gib, 2),
            "commit_free_gb": round(state.ullAvailPageFile / gib, 2),
            "commit_limit_gb": round(state.ullTotalPageFile / gib, 2)}


def servers_memory_mb() -> dict:
    """Private memory of the visit's own servers (pids the launcher recorded)."""
    try:
        import psutil
    except Exception:  # noqa: BLE001 — recorded as unreadable
        return {"readable": False}
    out = {}
    try:
        pids = json.loads((P409 / "pids.json").read_text(encoding="utf-8"))
        for name, pid in pids.items():
            try:
                info = psutil.Process(int(pid)).memory_info()
                out[name] = round(getattr(info, "private", info.vms) / 2 ** 20)
            except Exception:  # noqa: BLE001 — gone is one answer
                out[name] = None
    except Exception:  # noqa: BLE001
        return {"readable": False}
    out["readable"] = True
    return out


def save() -> None:
    """The record is on disk at every step: a stopped visit leaves its measures."""
    report["saved_utc"] = now()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")


def phase_lines() -> int:
    """The durations the API's log gives to each finished phase, kept apart
    from that log (which carries nothing to keep). Returns how many."""
    path = LOGS / "api.log"
    if not path.exists():
        return 0
    kept = []
    with path.open(encoding="utf-8", errors="replace") as handle:
        for line in handle:
            if "completed using" in line and "Phase" in line:
                kept.append(line.rstrip("\r\n")[:200])
    PHASES_OUT.write_text("\n".join(kept) + "\n", encoding="utf-8")
    return len(kept)


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def say(*parts) -> None:
    print(f"[{now()}]", *parts, flush=True)


def get_json(path: str):
    """A loopback GET, never proxied."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(API + path, timeout=20) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        try:
            body = json.loads(exc.read().decode("utf-8"))
        except Exception:  # noqa: BLE001 — the status is the fact
            body = None
        return exc.code, body
    except Exception as exc:  # noqa: BLE001 — recorded, the visit goes on
        return 0, {"error": type(exc).__name__}


def shoot(page, name, full=False) -> None:
    CAP.mkdir(parents=True, exist_ok=True)
    path = CAP / f"{name}.png"
    page.screenshot(path=str(path), full_page=full)
    data = path.read_bytes()
    report["captures"].append({"file": path.name, "bytes": len(data),
                               "sha256": hashlib.sha256(data).hexdigest()[:16],
                               "at": now(), "full_page": full})
    say(f"capture {path.name} ({len(data):,} bytes)")


def text_of(page, selector, default=""):
    locator = page.locator(selector)
    try:
        if locator.count() == 0:
            return default
        return " ".join(locator.first.inner_text().split())
    except Exception:  # noqa: BLE001 — not drawn is one answer
        return default


def first_visible(page, selectors, cap):
    """The first selector the page draws among ``selectors``, or None."""
    end = time.monotonic() + cap
    while time.monotonic() < end:
        for selector in selectors:
            try:
                locator = page.locator(selector)
                if locator.count() > 0 and locator.first.is_visible():
                    return selector
            except Exception:  # noqa: BLE001 — not yet
                pass
        page.wait_for_timeout(500)
    return None


def _status(url: str) -> int:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(url, timeout=10) as response:
            return response.status
    except Exception:  # noqa: BLE001 — not answering is one answer
        return 0


def wait_servers(cap=480) -> bool:
    """The page and its API both answer before the visit begins (bounded)."""
    end = time.monotonic() + cap
    while time.monotonic() < end:
        if _status(API + "/api/health") == 200 and _status(PAGE_URL) == 200:
            say("servers: the page and its API answer")
            return True
        time.sleep(5)
    say("servers: the page or its API did not answer within the bound")
    return False


LOGS = ROOT / ".tmp" / "p409" / "logs"


def counts() -> dict:
    """Lines of the servers' own journals: what the visit can be read against.
    The relay's journal lives at the root of the visit's folder; the guard's
    and the launcher's, under ``logs``."""
    out = {}
    places = {"relay_log.jsonl": P409, "egress_guard.jsonl": LOGS, "proxy_veto.jsonl": LOGS,
              "api.log": LOGS, "page.log": LOGS, "relay.log": LOGS}
    for name, folder in places.items():
        path = folder / name
        out[name] = len(path.read_text(encoding="utf-8", errors="replace").splitlines()) \
            if path.exists() else 0
    return out


def follow(path_of, cap, page=None, mid_name=None, mid_after=30):
    """Read a run's state until it ends or ``cap`` is reached; one capture in
    the middle if asked. At each change of phase the visit records the seat's
    memory, its servers' memory and the phases the API's log says are done,
    and saves its record. Returns the last state read and the timeline."""
    timeline, mid, end = [], False, time.monotonic() + cap
    mid_at = time.monotonic() + mid_after
    last_key = None
    state = {}
    while time.monotonic() < end:
        code, state = get_json(path_of)
        if isinstance(state, dict):
            key = (state.get("status"), state.get("phases_done"))
            entry = {k: state.get(k) for k in ("status", "phases_done", "phases_total")} | {"code": code}
            if key != last_key:
                # A change: sample, keep the phase durations, save.
                sample = {"at": now(), "run": path_of.split("/")[2], **entry,
                          "seat": memory(), "servers_mb": servers_memory_mb()}
                sample["phases_logged"] = phase_lines()
                report["memory"].append(sample)
                save()
                say(f"run {path_of.split('/')[2]}: status {entry['status']}, "
                    f"{entry['phases_done']}/{entry['phases_total']} phases — "
                    f"seat free {sample['seat']['free_gb']} GB, commit left "
                    f"{sample['seat']['commit_free_gb']} GB")
                last_key = key
            timeline.append(entry)
            if state.get("status") in ("completed", "failed") or code == 404:
                return state, timeline
        else:
            timeline.append({"code": code})
        if mid_name and not mid and time.monotonic() >= mid_at and page is not None:
            mid = True
            block = page.locator("[data-testid='report-progress'], [data-testid='debate-progress']")
            if block.count() > 0:
                block.first.scroll_into_view_if_needed()
            page.wait_for_timeout(500)
            shoot(page, mid_name)
        page_wait = page.wait_for_timeout(POLL * 1000) if page is not None else time.sleep(POLL)
    return (state if isinstance(state, dict) else {}), timeline


def visit_report(page) -> None:
    """The report page: a submission, its run, what the page drew."""
    out = report["report"]
    page.locator(".tab-button", has_text="Analyseur").first.click()
    page.wait_for_selector("#argument-text")
    page.fill("#argument-text", TEXT)
    option = page.locator("[data-testid='render-report-option']")
    if not option.is_checked():
        option.check()
    page.evaluate("window.scrollTo(0, 0)")
    page.wait_for_timeout(700)
    shoot(page, "report_1_filled")

    t0 = time.monotonic()
    page.get_by_role("button", name="🔍 Analyser l'argument").click()
    say("report: submitted")
    seen = first_visible(page, ["[data-testid='report-run-id']", "[data-testid='report-gone']"],
                         CAP_SUBMIT)
    out["answered_after_s"] = round(time.monotonic() - t0, 1)
    out["first_drawn"] = seen
    page.wait_for_timeout(700)
    shoot(page, "report_2_submitted")
    out["error_drawn"] = text_of(page, ".error-message")
    out["gone"] = text_of(page, "[data-testid='report-gone']")
    out["cause"] = text_of(page, "[data-testid='report-cause']")

    drawn = text_of(page, "[data-testid='report-run-id']")
    out["run_id_drawn"] = drawn
    found = re.search(r"([0-9a-f]{8,})", drawn)
    if not found:
        out["verdict"] = "no run identifier drawn"
        return
    run_id = found.group(1)
    state, timeline = follow(f"/api/report/runs/{run_id}", CAP_REPORT, page,
                             "report_3_progress", mid_after=45)
    out["run"] = {k: (state.get(k) if isinstance(state, dict) else None) for k in
                  ("run_id", "status", "phases_done", "phases_total", "error",
                   "started_at", "completed_at", "retention_seconds")}
    out["seconds"] = round(time.monotonic() - t0, 1)
    out["readings"] = len(timeline)
    out["timeline_first"] = timeline[:3]
    out["timeline_last"] = timeline[-3:]
    payload = (state or {}).get("report") or {}
    out["report_payload"] = {k: payload.get(k) for k in
                             ("status", "cause", "argument_map_status", "argument_map_cause")}
    out["report_characters"] = len(payload.get("text") or "")
    # What the page drew at the end.
    page.wait_for_timeout(2500)
    page.evaluate("window.scrollTo(0, 0)")
    page.wait_for_timeout(500)
    shoot(page, "report_4_end_top")
    out["page_map_status"] = text_of(page, "[data-testid='report-map-status']")
    out["page_cause"] = text_of(page, "[data-testid='report-cause']")
    out["page_gone"] = text_of(page, "[data-testid='report-gone']")
    out["page_report_characters"] = len(text_of(page, "[data-testid='analyzer-report']"))
    if page.locator("[data-testid='analyzer-report']").count() > 0:
        page.locator("[data-testid='analyzer-report']").first.scroll_into_view_if_needed()
        page.wait_for_timeout(500)
        shoot(page, "report_5_report")
        (CAP / "report_text_as_drawn.txt").write_text(
            text_of(page, "[data-testid='analyzer-report']"), encoding="utf-8")
    out["verdict"] = ("the page draws the report" if out["page_report_characters"] > 200
                      else "the page does not draw a report")
    say(f"report: {out['verdict']} in {out['seconds']} s — status {out['run']['status']}, "
        f"{out['run']['phases_done']}/{out['run']['phases_total']} phases")


def visit_spectacular(page, run_id) -> None:
    """« Spectacular » on the report's run: the time to its sections, their
    titles, and whether the page speaks of the semantic lens."""
    out = report["spectacular"]
    page.locator(".tab-button", has_text="Spectacular").first.click()
    t0 = time.monotonic()
    seen = first_visible(page, ["[data-testid='spectacular-sections']"], CAP_SECTIONS)
    out["sections_after_s"] = round(time.monotonic() - t0, 1)
    out["sections_drawn"] = seen is not None
    page.wait_for_timeout(1000)
    page.evaluate("window.scrollTo(0, 0)")
    page.wait_for_timeout(500)
    shoot(page, "spectacular_1_top")
    body = " ".join(page.inner_text("body").split())
    out["page_characters"] = len(body)
    out["body_as_drawn"] = body[:6000]
    out["speaks_of_semantic_lens"] = bool(re.search(r"sémantique|semantic|embedding|index", body, re.I))
    out["semantic_sentences"] = [m.group(0) for m in
                                 re.finditer(r"[^..\n]{0,160}(?:sémantique|semantic|embedding)[^..\n]{0,160}",
                                             body, re.I)][:8]
    sections = page.locator("[data-testid^='section-']")
    titles = []
    for index in range(sections.count()):
        try:
            titles.append({"testid": sections.nth(index).get_attribute("data-testid"),
                           "head": " ".join(sections.nth(index).inner_text().split())[:260]})
        except Exception:  # noqa: BLE001 — recorded as unreadable
            titles.append({"index": index, "head": None})
    out["sections"] = titles
    out["section_count"] = len(titles)
    shoot(page, "spectacular_2_full", full=True)
    say(f"spectacular: sections drawn={out['sections_drawn']} after {out['sections_after_s']} s, "
        f"{out['section_count']} sections, speaks of the semantic lens: "
        f"{out['speaks_of_semantic_lens']}")


def visit_debate(page) -> None:
    """The debate page: a submission, its run, what the page drew."""
    out = report["debate"]
    page.locator(".tab-button", has_text="Débat").first.click()
    box = page.locator("textarea[aria-label='Sujet du débat']")
    box.wait_for()
    box.fill(TEXT)
    page.evaluate("window.scrollTo(0, 0)")
    page.wait_for_timeout(700)
    t0 = time.monotonic()
    page.get_by_role("button", name="Lancer le debat").click()
    say("debate: submitted")
    seen = first_visible(page, ["[data-testid='debate-run-id']", "[data-testid='debate-gone']",
                                 "[data-testid='debate-cause']"], CAP_SUBMIT)
    out["answered_after_s"] = round(time.monotonic() - t0, 1)
    out["first_drawn"] = seen
    out["error"] = text_of(page, "[data-testid='debate-error']")
    out["gone"] = text_of(page, "[data-testid='debate-gone']")
    out["cause"] = text_of(page, "[data-testid='debate-cause']")
    page.wait_for_timeout(700)
    shoot(page, "debate_1_submitted")

    drawn = text_of(page, "[data-testid='debate-run-id']")
    found = re.search(r"([0-9a-f]{8,})", drawn)
    if not found:
        out["verdict"] = "no run identifier drawn"
        return
    run_id = found.group(1)
    state, timeline = follow(f"/api/debate/runs/{run_id}", CAP_DEBATE, page,
                             "debate_2_progress", mid_after=120)
    out["run"] = {k: (state.get(k) if isinstance(state, dict) else None) for k in
                  ("run_id", "status", "phases_done", "phases_total", "error",
                   "started_at", "completed_at")}
    out["seconds"] = round(time.monotonic() - t0, 1)
    out["readings"] = len(timeline)
    out["timeline_first"] = timeline[:3]
    out["timeline_last"] = timeline[-3:]
    payload = (state or {}).get("debate") or {}
    out["debate_payload"] = {k: payload.get(k) for k in
                             ("status", "cause", "transcripts", "winner", "quality",
                              "quality_source")}
    out["debate_payload_exchanges"] = len(payload.get("exchanges") or [])
    page.wait_for_timeout(2500)
    page.evaluate("window.scrollTo(0, 0)")
    page.wait_for_timeout(500)
    shoot(page, "debate_3_end_top")
    for key, selector in (("page_progress", "[data-testid='debate-progress']"),
                          ("page_subject", "[data-testid='debate-subject']"),
                          ("page_verdict", "[data-testid='debate-verdict']"),
                          ("page_absences", "[data-testid='debate-absences']"),
                          ("page_gone", "[data-testid='debate-gone']"),
                          ("page_cause", "[data-testid='debate-cause']")):
        out[key] = text_of(page, selector)
    out["page_exchanges"] = page.locator(".debate-exchange, [data-testid^='debate-exchange']").count()
    if out["page_verdict"]:
        page.locator("[data-testid='debate-verdict']").first.scroll_into_view_if_needed()
        page.wait_for_timeout(500)
        shoot(page, "debate_4_verdict")
    shoot(page, "debate_5_full", full=True)
    out["verdict"] = "the page draws a verdict" if out["page_verdict"] else \
        ("the run did not end within the cap" if out["run"]["status"] not in ("completed", "failed")
         else "the run ended, the page draws no verdict")
    say(f"debate: {out['verdict']} — {out['seconds']} s, status {out['run']['status']}, "
        f"{out['run']['phases_done']}/{out['run']['phases_total']} phases")


def main() -> int:
    CAP.mkdir(parents=True, exist_ok=True)
    report["started_utc"] = now()
    # The head the servers and the page's bundle were built from (the checkout).
    report["head"] = subprocess.run(
        ["git", "-C", str(ROOT), "rev-parse", "--short=9", "HEAD"],
        capture_output=True, text=True, check=False).stdout.strip()
    seat = memory()
    report["seat_at_start"] = seat
    if seat["free_gb"] < MIN_FREE_GB:
        # The first attempt was stopped by the harness at 0.91 GB free: a
        # server of an hour is not started on a seat that cannot hold it.
        say(f"not started: the seat has {seat['free_gb']} GB free of "
            f"{round(seat['commit_limit_gb'])} GB committed limit (the visit asks {MIN_FREE_GB})")
        report["not_started_reason"] = "seat memory below the bound"
        save()
        return 3
    say(f"visit starts ({ATTEMPT}) — head {report['head']}, text: {len(TEXT)} characters, "
        f"{len(TEXT.split())} words — seat free {seat['free_gb']} GB, commit left "
        f"{seat['commit_free_gb']} GB")
    if not wait_servers():
        save()
        return 2
    report["journals_before"] = counts()
    save()
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page(viewport={"width": 1366, "height": 900}, device_scale_factor=1)
        page.goto(PAGE_URL, wait_until="networkidle")
        # A clean slate: no run remembered from an earlier attempt.
        page.evaluate("window.localStorage.clear()")
        page.reload(wait_until="networkidle")
        page.wait_for_timeout(800)
        shoot(page, "page_0_arrival")
        report["arrival"] = " ".join(page.inner_text("body").split())[:500]
        save()
        try:
            visit_report(page)
        except Exception as exc:  # noqa: BLE001 — the visit records and goes on
            report["report"]["exception"] = f"{type(exc).__name__}: {exc}"[:300]
            say("report: exception", report["report"]["exception"])
            shoot(page, "report_exception")
        save()
        run = report["report"].get("run") or {}
        if run.get("status") == "completed":
            try:
                visit_spectacular(page, run.get("run_id"))
            except Exception as exc:  # noqa: BLE001
                report["spectacular"]["exception"] = f"{type(exc).__name__}: {exc}"[:300]
                say("spectacular: exception", report["spectacular"]["exception"])
                shoot(page, "spectacular_exception")
            save()
        try:
            visit_debate(page)
        except Exception as exc:  # noqa: BLE001
            report["debate"]["exception"] = f"{type(exc).__name__}: {exc}"[:300]
            say("debate: exception", report["debate"]["exception"])
            shoot(page, "debate_exception")
        save()
        browser.close()
    report["ended_utc"] = now()
    report["phases_logged"] = phase_lines()
    after = counts()
    report["journals_after"] = after
    report["journals_delta"] = {name: after[name] - report["journals_before"][name]
                                for name in after}
    report["seat_at_end"] = memory()
    say("journals, lines added by the visit:", json.dumps(report["journals_delta"]))
    save()
    say("visit ends — report:", json.dumps({k: report["report"].get(k) for k in
        ("verdict", "seconds", "answered_after_s")}, ensure_ascii=False))
    say("spectacular:", json.dumps({k: report["spectacular"].get(k) for k in
        ("sections_drawn", "sections_after_s", "section_count", "speaks_of_semantic_lens")},
        ensure_ascii=False))
    say("debate:", json.dumps({k: report["debate"].get(k) for k in
        ("verdict", "seconds", "answered_after_s")}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
