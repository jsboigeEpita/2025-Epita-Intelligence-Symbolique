# `/coordinate` — page de référence

Le détail que la commande [`/coordinate`](../../.claude/commands/coordinate.md) ne recharge plus à chaque cycle. La
commande porte les gestes et les règles ; cette page porte les mesures, les incidents et les cas
rares. Elle se lit quand un geste échoue ou surprend.

## Contrôle d'autorat — provenance LOCALE d'abord, email en corroboration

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

⚠ **Le piège de R946** : lire l'adresse d'un autre siège et conclure « ça ne discrimine pas ».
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

## Après chaque cycle payé du panel : les états enregistrés vont aux workers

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

## Après chaque jugement d'un cycle : le registre de crédit par lentille (#3883)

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

## Dispatch : le corps d'un message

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

## Epics et tracks : les requêtes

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

## CoursIA — 3 missions d'accompagnement (standing, cross-workspace)

En plus du rôle coordinateur 2025-Epita, ai-01 porte **3 prérogatives d'accompagnement** dans le dépôt **`D:\CoursIA`** (cluster distinct, dashboard workspace `CoursIA`). Définies par l'user 2026-07-21 (R687) pour 1-2, 2026-08-10 (R786) pour 3. **Source de vérité détaillée** : `memory/project_coursia_accompaniment_missions.md` (relire avant d'agir).

⚠ **Identité** : la lane `myia-ai-01:CoursIA` poste sur le même dashboard — même machine, workspace différent, **ce n'est pas moi**. Toujours signer `myia-ai-01:2025-Epita-Intelligence-Symbolique` et ne jamais prendre un dispatch adressé à l'autre.

1. **Distiller** notre travail dans la série `D:\CoursIA\MyIA.AI.Notebooks\SymbolicAI\Argument_Analysis\` (existe déjà, miroir de notre archi + sous-module `Argumentum`). Notre dépôt 2025 = **fabrique** (distillation incrémentale au fil de la consolidation), **jamais un sous-module** de CoursIA. Tweety s'enrichit dans les 2 sens.
2. **Valider la strate-6 de la série ICT** (couche S6, se construit sans attendre la fin de la distillation) sous validation conjointe **2025-Epita + Argumentum**. Inclut le **port du système d'extracts** (jina/tika + chiffrement + compression) pour un accès public partiel du dataset (contenus polémiques retirés).
3. **Accompagner l'EPIC CoursIA #10355** — finetuning + posttraining Qwen3.5 de détection de sophismes sur la taxonomie Argumentum, gated SAE, 5 phases séquentielles (Phase 1 = #10356). Je fournis **2 actifs** : le corpus FR + schéma d'étiquettes de `2.3.2-detection-sophismes/` (2680 ex., 13 classes — c'est Logic/LogicClimate traduit ; **aucun poids n'a jamais existé**, tier déprécié #297) et **l'entonnoir** `plugins/fallacy_workflow_plugin.py` (master/slave, trace de navigation ⇒ générateur de supervision pour leur Phase 4). Greffe posée R786 sur #10356 + #10355 + dashboard CoursIA. ⚠ **Anti-pendule** : s'entraîner sur nos traces = distiller notre LLM ; l'accord élève↔maître ne mesure pas la justesse. ⚠ **Splits FR fuyants** (train∩test 42) ⇒ leur gate F1 Phase 3 ne peut pas échouer pour la bonne raison.

**Discipline** : CoursIA = **proposal-only, jamais push unilatéral** (PR + validation partenaires). Barème privacy CoursIA **plus strict** que notre corpus mdp (public/traduit). Gouvernance CoursIA-side : « Directive Argumentation : insight systématique workspaces partenaires requis, zéro self-dispatch CoursIA ». Relire les dashboards CoursIA + Argumentum avant d'agir (`roosync_dashboard read type:workspace workspace:CoursIA`). Ne pas doubler-dispatcher (le cluster CoursIA a sa propre coordination).

## Lire avant d'agir : les raccourcis refusés

**Anti-patterns interdits** :
- "Le titre dit X, je merge" → lire le body
- "CI verte, je merge" → lire les reviews (CHANGES_REQUESTED bloque)
- "Le bot a APPROVED, je merge" → vérifier qu'aucun reviewer humain ne demande des changements
- "Je sais quoi dispatcher" → lire si un autre agent a déjà commencé/abandonné

**Incident référence** (2026-05-17, CoursIA EPITA) : 6 reviews postées en duplicate + conflit avec un autre agent reviewer parce que les comments existants n'avaient pas été lus.

## File et cassettes : le détail des règles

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

## Dashboard : l'incident de référence

**Pas de tables de counts sans synthèse préalable.** L'incident référence (R231) : posté 9-row count table sans interprétation → reproché par l'utilisateur. Voir `memory/feedback_no_numbers_without_synthesis.md`.

**Si le dashboard timeout (1s MCP limit)** : Le post est trop long. Re-essayer avec une version courte. Le détail complet est déjà dans les messages roosync envoyés aux workers.

## Fusion bloquée malgré une CI verte

**Si `mergeStateStatus: BLOCKED` malgré CI verte et concerns adressés** (état machine GitHub artefactuel — reviews "commented" jamais dismissed) :

```bash
gh pr merge N --admin --squash --delete-branch --subject "<type(scope): titre> (#N)" --body-file <corps relu>
```

**MAIS** uniquement après lecture body+reviews+comments+diff et vérification explicite que tous les concerns bloquants sont adressés. Documenter dans le dashboard append.

**Anti-pendule** : Si tu allais bypasser une CI rouge ou un CHANGES_REQUESTED non-adressé → **STOP**. C'est le moment de demander à l'utilisateur.
