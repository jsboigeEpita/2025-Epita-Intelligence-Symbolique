"""Every stored-state witness resolves its path inside the repository (#3867).

A witness that builds the path itself can count one ``".."`` too many, climb
above the root, match nothing on every seat, and skip — the skip then reads
like "this seat has no states" instead of "this witness cannot see any seat's
states" (#1019 family: a witness that skips everywhere measures nothing).

The rule here is structural, not instance-by-instance: a test file that names
a stored-state location must import the shared anchor. The anchor
(``tests.support.stored_states``) is the only place that knows where the root
is, and it finds it by walking up to ``pytest.ini`` rather than by counting
directories.
"""

import re
from pathlib import Path

import pytest

from tests.support.stored_states import (
    CAMPAIGN_STATES,
    FULL_JUDGMENT_STATE,
    PANEL_CYCLES,
    PANEL_V1,
    REAL_STATE,
    REPO_ROOT,
    inside_repository,
)
from tests.support.tree_walk import iter_files

#: Strings only a witness of the repository's stored states names. The campaign
#: name alone is not one: a producer test plants a synthetic campaign under
#: ``tmp_path`` and reuses the folder name, so the campaign marker also needs
#: the ``evaluation`` context of the repository's results tree. The two file
#: names are unambiguous.
CAMPAIGN = "campaign_2841_lecture"
CAMPAIGN_CONTEXT = "evaluation"
FILE_MARKERS = ("real_A_pipeline_state", "judge_A_po2023_state")
ANCHOR = "tests.support.stored_states"
TESTS_ROOT = Path(__file__).resolve().parents[2]


def _names_a_stored_state(source: str) -> bool:
    if any(marker in source for marker in FILE_MARKERS):
        return True
    if CAMPAIGN in source and CAMPAIGN_CONTEXT in source:
        return True
    return bool(
        re.search(
            r"['\"]evaluation['\"]\s*/\s*['\"]results['\"]\s*/\s*['\"](?:panel_cycles|panel_v1)['\"]",
            source,
        )
    )


def _offenders(root: Path):
    """Test files under ``root`` that name a stored-state location without the anchor."""
    found = []
    for file in iter_files(root):
        if "_archived" in file.parts or not file.name.startswith("test_"):
            continue
        source = file.read_text(encoding="utf-8-sig")
        if _names_a_stored_state(source) and ANCHOR not in source:
            found.append(file.relative_to(root).as_posix())
    return sorted(found)


def test_the_anchor_is_the_repository_root():
    assert (REPO_ROOT / "pytest.ini").is_file()
    assert (REPO_ROOT / "argumentation_analysis").is_dir()
    assert (REPO_ROOT / "tests").is_dir()


@pytest.mark.parametrize(
    "path",
    [CAMPAIGN_STATES, REAL_STATE, FULL_JUDGMENT_STATE, PANEL_CYCLES, PANEL_V1],
    ids=["campaign", "real", "full_judgment", "panel_cycles", "panel_v1"],
)
def test_every_stored_state_location_resolves_inside_the_root(path):
    assert inside_repository(path), f"{path} escapes {REPO_ROOT}"


def test_no_witness_builds_its_own_stored_state_path():
    assert _offenders(TESTS_ROOT) == []


def test_the_scan_reddens_on_a_witness_that_builds_its_own_path(tmp_path):
    carrier = tmp_path / "test_self_built_path.py"
    carrier.write_text(
        "from pathlib import Path\n"
        "STATE = (Path(__file__).parents[4] / 'argumentation_analysis'\n"
        "         / 'evaluation' / 'results' / 'campaign_2841_lecture' / 'state.json')\n",
        encoding="utf-8",
    )
    assert _offenders(tmp_path) == ["test_self_built_path.py"]


@pytest.mark.parametrize("location", ["panel_cycles", "panel_v1"])
def test_the_scan_reddens_on_self_built_panel_paths(tmp_path, location):
    carrier = tmp_path / "test_self_built_panel.py"
    carrier.write_text(
        "from pathlib import Path\n"
        "ROOT = Path(__file__).resolve().parents[6]\n"
        f"PANEL = ROOT / 'argumentation_analysis' / 'evaluation' / 'results' / '{location}'\n",
        encoding="utf-8",
    )
    assert _offenders(tmp_path) == ["test_self_built_panel.py"]


def test_the_scan_spares_a_synthetic_panel_folder(tmp_path):
    carrier = tmp_path / "test_synthetic_panel.py"
    carrier.write_text("PANEL = tmp_path / 'panel_cycles' / 'c22'\n", encoding="utf-8")
    assert _offenders(tmp_path) == []


def test_the_scan_spares_a_synthetic_campaign_folder(tmp_path):
    """A producer test reuses the campaign name for a tmp tree (#3867)."""
    carrier = tmp_path / "test_synthetic_campaign.py"
    carrier.write_text(
        "from pathlib import Path\n"
        "OUT = tmp_path / 'campaign_2841_lecture' / 'state_full_x.json'\n",
        encoding="utf-8",
    )
    assert _offenders(tmp_path) == []


def test_the_scan_accepts_a_witness_that_takes_the_anchor(tmp_path):
    carrier = tmp_path / "test_anchored.py"
    carrier.write_text(
        "from tests.support.stored_states import CAMPAIGN_STATES\n"
        "STATE = CAMPAIGN_STATES / 'state_full_x.json'\n",
        encoding="utf-8",
    )
    assert _offenders(tmp_path) == []
