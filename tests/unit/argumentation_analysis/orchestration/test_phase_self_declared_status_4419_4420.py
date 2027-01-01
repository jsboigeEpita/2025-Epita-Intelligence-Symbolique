"""#4419/#4420 — le statut que rend la phase, avec sa cause.

Un callable qui n'a pas fait son travail le dit dans sa sortie
(``{"status": "skipped: <cause>", "reason": ...}`` — le vocabulaire de la
lentille sémantique, du modèle local et du lecteur de corpus). La phase
prend ce statut : elle est SKIPPED, sa cause est portée par le résultat, le
record du workflow et la page. Avant, la phase était enregistrée COMPLETED
sur une sortie qui disait qu'elle n'avait pas tourné — la visite de la
ligne 409 a lu « completed » sur un débat qui n'en a pas tenu et sur une
lentille qui a refusé chaque embedding.

Le débat sans argument en amont déclare ce statut ; la lentille sémantique
qui refuse tous les embeddings aussi ; et le tournoi de débat extrait les
arguments avant de les débattre (la phase ``extract``).
"""

import json
from unittest.mock import MagicMock, patch

from argumentation_analysis.core.capability_registry import (
    CapabilityRegistry,
    ComponentType,
)
from argumentation_analysis.core.shared_state import UnifiedAnalysisState
from argumentation_analysis.orchestration import invoke_callables as ic
from argumentation_analysis.orchestration.state_writers import (
    CAPABILITY_STATE_WRITERS,
)
from argumentation_analysis.orchestration.workflow_dsl import (
    PhaseStatus,
    WorkflowBuilder,
    WorkflowExecutor,
)
from argumentation_analysis.services import semantic_retrieval as sr
from argumentation_analysis.workflows.debate_tournament import (
    build_debate_tournament_workflow,
)


def _registry(capability, invoke, name="stub"):
    registry = CapabilityRegistry()
    registry.register(
        name, ComponentType.AGENT, capabilities=[capability], invoke=invoke
    )
    return registry


def _lens_workflow():
    return (
        WorkflowBuilder("witness")
        .add_phase("lens", capability="semantic_indexing")
        .build()
    )


async def _refused(text, ctx):
    return {"status": "skipped: embedding_failed", "reason": "HTTPError: refused"}


# --- the executor takes the status the callable declared ---


async def test_a_callable_that_did_nothing_makes_its_phase_skipped():
    results = await WorkflowExecutor(_registry("semantic_indexing", _refused)).execute(
        _lens_workflow(), "un texte"
    )
    assert results["lens"].status == PhaseStatus.SKIPPED
    # #4419 — the cause is the CODE the callable declared, never its own
    # sentence: the sentence is the provider's and can carry an address.
    assert results["lens"].error == "embedding_failed"
    assert "refused" not in results["lens"].error


async def test_a_status_ran_stays_completed():
    async def ran(text, ctx):
        return {"status": "ran", "priority_spans": [1, 2]}

    results = await WorkflowExecutor(_registry("semantic_indexing", ran)).execute(
        _lens_workflow(), "un texte"
    )
    assert results["lens"].status == PhaseStatus.COMPLETED
    assert results["lens"].error is None


async def test_an_output_without_a_status_stays_completed():
    async def scored(text, ctx):
        return {"score": 7}

    results = await WorkflowExecutor(_registry("argument_quality", scored)).execute(
        WorkflowBuilder("witness")
        .add_phase("q", capability="argument_quality")
        .build(),
        "un texte",
    )
    assert results["q"].status == PhaseStatus.COMPLETED


async def test_the_record_counts_the_skipped_phase_and_keeps_its_cause():
    state = UnifiedAnalysisState(initial_text="un texte")
    await WorkflowExecutor(_registry("semantic_indexing", _refused)).execute(
        _lens_workflow(), "un texte", state=state
    )
    record = state.workflow_results["witness"]
    assert record["completed"] == 0
    assert record["skipped"] == 1
    assert record["phases"]["lens"] == "skipped"
    assert record["phase_errors"]["lens"] == "embedding_failed"


async def test_a_declared_skip_still_hands_its_output_to_the_next_phase():
    """La sortie d'une phase skippée reste lue : le lecteur de corpus peut
    avoir trouvé quelque chose avant que la lentille ne refuse."""

    async def echo(text, ctx):
        return {"seen": (ctx.get("phase_lens_output") or {}).get("status")}

    registry = _registry("semantic_indexing", _refused)
    registry.register(
        "echo", ComponentType.AGENT, capabilities=["argument_quality"], invoke=echo
    )
    wf = (
        WorkflowBuilder("witness")
        .add_phase("lens", capability="semantic_indexing")
        .add_phase("echo", capability="argument_quality", depends_on=["lens"])
        .build()
    )
    results = await WorkflowExecutor(registry).execute(wf, "un texte")
    assert results["echo"].output == {"seen": "skipped: embedding_failed"}


# --- the debate callable declares its skipped status ---


def _debate_plugin() -> MagicMock:
    plugin = MagicMock()
    plugin.analyze_argument_quality.return_value = json.dumps(
        {"persuasiveness": 0.7, "logical_coherence": 0.6}
    )
    return plugin


async def test_the_debate_without_arguments_declares_its_skipped_status():
    with patch(
        "argumentation_analysis.agents.core.debate.debate_agent.DebatePlugin",
        return_value=_debate_plugin(),
    ):
        result = await ic._invoke_debate_analysis(
            "Sujet", {"phase_extract_output": {"arguments": []}}
        )
    assert result["status"] == "skipped: no_arguments_upstream"
    assert result["reason"] == "no_arguments_upstream"
    assert result["debate_degraded"] is True


async def test_the_debate_phase_without_arguments_is_skipped_with_its_cause():
    async def debate(text, ctx):
        with patch(
            "argumentation_analysis.agents.core.debate.debate_agent.DebatePlugin",
            return_value=_debate_plugin(),
        ):
            return await ic._invoke_debate_analysis(
                text, {"phase_extract_output": {"arguments": []}}
            )

    results = await WorkflowExecutor(_registry("adversarial_debate", debate)).execute(
        WorkflowBuilder("witness")
        .add_phase("debate_rounds", capability="adversarial_debate")
        .build(),
        "Sujet",
    )
    assert results["debate_rounds"].status == PhaseStatus.SKIPPED
    assert results["debate_rounds"].error == "no_arguments_upstream"


async def test_the_debate_phase_with_extracted_arguments_is_not_skipped():
    """Avec des arguments extraits, le callable ne déclare pas de saut : le
    client LLM absent (patché) n'y change rien — la phase reste COMPLETED."""

    async def debate(text, ctx):
        with patch(
            "argumentation_analysis.agents.core.debate.debate_agent.DebatePlugin",
            return_value=_debate_plugin(),
        ), patch.object(ic, "_get_openai_client", return_value=(None, "")):
            return await ic._invoke_debate_analysis(
                text,
                {"phase_extract_output": {"arguments": [{"text": "un argument"}]}},
            )

    results = await WorkflowExecutor(_registry("adversarial_debate", debate)).execute(
        WorkflowBuilder("witness")
        .add_phase("debate_rounds", capability="adversarial_debate")
        .build(),
        "Sujet",
    )
    assert results["debate_rounds"].status == PhaseStatus.COMPLETED
    assert "status" not in (results["debate_rounds"].output or {})


async def test_the_debate_records_an_exchange_when_the_model_is_stubbed():
    """#4419 — le débat tient quand le modèle est bouchonné : les unités
    extraites y parviennent, et le phase écrit au moins un échange."""
    payload = json.dumps(
        {
            "strongest_argument": "Le budget déplacera la décision.",
            "weakest_argument": "Rien du texte ne l'établit.",
            "winner": "Agent A",
            "debate_quality": 4,
            "key_exchanges": [
                {
                    "agent_a_point": "Le budget déplacera la décision.",
                    "agent_b_rebuttal": "Le texte ne le dit pas.",
                    "judge_note": "point non établi",
                }
            ],
            "new_insights": [],
            "reasoning": "un point et sa réplique",
        }
    )

    class _Message:
        content = payload

    class _Choice:
        message = _Message()

    class _Response:
        choices = [_Choice()]

    async def _fake_chat(client, **kwargs):
        return _Response()

    arguments = [{"text": "Le budget déplacera la décision."}, {"text": "Le reste."}]

    async def debate(text, ctx):
        with patch(
            "argumentation_analysis.agents.core.debate.debate_agent.DebatePlugin",
            return_value=_debate_plugin(),
        ), patch.object(
            ic, "_get_openai_client", return_value=(object(), "model-x")
        ), patch.object(
            ic, "_guarded_chat_completion", new=_fake_chat
        ):
            return await ic._invoke_debate_analysis(
                text, {"phase_extract_output": {"arguments": arguments}}
            )

    state = UnifiedAnalysisState(initial_text="Un texte a plusieurs arguments.")
    results = await WorkflowExecutor(_registry("adversarial_debate", debate)).execute(
        WorkflowBuilder("witness")
        .add_phase("debate_rounds", capability="adversarial_debate")
        .build(),
        "Un texte a plusieurs arguments.",
        state=state,
        state_writers=CAPABILITY_STATE_WRITERS,
    )
    assert results["debate_rounds"].status == PhaseStatus.COMPLETED
    transcripts = state.debate_transcripts
    assert transcripts, "the debate wrote no transcript"
    assert transcripts[0]["exchanges"], "the debate wrote no exchange"


async def test_the_tournament_extracts_the_arguments_before_the_debate():
    """#4419 — la phase ``extract`` nourrit ``phase_extract_output`` que le
    callable du débat lit : le tournoi ne débattra plus du vide."""
    seen = {}

    async def extract(text, ctx):
        return {"arguments": [{"text": "un argument"}, {"text": "un autre"}]}

    async def debate(text, ctx):
        seen["extract_output"] = ctx.get("phase_extract_output")
        return {"status": "ran", "debate_score": 0.5}

    async def other(text, ctx):
        return {"score": 0.5}

    registry = CapabilityRegistry()
    for cap, fn in (
        ("fact_extraction", extract),
        ("argument_quality", other),
        ("counter_argument_generation", other),
        ("adversarial_debate", debate),
        ("governance_simulation", other),
    ):
        registry.register(
            f"stub_{cap}", ComponentType.AGENT, capabilities=[cap], invoke=fn
        )
    results = await WorkflowExecutor(registry).execute(
        build_debate_tournament_workflow(max_rounds=1),
        "Un texte a plusieurs arguments.",
    )
    assert results["extract"].status == PhaseStatus.COMPLETED
    assert seen["extract_output"] == {
        "arguments": [{"text": "un argument"}, {"text": "un autre"}]
    }


# --- the semantic lens that refuses every embedding ---

_DOCUMENT = " ".join(["La séance reprend et la parole circule entre les groupes."] * 20)
_THESIS = "Le budget déplace la décision fiscale vers l'exécutif."


def _refusing_embeddings(route, texts):
    raise RuntimeError(f"batch 0-{len(texts)} of {len(texts)} inputs refused")


async def test_the_semantic_lens_refusing_every_embedding_is_skipped(monkeypatch):
    monkeypatch.setenv(sr.EMBEDDING_KEY_ENV, "k")
    monkeypatch.setenv(sr.EMBEDDING_URL_ENV, "http://test/v1")
    monkeypatch.setattr(sr, "_post_embeddings", _refusing_embeddings)
    state = UnifiedAnalysisState(initial_text=_DOCUMENT)
    state.defining_moves = {
        "moves": [
            {
                "kind": "thesis",
                "reading": _THESIS,
                "quote": _DOCUMENT[:40],
                "offset": None,
            }
        ]
    }
    results = await WorkflowExecutor(
        _registry("semantic_indexing", ic._invoke_semantic_index)
    ).execute(_lens_workflow(), _DOCUMENT, state=state)
    lens = results["lens"]
    assert lens.output["status"] == "skipped: embedding_failed"
    assert lens.status == PhaseStatus.SKIPPED
    # #4419 — the provider's sentence stays in the output; the cause the
    # record keeps is the code.
    assert lens.error == "embedding_failed"
    assert "refused" not in (lens.error or "")
    assert state.workflow_results["witness"]["phase_errors"]["lens"] == lens.error
