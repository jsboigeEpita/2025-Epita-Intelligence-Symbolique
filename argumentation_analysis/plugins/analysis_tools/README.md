# `argumentation_analysis/plugins/analysis_tools/` — façade d'orchestration rhétorique **non-Semantic-Kernel** et ses six moteurs « Enhanced »
Parent : [`plugins/README.md`](../README.md).

Façade Python ordinaire (`plugin.py`) et moteurs métier, sans `@kernel_function` lors du relevé initial. Le nom dit « plugin », mais la façade est appelée comme un objet Python, pas montée sur un kernel. Le descripteur `manifest.json` a été retiré (#2145). La suite in-package, dont 20 des 33 tests échouaient au *setup* lors du relevé initial, a elle aussi été retirée en #2124 ; son volet non couvert a été porté dans la suite canonique (voir *Tests représentatifs*).

> Le titre historiquement associé à ce paquet (« façade SK ») est faux par construction : `@kernel_function` = **0/13 fichiers**. Deux des trois méthodes publiques de la façade ont un corps vide (`pass`), et **trois moteurs refusent la construction sans argument** — vérifié à l'exécution, pas seulement au graphe d'appels.

---

## Rôle et frontière

**Ce que l'assemblage apporte que les feuilles n'apportent pas seules :**

1. **Un graphe de dépendances explicite.** `AnalysisToolsPlugin.__init__` dans `plugin.py` instancie les moteurs : `EnhancedContextualFallacyAnalyzer` et `EnhancedComplexFallacyAnalyzer` reçoivent le même `AbstractFallacyDetector` injecté ; `EnhancedRhetoricalResultAnalyzer` reçoit `complex_fallacy_analyzer` et `severity_evaluator`. Le constructeur instancie aussi le visualiseur.
2. **L'orchestration `AnalysisToolsPlugin.analyze_text`** (`plugin.py`) : analyse contextuelle → sophismes composites → cohérence inter-arguments, assemblés en `raw_results` pour `EnhancedRhetoricalResultAnalyzer.analyze_rhetorical_results`.
3. **Un point d'injection du détecteur** : `AnalysisToolsPlugin.__init__` reçoit `fallacy_detector` et le transmet aux analyseurs contextuel et composite.
4. **Une convention d'import courte** par `logic/__init__.py` : six noms déclarés dans `__all__`.

**Hors frontière :** la façade ne définit ni route HTTP ni entrée de registre de capacités. Le paquet ne contient ni le détecteur `AbstractFallacyDetector` importé par `plugin.py` ni la taxonomie. Plusieurs moteurs possèdent toutefois des blocs de démonstration `__main__` (voir *Points d'entrée*).

**Portées du relevé initial du 11/09/2026** (avant le retrait de la suite in-package ; ce ne sont pas les totaux actuels) :

| Portée | Contenu | Lignes |
|---|---|---|
| Direct | `__init__.py` (**0 octet**), `plugin.py` (127) | 127 |
| `logic/` | `__init__.py` (24) + 6 moteurs (4 571) | **4 595** |
| `tests/` | `__init__.py` (0 o) + 3 fichiers | 776 |
| **Récursif** | 13 `.py` | **5 498** |

---

## Composants publics

| Nom | Fichier | Statut mesuré |
|---|---|---|
| `AnalysisToolsPlugin` | `plugin.py` | `analyze_text` implémentée ; `evaluate_argument_list` et `generate_visual_report` ont un corps `pass` |
| `EnhancedComplexFallacyAnalyzer` | `logic/complex_fallacy_analyzer.py` | constructeur exigeant un détecteur |
| `EnhancedContextualFallacyAnalyzer` | `logic/contextual_fallacy_analyzer.py` | constructeur exigeant un détecteur |
| `EnhancedFallacySeverityEvaluator` | `logic/fallacy_severity_evaluator.py` | constructeur sans dépendance |
| `EnhancedRhetoricalResultAnalyzer` | `logic/rhetorical_result_analyzer.py` | `complex_fallacy_analyzer` requis ; évaluateur et générateur de recommandations optionnels |
| `EnhancedRhetoricalResultVisualizer` | `logic/rhetorical_result_visualizer.py` | cinq méthodes publiques ; la façade instancie le visualiseur sans appeler ces méthodes |
| `NLPModelManager` + singleton `nlp_model_manager` | `logic/nlp_model_manager.py` | `get_model` renvoie un modèle chargé, ou `None` avant chargement ou si le nom est absent |
| `RecommendationGenerator` | `logic/rhetorical_result_analyzer.py` | non exporté, usage interne |

| Surface | Mesure |
|---|---|
| `@kernel_function` | **0** (AST, 13 fichiers) |
| Exports de `analysis_tools/__init__.py` | **aucun** — fichier de **0 octet** |
| Exports de `logic/__init__.py` | six noms dans `__all__` |

**Homonymies.** Le relevé initial ne trouvait aucun `@kernel_function` dans ce paquet. Le nom `analyze_text` existe aussi ailleurs dans le dépôt ; il faut donc qualifier `AnalysisToolsPlugin.analyze_text`. Les classes de base `ContextualFallacyAnalyzer`, `ComplexFallacyAnalyzer`, `FallacySeverityEvaluator` et `RhetoricalResultVisualizer` vivent dans `argumentation_analysis/agents/tools/analysis/` ; un nom voisin ne suffit pas à établir un lien d'héritage.

---

## Points d'entrée valides

| Entrée | Emplacement | Nature |
|---|---|---|
| Façade | `argumentation_analysis.plugins.analysis_tools.plugin.AnalysisToolsPlugin` | construite dans `_initialize_analysis_tools`, `RhetoricalToolsAdapter` et `run_advanced_rhetoric_pipeline` ; ces sites ne prouvent pas tous une exécution réelle |
| Moteurs en direct | `…analysis_tools.logic.contextual_fallacy_analyzer` / `.fallacy_severity_evaluator` | imports dans `services/web_api/services/fallacy_service.py` — sans passer par la façade |
| Export paquet | `…analysis_tools.logic` (`__all__`) | six noms |
| `__main__` de démonstration | `logic/complex_fallacy_analyzer.py`, `contextual_fallacy_analyzer.py`, `fallacy_severity_evaluator.py`, `rhetorical_result_visualizer.py` | quatre blocs gardés ; leur exécution reste à vérifier |

**Aucune entrée de registre de capacités pour la façade.** Le relevé initial ne trouvait pas `AnalysisToolsPlugin` dans `orchestration/registry_setup.py` ni dans `_PLUGIN_REGISTRY` de `agents/factory.py`. Un composant peut être importable sans être enregistré comme capacité.

---

## Amont / aval

**Amont**

- `AbstractFallacyDetector` — **contrat d'injection obligatoire** de `AnalysisToolsPlugin.__init__` dans `plugin.py` ; les deux analyseurs contextuel et composite en ont besoin.
- `logic/nlp_model_manager.py` — singleton `nlp_model_manager` ; l'appel à `load_models_sync` dans `AnalysisToolsPlugin.__init__` est commenté.
- `matplotlib` (importé à l'appel par les méthodes de tracé du visualiseur), `networkx` et `pathlib` selon les moteurs.

**Aval — état des chaînes, mesuré une par une :**

| Chaîne | Site | Statut mesuré |
|---|---|---|
| Pipeline unifié | `_initialize_analysis_tools` et `run_unified_text_analysis_pipeline` dans `pipelines/unified_text_analysis.py` | appelé depuis `pipelines/unified_pipeline.py` |
| Adaptateur hiérarchique | `RhetoricalToolsAdapter` dans `orchestration/hierarchical/operational/adapters/rhetorical_tools_adapter.py` | enregistré comme agent `"rhetorical"` dans `agent_registry.py` |
| Service web | `FallacyService` dans `services/web_api/services/fallacy_service.py` | importe les moteurs directement ; utilisé dans `services/mcp_server/main.py` |
| Showcase pédagogique | `initialize_educational_agents` dans `project_core/rhetorical_analysis_from_scripts/educational_showcase_system.py` | injection d'un `ContextualFallacyAnalyzer` ; compatibilité avec le contrat `detect` à vérifier à l'exécution (voir §6) |
| Analyse avancée | `analyze_extract_advanced` dans `orchestration/advanced_analyzer.py` | le relevé initial trouvait un seul appelant, le pipeline avancé |
| Pipeline rhétorique avancé | `run_advanced_rhetoric_pipeline` dans `pipelines/advanced_rhetoric.py` | le relevé initial ne trouvait aucun appelant de production |

Le relevé initial distinguait deux chaînes de façade référencées en production des chemins avancés sans entrée amont recensée. Ces références statiques ne constituent pas une mesure d'exécution.

---

## Statut d'intégration

**Verdict : vivant, à population hétérogène** — trois régimes coexistent et ne se recouvrent pas.

| Élément | Statut | Ancrage |
|---|---|---|
| `analyze_text` | **référencé** | `AnalysisToolsPlugin` ; pipeline unifié et adaptateur rhétorique |
| Modules `logic/` | **importés** par la façade ; leur exécution effective n'est pas établie par les imports | `AnalysisToolsPlugin.__init__` et `logic/__init__.py` |
| `evaluate_argument_list`, `generate_visual_report` | **déclarés, corps vide** | `AnalysisToolsPlugin` dans `plugin.py` |
| `self.visualizer` | **champ mort** | `plugin.py` — instancié, jamais lu hors des deux `pass` |
| `analysis_tools/__init__.py` | **vide** | 0 octet |
| Ancienne suite `tests/` in-package | **retirée en #2124** ; son volet non couvert a été porté | `§ Tests` |
| Chaînes `advanced_rhetoric` / `advanced_analyzer` | **mortes** | `§ Amont / aval` |

Le cas le plus net restait descriptif : **le descripteur disait trois capacités, le code en tenait une** — un consommateur qui s'y serait fié aurait obtenu `None` là où il attendait un `Dict`, pour deux des trois entrées. Le descripteur est retiré (#2145) ; les deux corps vides restent (§3).

---

## Artefacts et lecteurs

**Artefacts produits**, lorsque le visualiseur est appelé :

| Artefact | Producteur | Destination par défaut |
|---|---|---|
| PNG de réseau, distribution et qualité | `visualize_argument_network`, `visualize_fallacy_distribution`, `visualize_argument_quality` | `<racine du dépôt>/results/visualizations` pour les appels directs |
| PNG, `*.mmd` et `report.html` | `visualize_rhetorical_results` | `<racine du dépôt>/results/visualizations/analysis_<ts>` si `output_dir` n'est pas fourni |
| `enhanced_report_<ts>.html` | `generate_enhanced_html_report` | `<racine du dépôt>/results/reports` pour un appel direct sans chemin |

`generate_enhanced_html_report` inclut un script Mermaid servi par CDN : le HTML en dépend à l'ouverture. `parent_dir` dans `rhetorical_result_visualizer.py` remonte quatre niveaux depuis `logic/`. La façade instancie le visualiseur mais ne l'appelle pas dans `analyze_text`.

**Lecteurs.** `docs/technical/complex_fallacy_analyzer.md` (documente le moteur principal, cite `logic/complex_fallacy_analyzer.py` comme source de vérité) ; `logic/README.md` et `tests/README.md` dans l'arbre. Le paquet **ne lit** ni n'écrit aucun fichier de données du dépôt : ses seules écritures sont les images/HTML ci-dessus (l'ancien `manifest.json`, sans lecteur, est retiré).

---

## Tests représentatifs

**Deux suites, un seul régime sain.**

```bash
# Suite canonique (collectée par défaut) — 200 collectés / 200 passés avec JVM désactivée
python -m pytest tests/unit/argumentation_analysis/plugins/analysis_tools/logic/ -o addopts= --disable-jvm-session
```

| Suite | Fichiers | `def test_` | Mesure d'exécution |
|---|---|---|---|
| `tests/unit/argumentation_analysis/plugins/analysis_tools/logic/` (**collectée**) | 6 (`rhetorical_result_analyzer` 77, `contextual_fallacy_analyzer` 56, `severity_evaluator` 37, `nlp_model_manager` 12, `detector_contract_call_sites_2149` 2, `complex_fallacy_analyzer` 11) | **195** | **200 collectés → 200 passed** (14 s, avec `--disable-jvm-session`) ; **sans ce drapeau : 100 % *skipped*, run vide** (signature JVM `pytest_sessionstart`, garde #2021) |

La suite in-package `argumentation_analysis/plugins/analysis_tools/tests/` (3 fichiers, jamais collectée par `pytest.ini testpaths`) a été retirée en #2124 : ses volets `contextual` (10) et `severity` (11) étaient intégralement couverts par la suite canonique, et son volet `complex` (10) — le seul sans équivalent canonique — y a été porté contre l'API actuelle (constructeur `fallacy_detector` requis, #2147).

**Portée du relevé initial.** Il observait des tests des moteurs avec dépendances injectées et des tests utilisant un mock de `AnalysisToolsPlugin`, sans test de bout en bout identifié pour la façade réelle. `test_advanced_rhetoric.py` mocke le plugin ; ce relevé historique ne prouve pas l'absence actuelle d'autres tests. L'ancien défaut de repli sans analyseur composite ne correspond plus à la signature de `EnhancedRhetoricalResultAnalyzer.__init__`.

---

## Frères et parent

- **Parent** : [`argumentation_analysis/plugins/`](../README.md), qui décrit notamment les deux sous-paquets documentés. `AnalysisToolsPlugin` ne figure pas dans `_PLUGIN_REGISTRY` de `agents/factory.py` ni dans `orchestration/registry_setup.py`.
- **Frères directs, mesurés** : `semantic_kernel/` (1 module `jtms_plugin.py`, **5 `@kernel_function`** vérifiés AST, monté sur route API dédiée — l'anti-modèle exact de `analysis_tools`). Les trois répertoires de prompts SK natifs (`ExplorationPlugin/Explore/`, `GuidingPlugin/GuidingPlugin/`, `SynthesisPlugin/Synthesize/`) ont été **archivés** vers `docs/archives/plugins_overflow/` (#2145, précédent #321).
- **Frères structurels** (mêmes rôles, autre arbre) : `argumentation_analysis/agents/tools/analysis/` — versions **non** « Enhanced ». Toute affirmation « le `ContextualFallacyAnalyzer` est consommé par X » doit qualifier l'arbre.
- **Faux frères, tous deux retirés** : l'ancien `agents/core/plugin_loader.py` (`PluginLoader`) — seul lecteur du format `manifest.json`, sans appelant de production — a été **retiré** (#2145) en même temps que le descripteur ; son homonyme `plugin_framework/core/plugins/plugin_loader.py`, qui cherchait `plugin_manifest.json`, l'a été aussi (#2099, aucun appelant de production).

---

## Limites connues

**Suivi** : l'audit initial associait les items **1, 5, 6** à **#2147** ; les évolutions et réserves sont précisées ci-dessous. L'item **8** documente une ancienne suite, retirée en **#2124** après un relevé de 13 succès et 20 erreurs. Les items **2, 3, 4, 7, 9** restent locaux.

1. **Construction sans dépendance** : `EnhancedContextualFallacyAnalyzer` et `EnhancedComplexFallacyAnalyzer` exigent un détecteur injecté. `EnhancedRhetoricalResultAnalyzer.__init__` exige désormais un analyseur composite : le repli sans argument décrit dans le relevé initial n'est plus présent. L'ancien relevé d'erreurs sur les blocs de démonstration reste à vérifier séparément.
2. ~~**`manifest.json` est rejeté par le seul lecteur de son format.**~~ → **CORRIGÉ par retrait (#2145)** : le descripteur **et** son seul lecteur possible (`agents/core/plugin_loader.py`, 0 appelant de production) ont été retirés ensemble. La voie était inerte par les deux bouts — inutile de réparer un format que personne ne lit.
3. **Deux méthodes déclarées sans corps** : `AnalysisToolsPlugin.evaluate_argument_list` et `generate_visual_report` — autrefois annoncées dans le `manifest.json` retiré.
4. **`self.visualizer` mort** (`plugin.py`) : le producteur de **tous** les artefacts du paquet n'est jamais appelé par la façade, qui ne sait donc produire aucune visualisation.
5. **Chargement NLP non lancé par la façade** : l'appel à `nlp_model_manager.load_models_sync` dans `AnalysisToolsPlugin.__init__` est commenté. `NLPModelManager.get_model` avertit et renvoie `None` si les modèles ne sont pas chargés ; après chargement, il consulte le dictionnaire des modèles.
6. **Contrat du détecteur dans le showcase à vérifier** : `initialize_educational_agents` dans `educational_showcase_system.py` injecte désormais un `ContextualFallacyAnalyzer` à `EnhancedContextualFallacyAnalyzer`. L'ancien constat d'une construction sans argument ne s'applique plus. Cependant `_identify_potential_fallacies` appelle `detect` sur le détecteur injecté, méthode absente de la classe `ContextualFallacyAnalyzer` examinée ; l'effet sur le parcours réel reste à mesurer.
7. **Deux entrées « production » mortes** formant une boucle fermée avec leurs tests : `run_advanced_rhetoric_pipeline` (`pipelines/advanced_rhetoric.py`) et `analyze_extract_advanced` (`orchestration/advanced_analyzer.py`).
8. **Ancienne suite in-package : retirée en #2124.** Le relevé initial trouvait 20 erreurs de setup sur 33 tests : dix cibles de `patch` fossiles et dix constructions sans détecteur. Les volets déjà couverts ont été retirés et le volet `complex` a été porté dans la suite canonique, comme indiqué à la section *Tests représentatifs*. Ces chiffres décrivent l'ancienne suite, pas la suite actuelle.
9. **Réserve sur le relevé historique des tests** : sur le siège de la mesure initiale, sans `--disable-jvm-session`, les tests ont été sautés sur une signature JVM ; un run vide ne démontre pas la réussite. Le tableau ci-dessus rapporte un autre relevé, obtenu avec le drapeau.
10. **Ancrages historiques** : l'audit initial a corrigé les références vers `logic/__init__.py`, `AnalysisToolsPlugin.__init__`, `AnalysisToolsPlugin.analyze_text` et `EnhancedRhetoricalResultVisualizer.generate_enhanced_html_report`. Les symboles sont cités ici plutôt que des numéros susceptibles de dériver.
11. **Réserve de mesure** : tous les statuts sont statiques (`git grep` sur les fichiers suivis + AST) sauf les trois `TypeError` et les deux comptes pytest, observés à l'exécution. « Vivant » signifie *référencé par du code de production*, jamais *exercé*.

---

*Fiche produite le **2026-09-11** sur la branche `docs/readme/2088-parents` (aucun changement de branche), par mesure directe : AST Python sur les 13 `.py` du sous-paquet, `git grep` sur les fichiers suivis, lecture des call-sites un par un, et deux exécutions pytest (`--collect-only` puis run réel, avec et sans `--disable-jvm-session`). La fiche de départ a été traitée comme une hypothèse et non comme une source : ses affirmations réfutées sont listées dans le rapport de tâche, non reprises ici. **Aucun fichier du dépôt modifié hors ce README** — ni `git add`, ni commit.*

---

*Révision — 2026-09-14, `#2145` (grain finition). `manifest.json` retiré avec son chargeur (`agents/core/plugin_loader.py`, 0 appelant de production) : lignes du descripteur supprimées des tables, limite §2 marquée corrigée par retrait, frères SK archivés vers `docs/archives/plugins_overflow/` (précédent #321). Compteurs `.py` inchangés (le descripteur n'était pas un `.py`). Les trois moteurs et la façade ne sont pas touchés.*

## Enfants documentés

- [`logic/`](./logic/README.md)
