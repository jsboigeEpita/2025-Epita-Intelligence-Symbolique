# Utilitaires de Support pour les Tests

Ce répertoire contient des modules et des scripts qui fournissent un support pour l'exécution des tests. Contrairement aux tests eux-mêmes, ces modules ne valident pas directement le code de l'application mais fournissent des fonctionnalités auxiliaires, comme la gestion des dépendances, la génération de données ou des fonctions d'aide communes.

## Objectif

L'objectif de ce répertoire est de centraliser le code de support qui facilite la mise en place, l'exécution et la maintenance de la suite de tests.

## Modules

- **[`common_test_helpers.py`](common_test_helpers.py)**: Conçu pour contenir des fonctions d'aide, des assertions personnalisées ou d'autres utilitaires partagés par plusieurs fichiers de test.

- **[`llm_route.py`](llm_route.py)**: `cut_llm_route(monkeypatch)` retire la route LLM pour un test (#2444). Toute l'API brute résout sa route par `resolve_chat_endpoint` : sans clé, chaque phase prend son chemin dégradé nommé, et le test peut l'asserter. À préférer au patch d'une classe du SDK, qui laisse fuir le client suivant.

- **[`withdrawn_modules.py`](withdrawn_modules.py)** (#2436): `still_importable(name)`, the question a withdrawal guard asks instead of `find_spec(name) is None`. A directory left holding only its untracked `__pycache__/` resolves as an empty namespace package on any checkout that ran the code before the withdrawal; nothing can be imported from it, so it counts as gone.

- **[`tree_walk.py`](tree_walk.py)** (#2607): `iter_files(root, pattern)` est la marche que partagent les gardes qui parcourent `tests/`. `tests/nested_pytest.py` crée `tests/_probe_<label>_<uuid>/`, y lance une session, puis l'efface : un `Path.rglob` qui a déjà listé ce dossier lève `FileNotFoundError` en essayant d'y entrer (mesuré : 18 levées sur 60 marches). La marche partagée n'entre pas dans les sondes et traite un dossier disparu comme un événement ordinaire. Elle saute le **préfixe de dossier** `_probe_` seulement — un `_archived/` stable reste dans la population qu'un sweep doit voir — et rend exactement les mêmes fichiers que `rglob`.

- **[`dangling_modules.py`](dangling_modules.py)** (#3849) : `mocked_sys_modules_window(mapping)` est la fenêtre `patch.dict(sys.modules, …)` fermée sans module pendant ; `mocked_sys_modules_patcher(mapping)` en est la forme `.start()`/`.stop()`, le balayage accroché à `stop()`. `patch.dict` restaure l'instantané des entrées à sa sortie : un module importé **dans** la fenêtre en sort, alors que l'attribut que son import a posé sur le paquet parent survit. `mock.patch` résout par les attributs, la production par `sys.modules` — le patch porte sur un objet que la production n'utilise jamais (#3840, #1870). `evict_dangling_project_modules()` est le balayage derrière, pour un fichier qui ouvre la fenêtre autrement et nettoie dans son propre teardown. Les trois sont **opt-in** : un sweep `autouse` parcourrait `sys.modules` autour de ~24k tests qui n'ouvrent aucune fenêtre. La garde de la classe est `tests/unit/argumentation_analysis/test_mock_sys_modules_window_guard_3849.py`.

- **[`data_generators.py`](data_generators.py)**: Prévu pour héberger des fonctions qui génèrent des données de test complexes ou volumineuses, aidant à créer des scénarios de test réalistes et variés.

## Utilisation

Ces modules sont généralement importés par des tests spécifiques ou par des hooks de configuration de test (comme `conftest.py`) pour préparer l'environnement de test.
