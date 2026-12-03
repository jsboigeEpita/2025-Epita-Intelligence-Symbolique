"""#3809 — the taxonomy subsets are written with LF, whatever the seat's os.linesep.

`generate_taxonomy_subsets.py` called ``DataFrame.to_csv(..., index=True)`` with no
``lineterminator``. pandas' default terminator is ``os.linesep``, so on a Windows
seat the three **tracked** CSVs were written with CR bytes, and on a seat with
``core.autocrlf=false`` (the effective setting on this one) those bytes were
committed as-is.

Measured on the gate env (Python 3.10.21, pandas 2.0.3, ``os.linesep == '\\r\\n'``):
without the explicit terminator the written bytes carry 3 CR values where
``lineterminator="\\n"`` carries none, with the same cells.

The existing #2409 witness compares PK sets, so it cannot see this: the cells are
identical and only the bytes move. This one reads the bytes.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
DATA = ROOT / "argumentation_analysis" / "data"


def _load_script():
    path = ROOT / "scripts" / "data_preparation" / "generate_taxonomy_subsets.py"
    spec = importlib.util.spec_from_file_location(
        "generate_taxonomy_subsets_3809", path
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def script():
    return _load_script()


@pytest.mark.parametrize("name", ["small", "medium", "full"])
def test_the_written_subsets_carry_no_cr(script, tmp_path, name):
    script.generate_taxonomy_subsets(base_path=str(DATA), output_dir=str(tmp_path))

    written = (tmp_path / f"taxonomy_{name}.csv").read_bytes()

    assert written, "the writer produced an empty file — the zero below would be hollow"
    assert b"\r" not in written, (
        "the tracked bytes must be the same on every seat: an explicit LF "
        "terminator, not os.linesep"
    )
