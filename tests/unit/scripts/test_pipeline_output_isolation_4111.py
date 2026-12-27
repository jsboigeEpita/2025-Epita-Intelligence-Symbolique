"""Offline concurrent producer witness for isolated batch outputs."""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

HELPER = r"""
import asyncio, json, os, pathlib, sys, time, types
from scripts.dataset import run_corpus_batch as batch
import dotenv

a, root, shared, barrier = sys.argv[1:]
root, shared, barrier = map(pathlib.Path, (root, shared, barrier))
batch.DEFAULT_KB = shared
# The writer lock (#4111 slice 2) refuses a second producer on one knowledge
# base. This witness is about the outputs staying apart, so it steps around it.
batch.hold_for_life = lambda kb_root: True
# #4214 — no Java start either: the pipeline here is a double.
batch._java_starts = lambda: True
dotenv.load_dotenv = lambda *a, **k: None
os.environ['TEXT_CONFIG_PASSPHRASE'] = 'synthetic-only'
crypto = types.ModuleType('argumentation_analysis.core.utils.crypto_utils')
crypto.derive_encryption_key = lambda _: b'synthetic'
sys.modules[crypto.__name__] = crypto
io = types.ModuleType('argumentation_analysis.core.io_manager')
io.load_extract_definitions = lambda **kwargs: [{}]
sys.modules[io.__name__] = io
batch.expand_corpus = lambda *args: ([{'full_text':'synthetic', 'source_name':'synthetic', 'opaque_id':'doc', 'source_opaque_id':'src', 'metadata':{}}], [], 0)
batch.provenance_block = lambda **kwargs: {}
batch.environment_manifest = lambda: {}
batch.render_environment_stamp = lambda _: 'fake environment'
batch.projection_from_state = lambda _: {}
original = batch._run_single

async def fake_pipeline(text, **kwargs):
    value = (batch.DEFAULT_KB / 'input.json').read_text(encoding='utf-8')
    kwargs['checkpoint_callback']({}, {})
    (barrier / (a + '.ready')).write_text('ready')
    deadline = time.monotonic() + 30
    while not (barrier / 'go').exists():
        if time.monotonic() > deadline:
            raise TimeoutError('barrier')
        await asyncio.sleep(.05)
    return {'state_snapshot': {'producer': a, 'input': value}}

async def fake_run(**kwargs):
    return await original(**kwargs, pipeline_fn=fake_pipeline, sanitize_fn=lambda state: state)

batch._run_single = fake_run
sys.exit(batch.main(['--run-output-root', str(root), '--resume']))
"""


def test_two_actual_batch_producers_keep_outputs_and_shared_input_separate(tmp_path):
    shared, barrier = tmp_path / "kb", tmp_path / "barrier"
    shared.mkdir()
    barrier.mkdir()
    (shared / "input.json").write_text("shared input", encoding="utf-8")
    roots = [tmp_path / "output-a", tmp_path / "output-b"]
    env = dict(os.environ)
    repo = Path(__file__).resolve().parents[3]
    env["PYTHONPATH"] = str(repo) + os.pathsep + env.get("PYTHONPATH", "")
    processes = [
        subprocess.Popen(
            [sys.executable, "-c", HELPER, label, str(root), str(shared), str(barrier)],
            cwd=repo,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        for label, root in zip(("a", "b"), roots)
    ]
    try:
        deadline = time.monotonic() + 30
        while not all((barrier / (label + ".ready")).exists() for label in ("a", "b")):
            if any(process.poll() is not None for process in processes):
                raise AssertionError([p.communicate(timeout=5) for p in processes])
            if time.monotonic() > deadline:
                raise TimeoutError("concurrent producers did not reach barrier")
            time.sleep(0.05)
        for root in roots:
            assert (root / "checkpoints" / "doc.checkpoint.json").is_file()
        assert not (shared / "checkpoints").exists()
        (barrier / "go").write_text("go")
        for process in processes:
            stdout, stderr = process.communicate(timeout=30)
            assert process.returncode == 0, (stdout, stderr)
        for label, root in zip(("a", "b"), roots):
            state = json.loads(
                (root / "state_dumps" / "state_full_doc.json").read_text()
            )
            sig = json.loads((root / "signatures" / "signature_doc.json").read_text())
            assert (state["producer"], sig["state"]["producer"]) == (label, label)
            assert state["input"] == sig["state"]["input"] == "shared input"
        assert (shared / "input.json").read_text() == "shared input"
        assert not (shared / "state_dumps").exists()
        assert not (shared / "signatures").exists()
    finally:
        for process in processes:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=10)
