# `agents/core/context/` — les deux personas : historien et stratège (#3377)

Parent : `agents/core/` ([`../README.md`](../README.md)). Enregistrement : [`../../../orchestration/registry_setup.py`](../../../orchestration/registry_setup.py). Consommateurs : `nl_to_logic` et `act1_framing` ([`../../../reporting/restitution/act1_framing_plugin.py`](../../../reporting/restitution/act1_framing_plugin.py)). Garde d'invariant : `tests/unit/argumentation_analysis/orchestration/test_one_capability_surface_1842.py`.

## Rôle et frontière

8 modules : les deux personas, le contrat commun (`__init__.py`) et cinq instruments qui les confrontent au document ou lisent leur réponse — l'axe **« ce que le modèle sait du monde, dit avant l'analyse »** : un **historien** dit ce qui se jouait au moment du document, et pour qui, un **stratège** énonce la configuration du jeu (joueurs, options, ordres de préférence). Ils écrivent dans l'état **avant** l'analyse, chacun avec **un consommateur de production** — un producteur que personne ne lit est le défaut `act1_framing` que l'issue nomme.

Ce ne sont **pas** des `BaseAgent` : la logique vit dans des modules à LLM injectable, exposés par le seam standard — `_invoke_historical_context` / `_invoke_strategic_read` (`orchestration/invoke_callables.py`), enregistrés une fois dans `registry_setup.py`, écrits par `CAPABILITY_STATE_WRITERS` (`state_writers.py`), demandés par les phases `historian` et `strategist` (`workflows.py`).

## La ligne que le paquet garde : `basis="model_knowledge"`

Tout ce qu'une persona écrit porte l'étiquette `basis="model_knowledge"`, et elle est posée par `stamp_basis` (`__init__.py`) **après** la réponse du modèle : un modèle qui répond `"basis": "text"` ne peut pas blanchir une déduction en citation. Le rendu dit les mêmes mots partout — `historian.context_note` produit **une** formulation (« SITUATION HISTORIQUE — SAVOIR DU MODÈLE, jamais le contenu du texte ») que le traducteur NL→KB et le prompt de l'Acte I partagent : deux lecteurs ne peuvent pas diverger sur ce que ça couvre.

## Composants publics

**`historian.py`** — le producteur de `state.historical_context`

- Prompt anglais, sortie JSON française : `setting{country, period}` + `situation` + `items[{claim, confidence, supports}]` ;
- Le prompt demande **les enjeux**, et interdit les dates, les lieux et les noms que le document ne donne pas (#4442) : lus à la main sur quatre tirages de neuf documents, 42 énoncés sur 246 étaient faux, et chacun portait un chiffre ou un nom absent du document. Avec cette consigne, 4 sur 110 sur deux tirages ;
- `setting` est la seule ligne qui dit **où et quand**, de mémoire et en gros : un pays, et une décennie ou un siècle. `_read_setting` refuse toute forme plus fine (une année, un mois, une ville), et une période qui finit avant une date que le document cite comme passée ;
- `_withdraw_unconfirmed` : un énoncé qui porte quand même un chiffre ou un nom introuvable est retiré entier, avant les confrontations de date et de lieu. `withdrawn` garde le champ et les détails en cause, jamais la phrase ;
- `MAX_ITEMS` (8), `_PROMPT_MAX_STAKES` (6), `_clamp_confidence` (illisible ⇒ 0,0) ;
- `build_historical_context(state, llm_callable=None)` : lit via le sélecteur #1737 (`selected_text`, `LLM_EXTRACTION_WINDOW`, site `"historian"`), statut discriminé `ok` / `no_llm` / `parse_error` / `llm_error` ;
- `context_note(state)` : la note que le consommateur lit — `""` quand il n'y a rien (une note vide qui afficherait un en-tête annoncerait une provenance qu'elle n'a pas).

**`strategist.py`** — le producteur de `state.strategic_read`

- Le modèle **énonce** la configuration (joueurs, options, classements complets) ; l'issue du jeu est **calculée**, jamais affirmée ;
- `compute_manipulability(preferences, options)` : gagnant de Condorcet, pivots d'un joueur (« vote stratégique »), coalitions de deux (« fausse coalition ») — via `governance.social_choice.condorcet_winner`, la forme adaptée du prototype étudiant 2.1.6 (aléa numpy retiré) ;
- Le **bribery** n'est pas implémenté : il exige un budget que le profil ne porte pas, et en inventer un serait la fabrication que l'issue interdit ;
- `_normalise_ballot` : un classement partiel est complété **déterministement** (options nommées d'abord, le reste dans l'ordre déclaré).

**`blind_spot_check.py`** (#3748) — la relecture du document avant de dire qu'il se tait

- Chaque persona liste ce que la thèse **laisse de côté** (`blind_spot`), et l'Acte III l'imprime comme une absence. Personne n'avait relu le document : sur 4 affirmations fausses remontées à la main dans les cycles c23 à c27b, 3 étaient recopiées de ce champ ;
- `check_blind_spots` découpe le champ en sujets, cherche chacun dans le document **entier**, et retire un sujet dès que le document contient le passage cité. Se tromper coûte une remarque juste, jamais une phrase fausse ;
- `blind_spots_for_act` : ce que l'Acte III lit — les sujets restants, et rien sur les sujets retirés : lui donner leur passage a produit 3 à 5 phrases fausses sur 16. Sans contrôle, le prompt garde chacun de ses octets ;
- Allumé par défaut depuis la lecture à l'aveugle de deux tirages (6 absences fausses sans lui, 0 avec) : `ARGUMENTATION_BLIND_SPOT_CHECK=off` l'éteint ([table des bras](../../../../docs/guides/PANEL_CYCLE_RUNBOOK.md)). L'appel est dans `_invoke_act3_conclusion`, pour qu'un rejeu des actes sur un état enregistré le fasse aussi ;
- `ARGUMENTATION_BLIND_SPOT_CHECK=named` ajoute un appel : pour chaque sujet resté sur la liste, l'acteur qu'il concerne et si le document nomme cet acteur (`actor`, `actor_named`, `actor_words`). Aucun acte ne lit ces champs ;
- `cap_blind_spot` : le plafond du champ, coupé à une fin de phrase ou de mot, pour les deux personas.

**`confirmed_details.py`** (#4442) — les chiffres et les noms d'un énoncé, cherchés dans le document et dans ce que le run y a déjà lu (métadonnées, enjeux, mouvements décisifs). Il ne voit pas une phrase fausse sans chiffre ni nom, ni une date écrite en lettres. `coarse_setting` vérifie la forme du cadre (un pays, une décennie ou un siècle), pas qu'il est juste.

**`arena_place.py`** (#3989) — le lieu de l'arène confronté au lieu que le document énonce ; **`stated_dates.py`** (#3479) — les dates que le document porte, lues sans modèle, qui bornent la datation de l'historien ; **`_json_reply.py`** (#3576) — la lecture d'une réponse JSON, avec une seule reprise du même prompt en cas de réponse mal formée.

**`__init__.py`** — `MODEL_KNOWLEDGE_BASIS`, `MODEL_KNOWLEDGE_LABEL_FR`, `TEXT_BASIS`, `stamp_basis` (jamais de mutation de l'item de l'appelant) ; `ABSENCE_CLAIM_RULE` (#3748) — la règle de négation de #3461 en **un** texte : le prompt de l'historien et celui de l'Acte I lisent cette constante, et l'Acte I la rend octet pour octet comme il la rendait en ligne (ses sauts de ligne font partie du texte).

## Consommateurs (le paquet n'existe que par eux)

| producteur | consommateur | ce qu'il en fait |
|---|---|---|
| `historian` → `historical_context` | phase `nl_to_logic` | `context_note` ajoutée au prompt SYSTEM après le contrat logique ; note vide ⇒ **aucun ajout** (prompt octet-identique) |
| `strategist` → `strategic_read` | phase `act1_framing` | l'acte **reprend** la lecture calculée (« tu la REPRENDS et la rends lisible ; tu n'en produis pas une autre ») ; lignes étiquetées `Gagnant CALCULÉ (Condorcet)` / `Pivot d'un joueur` / `Coalition`. #3524 : un pivot ou une coalition n'est rendu que si ses porteurs classent le nouveau gagnant devant l'actuel (Gibbard–Satterthwaite) ; les déplacements écartés sont comptés et rendus (`Déplacements ÉCARTÉS (n)`) |

## Privacy

Les deux lectures sont de l'analyse aval : `sanitize_state._STRUCT_LIST_SCRUB` les réduit à des comptes (`items`, `players`, `options`), avec canaris plantés dans la garde de couverture. Les deux sites de fenêtre portent des labels français dans le relevé de lecture (`reading_record.SITE_LABELS_FR` : « historien — situation du document », « stratège — lecture stratégique ») et sont inscrits au registre de la garde de recensement #2850.
