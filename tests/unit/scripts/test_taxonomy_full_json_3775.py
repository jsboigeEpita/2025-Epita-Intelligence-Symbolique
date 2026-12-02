"""#3775 — the tracked ``taxonomy_full.json`` is what the converter writes from the CSV.

``argumentation_analysis/data/taxonomy_full.json`` has no code reader: it is a
derived copy of the taxonomy CSV, produced by ``scripts/migrate_taxonomy.py``
(``convert_csv_to_json``, which the script's entry point feeds with
``taxonomy_full.csv``). Nothing re-ran that writer when the vendored CSV
changed, so the tracked JSON drifted (measured on ``main`` ``de9e80da2``: 1478
node objects for 1407 distinct ids, the synthetic root included on both
counts, against 1408 CSV rows). The guard regenerates the JSON from the
tracked CSV through the converter, imported by path, and compares the bytes
with the tracked JSON: a re-pull of the taxonomy that forgets the JSON
reddens here.

Both files are read from the index, as #3727's guard reads line endings: what
the repository carries, whatever the seat's git did to the working tree on
checkout.

Seat free: a temporary directory, git, pandas, no network, no key, no JVM.
"""

import importlib.util
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
CSV = "argumentation_analysis/data/taxonomy_full.csv"
TRACKED = "argumentation_analysis/data/taxonomy_full.json"


def _tracked(relative: str) -> bytes:
    """A file as it stands in the index, never as the seat checked it out."""
    proc = subprocess.run(
        ["git", "show", f":{relative}"], cwd=ROOT, capture_output=True, check=True
    )
    assert proc.stdout, f"git show :{relative} returned nothing: nothing was read"
    return proc.stdout


def _counts(data: bytes) -> tuple:
    root = json.loads(data)
    stack = [root]
    ids = set()
    count = 0
    while stack:
        node = stack.pop()
        count += 1
        ids.add(node["id"])
        stack.extend(node["children"])
    return count, len(ids)


def test_tracked_json_matches_converter_output(tmp_path):
    """Born red on ``main`` ``de9e80da2``: tracked (1478, 1407), generated (1409, 1409)."""
    spec = importlib.util.spec_from_file_location(
        "migrate_taxonomy", ROOT / "scripts" / "migrate_taxonomy.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    csv_path = tmp_path / Path(CSV).name
    csv_path.write_bytes(_tracked(CSV))
    generated = tmp_path / "taxonomy_full.json"
    module.convert_csv_to_json(csv_path, generated)
    actual = _tracked(TRACKED)
    expected = generated.read_bytes()
    offset = next(
        (i for i, (a, b) in enumerate(zip(actual, expected)) if a != b),
        min(len(actual), len(expected)),
    )
    assert actual == expected, (
        f"tracked nodes/distinct ids={_counts(actual)}; "
        f"generated nodes/distinct ids={_counts(expected)}; "
        f"first differing byte offset={offset}"
    )
