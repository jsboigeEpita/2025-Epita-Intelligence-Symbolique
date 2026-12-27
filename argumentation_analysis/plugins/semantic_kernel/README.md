# `plugins/semantic_kernel/` — surface SK du JTMS montée par l'API
Parent : [`plugins/README.md`](../README.md).

## Rôle et frontière

Un module : `jtms_plugin.py` — `JTMSSemanticKernelPlugin`, surface Semantic Kernel du JTMS. `__init__.py` est vide : les consommateurs importent directement le module.

## Composants publics

5 `@kernel_function` (une par service JTMS) :

- `JTMSSemanticKernelPlugin.create_belief`, `add_justification`, `explain_belief`, `query_beliefs`, `get_jtms_state` ;
- fabrique `create_jtms_plugin` — injection du service et du gestionnaire de sessions.

## Points d'entrée valides

**Routes API dédiées** (montage mesuré) : `api/main.py` monte `jtms_router` sous `/api/v1` lorsque `_JTMS_AVAILABLE` est vrai. Dans `argumentation_analysis/api/jtms_endpoints.py`, les routes `/sk/create_belief`, `/sk/add_justification`, `/sk/explain_belief`, `/sk/query_beliefs` et `/sk/get_jtms_state` utilisent `get_sk_plugin`, qui construit le plugin via `create_jtms_plugin`. Le snapshot `api/openapi.snapshot.json` porte les cinq clés `/api/v1/jtms/sk/...` dans `paths` (depuis #2723).

Référencement secondaire : `PluginBenchmarkSuite` dans `evaluation/plugin_benchmark.py` déclare le plugin dans son registre ; cette déclaration ne prouve pas à elle seule une exécution.

## Amont / aval

- Amont : `services/jtms_service.py` et `services/jtms_session_manager.py` ; `jtms_plugin.py` définit un décorateur de repli si Semantic Kernel est absent.
- Aval : API `/api/v1/jtms/sk/*` ; benchmark d'évaluation.

## Statut d'intégration

**actif** — montage API mesuré (routes listées ci-dessus), 41 tests unitaires. L'ancien second montage `argumentation_analysis/integrations/semantic_kernel_integration.py` (résiduel, 0 importeur) a été **retiré** (#2116) : **c'est ici** que vit la surface SK JTMS réellement montée.

## Artefacts et lecteurs

Aucun artefact produit. Lecteurs : développeurs API (endpoints `/sk/`), benchmark.

## Tests représentatifs

```bash
conda run -n projet-is-roo-new --no-capture-output pytest tests/unit/argumentation_analysis/plugins/test_jtms_sk_plugin.py -v
```

**41 `def test_`** lors du relevé initial ; compléments d'intégration : `test_imports_jtms_reels` dans `tests/integration/triage/test_realite_pure_jtms.py` et `test_axe_b_jtms_imports` dans `tests/integration/triage/test_jtms_imports.py`.

## Frères et parent

Parent : [`plugins/`](../README.md), qui possède sa propre fiche. Services amont : [`../../services/jtms/`](../../services/jtms/README.md). Faux frère : `../../integrations/` (résiduel, répertoire léger sans fiche).

## Limites connues

- le rapport daté `docs/reports/coverage_audit_2026_03_07.md` relevait **0 %** de couverture de `jtms_plugin.py` sur ses runs ; les tests unitaires n'attestent pas, à eux seuls, l'exercice en run réel.
