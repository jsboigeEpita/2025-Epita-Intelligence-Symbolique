"""#3547 — the counterfactual: what would fall if a premise were withdrawn.

The planted text (issue ask 1): four notes on a town market. A (« the survey
shows residents want the market moved ») supports B (« So the market will
move to the square »), which supports C (« So the square's parking must be
rebuilt »); D (« The square's lighting is already scheduled for replacement
») stands alone. Today the pipeline retracts a belief only when a fallacy
targets it — nothing says that withdrawing A would leave B and C without
their only justification while D holds.

The pass answers that on a COPY of the network: withdrawing A releases B
(its only justification died), the release cascades to C, and D — an
independent premise with no justification ever — never had one to lose. A
second live support on B (the mutation control) keeps B and C standing: the
pass measures justification structure, not graph reachability. The session's
own labels, retraction chain and trace never move.

Privacy: every fixture below is synthetic — opaque ids (arg_N) and neutral
text; no corpus content.

Chain under witness:
- solver: the real ``_invoke_jtms`` on the planted context →
  ``counterfactual_withdrawals`` (premises arg_1→[arg_2, arg_3],
  arg_2→[arg_3]) + ``counterfactual_premises_tested`` == 2;
- mutation: a second support (arg_4 → arg_2) removes arg_1's entry;
- supported premise (#3960): withdrawing arg_2 on a 5-unit chain drops
  arg_3, arg_4 and arg_5 — a False fact stays out of the supported model;
- order (#3959): on a chain whose alphabetical order differs from its
  cascade order, the falls come in cascade order;
- positive control: a fallacy on arg_2 still produces today's chain entry;
- no side effect: ``JTMS.copy()`` mutations leave the original's labels,
  chain and trace untouched, and the counterfactual adds no chain entry;
- render: ``build_act3_evidence`` carries the issue's sentence — premise and
  falls named as TEXT, « le reste tient », the player whose case rests on
  the ground when the strategist's players locate it, no player otherwise,
  and no ``belief_maintenance`` finding when nothing falls.
"""

from __future__ import annotations

import types

from argumentation_analysis.orchestration.invoke_callables import _invoke_jtms
from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
    build_act3_evidence,
)
from argumentation_analysis.services.jtms.jtms_core import JTMS

A_TEXT = "The survey shows residents want the market moved"
B_TEXT = "So the market will move to the square"
C_TEXT = "So the square's parking must be rebuilt"
D_TEXT = "The square's lighting is already scheduled for replacement"

UNITS = [
    ("arg_1", A_TEXT),
    ("arg_2", B_TEXT),
    ("arg_3", C_TEXT),
    ("arg_4", D_TEXT),
]
SUPPORTS = [["arg_1", "arg_2"], ["arg_2", "arg_3"]]

# The persona players (render class): one whose quote sits on A's ground,
# one whose quote sits elsewhere.
GROUNDED_PLAYER = {
    "name": "la marchande Ova",
    "role": "commerçante",
    "stance": "for",
    "quote": A_TEXT[:40],
    "offset": 10,
    "basis": "text",
}
DISTANT_PLAYER = {
    "name": "l'éclairagiste Lum",
    "role": "technicien",
    "stance": "against",
    "quote": D_TEXT[:40],
    "offset": 900,
    "basis": "text",
}
PROVENANCE = {
    "arg_1": {"producer": "llm_extract", "offset": 10, "source_quote": A_TEXT},
    "arg_2": {"producer": "llm_extract", "offset": 300, "source_quote": B_TEXT[:30]},
    "arg_3": {"producer": "llm_extract", "offset": 500, "source_quote": C_TEXT[:30]},
    "arg_4": {"producer": "llm_extract", "offset": 900, "source_quote": D_TEXT},
}


def _belief_name(uid: str) -> str:
    text = dict(UNITS)[uid]
    return f"{uid}:{text[:66]}"


def _context(
    supports: list | None = None,
    fallacy_on: str | None = None,
    units: list | None = None,
) -> dict:
    fallacies = []
    if fallacy_on:
        fallacies.append(
            {
                "type": "hasty_generalization",
                "explanation": "Generalisation synthetique",
                "target_argument": fallacy_on,
                "confidence": 0.8,
            }
        )
    return {
        "phase_extract_output": {
            "arguments": [
                {"unit_id": uid, "text": text} for uid, text in (units or UNITS)
            ],
            "claims": [],
        },
        "phase_hierarchical_fallacy_output": {"fallacies": fallacies},
        "supports": list(supports if supports is not None else SUPPORTS),
    }


def _premise_entry(result: dict, uid: str) -> dict | None:
    name = _belief_name(uid)
    for entry in result.get("counterfactual_withdrawals", []):
        if entry.get("premise") == name:
            return entry
    return None


def _fall_names(entry: dict | None) -> set[str]:
    if not entry:
        return set()
    return {f.get("name") for f in entry.get("falls", [])}


class TestTheWithdrawalDropsTheDependents:
    async def test_withdrawing_a_drops_b_and_c(self) -> None:
        """The witness: A's entry falls exactly B and C, in cascade order."""
        result = await _invoke_jtms("texte synthetique", _context())
        entry = _premise_entry(result, "arg_1")
        assert entry is not None, result.get("counterfactual_withdrawals")
        assert _fall_names(entry) == {_belief_name("arg_2"), _belief_name("arg_3")}
        # Cascade order: B (directly premised on A) before C (premised on B).
        assert [f["name"] for f in entry["falls"]][0] == _belief_name("arg_2")

    async def test_withdrawing_b_drops_c_only(self) -> None:
        result = await _invoke_jtms("texte synthetique", _context())
        entry = _premise_entry(result, "arg_2")
        assert entry is not None
        assert _fall_names(entry) == {_belief_name("arg_3")}

    async def test_d_stands_alone_and_never_falls(self) -> None:
        """D has no justification ever — there is nothing to lose."""
        result = await _invoke_jtms("texte synthetique", _context())
        for entry in result.get("counterfactual_withdrawals", []):
            assert _belief_name("arg_4") not in _fall_names(entry)
        assert result["beliefs"][_belief_name("arg_4")]["valid"] is True

    async def test_premises_tested_is_said(self) -> None:
        """Two premises carry dependents (A and B); the count travels."""
        result = await _invoke_jtms("texte synthetique", _context())
        assert result["counterfactual_premises_tested"] == 2

    async def test_records_carry_unit_ids_and_texts(self) -> None:
        """The render's label/persona lookups need ids, the prose needs text."""
        result = await _invoke_jtms("texte synthetique", _context())
        entry = _premise_entry(result, "arg_1")
        assert entry["premise_unit_id"] == "arg_1"
        assert A_TEXT[:66] in entry["text"]
        by_name = {f["name"]: f for f in entry["falls"]}
        assert by_name[_belief_name("arg_2")]["unit_id"] == "arg_2"
        assert B_TEXT[:66] in by_name[_belief_name("arg_2")]["text"]


class TestMutationControl:
    async def test_a_second_live_support_keeps_everything_standing(self) -> None:
        """D also supports B: withdrawing A then drops NEITHER B nor C —
        the pass measures justification structure, not reachability."""
        supports = [["arg_1", "arg_2"], ["arg_2", "arg_3"], ["arg_4", "arg_2"]]
        result = await _invoke_jtms("texte synthetique", _context(supports=supports))
        assert _premise_entry(result, "arg_1") is None, result[
            "counterfactual_withdrawals"
        ]
        # B's own entry still falls C (withdrawing B kills C's only rule).
        assert _premise_entry(result, "arg_2") is not None


# #3960 — a SUPPORTED premise's withdrawal. The pass forces the withdrawn
# premise False on the copy; arg_2 keeps its rule (arg_1 → arg_2), so the
# cascade runs through a False fact.
HALL_TEXT = "So the traders will need a temporary hall"
CHAIN_5 = UNITS + [("arg_5", HALL_TEXT)]
SUPPORTS_5 = [
    ["arg_1", "arg_2"],
    ["arg_2", "arg_3"],
    ["arg_3", "arg_4"],
    ["arg_4", "arg_5"],
]

# #3959 — the cascade arg_1 → arg_3 → arg_2: the alphabetically LAST belief
# falls first.
BENT_UNITS = [("arg_1", A_TEXT), ("arg_3", C_TEXT), ("arg_2", B_TEXT)]
BENT_SUPPORTS = [["arg_1", "arg_3"], ["arg_3", "arg_2"]]


def _fall_ids(entry: dict | None) -> list[str]:
    """The falls' unit ids, in the order the entry lists them."""
    if not entry:
        return []
    return [f.get("unit_id") for f in entry.get("falls", [])]


class TestASupportedPremiseCascadesToTheEnd:
    """#3960 — withdrawing a SUPPORTED premise drops the rest of its chain.

    A root's withdrawal always cascaded to the end. A supported premise
    keeps its rule, and a False fact used to stay in the least supported
    model: each dependant was re-derived True as soon as it was released, so
    the cascade stopped after one step and ``rest_stands`` was read on the
    truncated set. A False fact is OUT now (``jtms_core``, #3960).
    """

    async def test_withdrawing_the_second_drops_the_last_three(self) -> None:
        result = await _invoke_jtms(
            "texte synthetique", _context(units=CHAIN_5, supports=SUPPORTS_5)
        )
        entry = _premise_entry(result, "arg_2")
        assert entry is not None, result.get("counterfactual_withdrawals")
        assert _fall_ids(entry) == ["arg_3", "arg_4", "arg_5"], entry
        # arg_1 is premised on nothing: it stands, so the rest exists.
        assert entry["rest_stands"] is True, entry

    async def test_withdrawing_the_fourth_drops_the_fifth_only(self) -> None:
        result = await _invoke_jtms(
            "texte synthetique", _context(units=CHAIN_5, supports=SUPPORTS_5)
        )
        entry = _premise_entry(result, "arg_4")
        assert entry is not None, result.get("counterfactual_withdrawals")
        assert _fall_ids(entry) == ["arg_5"], entry

    async def test_the_root_still_drops_the_whole_chain(self) -> None:
        """A root has no rule to stay in the model by: unchanged."""
        result = await _invoke_jtms(
            "texte synthetique", _context(units=CHAIN_5, supports=SUPPORTS_5)
        )
        entry = _premise_entry(result, "arg_1")
        assert _fall_ids(entry) == ["arg_2", "arg_3", "arg_4", "arg_5"], entry

    async def test_the_sessions_own_labels_never_move(self) -> None:
        """The pass asks on a copy: every unit belief keeps its label and
        the retraction chain stays empty."""
        result = await _invoke_jtms(
            "texte synthetique", _context(units=CHAIN_5, supports=SUPPORTS_5)
        )
        for uid, text in CHAIN_5:
            name = f"{uid}:{text[:66]}"
            assert result["beliefs"][name]["valid"] is True, name
        assert result["retraction_chain"] == []


class TestTheFallsComeInCascadeOrder:
    """#3959 — the falls' order is the cascade's, not the alphabet's.

    The 4-unit fixture names its beliefs ``arg_2:…`` then ``arg_3:…``:
    alphabetical order and cascade order coincide there, so a producer that
    sorted the falls by name passed the witness. Here arg_3 stands on arg_1
    and arg_2 on arg_3: the alphabetically last belief falls FIRST.
    """

    async def test_the_alphabetically_last_belief_falls_first(self) -> None:
        result = await _invoke_jtms(
            "texte synthetique", _context(units=BENT_UNITS, supports=BENT_SUPPORTS)
        )
        entry = _premise_entry(result, "arg_1")
        assert entry is not None, result.get("counterfactual_withdrawals")
        assert _fall_ids(entry) == ["arg_3", "arg_2"], entry

    async def test_a_belief_follows_the_supports_it_stood_on(self) -> None:
        """The structural property, read off the entry: a fallen belief is
        never listed before a fallen belief it stood on."""
        result = await _invoke_jtms(
            "texte synthetique", _context(units=BENT_UNITS, supports=BENT_SUPPORTS)
        )
        fallen = _fall_ids(_premise_entry(result, "arg_1"))
        assert fallen, result.get("counterfactual_withdrawals")
        for rank, unit_id in enumerate(fallen):
            for source, target in BENT_SUPPORTS:
                if target == unit_id and source in fallen:
                    assert fallen.index(source) < rank, (source, target, fallen)


class TestPositiveControlAndSideEffects:
    async def test_a_fallacy_still_produces_todays_chain_entry(self) -> None:
        """The positive control: a fallacy on B retracts it exactly as before
        the counterfactual pass existed."""
        result = await _invoke_jtms("texte synthetique", _context(fallacy_on="arg_2"))
        triggers = [e.get("trigger") for e in result["retraction_chain"]]
        assert _belief_name("arg_2") in triggers

    async def test_the_counterfactual_adds_no_chain_entry(self) -> None:
        """No fallacy in the context → the session's chain stays empty: the
        copy's releases are questions, not retractions."""
        result = await _invoke_jtms("texte synthetique", _context())
        assert result["retraction_chain"] == []
        assert result["counterfactual_withdrawals"]  # the pass DID run

    async def test_a_fallacy_never_eligible_as_a_fall(self) -> None:
        """A belief the pipeline retracted (False) is not a withdrawal fall:
        only beliefs that HELD are asked about."""
        result = await _invoke_jtms("texte synthetique", _context(fallacy_on="arg_2"))
        for entry in result.get("counterfactual_withdrawals", []):
            assert _belief_name("arg_2") not in _fall_names(entry)


class TestTheFallacyRegime:
    """#3570 — the regime the panel meets most (7/7 retraction chains ride a
    fallacy): a withdrawal must not re-attribute the fallacy's own kills, and
    the bookkeeping beliefs of the retraction machinery never reach the state
    or the render.
    """

    async def test_a_fallacys_kill_is_not_reattributed(self) -> None:
        """arg_2 was killed by the fallacy; arg_3's only justification was
        ALREADY dead before any withdrawal. Withdrawing arg_1 must not claim
        arg_3's fall — nothing still stands on arg_1 that its withdrawal
        would drop, so the honest answer is no entry at all."""
        result = await _invoke_jtms("texte synthetique", _context(fallacy_on="arg_2"))
        for entry in result.get("counterfactual_withdrawals", []):
            assert _belief_name("arg_3") not in _fall_names(entry), entry
        assert result["counterfactual_withdrawals"] == []

    async def test_no_entry_or_fall_without_a_unit_id(self) -> None:
        """FALLACY:*, defeat:* and _CONTRADICTION_ are the retraction
        machinery's bookkeeping: never a premise, never a fall."""
        result = await _invoke_jtms("texte synthetique", _context(fallacy_on="arg_2"))
        entries = result.get("counterfactual_withdrawals", [])
        for entry in entries:
            assert entry["premise_unit_id"] is not None, entry
            for fall in entry["falls"]:
                assert fall["unit_id"] is not None, entry
        assert result["counterfactual_premises_tested"] == 1  # arg_1 only

    async def test_bookkeeping_never_reaches_the_render(self) -> None:
        """Through the real act3 projector: the machinery's names never ride
        the belief_maintenance sentence."""
        result = await _invoke_jtms("texte synthetique", _context(fallacy_on="arg_2"))
        state = types.SimpleNamespace(
            jtms_counterfactual_withdrawals=result["counterfactual_withdrawals"],
            strategic_read={"players": []},
            argument_provenance={},
        )
        evidence = build_act3_evidence(state)
        statements = [
            f.statement
            for f in evidence.structured_findings
            if f.capability == "belief_maintenance"
        ]
        for statement in statements:
            assert "FALLACY:" not in statement, statement
            assert "defeat:" not in statement, statement
            assert "_CONTRADICTION_" not in statement, statement


class TestTheRestHoldsClause:
    """#3570 minor — « le reste tient » is a claim, made only when a rest
    exists: on a 2-belief A→B network the falls take everything else, and
    the sentence must not claim an empty rest.
    """

    TWO_UNITS = [("arg_1", A_TEXT), ("arg_2", B_TEXT)]

    async def test_the_clause_is_not_claimed_when_nothing_else_stands(self) -> None:
        result = await _invoke_jtms(
            "texte synthetique",
            _context(supports=[["arg_1", "arg_2"]], units=list(self.TWO_UNITS)),
        )
        entry = _premise_entry(result, "arg_1")
        assert entry is not None, result.get("counterfactual_withdrawals")
        assert _fall_names(entry) == {_belief_name("arg_2")}
        # The producer records that no unit belief survives the withdrawal…
        assert entry["rest_stands"] is False, entry
        # …and the render claims no rest: the sentence ends at the fall.
        state = types.SimpleNamespace(
            jtms_counterfactual_withdrawals=result["counterfactual_withdrawals"],
            strategic_read={"players": []},
            argument_provenance={},
        )
        evidence = build_act3_evidence(state)
        statements = [
            f.statement
            for f in evidence.structured_findings
            if f.capability == "belief_maintenance"
        ]
        assert statements, "the finding itself must render"
        assert "le reste tient" not in statements[0], statements[0]
        assert B_TEXT[:60] in statements[0], statements[0]

    async def test_the_clause_stands_when_a_rest_exists(self) -> None:
        """The 4-unit fixture: D stands alone, so arg_1's entry keeps the
        clause (the pre-existing render test guards the sentence; this one
        guards the producer's flag)."""
        result = await _invoke_jtms("texte synthetique", _context())
        entry = _premise_entry(result, "arg_1")
        assert entry is not None
        assert entry["rest_stands"] is True, entry


class TestThePassCap:
    """#3570 minor — the pass is bounded: a growth of the upstream belief
    budget inherits the measured curve (200 beliefs = 28.67 s), so the
    candidates tested are capped and the cap is SAID, never silent.
    """

    async def test_the_cap_stops_the_pass_and_says_it(self, monkeypatch) -> None:
        from argumentation_analysis.orchestration import invoke_callables

        monkeypatch.setattr(invoke_callables, "_COUNTERFACTUAL_PREMISE_CAP", 1)
        result = await _invoke_jtms("texte synthetique", _context())
        assert result["counterfactual_premises_tested"] == 1
        assert result["counterfactual_premises_capped"] is True
        # arg_1's entry was found before the cap; arg_2 was never asked.
        assert _premise_entry(result, "arg_1") is not None
        assert _premise_entry(result, "arg_2") is None

    async def test_below_the_cap_nothing_is_said(self) -> None:
        """The fixture's 2 candidates sit far below the real cap: the flag
        is absent and the count is the true population (no false alarm —
        the #1622 idiom)."""
        result = await _invoke_jtms("texte synthetique", _context())
        assert result["counterfactual_premises_tested"] == 2
        assert "counterfactual_premises_capped" not in result


class TestCopyPrimitive:
    """The no-side-effect root: mutations on the copy never reach the original."""

    def _network(self) -> JTMS:
        net = JTMS()
        for name in ("a", "b", "c"):
            net.add_belief(name)
        net.add_justification(["a"], [], "b")
        net.add_justification(["b"], [], "c")
        net.set_belief_validity("a", True)
        net.set_belief_validity("b", True)
        net.set_belief_validity("c", True)
        return net

    def test_labels_unchanged_after_copy_mutation(self):
        net = self._network()
        before = {n: b.valid for n, b in net.beliefs.items()}
        net.enable_tracing()
        copy = net.copy()
        copy.set_belief_validity("a", False)
        copy.set_belief_validity("b", None)
        assert {n: b.valid for n, b in net.beliefs.items()} == before
        assert copy.beliefs["a"].valid is False
        assert copy.beliefs["b"].valid is None

    def test_copy_tracing_stays_off_and_trace_stays_empty(self):
        """A counterfactual is not a retraction: the copy never traces."""
        net = self._network()
        net.enable_tracing()
        copy = net.copy()
        copy.set_belief_validity("a", False)
        assert copy._tracing_enabled is False
        assert copy._retraction_trace == []
        assert net._retraction_trace == []

    def test_facts_travel_to_the_copy(self):
        net = self._network()
        copy = net.copy()
        assert copy._facts == net._facts
        assert {n: b.valid for n, b in copy.beliefs.items()} == {
            n: b.valid for n, b in net.beliefs.items()
        }


class TestTheRender:
    """Acte III carries the issue's sentence (through build_act3_evidence)."""

    def _state(
        self,
        withdrawals: list | None = None,
        players: list | None = None,
        provenance: dict | None = None,
    ) -> types.SimpleNamespace:
        if withdrawals is None:
            withdrawals = [
                {
                    "premise": _belief_name("arg_1"),
                    "premise_unit_id": "arg_1",
                    "text": A_TEXT,
                    "falls": [
                        {
                            "name": _belief_name("arg_2"),
                            "unit_id": "arg_2",
                            "text": B_TEXT,
                        },
                        {
                            "name": _belief_name("arg_3"),
                            "unit_id": "arg_3",
                            "text": C_TEXT,
                        },
                    ],
                }
            ]
        return types.SimpleNamespace(
            jtms_counterfactual_withdrawals=withdrawals,
            strategic_read={"players": players or []},
            argument_provenance=dict(
                provenance if provenance is not None else PROVENANCE
            ),
        )

    def _statement(self, state: types.SimpleNamespace) -> str:
        evidence = build_act3_evidence(state)
        for finding in evidence.structured_findings:
            if finding.capability == "belief_maintenance":
                return finding.statement
        return ""

    def test_the_sentence_names_texts_and_says_the_rest_holds(self):
        statement = self._statement(self._state())
        assert A_TEXT[:60] in statement, statement
        assert B_TEXT[:60] in statement, statement
        assert C_TEXT[:60] in statement, statement
        assert "seule justification" in statement, statement
        assert "le reste tient" in statement, statement

    def test_the_sentence_names_the_grounded_player(self):
        statement = self._statement(
            self._state(players=[DISTANT_PLAYER, GROUNDED_PLAYER])
        )
        assert "la marchande Ova" in statement, statement
        assert "Lum" not in statement, statement

    def test_no_player_names_no_player(self):
        statement = self._statement(self._state(players=[]))
        assert "repose sur cet appui" not in statement, statement

    def test_no_withdrawal_is_honest_absence(self):
        """Nothing falls → no belief_maintenance finding, no fabricated line."""
        state = self._state(withdrawals=[])
        assert self._statement(state) == ""
        state = types.SimpleNamespace()  # field absent (pre-#3547 states)
        assert self._statement(state) == ""

    def test_a_fall_without_text_is_skipped(self):
        withdrawals = [
            {
                "premise": _belief_name("arg_1"),
                "premise_unit_id": "arg_1",
                "text": A_TEXT,
                "falls": [{"name": _belief_name("arg_2"), "unit_id": "arg_2"}],
            }
        ]
        statement = self._statement(self._state(withdrawals=withdrawals))
        assert statement == ""


class TestTheEntriesCap:
    """Every measured withdrawal reaches the writer (2j reading, R1172).

    The measured panel states carry up to THREE withdrawals on one document
    (c14/c17 shapes). The projector borrowed the bipolar articulation cap
    (2 entries), so the third withdrawal never reached the prompt — silently:
    the state said three, the writer saw two. A dedicated cap sized on the
    measured shapes fixes the truncation; the cap keeps the block bounded
    beyond it.
    """

    # Disjoint premise/fall pairs (the falls of one entry are never the
    # premises of another, so a truncated entry removes BOTH its texts).
    E_TEXT = "The council's traffic study names the market's peak hours"
    F_TEXT = "So the square will need wider service roads"
    G_TEXT = "The bus line already stops two streets away"
    H_TEXT = "So delivery vans will keep using the back lane"

    @classmethod
    def _entry(cls, i: int, premise_text: str, fall_text: str):
        return {
            "premise": f"arg_9{i}:synthetic",
            "premise_unit_id": f"arg_9{i}",
            "text": premise_text,
            "falls": [
                {
                    "name": f"arg_9{i}f:synthetic",
                    "unit_id": f"arg_9{i}f",
                    "text": fall_text,
                }
            ],
        }

    @classmethod
    def _withdrawals(cls, n: int) -> list:
        pairs = [
            (A_TEXT, B_TEXT),
            (C_TEXT, D_TEXT),
            (cls.E_TEXT, cls.F_TEXT),
            (cls.G_TEXT, cls.H_TEXT),
        ]
        return [cls._entry(i, p, f) for i, (p, f) in enumerate(pairs[:n])]

    @classmethod
    def _state(cls, withdrawals: list) -> types.SimpleNamespace:
        return types.SimpleNamespace(
            jtms_counterfactual_withdrawals=withdrawals,
            strategic_read={"players": []},
            argument_provenance=dict(PROVENANCE),
        )

    @classmethod
    def _statement(cls, n: int) -> str:
        evidence = build_act3_evidence(cls._state(cls._withdrawals(n)))
        return next(
            f.statement
            for f in evidence.structured_findings
            if f.capability == "belief_maintenance"
        )

    def test_three_entries_all_reach_the_writer(self):
        """The measured 3-withdrawal shape: no entry silently truncated."""
        statement = self._statement(3)
        for text in (A_TEXT, C_TEXT, self.E_TEXT):
            assert text[:60] in statement, (text, statement)

    def test_the_third_entry_reaches_the_prompt(self):
        """The writer-facing surface carries it (presence block, verbatim)."""
        from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
            build_act3_prompt,
        )

        prompt = build_act3_prompt(
            build_act3_evidence(self._state(self._withdrawals(3)))
        )
        assert A_TEXT in prompt, "first entry missing"
        assert self.E_TEXT in prompt, "third entry missing from the prompt"

    def test_the_cap_keeps_the_block_bounded(self):
        """Beyond the cap the block stays bounded — the cap is honest, not
        infinite: a 4-entry state renders 3."""
        statement = self._statement(4)
        premises = (A_TEXT, C_TEXT, self.E_TEXT, self.G_TEXT)
        present = [t for t in premises if t[:60] in statement]
        assert len(present) == 3, (present, statement)
        # and the fall texts travel with their entries: the fourth entry's
        # fall is absent too.
        assert self.H_TEXT[:60] not in statement, statement
