"""#3989 — the reader: where an arena names a place, and what the document holds.

The module's own unit tests. They live apart from the behavioural witnesses
(``test_arena_place_confrontation_3989``) because a new module is red on main
by its import alone: that red says nothing about the behaviour, and the
behaviour's red is measured there.

Every name is invented. The reader has no gazetteer: a place is read through
a CONSTRUCTION (a preposition, a bare apposition), never through a list of
places — so a place the corpus has never seen is caught the same way.
"""

from argumentation_analysis.agents.core.context.arena_place import (
    ARENA_PLACE_CHECK_KEY,
    PLACE_CONFIRMED,
    PLACE_CONTRADICTED,
    apply_place_check,
    confront_arena_place,
    confronted_stakeholders,
    confronted_strategic_read,
    is_audience,
    read_arena_places,
)

_DOCUMENT = (
    "J'ai débattu cette question dans cette belle ville de Clairbourg, et "
    "les citoyens de Clairbourg m'ont écouté ; j'y reviendrai demain."
)


def test_the_statuses_are_the_ones_the_state_carries():
    """The behavioural witnesses compare the state's record against these
    literals: a rename breaks this test, not the behaviour."""
    assert PLACE_CONFIRMED == "confirmed"
    assert PLACE_CONTRADICTED == "contradicted"
    assert ARENA_PLACE_CHECK_KEY == "arena_place_check"


def test_the_reader_reads_the_venue_positions():
    """The constructions the recorded arena values use."""
    assert read_arena_places("campaign debate, public rally in Montreval") == [
        "Montreval"
    ]
    assert read_arena_places("Senate campaign debate, Clairbourg, Viennois (1858)") == [
        "Clairbourg",
        "Viennois",
    ]
    assert read_arena_places(
        "General Assembly plenary address (81st session, Port-Réal)"
    ) == ["Port-Réal"]
    assert read_arena_places(
        "official statement or speech by state leadership (Palais) on relations"
    ) == ["Palais"]
    assert read_arena_places(
        "radio broadcast from Rivelotte (RFI), the Appeal of 18 June 1940"
    ) == ["Rivelotte"]


def test_the_reader_reads_nothing_where_there_is_no_place():
    """A run that runs on (« Chamber of Deputies ») is not a venue position,
    and a month in a list is not a place."""
    assert read_arena_places("campaign debate") == []
    assert (
        read_arena_places(
            "parliamentary debate (Chamber of Deputies statement on an evacuation, "
            "June 1940)"
        )
        == []
    )


def test_an_abbreviation_is_not_a_place():
    """``RFI`` names an organisation: the run holds no name token."""
    assert read_arena_places("radio broadcast from Rivelotte (RFI)") == ["Rivelotte"]


def test_the_check_contradicts_a_place_the_document_does_not_hold():
    check = confront_arena_place(
        _DOCUMENT, "campaign debate, public rally in Montreval"
    )
    assert check is not None
    assert check.status == PLACE_CONTRADICTED
    assert check.places == ("Montreval",)
    assert check.document_place == "Clairbourg"
    assert "Clairbourg" in check.document_quote
    assert check.document_offset >= 0


def test_the_check_confirms_a_place_the_document_holds():
    check = confront_arena_place(
        _DOCUMENT, "campaign debate, public rally in Clairbourg"
    )
    assert check is not None
    assert check.status == PLACE_CONFIRMED
    assert check.places == ()
    assert check.contained == ("Clairbourg",)


def test_the_check_does_not_run_without_a_venue_in_the_document():
    """The document must state its own venue: a document that says nothing
    about where it was given changes nothing."""
    assert confront_arena_place("A plain sentence.", "rally in Montreval") is None


def test_the_check_does_not_run_without_a_place_in_the_arena():
    assert confront_arena_place(_DOCUMENT, "campaign debate") is None


def test_a_run_is_held_by_any_of_its_tokens():
    """Containment is the test the issue states: a run whose second token is
    in the document is held, even when its first is not."""
    check = confront_arena_place(
        _DOCUMENT + " J'y ai parlé du Viennois et de ses villes.",
        "campaign debate, public rally in Montreval Viennois",
    )
    assert check is not None
    assert check.status == PLACE_CONFIRMED


def test_the_diacritics_are_folded():
    """``Montréal`` meets ``Montreal``."""
    check = confront_arena_place(
        "J'ai parlé ici à Montreal de nos Remedies.", "rally in Montréal"
    )
    assert check is not None
    assert check.status == PLACE_CONFIRMED


def test_the_substitution_states_the_document_s_place():
    check = confront_arena_place(
        _DOCUMENT, "campaign debate, public rally in Montreval"
    )
    assert check is not None
    assert (
        apply_place_check("public rally in Montreval", check)
        == "public rally in Clairbourg"
    )
    assert apply_place_check("une promesse Montrevalienne", check) == (
        "une promesse Montrevalienne"
    )
    assert apply_place_check("public rally in Montreval", None) == (
        "public rally in Montreval"
    )


def test_the_audience_is_told_from_the_other_parties():
    assert is_audience({"name": "Montreval audience", "role": "audience"})
    assert is_audience({"name": "Auditoire de Montreval", "role": "public"})
    assert not is_audience({"name": "Montreval Tribune", "role": "institution"})


def test_the_stakeholders_are_corrected_without_touching_the_state():
    stakes = {
        "stakeholders": [
            {"name": "Montreval audience", "role": "audience", "stance": "ambivalent"},
            {"name": "Montreval Tribune", "role": "institution", "stance": "neutre"},
        ]
    }
    check = confront_arena_place(
        _DOCUMENT, "campaign debate, public rally in Montreval"
    )
    corrected = confronted_stakeholders(stakes, check)
    assert corrected[0]["name"] == "Clairbourg audience"
    assert corrected[1]["name"] == "Montreval Tribune"
    assert stakes["stakeholders"][0]["name"] == "Montreval audience"


def test_the_strategic_read_is_corrected_without_touching_the_state():
    read = {
        "players": [
            {
                "name": "Auditoire de Montreval",
                "role": "public électoral",
                "quote": "le texte dit : Montreval",
            }
        ],
        "reading": "L'orateur compte sur l'auditoire de Montreval.",
        "options": ["Gagner Montreval"],
    }
    check = confront_arena_place(
        _DOCUMENT, "campaign debate, public rally in Montreval"
    )
    corrected = confronted_strategic_read(read, check)
    assert corrected["players"][0]["name"] == "Auditoire de Clairbourg"
    assert corrected["reading"].endswith("l'auditoire de Clairbourg.")
    assert corrected["options"] == ["Gagner Clairbourg"]
    assert corrected["players"][0]["quote"] == "le texte dit : Montreval"
    assert read["players"][0]["name"] == "Auditoire de Montreval"
