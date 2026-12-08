"""#3895 — every relative target of a living markdown document resolves.

A relative link is resolved against the directory of the document that holds
it, so a target that no tracked path carries is a dead end for the reader.
The census of the issue found the family scattered over the living tree
(``examples/``, ``docs/reference/``, ``services/``…), which no existing guard
covered: ``test_tests_readme_links_3794.py`` only reads READMEs under
``tests/``, and ``verify_committed_link_numbers.py`` (#3878) only forbids a
line number inside a URL.

``scripts/security/verify_committed_link_targets.py`` reads the committed text
of every living markdown document and judges each local target against
``git ls-files``. The baseline is **zero**: the family was repaired in full,
so the census is empty and a new dead target is red the day it is written.

Two classes of noise are excluded by syntax rather than by a list of known
offenders: fenced code blocks and inline code spans are not markdown link
sources, and the fence rules of CommonMark (a longer fence closes only on a
fence of its own length, an opener may be indented inside a list item) decide
where a block ends. The witnesses below build real commits in a temporary
repository, so the reader is exercised on what git stores.

Seat free: a temporary directory, git, no network, no key.
"""

from __future__ import annotations

import importlib
import os
import subprocess
from pathlib import Path

import pytest

guard = importlib.import_module("scripts.security.verify_committed_link_targets")

REPO_ROOT = Path(__file__).resolve().parents[4]

# The fixture commits worker.py beside these documents: the first text is
# clean from that directory and the second names a file the tree never holds.
LINK_TO_WORKER = "see [the worker](./worker.py) for the call\n"
LINK_TO_ABSENT = "see [the missing one](./missing.py) for the call\n"
TWO_DEAD_ON_ONE_LINE = "see [a](./one.py) and [b](./two.py) on one line\n"

# Variables that would point the fixture's git at another repository.
_SCRUBBED = (
    "GIT_DIR",
    "GIT_INDEX_FILE",
    "GIT_WORK_TREE",
    "GIT_OBJECT_DIRECTORY",
    "GIT_CONFIG",
)


def _git(repo: Path, *args: str) -> bytes:
    """Run git in the fixture repository, with the seat's settings out of it."""
    env = {k: v for k, v in os.environ.items() if k not in _SCRUBBED}
    proc = subprocess.run(
        [
            "git",
            "-C",
            str(repo),
            "-c",
            "core.autocrlf=false",
            "-c",
            "commit.gpgsign=false",
            "-c",
            "core.hooksPath=" + str(repo / ".no-hooks"),
            "-c",
            "user.name=guard-3895",
            "-c",
            "user.email=guard-3895@example.invalid",
            *args,
        ],
        capture_output=True,
        env=env,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr.decode("utf-8", "replace")
    return proc.stdout


def _commit(repo: Path, name: str, text: str) -> None:
    target = repo / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8", newline="\n")
    _git(repo, "add", "--", name)
    _git(repo, "commit", "-q", "-m", f"add {name}")


def _dead(repo: Path) -> list[tuple[str, str]]:
    """Judge the fixture repository with the guard's own reader."""
    return guard.dead_targets(
        guard.committed_documents(repo), guard.tracked_files(repo), repo
    )


@pytest.fixture()
def repo(tmp_path: Path) -> Path:
    """One living document whose single link resolves, and nothing else."""
    _git(tmp_path, "init", "-q")
    _commit(tmp_path, "docs/architecture/live.md", LINK_TO_WORKER)
    _commit(tmp_path, "docs/architecture/worker.py", "pass\n")
    return tmp_path


def test_a_resolving_link_is_clean(repo: Path) -> None:
    assert _dead(repo) == []


def test_a_dead_link_reddens(repo: Path) -> None:
    # The born-red witness: the document names a target the tree does not hold.
    _commit(repo, "docs/architecture/dead.md", LINK_TO_ABSENT)
    assert _dead(repo) == [("docs/architecture/dead.md", "./missing.py")]


def test_two_dead_targets_on_one_line_are_two_findings(repo: Path) -> None:
    # The unit is the target occurrence: repairing one of them must leave the
    # other visible, so both are reported.
    _commit(repo, "docs/architecture/pair.md", TWO_DEAD_ON_ONE_LINE)
    assert _dead(repo) == [
        ("docs/architecture/pair.md", "./one.py"),
        ("docs/architecture/pair.md", "./two.py"),
    ]


def test_a_link_is_resolved_against_the_documents_own_directory(repo: Path) -> None:
    # Same target, one level deeper: the path no longer resolves, and the
    # guard says so rather than resolving against the repository root.
    _commit(repo, "docs/architecture/deep/dead.md", LINK_TO_WORKER)
    assert _dead(repo) == [("docs/architecture/deep/dead.md", "./worker.py")]


def test_a_parent_relative_target_resolves(repo: Path) -> None:
    _commit(
        repo,
        "docs/architecture/deep/up.md",
        "see [the worker](../worker.py) for the call\n",
    )
    assert _dead(repo) == []


def test_a_target_above_the_repository_is_dead(repo: Path) -> None:
    _commit(repo, "docs/architecture/out.md", "see [x](../../../../outside.md)\n")
    assert _dead(repo) == [("docs/architecture/out.md", "../../../../outside.md")]


def test_a_directory_link_resolves_through_its_tracked_descendants(repo: Path) -> None:
    _commit(repo, "docs/architecture/dir.md", "see [the directory](../guides/)\n")
    _commit(repo, "docs/guides/page.md", "nothing to link\n")
    assert _dead(repo) == []


def test_a_directory_link_with_no_tracked_descendant_is_dead(repo: Path) -> None:
    # An untracked-only directory does not survive a clone, so a link to it
    # is dead for the reader even if the directory exists on this seat.
    _commit(repo, "docs/architecture/dir.md", "see [the directory](../empty/)\n")
    (repo / "docs/empty").mkdir(parents=True, exist_ok=True)
    assert _dead(repo) == [("docs/architecture/dir.md", "../empty/")]


def test_an_untracked_file_is_accepted_as_work_in_flight(repo: Path) -> None:
    # Another lane writes a file that this document links to before the file
    # is added: refusing it would redden the tree of the lane that links first.
    _commit(repo, "docs/architecture/soon.md", "see [the page](../guides/new.md)\n")
    (repo / "docs/guides").mkdir(parents=True, exist_ok=True)
    (repo / "docs/guides/new.md").write_text("in flight\n", encoding="utf-8")
    assert _dead(repo) == []


def test_a_dated_record_is_out_of_scope_as_a_source(repo: Path) -> None:
    _commit(repo, "docs/reports/record.md", LINK_TO_WORKER)
    _commit(repo, "docs/archives/old/page.md", LINK_TO_WORKER)
    assert _dead(repo) == []


def test_a_dated_record_is_a_valid_destination(repo: Path) -> None:
    # The exclusion is on the citing side only: an archived file is a real
    # destination, which is how a repair points at what the tree kept.
    _commit(repo, "docs/archives/old/page.md", "archived\n")
    _commit(
        repo,
        "docs/architecture/cites.md",
        "see [the archive](../archives/old/page.md)\n",
    )
    assert _dead(repo) == []


def test_an_absolute_url_is_out_of_scope(repo: Path) -> None:
    _commit(
        repo,
        "docs/architecture/web.md",
        "see [the site](https://example.invalid/page) and [mail](mailto:a@b.c)\n",
    )
    assert _dead(repo) == []


def test_an_anchor_only_and_a_root_relative_target_are_out_of_scope(repo: Path) -> None:
    _commit(
        repo,
        "docs/architecture/here.md",
        "see [below](#the-section) and [root](/docs/architecture/live.md)\n",
    )
    assert _dead(repo) == []


def test_an_image_target_is_out_of_scope(repo: Path) -> None:
    _commit(
        repo,
        "docs/architecture/figure.md",
        "![the figure](./missing.png)\n",
    )
    assert _dead(repo) == []


def test_a_percent_encoded_target_resolves(repo: Path) -> None:
    _commit(repo, "docs/architecture/space name.md", "plain\n")
    _commit(
        repo,
        "docs/architecture/encoded.md",
        "see [the page](./space%20name.md)\n",
    )
    assert _dead(repo) == []


def test_a_link_title_is_not_part_of_the_target(repo: Path) -> None:
    _commit(
        repo,
        "docs/architecture/titled.md",
        'see [the worker](./worker.py "the worker module")\n',
    )
    assert _dead(repo) == []


def test_an_angle_bracketed_target_is_read_without_its_delimiters(repo: Path) -> None:
    _commit(repo, "docs/architecture/angled.md", "see [the worker](<./worker.py>)\n")
    assert _dead(repo) == []


def test_a_nested_bracket_in_the_label_keeps_the_target(repo: Path) -> None:
    _commit(
        repo,
        "docs/architecture/nested.md",
        "see [the [worker] module](./worker.py) for the call\n",
    )
    assert _dead(repo) == []


def test_a_reference_definition_and_its_use_share_the_target(repo: Path) -> None:
    # The use carries no URL of its own: the definition is judged, so a dead
    # definition reddens every place that uses it.
    _commit(
        repo,
        "docs/architecture/ref.md",
        "see [the worker][w] for the call\n\n[w]: ./missing.py\n",
    )
    assert _dead(repo) == [("docs/architecture/ref.md", "./missing.py")]


def test_a_collapsed_reference_use_takes_its_own_label(repo: Path) -> None:
    _commit(
        repo,
        "docs/architecture/collapsed.md",
        "see [worker][] for the call\n\n[worker]: ./missing.py\n",
    )
    assert _dead(repo) == [("docs/architecture/collapsed.md", "./missing.py")]


def test_a_reference_definition_never_used_is_still_judged(repo: Path) -> None:
    # The definition is the link: an unused one that points nowhere is still a
    # dead target the reader can follow from the source.
    _commit(
        repo,
        "docs/architecture/unused-ref.md",
        "nothing here\n\n[w]: ./gone.py\n",
    )
    assert _dead(repo) == [("docs/architecture/unused-ref.md", "./gone.py")]


def test_a_fenced_block_is_not_a_link_source(repo: Path) -> None:
    # The class that produced nine false positives in the census: a link-shaped
    # line inside a code sample.
    _commit(
        repo,
        "docs/architecture/fenced.md",
        "```markdown\nsee [the worker](./worker.py)\n```\n",
    )
    assert _dead(repo) == []


def test_an_indented_fence_inside_a_list_item_is_still_a_fence(repo: Path) -> None:
    _commit(
        repo,
        "docs/architecture/indented.md",
        "- an item\n\n  ```java\n  see [the worker](./worker.py)\n  ```\n",
    )
    assert _dead(repo) == []


def test_a_four_space_fence_under_a_list_item_is_still_a_fence(repo: Path) -> None:
    # The form the tree actually writes: the block sits at the item's content
    # column, four spaces in, and its link-shaped line is a code sample.
    _commit(
        repo,
        "docs/architecture/column.md",
        "*   **Extrait :**\n    ```python\n    see [the worker](./worker.py)\n    ```\n",
    )
    assert _dead(repo) == []


def test_an_indented_fence_ends_when_the_list_item_ends(repo: Path) -> None:
    # A shallower line has left the list item, so the block is over even though
    # no closing fence was written. The code line stays masked; the prose line
    # below the heading is judged, which is how a renderer reads the file.
    _commit(
        repo,
        "docs/architecture/container.md",
        "*   **Extrait :**\n    ```python\n    see [in the sample](./in-code.py)\n"
        "\n## 2. Suite\n\nsee [the missing one](./missing.py)\n",
    )
    assert _dead(repo) == [("docs/architecture/container.md", "./missing.py")]


def test_a_longer_fence_is_not_closed_by_a_shorter_one(repo: Path) -> None:
    # A four-backtick block quoting a triple-backtick one: the inner fence is
    # text, so the dead-looking line after it is still code.
    _commit(
        repo,
        "docs/architecture/long.md",
        "````markdown\n```\nsee [the worker](./worker.py)\n```\n````\n",
    )
    assert _dead(repo) == []


def test_a_tilde_fence_is_a_fence(repo: Path) -> None:
    _commit(
        repo,
        "docs/architecture/tilde.md",
        "~~~\nsee [the worker](./worker.py)\n~~~\n",
    )
    assert _dead(repo) == []


def test_a_paragraph_after_a_closed_fence_is_prose_again(repo: Path) -> None:
    # The born-red mirror of the fence witness: masking that never ends would
    # hide every real dead link below a code sample.
    _commit(
        repo,
        "docs/architecture/after.md",
        "```\na sample\n```\nsee [the missing one](./missing.py)\n",
    )
    assert _dead(repo) == [("docs/architecture/after.md", "./missing.py")]


def test_an_inline_code_span_is_not_a_link_source(repo: Path) -> None:
    _commit(
        repo,
        "docs/architecture/inline.md",
        "write `see [the worker](./worker.py)` in the sample\n",
    )
    assert _dead(repo) == []


def test_a_real_link_beside_an_inline_code_span_is_still_judged(repo: Path) -> None:
    _commit(
        repo,
        "docs/architecture/beside.md",
        "`./worker.py` is named by [the worker](./missing.py)\n",
    )
    assert _dead(repo) == [("docs/architecture/beside.md", "./missing.py")]


def test_a_pre_block_is_not_a_link_source(repo: Path) -> None:
    _commit(
        repo,
        "docs/architecture/pre.md",
        "<pre>\nsee [the worker](./worker.py)\n</pre>\n",
    )
    assert _dead(repo) == []


def test_the_index_is_read_never_the_working_tree(repo: Path) -> None:
    # A dead link written and never added is invisible.
    (repo / "docs/architecture/live.md").write_text(
        "see [x](./gone.py)\n", encoding="utf-8", newline="\n"
    )
    assert _dead(repo) == []
    # A link removed in the working tree but still committed stays judged.
    _commit(repo, "docs/architecture/gone.md", LINK_TO_ABSENT)
    (repo / "docs/architecture/gone.md").write_text(
        "nothing\n", encoding="utf-8", newline="\n"
    )
    assert _dead(repo) == [("docs/architecture/gone.md", "./missing.py")]


def test_a_tree_with_no_living_markdown_is_an_error(tmp_path: Path) -> None:
    # An empty scan is not a clean verdict: the census of the issue cannot be
    # reproduced, so the guard refuses to speak.
    _git(tmp_path, "init", "-q")
    _commit(tmp_path, "docs/reports/only-record.md", LINK_TO_WORKER)
    with pytest.raises(guard.GuardError):
        guard.committed_documents(tmp_path)


def test_the_exit_code_is_one_when_a_target_is_dead(repo: Path) -> None:
    _commit(repo, "docs/architecture/dead.md", LINK_TO_ABSENT)
    assert guard.main(["--repo", str(repo)]) == 1


def test_the_exit_code_is_zero_when_every_target_resolves(repo: Path) -> None:
    assert guard.main(["--repo", str(repo)]) == 0


# --------------------------------------------------------------------------
# the repository itself
# --------------------------------------------------------------------------
def test_no_living_document_links_a_target_the_tree_does_not_hold() -> None:
    tracked = guard.tracked_files(REPO_ROOT)
    documents = guard.committed_documents(REPO_ROOT)
    targets = guard.local_targets(documents)
    dead = guard.dead_targets(documents, tracked, REPO_ROOT)
    print(
        f"living markdown documents={len(documents)} "
        f"local targets={len(targets)} dead targets={len(dead)}"
    )
    # A zero is a measurement only against something measured: a masker that
    # swallowed a document, or a reader that silently saw no link, would also
    # report zero dead targets.
    assert len(documents) > 500
    assert len(targets) > 1500
    assert dead == [], (
        "living document(s) linking a target the committed tree does not hold:\n  "
        + "\n  ".join(f"{document} -> {target}" for document, target in dead)
        + "\nPoint the link at what the tree holds, or change the sentence so it "
        "no longer promises a file."
    )
