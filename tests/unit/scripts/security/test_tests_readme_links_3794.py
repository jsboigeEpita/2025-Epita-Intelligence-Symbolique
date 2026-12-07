# -*- coding: utf-8 -*-
"""#3794 (91e) — les liens des README sous ``tests/`` pointent sur ce qui
existe, et la base des liens morts ne grandit jamais.

Défaut mesuré le 06/12/2026 : 84 liens dans les README sous ``tests/``,
**40 ne résolvent pas** — un lien dont la cible porte ``:N`` ne résout nulle
part (``:1`` n'est pas une ancre), un lien vers un fichier déplacé ne résout
nulle part, un lien vers un paquet supprimé non plus. Rien ne le voyait : le
garde de l'arbre (``tests/unit/scripts/test_link_readme_tree_2088.py``)
contrôle le PRODUCTEUR des liens, pas ceux que portent les documents.

Ce que fait cette PR : huit liens dont la cible est **prouvée** (dossier
déplacé, paquet supprimé, fichier renommé) sont réparés, et un paquet
supprimé cesse d'être annoncé — **40 -> 32**. Les 32 qui restent sont nommés
ici, un par un, et la base ne peut que décroître.

Puis la tranche de #3878 a fini le travail : chaque cible qui portait encore
``:N`` dans son URL a perdu son numéro (le fichier se résolvait déjà, seul
``:N`` tuait le lien), et les cibles ABSENTES ont été corrigées à ce que
l'arbre dit — **32 -> 0**. La base est **vide** : le premier lien mort de
plus est rouge, il n'y a plus de liste à tenir.

Deux règles, et la seconde est celle du lecteur :

1. la cible se résout **telle qu'écrite** — ``:1`` n'est pas une ancre ;
2. la résolution se fait sur l'**arbre suivi** (``git ls-files``), pas sur le
   disque : un résidu non suivi n'est pas une cible pour qui clone le dépôt.

La base est vide depuis le 06/12/2026 (tranche de #3878). Un lien mort est
rouge le jour où il est écrit ; un lien réparé ne fait plus rougir personne,
puisqu'il n'y a plus de base à réécrire.
"""

from __future__ import annotations

import posixpath
import re
from functools import lru_cache
from pathlib import Path
from typing import Dict, Set, Tuple

import pytest

from tests.support.tree_walk import iter_tracked_files

REPO_ROOT = Path(__file__).resolve().parents[4]
TESTS_ROOT = REPO_ROOT / "tests"

LINK = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")
URLISH = re.compile(r"^(https?:|mailto:|#|/)")
SKIP_SUFFIX = (".png", ".jpg", ".jpeg", ".gif", ".svg", ".ico", ".pdf")

# --- la base : les liens qui ne résolvent pas au 06/12/2026 ------------------
# (document, cible). La clé est la CIBLE, pas le numéro de ligne : une
# édition du document ne doit pas faire rougir le témoin.
#
# La base est VIDE depuis la tranche de #3878 (06/12/2026) : les 32 liens
# qu'elle listait sont réparés, et un lien mort de plus est rouge sans qu'il
# faille écrire quoi que ce soit.
KNOWN_BROKEN: Set[Tuple[str, str]] = set()

# --- les liens réparés par cette PR, avec la preuve de leur cible ----------
REPAIRED = (
    # (document, cible écrite avant, cible qui résout)
    (
        "tests/integration/README.md",
        "test_cluedo_oracle_integration.py",
        "triage/test_cluedo_oracle_integration.py",
    ),
    (
        "tests/integration/README.md",
        "test_agents_logiques_integration.py",
        "triage/test_agents_logiques_integration.py",
    ),
    (
        "tests/integration/README.md",
        "test_einstein_tweetyproject_integration.py",
        "triage/test_einstein_tweetyproject_integration.py",
    ),
    (
        "tests/integration/README.md",
        "../finaux/",
        "../_archived/finaux/",
    ),
    (
        "tests/integration/README.md",
        "../../examples/Sherlock_Watson/",
        "../../examples/01_logic_and_riddles/Sherlock_Watson/",
    ),
    (
        "tests/integration/jpype_tweety/README.md",
        "tests/integration/jpype_tweety/test_data/README.md",
        "test_data/README.md",
    ),
    (
        "tests/agents/tools/analysis/README.md",
        "enhanced/README.md",
        "../../../unit/argumentation_analysis/plugins/analysis_tools/logic/",
    ),
    # --- la tranche de #3878 : le numéro a quitté l'URL, la cible est celle
    # --- qui existe déjà (le fichier se résolvait, seul ``:N`` tuait le lien)
    (
        "tests/_archived/environment_checks/README.md",
        "test_core_dependencies.py:1",
        "test_core_dependencies.py",
    ),
    (
        "tests/_archived/environment_checks/README.md",
        "test_project_module_imports.py:1",
        "test_project_module_imports.py",
    ),
    (
        "tests/_archived/environment_checks/README.md",
        "test_pythonpath.py:1",
        "test_pythonpath.py",
    ),
    (
        "tests/_archived/minimal_jpype_tweety_tests/README.md",
        "sample_theory.lp:1",
        "sample_theory.lp",
    ),
    (
        "tests/_archived/minimal_jpype_tweety_tests/README.md",
        "test_list_models.py:1",
        "test_list_models.py",
    ),
    (
        "tests/_archived/minimal_jpype_tweety_tests/README.md",
        "test_load_theory.py:1",
        "test_load_theory.py",
    ),
    (
        "tests/_archived/minimal_jpype_tweety_tests/README.md",
        "test_reasoner_query.py:1",
        "test_reasoner_query.py",
    ),
    (
        "tests/agents/core/informal/README.md",
        "test_informal_definitions.py:1",
        "test_informal_definitions.py",
    ),
    (
        "tests/agents/core/informal/README.md",
        "test_informal_agent.py:1",
        "test_informal_agent_authentic.py",
    ),
    (
        "tests/agents/core/informal/README.md",
        "fixtures.py:1",
        "fixtures_authentic.py",
    ),
    (
        "tests/agents/core/logic/README.md",
        "test_propositional_logic_agent.py:1",
        "test_propositional_logic_agent_authentic.py",
    ),
    (
        "tests/agents/core/logic/README.md",
        "test_first_order_logic_agent.py:1",
        "test_first_order_logic_agent_authentic.py",
    ),
    (
        "tests/agents/core/logic/README.md",
        "test_modal_logic_agent.py:1",
        "test_modal_logic_agent_authentic.py",
    ),
    (
        "tests/agents/core/logic/README.md",
        "test_logic_factory.py:1",
        "test_logic_factory.py",
    ),
    (
        "tests/agents/core/logic/README.md",
        "test_belief_set.py:1",
        "test_belief_set.py",
    ),
    (
        "tests/agents/core/logic/README.md",
        "test_tweety_bridge.py:1",
        "test_tweety_bridge.py",
    ),
    (
        "tests/agents/core/pm/README.md",
        "test_sherlock_enquete_agent.py:1",
        "test_sherlock_enquete_agent.py",
    ),
    (
        "tests/integration/jpype_tweety/README.md",
        "tests/integration/jpype_tweety/test_jvm_stability.py:1",
        "test_jvm_stability.py",
    ),
    (
        "tests/integration/jpype_tweety/README.md",
        "tests/integration/jpype_tweety/test_minimal_jvm_startup.py:1",
        "test_minimal_jvm_startup.py",
    ),
    (
        "tests/integration/jpype_tweety/README.md",
        "tests/integration/jpype_tweety/test_logic_operations.py:1",
        "test_logic_operations.py",
    ),
    (
        "tests/integration/jpype_tweety/README.md",
        "tests/integration/jpype_tweety/test_theory_operations.py:1",
        "test_theory_operations.py",
    ),
    (
        "tests/integration/jpype_tweety/README.md",
        "tests/integration/jpype_tweety/test_argumentation_syntax.py:1",
        "test_argumentation_syntax.py",
    ),
    (
        "tests/integration/jpype_tweety/README.md",
        "tests/integration/jpype_tweety/test_qbf.py:1",
        "test_qbf.py",
    ),
    (
        "tests/integration/jpype_tweety/README.md",
        "tests/integration/jpype_tweety/test_advanced_reasoning.py:1",
        "test_advanced_reasoning.py",
    ),
    (
        "tests/integration/jpype_tweety/README.md",
        "tests/integration/jpype_tweety/test_dialogical_argumentation.py:1",
        "test_dialogical_argumentation.py",
    ),
)

# --- les liens SUPPRIMES : le paquet qu'ils annonçaient n'existe plus -------
REMOVED = (
    # (document, cible qui ne doit plus y être)
    ("tests/unit/argumentation_analysis/README.md", "./mocks/README.md"),
    # --- la tranche de #3878 : la cible n'existe nulle part dans l'arbre, le
    # --- document dit ce qui est vrai (ou ne dit plus rien de faux)
    (
        "tests/_archived/minimal_jpype_tweety_tests/README.md",
        "temp_minimal_jvm_test.py",
    ),
    (
        "tests/agents/core/informal/README.md",
        "test_informal_agent_creation.py",
    ),
    (
        "tests/agents/core/informal/README.md",
        "test_informal_analysis_methods.py",
    ),
    (
        "tests/agents/core/informal/README.md",
        "test_informal_error_handling.py",
    ),
    (
        "tests/integration/jpype_tweety/README.md",
        "test_argumentation_frameworks.py",
    ),
    (
        "tests/integration/jpype_tweety/README.md",
        "test_belief_revision.py",
    ),
    (
        "tests/integration/jpype_tweety/README.md",
        "test_agent_integration.py",
    ),
)


@lru_cache(maxsize=1)
def _tracked() -> Set[str]:
    """Les chemins suivis par git — l'arbre que le lecteur clone.

    La population est l'INDEX (``git ls-files``), jamais le disque : un
    résidu non suivi n'est pas une cible pour qui clone, et l'index est la
    même population sur chaque siège et en CI.
    """
    return {
        path.relative_to(REPO_ROOT).as_posix()
        for path in iter_tracked_files(REPO_ROOT, "*")
    }


@lru_cache(maxsize=1)
def _readme_files() -> list[Path]:
    """Les README sous ``tests/``, lus par l'itérateur partagé (#2607).

    L'itérateur traverse l'index et non le disque : il ignore les
    répertoires de sonde (``tests/_probe_*``), que la collecte ignore aussi,
    et il ne lève pas quand un répertoire disparaît sous lui.
    """
    return sorted(iter_tracked_files(TESTS_ROOT, "README.md"))


def _links(document: Path) -> list[str]:
    """Les cibles de liens du document, hors URL, ancre et image."""
    text = document.read_text(encoding="utf-8", errors="replace")
    in_fence = False
    targets: list[str] = []
    for line in text.splitlines():
        stripped = line.lstrip()
        if stripped.startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        for match in LINK.finditer(line):
            target = match.group(1)
            if URLISH.match(target) or target.endswith(SKIP_SUFFIX):
                continue
            targets.append(target)
    return targets


def _resolves(document: Path, target: str, tracked: Set[str]) -> bool:
    """La cible se résout-elle, telle qu'écrite, dans l'arbre suivi ?

    Un fichier non suivi mais présent sur le disque compte : c'est le travail
    d'une autre lane, pas un lien mort. Un répertoire qui ne contient que des
    résidus non suivis ne compte pas : personne ne le clone.
    """
    clean = target.split("#", 1)[0]
    if not clean:
        return True
    relative = posixpath.normpath(
        posixpath.join(
            posixpath.dirname(document.relative_to(REPO_ROOT).as_posix()), clean
        )
    )
    if relative in tracked:
        return True
    prefix = relative.rstrip("/") + "/"
    if any(path.startswith(prefix) for path in tracked):
        return True
    return (REPO_ROOT / relative).is_file()


def _broken() -> Dict[Tuple[str, str], Path]:
    """Les liens qui ne résolvent pas, par (document relatif, cible)."""
    tracked = _tracked()
    broken: Dict[Tuple[str, str], Path] = {}
    for document in _readme_files():
        for target in _links(document):
            if _resolves(document, target, tracked):
                continue
            key = (document.relative_to(REPO_ROOT).as_posix(), target)
            broken[key] = document
    return broken


class TestTheRepairedLinksResolve:
    @pytest.mark.parametrize(
        "document,before,after",
        REPAIRED,
        ids=[
            f"{Path(doc).parent.name}:{after.rsplit('/', 1)[-1]}"
            for doc, before, after in REPAIRED
        ],
    )
    def test_the_target_exists(self, document: str, before: str, after: str) -> None:
        """La cible écrite dans le document résout — le lien n'est plus mort."""
        tracked = _tracked()
        path = REPO_ROOT / document
        assert path.exists(), f"{document} does not exist"
        assert _resolves(
            path, after, tracked
        ), f"{document} -> {after} resolves to nothing"
        text = path.read_text(encoding="utf-8")
        assert f"]({after})" in text, f"{document} does not link to {after}"
        assert f"]({before})" not in text, f"{document} still links to {before}"

    @pytest.mark.parametrize(
        "document,target",
        REMOVED,
        ids=[
            f"{Path(doc).parent.name}:{target.rsplit('/', 1)[-1]}"
            for doc, target in REMOVED
        ],
    )
    def test_the_deleted_package_is_not_announced(
        self, document: str, target: str
    ) -> None:
        """Le paquet supprimé n'est plus annoncé par le README."""
        text = (REPO_ROOT / document).read_text(encoding="utf-8")
        assert target not in text, f"{document} still announces {target}"


class TestTheBaseOnlyShrinks:
    def test_no_new_broken_link(self) -> None:
        """Un lien mort de plus est rouge."""
        broken = set(_broken())
        new = broken - KNOWN_BROKEN
        assert not new, "new broken link(s) under tests/: " + ", ".join(
            f"{doc} -> {target}" for doc, target in sorted(new)
        )

    def test_the_base_holds_exactly_what_is_broken(self) -> None:
        """Un lien réparé fait rougir le témoin : la base s'écrit à la main."""
        broken = set(_broken())
        assert broken == KNOWN_BROKEN, (
            "the set of broken links changed: "
            f"resolved={sorted(KNOWN_BROKEN - broken)} "
            f"appeared={sorted(broken - KNOWN_BROKEN)}"
        )
