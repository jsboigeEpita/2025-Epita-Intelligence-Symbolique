"""Importing the arena record first must not lose the synthesis package (#4027)."""

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[5]
_PROBE = """
import logging
import sys

class Capture(logging.Handler):
    def __init__(self):
        super().__init__(logging.WARNING)
        self.messages = []
    def emit(self, record):
        self.messages.append(record.getMessage())

capture = Capture()
logging.getLogger().addHandler(capture)
import argumentation_analysis.reporting.restitution.arena_record
import argumentation_analysis.agents.core as core
assert hasattr(core, 'synthesis'), capture.messages
assert 'argumentation_analysis.agents.core.synthesis' in sys.modules
from argumentation_analysis.agents.core.synthesis import DeepSynthesisAgent
assert DeepSynthesisAgent
assert not [m for m in capture.messages if 'synthesis' in m or 'partially initialized' in m], capture.messages
"""


def test_arena_record_first_preserves_synthesis():
    env = os.environ.copy()
    env["PYTHONNOUSERSITE"] = "1"
    result = subprocess.run(
        [sys.executable, "-c", _PROBE],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stdout + result.stderr
