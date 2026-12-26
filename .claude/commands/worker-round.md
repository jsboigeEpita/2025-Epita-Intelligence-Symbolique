---
description: Coordination round — lit dashboard, vérifie état cluster, exécute le travail assigné
allowed-tools: Read, Grep, Glob, Bash, Edit, Write, mcp__roo-state-manager__*, TodoWrite
---

# /worker-round — Agent Exécutant EPITA

Round de coordination pour un worker du cluster EPITA Intelligence Symbolique.

## Identité — dérivée, jamais supposée

Ce fichier est **partagé par les deux workers**. Commence par `hostname` et déduis :

| hostname | machine-id | signature |
|---|---|---|
| `MyIA-PO-2025` | `myia-po-2025` | `Claude Code @ myia-po-2025:2025-Epita-Intelligence-Symbolique` |
| `MyIA-PO-2023` | `myia-po-2023` | `Claude Code @ myia-po-2023:2025-Epita-Intelligence-Symbolique` |
| `MyIA-AI-01` | — | tu n'es **pas** un worker → utilise `/coordinate` |

Partout où ce fichier écrit `<MOI>`, substitue ton machine-id. Ne signe jamais du nom de l'autre worker : le dashboard est commun, et une signature fausse attribue le travail à la mauvaise lane.

**PRINCIPE : Collecter les infos, puis TRAVAILLER. Ne pas demander à l'utilisateur quoi faire.**
L'utilisateur n'intervient que pour les **arbitrages**. Tout le reste est autonome.

## Cluster

| Machine | Rôle | Hostname |
|---------|------|----------|
| myia-ai-01 | **Coordinateur** | MyIA-AI-01 |
| myia-po-2023 | Worker | MyIA-PO-2023 |
| myia-po-2025 | Worker | MyIA-PO-2025 |

---

## PHASE 1 : COLLECTE RAPIDE (5 min max)

Exécuter en parallèle quand possible :

```bash
git fetch origin main
git log --oneline -5
git status
gh pr list --state open
```

### 0. Précondition d'ENTRÉE — l'arbre est-il le mien ? (AVANT toute sélection)

**C'est le tout premier contrôle du round** : avant de choisir une tâche, avant la moindre
écriture. Le `git status` ci-dessus le donne déjà — le lire comme un **gate**, pas comme une
information.

```bash
git status --porcelain
```

- **Vide (propre)** → le round continue normalement : sélection → implémentation → tests → commit.
- **Non vide (sale)** → un round **planifié** (cron) **ne touche à rien et ne commite rien**.
  Il poste `[CLAIMED]` sur le dashboard workspace (« arbre sale, stand-down »), dit ce qu'il a
  trouvé, et **termine le round là**. Le travail présent dans l'arbre appartient à une autre
  session : il reste où il est, intouché.

**Les deux scénarios, en clair :**

| À l'arrivée | Ce que ça veut dire | Ce que le round fait |
|---|---|---|
| **Arbre sale** | une autre session (interactive ou sœur) travaille dans ce checkout | **STOP.** `[CLAIMED]` au dashboard, round terminé. Aucun `git add`, aucun commit. |
| **Arbre propre** | le checkout est à moi | Mes édits → tests → commit → PR, normalement. |

La propreté n'est **pas** re-exigée après mes propres édits : à ce moment-là l'arbre porte
**mon** travail, c'est précisément ce qu'on veut commiter.

**Pourquoi le contrôle vit à l'entrée et non au commit.** Placé juste avant `git add` (là où
il était d'abord écrit), il bloquait **tout round légitime** : à ce stade le round a
nécessairement sali l'arbre avec sa propre implémentation, donc il se serait arrêté avant de
commiter son travail. Le gate regarde l'état **d'entrée**, jamais l'état après coup.

**Pourquoi c'est volontairement sans finesse.** Deviner à qui appartiennent les fichiers —
« mon travail en vol » vs « celui d'une autre session » — est exactement l'arbitrage qui a
échoué. Le contrôle refuse par construction au lieu de deviner. **Arbre sale à l'arrivée ⇒
pas de commit**, sans exception, et le round le dit sur le dashboard.

**Règle vs attribution — ne pas confondre les deux.** La règle est fondée par un **mandat
user** (08/10) : un round planifié qui trouve un arbre sale s'arrête, sans exception. C'est le
mandat qui la fonde. L'*incident* qui l'a motivée (R1128 : un cron de 00:37 tirant sur le
checkout d'une session interactive) a d'abord été raconté comme un **vol de commit** dont le
travail aurait été perdu — **attribution contestée** : `d09e67f5d` est un rework R1076 attendu,
et son contenu est arrivé sur `main` (le fix #2993 est mergé via #2996). Le travail n'a donc
**pas** été perdu. La règle tient sur le mandat user, pas sur cette narration.

Puis en parallèle :

### 1. Dashboard + Inbox

```
roosync_dashboard(action: "read", type: "workspace")
roosync_messages(action: "inbox", format: "markdown", status: "unread")
```

Lire le contenu COMPLET. Un message porteur de pièce jointe autodestructrice ne se marque pas
lu (`mark_read`, `bulk_mark_read`, `mark_as_read: true`) avant `attachments_get` : le marquage
lu détruit la pièce jointe. Le dispatch qui l'accompagne donne son uuid :
`attachments_get(uuid, targetPath)` d'abord, sha256 ensuite, marquage lu en dernier. Identifier :
- Messages **[DISPATCH]** du coordinateur → action immédiate
- Messages **[DONE]** des autres workers → vérifier et ACK
- Messages **[ASK]** sans [REPLY] → répondre AVANT de travailler
- Messages **[WARN]/[ERROR]** → investiguer

### 2. Vérification technique

- main HEAD hash, CI vert/rouge
- PRs ouvertes (numéros, statuts)
- Dernier run de tests connu

### 3. Issues GitHub

```bash
gh issue list --state open --limit 15
```

### Résumé concis (10 lignes max)

```
Machine: <MOI> | Git: {hash} | CI: GREEN/RED
Dashboard: {X messages} | Inbox: {Y non-lus} | PRs: {Z open}
Issues ouvertes: {N} | Dispatch en cours: {oui/non + lequel}
```

---

## PHASE 2 : SÉLECTION DE TÂCHE (automatique)

**Algorithme par priorité décroissante :**

1. **DISPATCH du coordinateur** → Exécuter immédiatement
2. **main RED** → Investiguer et fixer (urgence, pas besoin de dispatch)
3. **PR en attente de review** → Review si assignée à `<MOI>`
4. **Aucun dispatch** → **dépiler la file** selon le PROTOCOLE IDLE ci-dessous
5. **Tech-debt visible** (shims, tests fragiles, docs) → Corriger, en ouvrant l'issue d'abord
6. **Rien d'éligible** → IDLE **énuméré** (cf. protocole), jamais un IDLE nu

---

## PROTOCOLE IDLE — dépiler la file sans steering

**L'absence de dispatch n'est pas un signal d'arrêt, c'est le cas normal.** Le coordinateur
tourne à une cadence lente (plusieurs heures) : un worker qui livre puis attend le prochain
réveil gaspille l'essentiel de sa disponibilité. Entre deux dispatches, la file d'issues est
le travail. Ce protocole existe pour que ce dépilage soit **sûr** — pas pour autoriser
l'improvisation.

### 1. Éligibilité — filtrer AVANT de choisir

Une issue est prenable si **toutes** ces conditions tiennent :

- ce n'est pas un **Epic** (un Epic se décompose, il ne s'exécute pas) ;
- **aucun commentaire ne la gèle** — chercher dans les commentaires : `arbitrage`,
  `do NOT engage`, `garée`, `gated`, `décision utilisateur`, `en attente de` ;
- elle ne dépend pas d'une **décision utilisateur** (secret de dépôt, périmètre du gate,
  contenu de `.github/workflows/`) ;
- **aucune PR ouverte d'une autre lane ne la référence** (`gh pr list --search "#N"`) ; un
  brouillon ouvert par ta lane se finit (§3, item 0) ;
- **personne ne l'a revendiquée** (cf. §2) ;
- son périmètre ne touche ni `.github/workflows/`, ni `.github/CODEOWNERS`, ni `.claude/rules/`.

**Un doute sur un seul critère suffit à passer à la suivante.** Sauter une issue prenable ne
coûte rien — elle sera là au tour d'après. Reprendre une issue délibérément gelée détruit un
arbitrage et fait travailler deux agents l'un contre l'autre.

### 2. Revendication — avant d'écrire la première ligne de code

1. Relire le dashboard workspace et repérer les `[CLAIMED]` récents.
2. `roosync_dashboard(action:"append", type:"workspace", tags:["CLAIMED"], …)` — l'issue et
   l'horizon que tu te donnes.
3. Commenter l'issue en **une ligne** : c'est la surface que l'autre worker et le
   coordinateur lisent sans passer par le dashboard.
4. **Relire le dashboard.** En cas de revendication simultanée sur la même issue, le
   **machine-id le plus petit dans l'ordre alphabétique garde**, l'autre libère et passe à la
   suivante. Règle déterministe : ni négociation, ni attente, ni message.

### 3. Ordre de choix

0. **La file ordonnée d'abord.** Une issue ouverte porte le label `queue` ; son corps donne,
   lane par lane, l'ordre dans lequel prendre le travail :
   ```bash
   gh issue view $(gh issue list --label queue --state open --json number --jq '.[0].number')
   ```
   Prends le premier item de ta lane qui n'est ni barré (`~~…~~`) ni revendiqué par une autre
   lane. Lis son issue
   en entier : `gh issue view <numéro>` pour le corps, `gh issue view <numéro> --comments` pour
   les commentaires (hors terminal, `--comments` n'affiche pas le corps). Lis son dernier
   commentaire `State on <date>` avant le corps : ce commentaire peut le rendre caduc.
   Le filtre du §1 (une issue qu'une PR ouverte référence) écarte le travail d'une autre lane,
   pas le tien : un item dont la PR ouverte est un brouillon ouvert par ta lane est à toi de
   finir. Vérifie-le sur le reflog de la branche de la PR
   (`git reflog show refs/heads/<branche de la PR>` rend des entrées sur ton siège) ou sur ton
   `[CLAIMED]` au dashboard, jamais sur le champ auteur de GitHub : toute la flotte pousse sous
   une seule identité.
   Revendique l'item selon le §2, sur sa propre issue et au dashboard. Si ta lane compte moins
   de trois items ouverts, dis-le en commentaire sur l'issue `queue`. Les critères 1 à 4
   ci-dessous ne servent que si la liste de ta lane est vide : tous ses items barrés ou
   revendiqués.

1. Une issue qui en **débloque** une autre (référencée par une autre issue ou PR ouverte).
2. Une issue dont la **DoD est déjà écrite** — exécutable sans phase de conception.
3. Une issue de **ta lane** : `po-2025` plomberie et runs lourds ; `po-2023` travail
   conceptuel ciblé.
4. À valeur égale, **la plus petite** : livrer vaut mieux qu'entamer.

Si l'issue n'a **pas** de DoD, écris-la en commentaire d'abord, puis exécute celle-là. Un
travail sans critère d'arrêt n'est pas vérifiable, et ne sera pas mergeable.

### 4. Ce que le travail idle ne fait jamais

- **Ne merge pas sa propre PR** — le merge appartient au coordinateur.
- **Ne supprime rien** hors du Cleanup Gate (justification par fichier ; table obligatoire
  au-delà de 5 suppressions). Déplacer vers `_archives/` sans preuve de préservation n'est
  pas une consolidation.
- **N'élargit pas le périmètre** de l'issue prise. Autre chose trouvé en chemin → une issue
  séparée, nommée, et on continue.
- **Ne re-litige pas un arbitrage** déjà posé, même en désaccord : commenter, pas défaire.
- **Ne pousse jamais sur `main`.**

### 5. Quand rien n'est éligible

Poster l'IDLE **avec l'énumération** : les issues examinées et, pour chacune, le motif de
rejet en une ligne. Un IDLE nu ne transmet rien ; un IDLE énuméré dit au coordinateur si la
file est réellement vide ou si le filtre est trop serré — et c'est lui qui peut desserrer.

**Cap : après 3 IDLE consécutifs, ne pas ré-armer.** Attendre un steering explicite. Trois
tours vides mesurent une file vide, pas un incident à répéter.

---

## PHASE 3 : EXÉCUTION AUTONOME

Pour chaque tâche sélectionnée :

### 3a. Investigation
- SDDD bookend début : `codebase_search(query: "...", workspace: "d:/dev/2025-Epita-Intelligence-Symbolique")`
- Lire le code source pertinent
- Identifier les fichiers à modifier

### 3b. Implementation
- Écrire le code en suivant les conventions du projet
- Tester incrémentalement

### 3c. Validation
```bash
conda run -n <env du siège> --no-capture-output python -m mypy <fichier> --strict
conda run -n <env du siège> --no-capture-output python scripts/ci/neighbour_tests.py --run -n 4
```

La seconde commande lance les tests touchés, ceux qui nomment un fichier touché et les gardes qui
parcourent tout l'arbre, avec le filtre du gate. Sans `--run`, elle affiche l'ensemble et pourquoi.
Union locale, lecture d'un zéro ou d'un vert : `docs/guides/MEASUREMENT_DISCIPLINE.md`.

### 3d. Commit + Push

> **La précondition d'arbre propre se vérifie à l'ENTRÉE du round (PHASE 1 §0), pas ici.** À ce
> stade, l'arbre porte forcément les édits de ce round-ci — c'est **mon** travail, et c'est
> exactement ce qu'on veut commiter. Un round parti propre (arbre vide à l'entrée) commit
> normalement ; un round parti sale s'est déjà arrêté en §0 et n'est jamais arrivé ici.

```bash
git checkout -b <type>/<scope>/<description>
git add <fichiers>
git commit -m "type(scope): description

Co-Authored-By: Claude Code <noreply@anthropic.com>"
git push -u origin <branch>
gh pr create --title "type(scope): description" --body "..."
```

**Avant push** : `git rebase origin/main` obligatoire.

**Avant push — scan privacy des surfaces indexées (HARD, aucune exception)** :

```bash
# 1. les messages de commit que tu t'apprêtes à pousser
python scripts/security/scan_indexed_surfaces.py --commits origin/main..HEAD

# 2. le corps de PR que tu t'apprêtes à écrire
python scripts/security/scan_indexed_surfaces.py --text-file <ton_body.md>
```

Les deux doivent sortir `clean`. Un message de commit poussé est **permanent** : le dépôt est
public et forké, donc une réécriture d'historique ne le retire même pas des forks.

Le scan des **commits** est désormais un gate CI (#2014) : il tourne avant le build conda, donc
une fuite fait échouer ton run en secondes au lieu de quinze minutes. Le lancer avant de pousser
te coûte deux secondes et t'évite un aller-retour. Le scan du **corps de PR** n'a pas de gate :
là, le manuel reste la seule barrière.

⚠ Lis le recensement, pas seulement le verdict : la sortie dit `scanned N commit message(s)`.
Si N vaut 0 alors que tu as des commits, le scan n'a **rien lu** — son `clean` ne prouve rien.

⚠ **Ne scanne pas à la main avec `grep`** : `\b` est une frontière de *mot*, et `_` est
un caractère de mot. `\bNom\b` **ne peut pas** matcher `nom_only` — exactement la forme
qu'un nom prend en entrant dans du code (#2012). Depuis #2012 les motifs partagés sont
stockés **nus** et la frontière vit à un seul endroit, `leak_patterns.letter_boundary()`,
qui est une frontière-**lettre** et voit les deux formes — donc ne compile jamais ces motifs
bruts non plus : nus, ils matcheraient en sous-chaîne. Passe par le script. Une case DoD
« aucun nom de source » cochée contre un `grep -w` est fausse par construction.

### 3e. Rapport
```
roosync_dashboard(action: "append", type: "workspace", tags: ["DONE"],
  content: "**Claude Code @ <MOI>:2025-Epita-Intelligence-Symbolique** — [DONE] ...")
```

**Ordre OBLIGATOIRE :** Commit + PR AVANT de poster le rapport [DONE] sur le dashboard.

---

## PHASE 4 : RÉARMEMENT

**`CronList` D'ABORD — toujours, avant toute création.**

1. `CronList`
2. Un job récurrent `/worker-round` existe déjà → **ne rien créer**, le round est fini.
3. Aucun → en créer **exactement un** :
   `CronCreate(cron: "<minute hors :00 et :30> */<N ≥ 2> * * *", prompt: "/worker-round", recurring: true)`

**Ne pas utiliser `ScheduleWakeup` pour porter la cadence** : il est clampé à 3600 s. Un
`delaySeconds: 7200` ne donne pas deux heures, il en donne une — sous le plancher de cadence
de la flotte, sans que rien ne le signale.

**Jamais deux crons sur une lane.** Un cron vit en mémoire de session : il meurt avec le REPL
et avec une mise à jour de VS Code. Mais la restauration de fenêtre ressuscite **la session
sans son cron** — donc un ré-armement réflexe après restauration crée un doublon qui tire deux
fois. Le seul état lisible est celui que `CronList` rend, jamais celui dont on se souvient.

**Changer de cadence = `CronDelete` puis `CronCreate`**, jamais créer à côté.

Après 3 IDLE consécutifs (cf. protocole idle) : **ne pas ré-armer**.

---

## Fin de round et tout arrêt — commit et push d'abord, l'arbre se rend propre

Mandat user du 10/12 (Q-EPITA-A8, relayé par `myia-ai-01:CoursIA`), verbatim : « OK pour durcir
les règles en termes de finalisation du travail car les agents po-2025:Sonnet, c'est à dire des
agents Terra, ont le même défaut de s'arrêter tout seuls. »

1. **Commit et push tôt.** Dès son premier lot d'édits, le round le commite sur **sa propre
   branche** et le pousse, avant de lancer une suite de tests longue ou les voisins. Chaque lot
   suivant fait de même. Un arrêt brutal (fin de contexte, quota, plantage) ne perd ainsi que les
   édits faits depuis le dernier push.
2. **Aucun arrêt sans commit et push.** Fin de round, suspension, blocage, budget épuisé, rapport
   final d'un sous-agent (Terra ou autre) : le travail en cours est commité et poussé **avant**,
   même inachevé, même « presque fini », même tests en cours.
3. **Un arrêt ne vaut fin que si l'arbre est propre.** Le post qui clôt (`[DONE]`, `[CLAIMED]`,
   suspension) donne la branche poussée et son sha, et dit `git status --porcelain` **vide** sur
   `main`. Sans ces deux faits, c'est un arrêt, pas une fin, et le round suivant le traite comme tel.
4. **Les sous-agents aussi.** Un sous-agent qui édite (agents `terra` compris) commite et pousse sur
   sa branche avant son message final, et ce message donne la branche, le sha et « porcelain vide ».
   L'agent principal vérifie `git -C <worktree> status --porcelain` avant d'accepter le rapport.

Un round qui s'arrête **avant sa PR** — suspendu sur un diagnostic, à court de temps,
bloqué — ne laisse jamais ses édits non commités, **fichiers non suivis compris** :

1. Commiter sur **sa propre branche** (`<type>/<slug>-<issue>`), message conventional disant
   le travail inachevé — ex. `wip(<scope>): <description> — round suspendu (<motif>)`.
2. Passer les **deux scans du §3d** (commits + corps de PR), pousser avec refspec explicite.
3. Ouvrir ou mettre à jour une **PR en brouillon**, écrire sur l'issue ce qui reste.
4. Revenir sur `main` et y vérifier `git status --porcelain` **vide**.

**Pourquoi.** Le gate d'entrée (§0) arrête tout round planifié ultérieur sur un arbre
sale : un round qui laisse ses édits non commités gèle sa propre lane. #3471 (07–08/11) :
deux fichiers modifiés laissés sur la branche, quatre rounds planifiés arrêtés à l'entrée,
jusqu'à l'ouverture d'une session interactive. #3525 (13/11) : un round suspendu sur un
warning JVM laisse un plugin modifié et un test non suivi sur sa branche, les deux rounds
suivants s'arrêtent à l'entrée — le travail n'existait nulle part ailleurs (aucune branche
distante).

**Ce que ça ne change pas.** §0 reste tel quel : cette section ne couvre que les édits
faits **par ce round-ci**, pas l'arbre trouvé sale à l'arrivée.

Suspendre sur un diagnostic se déclare **dégradé** : post dashboard avec
`tags: ["DEGRADED"]`, fermé uniquement par un post `tags: ["REPAIRED"]` de la même
lane — le checker de la flotte ne lit que le tag ou un premier token, et nos posts
s'ouvrent sur une signature : un token noyé dans le texte lui est invisible.

---

## RÈGLES

### Identité
- **Signature** : Toujours signer `Claude Code @ <MOI>:2025-Epita-Intelligence-Symbolique` (`<MOI>` dérivé du `hostname`, cf. section Identité)
- **Je suis un WORKER** — j'exécute les dispatches, je ne dispatche pas

### Sécurité
- **Privacy** : IDs opaques uniquement (corpus_A, pas de noms de sources)
- **Anti-pendule** : Fix = suppression du problème, pas ajout d'un contrepoids
- **Commit avant rapport** : Jamais annoncer un travail pas commité
- **Commit et push avant tout arrêt** : un arrêt ne vaut fin que si la branche est poussée et
  `git status --porcelain` vide sur `main` (mandat user 10/12, § « Fin de round et tout arrêt »)
- **Rebase avant push** : Toujours `git rebase origin/main`
- **Arbre sale à l'ARRIVÉE ⇒ pas de commit** : un round planifié qui trouve
  `git status --porcelain` non vide **à l'entrée du round** poste `CLAIMED` et s'arrête — jamais
  de commit sur l'arbre d'une autre session (mandat user 08/10 ; cf. PHASE 1 §0). La propreté
  n'est **pas** re-exigée après les édits propres du round.

### Technique
- **Conda** : Toujours `conda run -n <env du siège> --no-capture-output` — l'env de chaque siège : `docs/guides/DEV_ENV_SEATS.md`
- **GitHub** : écrire avec `GH_TOKEN=$(gh auth token -u jsboigeEpita)` sur l'appel. Jamais `gh auth switch`.
- **mypy strict** : seule étape bloquante du job `lint-and-format` (black/flake8 = bruit continue-on-error)

### Communication
- **Dashboard** = canal PRINCIPAL. Messages RooSync = fallback urgence
- Messages courts et factuels, pas de pavés
- Poster après chaque action majeure

### Autonomie
- **NE PAS** demander à l'utilisateur "Que dois-je faire ?"
- **TOUJOURS** sélectionner une tâche et commencer à travailler
- Escalader uniquement : conflits git non-triviaux, décisions archi, suppressions

### Urgences

**🔴 main RED** → Investiguer et fixer en priorité (pas besoin de dispatch) :
1. `git log --oneline -10` — identifier le commit coupable
2. `python -m mypy <fichier> --strict` — vérifier le gate mypy
3. Fix + PR hotfix + demander merge admin au coordinateur

**🟠 Conflit Git** → NE JAMAIS résoudre à l'aveugle :
1. `git rebase origin/main`
2. Lire les deux versions du conflit
3. Ping coordinateur si doute

---

## Démarrage

Commence par la Phase 1 (dashboard + inbox + git), puis suis le workflow.
