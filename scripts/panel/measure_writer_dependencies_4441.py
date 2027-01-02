#!/usr/bin/env python3
"""Trace changed renderer-module calls while reconstructing writer prompts.

    python -I scripts/panel/measure_writer_dependencies_4441.py <states-directory>

Only aggregate counts are printed. This is a dynamic observation on supplied
states, not an exhaustive proof about every input or native call.
"""

import collections
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from scripts.panel.measure_annex_4460 import writer_prompts  # noqa: E402

WATCHED = frozenset(
    {
        "fallacy_annex.py",
        "pipeline_adapter.py",
        "reference_map.py",
        "renderer.py",
        "render_campaign_reading_folder.py",
    }
)


def trace_prompts(state):
    """Count Python calls into changed renderer modules during prompt construction."""
    calls = collections.Counter()

    def profile(frame, event, arg):
        if event == "call":
            filename = frame.f_code.co_filename.replace("\\", "/")
            name = filename.rpartition("/")[2]
            if name in WATCHED and (
                "/reporting/restitution/" in filename or "/scripts/dataset/" in filename
            ):
                calls[name] += 1

    previous = sys.getprofile()
    try:
        sys.setprofile(profile)
        prompts = writer_prompts(state)
    finally:
        sys.setprofile(previous)
    return len(prompts), calls


def main(directory):
    paths = sorted(pathlib.Path(directory).glob("*.json"))
    if not paths:
        print("no states loaded", file=sys.stderr)
        return 2
    calls = collections.Counter()
    prompts = 0
    for path in paths:
        data = json.loads(path.read_text(encoding="utf-8"))
        count, found = trace_prompts(data.get("state") or data)
        prompts += count
        calls.update(found)
    print(
        f"states={len(paths)} prompts={prompts} changed_module_calls={sum(calls.values())}"
    )
    for name in sorted(calls):
        print(f"{name} calls={calls[name]}")
    return 0 if prompts == 3 * len(paths) and not calls else 3


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(
            "usage: measure_writer_dependencies_4441.py <states-directory>"
        )
    raise SystemExit(main(sys.argv[1]))
