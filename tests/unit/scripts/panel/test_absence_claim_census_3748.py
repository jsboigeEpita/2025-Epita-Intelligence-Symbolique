"""#3748 (slice 3) — the census of the absence sentences the acts write.

Every sentence here is invented: no corpus is read and no model is called.
"""

import json
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.panel import absence_claim_census_3748 as census  # noqa: E402


@pytest.mark.parametrize(
    "sentence, expected",
    [
        ("Le texte ne nomme pas le responsable.", "content"),
        ("Le discours affirme un chiffre sans source.", "support"),
        # No document word: the listed object anchors the claim.
        ("La formule arrive sans aucune liste.", "content"),
        # No document word: the denied naming anchors it.
        ("Le bénéficiaire n'est pas nommé.", "content"),
        # Our detector is named first, the document is the one that denies.
        (
            "Le détecteur le note sur un passage dont le texte ne donne aucune date.",
            "content",
        ),
        ("Le détecteur n'a identifié aucun procédé sur ce passage.", "analysis"),
        ("La lecture ne cite pas ce passage.", "analysis"),
        ("Aucune traduction modale n'explique ce passage.", "analysis"),
        ("Des pièces ajustées ne prouvent pas une intention.", "unanchored"),
        ("Un contre-argument objecte que le texte ne dit rien du coût.", "relayed"),
        ("Le texte soutient que le rival n'a jamais expliqué son vote.", "relayed"),
        ("La date n'est pas indiquée dans la métadonnée.", "metadata"),
        ("Ce point est non vérifié.", "caveat"),
    ],
)
def test_each_sentence_takes_one_class(sentence, expected):
    assert census.classify(sentence) == expected


@pytest.mark.parametrize(
    "sentence",
    [
        "Sans doute le texte vise-t-il un public large.",
        "Le texte ne cite que deux exemples.",
        "Le texte présente son propos avec méthode.",
        # The negation sits inside a quote of the document.
        "Le texte dit « nous ne reculerons pas » à la foule.",
        # « que » puts the negation in another proposition than the verb.
        "Le texte affirme que la relance ne tardera plus.",
    ],
)
def test_no_absence_is_read_where_none_is_stated(sentence):
    assert census.classify(sentence) is None


def test_a_sentence_written_in_three_documents_is_a_template():
    sentence = "Le texte ne donne aucune date."
    readings = [
        census.Reading("t", f"d{n}", f"doc{n}", [("act2_narrative", sentence)], 1, [])
        for n in range(census.TEMPLATE_DOCUMENTS)
    ]
    assert [row["class"] for row in census.census(readings)] == ["template"] * 3
    assert [row["class"] for row in census.census(readings[:2])] == ["content"] * 2


def test_a_claim_row_carries_the_entry_that_lists_what_it_says_is_missing():
    state = {
        "identified_arguments": {
            "a1": "Trois mesures : un tarif, une aide et un contrôle.",
        },
        "raw_text": "La foule est nombreuse ce soir.",
    }
    reading = census.Reading(
        "t",
        "d0",
        "doc0",
        [("act3_conclusion", "Le texte n'énumère pas les réformes.")],
        1,
        census.record_entries(state),
    )
    (row,) = census.census([reading])
    listed = [c for c in row["candidates"] if c["lists"]]
    assert [c["where"] for c in listed] == ["identified_arguments/a1"]


def test_headings_and_table_rules_are_not_sentences():
    act = "## Titre sans verbe\n\n|---|---|\n- Le texte ne date rien. Il conclut.\n"
    assert census.act_sentences(act) == ["Le texte ne date rien.", "Il conclut."]


def _write_state(directory, doc, act_text):
    directory.mkdir(parents=True, exist_ok=True)
    state = {"act2_narrative": act_text, "raw_text": "Une phrase de la source."}
    (directory / f"state_full_{doc}.json").write_text(
        json.dumps({"state": state}, ensure_ascii=False), encoding="utf-8"
    )


def test_the_report_prints_counts_and_keeps_the_sentences_in_the_rows_file(
    tmp_path, capsys
):
    states = tmp_path / "cycle_a" / "states"
    _write_state(states, "doc0", "Le texte ne nomme pas le bénéficiaire du fonds.")
    rows = tmp_path / "rows.jsonl"

    assert census.main([str(states), "--rows-out", str(rows)]) == census.EXIT_OK

    printed = capsys.readouterr().out
    assert "bénéficiaire" not in printed
    assert "cycle_a: states=1 act_texts=1 sentences=1" in printed
    assert "claims=1 (act1_framing=0, act2_narrative=1, act3_conclusion=0)" in printed
    (row,) = [json.loads(line) for line in rows.read_text("utf-8").splitlines()]
    assert (row["tag"], row["label"], row["class"]) == ("cycle_a", "s0", "content")


def test_a_directory_without_a_state_is_no_measure_not_a_zero(tmp_path, capsys):
    empty = tmp_path / "states"
    empty.mkdir()
    rows = tmp_path / "rows.jsonl"

    code = census.main([str(empty), "--rows-out", str(rows)])

    assert code == census.EXIT_NO_MEASURE
    assert "not a zero" in capsys.readouterr().out
    assert not rows.exists()


def test_a_rows_file_git_would_track_is_refused(tmp_path, capsys):
    states = tmp_path / "states"
    _write_state(states, "doc0", "Le texte ne nomme personne.")
    tracked = ROOT / "scripts" / "panel" / "absence_rows.jsonl"

    code = census.main([str(states), "--rows-out", str(tracked)])

    assert code == census.EXIT_NO_MEASURE
    assert "refused" in capsys.readouterr().out
    assert not tracked.exists()
