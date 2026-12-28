"""Does the Java machine start? Asked of a child process, before a batch (#4214).

A batch whose Java machine cannot start still runs: every formal phase is then
recorded as failed, document after document, and the cause is found hours later.
The question is put to a child process, so the batch keeps its own import order
(torch before jpype on Windows) and no JVM is started in it.

Alone, to test a clone before a night run::

    python -m argumentation_analysis.core.jvm_preflight
"""

from __future__ import annotations

import logging
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import List, Mapping, Optional

REPO_ROOT = Path(__file__).resolve().parents[2]
PREFLIGHT_MODULE = "argumentation_analysis.core.jvm_preflight"
#: A checkout without its jars assembles them on the first start.
PREFLIGHT_TIMEOUT_S = 900.0
REASON_LINES = 8


@dataclass(frozen=True)
class JavaPreflight:
    """Whether the Java machine starts and, when it does not, why."""

    started: bool
    reason: str = ""


def check_java(
    env: Optional[Mapping[str, str]] = None,
    *,
    python: str = sys.executable,
    timeout: float = PREFLIGHT_TIMEOUT_S,
) -> JavaPreflight:
    """Start the Java machine in a child process with ``env`` (default: ours)."""
    child_env = dict(os.environ if env is None else env)
    child_env["PYTHONIOENCODING"] = "utf-8"
    try:
        child = subprocess.run(
            [python, "-m", PREFLIGHT_MODULE],
            cwd=REPO_ROOT,
            env=child_env,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return JavaPreflight(False, f"the start did not finish in {timeout:.0f} s")
    if child.returncode == 0:
        return JavaPreflight(True)
    lines = [
        line for line in f"{child.stdout}\n{child.stderr}".splitlines() if line.strip()
    ]
    tail = "\n".join(lines[-REASON_LINES:]) or "the child process printed nothing"
    return JavaPreflight(False, f"exit code {child.returncode}\n{tail}")


class _Reasons(logging.Handler):
    """The warnings and errors of the start, to be said last."""

    def __init__(self) -> None:
        super().__init__(logging.WARNING)
        self.lines: List[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.lines.append(record.getMessage())


def main() -> int:
    """The child: start the Java machine and say whether it did."""
    reasons = _Reasons()
    logging.getLogger().addHandler(reasons)
    from argumentation_analysis.core.jvm_setup import initialize_jvm

    if initialize_jvm():
        print("java preflight: the Java machine starts")
        return 0
    said = reasons.lines[-REASON_LINES:] or ["initialize_jvm() returned False"]
    for line in said:
        print(f"java preflight: {line}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    code = main()
    sys.stdout.flush()
    sys.stderr.flush()
    # The answer is given. A JVM teardown that fails at exit must not turn a
    # start that worked into a refusal, so the interpreter is not torn down.
    os._exit(code)
