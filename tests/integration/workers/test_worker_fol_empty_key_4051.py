"""An explicitly empty caller key must not block keyless FOL tests (#4051)."""

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
MODULE = "tests/integration/workers/test_worker_fol_tweety.py"


def test_empty_keys_run_tweety_and_skip_live_llm():
    env = os.environ.copy()
    for name in (
        "OPENAI_API_KEY",
        "OPENROUTER_API_KEY",
        "OPENROUTER_BASE_URL",
        "SELF_HOSTED_LLM_ENDPOINT",
        "GITHUB_TOKEN",
    ):
        env[name] = ""
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            f"{MODULE}::TestFOLTweetyCompatibility::test_programmatic_belief_set_creation_and_consistency",
            f"{MODULE}::TestRealTweetyFOLAnalysis::test_end_to_end_fol_syllogism_with_llm",
            "-q",
        ],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert result.returncode == 0, result.stdout[-4000:] + result.stderr[-4000:]
    assert "1 passed, 1 skipped" in result.stdout
