"""#3775 — the tracked ``taxonomy_full.json`` is what the converter writes from the CSV.

``argumentation_analysis/data/taxonomy_full.json`` has no code reader: it is a
derived copy of the taxonomy CSV, produced by ``scripts/migrate_taxonomy.py``
(``convert_csv_to_json``). Nothing re-ran that writer when the vendored CSV
changed, so the tracked JSON drifted (measured on ``main`` ``de9e80da2``: 1478
node objects for 1407 distinct ids, the synthetic root included on both counts,
against 1408 CSV rows). The guard regenerates the JSON into ``tmp_path`` through
the converter, imported by path, and compares the bytes with the tracked file:
a re-pull of the taxonomy that forgets the JSON reddens here.

Seat free: a temporary directory, pandas, no network, no key, no JVM.
"""

import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DATA = ROOT / "argumentation_analysis" / "data"


def _counts(data):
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
    spec = importlib.util.spec_from_file_location(
        "migrate_taxonomy", ROOT / "scripts" / "migrate_taxonomy.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    generated = tmp_path / "taxonomy_full.json"
    module.convert_csv_to_json(DATA / "argumentum_fallacies_taxonomy.csv", generated)
    actual = (DATA / "taxonomy_full.json").read_bytes()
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
