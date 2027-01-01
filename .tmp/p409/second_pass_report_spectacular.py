# -*- coding: utf-8 -*-
"""Row 409 — the second pass: the finished run, the report the page draws, and
the « Spectacular » tab on the same run.

The first visit follows the report's run for 90 minutes (CAP_REPORT). On the
local model the run takes longer — the wall clock is scaled by
``LLM_WALL_CLOCK_SCALE``, the factor the lane's panel runs use on this seat —
so the first pass records the page **in the middle of the run**, and
``visit_spectacular`` is skipped: the tab is only visited when the run's
status is « completed ».

This pass runs once the run is over. The browser is given the run's identifier
(``epita:report-run``, the key the analysis page writes and the « Spectacular »
tab reads), and the two pages are read again on the **same run**: the report
the page draws, and the sections the tab draws, with the sentence about the
semantic lens.

Nothing is started here: the servers are the ones the first pass left running
— their stop waits for this run (``serve_visit.py``: ``run_in_flight``).

    python .tmp/p409/second_pass_report_spectacular.py [run_id]
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

P409 = Path(os.path.abspath(__file__)).parent
sys.path.insert(0, str(P409))

import visit_three_pages_409 as v  # noqa: E402  (the helpers of the first pass)

RUN_ID = (sys.argv[1] if len(sys.argv) > 1 else "0b45b78079c34df0bb073698264fc360")
OUT = P409 / "visit_report_secondpass.json"
CAP = P409 / "captures" / "secondpass"
# The first pass's own captures stay where they are: this pass writes beside
# them, in its own folder, and says so in every file name.
v.CAP = CAP

WAIT_RUN = 4 * 3600      # s — the run is given the time it takes
POLL_RUN = 20            # s — between two readings of the run's state
CAP_REPORT_TEXT = 180    # s — the report's text on the analysis page
CAP_SECTIONS = 300       # s — the « Spectacular » sections

out = {"run_id": RUN_ID, "started_utc": v.now(), "phase": "waiting for the run"}


def save() -> None:
    """This pass's own record. It never touches the first pass's file: the
    first pass's report is written by its own process."""
    out["saved_utc"] = v.now()
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")


def run_state() -> dict:
    """The run's state, as a mapping.

    ``v.get_json`` answers a ``(status, body)`` pair — the second pass was
    written as if it answered the body alone, and died on the pair.
    """
    try:
        status, body = v.get_json(f"/api/report/runs/{RUN_ID}")
    except Exception:  # noqa: BLE001 — the API may be busy: one more reading
        return {}
    if status != 200 or not isinstance(body, dict):
        return {}
    return body


def wait_for_run() -> dict:
    end = time.monotonic() + WAIT_RUN
    last = None
    while time.monotonic() < end:
        state = run_state()
        status = state.get("status")
        if status != last:
            last = status
            v.say(f"second pass: run status {status}, "
                  f"{state.get('phases_done')}/{state.get('phases_total')} phases")
            out["run_state_at_last_read"] = {
                k: state.get(k) for k in
                ("status", "phases_done", "phases_total", "started_at", "completed_at")
            }
            save()
        if status in ("completed", "failed"):
            out["run"] = {k: state.get(k) for k in
                          ("run_id", "status", "phases_done", "phases_total", "error",
                           "started_at", "completed_at", "retention_seconds")}
            return state
        time.sleep(POLL_RUN)
    out["run"] = {"status": "not finished within the cap"}
    return {}


def main() -> int:
    state = wait_for_run()
    v.say(f"second pass: the run is {out.get('run', {}).get('status')}")
    if not state:
        v.say("second pass: no run to read")
        save()
        return 3
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page(viewport={"width": 1366, "height": 900}, device_scale_factor=1)
        page.goto(v.PAGE_URL, wait_until="networkidle")
        # The browser is fresh: the run's identifier is given to it, the key
        # the analysis page writes and the « Spectacular » tab reads.
        page.evaluate(
            "id => window.localStorage.setItem('epita:report-run', id)", RUN_ID
        )
        page.reload(wait_until="networkidle")
        page.wait_for_timeout(800)
        v.shoot(page, "second_0_arrival")

        # The analysis page: the report the run produced.
        page.locator(".tab-button", has_text="Analyseur").first.click()
        t0 = time.monotonic()
        seen = v.first_visible(page, ["[data-testid='analyzer-report']"], CAP_REPORT_TEXT)
        out["report_text_after_s"] = round(time.monotonic() - t0, 1)
        out["report_drawn"] = seen is not None
        page.wait_for_timeout(700)
        page.evaluate("window.scrollTo(0, 0)")
        page.wait_for_timeout(500)
        v.shoot(page, "second_1_report_top")
        report_text = v.text_of(page, "[data-testid='analyzer-report']")
        out["report_characters"] = len(report_text)
        out["map_status"] = v.text_of(page, "[data-testid='report-map-status']")
        out["cause"] = v.text_of(page, "[data-testid='report-cause']")
        out["run_id_drawn"] = v.text_of(page, "[data-testid='report-run-id']")
        (CAP).mkdir(parents=True, exist_ok=True)
        (CAP / "report_text_as_drawn.txt").write_text(report_text, encoding="utf-8")

        # The « Spectacular » tab: the sections of the same run.
        page.locator(".tab-button", has_text="Spectacular").first.click()
        t0 = time.monotonic()
        seen = v.first_visible(page, ["[data-testid='spectacular-sections']"], CAP_SECTIONS)
        out["sections_after_s"] = round(time.monotonic() - t0, 1)
        out["sections_drawn"] = seen is not None
        page.wait_for_timeout(1000)
        page.evaluate("window.scrollTo(0, 0)")
        page.wait_for_timeout(500)
        v.shoot(page, "second_2_spectacular_top")
        body = " ".join(page.inner_text("body").split())
        out["page_characters"] = len(body)
        out["body_as_drawn"] = body[:6000]
        (CAP / "spectacular_body_as_drawn.txt").write_text(body, encoding="utf-8")
        out["speaks_of_semantic_lens"] = bool(
            v.re.search(r"sémantique|semantic|embedding|index", body, v.re.I)
        )
        out["semantic_sentences"] = [m.group(0) for m in v.re.finditer(
            r"[^..\n]{0,160}(?:sémantique|semantic|embedding)[^..\n]{0,160}", body, v.re.I)
        ][:8]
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
        v.shoot(page, "second_3_spectacular_full", full=True)
        browser.close()
    out["ended_utc"] = v.now()
    v.say(f"second pass: report drawn={out.get('report_drawn')} "
          f"({out.get('report_characters')} characters), "
          f"sections drawn={out.get('sections_drawn')} ({out.get('section_count')}), "
          f"speaks of the semantic lens: {out.get('speaks_of_semantic_lens')}")
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
