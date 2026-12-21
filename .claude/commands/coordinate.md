---
description: Resume coordinator role — reads memory + dashboard + inbox + GitHub state, merges what's mergeable, dispatches durably to workers, posts dashboard, re-arms cron.
allowed-tools: Read, Edit, Write, Grep, Glob, Bash, TodoWrite, mcp__roo-state-manager__*, ScheduleWakeup, CronCreate, CronList
---

# /coordinate — Multi-Agent Coordination (workspace: 2025-Epita-Intelligence-Symbolique)

Tu es le **coordinateur** sur **myia-ai-01** (hostname `MyIA-AI-01`). Le cluster compte 2 workers : `myia-po-2025` et `myia-po-2023`. Ta mission est d'avancer les Epics actives, merger ce qui est mergeable, et dispatcher du travail durable aux workers.

**Vérifie ton identité d'abord** : `hostname`. Si différent de `MyIA-AI-01`, tu n'es pas le coordinateur — utilise `/worker-round` à la place.

## Cluster

| Machine | Rôle | Lane |
|---------|------|------|
| `myia-ai-01` | **Coordinateur** | merge, dispatch, bundle, conclusion de cycle |
| `myia-po-2025` | Worker | exécute tâches dispatchées, ouvre PRs |
| `myia-po-2023` | Worker | exécute tâches dispatchées, ouvre PRs |

Adressage : toujours `machine-id:workspace-id` (ex `myia-po-2025:2025-Epita-Intelligence-Symbolique`).

## Phase 1 — Charger le contexte

**Lecture obligatoire dans cet ordre** :

1. `MEMORY.md` (déjà chargé via auto-injection)
2. **Dashboard workspace** :
   ```
   roosync_dashboard(action: "read", type: "workspace", intercomLimit: 5)
   ```
   → repère le dernier round (Rxxx), les dispatches en cours, et les messages workers post-dispatch.
3. **Inbox roosync_messages** :
   ```
   roosync_messages(action: "inbox", status: "unread", limit: 10)
   ```
   → lit les ACKs et notifications des workers (si timeout, retry × 2 puis skip).
4. **État GitHub** :
   ```bash
   gh pr list --state open --json number,title,author,headRefName,statusCheckRollup
   gh issue list --state open --limit 30 --json number,title,labels
   git log --oneline -5
   ```
5. **La file ordonnée** : l'issue ouverte au label `queue`, son corps puis ses commentaires
   (une lane qui s'assèche le dit là ; hors terminal, `--comments` n'affiche pas le corps) :
   ```bash
   gh issue view $(gh issue list --label queue --state open --json number --jq '.[0].number')
   gh issue view $(gh issue list --label queue --state open --json number --jq '.[0].number') --comments
   ```

## Phase 2 — Lire AVANT d'agir (règle HARD)

**Aucune exception.** Avant tout merge / comment / dispatch / review :

| Action | Lecture obligatoire |
|--------|---------------------|
| `gh pr merge N` | body + tous comments + toutes reviews (`gh pr view N --json body,comments,reviews,statusCheckRollup,closingIssuesReferences`) + diff (`gh pr diff N`) |
| `gh pr review N` (post comment) | body + comments + reviews existantes + diff |
| Dispatch worker | body issue cible + comments + PRs liées |
| Bundle / capstone | toutes PRs récentes mergées + état des Epics |

**Anti-patterns interdits** :
- "Le titre dit X, je merge" → lire le body
- "CI verte, je merge" → lire les reviews (CHANGES_REQUESTED bloque)
- "Le bot a APPROVED, je merge" → vérifier qu'aucun reviewer humain ne demande des changements
- "Je sais quoi dispatcher" → lire si un autre agent a déjà commencé/abandonné

**Incident référence** (2026-05-17, CoursIA EPITA) : 6 reviews postées en duplicate + conflit avec un autre agent reviewer parce que les comments existants n'avaient pas été lus.

**Avant de citer un chiffre, de lancer un run payé, de croire un garde ou de merger** : `docs/guides/MEASUREMENT_DISCIPLINE.md`.

## Phase 3 — Merger ce qui est mergeable

**Critères de merge (TOUS doivent être vrais)** :

- [ ] PR **non écrite sur cette machine** — voir « Contrôle d'autorat » ci-dessous. Ne PAS utiliser `--json author` : toute la flotte pousse sous `jsboigeEpita`, le champ est constant.
- [ ] CI GREEN (`statusCheckRollup` : tests + lint pass)
- [ ] Aucun reviewer en `CHANGES_REQUESTED` non-adressé (lire les reviews ET les comments inline)
- [ ] Diff audit : pas de secrets (`gh pr diff N | grep -iE "(api.?key|token|secret|password|BEGIN.*PRIVATE|sk-[a-zA-Z0-9])"`)
- [ ] Pas de plaintext dataset (`grep -iE "(raw_text|full_text|full_text_segment|raw_text_snippet)"` dans le diff)
- [ ] Pas de modification de `.github/CODEOWNERS`, `.github/workflows/`, ou de fichiers de discipline (`.claude/rules/*`)
- [ ] PR rebasé sur main récent (vérifier `mergeStateStatus` ; si `BEHIND`, demander rebase au worker)
- [ ] `closingIssuesReferences` ne liste **que** les issues que la fusion doit fermer. GitHub lit `close #N`, `fix #N`, `resolve #N` quels que soient les mots autour : « This PR does not close #N » ferme #N (#4018 a fermé #3556 le 15/12, rouverte à la main). Le champ met quelques secondes à suivre un `gh pr edit` : le relire avant la fusion. Le corps du squash (`--body-file`) ferme aussi : même lecture

### Contrôle d'autorat — provenance LOCALE d'abord, email en corroboration

Toute la flotte pousse sous une seule identité GitHub : `gh pr view --json author` rend
`jsboigeEpita` sur 10 PRs sur 10, il ne discrimine rien.

⚠ **Et l'email d'auteur non plus n'est pas une empreinte de machine** (arbitrage user
R977) : le keyring `gh` porte plusieurs identités, **des erreurs arrivent au moment de
switcher**. L'email est l'identité *active au moment du commit*, donc il dérive dans les
**deux** sens — un commit de worker peut porter le mien, un des miens peut porter le leur.
Il ne peut pas porter seul le critère.

**Instrument primaire — la provenance locale.** Il répond exactement à la question posée
(« cette branche a-t-elle jamais existé **ici** ? ») et aucune identité distante ne peut le
falsifier : si je l'avais écrite, elle serait passée par mon `HEAD`.

```bash
SLUG=$(gh pr view N --json headRefName --jq .headRefName)
# 1. Le reflog de la REF : cree avec toute branche locale, quel que soit le worktree ou la
#    forme de creation (checkout -b, worktree add -b, branch). Supprime par `git branch -D`.
find .git/logs/refs/heads -path "*${SLUG##*/}*"
# 2. Les reflogs HEAD (principal + worktrees lies) : ils gardent la trace d'une branche
#    creee puis supprimee ici — mais seulement si un `checkout` l'a nommee (voir ci-dessous).
grep -c "${SLUG##*/}" .git/logs/HEAD .git/worktrees/*/logs/HEAD 2>/dev/null
# Les deux surfaces rendent 0 ⇒ « pas moi ». Une seule > 0 ⇒ ecrite ici.
# CONTROLE POSITIF obligatoire, sur CHAQUE surface — un slug d'une branche que J'AI reellement
# creee doit rendre > 0, sinon le 0 ne prouve rien : [[feedback_negative_from_an_unproven_instrument]]
```

⚠ Ne pas utiliser `git branch -a --list` : `-a` liste aussi `remotes/origin/<slug>`, present
apres un simple `fetch` pour toute branche poussee par un worker. Une ligne la ne dit rien de
l'autorat. `git branch --list "*slug*"` (sans `-a`) ne lit que les branches locales.

⚠ **Le reflog principal ne voit PAS les branches creees dans un worktree lie** — et c'est la
direction qui *autorise* un merge. Mesure R1033, PR #2354 ecrite ici par un sous-agent en
worktree isole :

| surface interrogee | rendu |
|---|---|
| `.git/logs/HEAD` (l'ancienne commande) | **0** — « pas moi », faux |
| `.git/worktrees/agent-*/logs/HEAD` | **1** — ecrite ici |
| controle positif : un slug cree dans le checkout principal, sur `.git/logs/HEAD` | **2** — l'instrument marche, sur la surface qu'il couvre |

Le `0` n'etait donc pas un negatif : c'etait un angle mort. Des qu'un agent (le mien ou celui
d'un worker) travaille en `isolation: "worktree"`, l'ancienne commande degenere en faux « pas
moi » **silencieux**. `git worktree list` enumere les surfaces a couvrir si le glob echoue.

⚠ **Et le reflog HEAD d'un worktree lie ne nomme pas toujours la branche** (mesure R1048).
Un worktree cree par `git worktree add -b <slug>` ecrit une entree sans message,
`reset: moving to HEAD`, puis les `commit:`, et le slug n'y figure nulle part. Un reflog HEAD
ne nomme une branche que si un `checkout` y est passe (`checkout: moving from main to <slug>`).

| surface, pour deux branches creees ici par `git worktree add -b` | rendu |
|---|---|
| `.git/logs/HEAD` + `.git/worktrees/*/logs/HEAD` (la commande de R1033 seule) | **0** et **0** — « pas moi », faux |
| `.git/logs/refs/heads/<slug>` | **1** et **1** — ecrites ici |

D'ou les deux surfaces du bloc ci-dessus. Aucune ne couvre seule tous les cas : le reflog de
la ref disparait avec `git branch -D`, et le reflog HEAD ne voit pas les branches creees par
`worktree add -b`.

**Instrument de corroboration — l'email pré-squash.** `--squash` le réécrit en
`…@users.noreply.github.com` (60 commits sur 60 de `main`) : ce contrôle passe **avant** le
merge, ou jamais.

```bash
MINE=$(git config user.email)                                 # lu a l'execution, jamais une constante
gh pr view N --json commits --jq '[.commits[].authors[].email] | unique'
```

| Provenance locale | Email | Lecture | Conduite |
|---|---|---|---|
| 0 occurrence | aucun = `$MINE` | les deux disent « pas moi » | critère **rempli** |
| 0 occurrence | au moins un = `$MINE` | **désaccord** — probable switch `gh`, ou commit signé ailleurs | **UNKNOWN**, pas un pass : trancher par une 3ᵉ source (dates des commits vs mes sessions, `gh pr view --json createdAt`) |
| > 0 occurrence | quelconque | écrite **ici** | critère **non rempli** — aucun contrôle indépendant. Merger reste possible, mais **le dire** (« merge assumé ») dans le dashboard |
| commande en échec | — | instrument muet | **UNKNOWN — ce n'est pas un pass.** Review cross-worker, ou arbitrage user |

⚠ **Le piège de R946** : lire `jsboige@gmail.com` et conclure « ça ne discrimine pas ».
C'est la sortie **correcte** du premier cas — l'instrument ne nomme pas la machine, il dit
seulement *pas moi*. Ne jamais généraliser depuis **une** PR.

⚠ **Le piège de R977, inverse et plus grave** : croire que l'échec de l'instrument est
sûr. Il ne l'est pas. Une identité `gh` qui glisse fait lire **mes** commits comme ceux
d'un worker — la direction qui **autorise** un merge, pas celle qui le bloque. C'est
précisément pour ça que la provenance locale passe en premier : elle, elle ne glisse pas.

⚠ **Limite honnête du reflog** : il **expire** (90 j par défaut). Un `0` sur une branche
ancienne peut vouloir dire « jamais ici » **ou** « sorti du reflog » — deux choses que le
compte ne distingue pas. Sur une PR récente (ouverte dans les jours qui précèdent) la
question ne se pose pas ; au-delà, le `0` redevient **UNKNOWN** et il faut la 3ᵉ source.
Calibrage mesuré R977 : branches réellement créées ici ⇒ 12 / 6 / 2 occurrences ; slug
worker ⇒ 0 ; slug fabriqué ⇒ 0.

⚠ Et ne pas s'attribuer la dégradation de l'instrument : la dérive lui est **native**, elle
n'est pas un accident qu'on y aurait introduit ⇒ ne pas « réparer » en promettant de ne plus
jamais utiliser `-c user.email`, ça ne change rien au fond.

**Workflow merge** :

```bash
GH_TOKEN=$(gh auth token -u jsboigeEpita) gh pr merge N --squash --delete-branch --subject "<type(scope): titre> (#N)" --body-file <corps relu>
```

Sans `--subject`/`--body-file`, le squash reprend le message du commit de **branche**, pas le corps de PR relu (#1503).

**Si `mergeStateStatus: BLOCKED` malgré CI verte et concerns adressés** (état machine GitHub artefactuel — reviews "commented" jamais dismissed) :

```bash
gh pr merge N --admin --squash --delete-branch --subject "<type(scope): titre> (#N)" --body-file <corps relu>
```

**MAIS** uniquement après lecture body+reviews+comments+diff et vérification explicite que tous les concerns bloquants sont adressés. Documenter dans le dashboard append.

**Anti-pendule** : Si tu allais bypasser une CI rouge ou un CHANGES_REQUESTED non-adressé → **STOP**. C'est le moment de demander à l'utilisateur.

## Phase 4 — Pull main après merges

```bash
git fetch origin main && git pull origin main
git log --oneline -3
```

Note le hash de tête (`$NEW_MAIN`) pour le dispatch (Phase 5).

## Phase 5 — Dispatcher durablement

**Principe** : Ne pas hoarder. Dispatch parallélisable aux workers tant que :
1. Une issue READY existe pour cette lane
2. Le worker n'a pas déjà une tâche en cours

L'occupation d'une lane se lit sur le dashboard workspace (`[CLAIMED]`, `[DONE]`), dans l'inbox et dans les commentaires de l'issue visée — pas dans le champ `author` de GitHub, constant pour toute la flotte. Lane sans tâche en cours → dispatcher immédiatement.

### La file `queue` : la source du dispatch

L'issue ouverte au label `queue` porte la file ordonnée de chaque lane. Seul le coordinateur en
édite le corps : `gh issue edit <numéro de la file> --body-file <corps relu>`. Tout texte de
tracker parti sur GitHub passe par `scripts/coordination/post_tracker.py` (scan puis refus avant
tout appel `gh`), et un sous-agent reçoit la page `docs/guides/SUBAGENT_RULES.md`.

- Un dispatch part de la file : le premier item de la lane, ni barré (`~~…~~`) ni revendiqué.
- Après les merges (Phase 3), barrer les items livrés.
- Une lane à moins de cinq items ouverts se recharge depuis le tracker (règle 4 de la file) : elle
  doit tenir jusqu'au round suivant. Chaque round confronte aussi les issues ouvertes à la file :
  une issue sans ligne de lane reçoit une ligne, une pause datée avec sa condition de reprise, ou
  sa fermeture.
- Le message de dispatch pointe vers la file et ne nomme que ses premiers items, sans recopier
  la liste.
- Une décision qui change le périmètre d'une issue s'écrit en commentaire sur cette issue, titré
  `State on <date>`, avec les sections Delivered, Still not true on `main`, Superseded in the
  text above, Decision, Next step, Where. Le tracker est alors le plan : une décision restée dans
  un message ou dans la mémoire d'une session n'atteint pas le round suivant.
- Avant d'écrire qu'un item « attend le user », lire qui a fait ce geste le mois passé. Un
  ré-enregistrement de cassettes est un geste du siège coordinateur : un run de
  `record-llm-cassettes.yml` par PR qui change un prompt, lancé une fois sur sa tête finale,
  coût lu avant et après (`gh run list --workflow record-llm-cassettes.yml --limit 6` : quatre
  runs du 04 au 11/11). Ses entrées se reprennent sur le dernier run réussi et sur l'en-tête du
  workflow. Un worker n'enregistre jamais : il signale « tête finale » au dashboard.

### Workers tasking — règles

- **po-2025** : préfère travail de plomberie, runs lourds (re-runs, capstones, benchmarks)
- **po-2023** : préfère travail conceptuel ciblé (system prompts, taxonomies, specialists, state plumbing)
- **Sérialisation forcée** : Si deux tracks éditent les mêmes fichiers, dispatcher en séquentiel. Vérifier `git log -- <fichier>` pour repérer collisions avant dispatch parallèle.

### Envoi via roosync_messages

```
roosync_messages(
  action: "send",
  to: "myia-po-XXXX:2025-Epita-Intelligence-Symbolique",
  subject: "[Rxxx DISPATCH] Track YY #ZZZ — bref titre",
  priority: "HIGH",
  tags: ["TASK", "EPIC-NNN", "TRACK-YY"],
  body: "**De**: Claude Code @ myia-ai-01:2025-Epita-Intelligence-Symbolique\n\n**Round**: Rxxx\n**Mandate user**: [si applicable]\n\n## Contexte\n[2-3 lignes — qu'est-ce qui vient de merger, où en est l'Epic]\n\n## Ton dispatch — Track YY\n\n**Issue**: https://github.com/jsboigeEpita/2025-Epita-Intelligence-Symbolique/issues/ZZZ\n**Base**: main `$NEW_MAIN`\n**Goal**: [1 phrase]\n\n**Périmètre**:\n1. [fichier/module]\n2. [fichier/module]\n\n**DoD**:\n- [ ] [critère mesurable]\n- [ ] [critère mesurable]\n\n**Privacy HARD**:\n- IDs opaques (corpus_A, Speaker_A) dans PR/commit/issue\n- Aucun raw_text dans state\n\n**Anti-pendule**:\n- [ce qui serait un faux-fix à éviter]\n\nACK STP ou push directement avec mention #ZZZ.\n\n🤖 Coordinator ai-01 — Rxxx"
)
```

### Après chaque cycle payé du panel : les états enregistrés vont aux workers

Les rejeux gratuits tournent sur les sièges workers seulement s'ils ont les états enregistrés du
cycle. Après chaque cycle payé :

1. Archiver les états du cycle, puis `sha256sum <archive>`.
2. Un `roosync_messages(action: "send", …)` par worker, l'archive en pièce jointe
   autodestructrice : `attachments: [{path: "<archive>"}]`, `auto_destruct: true`,
   `destruct_after: "2d"`. Ce message ne porte que l'archive. L'accusé d'envoi donne l'uuid
   de la pièce jointe.
3. La pièce jointe meurt au **premier marquage « lu » du message porteur par le destinataire** :
   `mark_read`, `bulk_mark_read`, ou `message` avec `mark_as_read: true`. Lire l'inbox ou ouvrir
   le message sans `mark_as_read` ne la touche pas. `destruct_after` n'en est que le plafond,
   pas une durée de vie garantie. Mesuré le 15/11 : deux copies c11 envoyées au même instant.
   Celle du worker qui avait traité son message était introuvable trois heures plus tard, même
   depuis l'expéditeur ; celle du worker arrêté existait encore. Le code est
   `MessageManager.ts` `checkAutoDestructCondition`, appelé par `markAsRead` (roo-extensions).
   Le sujet du porteur dit « ne pas marquer lu avant `attachments_get` par uuid ».
4. Un message **ordinaire** (le dispatch, ou une réponse sur son fil) donne, pour chaque
   archive, l'uuid, le sha256 et la destination sur le siège :
   `argumentation_analysis/evaluation/results/` (gitignoré). Le worker récupère par
   `attachments_get(uuid, targetPath)` avant tout marquage « lu » du porteur, puis recalcule
   le sha256 avant d'extraire. Une pièce jointe perdue se redemande : le coordinateur garde l'archive jusqu'à
   ce que chaque worker ait confirmé son sha256.
5. Canal privé seulement : jamais une issue, une PR, un commit ni un fichier suivi.

### Après chaque jugement d'un cycle : le registre de crédit par lentille (#3883)

Mandat user du 06/12/2026, verbatim : « la méthode d'isolation des gains marginaux des experts
dervait finir par apporter d'autres incréments à condition que l'orchestration sache en tirer
partie. » Le traceur des pertes (`trace_items.py`) ne suffit pas : après chaque jugement,
`scripts/panel/credit_items.py` tourne sur **toutes les passes de chaque famille**, et le
registre suivi `argumentation_analysis/evaluation/lens_credit_ledger.json` reçoit le tag
(commande : `docs/guides/PANEL_CYCLE_RUNBOOK.md` §5). Une lentille présente, qui tranche, imprimée
et créditée par aucune passe est un défaut d'**orchestration** : il se classe sous l'Epic #3882,
jamais comme un défaut de la lentille. Le panel se juge par **deux familles**, sinon la
condition 2 n'est pas mesurable : l6 (`gpt-6-luna`) et g5 (`gc@glm-5.4`, spec
`g5=gc@glm-5.4,strict,serial,stream,max_tokens=65536,timeout=1800,env.OPENAI_CHAT_MODEL_ID=gc@glm-5.4` : un
juge qui raisonne compte son raisonnement dans sa sortie, #3887). z2 (`deepseek-v4-pro`) a jugé
jusqu'à c25 ; le user l'a retiré le 07/12 (#3929) : plus aucun appel. Les deux juges de série
portent `strict` : un enregistrement servi par un autre modèle que celui demandé est refusé et
la passe rejouée — sur cette route, `glm-5.3` a déjà été servi sous `deepseek-flash` sans notice.
g5 porte `serial` (une passe à la fois : le hub refuse les appels simultanés, code 1302) ; arrêt à
la première série de refus 1302 ou au mur « 5 hour ».
g5 porte aussi `stream` (#3942) : le relais du sidecar abandonne les en-têtes d'une réponse non
streamée à 360 s. Avant une passe g5, un appel streamé d'un mot : servi par autre chose que
`glm-5.4`, le plan est épuisé et la passe attend. L'appel est
`scripts/panel/judge_route_probe.py --judge "<spec de la passe>"`, entre deux passes et jamais
à côté d'une passe. Exit 3 = réponse coupée au plafond avant tout texte : c'est le budget de
la sonde, pas la route. Du 16/12 au 20/12, une sonde à 16 tokens a fait lire « g5 en panne ».
Quand g5 attend, `mf` (`mmc@MiniMax-M3.1-Flash`, spec du runbook) juge à sa place : décision user
A9 (b) du 10/12. Aucun cycle ne reste sans 2ᵉ famille. De c26 à c27b, il n'y en a eu aucune
complète : la condition 2 n'était pas mesurable, et personne ne l'a vu.

## Phase 5b — Auditer la distillation CoursIA

Mandat user du 06/12/2026, verbatim : « Et puis continuez régulièrement à venir auditer la
distillation sur CoursIA pour la rendre conforme à ce que vous savez faire de mieux ici. »

À chaque round :

1. Lister les fusions EPITA depuis le dernier audit qui changent ce que le lecteur lit
   (restitution, lentilles, lecture, taxonomie).
2. Pour chacune, chercher la contrepartie dans la série CoursIA
   (`D:\CoursIA\MyIA.AI.Notebooks\SymbolicAI\ArgumentAnalysis\`, carnets et `argumentation_lib/`
   vendorée ; `scripts/coursia/check_vendored_drift.py` est l'instrument de la dérive), puis la
   classer : portée, divergente ou absente.
3. Poster les écarts sur le fil CoursIA qui en est propriétaire, après le scan. CoursIA exécute
   et valide. **Aucun nouveau carnet** (veto user). Une divergence EPITA/CoursIA se répare du côté
   qui a dérivé.
4. Le DONE du round dit ce qui a été audité et posté, ou « rien de neuf depuis le JJ/MM ».

## Phase 6 — Dashboard append (synthesis-first)

**RÈGLE non-négociable** (mandate user, répétée) : synthèse-first. Format obligatoire :

1. **Synthèse** (2-3 paragraphes) : qu'est-ce qui vient de se passer, pourquoi, vers où
2. **Mergé ce tour** : table 1 PR/ligne avec commit main + tests
3. **État Epic(s)** : DoD progress par Epic active
4. **Dispatch** : table workers (qui fait quoi)
5. **Cluster** : main hash + CI + crédits OpenRouter
6. **Conclusion** : 1-2 phrases

**Pas de tables de counts sans synthèse préalable.** L'incident référence (R231) : posté 9-row count table sans interprétation → reproché par l'utilisateur. Voir `memory/feedback_no_numbers_without_synthesis.md`.

**Format technique** :

```
roosync_dashboard(
  action: "append",
  type: "workspace",
  tags: ["DONE", "EPIC-NNN", "Rxxx"],
  author: {"machineId": "myia-ai-01", "workspace": "2025-Epita-Intelligence-Symbolique"},
  content: "**Claude Code @ myia-ai-01:2025-Epita-Intelligence-Symbolique — Rxxx (titre court)**\n\n## Synthèse\n...\n\n## ✅ Mergé\n...\n\n## 📌 Epic NNN — État\n...\n\n## 📤 Dispatch durable\n...\n\n## 📊 État cluster\n...\n\n## 🧭 Conclusion\n...\n\n🤖 Coordinator ai-01 — Rxxx"
)
```

**Si le dashboard timeout (1s MCP limit)** : Le post est trop long. Re-essayer avec une version courte. Le détail complet est déjà dans les messages roosync envoyés aux workers.

## Phase 7 — Re-arm cron

**`CronList` d'abord.** La cadence est fixée par le user : elle se lit dans la dernière consigne user ou la passation, jamais dans ce fichier. Les jobs récurrents `/coordinate` attendus pour cette cadence existent déjà → ne rien créer. Aucun → créer **le jeu de jobs de la cadence, une fois**. Minute hors `:00`.

Une cadence qui ne divise pas 24 h (16 h, par exemple) ne tient pas dans une seule expression cron : elle se porte par **plusieurs jobs complémentaires**, chacun sur des jours distincts. Ce jeu n'est pas un doublon. Un doublon, c'est deux jobs qui tirent au même créneau. La passation nomme les expressions du jeu : s'il en manque une, la recréer seule.

```
CronCreate(cron: "<minute> */<N> * * *", prompt: "/coordinate", recurring: true)
```

Publier sur le dashboard workspace l'ID et l'expression de chaque job.

## Phase 8 — Présenter à l'utilisateur

Si la session est interactive, **termine par 2-4 phrases** :
- Qu'est-ce qui a été mergé
- Quelles tracks ont été dispatchées (workers + issues)
- État Epic(s) active(s) (X/Y DoD items)
- Prochain tick (cron)

Format : court, factuel, pas de narration interne.

## Epics et tracks — source de vérité = GitHub Issues

**Ne JAMAIS citer d'Epic ou de track en dur dans cette commande.** Ils changent à chaque cycle.

**Source unique** : GitHub Issues. Toujours requêter avant d'agir.

```bash
# Liste tous les Epics ouverts
gh issue list --state open --search "Epic in:title" --json number,title,labels

# Liste toutes les tracks ouvertes
gh issue list --state open --search "Track in:title" --json number,title,labels

# Détail d'un Epic (DoD, tracks rattachées, état)
gh issue view N --json title,body,comments,state

# Tracks rattachées à un Epic (cherche "Epic #N" dans le body)
gh issue list --state open --search "Epic #N in:body" --json number,title
```

Conventions :
- Les Epics sont titrés `Epic: ...` et contiennent un DoD à plusieurs items
- Les tracks sont titrées `Track XX — ...` et référencent leur Epic parent dans le body
- Le nommage des tracks (XX) est inventé à la création — pas de séquence imposée par l'outil

Pour suivre l'état d'avancement : compter les tracks fermées vs ouvertes par Epic, lire les PRs fermées récentes (`gh pr list --state merged --limit 10`).

## Privacy discipline (HARD)

Sur toute surface **indexée par GitHub** — commit, PR, issue (titre, corps, commentaires) :
- IDs opaques uniquement : `corpus_A`, `Speaker_A`, `era_A`, `Authority_X`
- Jamais le nom du locuteur, du document, de l'auteur, de la date du discours
- `_scrub_state_for_export` + `_global_entity_scrub` + audit `grep` pre-merge

Voir `CLAUDE.md` section "Dataset Privacy Discipline" + `memory/feedback_dataset_privacy.md`.

## Authentification GitHub

Le keyring a plusieurs comptes. Le défaut est `jsboige`, qui n'a pas les droits d'écriture. **Le jeton du propriétaire se pose sur l'appel, jamais par une bascule du compte du siège** :

```bash
GH_TOKEN=$(gh auth token -u jsboigeEpita) gh pr merge ...
GH_TOKEN=$(gh auth token -u jsboigeEpita) git push origin <branche>
```

Jamais `gh auth switch` : le compte actif est partagé par toutes les lanes du siège, et `git` le suit. Le 19/12, une bascule vers `jsboigeEpita` depuis cette lane a fait lire 404 à la lane Maintenance d'ai-01 sur ses propres dépôts privés, jusqu'au retour sur `jsboige`. Le jeton se lit par `gh auth token -u <compte>`, jamais dans `.env`.

## CoursIA — 3 missions d'accompagnement (standing, cross-workspace)

En plus du rôle coordinateur 2025-Epita, ai-01 porte **3 prérogatives d'accompagnement** dans le dépôt **`D:\CoursIA`** (cluster distinct, dashboard workspace `CoursIA`). Définies par l'user 2026-07-21 (R687) pour 1-2, 2026-08-10 (R786) pour 3. **Source de vérité détaillée** : `memory/project_coursia_accompaniment_missions.md` (relire avant d'agir).

⚠ **Identité** : la lane `myia-ai-01:CoursIA` poste sur le même dashboard — même machine, workspace différent, **ce n'est pas moi**. Toujours signer `myia-ai-01:2025-Epita-Intelligence-Symbolique` et ne jamais prendre un dispatch adressé à l'autre.

1. **Distiller** notre travail dans la série `D:\CoursIA\MyIA.AI.Notebooks\SymbolicAI\Argument_Analysis\` (existe déjà, miroir de notre archi + sous-module `Argumentum`). Notre dépôt 2025 = **fabrique** (distillation incrémentale au fil de la consolidation), **jamais un sous-module** de CoursIA. Tweety s'enrichit dans les 2 sens.
2. **Valider la strate-6 de la série ICT** (couche S6, se construit sans attendre la fin de la distillation) sous validation conjointe **2025-Epita + Argumentum**. Inclut le **port du système d'extracts** (jina/tika + chiffrement + compression) pour un accès public partiel du dataset (contenus polémiques retirés).
3. **Accompagner l'EPIC CoursIA #10355** — finetuning + posttraining Qwen3.5 de détection de sophismes sur la taxonomie Argumentum, gated SAE, 5 phases séquentielles (Phase 1 = #10356). Je fournis **2 actifs** : le corpus FR + schéma d'étiquettes de `2.3.2-detection-sophismes/` (2680 ex., 13 classes — c'est Logic/LogicClimate traduit ; **aucun poids n'a jamais existé**, tier déprécié #297) et **l'entonnoir** `plugins/fallacy_workflow_plugin.py` (master/slave, trace de navigation ⇒ générateur de supervision pour leur Phase 4). Greffe posée R786 sur #10356 + #10355 + dashboard CoursIA. ⚠ **Anti-pendule** : s'entraîner sur nos traces = distiller notre LLM ; l'accord élève↔maître ne mesure pas la justesse. ⚠ **Splits FR fuyants** (train∩test 42) ⇒ leur gate F1 Phase 3 ne peut pas échouer pour la bonne raison.

**Discipline** : CoursIA = **proposal-only, jamais push unilatéral** (PR + validation partenaires). Barème privacy CoursIA **plus strict** que notre corpus mdp (public/traduit). Gouvernance CoursIA-side : « Directive Argumentation : insight systématique workspaces partenaires requis, zéro self-dispatch CoursIA ». Relire les dashboards CoursIA + Argumentum avant d'agir (`roosync_dashboard read type:workspace workspace:CoursIA`). Ne pas doubler-dispatcher (le cluster CoursIA a sa propre coordination).

## Démarrage

Charge ce contexte, lis dashboard + inbox + GitHub, puis enchaîne Phase 2 → Phase 8.

Si tu détectes une PR worker prête à merger ou un worker sans tâche → agis directement, ne demande pas confirmation pour les actions standard. Pour les actions risquées (force push, branch protection bypass, suppression de fichiers non-évidente) → STOP et présenter à l'utilisateur.
