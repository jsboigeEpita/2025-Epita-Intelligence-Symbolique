"""#3956 — the record counts the refusals whose citation matched nothing.

The strict membership rule (an outcome is ``refuted_by_document`` only when
its citation equals a statement the walk carried) has a cost: refusals whose
citation is a paraphrase or a span of the unit are no longer refutations.
This record makes that cost a figure — counted by unit and pass, the
citation's text never kept — rather than leaving it to be guessed.

An entry without the key stays byte-identical: states recorded before this
module read as « no mismatch counted », never as « none happened ».
"""

from argumentation_analysis.orchestration.walk_outcomes import (
    BRANCH_OUTCOMES_KEY,
    BRANCH_REFUTATIONS_KEY,
    UNMATCHED_CITATIONS_KEY,
    WalkRecord,
    walk_branch_outcomes,
    walk_outcome_census,
)

ENTRY = "arg_7"


def _walk(*outcomes):
    return {"branch_outcomes": list(outcomes)}


class TestTheRecordCountsTheMismatch:
    def test_a_flagged_refusal_is_counted_and_the_plain_one_is_not(self):
        record = WalkRecord()
        record.fold(
            ENTRY,
            "per_argument",
            _walk(
                {"action": "refused", "citation_unmatched": True},
                {"action": "refused"},
                {"action": "refuted_by_document", "document_statement": "x"},
            ),
        )
        assert record.counts() == {
            ENTRY: {"per_argument": {"refused": 2, "refuted_by_document": 1}}
        }
        assert record.unmatched_citations() == {ENTRY: {"per_argument": 1}}
        fields = record.fields()
        assert fields[UNMATCHED_CITATIONS_KEY] == {ENTRY: {"per_argument": 1}}

    def test_no_mismatch_leaves_the_record_without_the_key(self):
        record = WalkRecord()
        record.fold(ENTRY, "per_argument", _walk({"action": "refused"}))
        assert UNMATCHED_CITATIONS_KEY not in record.fields()
        assert record.unmatched_citations() == {}

    def test_the_citation_text_does_not_travel(self):
        record = WalkRecord()
        record.fold(
            ENTRY,
            "per_argument",
            _walk(
                {
                    "action": "refused",
                    "citation_unmatched": True,
                    "document_statement": "a sentence the walk never handed",
                }
            ),
        )
        assert record.refutations() == []
        assert "a sentence the walk never handed" not in repr(record.fields())

    def test_the_mismatch_round_trips_through_the_entry(self):
        record = WalkRecord()
        record.fold(
            ENTRY,
            "per_argument",
            _walk({"action": "refused", "citation_unmatched": True}),
        )
        entry = dict(record.fields())
        back = WalkRecord.from_mapping(entry)
        assert back.unmatched_citations() == {ENTRY: {"per_argument": 1}}

    def test_a_malformed_count_is_skipped_not_repaired(self):
        back = WalkRecord.from_mapping(
            {UNMATCHED_CITATIONS_KEY: {ENTRY: {"per_argument": "deux"}}}
        )
        assert back.unmatched_citations() == {}

    def test_a_pass_that_runs_again_replaces_its_own_mismatches(self):
        record = WalkRecord()
        record.fold(
            "arg_1",
            "per_argument",
            _walk({"action": "refused", "citation_unmatched": True}),
        )
        record.fold(
            "arg_2",
            "winner_reading",
            _walk({"action": "refused", "citation_unmatched": True}),
        )
        kept = record.without_pass("per_argument")
        assert kept.unmatched_citations() == {"arg_2": {"winner_reading": 1}}

    def test_merging_two_records_adds_the_counts(self):
        left = WalkRecord()
        left.fold(
            "arg_1",
            "per_argument",
            _walk({"action": "refused", "citation_unmatched": True}),
        )
        right = WalkRecord()
        right.fold(
            "arg_2",
            "per_argument",
            _walk({"action": "refused", "citation_unmatched": True}),
        )
        left.merge(right)
        assert left.unmatched_citations() == {
            "arg_1": {"per_argument": 1},
            "arg_2": {"per_argument": 1},
        }


class TestTheOneShotVerdictIsAnOutcome:
    def test_a_refused_one_shot_answer_counts_as_one_refusal(self):
        outcomes = walk_branch_outcomes(
            {
                "exploration_method": "one_shot_refused",
                "reason": "the citation matched nothing carried",
                "citation_unmatched": True,
            }
        )
        assert outcomes == [
            {
                "action": "refused",
                "reason": "the citation matched nothing carried",
                "citation_unmatched": True,
            }
        ]
        record = WalkRecord()
        record.fold(
            ENTRY,
            "winner_reading",
            {"exploration_method": "one_shot_refused", "citation_unmatched": True},
        )
        assert record.unmatched_citations() == {ENTRY: {"winner_reading": 1}}


class TestTheCensusSeesTheMismatch:
    def test_the_state_census_reports_them(self):
        state = type(
            "S",
            (),
            {
                "analysis_coverage": {
                    "fallacy_per_argument": {
                        BRANCH_OUTCOMES_KEY: {ENTRY: {"per_argument": {"refused": 1}}},
                        BRANCH_REFUTATIONS_KEY: [],
                        UNMATCHED_CITATIONS_KEY: {ENTRY: {"per_argument": 1}},
                    }
                }
            },
        )()
        census = walk_outcome_census(state)
        assert census["unmatched_citations"] == {ENTRY: {"per_argument": 1}}
