# -*- coding: utf-8 -*-
"""#4214: a batch whose Java machine does not start runs nothing.

A panel cycle in a fresh clone went on although no JVM could start: every
formal phase was recorded as failed, and the cause was found hours later. The
batch now asks the question of a child process before the first document.

The refusals are driven with a doubled child process. One test, marked
``jpype``, runs the real check.
"""

import importlib.util
import json
import logging
import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from argumentation_analysis.core import jvm_preflight

_jpype_is_mocked = isinstance(sys.modules.get("jpype"), MagicMock)

SCRIPT = (
    Path(__file__).resolve().parents[2] / "scripts" / "dataset" / "run_corpus_batch.py"
)

# The child's module, written out: the launch census of #1853 reads a string.
PREFLIGHT = "argumentation_analysis.core.jvm_preflight"

NOTHING_INSTALLED = "java preflight: Aucun environnement Java valide trouvé. Arrêt.\n"
MARKER_LEFT_BEHIND = (
    "java preflight: libs/tweety porte .assembly-incomplete: assemblage "
    "interrompu, refus de demarrer dessus.\n"
    "java preflight: Échec du téléchargement des JARs Tweety. Arrêt.\n"
)

DEFINITIONS = [
    {
        "source_name": "Synthetic Source",
        "extracts": [{"extract_text": "A synthetic document."}],
    }
]


def _load_runner(kb_root: Path):
    spec = importlib.util.spec_from_file_location(
        "run_corpus_batch_under_test_4214", SCRIPT
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.DEFAULT_KB = kb_root
    return module


@pytest.fixture()
def runner(monkeypatch, tmp_path):
    """The batch on a synthetic corpus: no .env, no dataset, no pipeline."""
    module = _load_runner(tmp_path / "kb")
    module.loaded = []
    monkeypatch.setattr("dotenv.load_dotenv", lambda *a, **k: None)
    monkeypatch.delenv("DISABLE_JAVA_LOGIC", raising=False)
    monkeypatch.setenv("TEXT_CONFIG_PASSPHRASE", "synthetic")
    monkeypatch.setenv("OPAQUE_ID_SALT", "synthetic-test-salt-4214")
    monkeypatch.setattr(
        "argumentation_analysis.core.utils.crypto_utils.derive_encryption_key",
        lambda passphrase: b"synthetic-key",
    )

    def _load(**kwargs):
        module.loaded.append(kwargs)
        return DEFINITIONS

    monkeypatch.setattr(
        "argumentation_analysis.core.io_manager.load_extract_definitions", _load
    )
    yield module
    # ``--without-java`` sets the variable for the process: not for the session.
    module.os.environ.pop("DISABLE_JAVA_LOGIC", None)


def _double_child(monkeypatch, returncode: int, stderr: str = ""):
    """Answer for the preflight child only; ``git`` and the rest run."""
    seen = []
    real = subprocess.run

    def _run(command, **kwargs):
        if PREFLIGHT not in command:
            return real(command, **kwargs)
        seen.append((command, kwargs))
        return subprocess.CompletedProcess(command, returncode, "", stderr)

    monkeypatch.setattr(jvm_preflight.subprocess, "run", _run)
    return seen


@pytest.mark.parametrize(
    "said, cause",
    [
        (NOTHING_INSTALLED, "Aucun environnement Java valide"),
        (MARKER_LEFT_BEHIND, ".assembly-incomplete"),
    ],
    ids=["nothing-installed", "marker-left-behind"],
)
def test_no_java_no_document(runner, monkeypatch, tmp_path, caplog, said, cause):
    seen = _double_child(monkeypatch, 1, said)
    documents = []

    async def _spy(**kwargs):
        documents.append(kwargs)

    monkeypatch.setattr(runner, "_run_single", _spy)
    caplog.set_level(logging.INFO)

    rc = runner.main(["--output-dir", str(tmp_path / "sigs")])

    assert rc != 0
    assert cause in caplog.text, "the refusal does not name its cause"
    assert "--without-java" in caplog.text
    assert runner.loaded == [], "the dataset was read before the refusal"
    assert documents == [], "a document was run although Java does not start"
    command, _ = seen[0]
    assert command[1:] == ["-m", PREFLIGHT]


def test_a_start_that_hangs_is_a_refusal(monkeypatch):
    def _hang(command, **kwargs):
        raise subprocess.TimeoutExpired(command, kwargs["timeout"])

    monkeypatch.setattr(jvm_preflight.subprocess, "run", _hang)

    answer = jvm_preflight.check_java(timeout=7)

    assert not answer.started
    assert "7 s" in answer.reason


def test_a_variable_set_without_the_option_is_refused(
    runner, monkeypatch, tmp_path, caplog
):
    """Java switched off in the environment is Java missing, not declined."""
    monkeypatch.setenv("DISABLE_JAVA_LOGIC", "1")
    seen = _double_child(monkeypatch, 0)

    rc = runner.main(["--output-dir", str(tmp_path / "sigs")])

    assert rc != 0
    assert "DISABLE_JAVA_LOGIC" in caplog.text
    assert seen == [] and runner.loaded == []


@pytest.mark.parametrize("without_java", [False, True], ids=["java", "declined"])
def test_the_recorded_document_says_java_was_declined(
    runner, monkeypatch, tmp_path, without_java
):
    seen = _double_child(monkeypatch, 0)
    original = runner._run_single

    async def _pipeline(text, **kwargs):
        return {"state_snapshot": {"seen": True}, "analysis_outcome": {"status": "ok"}}

    async def _doubled(**kwargs):
        return await original(**kwargs, pipeline_fn=_pipeline, sanitize_fn=dict)

    monkeypatch.setattr(runner, "_run_single", _doubled)
    monkeypatch.setattr(runner, "environment_manifest", lambda: {})
    monkeypatch.setattr(runner, "render_environment_stamp", lambda _: "stamp")
    monkeypatch.setattr(runner, "projection_from_state", lambda _: {})
    root = tmp_path / "out"
    argv = ["--run-output-root", str(root)]

    rc = runner.main(argv + ["--without-java"] if without_java else argv)

    assert rc == 0
    assert len(seen) == (0 if without_java else 1)
    (dump,) = (root / "state_dumps").glob("state_full_*.json")
    (signature,) = (root / "signatures").glob("signature_*.json")
    state = json.loads(dump.read_text(encoding="utf-8"))
    provenance = json.loads(signature.read_text(encoding="utf-8"))["provenance"]
    expected = "declined" if without_java else None
    assert state.get("java_machine") == expected
    assert provenance.get("java_machine") == expected


@pytest.mark.jpype
@pytest.mark.skipif(
    _jpype_is_mocked,
    reason="Requires real JVM (--disable-jvm-session mocks jpype)",
)
def test_the_real_check_answers_yes_on_a_complete_checkout():
    """The child starts a real JVM; a checkout that cannot says why."""
    answer = jvm_preflight.check_java()

    assert answer.started, answer.reason
