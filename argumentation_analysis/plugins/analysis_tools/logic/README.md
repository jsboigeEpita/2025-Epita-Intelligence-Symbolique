# `plugins/analysis_tools/logic/` — moteurs d'analyse rhétorique et de sophismes
Parent : [`plugins/analysis_tools/README.md`](../README.md).

## Rôle et frontière

6 modules (4 595 lignes) — les moteurs d'analyse du plugin SK `analysis_tools` (la façade vit dans le parent `plugin.py`). C'est le code métier d'analyse « Enhanced » (sophismes complexes/contextuels, sévérité, rhétorique), pas des wrappers.

## Composants publics

- `complex_fallacy_analyzer.py` — `EnhancedComplexFallacyAnalyzer` ;
- `contextual_fallacy_analyzer.py` — `EnhancedContextualFallacyAnalyzer` ;
- `fallacy_severity_evaluator.py` — `EnhancedFallacySeverityEvaluator` ;
- `rhetorical_result_analyzer.py` — `RecommendationGenerator`, `EnhancedRhetoricalResultAnalyzer` ;
- `rhetorical_result_visualizer.py` — `EnhancedRhetoricalResultVisualizer` ;
- `nlp_model_manager.py` — `NLPModelManager` et le singleton `nlp_model_manager`.

`__init__.py` (24 l.) exporte 6 noms — **tous vérifiés réels, zéro fantôme**.

## Points d'entrée valides

La façade `AnalysisToolsPlugin` dans `analysis_tools/plugin.py` importe cinq classes d'analyse et le singleton `nlp_model_manager` : ces six imports ne sont donc pas six classes. Elle est notamment importée par `orchestration/advanced_analyzer.py`, `pipelines/advanced_rhetoric.py` et `pipelines/unified_text_analysis.py` ; les deux derniers l'instancient. Un import ou une instanciation ne prouve pas l'exécution de toutes ses méthodes.

## Amont / aval

- Amont : `AbstractFallacyDetector` dans `core/interfaces/fallacy_detector.py`, injecté dans la façade ; gestion des modèles NLP par `nlp_model_manager` (spaCy).
- Aval : façade AnalysisToolsPlugin, `FallacyService` web, showcase pédagogique.

## Statut d'intégration

**Référencé en production** : la façade importe les six modules. Les références et instanciations statiques ne démontrent pas à elles seules leur exécution effective.

## Artefacts et lecteurs

Doc technique : `docs/technical/complex_fallacy_analyzer.md` (humains).

## Tests représentatifs

```bash
conda run -n projet-is-roo-new --no-capture-output pytest tests/unit/argumentation_analysis/plugins/analysis_tools/logic/ -v
```

Le relevé initial comptait 4 fichiers et **180 `def test_`** (55 contextual + 37 severity + 12 nlp_manager + 76 rhetorical_analyzer). La suite in-package mentionnée dans ce relevé a depuis été retirée en #2124 ; voir la fiche parente.

## Frères et parent

Parent : [`plugins/analysis_tools/`](../README.md). Frère documenté : [`../../semantic_kernel/`](../../semantic_kernel/README.md). Amont logique : [`../../../core/`](../../../core/README.md) (`AbstractFallacyDetector`).

## Limites connues

- `nlp_model_manager` est un singleton au niveau du module — état global partagé entre tous les consommateurs du processus ;
- la couverture mesurée sur runs réels de la façade est faible (0 % ligne sur le plugin jtms voisin selon `docs/reports/coverage_audit_2026_03_07.md` — pas mesuré ici pour logic/) : les 180 tests unitaires n'attestent pas l'exécution en run réel.
