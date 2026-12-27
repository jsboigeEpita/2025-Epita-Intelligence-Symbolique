# `plugins/semantic_kernel/` — surface SK du JTMS montée par l'API
Parent : [`plugins/README.md`](../README.md).

## Rôle et frontière

Un module : `jtms_plugin.py` (631 lignes) — `JTMSSemanticKernelPlugin` (:36), la surface Semantic Kernel du JTMS. `__init__.py` vide (0 octet) : les consommateurs importent le chemin du module directement. Ce plugin est la seule voie par laquelle les services JTMS deviennent appelables comme fonctions kernel (et donc par un agent).

## Composants publics

5 `@kernel_function` (une par service JTMS) :

- `create_belief` (:124), `add_justification` (:204), `explain_belief` (:294), `query_beliefs` (:373), `get_jtms_state` (:462) ;
- fabrique `create_jtms_plugin` (:612) — injection du service + du session manager.

## Points d'entrée valides

**Routes API dédiées** (montage mesuré) : `api/main.py` monte `jtms_router` sous `/api/v1` (sous garde `_JTMS_AVAILABLE`, import :31-37) → `argumentation_analysis/api/jtms_endpoints.py` expose les 5 endpoints de commodité `@jtms_router.post("/sk/...")` :795, :826, :859, :888, :917, tous `Depends(get_sk_plugin)` → `create_jtms_plugin` (:100 via :60). Snapshot OpenAPI : les cinq clés `/api/v1/jtms/sk/...` de `paths` dans `api/openapi.snapshot.json` (depuis #2723).

Référencement secondaire : `PluginBenchmarkSuite` dans `evaluation/plugin_benchmark.py` déclare le plugin dans son registre ; cette déclaration ne prouve pas à elle seule une exécution.

## Amont / aval

- Amont : `services/jtms_service.py` + `services/jtms_session_manager.py` (:30-31) ; décorateur de repli si SK absent (:20-28).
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

- couverture ligne mesurée **0 %** sur runs réels (`docs/reports/coverage_audit_2026_03_07.md:181` : `jtms_plugin.py`, 154 lignes, 0 %) — les 41 tests unitaires n'attestent pas l'exercice en run réel.
