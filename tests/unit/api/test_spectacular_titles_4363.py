# -*- coding: utf-8 -*-
"""#4363 — a section is titled with a word the page never explains.

The « Spectacular » tab titled its attack-graph section « Dung ». Every
other title reads plain French (« Sophismes », « Contre-arguments »,
« Qualité », « Débat », « Vote », « Les trois actes »); that one showed a
proper name the page never explains. The title is also the word the page
uses when the phase fails (« la phase « … » n'a pas abouti »), so the proper
name reached the reader twice.

What is held here:

- the title of a section names what the section shows, in the words the
  section itself uses;
- no section is titled with the bare name of a formalism or of a tool;
- when the phase of a section fails, the reader is told of it with the same
  title the section carries.

The agreement between the route and the invented example is held elsewhere
(``test_spectacular_doubles_4347.py``): the example carries the route's
titles, so renaming one side alone is red there.
"""

from typing import Dict, List

from api.spectacular_service import SECTION_SPECS, SectionSpec, _status_of_section

#: The names of the formalisms and the tools the project works with. A
#: section titled with one of them shows the reader a word the page never
#: explains — the defect of #4363. The list is small on purpose: it names
#: the project's own vocabulary, and adding to it is a visible act.
FORMALISM_NAMES = {
    "dung",
    "tweety",
    "jtms",
    "atms",
    "aspic",
    "aspic+",
    "fol",
    "prolog",
    "datalog",
    "frank",
    "s5",
    "k3",
    "k4",
}


def _spec(key: str) -> SectionSpec:
    for spec in SECTION_SPECS:
        if spec.key == key:
            return spec
    raise AssertionError(f"no section named {key}")


def _titles() -> List[str]:
    return [spec.title for spec in SECTION_SPECS]


class TestTheTitlesTheReaderSees:
    def test_the_attack_section_is_titled_with_the_words_it_shows(self) -> None:
        """The section shows « Qui attaque qui »: the title says so."""
        title = _spec("dung").title
        assert "attaque" in title.lower(), title

    def test_no_section_is_titled_with_the_name_of_a_formalism(self) -> None:
        for title in _titles():
            assert title.lower() not in FORMALISM_NAMES, title

    def test_every_title_is_a_word_the_reader_can_read(self) -> None:
        """A title is never empty, and never two of the same."""
        titles = _titles()
        assert all(title.strip() for title in titles)
        assert len(set(titles)) == len(titles)

    def test_the_failed_phase_is_named_with_the_titles_own_word(self) -> None:
        """The reader meets one word, not two."""
        spec = _spec("dung")
        index: Dict[str, List[Dict[str, object]]] = {
            capability: [
                {"status": "failed", "error_kind": "timeout"},
            ]
            for capability in spec.capabilities
        }
        status, cause = _status_of_section(spec, index, has_data=False)
        assert status == "failed"
        assert cause is not None and spec.title in cause, cause
