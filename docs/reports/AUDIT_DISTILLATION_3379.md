# Audit de distillation — ce que chaque projet étudiant offre que le tronc ne porte pas au lecteur (#3379)

Le 03/11, deux capacités nommées par l'utilisateur manquent au tronc : les personas
historien/stratège, et un moteur de stratégie qui oriente l'analyse. La distillation avait été
annoncée finie (#35). « Intégré » voulait dire *enregistré et appelable* — jamais *sa
contribution singulière atteint le lecteur*. Cet audit mesure, projet par projet, la distance
entre les deux.

## Méthode — trois instruments, un par colonne

Chaque colonne de la table vient d'une mesure, pas d'une impression :

1. **Consumer de production** — census des `capability="…"` sous `argumentation_analysis/`
   (les règles de #1842/#1980 : `add_phase(capability=…)`, jamais un test seul) :
   ```bash
   grep -rn 'capability="' --include=*.py argumentation_analysis/ \
     | sed 's/.*capability="\([a-z_]*\)".*/\1/' | sort | uniq -c | sort -rn
   ```
2. **Atteint le rendu ?** — census des champs lus par la surface de restitution (les plugins
   d'actes + leurs extracteurs, `argumentation_analysis/reporting/restitution/`) :
   ```bash
   grep -ohE 'getattr\(state, "[a-z_]+"' argumentation_analysis/reporting/restitution/*.py \
     | sed 's/getattr(state, "//;s/"//' | sort | uniq -c | sort -rn
   ```
   Un champ écrit par une phase mais absent de cette liste n'atteint jamais les quatre actes
   (`act1_framing`, `act2_narrative`, `act3_conclusion`, `narrative_synthesis`).
   **Limite de l'instrument** (review R1140) : ce census ne voit que la forme
   `getattr(state, "…")` **et ne couvre que `reporting/restitution/`** — une lecture
   `state.champ` directe, une lecture via un dict exporté, ou une lecture dans un
   producteur d'acte qui vit sous `plugins/` lui échappent toutes (mesuré : la cellule
   ATMS de la première version disait « aucun lecteur » à tort —
   `narrative_synthesis_plugin.py:143` lit `atms_contexts`). Pour chaque cellule
   « aucun lecteur » ci-dessous, l'instrument est donc le grep du **nom de champ sur
   tout l'arbre**, qui voit toutes les formes — ex. `git grep -n semantic_index_refs`
   ne rend que le producteur (`shared_state.py`), la plomberie d'export
   (`sanitize_state.py`, `conversational_benchmark.py`, `run_spectacular_comparison.py`)
   et des tests : aucun acte.
3. **Où il vit** — lignes d'enregistrement dans `orchestration/registry_setup.py` et sites
   d'appel dans `orchestration/invoke_callables.py`.

## Table — un projet, une ligne

| projet | capacité offerte (README/code) | où elle vit dans le tronc | consumer de production | atteint le rendu ? | singulier vs zero-shot ? | verdict |
|---|---|---|---|---|---|---|
| **1.4.1-JTMS** | graphe de croyances à justifications, rétraction, chargement JSON (`README.md`) | `services/jtms/jtms_core.py` (JTMS), `services/jtms/atms_core.py` (ATMS) ; enregistrés `registry_setup.py:178-196` | `belief_maintenance` ×12 (`orchestration/workflows.py:261,351,541,680`…), `atms_reasoning` ×3 (`workflows.py:1044`, `workflows/formal_verification.py:167`) | **non dans les actes du panel** : la phase `narrative_synthesis` — dont la prose en f-string portait « Le système JTMS maintient N croyance(s) », et la ligne de l'ATMS — a quitté le workflow `spectacular` (#1115), que le panel exécute ; la dernière forme qui restait dans les actes était la plus petite rétraction, qui comptait les passages que le détecteur de sophismes avait déjà signalés (86 résultats sur 86), et #4225 l'a prise dehors le 27/12, à juste titre. L'annexe garde le chiffre et dit ce qu'il compte. Census du 29/12 (c28a, c28b, c29a, c29b ; `scripts/audit/reach_census.py`, table complète dans #3550) : champ rempli 9/10, **aucun projecteur Act III**, nommé dans les actes **0/10 sur c29b** (8/10 sur c28a et c28b, 4/10 sur c29a). **Ce que le census ne lit pas** : `state.jtms_beliefs` reste lu par la convergence (`plugins/narrative_synthesis_plugin.py:518` → `reporting/restitution/global_projection.py:78`), où la rétraction reste un signal **dérivé**, jamais un témoin (#3145) ; la colonne « nommé dans les actes » compte le vocabulaire du projet (`r[ée]tractation`), pas cette lecture — l'absence de projecteur Act III n'est pas un zéro mesuré | **la question a été mesurée** : « quel passage n'a plus de raison si celui-ci est retiré ? » ; le JTMS répond, mais la même raison est retrouvée deux fois sur 1 document sur 9 (#4272) | **kept, à l'annexe avec sa mesure** (le troisième état de #3550) : le lecteur n'apprend rien de ce projet dans les actes aujourd'hui ; voir le verdict JTMS de #1644 ci-dessous |
| **1_2_7_argumentation_dialogique** | débat multi-agents, 6 personnalités argumentatives (`README.md`) | `agents/core/debate/debate_agent.py` (DebateAgent 8 personnalités) ; enregistré `registry_setup.py:134-139` ; le vocabulaire dialogique Walton-Krabbe vit dans `debate/protocols.py` (#2137, #1649) | `adversarial_debate` ×9, `dialogue_protocols` ×3 (`workflows.py:956,1289`, `workflows/formal_debate.py:67`) | **oui** : `state.debate_transcripts` lu par `act2_narrative_plugin.py:1344` et `act3_conclusion_plugin.py:2701` (échanges non vides seulement) | **partiellement** — les tours structurés + score + gagnant sont instrumentaux ; la prose d'un tour reste du modèle | **kept and reaching the reader** |
| **2.1.6_multiagent_governance_prototype** | benchmark de gouvernance multi-agents : négociation, **apprentissage (Q-learning)**, **formation de coalitions**, simulation réseau, **analyse de manipulabilité** (`README.md`) | votes/scrutins : `agents/core/governance/governance_methods.py` + `social_choice.py`, plugin `plugins/governance_plugin.py` ; personnalités/coalitions/Q-learning : `agents/core/governance/governance_agent.py:38,68,83` — enregistré `registry_setup.py:151-161` | `governance_simulation` ×11. La phase de production (`_invoke_governance`, `invoke_callables.py:3024`) agrège des positions amont en un vote formel + délibération LLM. Les agents sont instanciés comme électeurs : un `Agent(elector_<vertu>, personality="stubborn", preferences=ordre)` par vertu (`_derive_governance_profile`, `:2683`, construction `:2747-2753`). **Re-lecture du 13/11** : la négociation tourne. `play_sensitivity` (`:3162`) rejoue le profil sous des postures de négociation (`coalition_play.py:89` appelle `negotiate`) et écrit `coalition` dans le verdict (`:3170`, #3418). La manipulabilité du profil déclaré est calculée par `compute_manipulability` (`:3182`, le moteur de #3385). Le Q-learning ne tourne pas : `git grep -n -e '\.update_q(' -e 'update_memory(' -- argumentation_analysis/ api/ scripts/` rend la définition `governance_agent.py:112` et l'appel interne `:133`, aucun appelant de `update_memory`. Le grep que cette cellule citait le 04/11 (« 0 hit » sous `orchestration/` et `plugins/`) rend 16 lignes le 13/11. **Re-scope du 13/11, câblé le 14/11 (#3386)** : les électeurs propres au document existent — `_derive_player_profile` (`:2768`) bâtit un électeur par joueur de la lecture stratège (`strategic_read.players`, postures ancrées par #3430) votant son classement enregistré des cadrages (`strategic_read.options`), et le verdict porte leur jeu sous `players_play` (`:3232-3254`), écrit sur l'état par le writer (`state_writers.py:995-997`,`:1060` → `add_governance_decision`, `shared_state.py:1898-1903`) | **votes : oui** : `state.governance_decisions` lu 4× (`act2_narrative_plugin.py`, `act3_conclusion_plugin.py`, `cited_units.py`, `reading_record.py`). **Coalitions et manipulabilité, cycle 6 du panel** (mesures 1 et 2 ci-dessous) : le jeu de coalitions tourne sur 9 documents sur 9. Il ne change le vainqueur sur aucun (`outcome_changed` 0 sur 9) et dépend de la posture sur 9 (`stance_dependent`), donc sa ligne (`coalition_note`, `coalition_play.py:269`) ne s'imprime sur aucun. La ligne de manipulabilité entre dans les prompts des actes II et III (`act2_narrative_plugin.py:2548`, `act3_conclusion_plugin.py:3796`) sur 5 documents ; aucun des 9 rendus ne contient le mot « manipulab » (le dixième état n'a pas d'acte rendu). Le cycle 6 précède #3524 ; #3530 a rouvert le champ sous la règle des points (Borda), où un déplacement profitable existe. Rejeu gratuit par le moteur livré sur les états enregistrés : c6, 2 des 9 profils portent un témoin (8 ont un gagnant de Borda) ; c7, 5 des 8 profils enregistrés. Le bloc Condorcet reste vide par structure (0 témoin sur 12 profils à gagnant, #3524/#3529) : c'est le bloc Borda qui produit `governance_verdict["manipulability"]`, et la ligne ne s'imprime que sur ces profils. **Jeu des joueurs, cycles 6 et 7** : le comptage à travers les seams de production (`scripts/panel/count_player_play_3386.py`) donne `outcome_changed` sur 0 de 9 documents exécutables au cycle 6 (1 non exécutable : moins de 2 cadrages) et 0 de 8 au cycle 7 (2 non exécutables), `stance_dependent` sur tous — annexe : la mesure vit sur l'état (`players_play`), aucune phrase ne la lit (`coalition_note` lit la clé `coalition` du jeu de vertus, inchangée) ; **re-compte du 25/11** : 0 sur 143 documents exécutables sur 17 cycles. Depuis #3692 le même producteur imprime la voix de première place du vainqueur déclaré (`declared_winner_firsts`, un compte) : 0 document à 0 sur 143 au 27/11, et c'est le signal atteignable que porte désormais le déclencheur de réouverture | votes : **oui** (le scrutin est instrumental) ; coalitions/Q-learning/manipulabilité : **oui, singulier** (nommé par l'utilisateur) — coalitions et manipulabilité calculées, pas rendues | **kept and reaching** (votes) **+ annexe mesurée** (le jeu des joueurs est câblé et enregistré, jamais rendu : 0 sur 9 au cycle 6, 0 sur 8 au cycle 7 ; coalitions de vertus jouées sans effet sur l'issue) ; manipulabilité : producteur rétabli par #3530 (au prompt sur 2 des 9 états c6 ; le rendu du prochain cycle la mesurera) ; **Q-learning : retiré du tronc le 29/12 (#3386)** — aucun appelant de production, non applicable à l'analyse mono-document (un épisode par document, pas de flux d'épisodes ; `update_memory` sans appelant) ; le dossier étudiant 2.1.6 n'est pas touché → issues #3386 (câblée, annexe), #3530 |
| **2.3.2-detection-sophismes** | pipeline NLP hybride, explicable, de détection de sophismes en français (`README.md`) | `agents/core/informal/` + `plugins/french_fallacy_plugin.py` (3 niveaux) + `plugins/fallacy_workflow_plugin.py` (descente hiérarchique, `registry_setup.py:250-255`) ; détecteur auto-hébergé `:234` | `hierarchical_fallacy_detection` ×9, `neural_fallacy_detection` ×6, `fallacy_winner_reading` ×3 | **oui** : `state.identified_fallacies` lu 8× (`act2`, `act3`, `cited_units.py`, `conclusion_salience.py`) | **oui** — la descente de taxonomie calibrée est l'instrument que le zero-shot n'atteint pas (« the Cap », #3374) | **kept and reaching the reader** |
| **2.3.3-generation-contre-argument** | analyser un argument, identifier ses vulnérabilités, générer des contre-arguments typés (`README.md`) | `agents/core/counter_argument/` (5 types + 5 stratégies, `definitions.py`) ; enregistré `registry_setup.py:98` | `counter_argument_generation` ×14 | **oui** : `state.counter_arguments` lu 4× (`act2`, `act3`, `cited_units.py`, `reading_record.py`) | **partiellement** — la sélection par cibles et la citation d'unités sont instrumentales | **kept and reaching the reader** |
| **2.3.5_argument_quality** | 9 vertus argumentatives détectées par heuristiques linguistiques, note par vertu (`README.md`) | `agents/core/quality/quality_evaluator.py` (9 vertus) + `agentic_virtue_detectors.py` (LLMCallable injectable) ; enregistré `registry_setup.py:114-119` | `argument_quality` ×22 (le plus demandé du tronc) | **oui** : `state.argument_quality_scores` lu 8× (`act2`, `act3`, `conclusion_salience.py`, `specialist_roles.py`) | **partiellement** — les heuristiques (connecteurs, Flesch, regex citations) sont instrumentales ; la note globale reste du modèle | **kept and reaching the reader** |
| **2.3.6_local_llm** | API de détection de sophismes sur LLM local (`README.md`) | `services/local_llm_service.py` (adapteur OpenAI-compatible) + `self_hosted_fallacy_detector` (`registry_setup.py:234`) | `local_llm` ×3 au census : deux phases, dans les workflows `standard` et `full` (`workflows.py:348`, `:507`), et le libellé d'absence `act3_conclusion_plugin.py:1608`. **Re-lecture du 13/11** : aucune phase `local_llm` dans `build_spectacular_workflow` (`workflows.py:818`), le workflow que le panel exécute (défaut de `scripts/dataset/run_corpus_batch.py:1100`, que `scripts/panel/run_cycle.py:237` lance sans `--workflow`) | **statut seulement, et pas sur le panel** : les lecteurs existent (`_collect_local_llm_dimension`, `act3_conclusion_plugin.py:1572` ; `_local_llm_reading_line`, `reading_record.py:469` ; statuts depuis #3113). Au cycle 6, la phase n'apparaît dans aucun `workflow_results` et `local_llm_results` est vide sur 10 documents sur 10 (mesure 3 ci-dessous). Une liste vide est un silence par conception (`act3_conclusion_plugin.py:1580-1582`) | **non** — infrastructure de routage, pas une capacité d'analyse | **kept, statut hors du workflow du panel** (atteint le lecteur comme statut dans `standard` et `full` seulement ; la capacité analytique est celle de 2.3.2) |
| **3.1.5_Interface_Mobile** | app mobile d'analyse d'arguments (`README.md`) | `api/routers/mobile_endpoints.py`, monté `api/main.py:14,103` | surface HTTP (`/api`), **pas de phase** | n/a — canal de distribution, pas un producteur d'analyse | **non** — un canal | **kept** (canal de livraison) |
| **abs_arg_dung** | agent d'argumentation abstraite de Dung sur Tweety (`README.md`) | `state.dung_frameworks` + `reporting/restitution/native_dung.py`, `dung_reader.py` | `dung_extensions` ×7, `ranking_semantics` ×5 | **oui, richement** : `dung_frameworks` lu 5× (`act2`, `act3`, `cited_units.py`, `native_dung.py`) + le lecteur dédié `dung_reader.py` ; les rejections Dung nourrissent la convergence (`global_projection.py`, `_native_dung_rejections`) | **oui** — les extensions de sémantiques sont l'instrument nommé par le Cap | **kept and reaching the reader** |
| **Arg_Semantic_Index** (sujet 2.4.1) | indexation sémantique et recherche sur discours historiques, Kernel Memory (`README.md`) | `services/semantic_index_service.py`, enregistré `registry_setup.py:315-324` avec `invoke=_invoke_semantic_index` | `semantic_indexing` ×5 (`workflows.py:191`, `:385`, `:869`, `workflows/democratech.py:126`, `workflows/fact_check_pipeline.py:65`). **Re-lecture du 13/11** : depuis la v1 de #3387 (#3426), la phase (`_invoke_semantic_index`, `invoke_callables.py:4995`) classe les passages du document analysé contre la thèse de la première lecture et rend `priority_spans` (`:5071`) | **oriente la sélection ; effet sur le rendu non mesuré**. `semantic_priority_spans` est non vide sur 10 documents sur 10 au cycle 6 (mesure 3 ci-dessous), et le sélecteur de budget le lit (`_selection_priority_spans`, `invoke_callables.py:9727`, appel `:9840`). Aucun acte ne lit les passages eux-mêmes ; ce qu'ils changent au rendu demande une ablation (#3548, suite de #3387). La branche `semantic_index_refs` n'a plus de producteur : `_write_semantic_index_to_state` (`state_writers.py:1341`) ne l'écrit qu'à partir d'une clé `results` que la phase ne rend pas, et le champ est vide sur 10 sur 10 (mesure 3). Ses seuls lecteurs comptent, exportent ou effacent (`shared_state.py:2803,2853`, `sanitize_state.py:258`, `conversational_benchmark.py:84`, `scripts/run_spectacular_comparison.py:103` ; `git grep -n semantic_index_refs -- ':!tests/' ':!docs/'`) | **potentiellement** — l'ancrage KB orienterait l'analyse (cf. #2960) | **kept, oriente la sélection** (v1) ; **#3548** : le second lecteur existe au niveau service (`build_corpus_kb`/`query_corpus_for_claim`, `semantic_retrieval.py`), la branche `semantic_index_refs` est devenue offsets-only (plus de `query`/`snippet`) et l'Acte I la lit (« la même thèse figure déjà dans un autre document du corpus ») ; effet au rendu mesuré quand un run payé l'exercera |
| **speech-to-text** (sujet Custom) | transcrire l'audio puis analyser le texte (`README.md`) | `services/speech_transcription_service.py`, enregistré `registry_setup.py:326-331` | `speech_transcription` ×3 | n/a — canal d'**entrée**, la barre du rendu ne s'applique pas (le texte transcrit entre par le chemin normal) | **non** — un modality d'entrée | **kept** (canal d'entrée ; pas d'issue : pas de contribution analytique singulière) |
| **CaseAI** | front-end conversationnel (Slack) | **aucune référence dans le tronc** — `grep -rln "CaseAI\|caseai\|slack" argumentation_analysis/ api/ interface_web/` = 0 hit | aucun | n/a | **non** — un canal de livraison | **not ported** — raison consignée : canal de livraison sans contribution analytique ; pas d'issue ouverte pour cette raison |

Sujets de `docs/projets/sujets/` portés par le tronc sans dossier étudiant numéroté : **2.5.6**
(protection attaques adversariales → `ai_shield_service`, `registry_setup.py:701-706`),
**DEMOCRATECH** (`workflows/democratech.py` et le workflow `governance`), **2.5.3** (serveur
MCP → `services/mcp_server/tools/capability_tools.py`, `specialized_tools.py`), **3.1.1**
(interface web → `interface_web/`), **1.1.5** (formules booléennes → logique propositionnelle,
`fol_reasoning` ×6 / `propositional_logic` ×6). Aucun de ces cinq n'est « étudiant intégré » au
sens de #35 ; ils sont cités pour fermer l'énumération de l'issue.

## Lentilles formelles — les cinq réponses (#1644, 29/12 et 01/01)

La table des projets mesure l'accès au lecteur ; elle ne suffit pas à établir que
l'inférence d'une lentille est juste ou différenciante. Les cinq questions de #1644
ont été relues par le coordinateur : les résultats ci-dessous reprennent son
[State du 29/12](https://github.com/jsboigeEpita/2025-Epita-Intelligence-Symbolique/issues/1644#issuecomment-8202343237), sans nouveau comptage. La réponse de la lentille
bipolaire est du 01/01.

| Lentille et question | Verdict et mesure | Suite |
| --- | --- | --- |
| ASPIC+ — que vise l'attaque ? | **Hors de portée sur les lectures mesurées** : 8 attaques justes sur 21 enregistrées par le cadre ; 14 éléments justes sur 37 quand la question est posée directement au texte. | #1649 fermée. |
| Bipolaire — soutien et attaque ensemble | **Non différenciant pour son solveur** : sur les dix états de c30, 204 attaques sont construites et aucune n'arrive au solveur, sur aucun document (barre : 3) ; son appel a quitté la phase. **Les soutiens entre passages restent et atteignent le lecteur** sur trois rapports de dix. Lus à la main sur 18 passages (c28 et c30) : au moins un autre argument s'y appuie sur 17, le nombre imprimé est juste sur 4. | #3544 fermée le 01/01 (#4385) ; le nombre quitte la phrase avec #4389. |
| Premier ordre — que déduire des prémisses ? | **Non différenciant sur le panel** : 1 constat juste sur 3 ; le solveur a accepté les deux autres, erronés. Cohérence et déduction restent en annexe. | #3545 fermée ; State du 25/12 sur #1644. |
| DeLP — quelle règle l'emporte, et pourquoi ? | **Le verdict atteint le lecteur** : 15 documents sur 15 de c28 le portent mot pour mot ; le « pourquoi » (la règle plus spécifique) n'a jamais été construit. Atteindre le lecteur ne prouve pas ici une différenciation. | #3546 fermée. |
| JTMS — que perd-on si un soutien est retiré ? | **Le raisonneur répond, mais les liens varient selon le tirage** : la même raison est retrouvée deux fois sur 1 document sur 9. | #4272 fermée ; la ligne JTMS de la table reste à l'annexe avec sa mesure. |

Sur texte inventé à structure claire, les solveurs répondent correctement et de
façon stable ; sur les discours mesurés, les liens, attaques ou règles fournis
sont erronés environ une fois sur deux et varient avec le tirage. Ce constat porte
sur leurs entrées, pas sur une incapacité démontrée des solveurs. Les cinq questions
ont leur réponse : #1644 est fermée avec cette table.

## Re-lecture du 13/11 — les mesures citées par la table

Le 13/11, trois lignes ont été relues contre `main` (après #3531) et contre les états
enregistrés du cycle 6 du panel (10 documents). Ce cycle a tourné à la tête de `main`
après la fusion de #3521, donc avant #3524. Les états vivent sous
`argumentation_analysis/evaluation/results/panel_cycles/c6/states/` (gitignoré) : les
commandes ci-dessous tournent depuis la racine du dépôt, sur un siège qui les détient,
dans l'environnement conda du siège. Elles ne comptent que des champs ; aucune n'affiche
de texte ni d'identifiant de document.

Mesure 1 — gouvernance (sortie : `10 9 9 0 9`, soit états, documents avec une décision,
documents avec un jeu de coalitions, `outcome_changed`, `stance_dependent`) :

```bash
python -c "import glob,json;S=[json.load(open(f,encoding='utf-8')) for f in glob.glob('argumentation_analysis/evaluation/results/panel_cycles/c6/states/state_full_*.json')];D=[[d for d in s.get('governance_decisions') or [] if isinstance(d,dict)] for s in S];D=[x for x in D if x];C=[[d.get('coalition') or {} for d in x] for x in D];print(len(S),len(D),sum(any(c) for c in C),sum(any(e.get('outcome_changed') for e in c) for c in C),sum(any(e.get('stance_dependent') for e in c) for c in C))"
```

Mesure 2 — ce que `coalition_note` donne aux prompts des actes, et ce que les actes rendus
contiennent (sortie : `0 5 0 9`, soit documents avec la ligne « Jeu de coalitions »,
documents avec la ligne « Manipulabilité », documents dont l'un des quatre actes contient
« manipulab », documents dont au moins un acte est rendu) :

```bash
python -c "import glob,json,re;from argumentation_analysis.agents.core.governance.coalition_play import coalition_note;S=[json.load(open(f,encoding='utf-8')) for f in glob.glob('argumentation_analysis/evaluation/results/panel_cycles/c6/states/state_full_*.json')];N=[' | '.join(coalition_note(d) for d in s.get('governance_decisions') or [] if isinstance(d,dict)) for s in S];A=[' '.join(str(s.get(k) or '') for k in ('act1_framing','act2_narrative','act3_conclusion','narrative_synthesis')) for s in S];print(sum('Jeu de coalitions' in n for n in N),sum('Manipulabilit' in n for n in N),sum(bool(re.search('manipulab',a,re.I)) for a in A),sum(bool(a.strip()) for a in A))"
```

Mesure 3 — local LLM et index sémantique (sortie : `10 0 10 0 0 10`, soit états,
`local_llm_results` non vide, `semantic_priority_spans` non vide, `semantic_index_refs`
non vide, `workflow_results` nommant `local_llm`, `workflow_results` nommant
`semantic_index`) :

```bash
python -c "import glob,json;S=[json.load(open(f,encoding='utf-8')) for f in glob.glob('argumentation_analysis/evaluation/results/panel_cycles/c6/states/state_full_*.json')];W=[json.dumps(s.get('workflow_results') or {}) for s in S];print(len(S),*(sum(bool(s.get(k)) for s in S) for k in ('local_llm_results','semantic_priority_spans','semantic_index_refs')),sum('local_llm' in w for w in W),sum('semantic_index' in w for w in W))"
```

Les neuf autres lignes gardent leur verdict du 04/11 ; la re-lecture du 13/11 ne les a
pas re-mesurées.

## Ce que la table dit — la partition que la table porte (correction R1140, re-lecture du 13/11, census du 29/12)

- **5 lignes sur 12 atteignent le lecteur** : le dialogique, les sophismes, les
  contre-arguments, la qualité argumentative et Dung. Le JTMS en est sorti le 29/12 :
  sa prose a quitté le workflow `spectacular` avec #1115, et la dernière forme qui
  restait dans les actes — la plus petite rétraction, un écho des passages que le
  détecteur de sophismes avait déjà signalés — a été prise dehors par #4225 le 27/12 ;
  le lecteur n'en apprend rien aujourd'hui dans les actes, et le projet passe à
  l'annexe avec sa mesure — la question « quel passage n'a plus de raison si celui-ci
  est retiré ? » a été mesurée dans #4272 : les liens varient selon le tirage (cf. sa
  cellule et le tableau des lentilles). Ces cinq verdicts sont ceux du
  04/11 ; le census du 29/12 (c28a, c28b, c29a, c29b — table complète dans #3550) est
  la mesure qui les confirme.
- **La carte est une surface que le census ne lit pas.** Imprimée par code avant les
  actes, elle porte les sophismes, les objections et les notes de qualité sur les neuf
  documents argumentatifs ; elle ne dit rien du débat, du vote ni du JTMS. Un projet
  absent des actes peut donc y être présent : le census des actes ne conclut pas sur
  la carte.
- **1 ligne n'atteint le lecteur que comme statut de phase, et pas sur le panel** : le
  local LLM. Sa phase n'est que dans les workflows `standard` et `full` ; le panel
  exécute `spectacular`, et `local_llm_results` y est vide sur 10 documents sur 10. Le
  04/11 la comptait parmi les lignes qui atteignent le lecteur.
- **1 ligne oriente la sélection, dont l'effet au rendu n'est pas encore mesuré** :
  l'index sémantique. Ses passages prioritaires sont non vides sur 10 documents sur 10
  et le sélecteur de budget les lit ; ce qu'ils changent au rendu attend une ablation
  (#3548, suite de #3387). Le 04/11 la comptait inerte. **Re-mesure du 04/12
  (addendum ci-dessous)** : sur deux cycles plus récents, la phase répond
  `skipped: no_embedding_route` — la route de chat nommée ne sert aucun point
  `/v1/embeddings` — et les champs sont **présents mais vides** sur 10 documents sur 10.
  La cellule du census lit donc le siège (la route d'embedding disponible), pas la
  contribution : le verdict du cycle 6 reste vrai pour le cycle 6.
- **2 lignes sont des canaux** (3.1.5 mobile, speech-to-text) : la barre du rendu ne
  s'y applique pas — un canal qui transporte du texte ne porte pas de contribution
  analytique au lecteur, et le décompter parmi ceux qui « atteignent le lecteur »
  surévalue le résultat (la première version écrivait « 9 sur 12 » pour cela).
- **1 ligne inerte au rendu** avec une contribution singulière : 2.1.6. Le vote atteint
  le lecteur. La négociation tourne depuis #3418, mais le jeu de coalitions ne change
  l'issue sur aucun des 9 documents ; la manipulabilité atteint le prompt sur 5
  documents, et aucun des 9 rendus ne contient le mot « manipulab » ; le Q-learning n'a
  pas d'appelant et a été retiré du tronc le 29/12 (#3386). Le re-scope câble les électeurs propres au document (les joueurs de
  la lecture stratège) et mesure : 0 document sur 9 (cycle 6), 0 sur 8 (cycle 7) et 0
  sur 143 documents mesurables sur 17 cycles (re-compte du 25/11, State sur #3386) où
  leur coalition change l'issue — la mesure est enregistrée sur l'état, jamais rendue.
  Sur ces 143 documents le prédicat n'est jamais vrai ; le plus petit témoin planté
  trouvé exige 9 électeurs sur 7 framings, au-delà des 2 à 6 framings et des 2 à 8
  joueurs classant tout qu'observent les cycles, et il est épinglé par
  `tests/unit/argumentation_analysis/orchestration/test_player_play_positive_control_3386.py`
  (#3692) ; le Q-learning, non applicable à l'analyse mono-document, est retiré du tronc
  (#3386, 29/12). Depuis
  #3692 le déclencheur de réouverture ne tient pas sur ce seul prédicat : il se rouvre
  aussi sur un document dont le vainqueur déclaré ne tient aucune voix de première place
  — un signal atteignable dans l'enveloppe observée (2 à 6 cadrages, 2 à 8 joueurs), que
  le producteur compte par document (`declared_winner_firsts`) et qui lit 0 sur les 143
  documents mesurables au 27/11.
- **1 ligne non portée** sans contribution analytique : CaseAI.
- Le moteur de stratégie réclamé par l'utilisateur n'est pas dans la table parce qu'il n'a
  jamais été livré par un projet : 2.1.6 offrait la matière (coalitions, manipulabilité).
  Le tronc porte le vote, joue la négociation et calcule la manipulabilité ; ni le jeu de
  coalitions ni la manipulabilité du profil des vertus n'atteignent le rendu ; celle du
  stratège entre dans le prompt de l'acte I (`act1_framing_plugin.py:534-548`). Les
  personas historien/stratège sont dans le tronc depuis PR #3385 (`agents/core/context/`) ;
  #3377 suit leurs consommateurs.

## DoD

- [x] Table complète pour chaque projet, chaque cellule citant fichier:ligne ou la commande
      qui la reproduit (les deux commandes ci-dessus, exécutées le 04/11).
- [x] Une issue par ligne `kept but inert` / `not ported` à contribution singulière :
      #3386 (2.1.6 coalitions/Q-learning/manipulabilité), #3387 (index sémantique non lu).
- [x] Le libellé « integrated » de `CLAUDE.md` mis à jour vers ce que la table mesure.
- [x] Re-lecture du 13/11 : les lignes 2.1.6, 2.3.6 et Arg_Semantic_Index relues contre
      `main` et le cycle 6 du panel (mesures 1 à 3), suivies par #3386 et #3530 (2.1.6)
      et #3387 (index sémantique, dont la v1 oriente la sélection) ; `CLAUDE.md` reprend
      la nouvelle partition.
- [x] Census du 29/12 (c28a, c28b, c29a, c29b) : la ligne JTMS quitte « atteint le
      lecteur », la partition passe à **5 lignes sur 12**, la date du compte est celle du
      29/12, et la carte est nommée comme une surface que le census ne lit pas.

## Addendum du 13/12 — census c26 (#3550, item 187)

Commande hors ligne : `python -I scripts/audit/reach_census.py --cycle-dir <cycle-dir c26>`.
Les 10 états enregistrés portent la tête `e1721d4e5` ; la commande termine en code 0.
Un avertissement d'import circulaire a été émis : cette mesure n'établit pas la santé de
l'ensemble des imports optionnels. Aucun appel de modèle ni de JVM n'est requis.

| projet | fields filled | Act III prompt | named in acts (proxy regex) |
| --- | --- | --- | --- |
| 1.4.1-JTMS | 9/10 | 3/10 | 6/10 |
| 1_2_7_argumentation_dialogique | 9/10 | 9/10 | 9/10 |
| 2.1.6_multiagent_governance_prototype | 9/10 | 9/10 | 7/10 |
| 2.3.2-detection-sophismes | 9/10 | 9/10 | 9/10 |
| 2.3.3-generation-contre-argument | 9/10 | 9/10 | 9/10 |
| 2.3.5_argument_quality | 9/10 | 9/10 | 9/10 |
| 2.3.6_local_llm | 0/10 | aucun projecteur Act III | 0/10 |
| 3.1.5_Interface_Mobile | canal | canal | canal |
| abs_arg_dung | 9/10 | 9/10 | 7/10 |
| Arg_Semantic_Index | 10/10 | aucun projecteur Act III | 0/10 |
| speech-to-text | canal | canal | canal |
| CaseAI | non porté | non porté | non porté |

`Act III prompt` est la colonne de référence décidée dans #3550 : le projecteur
vérifie sa preuve dans le prompt reconstruit, pas sa restitution fidèle dans l'acte
produit. `named in acts` est un proxy lexical et `fields filled` mesure la présence
côté producteur. L'absence de projecteur n'est pas un zéro mesuré ; la présence du
champ de l'index sémantique ne mesure pas son effet causal sur le rendu.
Les mesures historiques ci-dessous restent identifiées par leur cycle.

## Addendum du 04/12 — re-mesure sur deux cycles, avec l'instrument du census (#3549)

Le census d'atteinte (`scripts/audit/reach_census.py`, ajouté en `6f3195399`, #3549) lit
chaque projet étudiant par trois colonnes : `fields filled` (le champ d'état propre du
projet est non vide), `Act III prompt` (le projecteur du projet trouve sa preuve dans le
prompt que le pipeline rend) et `named in acts` (un regex du projet trouve son nom dans
les quatre actes). Il est **hors ligne** — ni LLM, ni JVM.

```bash
python scripts/audit/reach_census.py --cycle-dir argumentation_analysis/evaluation/results/panel_cycles/c22
python scripts/audit/reach_census.py --cycle-dir <cycle-dir de c22a_r1224>
```

Mesuré le 04/12 sur `main` `6f3195399`, les deux sorties en `exit 0`. Deux cycles du même
panel, deux passes de rendu : `c22` (tête `df82a458`, tourné le 24/11) et `c22a_r1224`
(tête `b3c3aaa4`, tourné le 29/11).

| project | `c22` : fields filled | `c22` : Act III prompt | `c22` : named in acts | `c22a_r1224` : fields filled | `c22a_r1224` : Act III prompt | `c22a_r1224` : named in acts |
| --- | --- | --- | --- | --- | --- | --- |
| 1.4.1-JTMS | 9 of 10 | 4 of 10 | 7 of 10 | 9 of 10 | 4 of 10 | 7 of 10 |
| 1_2_7_argumentation_dialogique | 9 of 10 | 8 of 10 | 8 of 10 | 9 of 10 | 8 of 10 | 8 of 10 |
| 2.1.6_multiagent_governance_prototype | 9 of 10 | 9 of 10 | 6 of 10 | 9 of 10 | 9 of 10 | 3 of 10 |
| 2.3.2-detection-sophismes | 9 of 10 | 9 of 10 | 9 of 10 | 9 of 10 | 9 of 10 | 9 of 10 |
| 2.3.3-generation-contre-argument | 9 of 10 | 9 of 10 | 9 of 10 | 9 of 10 | 9 of 10 | 9 of 10 |
| 2.3.5_argument_quality | 9 of 10 | 9 of 10 | 9 of 10 | 9 of 10 | 9 of 10 | 9 of 10 |
| 2.3.6_local_llm | 0 of 10 | no Act III projector | 0 of 10 | 0 of 10 | no Act III projector | 0 of 10 |
| 3.1.5_Interface_Mobile | n/a (channel) | n/a (channel) | n/a (channel) | n/a (channel) | n/a (channel) | n/a (channel) |
| abs_arg_dung | 9 of 10 | 6 of 10 | 6 of 10 | 9 of 10 | 6 of 10 | 8 of 10 |
| Arg_Semantic_Index | 0 of 10 | no Act III projector | 0 of 10 | 0 of 10 | no Act III projector | 0 of 10 |
| speech-to-text | n/a (channel) | n/a (channel) | n/a (channel) | n/a (channel) | n/a (channel) | n/a (channel) |
| CaseAI | not ported | not ported | not ported | not ported | not ported | not ported |

### Où le compte à la main du 13/11 diffère du census

Les deux instruments ne sont pas le même : le compte à la main du 13/11 comptait des
**occurrences** de vocabulaire sur le cycle 6, le census compte des **documents** sur un
cycle donné. Les écarts sont donc du vocabulaire et de l'unité, sauf un cas mesuré.

| projet | compte à la main du 13/11 (cycle 6) | census `c22` | census `c22a_r1224` | pourquoi |
| --- | --- | --- | --- | --- |
| 1.4.1 JTMS | 8 sur 10 (« jtms » ou « rétract ») | 7 sur 10 | 7 sur 10 | **vocabulaire** : le census compte `r[ée]tractation` (le nom), la famille « rétract » du compte à la main |
| 1.2.7 dialogique | 9 sur 10 (34 occurrences) | 8 sur 10 | 8 sur 10 | **vocabulaire et unité** : le census compte des documents, le compte à la main des occurrences ; « d[ée]bat » ne prend pas « débattre » |
| 2.1.6 governance | 9 sur 10 (« scrutin » ou « vote ») | 6 sur 10 | 3 sur 10 | **vocabulaire** : le census compte `gouvernance\|coalition\|manipulab`. La colonne « Act III prompt » dit 9 sur 10 sur les deux cycles : le verdict de gouvernance atteint le prompt partout où le champ est rempli |
| 2.3.2 sophismes | 9 sur 10 (87 occurrences) | 9 sur 10 | 9 sur 10 | d'accord |
| 2.3.3 contre-arguments | 9 sur 10 (89 occurrences) | 9 sur 10 | 9 sur 10 | d'accord |
| 2.3.5 quality | 9 sur 10 (61 occurrences) | 9 sur 10 | 9 sur 10 | d'accord |
| 2.3.6 local LLM | 0 sur 10 | 0 sur 10 | 0 sur 10 | d'accord (la phase n'est pas dans le workflow du panel) |
| abs_arg_dung | 8 sur 10 | 6 sur 10 | 8 sur 10 | **vocabulaire** : le census compte `\bdung\b\|extension argumentative` ; la colonne « Act III prompt » dit 6 sur 10 sur les deux cycles |
| Arg_Semantic_Index | « passages sur 10 sur 10, jamais nommé dans un acte » | 0 sur 10 | 0 sur 10 | **cause mesurée** : voir ci-dessous |

### Arg_Semantic_Index — le 0 du census est un fait de siège, pas une perte de la contribution

La phase `semantic_indexing` répond sur 9 documents sur 10 (le 10ᵉ n'a pas de
`formal_synthesis_report`) :

```text
status = "skipped: no_embedding_route"
reason = "no embedding route: the named Anthropic chat route serves no /v1/embeddings endpoint"
```

`semantic_priority_spans` est donc **présente mais vide** sur 10 documents sur 10, et
`semantic_index_refs` aussi (mesure directe sur les états des deux cycles). La phase est
honnête dans son absence (#1019) : elle nomme son motif. Au cycle 6, la mesure du 13/11
portait sur une route d'embedding disponible ; sur ces deux cycles-là, il n'y en a pas.

### Ce que ces colonnes ne disent pas

- `named in acts` est un **proxy regex** : il compte des documents, pas des occurrences, et
  l'acte paraphrase. Il dit qu'un vocabulaire apparaît, pas qu'un projet atteint le lecteur.
- `fields filled` lit le **champ d'état propre** du projet ; il ne dit pas qu'un acte lit ce champ.
- La colonne « Act III prompt » est la seule preuve par projecteur : une chaîne produite par
  le projet **dans le prompt que le pipeline rend**, sans LLM.
- Les deux cycles sont le même panel mais deux passes de rendu : la cellule « named in acts »
  de la gouvernance y diffère (6 contre 3). C'est un fait de rendu, pas de code.
- **La cellule ne dit pas quelle contribution atteint le lecteur** : le choix du cycle qui
  fait foi, et de la colonne qui entre dans la table du § « Ce que la table dit », est un
  arbitrage du coordinateur (#3533, item 96).

Les deux tableaux complets, la comparaison ligne à ligne et les limites de l'instrument ont
été publiés sur #3550 (commentaire du 04/12).

## Addendum du 29/12 — census c28a, c28b, c29a, c29b (#3550)

La partition ci-dessus date du **29/12** : le census d'atteinte
(`python -I scripts/audit/reach_census.py --cycle-dir <cycle-dir>`, hors ligne — ni LLM,
ni JVM) a été rejoué sur quatre cycles, dix documents par cycle, code de `main` du jour.
La table complète est publiée sur #3550 ; ce qui change la partition n'y est qu'une
ligne :

| projet | c28a | c28b | c29a | c29b |
| --- | --- | --- | --- | --- |
| 1.4.1-JTMS | 9 / aucun / 8 | 9 / aucun / 8 | 9 / aucun / 4 | 9 / aucun / **0** |

Chaque cellule : champ rempli / projecteur Act III / nommé dans les actes. « aucun
projecteur » n'est pas un zéro mesuré. Aucune ligne ne change de classe entre ces
quatre cycles, sauf le JTMS, qui sort de « atteint le lecteur » : sa prose avait déjà
quitté le workflow `spectacular` que le panel exécute (#1115), et son dernier écho dans
les actes — la plus petite rétraction, qui comptait les passages que le détecteur de
sophismes avait déjà signalés — a été pris dehors par #4225 le 27/12.

La carte, imprimée par code avant les actes, est une surface que ce census ne lit pas :
elle porte les sophismes, les objections et les notes de qualité sur les neuf documents
argumentatifs, et ne dit rien du débat, du vote ni du JTMS.

**Depuis le 02/01 (#4322)**, le vote de la délibération n'est plus donné aux rédacteurs des
actes II et III : il se lit dans l'annexe. La ligne 2.1.6 rend donc « aucun projecteur »,
comme le JTMS, et sa classe ne change pas.

Épic : #3374. Issue : #3379.
