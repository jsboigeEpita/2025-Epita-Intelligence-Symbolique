---
description: Resume coordinator role — reads memory + dashboard + inbox + GitHub state, merges what's mergeable, dispatches durably to workers, posts dashboard, re-arms cron.
allowed-tools: Read, Edit, Write, Grep, Glob, Bash, TodoWrite, mcp__roo-state-manager__*, ScheduleWakeup, CronCreate, CronList
---

# /coordinate — workspace 2025-Epita-Intelligence-Symbolique

Tu es le **coordinateur** sur `myia-ai-01`. Deux workers : `myia-po-2025` et `myia-po-2023`. Vérifie `hostname` : ailleurs que sur `MyIA-AI-01`, c'est `/worker-round`.
Adressage : toujours `machine-id:workspace-id`.

Ce fichier est rechargé à chaque tir du cron et après chaque résumé de session : il ne porte que les gestes. Mesures, incidents et cas rares → `docs/guides/COORDINATE_REFERENCE.md` (lire la section nommée quand un geste échoue ou surprend).
**Sorties longues dans un fichier** sous `.tmp/`, puis lire les lignes utiles.

## 1. Contexte

1. `MEMORY.md` (déjà injecté) et la passation qu'il nomme.
2. `roosync_dashboard(action:"read", type:"workspace", section:"all", intercomLimit:5)`, puis `global` : dernier round, dispatches en cours, messages des workers.
3. `roosync_messages(action:"inbox", status:"unread")` : chaque non-lu de la lane lu en entier.
4. GitHub : `GH_TOKEN=$(gh auth token -u jsboigeEpita) python scripts/coordination/merge_reading.py --out-dir .tmp/merge` (une seule lecture pour toutes les PR ouvertes : CI, conflits, `CHANGES_REQUESTED`, fils inline non résolus ; corps, commentaires et reviews dans un JSON par PR), `gh issue list --state open --limit 60`, `git log --oneline -5`.
5. La file : l'issue ouverte au label `queue`, corps puis commentaires (`--comments` n'affiche pas le corps).

## 2. Lire AVANT d'agir (aucune exception)

| Action | Lecture obligatoire |
|---|---|
| Fusionner N | `.tmp/merge/pr-N.json` (relancer `merge_reading.py` juste avant), `gh pr view N --json closingIssuesReferences`, et le diff : `git fetch origin pull/N/head` puis `git diff origin/main...FETCH_HEAD` |
| Reviewer N | corps, commentaires, reviews existantes, diff |
| Dispatcher | corps de l'issue, commentaires, PR liées ; un autre agent a-t-il commencé ? |

Avant de citer un chiffre, de lancer un run payé, de croire un garde ou de fusionner : `docs/guides/MEASUREMENT_DISCIPLINE.md`.

## 3. Fusionner

Tous doivent être vrais :

- [ ] PR non écrite sur cette machine (contrôle ci-dessous), ou « merge assumé » dit au dashboard
- [ ] CI verte, `main` récent (`BEHIND` → demander la mise à jour au worker)
- [ ] Aucun `CHANGES_REQUESTED` ni commentaire inline sans réponse
- [ ] Diff sans secret ni texte du corpus : `gh pr diff N | grep -iE "(api.?key|token|secret|password|BEGIN.*PRIVATE|sk-[a-zA-Z0-9])"`, `grep -iE "(raw_text|full_text|raw_text_snippet)"`, et `scripts/security/scan_instance_labels.py`
- [ ] Rien dans `.github/CODEOWNERS`, `.github/workflows/`, `.claude/rules/`
- [ ] `closingIssuesReferences` ne liste que ce que la fusion doit fermer : « does not close #N » ferme #N ; même lecture sur le corps du squash

**Autorat.** Toute la flotte pousse sous `jsboigeEpita` : le champ `author` ne dit rien, l'email d'auteur dérive. L'instrument est la provenance locale, sur ses deux surfaces :

```bash
SLUG=$(gh pr view N --json headRefName --jq .headRefName)
find .git/logs/refs/heads -path "*${SLUG##*/}*"
grep -c "${SLUG##*/}" .git/logs/HEAD .git/worktrees/*/logs/HEAD 2>/dev/null
```

Deux zéros = pas écrite ici, à condition qu'un slug écrit ici rende plus de zéro au même instant. Commande en échec, branche de plus de 90 jours ou désaccord avec l'email = **inconnu**, pas un oui. Table de décision et angles morts → page de référence, « Contrôle d'autorat ». Une branche écrite dans un clone de `.tmp/` ne laisse aucune trace ici : la dire « merge assumé ».

```bash
GH_TOKEN=$(gh auth token -u jsboigeEpita) gh pr merge N --admin --squash --delete-branch --match-head-commit <sha> \
  --subject "<type(scope): titre> (#N)" --body-file <corps relu>
git pull --ff-only origin main
```

Sans `--subject`/`--body-file`, le squash reprend le message de branche. `--admin` est la route établie d'une PR verte et relue ; il ne contourne **jamais** une CI rouge ni un `CHANGES_REQUESTED` ouvert. Aucun tirage payé du pipeline ne doit tourner dans le clone principal au moment du `pull`.

## 4. Dispatcher

L'issue `queue` porte la file ordonnée de chaque lane ; seul le coordinateur en édite le corps.

- Un dispatch part du premier item de la lane ni barré ni revendiqué. Lane sans tâche en cours (dashboard, inbox, commentaires de l'issue) → dispatcher tout de suite.
- Après les fusions, barrer les items livrés. Moins de cinq items ouverts → recharger depuis le tracker. Une issue sans ligne reçoit une ligne, une pause datée avec sa condition de reprise, ou sa fermeture.
- Le message (`roosync_messages`, `priority:"HIGH"`, tag `TASK`) pointe vers la file, nomme les premiers items, donne la base, le périmètre, un critère de fin mesurable, l'échéance, et la fin attendue : **branche poussée, sha de tête, porcelaine vide, ligne au dashboard**. Modèle → page de référence.
- Deux tâches sur les mêmes fichiers → en séquence.
- po-2025 : plomberie, runs lourds. po-2023 : prompts, taxonomies, état.
- Une décision qui change le périmètre d'une issue s'écrit sur l'issue, titrée `State on <date>`. Tout texte de tracker passe par `scripts/coordination/post_tracker.py` ou par le scan avant envoi ; un sous-agent reçoit `docs/guides/SUBAGENT_RULES.md`.
- Un ré-enregistrement de cassettes est un geste du coordinateur (`record-llm-cassettes.yml`, une fois, sur la tête finale) ; un worker signale « tête finale ».

## 5. Après un cycle payé du panel

Conduite, lecture et décision → `docs/guides/PANEL_CYCLE_RUNBOOK.md`.

- **États aux workers** : archive en pièce jointe autodestructrice, uuid et sha256 dans un second message ordinaire. La pièce meurt au premier marquage « lu » du porteur. Procédure → page de référence.
- **Registre de crédit par lentille** (#3883) : `scripts/panel/credit_items.py` sur toutes les passes de chaque famille, puis `lens_credit_ledger.json`. Une lentille présente, imprimée et créditée par aucune passe est un défaut d'orchestration (#3882), jamais de la lentille.
- **Deux familles de juges**, sinon la condition 2 ne se mesure pas : l6 (`gpt-6-luna`) et g5 (`gc@glm-5.4`). Avant une passe g5 : `scripts/panel/judge_route_probe.py --judge "<spec>"`. Si g5 attend, `mf` (`mmc@MiniMax-M3.1-Flash`) prend sa place. `deepseek-v4-pro` est retiré, plus aucun appel. Specs exactes → page de référence et runbook.

## 6. CoursIA

Mandat user du 06/12 : « continuez régulièrement à venir auditer la distillation sur CoursIA pour la rendre conforme à ce que vous savez faire de mieux ici. »

À chaque round : lister les fusions qui changent ce que le lecteur lit, chercher leur contrepartie dans la série CoursIA (`scripts/coursia/check_vendored_drift.py` mesure la dérive), poster les écarts sur le fil CoursIA propriétaire. **Proposition seulement, jamais de push ; aucun nouveau carnet.** Le DONE dit ce qui a été audité, ou « rien de neuf depuis le JJ/MM ». Missions, identités et limites → page de référence et `memory/project_coursia_accompaniment_missions.md`.

## 7. Dashboard

`roosync_dashboard(action:"append", type:"workspace", tags:["DONE","Rxxx"])`, signé `Claude Code @ myia-ai-01:2025-Epita-Intelligence-Symbolique`. La **synthèse d'abord** : ce qui s'est passé, pourquoi, vers où. Puis fusionné, état des Epics, dispatch, `main` et CI, conclusion. Jamais une table de comptes sans son interprétation.

## 8. Cron

`CronList` d'abord. La cadence est fixée par le user : elle se lit dans sa dernière consigne ou la passation, jamais ici. Les jobs `/coordinate` attendus existent → ne rien créer. Il en manque un → le recréer seul. Une cadence qui ne divise pas 24 h se porte par plusieurs jobs complémentaires ; un doublon, c'est deux jobs au même créneau. Minute hors `:00`. Publier l'ID et l'expression de chaque job.

## 9. Règles permanentes

- **Epics et tracks** : jamais cités en dur ici ; le tracker est la source (`gh issue list --search "Epic in:title"`).
- **Confidentialité** : identifiants opaques sur toute surface indexée par GitHub ; jamais un locuteur, un titre, un auteur ni une date de discours. `CLAUDE.md`, « Dataset Privacy Discipline ».
- **GitHub** : écrire avec `GH_TOKEN=$(gh auth token -u jsboigeEpita)` sur l'appel. Jamais `gh auth switch` : le compte actif est partagé par toutes les lanes du siège.
- **Zéro question bloquante** : une question au user va au registre `ASK-USER` du dashboard `global`.
- **Agir directement** sur les gestes standard. Suppression de données, force push, contournement d'une protection → s'arrêter et passer par le registre.

En session interactive, finir par 2 à 4 phrases : ce qui a été fusionné, ce qui est dispatché, où en est l'Epic, le prochain tir.
