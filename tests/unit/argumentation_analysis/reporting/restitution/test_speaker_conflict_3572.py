"""#3572 — a recorded speaker the text contradicts: the record keeps BOTH voices.

Panel cycle c26 keeps one severe M2, on one document, in Act II. The act
writes, verbatim, the sentence the naming rule reserves for an UNDOCUMENTED
speaker (« la métadonnée n'enregistre pas de locuteur et la lecture n'en
identifie aucun »), while the record it receives is documented. On that
document the corpus metadata records one name, and the stakes extractor's
``speaker`` stakeholder — its reading of a text whose own line tags say the
same — another. ``build_speaker_record`` kept the documented name and dropped
the other: the writer held one name the text never uses, and resolved the
conflict itself, into the absent case.

The fix is in the record and in the naming contract, never in a line telling
the writer to trust the metadata (#3572, State of 12/12):

- the record carries every producer's voice with its provenance — a
  documented one still beats an inferred one, it no longer erases it;
- the line every act quotes names both, each with its own tag;
- the naming rule is a function of the record: the absent case's sentence
  reaches the writer only when the record is absent, and a line carrying two
  voices has its own branch.

Every assertion is made on the prompt strings the three acts are built from
— the test touches no attribute the fix introduces, so a reverted production
fails on the behaviour. The absent record's contract is pinned byte for byte:
the subtraction must not move it. Synthetic opaque values only (no corpus
token).
"""

from types import SimpleNamespace

from argumentation_analysis.reporting.restitution.act1_framing_plugin import (
    build_act1_evidence,
    build_act1_prompt,
)
from argumentation_analysis.reporting.restitution.act2_narrative_plugin import (
    build_act2_evidence,
    build_act2_prompt,
)
from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
    build_act3_evidence,
    build_act3_prompt,
)
from argumentation_analysis.reporting.restitution.speaker_record import (
    SPEAKER_NAMING_RULE,
)

# The two voices of the witness: the corpus records one, the text's reading
# names the other. Names chosen so no test can pass on a substring of the
# other.
_RECORDED = "Interprete_enregistre_A"
_READ = "Personnage_infere_B"

_ABSENT_SENTENCE = (
    "la métadonnée n'enregistre pas de locuteur et la lecture n'en identifie aucun"
)
_TWO_NAMES = "DEUX NOMS"

_SPEAKER_READING = [
    {"name": _READ, "role": "speaker", "stance": "pour"},
]


def _state(metadata=None, stakeholders=None, raw_text=""):
    state = SimpleNamespace()
    state.source_metadata = dict(metadata or {})
    state.stakes_and_stakeholders = {
        "stakes": [],
        "stakeholders": stakeholders or [],
        "rhetorical_register": "",
        "discursive_arena": "",
    }
    state.raw_text = raw_text
    state.deanonymized = True
    return state


def _witness_state():
    """Metadata speaker ≠ ``speaker`` stakeholder ≠ the text's line tags."""
    return _state(
        metadata={"speaker": _RECORDED},
        stakeholders=_SPEAKER_READING,
        raw_text=(
            "[Stage direction.]\n\n"
            f"{_READ.upper()} : réplique synthétique du personnage, assez "
            "longue pour être une ligne de texte.\n"
        ),
    )


def _prompts(state):
    return (
        build_act1_prompt(build_act1_evidence(state)),
        build_act2_prompt(build_act2_evidence(state)),
        build_act3_prompt(build_act3_evidence(state)),
    )


def _speaker_line(prompt: str) -> str:
    """The ONE line the formatter renders (``Locuteur : …``), not the rule."""
    lines = [
        line.strip()
        for line in prompt.splitlines()
        if line.strip().startswith("Locuteur :")
    ]
    assert len(lines) == 1, f"the act renders {len(lines)} speaker lines"
    return lines[0]


# --------------------------------------------------------------------------
# the witness — born red on `main`
# --------------------------------------------------------------------------


def test_the_conflict_line_names_both_voices_each_with_its_provenance():
    """The record no longer erases the voice the text's reading names: the
    line every act quotes carries the documented name AND the read one, each
    with its own tag — a documented speaker still beats an inferred one, it
    no longer replaces it."""
    for act, prompt in zip(("I", "II", "III"), _prompts(_witness_state())):
        line = _speaker_line(prompt)
        assert _RECORDED in line, f"Act {act}: the recorded voice left the line"
        assert _READ in line, (
            f"Act {act}: the line holds one voice — the writer was left to "
            "resolve the conflict itself"
        )
        assert (
            "(provenance : métadonnée enregistrée" in line
        ), f"Act {act}: the recorded voice lost its tag"
        assert (
            "INFÉRÉE du texte" in line
        ), f"Act {act}: the read voice is not labelled as the inference it is"
        assert _TWO_NAMES in line, (
            f"Act {act}: the line does not say there are two voices — the "
            "rule's conflict branch has nothing to bind to"
        )


def test_the_conflict_line_never_says_the_speaker_is_undocumented():
    """A documented record — even a contradicted one — is not the absent
    case: the line must not carry the absent wording."""
    for act, prompt in zip(("I", "II", "III"), _prompts(_witness_state())):
        line = _speaker_line(prompt)
        assert (
            "non documenté" not in line
        ), f"Act {act}: the line calls a recorded speaker undocumented"


def test_the_absent_sentence_never_reaches_a_documented_writer():
    """The sentence the c26 act wrote is handed to the writer by the naming
    rule's absent branch. On a documented record that branch is dead text the
    writer can copy: it leaves the prompt. The writer of a recorded speaker —
    contradicted or not — never receives the sentence."""
    documented = _state(metadata={"speaker": _RECORDED})
    for case, state in (
        ("a conflict", _witness_state()),
        ("a lone recorded speaker", documented),
    ):
        for act, prompt in zip(("I", "II", "III"), _prompts(state)):
            assert _ABSENT_SENTENCE not in prompt, (
                f"{case} / Act {act}: the absent-case sentence reaches a "
                "writer whose record is documented"
            )


def test_the_conflict_has_its_branch_in_the_naming_rule():
    """A naming rule with a branch for the conflict — the fix the issue
    names. The branch binds the writer to BOTH voices; without it the record
    carries two names and nothing says what to do with them."""
    for act, prompt in zip(("I", "II", "III"), _prompts(_witness_state())):
        assert _TWO_NAMES in prompt, f"Act {act}: the rule has no conflict branch"
        branch = prompt[prompt.index("- LE LOCUTEUR SE NOMME UNIQUEMENT") :]
        branch = branch[: branch.index("\n- ") if "\n- " in branch else len(branch)]
        assert (
            "nomme-les TOUS" in branch
        ), f"Act {act}: the conflict branch does not bind the writer to both voices"


def test_the_three_acts_quote_the_same_conflict_line():
    """One record, one formatter: the three prompts cannot tell the reader
    two different stories about who speaks."""
    lines = {_speaker_line(prompt) for prompt in _prompts(_witness_state())}
    assert len(lines) == 1, f"the acts disagree on the speaker line: {lines}"


# --------------------------------------------------------------------------
# what the fix must not move
# --------------------------------------------------------------------------


def test_the_absent_record_keeps_its_contract_byte_for_byte():
    """The absent case is the one case the sentence is written for. Its
    contract — the constant — is unchanged, and still reaches the three acts
    with the reader-facing sentence."""
    assert SPEAKER_NAMING_RULE == (
        "- LE LOCUTEUR SE NOMME UNIQUEMENT D'APRÈS LA LIGNE LOCUTEUR ci-dessus :\n"
        "  un nom sans autre mention → nomme-le, sans dire d'où vient ce nom ;\n"
        "  « INFÉRÉE du texte » → nomme-le en disant l'inférence (« le texte\n"
        "  présente le locuteur comme … », avec la prudence deux-voix de la\n"
        "  ligne) ; « non documenté » → n'invente aucun nom et écris au lecteur, tel quel :\n"
        "  « la métadonnée n'enregistre pas de locuteur et la lecture n'en identifie aucun »\n"
        "  — la phrase dit ce qui a été mesuré, jamais ce que la source documente.\n"
        "  Le lecteur reçoit cette phrase — jamais la règle qui la produit."
    ), "the absent record's contract moved"
    for act, prompt in zip(("I", "II", "III"), _prompts(_state())):
        assert "non documenté" in _speaker_line(
            prompt
        ), f"Act {act}: the absence is unsaid"
        assert (
            _ABSENT_SENTENCE in prompt
        ), f"Act {act}: the absent record no longer hands the writer its sentence"


def test_a_reading_that_agrees_with_the_record_is_no_conflict():
    """Non-vacuity of the conflict: when the extractor reads the same name
    the metadata records, there is one voice and no conflict branch."""
    agreeing = _state(
        metadata={"speaker": _RECORDED},
        stakeholders=[{"name": _RECORDED, "role": "speaker", "stance": "pour"}],
    )
    for act, prompt in zip(("I", "II", "III"), _prompts(agreeing)):
        line = _speaker_line(prompt)
        assert _RECORDED in line
        assert _TWO_NAMES not in line, f"Act {act}: an agreement is called a conflict"
        assert (
            _TWO_NAMES not in prompt
        ), f"Act {act}: the conflict branch has no line to bind"


def test_the_documented_speaker_still_beats_the_inference():
    """#3082's contract, untouched: the documented name is the record's
    value — the read one travels beside it, never in its place."""
    for act, prompt in zip(("I", "II", "III"), _prompts(_witness_state())):
        assert (
            f"Locuteur : {_READ}" not in prompt
        ), f"Act {act}: the inference took the recorded speaker's place"
        assert _speaker_line(prompt).startswith(
            f"Locuteur : {_RECORDED} "
        ), f"Act {act}: the recorded speaker is no longer the record's value"


def test_an_inference_with_a_second_read_name_carries_both_too():
    """No metadata, two readings: the first is the record, the second is not
    dropped — the writer is told the reading itself hesitates."""
    two_readings = _state(
        stakeholders=_SPEAKER_READING
        + [{"name": _RECORDED, "role": "speaker", "stance": "contre"}]
    )
    for act, prompt in zip(("I", "II", "III"), _prompts(two_readings)):
        line = _speaker_line(prompt)
        assert (
            _READ in line and _RECORDED in line
        ), f"Act {act}: a read voice was dropped"
        assert _TWO_NAMES in line


def test_two_designations_of_one_speaker_are_not_a_conflict():
    """The corpus records a short designation, the extractor the full name —
    measured on several documents of the recorded c25/c26 states before this
    guard. One person, two designations: an agreement called a conflict
    would hand the reader one speaker as two."""
    nested = _state(
        metadata={"speaker": "Nom_de_famille_A"},
        stakeholders=[
            {"name": "Prenom Nom_de_famille_A", "role": "speaker", "stance": "pour"}
        ],
    )
    for act, prompt in zip(("I", "II", "III"), _prompts(nested)):
        line = _speaker_line(prompt)
        assert "Nom_de_famille_A" in line
        assert (
            _TWO_NAMES not in line
        ), f"Act {act}: one speaker in two registers is called a conflict"


def test_several_read_names_are_listed_once_each():
    """The reading may name several people — measured: six, on the c25 state
    of one document. The line lists them, once each, in one clause."""
    several = _state(
        metadata={"speaker": _RECORDED},
        stakeholders=[
            {"name": f"Voix_{index}", "role": "speaker", "stance": "pour"}
            for index in range(4)
        ],
    )
    for act, prompt in zip(("I", "II", "III"), _prompts(several)):
        line = _speaker_line(prompt)
        for index in range(4):
            assert f"Voix_{index}" in line, f"Act {act}: a read name was dropped"
        assert (
            line.count("la lecture du texte en nomme") == 1
        ), f"Act {act}: the clause repeats itself per name"


def test_a_name_that_shares_no_word_is_never_one_voice():
    """The opposite error is not possible: two names that share no word are
    never read as one speaker."""
    distinct = _state(
        metadata={"speaker": "Alpha_Beta"},
        stakeholders=[{"name": "Gamma_Delta", "role": "speaker", "stance": "pour"}],
    )
    for act, prompt in zip(("I", "II", "III"), _prompts(distinct)):
        assert _TWO_NAMES in _speaker_line(prompt)
