"""#4479: a much-named module is still seen by the tests that reach it by its path.

#4467 kept the tests that import a much-named module out of its package.
One form was still missing: a test that opens the file by its path writes
neither a qualified form nor an import. ``ROOT / "argumentation_analysis" /
"orchestration" / "invoke_callables.py"`` has the quotes and the slashes
between the two words of ``orchestration/invoke_callables``, so the
narrowing dropped the file; so did a test that writes the file's name
alone (``py.name == "invoke_callables.py"``).

Measured on the tree of ``main`` (``ffcc87bbc``): of the 314 test files that
name ``invoke_callables``, the narrowing kept 285 and left 29 out; four of
the 29 open the file by its path, and they are kept now.

What is kept: a string literal that is the file's name, or a literal — or
the run of literals of a ``/`` expression — that ends with ``parent/name``.
A docstring does not count, a comment does not count, and a bare word does
not count. A file of the same name under a parent of the same name is kept
as well: the qualified form is read the same way (as a substring), so the
rule does not claim more precision than the one it completes.

Synthetic sources for the rules (no git, no disk); the real tree for the
module the issue names.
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


def _select_init(*sources: str):
    """The neighbours of ``pkg/sub/__init__.py`` among the vocabulary.

    A package's ``__init__`` is named by its package, and its qualified form
    is its **grandparent** (``pkg/sub``) — so a literal that ends with
    ``sub/__init__.py`` carries no qualified form at all.
    """
    book = {f"tests/unit/test_vocabulary_{i}.py": "import sub\n" for i in range(5)}
    book.update(
        {f"tests/unit/test_case_{i}.py": text for i, text in enumerate(sources)}
    )
    book["tests/unit/test_plain.py"] = PLAIN
    return select(["pkg/sub/__init__.py"], book, GATE, threshold=3), book


class TestTheFormsThatAreKept:
    @pytest.mark.parametrize(
        "source",
        [
            'ROOT / "pkg" / "core" / "utils.py"\n',
            'PATH = "pkg/core/utils.py"\n',
            'PATH = f"{root}/pkg/core/utils.py"\n',
            'NAME = "utils.py"\n',
            'FRAME = FrameInfo(filename="utils.py", lineno=12)\n',
            'TABLE = {"utils.py": Path(inspect.getfile(module))}\n',
            'PATH = os.path.join(ROOT, "pkg", "core", "utils.py")\n',
        ],
        ids=[
            "a-chain-of-literals",
            "one-literal",
            "an-f-string",
            "the-name-alone",
            "the-name-as-a-frame",
            "the-name-as-a-key",
            "a-join-call",
        ],
    )
    def test_a_file_reached_by_its_path_is_a_neighbour(self, source):
        found, _ = _select(source)

        assert found.mentions[TOUCHED] == ["tests/unit/test_case_0.py"]
        assert found.run_paths() == ["tests/unit/test_case_0.py"]

    @pytest.mark.parametrize(
        "source",
        [
            'ROOT / "pkg" / "core" / "utils.py"\n',
            'NAME = "utils.py"\n',
            'FRAME = FrameInfo(filename="utils.py", lineno=12)\n',
            'TABLE = {"utils.py": Path(inspect.getfile(module))}\n',
            'PATH = os.path.join(ROOT, "pkg", "core", "utils.py")\n',
        ],
        ids=[
            "a-chain-of-literals",
            "the-name-alone",
            "the-name-as-a-frame",
            "the-name-as-a-key",
            "a-join-call",
        ],
    )
    def test_it_is_a_form_the_qualified_one_cannot_read(self, source):
        """These are what the repair adds: without it the file stayed out,
        since its text holds neither ``core.utils`` nor ``core/utils``."""
        found, book = _select(source)
        token = nt.token_for(TOUCHED)
        assert token is not None

        assert not nt._qualified_mentions(token, book)
        assert found.opened == {TOUCHED: 1}

    def test_a_package_init_written_by_its_path_is_a_neighbour(self):
        """A package's ``__init__`` is named by its package, and its
        qualified form is its grandparent: a literal that ends with
        ``sub/__init__.py`` carries no qualified form at all. The tail rule
        is what keeps it — the rule that reads the file's name alone would
        let it go, and six files of the tree depend on it."""
        found, book = _select_init('PATH = "sub/__init__.py"\n')
        token = nt.token_for("pkg/sub/__init__.py")

        assert token is not None
        assert not nt._qualified_mentions(token, book)
        assert found.opened == {"pkg/sub/__init__.py": 1}

    def test_a_literal_written_in_one_piece_was_already_kept(self):
        """``"pkg/core/utils.py"`` carries the qualified form: the narrowing
        kept it before, and the repair counts nothing for it."""
        found, _ = _select('PATH = "pkg/core/utils.py"\n')

        assert found.opened == {}

    def test_the_narrowing_still_holds(self):
        """The repair adds a form to the narrowing, it does not lift it: the
        five files that carry only the bare name stay out."""
        found, book = _select('ROOT / "pkg" / "core" / "utils.py"\n')

        assert found.narrowed == {TOUCHED: 6}
        assert len(book) == 7
        assert not any("test_vocabulary" in path for path in found.run_paths())


class TestWhatStaysOut:
    @pytest.mark.parametrize(
        "source",
        [
            'def test_x():\n    """ROOT / "pkg" / "core" / "utils.py" is read."""\n',
            '"""utils.py"""\n',
            '# ROOT / "pkg" / "core" / "utils.py"\n',
            'NAME = "utils"\n',
            'NAME = "utils_extra.py"\n',
            'PATH = ROOT / "pkg" / "core" / "helpers.py"\n',
            'PATH = ROOT / "pkg" / "helpers" / "utils_extra.py"\n',
        ],
        ids=[
            "docstring",
            "docstring-naming-the-file",
            "comment",
            "the-module-name",
            "a-longer-name",
            "another-file-of-the-parent",
            "a-longer-name-in-a-chain",
        ],
    )
    def test_it_is_not_a_neighbour(self, source):
        found, _ = _select(source)

        assert found.mentions[TOUCHED] == []
        assert found.opened == {}

    def test_the_name_of_the_file_is_not_the_name_of_the_module(self):
        """``utils.py`` is the file; ``utils`` is the module. The narrowing
        drops the bare word, the path form keeps the file's name."""
        found, _ = _select('NAME = "utils.py"\n')
        found_bare, _ = _select('NAME = "utils"\n')

        assert found.mentions[TOUCHED] == ["tests/unit/test_case_0.py"]
        assert found_bare.mentions[TOUCHED] == []

    def test_a_source_that_cannot_be_read_loses_nothing(self):
        """A source Python cannot parse gives no path: nothing is kept for
        it, and the other file keeps its place."""
        found, _ = _select('ROOT / "pkg" / "core" / "utils.py"\n', "def broken(:\n")

        assert found.mentions[TOUCHED] == ["tests/unit/test_case_0.py"]
        assert found.opened == {TOUCHED: 1}


class TestWhatTheOutputSays:
    def test_the_report_counts_what_the_path_form_kept(self):
        found, _ = _select(
            'ROOT / "pkg" / "core" / "utils.py"\n', 'NAME = "utils.py"\n'
        )

        text = report(found, [TOUCHED], "origin/main")

        assert "narrowed: 7 test files name `utils`" in text
        assert "and 2 that reach it through its path" in text

    def test_the_report_says_nothing_of_paths_when_there_are_none(self):
        found, _ = _select("from pkg.core import utils\n")

        text = report(found, [TOUCHED], "origin/main")

        assert "through its path" not in text

    def test_the_docstring_says_what_the_narrowing_keeps(self):
        text = nt.__doc__ or ""

        assert "#4479" in text
        assert "reach the file through its path" in text


@pytest.fixture(scope="module")
def tree():
    """The real test sources and the gate's paths, read once."""
    sources, _excluded = nt.test_sources()
    return sources, nt.gate_paths(nt.CI_YML.read_text(encoding="utf-8"))


class TestTheRealTree:
    MODULE = "argumentation_analysis/orchestration/invoke_callables.py"

    #: The four files the narrowing left out, measured on ``ffcc87bbc``:
    #: each opens the module by its path.
    OPENED_BY_PATH = (
        "tests/unit/argumentation_analysis/agents/core/reading/"
        "test_cross_passage_note_reader_words_3488.py",
        "tests/unit/argumentation_analysis/orchestration/test_kb_atom_renaming_2960.py",
        "tests/unit/argumentation_analysis/orchestration/test_phase_producer_reader_1626.py",
        "tests/unit/argumentation_analysis/test_track_dd_sequential_fallacy_recall.py",
    )

    def test_the_four_files_are_neighbours(self, tree):
        sources, gate = tree

        found = select([self.MODULE], sources, gate)

        for path in self.OPENED_BY_PATH:
            assert path in sources, f"{path} moved: update the pinned path"
            assert path in found.mentions[self.MODULE], path
            assert path in found.run_paths(), path

    def test_the_count_is_the_measured_one(self, tree):
        sources, gate = tree

        found = select([self.MODULE], sources, gate)

        assert found.opened[self.MODULE] == 4
        # The narrowing still holds: the files that carry the bare name and
        # nothing else stay out.
        assert len(found.mentions[self.MODULE]) < found.narrowed[self.MODULE]

    def test_the_four_files_are_reached_by_a_path(self, tree):
        sources, _gate = tree
        token = nt.token_for(self.MODULE)
        assert token is not None, "a Python module has a token"

        for path in self.OPENED_BY_PATH:
            assert nt.reaches_by_path(sources[path], token), path
            # The form the narrowing could not read.
            assert path not in nt._qualified_mentions(token, sources)
