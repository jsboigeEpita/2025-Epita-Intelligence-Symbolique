# -*- coding: utf-8 -*-
"""#2894: the native exit hook and JVM destruction remain enabled.

A bounded child checks both configuration and clean interpreter exit.
The original workaround disabled native destruction; creator-thread
lifecycle is now exercised separately by test_jvm_creator_thread_2894.
"""

import sys
from unittest.mock import MagicMock

import pytest

from tests.nested_pytest import run_bounded

_jpype_is_mocked = isinstance(sys.modules.get("jpype"), MagicMock)

pytestmark = [
    pytest.mark.skipif(
        _jpype_is_mocked,
        reason="#2894 test requires the real JVM (jpype mocked by --disable-jvm-session)",
    ),
]

# A start and a clean exit take about 15 s here; the hook adds a few seconds
# on fuller seats (2-3 s measured on ai-01). Well above both.
_BOUND = 120

_CHILD = """
import logging
logging.disable(logging.CRITICAL)
from argumentation_analysis.core.jvm_setup import initialize_jvm
ok = initialize_jvm()
import jpype.config
print("cfg", ok, bool(jpype.config.onexit), bool(jpype.config.destroy_jvm), flush=True)
"""


def test_the_exit_shutdown_is_armed_in_its_non_blocking_form():
    done = run_bounded(
        [sys.executable, "-c", _CHILD],
        _BOUND,
        failure="the #2894 hang: the process did not exit",
    )
    cfg = next((l for l in done.stdout.splitlines() if l.startswith("cfg ")), None)
    assert cfg is not None, done.stdout + done.stderr[-2000:]
    _, ok, onexit, destroy = cfg.split()
    assert ok == "True", done.stderr[-2000:]
    # The mechanism half: the workaround left the hook disabled.
    assert onexit == "True", "#2894: the native exit hook must stay armed"
    assert destroy == "True", "#2894: native JVM destruction must remain enabled"
    # The behaviour half: the hook runs at exit and returns.
    assert done.returncode == 0, done.stderr[-2000:]
