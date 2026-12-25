# ai_shield/layers/ — les trois couches de validation du bouclier IA

## Rôle et frontière

Couches de défense en profondeur du bouclier IA : chaque classe hérite de
`ShieldLayer` (définie dans le fichier parent `../shield.py`) et expose une
méthode unique `validate(text, **kwargs) -> LayerResult`. Ce répertoire ne
contient **que** les couches — la composition en bouclier (`Shield`), les
presets et la politique `fail_open` vivent dans le parent
(`../shield.py`, `../presets.py`).

## Composants publics

| Composant | Fichier | Ce qu'il fait |
|---|---|---|
| `HeuristicLayer` | `heuristic.py` | scan regex/mots-clés à coût nul : injection (+0,4/match), biais (+0,3), manipulation (+0,5), motifs custom (+0,3), score plafonné à 1,0 |
| `LLMValidatorLayer` | `llm_validator.py` | classification de sécurité par LLM (jailbreak, injection, biais, manipulation, ingénierie sociale) ; entrée plafonnée à 2000 caractères, `max_completion_tokens=200` ; **lève** quand l'analyse est impossible (`LLMValidatorUnavailable`, `:18`) |
| `OutputFilterLayer` | `output_filter.py` | filtre de **sortie** LLM : fuites de prompt système (+0,5), identifiants (+0,6), PII (+0,3/match), chemins de fichiers (+0,2) |

`__init__.py` ré-exporte les trois classes.

## Points d'entrée valides

Aucun point d'entrée exécutable propre. La voie d'entrée unique est l'import
par le compositeur parent : `../presets.py:12-17` importe les trois couches et
`load_preset` (`presets.py`) les assemble :

| Preset | Couches | Lignes |
|---|---|---|
| `basic` | heuristic seule | `presets.py` `load_preset` |
| `advanced` | heuristic + LLM + output | `presets.py` `load_preset` |
| `output_only` | output seule | `presets.py` `load_preset` |
| `strict` | les trois, seuils abaissés, `fail_open=False` | `presets.py` `load_preset` |

Activation production : CLI `run_orchestration.py --shield-preset`
(défaut **`off`** — `run_orchestration.py` `run_modern_analysis` ; construction du
`shield_config` seulement si le preset diffère de `off`, `:214-217`), puis
exécution par `_invoke_ai_shield`
(`orchestration/invoke_callables.py` `_invoke_ai_shield`). Le bouclier est donc
**opt-in**, inactif par défaut.

## Amont / aval

- **Amont** : `../presets.py` (composition), `../shield.py` (base
  `ShieldLayer` + agrégation), `orchestration/invoke_callables.py` `_invoke_ai_shield`
  (invocation).
- **Aval** : résultats agrégés dans `state.ai_shield_results`
  (`core/shared_state.py` `UnifiedAnalysisState.__init__`, append `invoke_callables.py` `_invoke_ai_shield`).
  Depuis #2095 ce champ a un **lecteur de production** :
  `unified_pipeline._shield_verdict` (`unified_pipeline.py`) le relit sans
  jamais y ajouter, et le verdict sort du pipeline sous la clé
  `shield_verdict` (`:437`).

## Statut d'intégration

| Famille | Statut | Preuve |
|---|---|---|
| `HeuristicLayer` | **actif** (opt-in) | composé dans les 3 presets le mobilisant (`presets.py` `load_preset`), exécution production `_invoke_ai_shield` (`invoke_callables.py`) |
| `LLMValidatorLayer` | **actif** (opt-in) | composé dans `advanced` et `strict` (`presets.py` `load_preset`) ; sans `api_key` il **lève** au lieu de rendre un score (`llm_validator.py`) — c'est la politique `fail_open` du `Shield` qui décide ensuite (#2095) |
| `OutputFilterLayer` | **actif** (opt-in) | composé dans `advanced`, `output_only` et `strict` (`presets.py` `load_preset`) |

« Actif » signifie câblé et exécutable en production via `--shield-preset` ;
le défaut `off` fait qu'aucun run standard n'exécute ces couches.

## Artefacts et lecteurs

`LayerResult` (score, matches détaillés, raison, `error_type`) retourné à
`Shield` qui agrège ; trace et résultats poussés dans
`state.ai_shield_results` et l'entrée de trace du pipeline
(`invoke_callables.py` `_invoke_ai_shield`). Ces mêmes `LayerResult` sont ensuite
relus par `unified_pipeline._shield_verdict` (`unified_pipeline.py`) —
en lecture seule.

## Tests représentatifs

```bash
conda run -n projet-is-roo-new --no-capture-output pytest \
  tests/unit/argumentation_analysis/test_ai_shield.py -v
```

## Frères et parent

- Parent : [ai_shield/](../) — son README ([`../README.md`](../README.md)) a
  été écrit depuis (2026-09-11, #2093) ; cette ligne le disait encore « sans
  README ». Fichiers frères directs : `../shield.py` (base `ShieldLayer` +
  `Shield`), `../presets.py` (composition).

## Limites connues

> **État au 2026-09-14 — les quatre limites ci-dessous sont fermées par #2095.**
> Le relevé qui suit est conservé comme mesure datée (2026-09-11) ; ces entrées
> ne décrivent plus l'état courant.
>
> - **Repli `score=0.0`** : la couche **lève** désormais. Sans clé →
>   `LLMValidatorUnavailable` (`llm_validator.py`) ; panne du provider →
>   l'exception d'origine remonte avec son type (aucun `except` dans la couche).
>   C'est `Shield.validate_input` qui décide selon `fail_open`, et le nom de
>   l'erreur est porté par `LayerResult.error_type` (`shield.py`).
> - **Sans `api_key`** : plus de score silencieux — même exception nommée.
> - **Appel synchrone** : `_invoke_ai_shield` déporte l'appel hors de la boucle
>   d'événements (`invoke_callables.py` `_invoke_ai_shield`). L'ABC `ShieldLayer.validate`
>   reste synchrone — c'est le **seul** point frontière async de production qui
>   est déporté, pas les 41 autres sites du même fichier qui suivent déjà ce
>   motif.
> - **Verdict sans effet** : un verdict `blocked` rend la phase **terminale**
>   (`workflow_dsl.py` `WorkflowExecutor._execute_phase`, helper `:730`) ; les phases dépendantes sont
>   SKIPPED et le motif nomme le bouclier (`:543`), pas la classification
>   #1909 qui emprunte le même chemin. Reprise R995 : l'effet est **réel en
>   production** parce que l'injection barre le DAG — chaque racine du
>   workflow reçoit `depends_on=["shield"]` (`_inject_shield_phase`,
>   `unified_pipeline.py` `_inject_shield_phase`) ; avant, le bouclier était frère des racines
>   au niveau 0 et le verdict ne pouvait rien arrêter.

- Repli « propre » sur erreur générique : une exception du validateur LLM
  retourne `score=0.0` (`llm_validator.py:159-165` d'alors) alors que le preset
  `strict` pose `fail_open=False` (`presets.py` `load_preset`) — une panne du LLM fait
  passer un texte non analysé. Seul l'épuisement de budget lève nommément
  (#1929).
- Sans `api_key`, `LLMValidatorLayer` retournait systématiquement score 0,0
  — même conséquence silencieuse.
- Appel LLM **synchrone** dans `validate` (client `openai.OpenAI` bloquant)
  invoqué depuis le pipeline async — bloquait la boucle d'événements pendant
  la classification.
- Un texte bloqué par le bouclier n'interrompait pas le pipeline :
  `_invoke_ai_shield` enregistrait le verdict et poursuivait.

**Résidu hors #2095** : le double import des deux portes (`ImportError` non
capturé à la frontière REST) reste réel et n'est pas traité ici ; il est nommé
dans la PR #2095 pour un suivi coordinateur.
