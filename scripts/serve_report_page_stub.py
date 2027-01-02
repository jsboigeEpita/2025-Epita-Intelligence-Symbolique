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

**That answer is not written here** (#4350). The first version of this stub
wrote its sections by hand, and they drifted from the reader: it carried
section and field names the route had never answered, and the page was seen
against an answer no run could produce. The stub now writes its state with
the engine's own writers (``state_writers``) on the invented text and reads
it with the API's own reader (``api.spectacular_service``), through the
store the route uses (``api.proposal_service``). The double cannot drift from
the reader: it calls it.

The writers' import is heavy (about 15 s on this seat), so the **first launch
waits** for it; after that the stub answers instantly.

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

The tab bar (#4362) and the titles of the « Spectacular » tab (#4363) were
seen on this stub too. Give the window a width and look at the bar:
`docs/media/screenshots/4362_tab_bar_375.png` (a phone: one line that
scrolls, the next name in sight at the edge of the bar) and
`docs/media/screenshots/4362_tab_bar_1280.png`, `_1366.png` and `_1440.png`
(two rows, nine whole names) were taken that way. The section
`docs/media/screenshots/4363_section_attaques_entre_arguments.png` is the
« Spectacular » tab after « Charger l'exemple ». The tab bar of the report
page's screenshot is the one before #4362: it shows the names cut.

The beliefs are written too (#4349, queue row 411): the two phases of beliefs
(``jtms``, ``atms``) went through, and their sections are read from what they
wrote — the argument our fallacy search set aside, with its cause, and what
rests on what; the sets of arguments accepted together, reported in one
sentence. `docs/media/screenshots/4349_section_arguments_mis_de_cote.png` is
that section, taken on this stub. The « Framework » tab's title (#4365) was
seen on this stub as well:
`docs/media/screenshots/4365_framework_tab.png`.
"""

from __future__ import annotations

import json
import sys
from datetime import datetime
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List

#: The repository's root: the stub reads the engine's own modules, so they
#: have to be importable from here (#4350).
PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

BUILD = Path(sys.argv[1]).resolve()
PORT = int(sys.argv[2]) if len(sys.argv) > 2 else 18360

#: The text the stub's run is given. It names nobody.
INVENTED_TEXT = (
    "Les bibliothèques de quartier devraient rester ouvertes le soir. "
    "Elles sont le seul lieu calme où les étudiants révisent. "
    "Pourtant, certaines personnes préfèrent travailler chez elles."
)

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


# ──── The « Spectacular » run (#4347, #4350) ────
#
# The run's own times: it starts, then it ends. The stub writes them down
# rather than reading the clock, so the page sees the same times at every
# launch.
_STARTED_AT = datetime(2026, 12, 29, 18, 0, 0)
_COMPLETED_AT = datetime(2026, 12, 29, 18, 1, 0)

#: The phases the invented run went through. Between them they say all four
#: states a section may hold: **written** (the phase ran and wrote), **empty**
#: (it ran and found nothing), **failed** (it failed, with the typed sense of
#: the failure — never the message, which may quote the text) and
#: **phase_not_run** (the workflow skipped it).
PHASES: List[Dict[str, Any]] = [
    {
        "phase_name": "extract",
        "status": "completed",
        "capability": "fact_extraction",
        "error_kind": "",
    },
    {
        "phase_name": "quality",
        "status": "failed",
        "capability": "argument_quality",
        "error_kind": "timeout",
    },
    # #4420 — the semantic lens, among the phases the tab reads.
    {
        "phase_name": "indexing",
        "status": "completed",
        "capability": "semantic_indexing",
        "error_kind": "",
    },
    {
        "phase_name": "hierarchical_fallacy",
        "status": "completed",
        "capability": "hierarchical_fallacy_detection",
        "error_kind": "",
    },
    {
        "phase_name": "counter",
        "status": "completed",
        "capability": "counter_argument_generation",
        "error_kind": "",
    },
    {
        "phase_name": "dung_extensions",
        "status": "completed",
        "capability": "dung_extensions",
        "error_kind": "",
    },
    {
        "phase_name": "jtms",
        "status": "completed",
        "capability": "belief_maintenance",
        "error_kind": "",
    },
    {
        "phase_name": "atms",
        "status": "completed",
        "capability": "atms_reasoning",
        "error_kind": "",
    },
    {
        "phase_name": "debate",
        "status": "skipped",
        "capability": "adversarial_debate",
        "error_kind": "",
    },
    {
        "phase_name": "governance",
        "status": "completed",
        "capability": "governance_simulation",
        "error_kind": "",
    },
    {
        "phase_name": "act1_framing",
        "status": "completed",
        "capability": "act1_framing",
        "error_kind": "",
    },
    {
        "phase_name": "act2_narrative",
        "status": "completed",
        "capability": "act2_narrative",
        "error_kind": "",
    },
    {
        "phase_name": "act3_conclusion",
        "status": "completed",
        "capability": "act3_conclusion",
        "error_kind": "",
    },
]

#: What the phases answered, on the invented text. Every block is the shape
#: the engine's phase returns, handed to the writer the pipeline hands it to.
_ARG_OPEN = "Les bibliothèques de quartier devraient rester ouvertes le soir."
_QUOTE_OPEN = "Les bibliothèques de quartier devraient rester ouvertes le soir"
_ARG_CALM = "Elles sont le seul lieu calme où les étudiants révisent."
_QUOTE_CALM = "Elles sont le seul lieu calme où les étudiants révisent"
_ARG_HOME = "Certaines personnes préfèrent travailler chez elles."
_QUOTE_HOME = "certaines personnes préfèrent travailler chez elles"

_CLAIM = "Les bibliothèques de quartier sont le seul lieu calme où l'on révise."
_CLAIM_QUOTE = "Elles sont le seul lieu calme où les étudiants révisent"

#: The taxonomy's own labels: « Simplification abusive » is the family's
#: ``Insuffisance`` (the taxonomy's own row, ``argumentum_fallacies_taxonomy``).
_FALLACY_TYPE = "Simplification abusive"
_FALLACY_FAMILY = "Insuffisance"
_FALLACY_PK = "135"
_FALLACY_TRACE = ["racine", "insuffisance", "simplification"]
_FALLACY_WHY = (
    "Le texte ne pèse aucun des autres lieux de révision : il en fait le "
    "seul, sans les compter."
)
_FALLACY_CONFIDENCE = 0.6

_COUNTER = (
    "Le calme du soir n'est garanti nulle part : dès que les horaires "
    "s'allongent, les salles se remplissent."
)
_COUNTER_STRATEGY = "evidence-based rebuttal"
_COUNTER_FORCE = 0.445

_ACT_I = (
    "### Ce que le texte demande\n\n"
    "Le texte demande d'élargir les horaires du soir et s'adresse à un "
    "lecteur qui connaît les équipements publics de son quartier."
)
_ACT_II = (
    "### Ce que le récit fait\n\n"
    "La thèse pratique s'appuie sur une constatation tirée du lieu "
    "lui-même, puis une objection est concédée sans être réfutée."
)
_ACT_III = (
    "### Ce qu'il reste à trancher\n\n"
    "La thèse tient sur une prémisse non établie : une demande claire, "
    "une objection ouverte."
)


def _invented_state() -> Any:
    """The state the stub's run wrote, written by the engine's own writers.

    The stub makes no shape of its own: the pipeline hands each phase's
    answer to the ``state_writers`` function that writes it into the real
    ``UnifiedAnalysisState``, and that is what this calls — the same
    functions, on the same state, with the same payloads (#4350).
    """
    from argumentation_analysis.core.shared_state import UnifiedAnalysisState
    from argumentation_analysis.orchestration import state_writers

    state = UnifiedAnalysisState(INVENTED_TEXT)

    state_writers._write_fact_extraction_to_state(
        {
            "claims": [{"text": _CLAIM, "source_quote": _CLAIM_QUOTE}],
            "arguments": [
                {"text": _ARG_OPEN, "source_quote": _QUOTE_OPEN},
                {"text": _ARG_CALM, "source_quote": _QUOTE_CALM},
                {"text": _ARG_HOME, "source_quote": _QUOTE_HOME},
            ],
        },
        state,
        {},
    )
    opening, calm, home = list(state.identified_arguments)

    state_writers._write_hierarchical_fallacy_to_state(
        {
            "fallacies": [
                {
                    "type": _FALLACY_TYPE,
                    "family": _FALLACY_FAMILY,
                    "explanation": _FALLACY_WHY,
                    "taxonomy_pk": _FALLACY_PK,
                    "navigation_trace": _FALLACY_TRACE,
                    "confidence": _FALLACY_CONFIDENCE,
                    "problematic_quote": "seul lieu calme",
                    "target_argument_id": calm,
                }
            ]
        },
        state,
        {},
    )

    state_writers._write_counter_argument_to_state(
        {
            "llm_counter_arguments": [
                {
                    "counter_argument": _COUNTER,
                    "target_unit_id": calm,
                    "target_text": _ARG_CALM,
                    "strategy_used": _COUNTER_STRATEGY,
                    "evaluation": {"overall_score": _COUNTER_FORCE},
                    "validation": {
                        "is_valid_attack": True,
                        "logical_consistency": True,
                        "counter_succeeds": False,
                        "original_survives": True,
                    },
                    "attacked_component": "premise",
                }
            ]
        },
        state,
        {},
    )

    state_writers._write_dung_extensions_to_state(
        {
            "semantics": "preferred",
            "arguments": [opening, calm, home],
            "attacks": [[home, opening]],
            "extensions": {"preferred": [[calm, home]]},
            "argument_labels": {
                opening: _ARG_OPEN,
                calm: _ARG_CALM,
                home: _ARG_HOME,
            },
        },
        state,
        {},
    )

    state_writers._write_act1_framing_to_state({"act1_framing": _ACT_I}, state, {})
    state_writers._write_act2_narrative_to_state({"act2_narrative": _ACT_II}, state, {})
    state_writers._write_act3_conclusion_to_state(
        {"act3_conclusion": _ACT_III}, state, {}
    )
    # The two phases of beliefs (#4349, queue row 411), as their steps write
    # them on this text. Our fallacy search set the second argument aside —
    # the cause is its own — and what falls with it is the network's own
    # contradiction marker, no argument. The first argument rests on it: the
    # support is the report's own reading (« Raison de la thèse : elle
    # soutient le premier mouvement »), and the third still stands.
    fallacy = f"FALLACY:{_FALLACY_TYPE}"
    opening_name = f"{opening}:{_ARG_OPEN}"
    calm_name = f"{calm}:{_ARG_CALM}"
    home_name = f"{home}:{_ARG_HOME}"

    state_writers._write_jtms_to_state(
        {
            "beliefs": {
                opening_name: {"valid": True, "justifications": []},
                calm_name: {"valid": False, "justifications": []},
                home_name: {"valid": True, "justifications": []},
                fallacy: {"valid": True, "justifications": []},
                "_CONTRADICTION_": {"valid": False, "justifications": []},
            },
            "retraction_chain": [
                {
                    "trigger": fallacy,
                    "retracted": [calm_name],
                    "cascaded": ["_CONTRADICTION_"],
                    "cascade_edges": [
                        {
                            "through_in": [fallacy, calm_name],
                            "conclusion": "_CONTRADICTION_",
                        }
                    ],
                    "reason": "directly set to False",
                    "causes": {
                        calm_name: (
                            f"set False by fallacy {_FALLACY_TYPE} on unit {calm}"
                        ),
                        "_CONTRADICTION_": (
                            "cascaded through justification " f"{fallacy} + {calm_name}"
                        ),
                    },
                }
            ],
            "counterfactual_withdrawals": [
                {
                    "premise": calm_name,
                    "premise_unit_id": calm,
                    "text": _ARG_CALM,
                    "falls": [
                        {
                            "name": opening_name,
                            "unit_id": opening,
                            "text": _ARG_OPEN,
                        }
                    ],
                    "rest_stands": True,
                }
            ],
            "applied_fallacy_indexes": [0],
        },
        state,
        {},
    )
    contra = f"CONTRA:{_FALLACY_TYPE}"
    every_argument = sorted([_ARG_OPEN, _ARG_CALM, _ARG_HOME])
    without_the_flagged = [_ARG_OPEN, _ARG_HOME]
    state_writers._write_atms_to_state(
        {
            "environments": {
                _ARG_OPEN: {"is_assumption": True, "environments": [[_ARG_OPEN]]},
                _ARG_CALM: {"is_assumption": True, "environments": [[_ARG_CALM]]},
                _ARG_HOME: {"is_assumption": True, "environments": [[_ARG_HOME]]},
                _CLAIM: {
                    "is_assumption": False,
                    "environments": [[_ARG_CALM, _ARG_OPEN]],
                },
            },
            "assumption_count": 3,
            "node_count": 5,
            "consistent_derivations": [
                {"belief": _CLAIM, "environment": [_ARG_CALM, _ARG_OPEN]}
            ],
            "has_contradictions": True,
            # The engine's own templates on three arguments: every argument,
            # every one but the flagged one, the first alone (the quality
            # phase failed, so the set of the best marked is not formed).
            # #4370 — the set that leaves out the argument our search
            # flagged is formed now, and it is the one that holds: a set
            # that accepts the flagged argument contradicts itself — on our
            # own label.
            "atms_contexts": [
                {
                    "hypothesis_id": "h_full_trust",
                    "label": "All arguments accepted",
                    "assumptions": every_argument,
                    "coherent": False,
                    "derivable_beliefs": [_CLAIM],
                    "contradicting_beliefs": [contra],
                    "derivation_count": 1,
                    "contradiction_count": 1,
                },
                {
                    "hypothesis_id": "h_fallacy_excluded",
                    "label": "Arguments implicated in fallacies excluded",
                    "assumptions": without_the_flagged,
                    "coherent": True,
                    "derivable_beliefs": [],
                    "contradicting_beliefs": [],
                    "derivation_count": 0,
                    "contradiction_count": 0,
                },
                {
                    "hypothesis_id": "h_skeptical",
                    "label": "Skeptical: single argument only",
                    "assumptions": [_ARG_OPEN],
                    "coherent": True,
                    "derivable_beliefs": [],
                    "contradicting_beliefs": [],
                    "derivation_count": 0,
                    "contradiction_count": 0,
                },
            ],
        },
        state,
        {},
    )
    # #4370 — what the ATMS step records on the state: the arguments it took,
    # and the one its own search flagged among them. The page reads this
    # record; it does not re-derive the rule from the state's records.
    state.record_analysis_coverage(
        "atms",
        3,
        3,
        0,
        0,
        unit_ids=[opening, calm, home],
        extra_fields={"flagged_unit_ids": [calm]},
    )
    # #4420 — the semantic lens ran: the tab says it, with what it found.
    state_writers._write_semantic_index_to_state(
        {"status": "ran", "priority_spans": [(0, 120)]},
        state,
        {},
    )
    # The quality phase failed (a timeout) and the debate was skipped: the
    # state carries neither, and the sections say so — the failed one with
    # its cause, the skipped one because it did not run.

    return state


def _spectacular_answer() -> Dict[str, Any]:
    """What the route answers for the invented run, once it is over.

    It is the route's own answer: the store the route uses
    (``api.proposal_service``) holds the run, the state the writers wrote,
    and the phases it went through; the reader the route calls
    (``api.spectacular_service``) reads them into the sections.
    """
    from api.proposal_models import CustomWorkflowRequest, ReportPayload
    from api.proposal_service import ReportRunStore

    times = {"now": _STARTED_AT}

    def clock() -> datetime:
        return times["now"]

    store = ReportRunStore(retention_seconds=3600, clock=clock)
    # The request is built the way the route builds it from a body.
    request = CustomWorkflowRequest.model_validate(
        {"text": INVENTED_TEXT, "workflow": "spectacular"}
    )
    accepted = store.create(request)
    store.start(accepted.run_id)
    store.set_spectacular_material(accepted.run_id, _invented_state(), PHASES)
    store.set_progress(accepted.run_id, len(PHASES), len(PHASES))
    times["now"] = _COMPLETED_AT
    store.complete(
        accepted.run_id,
        ReportPayload(
            status="written", text=REPORT_TEXT, argument_map_status="completed"
        ),
    )
    state = store.spectacular_run_state(accepted.run_id)
    return state.model_dump(mode="json") if state is not None else {}


#: The answer the route gives for the invented run, computed once at launch.
_SPECTACULAR_ANSWER = _spectacular_answer()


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

        The finished answer is the one the route gives: the sections the
        reader draws from the state the writers wrote (#4350).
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
        answer = dict(_SPECTACULAR_ANSWER)
        answer["run_id"] = run_id
        return answer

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
