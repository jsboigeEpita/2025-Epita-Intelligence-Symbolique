"""Write a judged-text manifest for deliberately prepared text files."""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.dataset.judge_panel import (  # noqa: E402
    JUDGED_TEXT_MANIFEST,
    write_judged_text_freeze,
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    directory = parser.parse_args().directory
    if not directory.is_dir():
        parser.error("directory does not exist")
    if (directory / JUDGED_TEXT_MANIFEST).exists():
        parser.error("directory already has a manifest")
    paths = sorted(directory.glob("*.txt"))
    if not paths:
        parser.error("directory contains no .txt files")
    documents = [
        {"opaque_id": path.stem, "pipeline_text": path.read_text(encoding="utf-8")}
        for path in paths
    ]
    write_judged_text_freeze(directory, documents)


if __name__ == "__main__":
    main()
