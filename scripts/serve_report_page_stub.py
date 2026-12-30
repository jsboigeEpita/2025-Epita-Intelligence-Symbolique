"""Serve the built React app with a doubled report run (#4265, item 360 ; the
two-step flow since #4319) and a doubled debate run (#4339).

Reproduces the screenshot `docs/media/screenshots/item360_report_web_page.png`
without any paid call: POST /api/report/runs answers at once with the
identifier of a run, GET /api/report/runs/{run_id} walks that run through its
phases and then answers a report written on an invented text, GET /api/health
says the API is up so the Analyzer tab is enabled, and everything else is
served from the React build.

The debate is a run too (#4339): POST /api/debate/runs answers at once with
the identifier of a run, GET /api/debate/runs/{run_id} walks that run through
its phases and then answers the exchanges it wrote — with no speaker and no
score per argument, because the run writes none.

The « Spectacular » tab reads the report run at its own address (#4347):
GET /api/spectacular/runs/{run_id} answers the state of the same run — the
same identifier, the same phases — and the sections it wrote, or the cause
that makes a section absent. A run of the other kind, or one the stub does
not know, answers 404.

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

# The same, for the debate runs (#4339). One store for both kinds of run:
# the identifiers are distinct, the rules are the same.
_DEBATE_READS: dict[str, int] = {}
_DEBATE_RUNS = 0

# The exchanges the debate run writes — the stored layer's own words: a point
# and its reply. The run writes no speaker and no score per argument, and the
# stub invents none.
DEBATE_EXCHANGES = [
    {
        "point": (
            "L'ouverture du soir offre aux étudiants le seul lieu calme où "
            "réviser sans que la ville s'agite autour d'eux."
        ),
        "rebuttal": (
            "Ce calme n'est pas garanti le soir : les salles se remplissent, "
            "et rien dans l'horaire ne dit que le bruit restera absent."
        ),
    },
    {
        "point": (
            "Un horaire élargi ne coûte pas plus cher qu'une fermeture : "
            "c'est la même équipe, à une heure différente."
        ),
        "rebuttal": (
            "La même équipe, non : la soirée n'est pas un quart de plus, "
            "c'est un poste entier à embauller, avec son coût."
        ),
    },
]


# The sections the « Spectacular » tab draws for the report run (#4347),
# written on the invented text. They say all four states a section may hold:
# written (extraction, sophisms), empty (formal logic turned and found
# nothing), failed (quality, with its cause) and phase_not_run (JTMS and the
# others the run's workflow does not call). The names of an item are the ones
# a reader reads, never a key of the machinery.
SPECTACULAR_SECTIONS = [
    {
        "key": "extraction",
        "title": "Extraction",
        "status": "written",
        "cause": None,
        "fields": [
            {
                "key": "arguments",
                "label": "Arguments repérés",
                "kind": "items",
                "value": [
                    "Les bibliothèques de quartier devraient rester ouvertes le soir.",
                    "Elles sont le seul lieu calme où les étudiants révisent.",
                    "Certaines personnes préfèrent travailler chez elles.",
                ],
            },
        ],
    },
    {
        "key": "sophismes",
        "title": "Sophismes",
        "status": "written",
        "cause": None,
        "fields": [
            {
                "key": "fallacies",
                "label": "Sophismes repérés",
                "kind": "items",
                "value": [
                    {
                        "Type": "Généralisation hâtive",
                        "Justification": (
                            "Rien dans le texte n'établit que les bibliothèques "
                            "soient le seul lieu calme de révision."
                        ),
                        "Gravité": 0.6,
                    },
                ],
            },
        ],
    },
    {
        "key": "logique_formelle",
        "title": "Logique formelle",
        "status": "empty",
        "cause": None,
        "fields": [],
    },
    {
        "key": "qualite",
        "title": "Qualité",
        "status": "failed",
        "cause": "la phase « Qualité » n'a pas abouti (délai dépassé)",
        "fields": [],
    },
    {
        "key": "jtms",
        "title": "JTMS",
        "status": "phase_not_run",
        "cause": None,
        "fields": [],
    },
]


class Handler(SimpleHTTPRequestHandler):
    """Static files from the build, plus the routes the page calls."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, directory=str(BUILD), **kwargs)

    def _json(self, body: dict[str, Any], status: int = 200) -> None:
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
        if path.startswith("/api/debate/runs/"):
            self._json(self._debate_state(path.rsplit("/", 1)[-1]))
            return
        if path.startswith("/api/spectacular/runs/"):
            run_id = path.rsplit("/", 1)[-1]
            state = self._spectacular_state(run_id)
            if state is None:
                self._json({"detail": "run not found"}, status=404)
            else:
                self._json(state)
            return
        super().do_GET()

    def do_POST(self) -> None:  # noqa: N802 — http.server's name
        global _DEBATE_RUNS
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length)
        try:
            request = json.loads(raw.decode("utf-8"))
        except Exception:
            request = {}
        path = self.path.split("?")[0]
        if path == "/api/debate/runs":
            # The debate run answers at once with its identifier (#4339): the
            # text stays in this request, the page keeps the identifier.
            _DEBATE_RUNS += 1
            run_id = f"stub-debate-{_DEBATE_RUNS}"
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

    def _spectacular_state(self, run_id: str) -> dict[str, Any] | None:
        """The « Spectacular » tab reads the same report run (#4347).

        One run, one counter: reading the run here advances it, as reading it
        on the report route does. ``None`` for anything that is not a report
        run this stub started — the route answers 404 there.
        """
        if run_id not in _READS and not run_id.startswith("stub-run-"):
            return None
        reads = _READS[run_id] = _READS.get(run_id, 0) + 1
        if reads < 3:
            return {
                "run_id": run_id,
                "status": "running",
                "phases_done": reads,
                "phases_total": 3,
                "sections": [],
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
            "sections": SPECTACULAR_SECTIONS,
            "error": None,
            "started_at": "2026-12-29T18:00:00",
            "completed_at": "2026-12-29T18:01:00",
            "expires_at": "2026-12-29T19:01:00",
            "retention_seconds": 3600,
        }

    def _debate_state(self, run_id: str) -> dict[str, Any]:
        """The debate run walks through its phases, then answers its exchanges.

        The first two reads answer a phase — the page shows its progress — and
        the third answers the debate. Its payload carries what a real run
        writes: the exchanges under the stored layer's names, the winner, the
        quality and its source. It carries no speaker and no score per
        argument — a real run writes none, and the page says so.
        """
        reads = _DEBATE_READS[run_id] = _DEBATE_READS.get(run_id, 0) + 1
        if reads < 3:
            return {
                "run_id": run_id,
                "status": "running",
                "phases_done": reads,
                "phases_total": 3,
                "debate": None,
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
            "debate": {
                "status": "written",
                "cause": None,
                "transcripts": 1,
                "exchanges": DEBATE_EXCHANGES,
                "winner": "Agent B",
                "quality": 3,
                "quality_source": "unscored",
                "speakers": None,
                "scores": None,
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
