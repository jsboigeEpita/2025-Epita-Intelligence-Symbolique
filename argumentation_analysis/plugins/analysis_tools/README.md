# `argumentation_analysis/plugins/analysis_tools/` — façade d'orchestration rhétorique **non-Semantic-Kernel** et ses six moteurs « Enhanced »
Parent : [`plugins/README.md`](../README.md).

Façade Python ordinaire (`plugin.py`) et moteurs métier, sans `@kernel_function` lors du relevé initial. Le nom dit « plugin », mais la façade est appelée comme un objet Python, pas montée sur un kernel. Le descripteur `manifest.json` a été retiré (#2145). La suite in-package, dont 20 des 33 tests échouaient au *setup* lors du relevé initial, a elle aussi été retirée en #2124 ; son volet non couvert a été porté dans la suite canonique (voir *Tests représentatifs*).

> Le titre historiquement associé à ce paquet (« façade SK ») est faux par construction : `@kernel_function` = **0/13 fichiers**. Deux des trois méthodes publiques de la façade ont un corps vide (`pass`), et **trois moteurs refusent la construction sans argument** — vérifié à l'exécution, pas seulement au graphe d'appels.

---

## Rôle et frontière

**Ce que l'assemblage apporte que les feuilles n'apportent pas seules :**

1. **Un graphe de dépendances explicite.** `AnalysisToolsPlugin.__init__` dans `plugin.py` instancie les moteurs : `EnhancedContextualFallacyAnalyzer` et `EnhancedComplexFallacyAnalyzer` reçoivent le même `AbstractFallacyDetector` injecté ; `EnhancedRhetoricalResultAnalyzer` reçoit `complex_fallacy_analyzer` et `severity_evaluator`. Le constructeur instancie aussi le visualiseur.
2. **L'orchestration `AnalysisToolsPlugin.analyze_text`** (`plugin.py`) : analyse contextuelle → sophismes composites → cohérence inter-arguments, assemblés en `raw_results` pour `EnhancedRhetoricalResultAnalyzer.analyze_rhetorical_results`.
3. **Le point d'injection du détecteur** (`AnalysisToolsPlugin(fallacy_detector=…)`, `plugin.py`) — seul endroit où ce contrat externe est distribué.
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
| Exports de `logic/__init__.py` | 6 noms (`:11-15`, `__all__` `:17-24`) |

**Collisions de noms.** Aucune collision de `@kernel_function` n'est possible ici (il n'y en a aucun) ; les classes `Enhanced*` et `NLPModelManager` sont **uniques dans tout le dépôt** (grep `^class EnhancedComplexFallacyAnalyzer` & co : 1 occurrence chacune). Deux homonymies réelles subsistent néanmoins : (a) `AnalysisToolsPlugin.analyze_text:57` porte le même nom que ~15 autres `analyze_text` du dépôt (`services/web_api/services/analysis_service.py`, `pipelines/unified_pipeline.py`, …) — un `grep` sur ce nom ne désigne pas ce paquet ; (b) le nom « Enhanced » **n'est pas un doublon accidentel** : les versions de base vivent ailleurs, `ContextualFallacyAnalyzer:47`, `ComplexFallacyAnalyzer:91`, `FallacySeverityEvaluator:81`, `RhetoricalResultVisualizer:41` dans `argumentation_analysis/agents/tools/analysis/` — mêmes rôles, implémentations et arbres distincts.

---

## Points d'entrée valides

| Entrée | Emplacement | Nature |
|---|---|---|
| Façade (chemin nominal) | `argumentation_analysis.plugins.analysis_tools.plugin.AnalysisToolsPlugin` | construite par 3 sites de production (`pipelines/unified_text_analysis.py:249`, `rhetorical_tools_adapter.py:72`, `pipelines/advanced_rhetoric.py:60`) |
| Moteurs en direct | `…analysis_tools.logic.contextual_fallacy_analyzer` / `.fallacy_severity_evaluator` | `services/web_api/services/fallacy_service.py:16-20` — **contourne la façade** |
| Export paquet | `…analysis_tools.logic` (`__init__.py:11-24`) | 6 noms |
| `__main__` de démonstration | `logic/complex_fallacy_analyzer.py:1580`, `contextual_fallacy_analyzer.py:951`, `fallacy_severity_evaluator.py:433`, `rhetorical_result_visualizer.py:533` | 4 blocs gardés — **2 sont cassés** (voir *Limites connues* §1) |

**Aucune entrée de registre de capacités pour la façade.** Le relevé initial ne trouvait pas `AnalysisToolsPlugin` dans `orchestration/registry_setup.py` ni dans `_PLUGIN_REGISTRY` de `agents/factory.py`. Un composant peut être importable sans être enregistré comme capacité.

---

## Amont / aval

**Amont**

- `AbstractFallacyDetector` — **contrat d'injection obligatoire** de `AnalysisToolsPlugin.__init__` dans `plugin.py` ; les deux analyseurs contextuel et composite en ont besoin.
- `logic/nlp_model_manager.py` — singleton `nlp_model_manager` ; l'appel à `load_models_sync` dans `AnalysisToolsPlugin.__init__` est commenté.
- `matplotlib` (visualiseur, `:159,225,311`), `networkx`/`pathlib` selon les moteurs.

**Aval — état des chaînes, mesuré une par une :**

| Chaîne | Site | Statut mesuré |
|---|---|---|
| Pipeline unifié | `pipelines/unified_text_analysis.py` (`_initialize_analysis_tools:233`, appelée `:208`) | **vivant** — fonction d'entrée `run_unified_text_analysis_pipeline:1015`, appelée `pipelines/unified_pipeline.py:333` |
| Adaptateur hiérarchique | `orchestration/hierarchical/operational/adapters/rhetorical_tools_adapter.py:25,72` | **vivant** — enregistré comme agent `"rhetorical"` (`agent_registry.py:70`) |
| Service web | `services/web_api/services/fallacy_service.py:16-20` | **vivant, mais par import direct des moteurs** ; consommé `services/mcp_server/main.py:33,84,349` |
| Showcase pédagogique | `project_core/rhetorical_analysis_from_scripts/educational_showcase_system.py:66-67,356` | **cassé à l'exécution** — le call-site lève (`§1`) et l'erreur est avalée (`:413-415`) |
| Analyse avancée | `orchestration/advanced_analyzer.py:10,17` | **mort** — 1 seul appelant, `pipelines/advanced_rhetoric.py:111` |
| Pipeline rhétorique avancé | `pipelines/advanced_rhetoric.py:12,23` | **mort** — 0 appelant de production ; seul appelant `tests/unit/…/pipelines/test_advanced_rhetoric.py:21` |

La façade est donc vivante par **deux** chaînes, pas quatre ; `advanced_rhetoric` ↔ `advanced_analyzer` forment une **boucle fermée sur les tests**, sans entrée amont.

---

## Statut d'intégration

**Verdict : vivant, à population hétérogène** — trois régimes coexistent et ne se recouvrent pas.

| Élément | Statut | Ancrage |
|---|---|---|
| `analyze_text` | **vivant, consommé** | `plugin.py` ; `unified_text_analysis.py:249` ; `rhetorical_tools_adapter.py:72` |
| 6 moteurs `logic/` | **vivants** (les 6 sont importables ; 4 sont réellement exercés via la façade, 2 seulement par import direct) | `logic/__init__.py:11-15` |
| `evaluate_argument_list`, `generate_visual_report` | **déclarés, corps vide** | `plugin.py`, `:120-127` |
| `self.visualizer` | **champ mort** | `plugin.py` — instancié, jamais lu hors des deux `pass` |
| `analysis_tools/__init__.py` | **vide** | 0 octet |
| Ancienne suite `tests/` in-package | **retirée en #2124** ; son volet non couvert a été porté | `§ Tests` |
| Chaînes `advanced_rhetoric` / `advanced_analyzer` | **mortes** | `§ Amont / aval` |

Le cas le plus net restait descriptif : **le descripteur disait trois capacités, le code en tenait une** — un consommateur qui s'y serait fié aurait obtenu `None` là où il attendait un `Dict`, pour deux des trois entrées. Le descripteur est retiré (#2145) ; les deux corps vides restent (§3).

---

## Artefacts et lecteurs

**Artefacts produits** — uniquement par `EnhancedRhetoricalResultVisualizer`, et **seulement si un appelant l'atteint**, ce que la façade ne fait jamais (`plugin.py:53`) :

| Artefact | Producteur | Destination par défaut |
|---|---|---|
| `argument_network_<ts>.png`, `fallacy_distribution_<ts>.png`, `argument_quality_<ts>.png` (`dpi=300`) | `:108/159`, `:198/225`, `:269/311` | `<racine du dépôt>/results/visualizations` (`:25` + `:108,198,269`) |
| `*.mmd` (mermaid), `report.html` | `visualize_rhetorical_results:319`, `generate_enhanced_html_report:408` | `output_dir` fourni par l'appelant |
| `enhanced_report_<ts>.html` | `:408-432` | `<racine du dépôt>/results/reports` (`:430`) |

Le HTML embarque `<script src='https://cdn.jsdelivr.net/npm/mermaid/dist/mermaid.min.js'>` (`:444`) : l'artefact **dépend d'un CDN à l'ouverture**. `<racine>` est bien la racine du dépôt, pas le parent du paquet — `parent_dir = current_dir.parent.parent.parent.parent` (`:24-25`) remonte 4 niveaux depuis `logic/`.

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

**Ces tests mesurent le contrat, pas le chemin réel.** Le relevé initial observait des tests des moteurs avec dépendances injectées et des tests utilisant un mock de `AnalysisToolsPlugin`. L'ancien défaut de repli sans analyseur composite ne correspond plus à la signature actuelle de `EnhancedRhetoricalResultAnalyzer.__init__`. **Aucun test ne construit la façade réelle ni n'exécute `analyze_text` de bout en bout** ; `pipelines/advanced_rhetoric.py` est mocké au niveau module (`test_advanced_rhetoric.py:56`). Deux gardes de non-régression visent le proxy web : `tests/unit/api/test_starlette_proxy.py:54-59` et `tests/unit/test_interface_web_starlette.py:142-145` asservissent le fait que `interface_web.app` **n'importe pas** `nlp_model_manager`.

---

## Frères et parent

- **Parent** : [`argumentation_analysis/plugins/`](../README.md), qui décrit notamment les deux sous-paquets documentés. `AnalysisToolsPlugin` ne figure pas dans `_PLUGIN_REGISTRY` de `agents/factory.py` ni dans `orchestration/registry_setup.py`.
- **Frères directs, mesurés** : `semantic_kernel/` (1 module `jtms_plugin.py`, **5 `@kernel_function`** vérifiés AST, monté sur route API dédiée — l'anti-modèle exact de `analysis_tools`). Les trois répertoires de prompts SK natifs (`ExplorationPlugin/Explore/`, `GuidingPlugin/GuidingPlugin/`, `SynthesisPlugin/Synthesize/`) ont été **archivés** vers `docs/archives/plugins_overflow/` (#2145, précédent #321).
- **Frères structurels** (mêmes rôles, autre arbre) : `argumentation_analysis/agents/tools/analysis/` — versions **non** « Enhanced ». Toute affirmation « le `ContextualFallacyAnalyzer` est consommé par X » doit qualifier l'arbre.
- **Faux frères, tous deux retirés** : l'ancien `agents/core/plugin_loader.py` (`PluginLoader`) — seul lecteur du format `manifest.json`, sans appelant de production — a été **retiré** (#2145) en même temps que le descripteur ; son homonyme `plugin_framework/core/plugins/plugin_loader.py`, qui cherchait `plugin_manifest.json`, l'a été aussi (#2099, aucun appelant de production).

---

## Limites connues

**Suivi** : les items **1, 5, 6** sont portés par **#2147** (constructions no-arg, chargement NLP sans appelant, échec silencieux du showcase). L'item **8** documente une ancienne suite, retirée en **#2124** après un relevé de 13 succès et 20 erreurs. Les items **2, 3, 4, 7, 9** restent locaux.

1. **Construction sans dépendance** : `EnhancedContextualFallacyAnalyzer` et `EnhancedComplexFallacyAnalyzer` exigent un détecteur injecté. `EnhancedRhetoricalResultAnalyzer.__init__` exige désormais un analyseur composite : le repli sans argument décrit dans le relevé initial n'est plus présent. L'ancien relevé d'erreurs sur les blocs de démonstration reste à vérifier séparément.
2. ~~**`manifest.json` est rejeté par le seul lecteur de son format.**~~ → **CORRIGÉ par retrait (#2145)** : le descripteur **et** son seul lecteur possible (`agents/core/plugin_loader.py`, 0 appelant de production) ont été retirés ensemble. La voie était inerte par les deux bouts — inutile de réparer un format que personne ne lit.
3. **Deux capacités déclarées sans corps** : `evaluate_argument_list` (`plugin.py`) et `generate_visual_report` (`:120-127`) — autrefois annoncées dans le `manifest.json` retiré, désormais visibles seulement à la lecture de la classe.
4. **`self.visualizer` mort** (`plugin.py`) : le producteur de **tous** les artefacts du paquet n'est jamais appelé par la façade, qui ne sait donc produire aucune visualisation.
5. **Chargement NLP non lancé par la façade** : l'appel à `nlp_model_manager.load_models_sync` dans `AnalysisToolsPlugin.__init__` est commenté. `NLPModelManager.get_model` avertit et renvoie `None` si les modèles ne sont pas chargés ; après chargement, il consulte le dictionnaire des modèles.
6. **Un call-site de production lève et l'erreur est avalée.** `educational_showcase_system.py:356` construit `EnhancedContextualFallacyAnalyzer()` sans détecteur dans un `try` (`:345`) dont l'`except Exception` (`:413-415`) journalise et `return False` : l'agent rhétorique n'est **jamais** créé et l'échec est silencieux pour l'appelant.
7. **Deux entrées « production » mortes** formant une boucle fermée avec leurs tests : `run_advanced_rhetoric_pipeline` (`pipelines/advanced_rhetoric.py`) et `analyze_extract_advanced` (`orchestration/advanced_analyzer.py`).
8. **Ancienne suite in-package : retirée en #2124.** Le relevé initial trouvait 20 erreurs de setup sur 33 tests : dix cibles de `patch` fossiles et dix constructions sans détecteur. Les volets déjà couverts ont été retirés et le volet `complex` a été porté dans la suite canonique, comme indiqué à la section *Tests représentatifs*. Ces chiffres décrivent l'ancienne suite, pas la suite actuelle.
9. **Réserve sur le relevé historique des tests** : sur le siège de la mesure initiale, sans `--disable-jvm-session`, les tests ont été sautés sur une signature JVM ; un run vide ne démontre pas la réussite. Le tableau ci-dessus rapporte un autre relevé, obtenu avec le drapeau.
10. **Ancrages de la fiche amont corrigés** (portée de mesure, sans re-exécution) : `logic/__init__.py` exporte `:11-15` et `__all__` `:17-24` (et non `:9-14` / `:16-23`) ; le graphe de dépendances de la façade est `plugin.py:42-53` (et non `:47-60`), `self.visualizer` `:53` (et non `:60`), `raw_results` `:88-92` (et non `:78-82`) ; le CDN mermaid est `rhetorical_result_visualizer.py:444` (et non `:474`).
11. **Réserve de mesure** : tous les statuts sont statiques (`git grep` sur les fichiers suivis + AST) sauf les trois `TypeError` et les deux comptes pytest, observés à l'exécution. « Vivant » signifie *référencé par du code de production*, jamais *exercé*.

---

*Fiche produite le **2026-09-11** sur la branche `docs/readme/2088-parents` (aucun changement de branche), par mesure directe : AST Python sur les 13 `.py` du sous-paquet, `git grep` sur les fichiers suivis, lecture des call-sites un par un, et deux exécutions pytest (`--collect-only` puis run réel, avec et sans `--disable-jvm-session`). La fiche de départ a été traitée comme une hypothèse et non comme une source : ses affirmations réfutées sont listées dans le rapport de tâche, non reprises ici. **Aucun fichier du dépôt modifié hors ce README** — ni `git add`, ni commit.*

---

*Révision — 2026-09-14, `#2145` (grain finition). `manifest.json` retiré avec son chargeur (`agents/core/plugin_loader.py`, 0 appelant de production) : lignes du descripteur supprimées des tables, limite §2 marquée corrigée par retrait, frères SK archivés vers `docs/archives/plugins_overflow/` (précédent #321). Compteurs `.py` inchangés (le descripteur n'était pas un `.py`). Les trois moteurs et la façade ne sont pas touchés.*

## Enfants documentés

- [`logic/`](./logic/README.md)
