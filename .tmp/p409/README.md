# The visit of the three pages: the scripts, for another seat

Row 409 of the queue (#3533). The report, the debate and « Spectacular », each visited
with a real run on the **local model only**, a screenshot and a time.

These are the scripts as they ran on `myia-po-2025` on 01/01/2027, made portable: the
checkout, the hub and the attempt are read from the file's own place, or from the
environment. This branch is a hand-over, not a change to merge: the coordinator asked
for it, in case the visit has to run on a seat that has the memory and the model.

## What ran, and what did not

- Ran: `preflight`, `serve`, the report page submitted and followed. That first visit
  stopped after 57 minutes, killed by the harness's memory guard at 0.91 GB free:
  11 of 45 phases, eight of them in the first 3 minutes.
- Not reached with a real run: the end of the report, the debate, « Spectacular ».
- The reader was changed afterwards (memory sampled at each phase, a refusal to start
  under 10 GB free). That version compiles and imports; it has not run to the end.

## Files

This folder is ignored by git (`.tmp`): the files were added with `git add -f`.

| File | Role |
|---|---|
| `serve_visit.py` | `preflight` (measures the route, starts nothing) · `serve` (relay, API, page) · `stop` |
| `swift_proxy.py` | the loopback relay: passes the local model's calls to the hub, answers 400 to any other model |
| `guard/sitecustomize.py` | first on `PYTHONPATH`: refuses every httpx request to a host that is not loopback |
| `visit_three_pages_409.py` | the visit: fills the three pages, follows the runs, captures, measures |

## Recipe

From the checkout root, in the seat's environment:

```
python .tmp/p409/serve_visit.py preflight          # exit 0 required; starts nothing
python .tmp/p409/serve_visit.py serve              # background: it blocks, and owns the veto listener
python .tmp/p409/visit_three_pages_409.py          # background: it waits for the servers itself
python .tmp/p409/serve_visit.py stop
```

Read `visit_report_<attempt>.json` here, and the captures under `captures/<attempt>/`.

- **The servers load the checkout's `.env`**, as the application does at import. The
  launcher copies no value of it: the paid routes are empty in the process, the route
  used is the relay, and the relay reads the hub's credential by name.
- **`logs/api.log` is not to be printed.** It carries every prompt in full (#4392) and
  the loader's masked key fingerprints: count the lines you need, then delete the file
  by name. What a child writes on stderr stays in `logs/child_stderr.log`, unread.
- **No other heavy task while the visit runs**: the time of each page is a result.

## To adapt on another seat

| What | Where | Default |
|---|---|---|
| the checkout | `P409_ROOT` | the one holding this folder |
| the hub of the local model | `P409_HUB` | `http://127.0.0.1:3000` |
| relay, API, page and veto ports | constants at the top of the two scripts | 3912, 8095, 5103, 3919 |
| the wall-clock factor of the model | `P409_WALL_CLOCK_SCALE` | 100 |
| the attempt's name (its captures) | `P409_ATTEMPT` | `attempt1` |
| the text analysed | `TEXT`, in the reader | `examples/scenarios/media.txt` (262 words) |

The seat needs the page's React build
(`services/web_api/interface-web-argumentative/build/`), Playwright with Edge
(`channel="msedge"`, headless, an isolated profile), 10 GB free at least (the reader
refuses below), and the local model free.
