"""#3748 — #3461's negation rule has ONE text, read by the historian and by Act I.

Panel cycle c22a (#3374, six judge passes) kept a severe M2 on a panel
document under 1 000 characters: the analysis said the extract names neither a
place nor a subject, while the document names both. The offline trace (zero
LLM calls) found the FIRST writer of the absence: the historian, in
``historical_context.situation`` — Act I repeated the sentence.

Why the producer could write it: the rule that forbids the negation (« ne
write that the text does not say X », #3461) lived INLINE in Act I's prompt.
The historian's prompt never carried it — the writer was told, the producer
was not.

What this file pins:

* the repair is a MOVE, not a new check: the rule's text is one constant
  (``ABSENCE_CLAIM_RULE``, in the personas' package), the historian's prompt
  and Act I's read it, and the text is defined in ONE module of the package;
* Act I's prompt does not move: the bullet it renders has the digest it had
  on ``main`` ``9f1ecd05a``, where it was seven inline fragments — a control
  green BEFORE and AFTER the move;
* the historian is ASKED with the rule: in the built prompt, and in the prompt
  the production call hands its seat — on every recorded document where the
  recorded cycle is on the seat (the cycle is gitignored: the test skips
  elsewhere).

Born-red discipline: the symbol born in this PR is imported INSIDE its test,
so the file still collects on ``main`` — the feature tests redden on the
missing constant while the controls stay green there, and the born-red
measurement keeps its control arm.

Synthetic opaque documents only. No LLM, no network.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

import argumentation_analysis
from argumentation_analysis.agents.core.context.historian import (
    HISTORIAN_PROMPT,
    build_historical_context,
    build_historian_prompt,
)
from argumentation_analysis.reporting.restitution.act1_framing_plugin import (
    Act1Evidence,
    build_act1_prompt,
)

#: The repository root — the recorded cycle lives under it. Six directories
#: up: context, core, agents, argumentation_analysis, unit, tests.
REPO = Path(__file__).resolve().parents[6]

#: The digest of the bullet Act I renders, measured on ``main`` ``9f1ecd05a``
#: on the ten recorded c22 states (one digest) and on the empty evidence: the
#: seven inline fragments this PR moves into the constant, unchanged.
RULE_SHA256 = "c24f729fafe15f9edb2db7c465074d9d46d6bdbb20f7ef49449c6f92675a07e7"
RULE_CHARS = 460

#: The bullet's own markers: where it starts in Act I's prompt, and the
#: instruction that follows it.
RULE_START = "- N'ÉCRIS JAMAIS « le texte ne dit pas X »"
RULE_END = "- TERMINE l'Acte I"

#: The one-line negation #3461's witness scans Act I's prompt for. The bullet
#: breaks that line — a reflow onto one line would put the negation back in
#: Act I's prompt, and #3461's witness would say so.
ONE_LINE_NEGATION = "le texte ne l'énonce pas"

#: A synthetic text: opaque vocabulary, no corpus content.
_EXCERPT = ("une phrase de contexte, avec des virgules; et une autre clause. " * 80)[
    :4000
]


def _state(**fields):
    base = dict(
        raw_text=_EXCERPT,
        source_metadata={"speaker": "Speaker_A", "venue": "assembly"},
        stakes_and_stakeholders={"stakes": [], "stakeholders": []},
    )
    base.update(fields)
    return SimpleNamespace(**base)


def _reply(prompt: str) -> str:
    return json.dumps({"situation": "", "blind_spot": "", "items": []})


def _act1_bullet(prompt: str) -> str:
    """The bullet Act I renders, without the line break that follows it."""
    start = prompt.index(RULE_START)
    end = prompt.index(RULE_END, start)
    return prompt[start:end].rstrip("\n")


def _strategic_evidence() -> Act1Evidence:
    """One player, model knowledge, no quote — the shape #3461 measured."""
    return Act1Evidence(
        strategic_read={
            "players": [
                {
                    "name": "P1",
                    "role": "ministère",
                    "stance": "réservoir de mobilisation de la réforme",
                    "basis": "model_knowledge",
                }
            ],
            "options": ["retrait", "maintien"],
            "reading": "Un acteur seul, porté par son appareil.",
            "game": {"status": "insufficient_profile"},
        }
    )


def _historical_evidence() -> Act1Evidence:
    """The historical block filled — the block the historian's read feeds."""
    return Act1Evidence(
        historical_context={
            "situation": "Un contexte de lecture, sans citation.",
            "blind_spot": "",
            "items": [],
            "status": "ok",
            "basis": "model_knowledge",
        }
    )


# ============================================================================
# The controls — green BEFORE the move (on ``main``) and AFTER it
# ============================================================================


class TestActIRendersTheSameBullet:
    """The transition control: Act I's prompt does not move.

    The bullet it renders is the one ``main`` rendered inline — same bytes,
    same digest, on the empty evidence and on two filled ones.
    """

    @pytest.mark.parametrize(
        "evidence",
        [
            pytest.param(Act1Evidence(), id="empty"),
            pytest.param(_strategic_evidence(), id="strategic"),
            pytest.param(_historical_evidence(), id="historical"),
        ],
    )
    def test_the_bullet_has_the_digest_main_rendered(self, evidence) -> None:
        bullet = _act1_bullet(build_act1_prompt(evidence))

        assert len(bullet) == RULE_CHARS, (
            f"the bullet renders {len(bullet)} characters, main rendered "
            f"{RULE_CHARS}"
        )
        assert (
            hashlib.sha256(bullet.encode("utf-8")).hexdigest() == RULE_SHA256
        ), "Act I's bullet moved: the prompt is no longer the one main rendered"

    def test_the_bullet_breaks_the_line_the_3461_witness_scans(self) -> None:
        """The line breaks are part of the text, not a folding habit.

        #3461's witness asserts the one-line negation is absent from Act I's
        prompt. The bullet names the forbidden wording — across a line break,
        which is why the witness holds. Reflow the bullet and both say so.
        """
        prompt = build_act1_prompt(Act1Evidence())
        bullet = _act1_bullet(prompt)

        assert ONE_LINE_NEGATION not in prompt, (
            "the one-line negation is back in Act I's prompt — #3461's witness "
            "will say so"
        )
        assert ONE_LINE_NEGATION in " ".join(bullet.split()), (
            "the bullet no longer names the wording it forbids: the rule was "
            "rewritten, not moved"
        )


# ============================================================================
# The move — born red on ``main``
# ============================================================================


class TestOneTextReadByBothPrompts:
    """The constant, and the two prompts that read it."""

    def test_the_constant_is_the_bullet_act1_renders(self) -> None:
        from argumentation_analysis.agents.core.context import ABSENCE_CLAIM_RULE

        assert (
            hashlib.sha256(ABSENCE_CLAIM_RULE.encode("utf-8")).hexdigest()
            == RULE_SHA256
        ), "the constant is not the bullet main rendered"

    def test_act1_renders_the_constant_itself(self) -> None:
        from argumentation_analysis.agents.core.context import ABSENCE_CLAIM_RULE

        prompt = build_act1_prompt(Act1Evidence())

        assert prompt.count(ABSENCE_CLAIM_RULE) == 1, (
            "Act I does not render the constant once: the rule is copied, "
            "dropped, or rendered twice"
        )

    def test_the_historian_prompt_carries_the_constant_once(self) -> None:
        from argumentation_analysis.agents.core.context import ABSENCE_CLAIM_RULE

        prompt = build_historian_prompt(_state(), _EXCERPT)

        assert prompt.count(ABSENCE_CLAIM_RULE) == 1, (
            "the historian's prompt does not carry the rule — the producer is "
            "still left out of it"
        )

    def test_the_rule_is_a_hard_rule_under_the_model_knowledge_label(self) -> None:
        """Its place in the list: the hard rules, right after the bullet that
        defines MODEL KNOWLEDGE — whose French label the rule's last sentence
        names."""
        from argumentation_analysis.agents.core.context import ABSENCE_CLAIM_RULE

        prompt = build_historian_prompt(_state(), _EXCERPT)

        assert "Hard rules:" in prompt
        assert prompt.index("Hard rules:") < prompt.index(ABSENCE_CLAIM_RULE)
        assert prompt.index(ABSENCE_CLAIM_RULE) < prompt.index("Answer in French")
        assert f"as such.\n{ABSENCE_CLAIM_RULE}\n- Never quote the document." in (
            prompt
        ), "the rule is not one of the hard rules, next to the one it names"

    def test_the_production_call_hands_its_seat_the_rule(self) -> None:
        """Not the template: the prompt the historian is actually ASKED."""
        from argumentation_analysis.agents.core.context import ABSENCE_CLAIM_RULE

        sink: list = []

        async def seat(prompt: str) -> str:
            sink.append(prompt)
            return _reply(prompt)

        asyncio.run(build_historical_context(_state(), seat))

        assert len(sink) == 1, f"the historian was asked {len(sink)} times"
        assert (
            sink[0].count(ABSENCE_CLAIM_RULE) == 1
        ), "the prompt the historian receives does not carry the rule"

    def test_the_prompt_is_still_a_formattable_template(self) -> None:
        """The rule entered a ``str.format`` template: the doubled braces of
        the JSON example must have survived, and no hole must be left."""
        prompt = build_historian_prompt(_state(), "EXTRAIT FIXE")

        assert "{absence_rule}" not in HISTORIAN_PROMPT, (
            "the hole was left in the template: the prompt would raise on the "
            "first format"
        )
        assert '{"situation": "one sentence situating the document"' in prompt
        assert '"items": [{"claim": "...", "confidence": 0.0,' in prompt


class TestTheRuleIsOneWellFormedText:
    """The constant's shape — what both prompts rely on."""

    def test_it_is_a_bullet_with_indented_continuation_lines(self) -> None:
        from argumentation_analysis.agents.core.context import ABSENCE_CLAIM_RULE

        lines = ABSENCE_CLAIM_RULE.split("\n")

        assert lines[0].startswith("- "), "the rule is not a bullet"
        assert all(line.startswith("  ") for line in lines[1:]), (
            "the continuation lines are not indented: the rule would read as "
            "several bullets in the prompt"
        )
        assert "\t" not in ABSENCE_CLAIM_RULE
        assert (
            ABSENCE_CLAIM_RULE == ABSENCE_CLAIM_RULE.rstrip()
        ), "the constant carries a trailing line break: the consumers add their own"

    def test_it_carries_no_format_field(self) -> None:
        """Both prompts are ``str.format`` templates: a brace in the rule
        would become a field, or vanish."""
        from argumentation_analysis.agents.core.context import ABSENCE_CLAIM_RULE

        assert "{" not in ABSENCE_CLAIM_RULE
        assert "}" not in ABSENCE_CLAIM_RULE

    def test_it_names_the_label_the_package_defines(self) -> None:
        """The rule's last sentence names the « savoir du modèle » position —
        the label the package defines. A rename of the label must reach the
        rule, not leave it naming a label that no longer exists.

        The bullet breaks that name across a line (the rule's own line
        breaks are part of the text), so the comparison reads the bullet with
        its line breaks joined.
        """
        from argumentation_analysis.agents.core.context import (
            ABSENCE_CLAIM_RULE,
            MODEL_KNOWLEDGE_LABEL_FR,
        )

        joined = " ".join(ABSENCE_CLAIM_RULE.split())

        assert f"« {MODEL_KNOWLEDGE_LABEL_FR} »" in joined


class TestOneHome:
    """The rule's text is defined once, in the personas' package.

    The census reads the package's own sources: the rule's fragments must
    appear in exactly one module — the home. A copy pasted into a prompt
    builder is the failure this class names.
    """

    PROBES = (
        "N'ÉCRIS JAMAIS « le texte ne dit pas X »",
        "la citation proposée n'a pas été retrouvée telle quelle — jamais",
        "texte — jamais comme une absence dans le texte.",
    )

    def test_the_rule_text_is_defined_in_one_module_only(self) -> None:
        package = Path(argumentation_analysis.__file__).resolve().parent

        found = sorted(
            path.relative_to(package).as_posix()
            for path in package.rglob("*.py")
            if any(
                probe in path.read_text(encoding="utf-8", errors="replace")
                for probe in self.PROBES
            )
        )

        assert found == ["agents/core/context/__init__.py"], (
            f"the rule's text is written in {found} — one home, or the two "
            "prompts can drift apart"
        )


class TestOnTheRecordedCycle:
    """Where the recorded cycle is on the seat, the historian is asked with
    the rule on every document.

    The cycle is gitignored: the test skips on the seats that do not hold it,
    and says so rather than passing on nothing.
    """

    def test_every_recorded_document_asks_the_historian_with_the_rule(self) -> None:
        from argumentation_analysis.agents.core.context import ABSENCE_CLAIM_RULE

        states_dir = (
            REPO
            / "argumentation_analysis"
            / "evaluation"
            / "results"
            / "panel_cycles"
            / "c22"
            / "states"
        )
        panel_file = (
            REPO
            / "argumentation_analysis"
            / "evaluation"
            / "results"
            / "panel_v1"
            / "panel.txt"
        )
        if not (states_dir.is_dir() and panel_file.is_file()):
            pytest.skip(
                "the recorded c22 cycle is gitignored: it is on the seats that "
                "harvested it"
            )
        from scripts.dataset.panel_ids import parse_doc_ids
        from scripts.panel import _common as common
        from scripts.panel.act_replay_live import hydrate

        from argumentation_analysis.core.shared_state import UnifiedAnalysisState

        docs = parse_doc_ids(None, str(panel_file))
        assert docs, "the panel file named no document"

        missing = []
        for index, doc in enumerate(docs, start=1):
            record = common.load_state(states_dir, doc)
            state = hydrate(record, UnifiedAnalysisState)
            sink: list = []

            async def seat(prompt: str, sink: list = sink) -> str:
                sink.append(prompt)
                return _reply(prompt)

            asyncio.run(build_historical_context(state, seat))
            if not sink or sink[0].count(ABSENCE_CLAIM_RULE) != 1:
                missing.append(f"doc_{chr(64 + index)}")

        assert not missing, (
            f"the historian is asked without the rule on {missing} of "
            f"{len(docs)} recorded documents"
        )
