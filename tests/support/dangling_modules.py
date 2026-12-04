# -*- coding: utf-8 -*-
"""#3849 — a mocked ``sys.modules`` window leaves no module dangling on its package.

``patch.dict(sys.modules, …)`` restores the entry snapshot on exit. A module
imported INSIDE the window therefore leaves ``sys.modules`` while the
attribute its import set on the parent package survives: a dangling module
(#1870). The two consumers of that module then resolve it differently —
``mock.patch`` walks the attributes, production imports through
``sys.modules`` — so the patch lands on an object production never uses, and
the test that follows runs the REAL module (#3840).

The repair is written ONCE, here, for every file that opens such a window:

* ``mocked_sys_modules_window(mapping)`` is the window itself: the
  ``patch.dict(sys.modules, mapping)`` a test would write, closed without a
  dangling module;
* ``mocked_sys_modules_patcher(mapping)`` is the same window in its
  ``.start()`` / ``.stop()`` form, the sweep hung on ``stop()``;
* ``evict_dangling_project_modules()`` is the sweep behind both, for a file
  that opens the window by other means and evicts in its own teardown.

All three are opt-in. A suite-wide ``autouse`` sweep would walk ``sys.modules``
around every one of the ~24k tests, most of which open no such window.

``tests/unit/argumentation_analysis/test_mock_sys_modules_window_guard_3849.py``
censuses the windows of the test tree and reddens on one that does not go
through this module.

Only the project's own modules are scanned: a third-party package may hold a
module object it never registered. ``PROJECT_ROOTS`` is the single place that
names the project's packages.

Seat free: no key, no network, no JVM.
"""

from __future__ import annotations

import sys
from contextlib import contextmanager
from types import ModuleType
from typing import Any, Iterator, Mapping
from unittest.mock import patch

PROJECT_ROOTS = ("argumentation_analysis", "config")


def _is_project_name(name: object) -> bool:
    """Whether a module name belongs to the project.

    The root must be the whole first segment: ``configparser`` is not a
    project module of the ``config`` package.
    """
    if not isinstance(name, str):
        return False
    return any(name == root or name.startswith(f"{root}.") for root in PROJECT_ROOTS)


def dangling_project_modules() -> list[str]:
    """The project modules left dangling on a package attribute.

    Each is reported as ``parent.attribute``. A module dangles when a package
    of the project holds it as an attribute while ``sys.modules`` no longer
    lists it — the state ``patch.dict`` leaves behind.
    """
    dangling = []
    for parent_name, parent in list(sys.modules.items()):
        if not _is_project_name(parent_name):
            continue
        if not isinstance(parent, ModuleType):
            continue  # a ``None`` entry is an import made to fail
        for attribute, value in list(vars(parent).items()):
            if not isinstance(value, ModuleType):
                continue
            if not _is_project_name(value.__name__):
                continue
            if value.__name__ in sys.modules:
                continue
            dangling.append(f"{parent_name}.{attribute}")
    return sorted(dangling)


def evict_dangling_project_modules() -> list[str]:
    """Drop every project module left dangling on a package attribute.

    Deleting the attribute lets the next import re-execute the module instead
    of resolving the stale one. Safe once ``patch.dict`` has exited: nothing
    re-inserts the stale object afterwards. Returns what it evicted, as
    ``parent.attribute``.
    """
    evicted = []
    for parent_name, parent in list(sys.modules.items()):
        if not _is_project_name(parent_name):
            continue
        if not isinstance(parent, ModuleType):
            continue  # a ``None`` entry is an import made to fail
        for attribute, value in list(vars(parent).items()):
            if not isinstance(value, ModuleType):
                continue
            if not _is_project_name(value.__name__):
                continue
            if value.__name__ in sys.modules:
                continue
            delattr(parent, attribute)
            evicted.append(f"{parent_name}.{attribute}")
    return sorted(evicted)


@contextmanager
def mocked_sys_modules_window(mapping: Mapping[str, Any]) -> Iterator[None]:
    """``patch.dict(sys.modules, mapping)``, closed without a dangling module.

    ``mapping`` is what ``patch.dict`` would receive: ``{name: None}`` makes
    the import of ``name`` fail, ``{name: object}`` substitutes it. The sweep
    runs in a ``finally``, once ``patch.dict`` has restored the snapshot —
    whether the body returned or raised — so a window opened on a module the
    test expects to fail-loud leaves nothing behind either.
    """
    try:
        with patch.dict(sys.modules, dict(mapping)):
            yield
    finally:
        evict_dangling_project_modules()


def mocked_sys_modules_patcher(mapping: Mapping[str, Any]) -> Any:
    """A ``patch.dict(sys.modules, mapping)`` whose ``stop()`` also evicts.

    The ``.start()`` / ``.stop()`` pair has no context manager to hang the
    sweep on, so the sweep is hung on ``stop()`` — after the snapshot is
    restored, which is when the dangling state exists. The patcher is used as
    ``patch.dict`` would be: ``patcher.start()`` … ``patcher.stop()``.
    """
    patcher = patch.dict(sys.modules, dict(mapping))
    original_stop = patcher.stop

    def stop(*args: Any, **kwargs: Any) -> Any:
        result = original_stop(*args, **kwargs)
        evict_dangling_project_modules()
        return result

    patcher.stop = stop
    return patcher
