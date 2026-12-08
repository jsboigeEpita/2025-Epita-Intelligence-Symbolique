"""#3936 — a model that refuses the output cap's spelling must not leave the workflow mute.

Measured on 08/12 (issue #3936): on gpt-5.6-luna the wide net and its one-shot
fallback each got 11 × ``400 Unsupported parameter: 'max_tokens'``, the one-shot
being the fallback of a wide net that failed with the same request shape. The
phase then had nothing left to try.

The double below is shaped like the measured endpoint: it refuses ONE spelling
of the cap and answers the other, and it records what each call carried. No
network, no key, no corpus.

A second measurement (08/12, review of #3947): the workflow's calls travel
together — the wide net's chunks under ``gather_k_calls``, Phase 2's branches
sharing one settings object under ``asyncio.gather`` — so the refusals arrive
together, after the first one has already been handled. A retry bounded per
INSTANCE answered 1 call of 4. The witnesses below hold the retry to the CALL.
"""

import asyncio
import json
from typing import Any, Dict, List, Tuple, Union

import pytest
from semantic_kernel.connectors.ai.open_ai import (
    OpenAIChatPromptExecutionSettings,
    OpenAIPromptExecutionSettings,
)
from semantic_kernel.kernel import Kernel
from unittest.mock import create_autospec

from argumentation_analysis.plugins.fallacy_workflow_plugin import FallacyWorkflowPlugin

TAXONOMY = [
    {
        "PK": "2",
        "path": "2",
        "depth": "1",
        "text_fr": "Hors sujet",
        "text_en": "Irrelevance",
        "desc_fr": "Arguments sans rapport avec la conclusion",
        "desc_en": "Arguments unrelated to the conclusion",
        "example_fr": "",
        "example_en": "",
        "nom_vulgarisé": "Hors sujet",
    },
    {
        "PK": "11",
        "path": "2.1",
        "depth": "2",
        "text_fr": "Ad Hominem",
        "text_en": "Ad Hominem",
        "desc_fr": "Attaque la personne plutôt que l'argument",
        "desc_en": "Attacks the person rather than the argument",
        "example_fr": "Tu es stupide donc tu as tort",
        "example_en": "You are stupid so you are wrong",
        "nom_vulgarisé": "Ad Hominem",
    },
]

WIDE_NET_REPLY = json.dumps(
    [
        {
            "fallacy_name": "Ad Hominem",
            "root_category": "Hors sujet",
            "confidence": 0.8,
            "quote": "Tu es stupide donc tu as tort",
        }
    ]
)

ONE_SHOT_REPLY = json.dumps(
    {
        "fallacy_name": "Ad Hominem",
        "taxonomy_pk": "11",
        "explanation": "Attacks the person instead of the argument",
        "confidence": 0.8,
    }
)


class _CapRefusingEndpoint:
    """An endpoint that refuses a spelling of the cap, as the measured one did.

    ``refused`` names the spelling(s) it refuses; the others are answered.
    ``yields`` makes each answer wait one turn of the event loop, as a
    network round trip does: a burst of calls sent together is then refused
    together, before the first refusal is handled. What a request carried is
    read when it leaves, never when it is answered.
    """

    REFUSAL = (
        "Error code: 400 - {'error': {'message': \"Unsupported parameter: "
        "'max_tokens' is not supported with this model. Use "
        "'max_completion_tokens' instead.\", 'param': 'max_tokens', "
        "'code': 'unsupported_parameter'}}"
    )
    # The same refusal, naming the other spelling.
    REFUSAL_MIRRORED = (
        "Error code: 400 - {'error': {'message': \"Unsupported parameter: "
        "'max_completion_tokens' is not supported with this model. Use "
        "'max_tokens' instead.\", 'param': 'max_completion_tokens', "
        "'code': 'unsupported_parameter'}}"
    )

    def __init__(
        self,
        reply: str,
        refused: Union[str, Tuple[str, ...]] = "max_tokens",
        yields: bool = False,
    ) -> None:
        self.reply = reply
        self.refused = refused
        self.yields = yields
        self.seen: List[Dict[str, Any]] = []
        # The workflow builds a real Kernel and registers the service on it.
        self.service_id = "cap-refusing-double"

    async def _respond(self, settings: Any, *, many: bool) -> Any:
        carried = {
            "max_tokens": getattr(settings, "max_tokens", None),
            "max_completion_tokens": getattr(settings, "max_completion_tokens", None),
        }
        self.seen.append(carried)
        if self.yields:
            await asyncio.sleep(0)
        refused = (self.refused,) if isinstance(self.refused, str) else self.refused
        for name in refused:
            if carried[name]:
                raise RuntimeError(
                    self.REFUSAL if name == "max_tokens" else self.REFUSAL_MIRRORED
                )
        return [self.reply] if many else self.reply

    async def get_chat_message_content(self, *, chat_history, settings, kernel):
        return await self._respond(settings, many=False)

    async def get_chat_message_contents(self, *, chat_history, settings, kernel):
        return await self._respond(settings, many=True)


async def _ask_endpoint(endpoint: _CapRefusingEndpoint, pinned: Any) -> Any:
    """One call of the shape Phase 2's branches make, on the settings given."""
    return await endpoint.get_chat_message_contents(
        chat_history=None, settings=pinned, kernel=None
    )


@pytest.fixture
def endpoint() -> _CapRefusingEndpoint:
    return _CapRefusingEndpoint(WIDE_NET_REPLY)


@pytest.fixture
def plugin(endpoint):
    return FallacyWorkflowPlugin(
        master_kernel=create_autospec(Kernel, instance=True),
        llm_service=endpoint,
        taxonomy_data=TAXONOMY,
    )


class TestTheSettingsClassesCarryDifferentSpellings:
    """The measured asymmetry the fix rests on (SK 1.44)."""

    def test_the_base_class_cannot_carry_the_other_spelling(self):
        # Imported here so the workflow-level witnesses below still measure
        # behaviour on a tree where the helper does not exist yet (born red).
        from argumentation_analysis.orchestration.invoke_callables import (
            flip_cap_spelling,
            _with_phase_max_tokens,
        )

        settings = _with_phase_max_tokens(OpenAIPromptExecutionSettings())
        assert settings.max_tokens
        assert flip_cap_spelling(settings) is None
        assert settings.max_tokens  # nothing moved, so nothing was claimed

    def test_the_chat_class_can(self):
        from argumentation_analysis.orchestration.invoke_callables import (
            flip_cap_spelling,
            _with_phase_max_tokens,
        )

        settings = _with_phase_max_tokens(OpenAIChatPromptExecutionSettings())
        assert flip_cap_spelling(settings) == "max_completion_tokens"
        dumped = settings.model_dump(exclude_none=True)
        assert dumped.get("max_completion_tokens") == settings.max_completion_tokens
        assert not dumped.get("max_tokens")

    def test_a_refusal_about_the_value_is_not_a_refusal_about_the_spelling(self):
        from argumentation_analysis.orchestration.invoke_callables import (
            names_rejected_cap,
        )

        assert names_rejected_cap(RuntimeError(_CapRefusingEndpoint.REFUSAL))
        assert not names_rejected_cap(
            RuntimeError("max_tokens must be a positive integer")
        )
        assert not names_rejected_cap(RuntimeError("the model timed out"))


class TestTheWideNetAndItsOneShotBothReachAnAnswer:
    async def test_the_wide_net_answers_on_the_spelling_the_endpoint_took(
        self, plugin, endpoint
    ):
        candidates = await plugin._wide_net_one_chunk("Tu es stupide donc tu as tort")

        assert candidates, "the wide net read nothing"
        assert [pk for pk, _ in candidates] == ["11"]
        assert len(endpoint.seen) == 2, endpoint.seen
        assert endpoint.seen[0]["max_tokens"]
        assert endpoint.seen[1]["max_completion_tokens"]
        assert not endpoint.seen[1]["max_tokens"]

    async def test_the_one_shot_answers_on_the_spelling_the_endpoint_took(
        self, endpoint
    ):
        endpoint.reply = ONE_SHOT_REPLY
        plugin = FallacyWorkflowPlugin(
            master_kernel=create_autospec(Kernel, instance=True),
            llm_service=endpoint,
            taxonomy_data=TAXONOMY,
        )

        result = await plugin._run_one_shot("Tu es stupide donc tu as tort")

        parsed = json.loads(result)
        assert parsed["fallacies"], result
        assert parsed["fallacies"][0]["fallacy_type"] == "Ad Hominem"
        assert len(endpoint.seen) == 2, endpoint.seen
        assert not endpoint.seen[1]["max_tokens"]

    async def test_one_refusal_covers_the_calls_that_follow(self, plugin, endpoint):
        await plugin._wide_net_one_chunk("Tu es stupide donc tu as tort")
        await plugin._wide_net_one_chunk("Tu as tort parce que tu es stupide")

        # 2 calls for the first chunk (refused, then answered) + 1 for the
        # second, which starts on the spelling the endpoint took.
        assert len(endpoint.seen) == 3, endpoint.seen
        assert not endpoint.seen[2]["max_tokens"]
        assert endpoint.seen[2]["max_completion_tokens"]


class TestACallIsRetriedWhateverItsNeighboursDid:
    """Calls sent together are refused together, before the first is handled.

    Measured 08/12 on the first head of #3947: with the retry bounded per
    instance, only the refusal handled first was retried — 1 call of 4 was
    answered. The retry belongs to the call; the instance record only says
    which spelling to land on.
    """

    BURST = 4

    def _assert_the_burst(self, seen: List[Dict[str, Any]]) -> None:
        assert len(seen) == 2 * self.BURST, seen
        # the burst was refused as sent, and each call was taken once after
        assert all(carried["max_tokens"] for carried in seen[: self.BURST])
        assert all(carried["max_completion_tokens"] for carried in seen[self.BURST :])

    async def test_the_wide_nets_chunks_are_all_answered(self, plugin, endpoint):
        endpoint.yields = True

        chunks = await asyncio.gather(
            *(
                plugin._wide_net_one_chunk("Tu es stupide donc tu as tort")
                for _ in range(self.BURST)
            )
        )

        answered = [chunk for chunk in chunks if chunk is not None]
        assert len(answered) == self.BURST, f"{len(answered)} of {self.BURST} answered"
        self._assert_the_burst(endpoint.seen)

    async def test_the_settings_phase_2_shares_between_its_branches_answers_all(
        self, plugin, endpoint
    ):
        endpoint.yields = True
        # Phase 2 builds ONE kernel and ONE settings object and hands the same
        # pair to every branch under ``asyncio.gather``.
        _, shared_settings = plugin._create_slave_kernel()

        results = await asyncio.gather(
            *(
                plugin._llm_call_with_cap_refusal(
                    lambda pinned: _ask_endpoint(endpoint, pinned),
                    shared_settings,
                    f"branch {index}",
                )
                for index in range(self.BURST)
            ),
            return_exceptions=True,
        )

        answered = [
            result for result in results if not isinstance(result, BaseException)
        ]
        assert len(answered) == self.BURST, f"{len(answered)} of {self.BURST} answered"
        self._assert_the_burst(endpoint.seen)


class TestTheRetryStaysBounded:
    """At most two requests per call: a second refusal travels to the caller."""

    async def test_an_endpoint_refusing_both_spellings_costs_one_extra_request(
        self, plugin, endpoint
    ):
        endpoint.refused = ("max_tokens", "max_completion_tokens")
        _, settings = plugin._create_slave_kernel()

        with pytest.raises(RuntimeError, match="Unsupported parameter"):
            await plugin._llm_call_with_cap_refusal(
                lambda pinned: _ask_endpoint(endpoint, pinned), settings, "branch"
            )

        assert len(endpoint.seen) == 2, endpoint.seen
        assert endpoint.seen[0]["max_tokens"]
        assert endpoint.seen[1]["max_completion_tokens"]

    async def test_a_refusal_of_the_recorded_spelling_travels_without_a_flip_back(
        self, plugin, endpoint
    ):
        endpoint.refused = "max_completion_tokens"
        # The instance has settled on that spelling: what it builds starts there.
        plugin._cap_state["field"] = "max_completion_tokens"
        _, settings = plugin._create_slave_kernel()

        with pytest.raises(RuntimeError, match="Unsupported parameter"):
            await plugin._llm_call_with_cap_refusal(
                lambda pinned: _ask_endpoint(endpoint, pinned), settings, "branch"
            )

        # retried once as is: the object was not flipped back to the refused name
        assert len(endpoint.seen) == 2, endpoint.seen
        assert all(carried["max_completion_tokens"] for carried in endpoint.seen)
        assert plugin._cap_state["field"] == "max_completion_tokens"
