"""Serve the built React app with a doubled report run (#4265, item 360 ; the
two-step flow since #4319).

Reproduces the screenshot `docs/media/screenshots/item360_report_web_page.png`
without any paid call: POST /api/report/runs answers at once with the
identifier of a run, GET /api/report/runs/{run_id} walks that run through its
phases and then answers a report written on an invented text, GET /api/health
says the API is up so the Analyzer tab is enabled, and everything else is
served from the React build.

    # once, after a source change
    cd services/web_api/interface-web-argumentative && npm run build
    # then, from the repository root
    python scripts/serve_report_page_stub.py \
        services/web_api/interface-web-argumentative/build 18360

Open http://127.0.0.1:18360/, paste the invented text below, tick
« Rapport lisible : les trois actes et la carte des arguments », submit.

Invented text (names nothing):

    Les bibliothèques de quartier devraient rester ouvertes le soir. Elles
    sont le seul lieu calme où les étudiants révisent. Pourtant, certaines
    personnes préfèrent travailler chez elles.

The stub counts the reads of the run: the first two answer a phase (the page
shows its progress), the third answers the report. No model is called.
"""

from __future__ import annotations

import json
import sys
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

BUILD = Path(sys.argv[1]).resolve()
PORT = int(sys.argv[2]) if len(sys.argv) > 2 else 18360

REPORT_TEXT = """## Acte I — Mise en situation

Le document soutient que les bibliothèques de quartier devraient rester ouvertes le soir. Il s'adresse à un lecteur qui connaît les horaires des équipements publics et lui demande de peser deux besoins : un lieu calme pour réviser et la liberté de travailler chez soi.

## Acte II — Récit dialectique

Le mouvement principal est une thèse pratique appuyée sur une constatation tirée du lieu lui-même : les bibliothèques sont le seul lieu calme où les étudiants révisent. Le document concède ensuite une objection de ses adversaires — certains préfèrent travailler chez eux — sans la réfuter ni l'exploiter.

## Acte III — Conclusion actionnable

La thèse tient sur une prémisse non établie : rien dans le document n'établit que les bibliothèques soient le seul lieu calme. Le lecteur retient une demande claire et une objection ouverte : élargir les horaires le soir, puis discuter de la préférence pour le travail à domicile.

## Le document, mouvement par mouvement

### Mouvement 1 — « Les bibliothèques de quartier devraient rester ouvertes le soir »

- Fait : le document propose d'étendre les horaires d'ouverture des bibliothèques de quartier le soir.
- Thèse : oui — c'est la demande centrale du document.

### Mouvement 2 — « Elles sont le seul lieu calme où les étudiants révisent »

- Fait : le document présente les bibliothèques comme le seul lieu calme de révision pour les étudiants.
- Raison de la thèse : elle soutient le premier mouvement.

### Mouvement 3 — « Pourtant, certaines personnes préfèrent travailler chez elles »

- Fait : le document note que certaines personnes préfèrent étudier à leur domicile.
- Thèse : non — ce mouvement concède une objection.
"""


# How many times each stubbed run has been read — the run walks through its
# phases before it answers its report.
_READS: dict[str, int] = {}


class Handler(SimpleHTTPRequestHandler):
    """Static files from the build, plus the routes the page calls."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(BUILD), **kwargs)

    def _json(self, body: dict, status: int = 200) -> None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:  # noqa: N802 — http.server's name
        path = self.path.split("?")[0]
        if path == "/api/health":
            self._json({"status": "ok"})
            return
        if path.startswith("/api/report/runs/"):
            self._json(self._state(path.rsplit("/", 1)[-1]))
            return
        super().do_GET()

    def do_POST(self) -> None:  # noqa: N802 — http.server's name
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length)
        try:
            request = json.loads(raw.decode("utf-8"))
        except Exception:
            request = {}
        path = self.path.split("?")[0]
        if path == "/api/report/runs":
            # The run answers at once with its identifier (#4319).
            run_id = f"stub-run-{len(_READS) + 1}"
            self._json(
                {
                    "run_id": run_id,
                    "status": "queued",
                    "websocket": f"/ws/analysis/{run_id}",
                    "retention_seconds": 3600,
                },
                status=202,
            )
            return
        if path == "/api/analyze":
            self._json(
                {
                    "analysis_id": "stub-1",
                    "status": "ok",
                    "results": {
                        "argument_structure": {"premises": [], "conclusion": None},
                        "metadata": {"duration": 0.0},
                    },
                }
            )
            return
        self._json({"detail": "not found"}, status=404)

    def _state(self, run_id: str) -> dict[str, Any]:
        """The run walks through its phases, then answers its report.

        The first two reads answer a phase — the page shows its progress — and
        the third answers the report, written on the invented text.
        """
        reads = _READS[run_id] = _READS.get(run_id, 0) + 1
        if reads < 3:
            return {
                "run_id": run_id,
                "status": "running",
                "phases_done": reads,
                "phases_total": 3,
                "report": None,
                "error": None,
                "started_at": "2026-12-29T18:00:00",
                "completed_at": None,
                "expires_at": None,
                "retention_seconds": 3600,
            }
        return {
            "run_id": run_id,
            "status": "completed",
            "phases_done": 3,
            "phases_total": 3,
            "report": {
                "status": "written",
                "text": REPORT_TEXT,
                "cause": None,
                "argument_map_status": "completed",
                "argument_map_cause": None,
            },
            "error": None,
            "started_at": "2026-12-29T18:00:00",
            "completed_at": "2026-12-29T18:01:00",
            "expires_at": "2026-12-29T19:01:00",
            "retention_seconds": 3600,
        }


if __name__ == "__main__":
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    print(f"serving {BUILD} on http://127.0.0.1:{PORT}", flush=True)
    server.serve_forever()
