# -*- coding: utf-8 -*-
"""#3754 — the unit extractor asks the table, and no field defines by hand.

#3747 gave the per-unit fallacy walk the ONE definition (#3429's table). Two
kinds of surface stayed out of that PR, both older than it:

* the fact extractor — the producer of a UNIT's author
  (``argument_provenance``), the field the fallacy records are read against —
  asked two values in its own English words and spelled
  ``"move_author": "speaker|reported"`` after #3390 made the vocabulary four;
* definitions of the field scattered in descriptions: two ``Field``
  descriptions of ``identification_models``, their French twins on the
  informal module's own ``IdentifiedFallacy`` (which the issue's English
  census missed), a dataclass field comment and its twin, two docstrings —
  each carrying the reading #3429 retired (« the text reports/denounces
  another party's move ») and the label example « opponent » #3429 assigns to
  the speaker.

The repair is not a second definition. A ``Field`` description READS the
table at import; a comment or a docstring POINTS at it. The extractor reads
the values' sentences only: its door (``add_argument``) holds no
``move_author_label``, so the clause's label rule would name a key nothing
stores.

The extractor's menu change IS a behaviour change: how many units would carry
``character`` or ``audience`` is the paid run's to say, and it is not
measured here (the recorded cycles carry no such fallacy record). The tests
are LOAD-BEARING (#1097): the captured system prompt is asserted, never a
re-rendered copy, and the descriptions are read off the real models. The
census is BY CLASS — every class-level field named
``move_author``/``move_author_label`` of the tracked package — not by a file
list a new copy could slip past. Born red on #3747's head, where the
two-value ask and the hand definitions are in place.

Privacy: no document and no source name here. Deterministic: no JVM, no LLM,
no network.
"""

import ast
import inspect
import re
from pathlib import Path
from typing import NamedTuple

import pytest

from tests.support.tree_walk import iter_tracked_files

_ROOT = Path(__file__).resolve().parents[4]
_PACKAGE = _ROOT / "argumentation_analysis"

#: What each value covers, as the table spells it (#3429's discriminators
#: included: an ascription made to attack is the speaker's move).
_DISCRIMINATORS = (
    "l'attribution est son geste, pas une parole rapportée",
    "réellement tenues par un tiers",
    "un personnage de fiction commet le geste",
    "une interjection du public, pas le fait du locuteur",
)

#: The reading #3429 retired and the label example it retired with, flattened
#: the way ``_flatten`` flattens a source segment: a sentence split over two
#: comment lines or two string literals is still that sentence.
_RETIRED_FLAT = (
    "reports or denounces",
    "reports denounces",
    "rapporte ou dénonce",
    "e g opponent",
    "par exemple opponent",
)

_TWO_VALUE_MENUS = ('"speaker|reported"', "'speaker|reported'")
#: #3741 — the closed vocabulary gained ``editorial`` (the apparatus of the
#: text); the extractor reads the menu off ``move_author_values()``, so this
#: pin follows the table rather than freezing a count.
_CLOSED_MENU = "speaker|reported|character|audience|editorial"
_SCHEMA_MENU = f'"move_author": "{_CLOSED_MENU}"}}], '

#: A ``Field`` description reads the table through one of these. The label
#: rule is a separate builder so the label's own description reads it alone.
_READS = {
    "move_author": (
        "move_author_value_definitions_fr",
        "move_author_definitions_fr",
    ),
    "move_author_label": (
        "move_author_label_rule_fr",
        "move_author_definitions_fr",
    ),
}
_BUILDERS = frozenset(name for names in _READS.values() for name in names)

#: The census read at least these — a move or a rename must be re-read here,
#: never silently leave the population.
_KNOWN_FIELDS = {
    (
        "argumentation_analysis/plugins/identification_models.py",
        "IdentifiedFallacy",
        "move_author",
    ),
    (
        "argumentation_analysis/plugins/identification_models.py",
        "IdentifiedFallacy",
        "move_author_label",
    ),
    (
        "argumentation_analysis/agents/core/informal/informal_definitions.py",
        "IdentifiedFallacy",
        "move_author",
    ),
    (
        "argumentation_analysis/agents/core/informal/informal_definitions.py",
        "IdentifiedFallacy",
        "move_author_label",
    ),
    (
        "argumentation_analysis/agents/core/synthesis/deep_synthesis_models.py",
        "FallacyDiagnosis",
        "move_author",
    ),
    (
        "argumentation_analysis/agents/core/synthesis/deep_synthesis_models.py",
        "FallacyDiagnosis",
        "move_author_label",
    ),
    (
        "argumentation_analysis/reporting/restitution/act2_narrative_plugin.py",
        "FallacyEvidence",
        "move_author",
    ),
    (
        "argumentation_analysis/reporting/restitution/act2_narrative_plugin.py",
        "FallacyEvidence",
        "move_author_label",
    ),
}


class _Field(NamedTuple):
    relative: str
    class_name: str
    name: str
    is_field: bool
    #: The table's builders the value expression CALLS, read off the AST: a
    #: comment that names one — even inside the parentheses — is not a node,
    #: and does not pass for a call of it.
    reads: frozenset[str]
    #: The statement plus the comment block directly above it: a dataclass
    #: field carries its definition in that block.
    segment: str


def _flatten(segment: str) -> str:
    """Letters, digits and the menu's pipe, everything else one space (#3754)."""
    return re.sub(r"[^A-Za-zÀ-ÿ0-9|]+", " ", segment).lower()


def _targets(statement: ast.stmt) -> list[str]:
    if isinstance(statement, ast.AnnAssign) and isinstance(statement.target, ast.Name):
        return [statement.target.id]
    if isinstance(statement, ast.Assign):
        return [t.id for t in statement.targets if isinstance(t, ast.Name)]
    return []


def _is_field(value: object) -> bool:
    return (
        isinstance(value, ast.Call)
        and isinstance(value.func, ast.Name)
        and value.func.id == "Field"
    )


def _builders_called(value: object) -> frozenset[str]:
    if not isinstance(value, ast.AST):
        return frozenset()
    return frozenset(
        node.func.id
        for node in ast.walk(value)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id in _BUILDERS
    )


def _segment(lines: list[str], statement: ast.stmt) -> str:
    """The statement and the comment block directly above it."""
    start = statement.lineno
    while start >= 2 and lines[start - 2].lstrip().startswith("#"):
        start -= 1
    return "\n".join(lines[start - 1 : statement.end_lineno])


def _field_statements():
    """Every class-level field named ``move_author``/``move_author_label``."""
    for path in sorted(iter_tracked_files(_PACKAGE)):
        source = path.read_text(encoding="utf-8-sig")
        if "move_author" not in source:
            continue
        tree = ast.parse(source, filename=str(path))
        lines = source.splitlines()
        for node in ast.walk(tree):
            if not isinstance(node, ast.ClassDef):
                continue
            for statement in node.body:
                for name in _targets(statement):
                    if name not in _READS:
                        continue
                    yield _Field(
                        path.relative_to(_ROOT).as_posix(),
                        node.name,
                        name,
                        _is_field(statement.value),
                        _builders_called(statement.value),
                        _segment(lines, statement),
                    )


def _docstring_of(relative: str, function: str) -> str:
    source = (_ROOT / relative).read_text(encoding="utf-8-sig")
    tree = ast.parse(source, filename=relative)
    for node in ast.walk(tree):
        if (
            isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and node.name == function
        ):
            return ast.get_docstring(node) or ""
    raise AssertionError(f"{relative} holds no function {function!r}")


def _system_content() -> str:
    from argumentation_analysis.orchestration.invoke_callables import (
        _fact_extraction_system_content,
    )

    return _fact_extraction_system_content("", [])


# ---------------------------------------------------------------------------
# The unit extractor: the table's values, the closed vocabulary.
# ---------------------------------------------------------------------------


class TestTheExtractorAsksTheTable:
    def test_the_schema_spells_the_closed_vocabulary(self) -> None:
        prompt = _system_content()
        assert _SCHEMA_MENU in prompt, (
            "the extraction schema must offer the closed vocabulary "
            f"({_CLOSED_MENU}), not two values (#3754)"
        )
        for menu in _TWO_VALUE_MENUS:
            assert menu not in prompt, f"a two-value menu is still asked: {menu}"

    def test_the_instruction_is_the_tables_values_clause(self) -> None:
        from argumentation_analysis.core.fallacy_attribution import (
            move_author_value_definitions_fr,
        )

        prompt = _system_content()
        assert move_author_value_definitions_fr() in prompt, (
            "the extraction prompt must carry the table's values' sentences "
            "(#3754), not a hand-written English copy"
        )
        for marker in _DISCRIMINATORS:
            assert marker in prompt, f"the ask lost a #3429 discriminator: {marker}"
        for value in ("speaker", "reported", "character", "audience", "editorial"):
            assert f"'{value}' si " in prompt, f"the ask does not name {value!r}"

    def test_the_ask_carries_no_hand_copy_of_the_definition(self) -> None:
        prompt = _system_content()
        flat = _flatten(prompt)
        for retired in _RETIRED_FLAT:
            assert (
                retired not in flat
            ), f"the ask carries the retired reading: {retired}"
        assert (
            "'speaker' when" not in prompt
        ), "the ask still defines 'speaker' in its own words (#3754)"

    def test_the_ask_names_no_key_the_units_door_lacks(self) -> None:
        from argumentation_analysis.core.shared_state import UnifiedAnalysisState

        door = inspect.signature(UnifiedAnalysisState.add_argument).parameters
        assert "move_author" in door
        assert "move_author_label" not in door, (
            "the unit's door holds a label now — this witness and the ask must "
            "be re-read together (#3754)"
        )
        assert (
            "move_author_label" not in _system_content()
        ), "the ask names a key the unit's door does not store (#3754)"

    def test_omitting_the_key_is_still_the_honest_answer(self) -> None:
        assert "Omit the key when the text does not let you tell." in _system_content()


# ---------------------------------------------------------------------------
# The clause, split into its two sentence-sets without moving a byte.
# ---------------------------------------------------------------------------


class TestTheClauseIsTwoSentenceSetsJoined:
    def test_the_whole_clause_is_the_two_sets_joined(self) -> None:
        from argumentation_analysis.core import fallacy_attribution as table

        values = table.move_author_value_definitions_fr()
        label = table.move_author_label_rule_fr()
        assert table.move_author_definitions_fr() == f"{values} {label}"
        assert table.move_author_guidance_fr() == (
            "Ajoute un sophisme identifié à l'état. " + f"{values} {label}"
        )

    def test_each_set_carries_its_own_sentences_only(self) -> None:
        from argumentation_analysis.core.fallacy_attribution import (
            move_author_label_rule_fr,
            move_author_value_definitions_fr,
        )

        values = move_author_value_definitions_fr()
        label = move_author_label_rule_fr()
        assert values.startswith("move_author dit À QUI est le geste : ")
        for marker in _DISCRIMINATORS:
            assert marker in values
        assert "move_author_label" not in values
        assert label.startswith("move_author_label nomme le tiers quand il est nommé")
        for marker in _DISCRIMINATORS:
            assert (
                marker not in label
            ), f"the label's set carries a value's definition: {marker}"
        assert "move_author dit À QUI" not in label
        assert "Omettre les deux" in label


# ---------------------------------------------------------------------------
# The Field descriptions READ the table. They are not model-read (measured:
# no schema export, no ``model_fields`` read in the package), so the reader
# is the developer looking at the model.
# ---------------------------------------------------------------------------


_MODEL_FILES = (
    "argumentation_analysis/plugins/identification_models.py",
    "argumentation_analysis/agents/core/informal/informal_definitions.py",
)


def _model(relative: str):
    if relative.endswith("identification_models.py"):
        from argumentation_analysis.plugins.identification_models import (
            IdentifiedFallacy,
        )
    else:
        from argumentation_analysis.agents.core.informal.informal_definitions import (
            IdentifiedFallacy,
        )
    return IdentifiedFallacy


class TestTheFieldDescriptionsReadTheTable:
    @pytest.mark.parametrize("relative", _MODEL_FILES)
    def test_move_author_is_defined_by_the_tables_values(self, relative: str) -> None:
        from argumentation_analysis.core.fallacy_attribution import (
            move_author_value_definitions_fr,
        )

        description = _model(relative).model_fields["move_author"].description or ""
        assert (
            move_author_value_definitions_fr() in description
        ), f"{relative}: the description must READ the table (#3754)"
        flat = _flatten(description)
        for retired in _RETIRED_FLAT:
            assert retired not in flat, f"{relative}: retired reading {retired!r}"

    @pytest.mark.parametrize("relative", _MODEL_FILES)
    def test_the_label_is_defined_by_the_tables_label_rule(self, relative: str) -> None:
        from argumentation_analysis.core.fallacy_attribution import (
            move_author_label_rule_fr,
        )

        description = _model(relative).model_fields["move_author_label"].description
        assert move_author_label_rule_fr() in (
            description or ""
        ), f"{relative}: the label's description must READ the table (#3754)"
        flat = _flatten(description or "")
        for retired in _RETIRED_FLAT:
            assert retired not in flat, f"{relative}: retired reading {retired!r}"


# ---------------------------------------------------------------------------
# Docstrings POINT at the table instead of carrying a version.
# ---------------------------------------------------------------------------


class TestTheDocstringsPointAtTheTable:
    def test_the_predicate_carries_no_definition_of_its_own(self) -> None:
        from argumentation_analysis.core.fallacy_attribution import is_reported_move

        doc = inspect.getdoc(is_reported_move) or ""
        assert (
            "MOVE_AUTHOR_DEFINITIONS_FR" in doc
        ), "is_reported_move's docstring must point at the table (#3754)"
        flat = _flatten(doc)
        for retired in _RETIRED_FLAT:
            assert retired not in flat, f"retired reading in the docstring: {retired}"
        # The predicate itself did not move: it reads the field.
        assert is_reported_move({"move_author": "reported"})
        assert not is_reported_move({"move_author": "speaker"})
        assert not is_reported_move({})

    def test_the_states_door_points_at_the_table(self) -> None:
        from argumentation_analysis.core.shared_state import UnifiedAnalysisState

        doc = inspect.getdoc(UnifiedAnalysisState.add_fallacy) or ""
        assert "MOVE_AUTHOR_DEFINITIONS_FR" in doc, (
            "the state's door, where the writer passes move_author, must point "
            "at the table (#3754)"
        )
        flat = _flatten(doc)
        for retired in _RETIRED_FLAT:
            assert (
                retired not in flat
            ), f"retired reading in the state's docstring: {retired}"
        for menu in _TWO_VALUE_MENUS:
            assert menu not in doc, f"the state's docstring still offers {menu}"

    def test_the_speaker_count_points_at_the_table(self) -> None:
        doc = _docstring_of(
            "argumentation_analysis/reporting/restitution/virtuous_identification.py",
            "_localized_fallacy_count",
        )
        assert (
            "MOVE_AUTHOR_DEFINITIONS_FR" in doc
        ), "_localized_fallacy_count's docstring must point at the table (#3754)"
        flat = _flatten(doc)
        for retired in _RETIRED_FLAT:
            assert retired not in flat, f"retired reading in the docstring: {retired}"


# ---------------------------------------------------------------------------
# The census, by class: no class-level field of the package defines the move
# by hand, and every Field description reads the table.
# ---------------------------------------------------------------------------


class TestNoFieldDefinesByHand:
    def test_the_census_reads_at_least_the_known_fields(self) -> None:
        seen = {
            (field.relative, field.class_name, field.name)
            for field in _field_statements()
        }
        assert seen >= _KNOWN_FIELDS, (
            "the census lost its subject — a field moved or was renamed: "
            f"{sorted(_KNOWN_FIELDS - seen)}"
        )

    def test_no_field_carries_the_retired_reading_or_the_two_value_menu(self) -> None:
        offenders = {}
        for field in _field_statements():
            flat = _flatten(field.segment)
            found = [retired for retired in _RETIRED_FLAT if retired in flat]
            found += [menu for menu in _TWO_VALUE_MENUS if menu in field.segment]
            if found:
                offenders[f"{field.relative}:{field.class_name}.{field.name}"] = found
        assert offenders == {}, (
            "a field of the move's author still states the reading #3429 "
            f"retired (#3754): {offenders}"
        )

    def test_every_field_description_reads_the_table(self) -> None:
        offenders = [
            f"{field.relative}:{field.class_name}.{field.name}"
            for field in _field_statements()
            if field.is_field and not (set(_READS[field.name]) & field.reads)
        ]
        assert offenders == [], (
            "a Field description of move_author/move_author_label defines the "
            f"values by hand (#3754) — read the table: {offenders}"
        )
