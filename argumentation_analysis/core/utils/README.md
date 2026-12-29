# `argumentation_analysis/core/utils/` — un assembleur d'utilitaires transverses à trois régimes : feuilles réellement consommées, façade de ré-export explicite, et fossiles test-only

20 modules feuilles plus un `__init__.py` : **21 fichiers `.py`, 4191 lignes** à la racine du paquet (re-mesuré le 2026-09-23 ; la suite colocée `tests/` a été retirée le 2026-09-14, #2105). Mesure des importeurs **résolue par `ast`** (`argumentation_analysis.core.utils.<module>`, dédupliquée par `(fichier, ligne)`) : **100 sites d'import de production**, dont **50 pour `crypto_utils` seul** (44 d'entre eux dans `scripts/`) et **20 pour `network_utils`**. **11 modules** ont un import de production direct, **1** n'est atteint qu'en transitif via la façade `file_utils.py`, **8** n'ont aucun consommateur de production. Ce que le paquet fait que ses feuilles ne font pas : `__init__.py` importe 17 modules d'un coup (coût d'import lourd et effets de bord), et `file_utils.py` ré-exporte 13 noms de quatre feuilles en une façade unique que deux consommateurs lisent.

## Rôle et frontière

Le paquet se présente comme une couche d'utilitaires transverses, mais **aucune convention unique ne le traverse** — trois régimes cohabitent, et c'est le fait structurant :

1. **Feuilles réelles**, modules de fonctions pures ou quasi (crypto, logging, réseau, CLI, reporting, chargement/sauvegarde de fichiers) : `crypto_utils.py` (`derive_encryption_key`), `logging_utils.py` (`setup_logging`), `network_utils.py` (`get_resilient_async_client`), `cli_utils.py` (`parse_advanced_analysis_arguments`), `reporting_utils.py` (`generate_markdown_report_for_corpus`), `file_loaders.py` (`load_json_file`).
2. **Façade d'agrégation** — `file_utils.py` ne définit **aucune** fonction (`ast` sur le corps du module : 0 `def`), elle ré-exporte **13 noms nommés** de quatre feuilles (`file_loaders`, `file_savers`, `markdown_utils`, `path_operations`) et les fixe dans `file_utils.__all__`. Jusqu'à la PR #2152 (issue #2146), c'étaient quatre star-imports sur des feuilles sans `__all__` : tout nom public fuyait dans la façade, y compris le paquet PyPI `markdown` importé par `markdown_utils.py`. La fuite est fermée et gardée par `test_facade_does_not_re_export_third_party_modules` dans `tests/unit/argumentation_analysis/utils/core_utils/test_file_utils.py` (`assert not hasattr(facade, "markdown")`).
3. **Fossiles et stub** — `error_management.py` (157 l.) est auto-déclaré « simplifiée pour les tests » (`:7`, `:59`) et réussit toute récupération par simulation en dur (`time.sleep(0.001); return True`, `:85-86`, `:103-104`, `:119-120`). Le paquet héberge aussi un module dont le littéral docstring précède ses imports. (Le doublon interne `run_shell_command` est résolu, voir Limites, item 1.)

La frontière avec le **paquet frère `argumentation_analysis/utils/`** (37 entrées à la racine) n'est **pas étanche** : deux noms de modules existent des deux côtés (`path_operations`, `reporting_utils` ; le `system_utils` de ce paquet a été retiré en #2345), et deux implémentations sont vérifiées dupliquées (`ensure_directory_exists`, `generate_performance_visualizations` — voir Frères et parent). Un comptage par `grep` du nom nu confond donc les deux paquets ; **tous les chiffres de ce README sont résolus par import**, pas par nom de fichier.

## Composants publics

`__init__.py` pèse **939 octets** : 17 instructions `from . import` (`:3-19`) et 17 entrées `__all__` (`:21-39`). **Trois modules sur 20 ne sont pas exportés** — `code_manipulation_utils`, `error_management`, `llm_completion_guard` — importables seulement par chemin explicite.

| Nom | Fichier (lignes) | Statut mesuré (ancres vérifiées) |
|---|---|---|
| `cli_utils` | `cli_utils.py` (290) | vivant ; **5 parseurs actifs** (`:35`, `:87`, `:116`, `:157`, `:246`) + 1 commenté (`:82-86`) ; `DEPRECATED_ORATOR_ALIAS` `:16` |
| `code_manipulation_utils` | `code_manipulation_utils.py` (100) | vivant, mono-consommateur ; non exporté |
| `crypto_utils` | `crypto_utils.py` (418) | **vivant, pivot de flotte** ; `FIXED_SALT:30`, `derive_encryption_key:33`, `load_encryption_key:68` |
| `error_management` | `error_management.py` (157) | **stub test-only** ; `StateManager:8`, `ErrorRecoveryManager:60` ; non exporté |
| `file_loaders` | `file_loaders.py` (213) | vivant (2 directs + 4 noms via façade) ; `load_json_file:23`, `load_csv_file:150`, `load_document_content:186` |
| `file_savers` | `file_savers.py` (147) | **aucun consommateur réel** ; `save_json_file:24` ; seul « appel » = commentaires |
| `file_utils` | `file_utils.py` (66) | **façade vivante**, 0 `def` ; 13 imports nommés `:31-46`, `__all__` `:48-62` (#2152) |
| `file_validation_utils` | `file_validation_utils.py` (125) | test-only ; `check_json_file_valid:51` |
| `filesystem_utils` | `filesystem_utils.py` (185) | test-only (son unique import de production, mort, a été retiré en #2152) ; `ensure_directory_exists:14`, `check_files_existence:73`, `get_all_files_in_directory:127` |
| `llm_completion_guard` | `llm_completion_guard.py` (38) | vivant, récent ; `ReasoningStarvedError:22`, `assert_not_reasoning_starved:26` ; non exporté |
| `logging_utils` | `logging_utils.py` (101) | vivant ; `setup_logging:12` |
| `markdown_utils` | `markdown_utils.py` (182) | transitif via façade ; `save_markdown_to_html:26`, `convert_markdown_file_to_html:152` (0 appelant) |
| `network_utils` | `network_utils.py` (447) | **vivant, 20 sites** ; `network_breaker:34`, `retry_on_network_error:40`, `download_file:80`, `get_resilient_async_client:323`, `get_sdk_facing_async_client` (même chaîne, une couche au-dessus : le client confié au SDK OpenAI, #3719), `build_async_openai_client:344` (constructeur unique des clients `AsyncOpenAI`, #2394 : 18 des 20 sites) |
| `parsing_utils` | `parsing_utils.py` (97) | utilisé par `scripts/utils/analyze_directory_usage.py` ; `parse_colon_separated_string_to_regex_dict:14` |
| `path_operations` | `path_operations.py` (312) | transitif via façade ; `sanitize_filename:38` |
| `reporting_utils` | `reporting_utils.py` (535) | vivant partiel ; 7 générateurs, `save_json_report:19`, `save_text_report:64`, `generate_markdown_report_for_corpus:360`, `generate_overall_summary_markdown:461` |
| `shell_utils` | `shell_utils.py` (144) | vivant ; `run_shell_command:14`, **seule** définition du paquet (le `timeout` de l'ancien doublon `system_utils` y est porté, #2345) |
| `string_utils` | `string_utils.py` (49) | test-only ; `get_significant_substrings:12` |
| `text_utils` | `text_utils.py` (314) | test-only ; `normalize_text:18`, `find_segment_with_markers:186`, `populate_text_segment:255` |
| `visualization_utils` | `visualization_utils.py` (232) | vivant, mono-consommateur, **0 test** ; `generate_performance_visualizations:15` |

## Points d'entrée valides

**Aucun exécutable propre au paquet.** Trois voies réelles, une quatrième dépréciée :

1. **Import direct** — `argumentation_analysis/core/io_manager.py` importe notamment `encrypt_data_with_fernet` depuis `argumentation_analysis.core.utils.crypto_utils`. C'est la voie dominante.
2. **Façade** — `from argumentation_analysis.core.utils.file_utils import load_json_file, ...` (imports de module dans `argumentation_analysis/pipelines/reporting_pipeline.py` et `scripts/reporting/compare_rhetorical_agents_simple.py`). Quatre noms réels atteignent la production par ce chemin (voir Amont / aval) — l'ancien troisième consommateur `embedding_pipeline.py` a été retiré (#2116 A1).
3. **Suite canonique** (`pytest.ini`, `testpaths = tests`) :
   ```
   pytest tests/unit/argumentation_analysis/utils/core_utils/ -v
   ```
   20 fichiers, **361 fonctions `test_`** (comptées par `ast`, re-mesurées le 2026-09-23). Plus le fichier isolé `tests/unit/argumentation_analysis/core/utils/test_llm_completion_guard_1929.py` (6 tests).
4. **Shim déprécié** — `argumentation_analysis/utils/core_utils/` (star-import + `DeprecationWarning`). **0 importeur** (grep plein dépôt : les seules occurrences sont l'avertissement du shim lui-même, des commentaires et des chaînes de chemins de test).

## Amont / aval

Mesure résolue par `ast` sur tout le dépôt, hors `libs/` (vendored), en distinguant **production** (`argumentation_analysis/`, `scripts/`, `project_core/`, `examples/`) et **`tests/`**. **100** sites de production au total (re-mesuré le 2026-09-23).

**Amont (dépendances externes chargées à l'import du paquet)** : `cryptography`, `httpx` (`network_utils.py`), `markdown` (`markdown_utils.py:10`), `unidecode` (`path_operations.py`), `matplotlib.pyplot` + `pandas` (`visualization_utils.py`). Comme `__init__.py:3-19` importe 17 modules, **importer `core.utils` — même pour un seul utilitaire — tire matplotlib et pandas**.

**Aval, du plus consommé au nul** :

| Module | Sites prod | Zones | Ancres |
|---|---|---|---|
| `crypto_utils` | **50** | aa 3, examples 1, project_core 2, scripts 44 | imports de module dans `core/io_manager.py`, `core/source_management.py` et `scripts/security/verify_encrypted_dataset_completeness.py` |
| `network_utils` | **20** | aa 14, scripts 5, project_core 1 | `core/llm_service.py:24` (`get_sdk_facing_async_client`, #3719), `services/fetch_service.py:19` (`retry_on_network_error`, `network_breaker`) ; les 18 autres importent `build_async_openai_client`, souvent en import paresseux dans le corps d'une fonction (`evaluation/judge.py:91`, `orchestration/router.py:240`) |
| `logging_utils` | **9** | aa 5, scripts 4 | `pipelines/analysis_pipeline.py:37`, `agents/core/logic/tweety_initializer.py:22` |
| `cli_utils` | **5** | aa 2, scripts 3 | `scripts/orchestration/run_extract_repair.py:38` |
| `shell_utils` | **4** | project_core 4 | `project_core/core_from_scripts/environment_manager.py:14`, `.../validation_engine.py:6`, `.../strategies/base_strategy.py:4`, `project_core/managers/repository_manager.py:8` |
| `file_utils` (façade) | **2** | aa 1, scripts 1 | imports de module dans `pipelines/reporting_pipeline.py` et `scripts/reporting/compare_rhetorical_agents_simple.py` |
| `file_loaders` | 2 (+4 noms via façade) | aa 1, scripts 1 | `agents/core/informal/informal_definitions.py:44` (`load_csv_file`), `scripts/data_preparation/generate_taxonomy_subsets.py:11` |
| `reporting_utils` | 2 | aa 1, scripts 1 | `pipelines/reporting_pipeline.py:80-82`, `scripts/reporting/compare_rhetorical_agents_simple.py:41` |
| `llm_completion_guard` | 2 | aa 2 | `agents/core/logic/watson_logic_assistant.py:22`, `services/ai_shield/layers/llm_validator.py:14` (**consommateur inter-paquets**) |
| `code_manipulation_utils` | 1 | project_core 1 | `project_core/core_from_scripts/refactoring_manager.py:7`, appelé `:25` et `:31` |
| `visualization_utils` | 1 | scripts 1 | `scripts/reporting/compare_rhetorical_agents_simple.py:38`, appelé `:220` |

**Modules recensés sans consommateur de production le 2026-09-23** : chaque ligne nomme son importeur de `tests/`. Cette classification historique ne tient plus pour `parsing_utils`, désormais utilisé par un script :

| Module | Importeur unique |
|---|---|
| `error_management` | import de module dans `tests/.../test_error_management.py` (seul importeur ; la suite colocée, mesurée aveugle, a été retirée le 2026-09-14, #2105) |
| `file_savers` | import de module dans `tests/.../test_file_savers.py` — appel de production **commenté** à `save_json_file` dans `pipelines/analysis_pipeline.py` |
| `file_validation_utils` | import de module dans `tests/.../test_file_validation_utils.py` |
| `filesystem_utils` | import de module dans `tests/.../test_filesystem_utils.py` (l'import mort de production a été retiré en #2152) |
| `markdown_utils` | import de module dans `tests/.../test_markdown_utils.py` (mais `save_markdown_to_html` est atteint via la façade, cf. ci-dessous) |
| `parsing_utils` | import de module dans `tests/.../test_parsing_utils.py` ; `scripts/utils/analyze_directory_usage.py` utilise aussi `parse_colon_separated_string_to_regex_dict` |
| `path_operations` | import de module dans `tests/.../test_path_operations.py` (`sanitize_filename` n'a plus de consommateur production depuis le retrait d'`embedding_pipeline`, #2116 A1) |
| `string_utils` | import de module dans `tests/.../test_string_utils.py` |
| `text_utils` | import de module dans `tests/.../test_text_utils.py` |

**Chemin transitif par la façade** — noms réellement consommés en production via `file_utils`, remontant à leur feuille :

| Nom | Feuille | Site de production |
|---|---|---|
| `load_json_file` | `file_loaders.py` | imports de module dans `reporting_pipeline.py` et `compare_rhetorical_agents_simple.py` |
| `load_text_file` | `file_loaders.py` | import de module dans `reporting_pipeline.py` |
| `load_csv_file` | `file_loaders.py` | import de module dans `reporting_pipeline.py` |
| `save_markdown_to_html` | `markdown_utils.py` | import de module dans `reporting_pipeline.py` |

(`load_document_content` et `sanitize_filename` ne figurent plus ici : leur unique site de production était `embedding_pipeline.py:59`, retiré #2116 A1.)

La façade `file_utils.py` ré-exporte aussi `save_json_file` et `save_text_file` et quatre noms de `path_operations`, sans qu'aucun de ces noms soit consommé hors tests.

## Statut d'intégration

Verdict mesuré, en trois régimes nets — **20 modules se partitionnent exactement** (re-mesuré le 2026-09-23) :

- **Vivants (11)** — ≥1 import de production direct : `crypto_utils` (pivot de flotte, 50 sites, consommé par `core/` lui-même), `network_utils` (20 sites), `logging_utils`, `cli_utils`, `shell_utils`, `file_utils` (façade), `file_loaders`, `reporting_utils`, `llm_completion_guard`, `code_manipulation_utils`, `visualization_utils`. (`filesystem_utils` n'y figure plus : son seul import de production était mort, et #2152 l'a retiré.)
- **Transitifs seulement (1)** — atteints uniquement par la façade : `markdown_utils` (`save_markdown_to_html`). (`path_operations` a rejoint les inertes : son unique nom de production, `sanitize_filename`, a perdu son consommateur avec le retrait d'`embedding_pipeline`, #2116 A1.)
- **Inertes (8), au relevé du 2026-09-23** — 0 consommateur de production, direct ou transitif : `error_management` (stub), `file_savers`, `file_validation_utils`, `filesystem_utils`, `parsing_utils`, `path_operations`, `string_utils`, `text_utils`. Depuis, #2555 a ajouté l'import manquant de `parsing_utils` dans `scripts/utils/analyze_directory_usage.py`. (`json_utils` a été retiré en #2152, `system_utils` en #2345.)

Au relevé du 2026-09-23, **12 modules sur 20 étaient atteignables en production**, dont **1 seulement via une façade de compatibilité**. Ce décompte n'intègre pas l'import ultérieur de `parsing_utils` par le script indiqué ci-dessus. Les modules alors inertes étaient néanmoins couverts par la suite canonique (**361** fonctions `test_`, re-mesurées le 2026-09-23 par `ast`) : **le vert des tests ne mesure pas l'intégration**.

## Artefacts et lecteurs

Oui, le paquet écrit et lit des fichiers — mais **presque uniquement par sa moitié non consommée** :

- **Écritures** : `reporting_utils.save_json_report:19` / `save_text_report:64`, `file_savers.save_json_file:24`, `file_savers.save_text_file`, `file_savers.save_temp_extracts_json`, `path_operations.archive_file`, `filesystem_utils.create_gitkeep_in_directory`. **Aucune de ces fonctions n'a d'appelant de production** : `save_json_file` n'apparaît que dans un bloc commenté (`analysis_pipeline.py:283-284`), et le `save_json_report` appelé ailleurs (`project_core/core_from_scripts/test_config_definition.py:566`) est celui, homonyme et indépendant, de `project_core/core_from_scripts/common_utils.py`.
- **Lectures effectives** : `file_loaders` (`load_json_file`, `load_text_file`, `load_csv_file`, `load_document_content`) — vivant, y compris via la façade.
- **Déclaré sans lecteur** : `reporting_utils` expose **7 générateurs**, seuls **2** sont importés par `reporting_pipeline.py` : `generate_markdown_report_for_corpus` et `generate_overall_summary_markdown`.
- **Effet de bord à l'import** : la façade attache un `StreamHandler` au logger du module (`file_utils.py`) et émet un `logger.info` **à chaque import** (`:64-66`).
- **Aucun artefact de données ou de journal n'est produit par le paquet lui-même.**

## Tests représentatifs

- **Suite canonique** : `tests/unit/argumentation_analysis/utils/core_utils/` — **20 fichiers, 361 fonctions `test_`** (comptées par `ast`, re-mesurées le 2026-09-23). Plus gros contributeurs : `test_file_utils.py` (40), `test_error_management.py` (32), `test_path_operations.py` (32).
- **Fichier isolé** : `tests/unit/argumentation_analysis/core/utils/test_llm_completion_guard_1929.py` — 6 tests, hors du dossier principal.
- **Ce que les tests mesurent** : majoritairement le **contrat des feuilles** en isolation (mock, `tmp_path`), pas le chemin réel d'intégration. Le cas d'école était `test_file_utils.py:335`, qui patchait `file_utils.markdown.markdown`, c'est-à-dire le **nom du paquet PyPI qui avait fui** dans la façade : le test épinglait un détail d'implémentation de la fuite, pas la façade comme contrat. Depuis #2152, le patch vise le site de résolution réel (`markdown_utils.markdown.markdown`, `:375`).
- **Trou de couverture** : `grep -rl "visualization_utils" tests/` = **0 résultat**. Le module n'est couvert par aucun test ; le seul fichier proche (`tests/unit/argumentation_analysis/utils/test_visualization_generator.py`) teste l'implémentation **du paquet frère**, pas celle-ci.
- **Suite colocée retirée le 2026-09-14 (#2105)** : `core/utils/tests/` (3 fichiers) a été supprimé. Sa suite portait 5 fonctions `test_` et **0 `assert`** (22 `print`), n'était pas collectée (`pytest.ini:2`, `testpaths = tests`) et **ne mesurait rien** : sous une mutation du module qui fait rougir la suite canonique (**4 failed**), elle restait **5 passed**. Sa couverture réelle vivait déjà dans `tests/.../test_error_management.py`.
- **Couverture par fichier** : 20 fichiers de test dans ce dossier (re-mesuré le 2026-09-23) pour 20 modules ; `visualization_utils` reste sans aucune couverture (`grep` = 0) et `llm_completion_guard` est testé hors dossier.

## Frères et parent

- **Parent** : [`argumentation_analysis/core/`](../README.md) — et ce fichier est le **premier README du paquet lui-même** (aucun `.md` à la racine de `core/utils/` avant lui).
- **Shim** : `argumentation_analysis/utils/core_utils/` — `__init__.py` de 11 lignes, star-import de `core/utils/` + `DeprecationWarning`. **0 importeur** : la migration vers le chemin canonique est achevée, le shim est resté derrière.
- **Frère homonyme et collisions vérifiées** : `argumentation_analysis/utils/` — 39 entrées hors `__pycache__` (35 `.py` à la racine, `README.md`, et 3 sous-dossiers : `core_utils/` le shim, `dev_tools/`, `extract_repair/`). Deux noms de modules sont **identiques des deux côtés** (`path_operations.py`, `reporting_utils.py` ; le `system_utils.py` de ce paquet a été retiré en #2345), et deux implémentations sont **dupliquées mot pour mot dans leur rôle** :
  - `ensure_directory_exists` — `core/utils/filesystem_utils.py` vs `argumentation_analysis/utils/system_utils.py` ;
  - `generate_performance_visualizations` — `core/utils/visualization_utils.py` vs `argumentation_analysis/utils/visualization_generator.py` (cette dernière, elle, **est testée**).
  Conséquence pratique : un `grep` du nom nu **surestime** la consommation de ce paquet — c'est la cause mesurée de l'écart entre un comptage nominal et les 2 sites réels de `reporting_utils`.
- **Autres frères** : `argumentation_analysis/agents/utils/` (documenté), `project_core/utils/` (réduit à `shell.py` + `__init__.py` — les commentaires `project_core.utils.file_loaders` disséminés dans le dépôt pointent donc vers un chemin disparu).

## Limites connues

Relevées le 2026-09-11 ; celles corrigées depuis sont barrées, avec leur référence :

**Suivi** : les items **1, 2, 3, 5, 7, 8, 9, 10, 11, 12** sont portés par **#2146**. L'item **6**
(alias sur surface indexée) n'est **pas** une anomalie non gardée : le scanner le détecte
déjà — voir la mesure dans l'item lui-même. Le shim `utils/core_utils/` relève de **#2126**.

1. ~~**Doublon fonctionnel intra-paquet**~~ — **résolu le 2026-09-23 (#2345)**. `run_shell_command` était défini deux fois : `shell_utils.py` (consommé, 5 sites) et `system_utils.py:30` (orphelin, 0 site), avec des contrats qui divergeaient. Le seul apport de l'orphelin, un `timeout` rendu en code -9 avec la sortie partielle, a été porté dans `shell_utils` ; l'orphelin a ensuite été retiré avec sa suite. Ses codes -10 et -11 n'avaient aucun lecteur : les consommateurs ne testent que `== 0` / `!= 0`. Le retrait supprime aussi un effet de bord : `system_utils.py:23` appelait `logging.basicConfig` à l'import du paquet, ce qui configurait le logger racine et rendait sans effet le `basicConfig` qu'une application appelait ensuite. Garde : `tests/.../test_one_run_shell_command_2345.py`.
2. ~~**Doublon JSON inter-modules**~~ — **résolu (#2152, `json_utils` retiré)**. `json_utils.load_json_from_file:22` / `save_json_to_file:61` font le travail de `file_loaders.load_json_file:23` / `file_savers.save_json_file:24` ; les premiers n'ont aucun consommateur, les seconds sont vivants.
3. ~~**Import mort présenté comme consommation**~~ — **résolu (#2152)**. `project_core/core_from_scripts/organization_manager.py:5` importe `filesystem_utils` sans jamais l'utiliser. Un comptage par grep classerait ce module « consommé en production ».
4. **Surfaces déclarées sans consommateur** — `network_utils.download_file:80` (le seul `download_file` appelé ailleurs est l'homonyme indépendant de `core/jvm_setup.py`), `markdown_utils.convert_markdown_file_to_html:152`, les 3 fonctions de `file_validation_utils`, `text_utils.find_segment_with_markers:186` / `populate_text_segment:255` : 0 appelant hors tests.
5. **`cli_utils` : parseurs fossiles** — 5 parseurs actifs (`:35`, `:87`, `:116`, `:157`, `:246`) plus 1 commenté (`:82-86`). **2 sur 5** n'ont aucun appelant de production (`:35`, `:157` : test-only) ; les 3 autres sont appelés par `scripts/orchestration/run_extract_repair.py:48`, `scripts/orchestration/run_verify_extracts.py:46`, `scripts/reporting/generate_rhetorical_analysis_summaries.py:201`.
6. **Alias CLI déprécié sur une surface indexée** — `cli_utils.py:16` conserve, comme littéral d'un flag CLI de compatibilité déprécié (#2009), **le nom d'une source de dataset**. Le commentaire `:11-15` assume le choix (compatibilité de parsing, avertissement `DeprecationWarning`) et exporte la constante pour que les tests l'épinglent sans respeller le nom ailleurs ; le littéral n'en reste pas moins sur une surface indexée par GitHub. Le littéral **n'est pas reproduit ici**.
   **Mesure** : `scan_indexed_surfaces.py --text-file cli_utils.py` **le détecte** (`LEAK line 16, hits=1`) — le terme est un leader déjà présent dans les motifs partagés (`evaluation/leak_patterns.py`, `LEADER_PATTERNS`), donc toute **nouvelle** occurrence serait bloquée par le gate commit (#2014). Le cas est donc **gardé, pas toléré** : ce qui reste ouvert est la ligne préexistante elle-même, pas l'absence de garde. À ne pas confondre avec les noms **absents** des motifs (#2119).
7. ~~**Façade à fuite de noms**~~ — **résolu (#2152)** : `file_utils.py` importe 13 noms nommés et les fixe dans `__all__` (`:48-62`), et `test_file_utils.py:42` garde l'absence de `markdown`. Relevé d'origine : `file_utils.py:42-45` : quatre star-imports sans `__all__` côté feuilles. Tout nom public des quatre feuilles entre dans l'espace de noms `file_utils`, y compris `markdown` (paquet PyPI) et les constantes `PATH_TYPE_*` de `path_operations`. Fait mesuré : `test_file_utils.py:335` patche `file_utils.markdown.markdown`.
8. **Effets de bord et coût d'import** — importer `core.utils` (ou n'importe quelle feuille via `__init__`) tire `matplotlib.pyplot`, `pandas`, `httpx`, `cryptography`, `unidecode` ; `file_utils.py:14-24` ajoute un handler de logging et `:64-66` journalise à chaque import.
9. **Stub test-only, à suite double** — `error_management.py` simule toute récupération (`time.sleep(0.001); return True`, `:85-86`, `:103-104`, `:119-120`) et n'a **aucun consommateur de production**. Sa suite colocée (0 `assert`) a été **retirée** le 2026-09-14 (#2105) après mesure de sa cécité ; sa suite canonique, elle, voit les régressions (sous mutation : 4 failed). **Défaut mesuré et corrigé le 2026-09-14** : `recover_from_errors` marquait la **mauvaise** erreur (index de la sous-liste filtrée appliqué à la liste complète) — une erreur *non* récupérable passait pour traitée pendant que la récupérable restait non traitée, et la méthode rendait `True`. Aucune des deux suites ne couvrait ce cas ; sa suite canonique en porte désormais la régression.
10. **Docstring morte** — `text_utils.py` place ses `import` et `logger = ...` (`:1-4`) **avant** le littéral docstring (`:5-11`) : ce bloc n'est donc pas `__doc__` du module, contrairement à tous ses voisins.
11. **Documentation contredisant le code (close le 2026-09-14)** — le README colocé `core/utils/tests/README.md` annonçait « 27 fichiers .py » pour le paquet parent, mesuré **23 `.py`** à la racine (22 modules + `__init__.py`). Ce README a été **retiré avec la suite aveugle qu'il décrivait** (#2105) : l'écart n'est plus affiché nulle part.
12. **Modules non exportés** — `code_manipulation_utils`, `error_management`, `llm_completion_guard` ne figurent ni dans les `from . import` (`__init__.py:3-19`) ni dans `__all__` (`:21-39`) : atteignables seulement par chemin explicite, ce qui les rend invisibles à un inventaire dérivé de `dir(core.utils)`.

---

*Provenance : 2026-09-11, branche `docs/readme/2088-parents`. Méthode : comptage et résolution d'imports par `ast` (`utf-8-sig`, dédoublonnage par `(fichier, ligne)`, zones production/`tests/` séparées, `libs/` vendored exclu), ancres `fichier.py:ligne` vérifiées une par une par lecture ou `grep -n` ; lignes et tailles en octets mesurées sur le disque. Les chiffres issus d'un `grep` de nom nu ont été écartés au profit des importeurs résolus, le dépôt hébergeant des modules homonymes dans le paquet frère `argumentation_analysis/utils/`. Aucun fichier du dépôt modifié hors ce README.*

*Re-mesure : 2026-09-23 (#2345), même méthode (`ast`, `utf-8-sig`, dédoublonnage `(fichier, ligne)`, production = fichiers suivis hors `tests/` et `libs/`, aucun fichier sauté au parsing). Portée : modules, lignes, `__init__.py`, façade, partition, tableau aval, suite canonique. Elle intègre les corrections de la PR #2152 (façade explicite, `json_utils` retiré, import mort retiré) et la croissance de `network_utils` (#2394), que ce README ne reflétait pas.*

*Ajout #3719 (2026-11-28) : `network_utils` expose un second constructeur, `get_sdk_facing_async_client` — la même chaîne de transport, une couche plus haut, celle que le SDK OpenAI voit (le statut d'erreur lui revient comme réponse, et le SDK lève alors son propre erreur typée). `core/llm_service.py` est le seul siège qui construit un client pour le SDK ; il construit désormais celui-là. Les ancres de ligne et les comptes de sites de ce README ne sont pas re-mesurés ici : seules les mentions de `network_utils` que #3719 déplace sont mises à jour.*
