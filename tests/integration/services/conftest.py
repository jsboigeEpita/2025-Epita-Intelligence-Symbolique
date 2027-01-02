"""Fixtures of the web orchestrator tests, for the four files that came from ``webapp/``.

#4468: ``test_full_webapp_lifecycle``, ``test_logging_isolation``,
``test_posix_signal_registration`` and ``test_signal_handling`` were moved
here because the gate runs this directory and not ``tests/integration/webapp/``.
They are imported here as top-level modules (this directory has no
``__init__.py``), so a relative import of their fixtures would not resolve.

The two fixtures keep ONE definition, in the directory that still holds the
tests needing a browser or a second boot: nothing is copied, nothing is
defined twice.
"""

from tests.integration.webapp.conftest import (  # noqa: F401
    test_config_path,
    webapp_config,
)
