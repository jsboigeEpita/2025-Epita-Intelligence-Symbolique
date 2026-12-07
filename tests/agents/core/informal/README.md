# Tests de l'Agent d'Analyse Informelle

Ce répertoire contient les tests unitaires pour l'agent d'analyse informelle (`InformalAnalysisAgent`) et ses composants associés. Cet agent est spécialisé dans l'analyse d'arguments en langage naturel pour y détecter des sophismes et d'autres caractéristiques rhétoriques.

## Objectif des Tests

L'objectif principal est de garantir le bon fonctionnement de l'agent d'analyse informelle, notamment :
- Sa capacité à être initialisé correctement avec ses dépendances (comme le kernel sémantique).
- La validité de ses méthodes d'analyse (détection de sophismes, identification d'arguments).
- La gestion correcte de la taxonomie des sophismes.
- La robustesse de l'agent face à des erreurs ou des configurations manquantes.

## Modules et Fichiers Testés

- **`InformalAnalysisAgent`**: Le comportement général de l'agent, ses capacités et ses méthodes d'analyse principales sont testés dans :
    - [`test_informal_agent_authentic.py`](test_informal_agent_authentic.py): S'assure que l'agent est correctement initialisé, que ses composants sont configurés et que ses informations (capacités, nom) sont correctes ; valide ensuite ses méthodes d'analyse (`analyze_fallacies`, `analyze_argument`, `identify_arguments`, `analyze_text`) et la catégorisation des sophismes.
    - [`test_informal_failure_channel_2485.py`](../../../unit/argumentation_analysis/agents/core/informal/test_informal_failure_channel_2485.py): Teste la gestion des erreurs — une analyse échouée est un échec, pas un sophisme détecté.

- **`InformalAnalysisPlugin` et Définitions**: Les fonctions et la logique sous-jacentes à l'agent, notamment la gestion de la taxonomie des sophismes, sont testées dans :
    - [`test_informal_definitions.py`](test_informal_definitions.py): Valide le chargement et l'exploration de la taxonomie des sophismes, ainsi que la configuration du kernel sémantique avec le plugin informel.

## Structure des Tests

- **Fixtures `pytest`**: Des fixtures sont utilisées pour construire l'agent avec ses composants authentiques, permettant des tests isolés et reproductibles. Voir [`fixtures_authentic.py`](fixtures_authentic.py).
- **Tests Asynchrones**: Les méthodes de l'agent étant asynchrones, les tests sont marqués avec `@pytest.mark.asyncio` et utilisent `async/await`.
- **Mocking**: ce dossier a fait sa Phase 5 « fin des mocks » : les fixtures sont authentiques et `unittest.mock` n'y sert plus.

## Dépendances

- `pytest` et `pytest-asyncio`
- `unittest.mock`
- `semantic_kernel`
- Les modules applicatifs de `argumentation_analysis/agents/core/informal/`.