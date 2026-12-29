"""Né-rouge guard for #2130 — importing ``core.environment`` must load the .env.

Measured on the pristine tree (base ``14fbe867``): the module's import-time block
advertised an essential ``ensure_env()`` call ("NE JAMAIS DÉSACTIVER") around a
bare ``pass`` — the auto-load was a dead path. Every consumer importing the module
for "Auto-activation environnement intelligent" (agent adapters, service_manager,
group_chat, validation scripts) got **nothing**: ``SELF_HOSTED_LLM_*`` and friends
stayed absent from ``os.environ`` and the self-hosted fallacy phase reported
"not configured" on seats whose ``.env`` was fully populated.

Instrument: a subprocess imports the module with the very variables scrubbed from
its inherited environment, then reports their presence. The guard proves the module
did the loading — not process inheritance. Skips cleanly where no ``.env`` exists
(CI), mirroring the repo's "tests auto-skip without API keys" convention.

#4334: the oracle is PRESENCE in ``os.environ``, never truthiness. A name declared
empty in the ``.env`` (``NAME=""`` — the usual way to say "not configured here") is
loaded as an empty value: the loader did its job, and a truthiness oracle read it
as a dead auto-load. The census comes from the loader's own parser, so what is
declared and what must be loaded cannot disagree. A witness that depends on no
seat's ``.env`` locks the distinction: present-and-empty is not absent.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from dotenv import dotenv_values

from argumentation_analysis.config import env_loader as _env_loader

REPO_ROOT = Path(__file__).resolve().parents[2]
ENV_FILE = REPO_ROOT / ".env"

_PROBE = r"""
import json, os, sys
repo = sys.argv[1]
names = sys.argv[2].split(",")
sys.path.insert(0, repo)
def seen():
    return {k: {"present": k in os.environ, "truthy": bool(os.environ.get(k))} for k in names}
before = seen()
import argumentation_analysis.core.environment  # noqa: F401 — the side effect under test
after = seen()
print("PROBE_RESULT=" + json.dumps({"before": before, "after": after}))
"""

_WITNESS_PROBE = r"""
import json, os, sys
sys.path.insert(0, sys.argv[1])
from argumentation_analysis.config.env_loader import load_env_file
load_env_file(sys.argv[2], fill_only=True)
names = sys.argv[3].split(",")
# None (JSON null) is "absent": an empty string is a name that is present and empty.
print("PROBE_RESULT=" + json.dumps({n: os.environ.get(n) for n in names}))
"""


def _declared_env() -> dict[str, bool]:
    """What the repo .env declares, name by name: whether the declaration is empty.

    Read with the loader's own parser, so the census and the load cannot
    disagree. The values never leave this function: only the emptiness of each
    declaration is kept. A name the file lists without a value is one the
    loader does not fill, and is left out.
    """
    declared: dict[str, bool] = {}
    for name, value in dotenv_values(str(ENV_FILE)).items():
        if value is not None:
            declared[name] = value == ""
    return declared


def test_import_loads_the_declared_env_2130():
    """The import fills every declared .env name a bare caller did not set.

    The scrub drops #3019's carrier (``CALLER_EMPTY_NAMES``) along with the
    declared names: this caller neutralised nothing, and a surviving carrier
    would re-assert the scrubbed names as "" in the child — caller-set, so
    .env correctly leaves them empty and the probe would misread that as a
    dead auto-load.

    #4334 — the oracle is presence. A name absent after the import was not
    loaded (the dead path of #2130). A name present and empty is declared
    empty in the .env, and the loader filled it as such. The two are reported
    apart: the declared-empty ones are never counted as missing, and a name
    declared with a value that comes out empty is.
    """
    if not ENV_FILE.is_file():
        pytest.skip("no repo .env on this seat (CI) — nothing to autoload")

    declared = _declared_env()
    names = [n for n in declared if n != "E2E_TESTING_MODE"]
    assert names, "the .env declares no variable — the probe would measure nothing"

    drop = set(names) | {_env_loader._CALLER_EMPTY_NAMES_VAR}
    env = {k: v for k, v in os.environ.items() if k not in drop}
    env["PYTHONIOENCODING"] = "utf-8"
    proc = subprocess.run(
        [sys.executable, "-c", _PROBE, str(REPO_ROOT), ",".join(names)],
        capture_output=True,
        text=True,
        env=env,
        cwd=str(REPO_ROOT),
        timeout=120,
    )
    marker = [l for l in proc.stdout.splitlines() if l.startswith("PROBE_RESULT=")]
    assert marker, (
        f"probe produced no result — stdout tail: {proc.stdout[-400:]!r}, "
        f"stderr tail: {proc.stderr[-400:]!r}"
    )
    probe = json.loads(marker[-1][len("PROBE_RESULT=") :])

    scrubbed = {k for k, seen in probe["before"].items() if not seen["present"]}
    assert scrubbed == set(names), (
        f"control failed: these vars leaked into the scrubbed subprocess: "
        f"{sorted(set(names) - scrubbed)}"
    )
    after = probe["after"]
    missing = sorted(n for n in names if not after[n]["present"])
    assert not missing, (
        "importing argumentation_analysis.core.environment left these declared "
        f".env variables out of os.environ: {missing} — the auto-load is a dead "
        "path and self-hosted phases report 'not configured' on populated seats "
        "(#2130)"
    )
    # What a declared-empty variable means, said apart: present, and empty.
    declared_empty = sorted(n for n in names if declared[n])
    empty_after = sorted(n for n in names if not after[n]["truthy"])
    assert empty_after == declared_empty, (
        "after the import, the names that are empty are not the ones declared "
        f"empty in the .env — declared empty: {declared_empty}; empty in "
        f"os.environ: {empty_after}. A declared-empty variable is present and "
        "empty: that is the loader doing its job. A variable declared with a "
        "value that comes out empty is not."
    )


def test_a_declared_empty_variable_is_loaded_present_and_empty_4334(
    tmp_path: Path,
) -> None:
    """The witness of #4334 — it holds on a seat with no .env of its own.

    The loader is given a file of its own: one name declared with a value, one
    declared empty. Both must be in ``os.environ`` afterwards — the first with
    its value, the second empty. A loader that skipped the empty declaration
    (absent), or that filled it with something, turns this red.
    """
    filled, empty = "WITNESS_4334_FILLED", "WITNESS_4334_EMPTY"
    env_file = tmp_path / ".env"
    env_file.write_text(f'{filled}="a-value"\n{empty}=""\n', encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if k not in (filled, empty)}
    env["PYTHONIOENCODING"] = "utf-8"
    proc = subprocess.run(
        [
            sys.executable,
            "-c",
            _WITNESS_PROBE,
            str(REPO_ROOT),
            str(env_file),
            f"{filled},{empty}",
        ],
        capture_output=True,
        text=True,
        env=env,
        cwd=str(REPO_ROOT),
        timeout=120,
    )
    marker = [l for l in proc.stdout.splitlines() if l.startswith("PROBE_RESULT=")]
    assert marker, (
        f"probe produced no result — stdout tail: {proc.stdout[-400:]!r}, "
        f"stderr tail: {proc.stderr[-400:]!r}"
    )
    seen = json.loads(marker[-1][len("PROBE_RESULT=") :])
    # ``None`` is "absent": a declared-empty name loaded as present reads ``""``.
    assert seen == {filled: "a-value", empty: ""}, seen


def test_import_does_not_raise_without_conda_gate():
    """The autoload must stay safe outside an activated conda shell.

    ensure_env() raises RuntimeError when CONDA_DEFAULT_ENV is unset — the
    import-time path must never carry that gate (that is why the original
    auto-execution was defused into ``pass``).

    #3019 carrier: indifferent — only CONDA_DEFAULT_ENV is dropped and the
    assertion is that the import survives, so carried ""-re-assertions in the
    child change nothing here.
    """
    if not ENV_FILE.is_file():
        pytest.skip("no repo .env on this seat (CI)")
    env = {k: v for k, v in os.environ.items() if k != "CONDA_DEFAULT_ENV"}
    env["PYTHONIOENCODING"] = "utf-8"
    proc = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys; sys.path.insert(0, sys.argv[1]); "
            "import argumentation_analysis.core.environment; print('IMPORT_OK')",
            str(REPO_ROOT),
        ],
        capture_output=True,
        text=True,
        env=env,
        cwd=str(REPO_ROOT),
        timeout=120,
    )
    assert (
        "IMPORT_OK" in proc.stdout
    ), f"import crashed outside a conda shell — stderr tail: {proc.stderr[-400:]!r}"
