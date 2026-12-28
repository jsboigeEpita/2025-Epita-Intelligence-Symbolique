# `argumentation_analysis/reporting/` — paquet parent de restitution et d'export multi-format
Parent : [`argumentation_analysis/README.md`](../README.md).

Le paquet agrège **deux populations disjointes** : une chaîne d'assemblage de rapports
`models → data_collector → document_assembler` **scaffold, sans consommateur production**
(données factices), et des **producteurs d'artefacts vivants** (`multi_format_exporter`,
les deux analyseurs de trace, `conversation_balance`, `cross_reference_graph`,
`reprompt_trace`, `summary_generator`) dont la sortie est écrite dans
`docs/reports/spectacular/` — **répertoire suivi par git**, donc surface indexée GitHub.
Le point de fuite potentiel n'est pas dans le paquet : la décontamination vit
entièrement chez l'appelant, `multi_format_exporter` étant un exportateur **brut**.

Mesuré : **16 fichiers `.py` au premier niveau = 6 774 lignes** ; le sous-arbre entier
(avec `restitution/`) porte **36 `.py`**.

---

## Rôle et frontière

Le paquet ne fabrique pas d'analyse : il **transforme un état d'analyse déjà produit en
artefacts lisibles** (JSON/XML/Markdown/CSV/HTML/terminal) et **extrait des rapports de
trace** d'une exécution. Frontière amont unique pour la branche export :
`state.get_state_snapshot(summarize=...)`, attendu par duck-typing
(propriétés `MultiFormatExporter.snapshot` et `MultiFormatExporter.summary` dans
`multi_format_exporter.py`) — le type n'est jamais importé.

Frontière aval : le paquet **produit des chaînes ou des fichiers**, jamais de décision.
L'écriture disque de la chaîne export est faite par les appelants
(`generate_multi_format` dans `scripts/analysis/generate_spectacular_bundle.py`,
`export_state` dans `scripts/analysis/export_scda_state.py`) ; `MultiFormatExporter.to_csv_bundle`
reçoit un répertoire en paramètre (`multi_format_exporter.py`, méthode `to_csv_bundle`) et ne choisit rien.

**Sous-paquet enfant** : `restitution/` (20 fichiers `.py`, ~9 100 lignes) — le rapport
3 actes lisible, qui **remplace** le dump dimensionnel comme sortie par défaut
(`restitution/__init__.py:1-9`, `restitution/renderer.py:4-6`). Il porte sa propre
surface publique (`restitution/__init__.py:32-49`, 15 noms exportés) et son propre
README — le paquet parent n'a **ni l'un ni l'autre**.

Écart de compte à noter : l'énoncé annonce « 16 fichiers `.py`, 15911 lignes ». Mesuré :
16 `.py` **au premier niveau** = **6 774 lignes** ; 15911 = le **sous-arbre entier**
(36 `.py` avec `restitution/`). Les deux moitiés de la phrase ne mesurent pas le même objet.

## Composants publics

`reporting/__init__.py` fait **0 octet** (vérifié : `wc -c` = 0). Le paquet parent
**n'expose rien** : aucun `__all__`, aucun ré-export, aucun import de commodité. Chaque
consommateur paie le chemin complet (`from argumentation_analysis.reporting.X import Y`).
C'est l'inverse exact du sous-paquet `restitution/`, dont l'`__init__.py` (1 364 octets)
déclare un `__all__` de 15 noms. **Il n'existe aucun README.md à la racine du paquet**
(`ls argumentation_analysis/reporting/*.md` → aucun fichier) : l'assemblage n'est
documenté nulle part au niveau parent.

Les 15 modules et leur statut mesuré (sites d'appel production externes / internes au
paquet / fichiers de test) :

| Module | Lignes | Statut mesuré | Ancrage |
|---|---|---|---|
| `__init__.py` | 0 | **vide** — aucune surface | 0 octet |
| `models.py` | 38 | **vivant, consommé interne** (3 sites) | `data_collector.py:16`, `orchestrator.py:4`, `document_assembler.py:21` |
| `document_assembler.py` | 939 | **scaffold** — 0 prod externe, 2 internes | `data_collector.py:17`, `orchestrator.py:38` |
| `data_collector.py` | 353 | **scaffold** — 1 interne, données factices | `orchestrator.py:26`, `data_collector.py`, méthode `DataCollector.gather_all_data` |
| `orchestrator.py` | 73 | **résiduel** — 0 prod, 1 test de garde | `test_import_guard_2076.py`, fonction `test_reporting_orchestrator_imports_cleanly` |
| `reporting.py` | 25 | **résiduel** — 0 consommateur, 0 test | `reporting.py`, fonction `render_markdown_report` |
| `graph_generator.py` | 37 | **coquille vide** — 100 % commentaires | `graph_generator.py:1-37` |
| `trace_analyzer.py` | 1191 | **résiduel** — 0 prod, 3 tests ; **collision de nom** | `trace_analyzer.py`, classe `TraceAnalyzer` |
| `enhanced_real_time_trace_analyzer.py` | 738 | **vivant** — 1 site prod | `analysis_runner_v2.py:68` |
| `real_time_trace_analyzer.py` | 465 | **vivant** — 2 sites prod | `orchestrate_with_existing_tools.py:19`, `educational_showcase_system.py:94` |
| `multi_format_exporter.py` | 394 | **vivant** — 2 sites prod | `export_scda_state.py`, fonction `export_state` ; `generate_spectacular_bundle.py`, fonction `generate_multi_format` |
| `conversation_balance.py` | 182 | **vivant** — 1 site prod (bundle) | `generate_spectacular_bundle.py`, fonction `generate_balance_report` |
| `cross_reference_graph.py` | 448 | **vivant** — 1 site prod (bundle) | `generate_spectacular_bundle.py`, fonction `generate_cross_ref_graph` |
| `reprompt_trace.py` | 219 | **vivant** — 2 sites prod | `generate_spectacular_bundle.py`, fonction `generate_reprompt_trace` ; `conversational_orchestrator.py:962` |
| `summary_generator.py` | 514 | **vivant** — 1 site prod (script) | `generate_rhetorical_analysis_summaries.py:39-40,215` |

Développement des porteurs de sens :

- **`models.py` — la seule convention partagée du paquet.** `ReportMetadata` (`models.py`)
  et `ReportConfiguration` (`models.py`) sont le vocabulaire commun ; trois modules
  les importent. `document_assembler.py` en portait une **copie locale aux champs
  identiques** (`:22`) : elle a été retirée (#2143) au profit de l'import canonique
  (`document_assembler.py:21`). Il ne reste qu'une définition — c'était une duplication
  de définition, pas seulement de nom, et `is` les distinguait à tort.
- **`multi_format_exporter.py` — le cœur de la chaîne d'export.** `MultiFormatExporter`
  couvre les 6 formats : `to_json`, `to_xml`, `to_markdown`, `to_csv_bundle`,
  `to_html`, `to_rich_terminal`. Il lit l'état par `get_state_snapshot(summarize=False)`
  pour le détail (`snapshot`) et `summarize=True` pour la synthèse (`summary`),
  avec cache (`_reset_cache`). `_DIMENSION_LABELS` fixe les
  24 libellés de dimensions — c'est la table de correspondance que tout le rendu partage.
- **Les deux analyseurs de trace sont frères, pas doublons.** `real_time_trace_analyzer.py`
  (`RealTimeTraceAnalyzer`, singleton `global_trace_analyzer`) et
  `enhanced_real_time_trace_analyzer.py` (`EnhancedRealTimeTraceAnalyzer`, singleton
  `enhanced_global_trace_analyzer`) exposent **chacun un singleton de module** et une
  famille de fonctions libres parallèles (`tool_call_tracer` / `enhanced_tool_call_tracer`).
  Vocabulaire distinct (`RealToolCall` vs `EnhancedToolCall`), pas d'héritage commun.

## Points d'entrée valides

Trois entrées réelles, toutes **hors du paquet** (le paquet ne porte aucun `__main__`) :

1. `scripts/analysis/generate_spectacular_bundle.py` — le producteur du bundle capstone.
   Lit `outputs/scda_audit/` (`:47-52`), écrit dans `docs/reports/spectacular` (`:54`).
   Il appelle `MultiFormatExporter` dans `generate_multi_format`,
   `ConversationBalanceAnalyzer` dans `generate_balance_report`, `CrossReferenceGraph`
   dans `generate_cross_ref_graph` et `RepromptTraceExtractor` dans `generate_reprompt_trace`.
2. `scripts/analysis/export_scda_state.py` — export d'un état unique vers un format.
   `--format` ∈ {json,xml,md,csv,html,rich,all} (`:56-62`), `--out` **défaut
   `outputs/scda_export`** (`:25`, gitignoré) ; l'export passe par le scrub partagé
   (`export_state`, `:75`).
3. `scripts/reporting/generate_rhetorical_analysis_summaries.py` — appelle
   `run_summary_generation_pipeline` (`:215`), la seule fonction de pipeline de
   `summary_generator.py`, fonction `run_summary_generation_pipeline`.

Aucun de ces trois scripts n'est référencé par un workflow CI (`.github/workflows/` : 0
occurrence) — les entrées sont **manuelles**.

## Amont / aval

**Amont.** `argumentation_analysis/core/shared_state.py` — `UnifiedAnalysisState`
porte **deux** `get_state_snapshot` (`shared_state.py` et `:1660`) ; c'est le
contrat que `multi_format_exporter` consomme par duck-typing. Le bundle amont réel
est `outputs/scda_audit/` (JSON), **gitignoré** (`.gitignore:171` `outputs/`).

**Aval.** Deux familles :
- *Scripts* (ci-dessus) → artefacts sur disque.
- *Orchestration* : `analysis_runner_v2.py:68` pour l'analyseur de trace enrichi
  (le second site prod historique, `enhanced_pm_analysis_runner.py`, a été retiré — #2638) ;
  `conversational_orchestrator.py:962` pour `RepromptTraceExtractor` ;
  `project_core/rhetorical_analysis_from_scripts/educational_showcase_system.py:94` pour
  l'analyseur de trace simple.

**Aval du paquet parent = `restitution/`**, qui n'est pas dans cette fiche : branché sur
`unified_pipeline.py:418` et `invoke_callables.py:9130/9250/9354`. Le paquet parent et
son enfant sont **deux chaînes indépendantes** : rien dans les 16 modules top-level
n'importe `restitution.*` (0 occurrence).

## Statut d'intégration

Trois régimes coexistent dans le même dossier.

**(a) Vivant et consommé (7 modules).** `multi_format_exporter`, les deux analyseurs de
trace, `conversation_balance`, `cross_reference_graph`, `reprompt_trace`, `summary_generator`.
Chacun a ≥ 1 appelant production nommé ci-dessus. Pour les cinq du bundle, l'unique
appelant est `generate_spectacular_bundle.py` : **facteur de bus 1**, mais appelant réel.

**(b) Scaffold interne (3 modules).** `models`, `data_collector`, `document_assembler`,
plus `orchestrator` qui les pilote. La chaîne est complète et testée, mais son **producteur
de données est factice** : `DataCollector.gather_all_data` retourne une structure codée en
dur (`data_collector.py`, méthode `DataCollector.gather_all_data` — titre « Rapport d'Analyse Automatique », un sophisme
d'exemple, `text_fragment: "..."`). `ReportOrchestrator.generate_report` l'appelle puis
assemble le document. Aucun appelant production : le seul import externe est une **garde
d'import** de test (`test_import_guard_2076.py:26,30`), qui vérifie que le module
s'importe, pas qu'il sert. `document_assembler` et `data_collector` sont donc « vivants par
import, morts par usage ».

**(c) Résiduel (4 modules).** `reporting`, `graph_generator`,
`trace_analyzer`, et `orchestrator` (0 prod). Détail en « Limites connues ».

## Artefacts et lecteurs

**Ce que le paquet écrit, et où — c'est la frontière de confidentialité.**

- Le **seul** chemin d'écriture vers une surface indexée GitHub est
  `scripts/analysis/generate_spectacular_bundle.py`. `OUT_DIR = ROOT / "docs/reports/spectacular"`
  (`:54`). Mesuré : **60 fichiers sont suivis par git** dans ce répertoire
  (`git ls-files docs/reports/spectacular`), `git check-ignore` ne les matche pas.
  Ce sont `corpus_{A..D}.{json,xml,md,html}`, `A/B/C/csv/*.csv`, `balance_corpus_*.md`,
  `cross_ref_graph_corpus_*.{json,dot,mmd}`, `reprompt_trace_corpus_*.{json,md}`,
  `conversation_replay_corpus_*.md`, `README.md`.
- L'amont, `outputs/scda_audit/`, est **gitignoré** (`.gitignore:171`).

**Où vit la décontamination.** Elle est **entièrement chez l'appelant**, jamais dans le
paquet — et les deux appelants partagent **une seule** implémentation depuis #2143 :
`argumentation_analysis/evaluation/state_export_scrub.py` (`:29` `_PRIVACY_STRIP_FIELDS`,
`:42` `_NL_SCRUB_KEYS`, `:62` `_EXCHANGE_SCRUB_KEYS`, `:120` `_scrub_state_for_export`,
`:416` `_global_entity_scrub`). Séquence vérifiée dans le bundle : `_scrub_state_for_export(state_data)`
→ `_DictStateProxy(safe_data)` → `MultiFormatExporter(proxy)` : l'exportateur
ne voit **que** des données déjà nettoyées. `export_scda_state.py` suit la même séquence
(`export_state`, `:75`).

**Contre-vérification.** `grep` de `raw_text|full_text|scrub|privacy` dans
`multi_format_exporter.py` → **0 occurrence**. L'exportateur est brut par conception ;
c'est le découplage qui tient la frontière, pas une garde défensive. Preuve que le
nettoyage tient dans l'artefact commité : `docs/reports/spectacular/A/csv/args.csv`
ligne 2 = `arg_1,<scrubbed>` — identifiants opaques, valeur neutralisée.

**Lecteurs de restitution.** Le paquet parent ne lit aucun de ses propres artefacts : il
n'y a **aucune fonction de relecture** dans les 16 modules (les seules lectures sont
`yaml` de config dans `data_collector.py:83,140`). Les lecteurs vivent dans
`restitution/` (`renderer.py`, `appendix.py`, `readability_gate.py`) et dans
`scripts/analysis/export_scda_state.py` (`_load_state`).

## Tests représentatifs

Deux ensembles, très déséquilibrés :

- **Premier niveau : 11 fichiers de test** dans `tests/unit/argumentation_analysis/reporting/`
  (`test_multi_format_exporter.py`, `test_conversation_balance.py`,
  `test_cross_reference_graph.py`, `test_document_assembler.py`,
  `test_one_report_template_2143.py`, `test_trace_analyzer.py`,
  `test_enhanced_real_time_trace_analyzer.py`, `test_enhanced_trace_analyzer.py`,
  `test_real_time_trace_analyzer.py`, `test_reprompt_trace.py`,
  `test_summary_generator.py`, plus un README et un `__init__.py`).
- **Sous-paquet : 33 fichiers** dans `.../reporting/restitution/`.

Trois modules sont **testés sans être consommés** : `trace_analyzer` (3 fichiers),
`document_assembler` (`test_document_assembler.py:10`), `orchestrator`. Le test devient
alors la seule preuve de vie — un module dont la seule intégration est son test est un
module dont la suppression ne casserait que son test (cf. la garde d'import
`test_import_guard_2076.py:26,30` qui affirme exactement cela).

Les deux suites qui testaient **la même classe sous le même nom** (`UnifiedReportTemplate`)
dans deux modules différents ont été **fusionnées** (#2143) : les 5 assertions que seule
`test_section_formatter.py` portait ont été versées dans `test_document_assembler.py`
avant sa suppression, et `test_one_report_template_2143.py` re-dérive l'unicité de la
définition.

## Frères et parent

**Parent** : `argumentation_analysis/`. Le paquet est un frère de
`orchestration/`, `core/`, `agents/`, `plugins/`, `services/`, `analytics/`,
`visualization/`, `utils/dev_tools/`, `pipelines/`, `cli/`.

**Frère à surveiller — collision de nom de module.** `argumentation_analysis/orchestration/trace_analyzer.py`
existe (10 502 octets, classe `ConversationalTraceAnalyzer:87`) et est **le seul des deux
à être consommé en production** : `conversational_orchestrator.py:51` importe de
`orchestration.trace_analyzer`, pas de `reporting.trace_analyzer`. Deux modules homonymes,
deux contenus sans rapport (`TurnTrace`/`PhaseTrace`/`ConvergenceMetrics` d'un côté,
`ExtractMetadata`/`StateEvolution`/`AgentSession` de l'autre), un seul vivant. Un
`grep trace_analyzer` mesure indifféremment les deux.

**Frère de contrat** : `orchestration/invoke_callables.py` (9 000+ lignes) est le gros
voisin qui consomme `restitution/` et non le paquet parent.

**Enfant** : `restitution/` — décrit en « Rôle et frontière ». Deux chaînes parallèles,
zéro import croisé parent→enfant.

## Limites connues

Relevé d'anomalies, **aucune corrigée** (lecture seule).

1. ~~**Duplication lourde `section_formatter.py` / `document_assembler.py`.**~~ **Corrigé
   (#2143).** Même nom de classe (`:45` / `:38`), mêmes 13 méthodes, **créés par le même
   commit** `3aefda0e feat(reporting): Refactor report_generation.py into new package`.
   Mesure avant fusion : recensement AST — 13/13 méthodes présentes des deux côtés,
   **11 divergentes**, **202 lignes normalisées divergentes** (hors commentaires pleine
   ligne, indentation et lignes vides) ; puis exécution différentielle sur 20 cas × 4
   formats + 8 méthodes privées : markdown/console/json **octet pour octet identiques**,
   HTML identique hors espaces inter-balises. Survivant : `document_assembler` (2 sites
   internes) ; `section_formatter` (0 importeur, 0 consommateur interne) supprimé après
   versement de ses 5 assertions uniques.
2. ~~**`ReportMetadata` défini deux fois avec les mêmes champs**~~ **Corrigé (#2143).**
   Le canonique est `models.py:15`, importé par `data_collector.py:16`, `orchestrator.py:4`
   et désormais `document_assembler.py:21`. Le commentaire d'intention de
   `data_collector.py:15` (« UnifiedReportTemplate est défini dans document_assembler.py
   (pas dans models) ») reste vrai, mais n'a plus d'homonyme pour l'entretenir.
3. **Docstring contredisant le code.** `data_collector.py:120` : « Nécessite
   UnifiedReportTemplate de `.models` » ; or la ligne 17 importe de `.document_assembler`.
   La ligne 15 commente la correction, la ligne 120 ne l'a pas reçue.
4. **`graph_generator.py` est une coquille** : 37 lignes, 100 % docstring et commentaires
   (`:1-37`), zéro `def`, zéro `class`. Il s'annonce comme un module d'accueil pour de
   futures implémentations.
5. **Deux modules morts confirmés par une source tierce.** `restitution/pipeline_adapter.py:9`
   qualifie le dump `render_markdown` (`UnifiedReportTemplate`) de « dead code on the
   spectacular path » ; `restitution/renderer.py:4-6` dit le remplacer. Le paquet
   parent héberge donc une classe que son propre successeur déclare morte.
6. **`orchestrator → data_collector → document_assembler` : chaîne complète à données
   factices.** `data_collector.py`, méthode `DataCollector.gather_all_data` retourne une structure d'exemple codée en dur
   (dont un sophisme d'illustration). Le `reporting/__init__.py` vide et l'absence de
   README parent signent le même état : l'assemblage n'est jamais devenu un chemin réel.
7. **Surface déclarée sans consommateur (mineure).** `analysis_runner_v2.py:68` importe 7
   noms de `enhanced_real_time_trace_analyzer` ; **2 ne sont jamais utilisés** dans le
   fichier (`enhanced_global_trace_analyzer`, `get_enhanced_pm_report` — 1 occurrence
   chacun = la ligne d'import). Les 5 autres sont réellement appelés.
8. ~~**`export_scda_state.py` a un défaut d'écriture non sûr.**~~ **Corrigé (#2143).**
   `--out` vaut `outputs/scda_export` (`:25`), gitignoré par `.gitignore:171`, et le
   contenu passe par le scrub partagé **avant** écriture (`export_state`, `:75`). Les
   deux dimensions sont traitées séparément — destination **et** contenu. Gardes :
   `tests/unit/scripts/analysis/test_export_scda_state_privacy.py` vérifie le défaut via
   `git check-ignore` (avec un contrôle de non-aveuglement de l'instrument), et qu'un
   état porteur de `raw_text` et d'une entité ressort sans l'un ni l'autre, agrégats
   intacts.
9. **`restitution/state_adapter.py.bak`** (5 516 octets, non suivi par git) traîne dans
   l'arbre de travail. **Correction d'une affirmation initiale** : il n'est **pas**
   capturable par un `git add -A` — `git check-ignore -v` le résout sur
   `.gitignore:103:*.bak`. Il reste visible dans un `ls`, mais l'index l'exclut : le
   risque est celui d'un fichier de travail oublié, pas celui d'une fuite par staging.
10. **Aucun appelant CI.** Les trois points d'entrée sont manuels : le bundle commité
    dans `docs/reports/spectacular/` (60 fichiers suivis) peut donc dériver du code qui
    le produit sans qu'aucun contrôle automatique ne le signale.

---

*Provenance de mesure : branche `docs/readme/2088-parents`, 2026-09-11. Les 16 modules `.py` de*
*premier niveau de `argumentation_analysis/reporting/` sont identiques à ceux d'`origin/main`*
*(`git diff --name-only origin/main...HEAD -- argumentation_analysis/reporting/` → vide).*
*Vérifié sur cette branche : `__init__.py` 0 octet · 16 `.py` / 6 774 lignes au premier niveau ·*
*36 `.py` dans le sous-arbre · 60 fichiers suivis dans `docs/reports/spectacular` · `
.gitignore:103` couvre `*.bak`. Fiche produite en **lecture seule** — aucun fichier du dépôt*
*modifié hors ce README.*

*Révision #2143 (2026-09-13, branche `fix/2143-single-report-template`) : `section_formatter.py`
et son test sont supprimés — le premier niveau passe de 16 à 15 `.py` ; `document_assembler.py`
descend à 939 lignes et absorbe l'import canonique de `models.py` (`:21`) ; le scrub d'export
devient partagé, **hors du paquet parent**, dans
`argumentation_analysis/evaluation/state_export_scrub.py` (452 lignes), consommé par les deux
scripts d'export. Les chiffres de la fiche du 2026-09-11 sont conservés ci-dessus tels quels :
ils mesurent l'état antérieur.*

## Enfants documentés

- [`restitution/`](./restitution/README.md)
