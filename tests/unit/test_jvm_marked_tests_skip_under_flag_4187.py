"""#4187: a unit test that needs the JVM skips under ``--disable-jvm-session``.

``jpype`` is a ``MagicMock`` there. Before the fix, the four tests run below
failed: the native SAT solvers answered "satisfiable" for a contradiction, and
the clingo test got an answer set from a JVM that did not exist. The fifth is
marked ``real_jpype`` only (#4196).
"""

import sys

from tests.nested_pytest import run_bounded

ARGUMENTATION = "tests/unit/argumentation_analysis"
TARGETS = (
    f"{ARGUMENTATION}/agents/core/logic/test_native_sat_decides_1798.py"
    "::TestNativeSatDecides::test_solver_decides_and_discriminates",
    f"{ARGUMENTATION}/orchestration/test_asp_jvm_empty_models_2626.py"
    "::test_empty_models_from_a_failed_binary_are_not_a_verdict",
    f"{ARGUMENTATION}/agents/core/logic/test_1178_handler_fixes.py"
    "::TestSocialHandlerFix::test_iss_reasoner_produces_social_strength",
)


def test_jvm_marked_unit_tests_skip_when_the_jvm_is_disabled() -> None:
    run = run_bounded(  # type: ignore[no-untyped-call]
        [sys.executable, "-X", "utf8", "-m", "pytest", *TARGETS]
        + ["--disable-jvm-session", "-q", "-p", "no:cacheprovider"]
    )

    summary = run.stdout.strip().splitlines()[-1]
    assert run.returncode == 0, run.stdout[-3000:]
    assert "5 skipped" in summary and "passed" not in summary, summary
