"""#2849 DoD 3 — coverage guard: no chat-completion call site bypasses the funnel.

Every live ``chat.completions.create`` in the production package must route
through the accounting point (``cached_raw_chat_completion`` / its sync twin /
``CachedChatCompletion``, all in ``services/llm_cache.py``). A site calling the
SDK directly spends tokens no counter sees — the exact hole measured on the
#2841 pass (usage logged for 44 client-direct calls, zero SK calls).

Precedent #1787: "0 clean" must be distinguishable from "0 unplugged". The
walker's own non-vacuity control asserts it SEES the funnel's create calls in
``llm_cache.py`` — a census that returns nothing anywhere is a broken walker,
not a clean tree.

#2853 review item 4 — the population comes from the git INDEX
(``iter_tracked_files``), never from the filesystem: a filesystem walk reads
seat-local untracked files CI never runs (#2821/#2833 doctrine), and a file
that cannot be parsed fails loudly — a census that silently drops what it
cannot read measures a smaller population without saying so.

#4245 — the SK-service census also walks the rest of the tracked tree. The
package is not the only place a service is built: a plain one under
``scripts/`` or ``examples/`` reached no counter at all. The create-site
census stays scoped to the package — the raw SDK calls outside it are another
population, which has no funnel to be routed through yet.
"""

import ast
from pathlib import Path
from typing import Dict, Iterable, Iterator, List, Tuple

from tests.support.tree_walk import iter_tracked_files

REPO_ROOT = Path(__file__).parents[4]
PRODUCTION_ROOT = REPO_ROOT / "argumentation_analysis"
FUNNEL_MODULE = "llm_cache.py"


def _parse_loud(py: Path) -> ast.Module:
    """Parse a tracked production file, FAILING the census on a SyntaxError.

    A census that cannot read a file it counts in its population must say so,
    not measure a smaller tree.
    """
    return ast.parse(py.read_text(encoding="utf-8-sig"), filename=str(py))


def _census_create_sites(root: Path) -> dict:
    """{relative_path: [line numbers]} of ``chat.completions.create`` calls."""
    sites: dict = {}
    for py in iter_tracked_files(root, "*.py"):
        if "__pycache__" in py.parts:
            continue
        tree = _parse_loud(py)
        lines = []
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            # shape: <anything>.chat.completions.create — walk the attribute chain
            chain = []
            while isinstance(func, ast.Attribute):
                chain.append(func.attr)
                func = func.value
            if isinstance(func, ast.Name):
                chain.append(func.id)
            if (
                len(chain) >= 4
                and chain[0] == "create"
                and chain[1] == "completions"
                and chain[2] == "chat"
            ):
                lines.append(node.lineno)
        if lines:
            sites[str(py.relative_to(root))] = sorted(lines)
    return sites


class TestNoBypassSite:
    def test_every_create_site_routes_through_the_funnel(self):
        """Any direct ``client.chat.completions.create`` outside llm_cache.py is
        a bypass of the accounting point — fail, naming the file and line."""
        sites = _census_create_sites(PRODUCTION_ROOT)
        bypasses = {
            path: lines
            for path, lines in sites.items()
            if not path.endswith(FUNNEL_MODULE)
        }
        assert not bypasses, (
            "Chat-completion call site(s) bypassing the accounting funnel "
            "(#2849 — route through cached_raw_chat_completion / _sync): "
            f"{bypasses}"
        )

    def test_walker_sees_the_funnel_its_own_calls(self):
        """Non-vacuity (#1787 precedent): a census finding nothing proves
        nothing. The funnel itself calls ``client.chat.completions.create`` —
        the walker must see those sites, or its 0 above is unwired."""
        sites = _census_create_sites(PRODUCTION_ROOT)
        funnel_sites = {
            path: lines for path, lines in sites.items() if path.endswith(FUNNEL_MODULE)
        }
        assert funnel_sites, (
            "The census walker found no chat.completions.create site at all, "
            "including inside the funnel (llm_cache.py) — the walker is broken "
            "and the guard above read a false 0."
        )
        # the funnel has exactly the async and sync live calls
        funnel_lines = sorted(set(sum(funnel_sites.values(), [])))
        assert (
            len(funnel_lines) >= 2
        ), f"Expected the funnel's own async + sync create calls, got lines {funnel_lines}"


SK_SERVICE_NAMES = {"OpenAIChatCompletion", "AzureChatCompletion"}
FACTORY_MODULE = "llm_service.py"

# #4239 — a SUBCLASS of an SK service is still an SK service construction.
# The accounted services (``AccountedOpenAIChatCompletion``) count one entry
# per MODEL REQUEST; if the census could not see them, the accounting point
# would be able to lose them without any guard reddening.
ACCOUNTED_SERVICE_NAMES = {
    "AccountedOpenAIChatCompletion",
    "AccountedAzureChatCompletion",
}


def _is_sk_service_name(name: str) -> bool:
    """Is this constructor an SK chat service, or a subclass of one?

    A subclass keeps the base's name as its suffix (``Accounted…ChatCompletion``),
    which is the convention the accounted services follow.
    """
    return any(name == known or name.endswith(known) for known in SK_SERVICE_NAMES)


def _sk_constructions_in_tree(tree: ast.AST) -> List[Tuple[int, bool, str]]:
    """``[(line, wrapped, name)]`` — the SK chat-service constructions of a
    parsed module.

    ``wrapped`` is True when the constructor call is an argument (direct or
    nested) of a ``_wrap_with_llm_cache(...)`` call — the shape every routed
    site uses.
    """
    wrapped_ids: set = set()
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "_wrap_with_llm_cache"
        ):
            for arg in list(node.args) + [kw.value for kw in node.keywords]:
                wrapped_ids.add(id(arg))
                for sub in ast.walk(arg):
                    wrapped_ids.add(id(sub))
    return sorted(
        (node.lineno, id(node) in wrapped_ids, node.func.id)
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and _is_sk_service_name(node.func.id)
    )


def _census_sk_constructions_in(
    files: Iterable[Path], root: Path
) -> Dict[str, List[Tuple[int, bool, str]]]:
    """``{path: [(line, wrapped, name)]}`` for the files given.

    The paths carry ``/`` separators, so a name read here is the same on every
    seat.
    """
    sites: Dict[str, List[Tuple[int, bool, str]]] = {}
    for py in files:
        if "__pycache__" in py.parts:
            continue
        found = _sk_constructions_in_tree(_parse_loud(py))
        if found:
            sites[py.relative_to(root).as_posix()] = found
    return sites


def _census_sk_constructions(root: Path) -> Dict[str, List[Tuple[int, bool, str]]]:
    """The SK chat-service constructions of the tracked files under ``root``.

    ``llm_service.py`` (the factory) constructs and wraps through a variable,
    so the file is allowlisted as a whole by its guards.
    """
    return _census_sk_constructions_in(iter_tracked_files(root, "*.py"), root)


class TestNoUnaccountedSkService:
    def test_every_sk_service_construction_is_wrapped(self):
        """A raw ``OpenAIChatCompletion`` added to a kernel bypasses the
        accounting point — its SK calls spend tokens no counter sees (#2849).
        Outside the factory, every construction must be wrapped."""
        sites = _census_sk_constructions(PRODUCTION_ROOT)
        unwrapped = {
            path: [ln for ln, wrapped, _ in lines if not wrapped]
            for path, lines in sites.items()
            if not path.endswith(FACTORY_MODULE)
            and any(not wrapped for _, wrapped, _ in lines)
        }
        assert not unwrapped, (
            "SK chat-service construction(s) not wrapped by _wrap_with_llm_cache "
            "(#2849 — their calls bypass the accounting point): "
            f"{unwrapped}"
        )

    def test_walker_sees_the_factory_constructions(self):
        """Non-vacuity: the census must see the factory's own constructions,
        or the guard above read a false 0."""
        sites = _census_sk_constructions(PRODUCTION_ROOT)
        factory = {
            path: lines
            for path, lines in sites.items()
            if path.endswith(FACTORY_MODULE)
        }
        assert factory, (
            "The census walker found no SK service construction at all, "
            "including inside the factory (llm_service.py) — the walker is "
            "broken and the guard above read a false 0."
        )

    # #2853 review (minor) — llm_service.py is allowlisted as a whole: a raw
    # construction added to the factory later would be invisible to the guard
    # above. Pin the factory's own construction count instead, so the pin
    # reddens on any addition (then route it, and bump the constant).
    FACTORY_SK_CONSTRUCTIONS = 2  # Azure (:386) + OpenAI (:543), both wrapped

    def test_the_factory_builds_only_the_named_wrapped_services(self):
        """A raw SK construction inside the factory must not hide behind the
        whole-file allowlist — the count is pinned."""
        sites = _census_sk_constructions(PRODUCTION_ROOT)
        factory_lines = sorted(
            ln
            for path, lines in sites.items()
            if path.endswith(FACTORY_MODULE)
            for ln, _, _ in lines
        )
        assert len(factory_lines) == self.FACTORY_SK_CONSTRUCTIONS, (
            f"the factory (llm_service.py) now holds {len(factory_lines)} SK "
            f"service construction(s), expected {self.FACTORY_SK_CONSTRUCTIONS} "
            "(Azure + OpenAI) — a raw construction added under the whole-file "
            "allowlist is invisible to the bypass guard (#2853): route it "
            "through _wrap_with_llm_cache and bump the pin"
        )


class TestEverySkServiceCountsEachRequest:
    """#4239 — the accounting point counts one MODEL REQUEST.

    SK runs the auto-invoke loop inside the connector: a kernel call can hold
    several requests, and only the last one's usage reaches the caller. A
    service that is not the accounted one therefore counts the kernel call —
    the requests inside it never reach the counter.
    """

    def test_every_sk_service_construction_builds_an_accounted_service(self):
        sites = _census_sk_constructions(PRODUCTION_ROOT)
        plain = {
            path: [
                f"{ln}:{name}"
                for ln, _, name in lines
                if name not in ACCOUNTED_SERVICE_NAMES
            ]
            for path, lines in sites.items()
            if any(name not in ACCOUNTED_SERVICE_NAMES for _, _, name in lines)
        }
        assert not plain, (
            "SK chat-service construction(s) that are not the accounted ones "
            "(#4239 — they count the kernel call, not the model requests "
            "inside it): "
            f"{plain}"
        )

    def test_the_census_sees_the_accounted_services(self):
        """Non-vacuity: the census must SEE the accounted constructions, or
        the guard above reads a false 0 (a subclass the walker cannot name is
        a construction the walker cannot police)."""
        sites = _census_sk_constructions(PRODUCTION_ROOT)
        accounted = [
            (path, ln, name)
            for path, lines in sites.items()
            for ln, _, name in lines
            if name in ACCOUNTED_SERVICE_NAMES
        ]
        assert accounted, (
            "The census found no accounted SK service construction — the "
            "walker does not see the subclasses (#4239)."
        )


# ─── #4245 — the rest of the tracked tree ────────────────────────────────
#
# The census above walked ``argumentation_analysis`` only. A service built
# under ``scripts/``, ``examples/`` or a student project was built raw: it was
# neither the accounted service nor wrapped, so its model requests reached no
# counter AT ALL — a wider hole than the #4239 under-count. Measured on the
# tree of the time: 9 such constructions, one per file, against 77 under
# ``tests/``.
#
# ``tests/`` stays outside the population on purpose: a test builds a plain
# service to stand in for one, on a fake client, and spends nothing.
OUTSIDE_PACKAGE_EXCLUDED = ("tests", "argumentation_analysis")

# The constructions left plain outside the package, each with its reason.
#
# ``2.3.3-generation-contre-argument`` is a standalone program: its directory
# name starts with a digit, so it is not an importable package, and it imports
# nothing from ``argumentation_analysis``. The accounted service lives in the
# trunk, so building it there would make a standalone project depend on a
# sibling directory it cannot import when it is run on its own. The trunk's
# integrated copy of that project goes through the factory, which the package
# guards above cover. The site is PINNED by file and name: converting it, or
# adding a construction to that file, reddens the pin below.
STANDALONE_PLAIN_SITES = {
    "2.3.3-generation-contre-argument/counter_agent/ui/web_app.py": [
        "OpenAIChatCompletion"
    ],
}

# A floor, not a figure: 718 files measured on 2026-12-28.
OUTSIDE_PACKAGE_FILES_MIN = 600


def _tracked_outside_package(root: Path) -> Iterator[Path]:
    """The tracked ``.py`` files of the tree, minus ``tests/`` and the package."""
    for py in iter_tracked_files(root, "*.py"):
        if py.relative_to(root).parts[0] not in OUTSIDE_PACKAGE_EXCLUDED:
            yield py


# The census parses the whole tree outside the package: about ten seconds.
# The tree does not change while the session runs, so the walk is done once.
_OUTSIDE_PACKAGE_CENSUS: Dict[str, List[Tuple[int, bool, str]]] = {}


def _outside_package_sites() -> Dict[str, List[Tuple[int, bool, str]]]:
    if not _OUTSIDE_PACKAGE_CENSUS:
        _OUTSIDE_PACKAGE_CENSUS.update(
            _census_sk_constructions_in(_tracked_outside_package(REPO_ROOT), REPO_ROOT)
        )
    return _OUTSIDE_PACKAGE_CENSUS


class TestEverySkServiceOutsideThePackageIsAccounted:
    """#4245 — a service built outside ``argumentation_analysis`` counts too."""

    def _sites(self) -> Dict[str, List[Tuple[int, bool, str]]]:
        return _outside_package_sites()

    def test_every_construction_is_the_accounted_service(self) -> None:
        """Outside the package, the accounted service is the only construction
        that counts — fail, naming file and line.

        Wrapping is not accepted here: a wrapped plain service counts the
        kernel call, not the model requests inside it (#4239), so it would
        trade a zero for an under-count.
        """
        undeclared: Dict[str, List[str]] = {}
        for path, lines in self._sites().items():
            plain = [
                f"{ln}:{name}"
                for ln, _, name in lines
                if name not in ACCOUNTED_SERVICE_NAMES
                and name not in STANDALONE_PLAIN_SITES.get(path, [])
            ]
            if plain:
                undeclared[path] = plain
        assert not undeclared, (
            "SK chat-service construction(s) outside argumentation_analysis/ "
            "that are not the accounted service (#4245 — their model requests "
            "reach no counter): build AccountedOpenAIChatCompletion / "
            "AccountedAzureChatCompletion from argumentation_analysis.services."
            "llm_cache, or declare the site in STANDALONE_PLAIN_SITES with its "
            f"reason: {undeclared}"
        )

    def test_the_pinned_plain_site_is_still_the_one_pinned(self) -> None:
        """The pin is exact: the exempt file builds the plain constructions it
        declares, and only those. A site converted or removed leaves a dead
        exemption; a construction added to that file is not exempt."""
        sites = self._sites()
        for path, names in STANDALONE_PLAIN_SITES.items():
            built = [name for _, _, name in sites.get(path, [])]
            assert built == names, (
                f"{path} builds {built}, the pin declares {names} — update "
                "STANDALONE_PLAIN_SITES (#4245)"
            )

    def test_the_census_sees_the_converted_sites(self) -> None:
        """Non-vacuity (#1787 precedent): the census must SEE accounted
        constructions under ``scripts/`` and ``examples/``, or the guard above
        read a false 0."""
        roots = {
            path.split("/")[0]
            for path, lines in self._sites().items()
            if any(name in ACCOUNTED_SERVICE_NAMES for _, _, name in lines)
        }
        assert {"scripts", "examples"} <= roots, (
            "the census found no accounted SK service under scripts/ and "
            f"examples/ — the walk is amputed (roots seen: {sorted(roots)})"
        )

    def test_the_walk_walked(self) -> None:
        """An absence is worth what the walk that produced it is worth."""
        walked = sum(1 for _ in _tracked_outside_package(REPO_ROOT))
        assert walked > OUTSIDE_PACKAGE_FILES_MIN, (
            f"walk amputated: {walked} tracked files outside tests/ and the "
            f"package, floor {OUTSIDE_PACKAGE_FILES_MIN}"
        )

    def test_the_walker_reads_both_constructions(self) -> None:
        """The walker's own control, on snippets: a plain construction is read
        as plain, an accounted one as accounted, a wrapped one as wrapped."""

        def read(source: str) -> List[Tuple[int, bool, str]]:
            return _sk_constructions_in_tree(ast.parse(source))

        plain = 'svc = OpenAIChatCompletion(ai_model_id="m")'
        assert read(plain) == [(1, False, "OpenAIChatCompletion")]
        accounted = 'svc = AccountedOpenAIChatCompletion(ai_model_id="m")'
        assert read(accounted) == [(1, False, "AccountedOpenAIChatCompletion")]
        wrapped = 'svc = _wrap_with_llm_cache(OpenAIChatCompletion(ai_model_id="m"))'
        assert read(wrapped) == [(1, True, "OpenAIChatCompletion")]
