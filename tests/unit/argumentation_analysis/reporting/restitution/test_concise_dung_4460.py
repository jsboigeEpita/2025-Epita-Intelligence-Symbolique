"""Distinct Dung answers share a section without losing citable references."""

from argumentation_analysis.reporting.restitution.appendix import (
    _dung_machinery_section,
)
from argumentation_analysis.reporting.restitution.dung_reader import (
    citable_appendix_refs,
)


def framework(label, accepted, attacks=None):
    return {
        "name": "verification_" + label,
        "arguments": ["arg_1", "arg_2"],
        "attacks": attacks or [],
        "extensions": {"extensions": [accepted]},
    }


def test_no_attack_graph_explains_admissibility_without_inventing_solver_result():
    fw = framework("admissible", ["arg_1"])
    fw["extensions"] = {}
    state = {"dung_frameworks": {"one": fw}}
    text = "\n".join(_dung_machinery_section(state, include_full=False))
    assert "tout ensemble de ses arguments" in text
    assert "résultat enregistré non décodable" in text
    fw.pop("attacks")
    text = "\n".join(_dung_machinery_section(state, include_full=False))
    assert "tout ensemble de ses arguments" not in text
    assert "forme non décodable" in text


def test_equal_answers_group_and_keep_all_citable_labels():
    state = {
        "identified_arguments": {
            "arg_1": {"text": "First invented argument"},
            "arg_2": {"text": "Second invented argument"},
        },
        "dung_frameworks": {
            "one": framework("grounded", ["arg_1", "arg_2"]),
            "two": framework("preferred", ["arg_1", "arg_2"]),
            "three": framework("stable", ["arg_1"], [["arg_1", "arg_2"]]),
        },
    }
    text = "\n".join(_dung_machinery_section(state, include_full=False))
    assert text.count("#### ") == 2
    for ref in citable_appendix_refs(state):
        assert ref in text
    assert "arg_1" not in text and "arg_2" not in text
    assert "2 arguments du graphe sont acceptés" in text
    assert "Rien n'attaque" in text
    assert "First invented argument" in text and "Second invented argument" in text


def test_graph_words_and_attacks_are_printed_once_across_distinct_answers():
    edges = [["arg_1", "arg_2"]]
    state = {
        "identified_arguments": {"arg_1": "First invented", "arg_2": "Second invented"},
        "dung_frameworks": {
            "one": framework("grounded", ["arg_1"], edges),
            "two": framework("stable", ["arg_2"], edges),
        },
    }
    text = "\n".join(_dung_machinery_section(state, include_full=False))
    assert text.count("First invented") == text.count("Second invented") == 1
    assert text.count("arêtes d'attaque") == 1
    assert "passage 1 → passage 2" in text
    assert text.count("- graphe 1\n") == 2
    assert "arguments acceptés : passage 1" in text
    assert "arguments acceptés : passage 2" in text


def test_different_graph_edges_and_missing_text_remain_associated():
    state = {
        "identified_arguments": {"arg_1": "First invented"},
        "dung_frameworks": {
            "one": framework("grounded", ["arg_1"], [["arg_1", "arg_2"]]),
            "two": framework("stable", ["arg_2"], [["arg_2", "arg_1"]]),
        },
    }
    text = "\n".join(_dung_machinery_section(state, include_full=False))
    assert "graphe 1 — passage 1 → passage 2 (texte non retrouvé)" in text
    assert "graphe 2 — passage 2 (texte non retrouvé) → passage 1" in text
    assert text.count("- graphe 1\n") == text.count("- graphe 2\n") == 1
    assert "arguments acceptés : passage 2 (texte non retrouvé)" in text


def test_distinct_extensions_with_same_union_are_not_merged():
    first = framework("grounded", ["arg_1", "arg_2"])
    second = framework("preferred", ["arg_1"])
    second["extensions"] = {"extensions": [["arg_1"], ["arg_2"]]}
    state = {
        "identified_arguments": {"arg_1": "First", "arg_2": "Second"},
        "dung_frameworks": {"one": first, "two": second},
    }
    text = "\n".join(_dung_machinery_section(state, include_full=False))
    assert text.count("#### ") == 2
    assert "plusieurs extensions distinctes" in text
    assert "passage 1 : « First »" in text
    assert "passage 2 : « Second »" in text
    assert "  - passages 1\n" in text
    assert "  - passages 2\n" in text


def test_keyed_semantics_preserves_distinct_extensions():
    first = framework("grounded", ["arg_1", "arg_2"])
    second = framework("preferred", ["arg_1"])
    second["extensions"] = {"preferred": [["arg_1"], ["arg_2"]]}
    state = {
        "identified_arguments": {"arg_1": "First", "arg_2": "Second"},
        "dung_frameworks": {"one": first, "two": second},
    }
    text = "\n".join(_dung_machinery_section(state, include_full=False))
    assert text.count("#### ") == 2
    assert "passage 1 : « First »" in text
    assert "passage 2 : « Second »" in text
    assert "  - passages 1\n" in text
    assert "  - passages 2\n" in text


def test_argument_text_cannot_inject_markup():
    state = {
        "identified_arguments": {"arg_1": {"text": "<script>invented</script>"}},
        "dung_frameworks": {"one": framework("grounded", ["arg_1"])},
    }
    text = "\n".join(_dung_machinery_section(state, include_full=False))
    assert "<script>" not in text
    assert "&lt;script&gt;" in text


def test_malformed_graph_collections_do_not_crash():
    fw = framework("grounded", ["arg_2", "arg_1"])
    fw["arguments"] = 42
    fw["attacks"] = 17
    state = {"dung_frameworks": {"one": fw}}
    assert _dung_machinery_section(state, include_full=False)


def test_different_graphs_are_not_merged_just_for_an_equal_answer():
    state = {
        "dung_frameworks": {
            "one": framework("grounded", ["arg_1"]),
            "two": framework("stable", ["arg_1"], [["arg_1", "arg_2"]]),
        }
    }
    assert (
        len(
            [
                line
                for line in _dung_machinery_section(state, include_full=False)
                if line.startswith("#### ")
            ]
        )
        == 2
    )
