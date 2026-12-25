"""The creating thread must not outlive itself as a Java non-daemon thread."""

import sys

import pytest

from tests.nested_pytest import run_bounded


_CHILD = """
import logging
logging.disable(logging.CRITICAL)
from argumentation_analysis.core.jvm_setup import initialize_jvm
assert initialize_jvm()
import jpype.config
jpype.config.destroy_jvm = True
print('initialized', flush=True)
"""


@pytest.mark.jpype
def test_jvm_creator_can_exit_with_native_destroy():
    result = run_bounded(
        [sys.executable, "-c", _CHILD],
        90,
        failure="JVM native destroy did not finish after initialization",
    )
    assert "initialized" in result.stdout
    assert result.returncode == 0, result.stderr[-2000:]


@pytest.mark.parametrize("java_call", [False, True])
def test_temporary_creator_thread_can_exit_with_native_destroy(java_call):
    child = """
import logging
import threading
logging.disable(logging.CRITICAL)
from argumentation_analysis.core.jvm_setup import initialize_jvm
result = []
def worker():
    ok = initialize_jvm()
    import jpype
    if JAVA_CALL:
        ok = ok and bool(jpype.JClass('java.lang.System').getProperty('java.version'))
    result.append(ok)
thread = threading.Thread(target=worker)
thread.start()
thread.join()
assert result == [True]
import jpype.config
assert jpype.config.destroy_jvm
print('initialized', flush=True)
"""
    result = run_bounded(
        [sys.executable, "-c", "JAVA_CALL = " + repr(java_call) + "\n" + child],
        90,
        failure="JVM native destroy blocked after temporary creator exited",
    )
    assert "initialized" in result.stdout
    assert result.returncode == 0, result.stderr[-2000:]


def test_sync_api_dependency_can_start_jvm_in_temporary_thread():
    child = """
import logging
import threading
logging.disable(logging.CRITICAL)
from api import dependencies
from argumentation_analysis.core import jvm_setup
# Isolate the service constructor; the dependency and JVM start remain real.
dependencies.DungAnalysisService = lambda: 'service'
result = []
thread = threading.Thread(target=lambda: result.append(dependencies.get_dung_analysis_service()))
thread.start()
thread.join()
assert result == ['service']
assert jvm_setup.is_jvm_started()
import jpype.config
assert jpype.config.destroy_jvm
print('dependency initialized', flush=True)
"""
    result = run_bounded(
        [sys.executable, "-c", child],
        90,
        failure="JVM native destroy blocked after API dependency returned",
    )
    assert "dependency initialized" in result.stdout
    assert result.returncode == 0, result.stderr[-2000:]


def test_temporary_creator_detached_when_configuration_fails():
    child = """
import logging
import threading
logging.disable(logging.CRITICAL)
from argumentation_analysis.core import jvm_setup

def fail():
    raise RuntimeError('synthetic configuration failure')

jvm_setup._configure_external_tools = fail
result = []
thread = threading.Thread(target=lambda: result.append(jvm_setup.initialize_jvm()))
thread.start()
thread.join()
assert result == [False]
print('configuration failed after start', flush=True)
"""
    result = run_bounded(
        [sys.executable, "-c", child],
        90,
        failure="JVM native destroy blocked after configuration failure",
    )
    assert "configuration failed after start" in result.stdout
    assert result.returncode == 0, result.stderr[-2000:]
