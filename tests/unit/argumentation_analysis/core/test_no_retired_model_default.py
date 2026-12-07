# -*- coding: utf-8 -*-
"""No retired model id remains a default in the runtime code of the package.

A user request relayed by the claudish lane (2026-12-07): update every model
id the project really calls. The request is served in two steps. Step 1 is
the subject of this guard: every side default that named a retired or copied
id follows ``settings.DEFAULT_CHAT_MODEL_ID`` BY REFERENCE, so that step 2
(moving the constant) is a one-line change. Step 2 is gated on a route check
and is not done here.

Three measurements, on every tracked ``.py`` file under
``argumentation_analysis/`` and ``project_core/``:

1. ``test_no_retired_model_id_remains_a_string_constant_in_code``: no string
   constant of the CODE equals one of ``RETIRED_MODEL_IDS``. Equality, never
   prefix: ``gpt-4-32k`` and ``gpt-5-mini`` are keys of the #1930 substitution
   table and stay. AST, not grep, for the reason the #2377 and #2352 guards
   give: a comment or a docstring may narrate the history of a default, an
   executable constant may not carry one.
2. ``test_the_census_fails_on_a_retired_default_and_spares_narration``: the
   control, built at run time. The census must see a module default, a table
   row and a keyword default in a fabricated file, and must not see the
   docstrings, the comment, a current id or a near id. It also checks that an
   allowlist entry which matches nothing is reported.
3. ``test_the_side_defaults_are_the_one_constant``: the value-level accord.
   The census forbids four ids; this one holds the repaired surfaces to the
   constant itself, so a side default cannot drift to another id of its own.

Born red, measured with this module's ``retired_defaults`` on ``main`` at
``c24f37eb5`` (2026-12-07): 6 hits in 653 tracked files, 607 under
``argumentation_analysis`` and 46 under ``project_core``:
``adapters/french_fallacy_adapter.py:1386`` and
``agents/core/political/stakes_extractor.py:183`` (``gpt-4o-mini``);
``utils/analysis_config.py:88`` and three sites of
``rhetorical_analysis_from_scripts/unified_production_analyzer.py``
(``gpt-4``). On the branch: 0. The accord test is red on ``main`` in value on
the same surfaces; the resolver's own default was already the constant.

The allowlist is EMPTY at birth, and that is a measurement, not an assumption:
no table under the two roots holds one of the four ids. A row that must stay
(a price or a substitution table, so that an older record still prices) is
entered by exact ``(relative path, value)`` with a one-line reason.
"""

import ast
import inspect
import json
import subprocess
import warnings
from pathlib import Path
from types import SimpleNamespace
from typing import Dict, List, NamedTuple, Tuple
from unittest.mock import AsyncMock, patch

REPO_ROOT = Path(__file__).resolve().parents[4]

#: The two roots whose runtime code this census covers. ``scripts/``,
#: ``examples/`` and ``config/`` are outside it: their sites were repaired in
#: the same change, without a guard of their own.
CENSUS_ROOTS = ("argumentation_analysis", "project_core")

#: Model ids the project no longer calls.
RETIRED_MODEL_IDS = ("gpt-4o-mini", "gpt-4", "gpt-3.5-turbo", "gpt-4-turbo-preview")

#: ``(relative path with forward slashes, value)`` -> one-line reason. Empty at
#: birth (see the module docstring). An entry frees every hit of that exact
#: pair and nothing near it; an entry that matches no hit reddens.
ALLOWLIST: Dict[Tuple[str, str], str] = {}

#: 653 files were measured at birth (2026-12-07). A walk that sees fewer
#: files certifies no absence, so the count is asserted, not assumed.
MIN_TRACKED_FILES = 600


class Hit(NamedTuple):
    path: str
    lineno: int
    value: str


def _docstring_constants(tree: ast.AST) -> Tuple[int, ...]:
    """``id()`` of every docstring constant: narration, not code."""
    found: List[int] = []
    for node in ast.walk(tree):
        if not isinstance(
            node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
        ):
            continue
        first = node.body[0] if node.body else None
        if (
            isinstance(first, ast.Expr)
            and isinstance(first.value, ast.Constant)
            and isinstance(first.value.value, str)
        ):
            found.append(id(first.value))
    return tuple(found)


def retired_defaults(rel_path: str, source: str) -> List[Hit]:
    """The string constants of the CODE of one file that equal a retired id.

    A file that does not parse blinds the census, so the ``SyntaxError`` is
    left to rise with the path in its message rather than skipped.
    """
    tree = ast.parse(source, filename=rel_path)
    narration = _docstring_constants(tree)
    hits: List[Hit] = []
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and node.value in RETIRED_MODEL_IDS
            and id(node) not in narration
        ):
            hits.append(Hit(rel_path, node.lineno, node.value))
    return hits


def census(sources: List[Tuple[str, str]]) -> List[Hit]:
    """The census of an explicit ``(relative path, source)`` list."""
    hits: List[Hit] = []
    for rel_path, source in sources:
        hits.extend(retired_defaults(rel_path, source))
    return hits


def tracked_sources() -> List[Tuple[str, str]]:
    """``(relative path, source)`` of every tracked ``.py`` file of the roots.

    ``git ls-files``, never a directory walk: a walk counts the files a
    working tree carries and CI does not (#2352, #2377). ``-z``: a path is
    never split or quoted. ``utf-8-sig``: tracked files carry a BOM and a
    plain ``utf-8`` reader measures the wrong string (#2373).
    """
    listed = subprocess.run(
        ["git", "ls-files", "-z", "--", *CENSUS_ROOTS],
        cwd=str(REPO_ROOT),
        capture_output=True,
        check=True,
    ).stdout.decode("utf-8")
    return [
        (rel, (REPO_ROOT / rel).read_text(encoding="utf-8-sig"))
        for rel in listed.split("\0")
        if rel.endswith(".py")
    ]


def _unallowed(hits: List[Hit], allowlist: Dict[Tuple[str, str], str]) -> List[Hit]:
    return [hit for hit in hits if (hit.path, hit.value) not in allowlist]


def _unused(
    hits: List[Hit], allowlist: Dict[Tuple[str, str], str]
) -> List[Tuple[str, str]]:
    seen = {(hit.path, hit.value) for hit in hits}
    return [key for key in allowlist if key not in seen]


def test_no_retired_model_id_remains_a_string_constant_in_code():
    sources = tracked_sources()

    assert len(sources) > MIN_TRACKED_FILES, (
        f"the census saw only {len(sources)} files under {CENSUS_ROOTS}: a walk "
        "that sees fewer files certifies no absence"
    )

    hits = census(sources)
    remaining = _unallowed(hits, ALLOWLIST)
    assert remaining == [], (
        "a string constant of the code equals a retired model id — a default "
        f"must follow settings.DEFAULT_CHAT_MODEL_ID by reference: {remaining}"
    )
    stale = _unused(hits, ALLOWLIST)
    assert stale == [], f"allowlist entries that match no hit: {stale}"


_CONTROL_PATH = "pkg/control.py"

_CONTROL_SOURCE = '''\
"""Module docstring: the default used to be gpt-4o-mini."""

DEFAULT = "gpt-4o-mini"
SUBSTITUTIONS = {"gpt-4": "gpt-5.6-luna"}
CURRENT = "gpt-5.6-luna"
NEAR = "gpt-4o"
KEY = "gpt-4-32k"


def resolve(model: str = "gpt-3.5-turbo"):
    """Docstring naming gpt-4: narration, not code."""
    # Comment naming gpt-4-turbo-preview: a comment is not in the AST at all.
    return model
'''


def test_the_census_fails_on_a_retired_default_and_spares_narration():
    hits = retired_defaults(_CONTROL_PATH, _CONTROL_SOURCE)

    assert {(hit.lineno, hit.value) for hit in hits} == {
        (3, "gpt-4o-mini"),
        (4, "gpt-4"),
        (10, "gpt-3.5-turbo"),
    }, hits

    # An entry frees exactly its (path, value): the module default and the
    # keyword default of the same file stay red.
    table_row = {(_CONTROL_PATH, "gpt-4"): "control: a substitution row"}
    assert [(hit.lineno, hit.value) for hit in _unallowed(hits, table_row)] == [
        (3, "gpt-4o-mini"),
        (10, "gpt-3.5-turbo"),
    ]
    assert _unused(hits, table_row) == []

    # An entry that matches nothing is reported: the list cannot rot.
    stale = dict(table_row)
    stale[(_CONTROL_PATH, "gpt-4-turbo-preview")] = "control: stale entry"
    assert _unused(hits, stale) == [(_CONTROL_PATH, "gpt-4-turbo-preview")]


async def test_the_side_defaults_are_the_one_constant():
    """The repaired surfaces hold the constant's value, and so do the two calls.

    Before the change, on the same seat, the French fallacy tier resolved
    ``gpt-4o-mini`` and the stakes call sent ``gpt-4o-mini``: both named a
    retired id on a seat that sets no model id, while every other phase used
    the constant.
    """
    # The analyzer declares itself deprecated at import. The notice is not
    # this test's subject, so it is declared, not left as an unexplained
    # warning nor asserted (removing the notice must not redden this file).
    with warnings.catch_warnings():
        warnings.filterwarnings(
            "ignore",
            "Le script 'unified_production_analyzer.py' est obsolète",
            DeprecationWarning,
        )
        from project_core.rhetorical_analysis_from_scripts.unified_production_analyzer import (
            UnifiedProductionConfig,
            create_cli_parser,
            create_config_from_args,
        )

    from argumentation_analysis.adapters.french_fallacy_adapter import (
        LLMFallacyDetector,
    )
    from argumentation_analysis.agents.core.political.stakes_extractor import (
        StakesExtractor,
    )
    from argumentation_analysis.config.settings import DEFAULT_CHAT_MODEL_ID
    from argumentation_analysis.core.llm_service import resolve_chat_endpoint
    from argumentation_analysis.utils.analysis_config import AnalysisConfig

    surfaces = {
        "AnalysisConfig.llm_model": AnalysisConfig().llm_model,
        "UnifiedProductionConfig.llm_model": UnifiedProductionConfig().llm_model,
        "--llm-model, argparse default": create_cli_parser().get_default("llm_model"),
        "create_config_from_args, no CLI value and no file": create_config_from_args(
            SimpleNamespace(config_file=None)
        ).llm_model,
        "resolve_chat_endpoint(default_model=)": inspect.signature(
            resolve_chat_endpoint
        )
        .parameters["default_model"]
        .default,
    }
    off = {
        name: value
        for name, value in surfaces.items()
        if value != DEFAULT_CHAT_MODEL_ID
    }
    assert off == {}, off

    # The French fallacy tier on a seat that sets the OpenRouter pair and no
    # model id: the whole environment is cleared, so no seat decides.
    seat = {
        "OPENROUTER_BASE_URL": "https://openrouter.ai/api/v1",
        "OPENROUTER_API_KEY": "sk-or-synthetic-not-a-real-key",
    }
    with patch.dict("os.environ", seat, clear=True), patch("openai.AsyncOpenAI"):
        _client, model = LLMFallacyDetector()._get_openai_client()
    assert model == DEFAULT_CHAT_MODEL_ID, model

    # The stakes call with no threaded model id and no determinism params.
    content = json.dumps({"stakes": [], "stakeholders": []})
    response = SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=content))]
    )
    create = AsyncMock(return_value=response)
    client = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=create))
    )
    await StakesExtractor().extract(
        arguments=[],
        source_metadata={},
        raw_text="A text fabricated for the witness.",
        llm_client=client,
    )
    sent = create.call_args[1]["model"]
    assert sent == DEFAULT_CHAT_MODEL_ID, sent
