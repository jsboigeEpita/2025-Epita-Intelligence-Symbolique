"""#4467: a much-named module is still seen by the tests that import it.

Measured by the coordinator on 01/01 (issue #4467): the sweep of #4463, a
change of ``argumentation_analysis/orchestration/invoke_callables.py``, ran
510 paths — 8,194 passed, 0 failed. An hour later the gate failed twice on
``tests/unit/argumentation_analysis/orchestration/test_external_modal_solver_restores_1845.py``,
which calls the function the change touched. The sweep had not proposed it.

The cause is the narrowing. A name that more than ``GENERIC_THRESHOLD`` test
files carry is vocabulary (``utils``, ``settings``), so the sweep keeps only
the files that name a qualified form of the touched file
(``orchestration.invoke_callables``, ``orchestration/invoke_callables``).
That file writes ``from argumentation_analysis.orchestration import
invoke_callables``, which names neither form. On ``main`` ``ffcc87bbc`` the
narrowing dropped 75 of the 313 files that name this module; 46 of them
import it this way.

What is kept now: an absolute ``from … import`` statement that binds the
module out of the package of the touched file, read on the syntax tree. What
stays out, as before the repair: a module of the same name imported from
another package (that is what the narrowing is for), a bare name that is only
vocabulary, a mention in a comment or a string.

Synthetic sources for the rules (no git, no disk); the real tree for the
file the gate failed on.
"""

from __future__ import annotations

import pytest

from scripts.ci import neighbour_tests as nt
from scripts.ci.neighbour_tests import report, select

GATE = ["tests/unit/", "tests/scripts/"]
TOUCHED = "pkg/core/utils.py"

# Five files carry the bare name and nothing else: past the threshold of 3,
# the name is vocabulary.
VOCABULARY = {f"tests/unit/test_vocabulary_{i}.py": "import utils\n" for i in range(5)}
PLAIN = "def test_nothing():\n    assert 1 + 1 == 2\n"


def _select(*sources: str, touched: str = TOUCHED):
    """The neighbours of ``touched`` among the vocabulary and ``sources``."""
    book = dict(VOCABULARY)
    book.update(
        {f"tests/unit/test_case_{i}.py": text for i, text in enumerate(sources)}
    )
    book["tests/unit/test_plain.py"] = PLAIN
    return select([touched], book, GATE, threshold=3), book


class TestTheFormsThatAreKept:
    @pytest.mark.parametrize(
        "source",
        [
            "from pkg.core import utils\n",
            "from pkg.core import helper, utils, other\n",
            "from pkg.core import (\n    helper,\n    utils,\n)\n",
            "from pkg.core import utils as u\n",
            "def test_x():\n    from pkg.core import utils\n    assert utils\n",
            "try:\n    from pkg.core import utils\nexcept ImportError:  # pragma: no cover\n    utils = None\n",
            "import os\nfrom pkg.core import utils, helper as h\n",
        ],
        ids=[
            "one-name",
            "several-names",
            "parenthesised-over-several-lines",
            "renamed",
            "inside-a-function",
            "inside-a-try",
            "after-another-import",
        ],
    )
    def test_an_import_out_of_the_package_is_a_neighbour(self, source):
        found, book = _select(source)

        assert found.mentions[TOUCHED] == ["tests/unit/test_case_0.py"]
        assert found.run_paths() == ["tests/unit/test_case_0.py"]
        # The statement is read, not the words of the line.
        assert "core.utils" not in source

    def test_the_package_may_be_written_shorter_or_under_a_namespace(self):
        found, _ = _select(
            "from core import utils\n", "from app.pkg.core import utils\n"
        )

        assert found.mentions[TOUCHED] == [
            "tests/unit/test_case_0.py",
            "tests/unit/test_case_1.py",
        ]

    def test_a_package_is_seen_by_the_import_out_of_its_namespace(self):
        book = dict(VOCABULARY)
        book["tests/unit/test_package.py"] = "from pkg import core\n"

        found = select(["pkg/core/__init__.py"], book, GATE, threshold=3)

        assert found.mentions["pkg/core/__init__.py"] == ["tests/unit/test_package.py"]

    def test_the_vocabulary_stays_out(self):
        found, _ = _select("from pkg.core import utils\n")

        assert not any("test_vocabulary" in path for path in found.run_paths())


class TestWhatStaysOut:
    @pytest.mark.parametrize(
        "source",
        [
            "from other.thing import utils\n",
            "from tests.fixtures.core import utils\n",
            "from otherpkg.core import utils\n",
            "from . import utils\n",
            "from .core import utils\n",
            "# from pkg.core import utils\nutils = None\n",
            "CODE = 'from pkg.core import utils'\n",
            "from pkg.other import utils\n",
            "from pkg.core import utils_extra\n",
            "from pkg.core import helper  # utils is read through the package\n",
        ],
        ids=[
            "same-name-another-package",
            "same-parent-name-another-package",
            "same-last-component-another-root",
            "relative-without-module",
            "relative-with-the-parent",
            "comment",
            "string",
            "another-parent-of-the-same-package",
            "a-longer-name",
            "another-name-out-of-the-package",
        ],
    )
    def test_it_is_not_a_neighbour(self, source):
        found, _ = _select(source)

        assert found.mentions[TOUCHED] == []
        assert found.imported == {}

    def test_another_name_out_of_the_package_does_not_bind_the_module(self):
        """The file is a mention (the word is in its comment) and its
        statement names the package of the touched file; it binds another
        module. The rule reads the names of the statement: this one stays
        out."""
        source = "from pkg.core import helper  # utils is read through the package\n"
        found, book = _select(source)

        # The file was read, and counted among the mentions that were narrowed.
        assert len(book) == 7
        assert found.narrowed == {TOUCHED: 6}
        assert found.imported == {}
        assert found.run_paths() == []

    def test_the_narrowing_itself_stays(self):
        """The repair adds a form to the narrowing, it does not lift it: the
        set still reads the five files that carry only the bare name and
        keeps none of them."""
        found, book = _select("from pkg.core import utils\n")

        assert found.narrowed == {TOUCHED: 6}
        assert len(book) == 7
        assert len(found.run_paths()) == 1


class TestWhatTheOutputSays:
    def test_the_report_counts_what_the_imports_kept(self):
        found, _ = _select(
            "from pkg.core import utils\n", "from pkg.core import (\n    utils,\n)\n"
        )

        text = report(found, [TOUCHED], "origin/main")

        assert "narrowed: 7 test files name `utils`" in text
        assert "core.utils or core/utils" in text
        assert "and 2 that import it out of its package" in text

    def test_the_report_says_nothing_of_imports_when_there_are_none(self):
        found, _ = _select("from pkg.core.utils import helper\n")

        text = report(found, [TOUCHED], "origin/main")

        assert "narrowed: 6 test files name `utils`" in text
        assert "import it out of its package" not in text

    def test_the_docstring_says_what_the_narrowing_keeps(self):
        text = nt.__doc__ or ""

        assert "#4467" in text
        assert "import the module out of its package" in text
        assert "another package stays out" in text


class TestANameThatIsNotVocabulary:
    def test_below_the_threshold_every_file_that_names_it_is_kept(self):
        book = {
            "tests/unit/test_a.py": "from pkg.core import utils\n",
            "tests/unit/test_b.py": "import utils\n",
        }

        found = select([TOUCHED], book, GATE, threshold=3)

        assert found.narrowed == {}
        assert found.imported == {}
        assert found.mentions[TOUCHED] == [
            "tests/unit/test_a.py",
            "tests/unit/test_b.py",
        ]

    def test_a_file_that_is_not_a_python_module_is_narrowed_as_before(self):
        book = {f"tests/unit/test_{i}.py": "readme\n" for i in range(5)}
        book["tests/unit/test_real.py"] = "ROOT / 'docs/readme'\n"

        found = select(["docs/readme"], book, GATE, threshold=3)

        assert found.narrowed == {"docs/readme": 6}
        assert found.imported == {}
        assert found.mentions["docs/readme"] == ["tests/unit/test_real.py"]


@pytest.fixture(scope="module")
def tree():
    """The real test sources and the gate's paths, read once."""
    sources, _excluded = nt.test_sources()
    return sources, nt.gate_paths(nt.CI_YML.read_text(encoding="utf-8"))


class TestTheRealTree:
    MODULE = "argumentation_analysis/orchestration/invoke_callables.py"
    FAILED_IN_THE_GATE = (
        "tests/unit/argumentation_analysis/orchestration/"
        "test_external_modal_solver_restores_1845.py"
    )

    def test_the_file_the_gate_failed_on_is_a_neighbour(self, tree):
        sources, gate = tree

        found = select([self.MODULE], sources, gate)

        assert (
            self.FAILED_IN_THE_GATE in sources
        ), "the file moved: update the pinned path"
        # The form the narrowing could not read.
        assert (
            "from argumentation_analysis.orchestration import invoke_callables"
            in sources[self.FAILED_IN_THE_GATE]
        )
        assert self.FAILED_IN_THE_GATE in found.mentions[self.MODULE]
        assert self.FAILED_IN_THE_GATE in found.run_paths()

    def test_the_module_is_still_narrowed_and_the_imports_are_counted(self, tree):
        sources, gate = tree

        found = select([self.MODULE], sources, gate)

        assert found.narrowed[self.MODULE] == len(
            nt._mentions(nt.token_for(self.MODULE), sources)
        )
        assert found.imported[self.MODULE] >= 46
        token = nt.token_for(self.MODULE)
        assert len(found.mentions[self.MODULE]) > len(
            nt._qualified_mentions(token, sources)
        )
        # The narrowing still leaves out most of the files that carry the name.
        assert len(found.mentions[self.MODULE]) < found.narrowed[self.MODULE]
