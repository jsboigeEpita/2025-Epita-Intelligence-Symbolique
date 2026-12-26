"""#3948 — the per-unit walks keep their branch outcomes on the state.

A unit walk is the only one that reads the document's own statements
(#3416), and a branch the document refutes ends as ``refuted_by_document``
with the cited sentence. The plugin carries those ends on its answer
(#3376); the two callers kept the findings and a per-unit count (#3558), so
the branches' ends — and with them every cited refusal — died in the
plugin's answer. Measured on 60 recorded states: 406 persisted branch
outcomes, none a refusal.

The repair: the two callers fold every ANSWERED walk's outcomes into the
``analysis_coverage["fallacy_per_argument"]`` entry —
``branch_outcomes`` (counts by unit, pass and action) and
``branch_refutations`` (the cited refusals, reason capped like every
rendered model reason, citation capped at the measured bound) — and one
reader counts them back (``walk_outcome_census``). A state without a named
outcome gains no key, and the pre-existing keys do not move.

Born red on ``main`` ``9b2222362``: the entry carries neither key and the
census counts nothing. Free witness — no network, no corpus, synthetic
texts only.
"""

import json

import pytest

from argumentation_analysis.core.shared_state import UnifiedAnalysisState
from argumentation_analysis.orchestration import walk_outcomes as wo


@pytest.fixture(autouse=True)
def _dummy_service_key(monkeypatch):
    """The callers construct a service before invoking the stubbed walk."""
    monkeypatch.setenv("OPENAI_API_KEY", "sk-dummy-not-a-key")


SOURCE_TEXT = (
    "Le premier passage du témoin soutient une position vérifiable, avec "
    "assez de mots pour que la passe par argument le retienne. "
    "Le second passage du témoin soutient une position comparable, lui "
    "aussi assez long pour être retenu par la passe."
)

#: The document's words, as a walk would cite them (synthetic, 40–60 chars).
QUOTE_A = "Le témoin reconnaît lui-même que son chiffre vaut pour une seule année."
QUOTE_B = "Le témoin concède que la mesure ne couvre pas les autres régions."


def _synthetic_state() -> UnifiedAnalysisState:
    """Two offset-carrying units, arg_1 and arg_2."""
    state = UnifiedAnalysisState(SOURCE_TEXT)
    state.add_argument(
        "Première unité synthétique portant un propos analysable.",
        producer="llm_extract",
        offset=0,
    )
    state.add_argument(
        "Seconde unité synthétique portant un propos analysable.",
        producer="llm_extract",
        offset=300,
    )
    return state


def _ic():
    import argumentation_analysis.orchestration.invoke_callables as ic

    return ic


def _walk(args_by_id):
    """A walker double answering each unit with the canned walk result given.

    The double keeps the walk's real signature (#3416/#3428/#3747): document
    statements, frame and the unit's stated author ride the call.
    """

    async def _walk_result(
        arg_text,
        arg_id,
        llm_service,
        taxonomy_path,
        document_statements=None,
        document_frame=None,
        stated_author=None,
    ):
        return dict(args_by_id[arg_id], source_arg_id=arg_id)

    return _walk_result


def _guided(*outcomes):
    """A guided walk's answer: the branches' ends, no finding."""
    return {
        "fallacies": [],
        "extraction_method": "guided",
        "branch_outcomes": list(outcomes),
    }


async def _run_per_argument(state, monkeypatch, walk):
    monkeypatch.setattr(
        "argumentation_analysis.orchestration.invoke_callables._walk_single_fallacy_unit",
        walk,
    )
    return await _ic()._invoke_hierarchical_fallacy_per_argument(
        SOURCE_TEXT, {"_state_object": state}
    )


def _entry(state):
    return state.analysis_coverage["fallacy_per_argument"]


class TestTheRefusalReachesTheState:
    """DoD 1 — a walk that refuses citing the statement leaves both in the state."""

    async def test_a_guided_walk_refusing_by_the_document_lands_whole(
        self, monkeypatch
    ):
        state = _synthetic_state()
        walk = _walk(
            {
                "arg_1": _guided(
                    {"start_pk": "1.1", "action": "refused", "reason": "hors sujet"},
                    {
                        "start_pk": "1.2",
                        "action": "refuted_by_document",
                        "reason": "la concession du document contredit l'attribution",
                        "document_statement": QUOTE_A,
                    },
                ),
                "arg_2": _guided(
                    {
                        "start_pk": "2.1",
                        "action": "concluded_no_fallacy",
                        "reason": "rien",
                    }
                ),
            }
        )
        await _run_per_argument(state, monkeypatch, walk)

        entry = _entry(state)
        assert entry["branch_outcomes"] == {
            "arg_1": {"per_argument": {"refused": 1, "refuted_by_document": 1}},
            "arg_2": {"per_argument": {"concluded_no_fallacy": 1}},
        }
        assert entry["branch_refutations"] == [
            {
                "unit": "arg_1",
                "pass": "per_argument",
                "start_pk": "1.2",
                "action": "refuted_by_document",
                "reason": "la concession du document contredit l'attribution",
                "document_statement": QUOTE_A,
            }
        ]

    async def test_a_one_shot_verdict_refuting_by_the_document_lands_too(
        self, monkeypatch
    ):
        """The one-shot path names no branch but names the same verdict."""
        state = _synthetic_state()
        walk = _walk(
            {
                "arg_1": _guided(
                    {"start_pk": "1.1", "action": "refused", "reason": "hors sujet"}
                ),
                "arg_2": {
                    "fallacies": [],
                    "exploration_method": "one_shot_refuted_by_document",
                    "document_statement": QUOTE_B,
                    "reason": "le document dit le contraire",
                },
            }
        )
        await _run_per_argument(state, monkeypatch, walk)

        entry = _entry(state)
        assert entry["branch_outcomes"]["arg_2"] == {
            "per_argument": {"refuted_by_document": 1}
        }
        refutation = entry["branch_refutations"][0]
        assert refutation["unit"] == "arg_2"
        assert refutation["start_pk"] == ""  # no branch: the one-shot's verdict
        assert refutation["document_statement"] == QUOTE_B

    async def test_the_winner_reading_records_its_own_refusal(self, monkeypatch):
        import argumentation_analysis.orchestration.state_writers as sw

        state = _synthetic_state()
        state.record_analysis_coverage(
            "fallacy_per_argument",
            1,
            2,
            3,
            3,
            span=(0.05, 0.5),
            largest_uncovered_stretch=0.5,
            unit_ids=["arg_1"],
        )
        entry = _entry(state)
        # The per-argument pass already recorded its own branch, with the
        # sentence it cited: the rebuild must carry both forward.
        entry["branch_outcomes"] = {"arg_1": {"per_argument": {"refused": 1}}}
        entry["branch_refutations"] = [
            {
                "unit": "arg_1",
                "pass": "per_argument",
                "start_pk": "1.1",
                "action": "refuted_by_document",
                "reason": "première citation",
                "document_statement": QUOTE_A,
            }
        ]
        state.governance_decisions.append(
            {"method": "social_choice", "winner": "arg_2", "winners": []}
        )
        walk = _walk(
            {
                "arg_2": _guided(
                    {
                        "start_pk": "2.1",
                        "action": "refuted_by_document",
                        "reason": "seconde citation",
                        "document_statement": QUOTE_B,
                    }
                )
            }
        )
        monkeypatch.setattr(_ic(), "_walk_single_fallacy_unit", walk)

        output = await _ic()._invoke_fallacy_winner_reading(
            SOURCE_TEXT, {"_state_object": state}
        )
        assert output["examined_ids"] == ["arg_2"]
        sw._write_fallacy_winner_reading_to_state(output, state, {})

        entry = _entry(state)
        assert entry["branch_outcomes"] == {
            "arg_1": {"per_argument": {"refused": 1}},
            "arg_2": {"winner_reading": {"refuted_by_document": 1}},
        }
        assert [r["document_statement"] for r in entry["branch_refutations"]] == [
            QUOTE_A,
            QUOTE_B,
        ]
        assert entry["branch_refutations"][1]["pass"] == "winner_reading"


class TestTheOutcomesAreCounted:
    """DoD 2 — on a recorded state, counted by action and by unit."""

    async def test_the_census_counts_by_action_and_by_unit(self, monkeypatch):
        state = _synthetic_state()
        walk = _walk(
            {
                "arg_1": _guided(
                    {"start_pk": "1.1", "action": "refused", "reason": "a"},
                    {
                        "start_pk": "1.2",
                        "action": "refuted_by_document",
                        "reason": "b",
                        "document_statement": QUOTE_A,
                    },
                    {"start_pk": "1.3", "action": "refused", "reason": "c"},
                ),
                "arg_2": _guided(
                    {"start_pk": "2.1", "action": "concluded_no_fallacy", "reason": "d"}
                ),
            }
        )
        await _run_per_argument(state, monkeypatch, walk)

        census = wo.walk_outcome_census(state)
        assert census["by_action"] == {
            "per_argument": {
                "refused": 2,
                "refuted_by_document": 1,
                "concluded_no_fallacy": 1,
            }
        }
        assert census["by_unit"] == {
            "arg_1": {"per_argument": {"refused": 2, "refuted_by_document": 1}},
            "arg_2": {"per_argument": {"concluded_no_fallacy": 1}},
        }
        assert len(census["refutations"]) == 1

    async def test_the_census_reads_the_state_as_the_pipeline_records_it(
        self, monkeypatch, tmp_path
    ):
        """``state_full_<id>.json`` is a JSON dump of the state dict."""
        state = _synthetic_state()
        walk = _walk(
            {
                "arg_1": _guided(
                    {
                        "start_pk": "1.2",
                        "action": "refuted_by_document",
                        "reason": "b",
                        "document_statement": QUOTE_A,
                    }
                ),
                "arg_2": _guided(
                    {"start_pk": "2.1", "action": "concluded_no_fallacy", "reason": "d"}
                ),
            }
        )
        await _run_per_argument(state, monkeypatch, walk)

        snapshot = json.loads(state.to_json(indent=None))
        dump = tmp_path / "state_full_witness.json"
        dump.write_text(
            json.dumps(snapshot, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        recorded = json.loads(dump.read_text(encoding="utf-8"))
        census_live = wo.walk_outcome_census(state)
        # Positive control (#1019): the witness is not two empty answers
        # agreeing with each other.
        assert census_live["by_action"] == {
            "per_argument": {"refuted_by_document": 1, "concluded_no_fallacy": 1}
        }
        assert wo.walk_outcome_census(recorded) == census_live


class TestNothingMovesWithoutANamedOutcome:
    """DoD 3 — states that carry no refusal keep every pre-existing key."""

    async def test_a_walk_naming_nothing_adds_no_key(self, monkeypatch):
        state = _synthetic_state()
        walk = _walk(
            {
                "arg_1": {"fallacies": [], "extraction_method": "guided"},
                "arg_2": {"fallacies": [], "extraction_method": "guided"},
            }
        )
        await _run_per_argument(state, monkeypatch, walk)

        entry = _entry(state)
        assert "branch_outcomes" not in entry
        assert "branch_refutations" not in entry
        # The sibling record is written as before: nothing else moved.
        assert entry["per_unit_outcomes"] == {"arg_1": 0, "arg_2": 0}
        assert entry["unit_ids"] == ["arg_1", "arg_2"]
        # #3956/#3747/#4099 — the census gains a key per measure (the
        # mismatched-citation count, the disagreement count, the two
        # confirmation counts) and the keys it already carried are unchanged:
        # the measure is additive, and the entry itself still holds no branch
        # key.
        assert wo.walk_outcome_census(state) == {
            "by_action": {},
            "by_unit": {},
            "refutations": [],
            "unmatched_citations": {},
            "author_disagreements": {},
            "confirmations_asked_again": {},
            "confirmations_without_verdict": {},
        }

    async def test_a_refutation_free_record_holds_counts_and_an_empty_list(
        self, monkeypatch
    ):
        state = _synthetic_state()
        walk = _walk(
            {
                "arg_1": _guided(
                    {"start_pk": "1.1", "action": "refused", "reason": "a"}
                ),
                "arg_2": _guided(
                    {"start_pk": "2.1", "action": "concluded_no_fallacy", "reason": "d"}
                ),
            }
        )
        await _run_per_argument(state, monkeypatch, walk)

        entry = _entry(state)
        assert "branch_outcomes" in entry
        # Present and empty: the outcomes were recorded, none a refutation —
        # an absent key would leave « no refusal » indistinguishable from
        # « nothing recorded ».
        assert entry["branch_refutations"] == []

    async def test_a_winner_reading_without_walk_record_keeps_the_pass_record(
        self,
    ):
        import argumentation_analysis.orchestration.state_writers as sw

        state = _synthetic_state()
        state.record_analysis_coverage(
            "fallacy_per_argument",
            1,
            2,
            3,
            3,
            unit_ids=["arg_1"],
        )
        entry = _entry(state)
        entry["branch_outcomes"] = {"arg_1": {"per_argument": {"refused": 1}}}
        entry["branch_refutations"] = []
        before = {k: v for k, v in entry.items()}

        state.add_argument(
            "Troisième unité synthétique portant un propos analysable.",
            producer="llm_extract",
            offset=600,
        )
        output = {
            "fallacies": [],
            "examined_ids": ["arg_3"],
            "already_examined": [],
            "cited_winners": ["arg_3"],
        }
        sw._write_fallacy_winner_reading_to_state(output, state, {})
        entry = _entry(state)
        # The rebuild carried both keys through, byte for byte.
        assert entry["branch_outcomes"] == before["branch_outcomes"]
        assert entry["branch_refutations"] == before["branch_refutations"]
        assert "arg_3" in entry["unit_ids"]

    def test_a_walk_record_without_new_id_lands_without_moving_geometry(self):
        import argumentation_analysis.orchestration.state_writers as sw

        state = _synthetic_state()
        state.record_analysis_coverage(
            "fallacy_per_argument",
            2,
            2,
            3,
            3,
            span=(0.05, 0.9),
            largest_uncovered_stretch=0.5,
            unit_ids=["arg_1", "arg_2"],
        )
        entry = _entry(state)
        geometry = {k: v for k, v in entry.items()}
        # A label-refused winner walk (#3789) is not ``examined_ids`` but it
        # answered, and its branches ended: the record holds them.
        output = {
            "fallacies": [],
            "examined_ids": [],
            "already_examined": [],
            "cited_winners": ["arg_2"],
            "branch_outcomes": {"arg_2": {"winner_reading": {"refused": 1}}},
            "branch_refutations": [],
        }
        sw._write_fallacy_winner_reading_to_state(output, state, {})
        entry = _entry(state)
        assert entry["branch_outcomes"] == {"arg_2": {"winner_reading": {"refused": 1}}}
        for key, value in geometry.items():
            assert entry[key] == value  # k, N, bands, span, unit_ids: untouched
        assert "added_by" not in entry


class TestTheCapsAndTheReader:
    """The record's size, and what the reader refuses to count."""

    def test_the_reason_cap_is_the_register_lines_cap(self):
        import argumentation_analysis.orchestration.state_writers as sw

        # One constant, one home: the trace line and this record cannot drift.
        assert wo.WALK_REASON_CAP == sw._REGISTER_REASON_CAP

    def test_reason_and_citation_are_capped_with_the_marker(self):
        record = wo.WalkRecord()
        record.fold(
            "arg_7",
            wo.PASS_PER_ARGUMENT,
            {
                "branch_outcomes": [
                    {
                        "start_pk": "7.1",
                        "action": "refuted_by_document",
                        "reason": "r" * 400,
                        "document_statement": "s" * 600,
                    }
                ]
            },
        )
        refutation = record.refutations()[0]
        assert len(refutation["reason"]) == wo.WALK_REASON_CAP
        assert refutation["reason"].endswith(" […]")
        assert len(refutation["document_statement"]) == wo.WALK_STATEMENT_CAP
        assert refutation["document_statement"].endswith(" […]")
        # The counts are a count, however long the prose was.
        assert record.counts() == {
            "arg_7": {wo.PASS_PER_ARGUMENT: {"refuted_by_document": 1}}
        }

    def test_one_citation_on_one_unit_is_recorded_once(self):
        record = wo.WalkRecord()
        walked = {
            "branch_outcomes": [
                {
                    "start_pk": "1.1",
                    "action": "refuted_by_document",
                    "reason": "premier",
                    "document_statement": QUOTE_A,
                },
                {
                    "start_pk": "1.2",
                    "action": "refuted_by_document",
                    "reason": "second",
                    "document_statement": QUOTE_A,
                },
            ]
        }
        record.fold("arg_1", wo.PASS_PER_ARGUMENT, walked)
        assert record.counts()["arg_1"][wo.PASS_PER_ARGUMENT] == {
            "refuted_by_document": 2
        }
        assert len(record.refutations()) == 1
        assert record.refutations()[0]["reason"] == "premier"

    def test_the_three_one_shot_verdicts_are_read_in_the_plugins_words(self):
        verdicts = {
            "one_shot_refuted_by_document": {
                "document_statement": QUOTE_A,
                "reason": "r",
            },
            "one_shot_legitimate_in_register": {"register_reason": "proportionné"},
            "one_shot_no_proposition": {"no_proposition_reason": "aucune thèse"},
        }
        actions = []
        for method, extra in verdicts.items():
            outcomes = wo.walk_branch_outcomes(
                {"fallacies": [], "exploration_method": method, **extra}
            )
            assert len(outcomes) == 1
            actions.append(outcomes[0]["action"])
        assert actions == [
            "refuted_by_document",
            "legitimate_in_register",
            "no_proposition",
        ]

    def test_a_malformed_record_is_not_counted(self):
        record = wo.WalkRecord.from_mapping(
            {
                "branch_outcomes": {
                    "arg_1": {"per_argument": {"refused": "deux"}},  # not a count
                    "arg_2": {"per_argument": {"refused": True}},  # not a count
                    "arg_3": {"per_argument": {"refused": 2}},
                },
                "branch_refutations": ["pas un mapping", {"unit": "arg_3"}],
            }
        )
        assert record.counts() == {"arg_3": {"per_argument": {"refused": 2}}}
        assert len(record.refutations()) == 1

    def test_a_pass_rerun_replaces_its_own_measure_only(self):
        record = wo.WalkRecord.from_mapping(
            {
                "branch_outcomes": {
                    "arg_1": {
                        wo.PASS_PER_ARGUMENT: {"refused": 3},
                        wo.PASS_WINNER_READING: {"confirmed": 1},
                    }
                }
            }
        )
        kept = record.without_pass(wo.PASS_PER_ARGUMENT)
        assert kept.counts() == {"arg_1": {wo.PASS_WINNER_READING: {"confirmed": 1}}}
