"""A JavaScript package of this repository never depends on a folder above it (#4411).

The web page declared the whole checkout as a dependency (``file:../../..``).
``npm install`` turned that line into a link, inside ``node_modules``, to the
root of the repository. No source file used it. On 01/01/2027 a copy of
``node_modules`` followed the link and copied the repository into itself until
the disk was full.

The guard reads every tracked ``package.json`` and ``package-lock.json``.
"""

import json
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
PAGE = "services/web_api/interface-web-argumentative"
SECTIONS = (
    "dependencies",
    "devDependencies",
    "optionalDependencies",
    "peerDependencies",
)
LOCAL = ("file:", "link:", "portal:")


def _leaves(folder: Path, target: str) -> bool:
    """True when ``target``, read from ``folder``, is not below ``folder``."""
    here = folder.resolve()
    there = (folder / target).resolve()
    return here not in there.parents


def outside(package: Path) -> list:
    """What a ``package.json`` or a lock takes from outside its own folder."""
    data = json.loads(package.read_text(encoding="utf-8"))
    folder, found = package.parent, []
    for holder in [data, *data.get("packages", {}).values()]:
        for section in SECTIONS:
            for name, spec in (holder.get(section) or {}).items():
                for prefix in LOCAL:
                    if str(spec).startswith(prefix) and _leaves(
                        folder, spec[len(prefix) :]
                    ):
                        found.append(f"{name} -> {spec}")
    for key, entry in data.get("packages", {}).items():
        if key and _leaves(folder, key):
            found.append(f"lock entry {key}")
        if entry.get("link") and _leaves(folder, str(entry.get("resolved", ""))):
            found.append(f"link {key} -> {entry.get('resolved')}")
    return found


def _tracked() -> list:
    listed = subprocess.run(
        ["git", "-C", str(ROOT), "ls-files", "*package.json", "*package-lock.json"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split("\n")
    return [name for name in listed if name]


def test_the_guard_reads_the_page():
    assert f"{PAGE}/package.json" in _tracked()
    assert f"{PAGE}/package-lock.json" in _tracked()


def test_no_tracked_package_leaves_its_folder():
    found = {name: outside(ROOT / name) for name in _tracked()}
    assert {name: what for name, what in found.items() if what} == {}


@pytest.mark.parametrize("prefix", LOCAL)
def test_a_dependency_on_the_checkout_is_seen(tmp_path, prefix):
    page = tmp_path / "web" / "page"
    page.mkdir(parents=True)
    package = page / "package.json"
    package.write_text(
        json.dumps({"dependencies": {"repo": f"{prefix}../.."}}), encoding="utf-8"
    )
    assert outside(package) == [f"repo -> {prefix}../.."]


def test_the_lock_of_such_a_dependency_is_seen(tmp_path):
    page = tmp_path / "web" / "page"
    page.mkdir(parents=True)
    lock = page / "package-lock.json"
    lock.write_text(
        json.dumps(
            {
                "packages": {
                    "": {"dependencies": {"repo": "file:../.."}},
                    "../..": {"name": "repo"},
                    "node_modules/repo": {"resolved": "../..", "link": True},
                }
            }
        ),
        encoding="utf-8",
    )
    assert outside(lock) == [
        "repo -> file:../..",
        "lock entry ../..",
        "link node_modules/repo -> ../..",
    ]


def test_a_package_kept_below_its_folder_is_accepted(tmp_path):
    package = tmp_path / "package.json"
    package.write_text(
        json.dumps({"dependencies": {"own": "file:./vendor/own", "react": "^18.2.0"}}),
        encoding="utf-8",
    )
    assert outside(package) == []
