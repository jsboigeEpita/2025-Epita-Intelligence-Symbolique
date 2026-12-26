"""Rules shared by the unit tests."""

import pytest


@pytest.fixture(autouse=True)
def _jvm_marked_tests_need_a_real_jvm(request: pytest.FixtureRequest) -> None:
    """Skip a test marked as needing the JVM when the session is disabled (#4187).

    ``--disable-jvm-session`` replaces ``jpype`` with a ``MagicMock``. Every Java
    answer is then a mock object, truthy whatever was asked: the native SAT
    solvers "found" ``a`` and ``not a`` satisfiable together. A test marked as
    needing the JVM cannot decide anything there.
    """
    if request.config.getoption("--disable-jvm-session") and any(
        request.node.get_closest_marker(name)
        for name in ("jpype", "jvm", "real_jpype", "tweety")
    ):
        pytest.skip(
            "--disable-jvm-session: jpype is a mock, this test needs a real JVM"
        )
