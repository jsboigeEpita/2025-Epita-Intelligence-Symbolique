# Panel cycle runbook

How to run one cycle of the v1 panel bar (Epic #3374, `CLAUDE.md` § "When v1 Is
Done"), read it, and turn it into the next batch of work. Written for whoever
holds the coordinator role: paid runs and merges stay with the coordinator.

A **cycle** is: the whole panel through the pipeline once, each judge family
over it several times, a consensus per family, then the free instruments that
say *where* the pipeline lost each item the judges raised. The instruments
live in [`scripts/panel/`](../../scripts/panel/); the judge and the two arms
live in [`scripts/dataset/`](../../scripts/dataset/).

## 1. What stays on the seat

Nothing below is in git, and nothing below may enter it (`CLAUDE.md` § "Dataset
Privacy Discipline"). All of it sits under
`argumentation_analysis/evaluation/results/`, which is gitignored:

| Path under `results/` | What | Made by |
|---|---|---|
| `panel_v1/panel.txt` | the panel: one document id per line | the coordinator, once (#3375); kept on the coordinator seat |
| `panel_v1/zeroshot/` | the zero-shot arm: one answer per panel document | `scripts/dataset/run_zeroshot_arm.py --panel-file <panel>`, then a frozen copy |
| `panel_cycles/<tag>/` | one cycle: `states/`, `signatures/`, `logs/`, `status.jsonl`, `pipeline.json`, `cycle.json`, `cycle_free.json`, `trace.jsonl`, `condition2.json` | `scripts/panel/run_cycle.py` |
| `panel_cycles/<tag>/judged_text/` | the cycle's judged text, frozen once: the rendered text of each document, and their fingerprints | the first judged pass of the tag (`judge_panel.py`, #4169) |
| `judge_panel_3375_<tag>_<judge>_p<i>/` | one judge pass: a row per document, `META.json`, `TABLE.md` | `scripts/dataset/judge_panel.py` |
| `judge_panel_3375_<tag>_<judge>_cons<k>/` | the consensus of `k` passes, `STABILITY.md` against the previous cycle | `judge_panel.py --consensus` |

The panel's composition is passed **by path** to every script. No tracked file
lists the panel's ids, and a test keeps it so
(`tests/unit/scripts/test_panel_cycle_3374.py`, `TestPrivacy`).

The zero-shot arm is frozen on purpose: the same answers are judged against
every cycle, so what moves between two cycles is the pipeline. Produce it
again only when the pipeline's model changes, and say so in the cycle's
report.

For the well-posed witness (#4203), select `--prompt mapped`; it is a separate comparator and does not replace the default `generic` witness.

The **judged text** is frozen on purpose too, and by the cycle itself
(#4169): the judge reads the text the code of the day renders, so a merge
between two passes of one cycle would give the two passes two texts. The
first judged pass of a tag writes the rendered texts and their fingerprints
in `panel_cycles/<tag>/judged_text/`; every later pass, of any family,
reads that copy, and prints one line naming the documents the code of the
day renders differently. To judge today's rendering on purpose — and only
that — pass `--rerender-text`; it refuses to write in the directory of a
pass that read the frozen copy.

On a seat that has neither file, the panel comes from the coordinator (private
RooSync channel, never an issue or a PR) and the zero-shot arm is produced
with the command above.

## Reader-alone control (#4203)

When comparing report forms, run the reader-alone measure alongside the blind
judge, including the no-acts witness judged the same day and the frozen
zero-shot. A gain in the judge verdict does not compensate for loss of what a
reader learns. The reader measure is not a truth check: retain the judges'
false-statement assessment. A single claim-list author and equally weighted
claims limit the result; normalized quotation matching does not prove a claim is
entailed, nor that a foreign claim is absent from another document.

`scripts/panel/reader_alone.py` accepts a JSON manifest with `documents` mapping
IDs to UTF-8 document files and `forms` mapping each form to an ID-to-UTF-8
report-file mapping. Every form must contain every document. Keep the manifest,
claims and output under `evaluation/results/`. Example (live model calls):

```bash
python scripts/panel/reader_alone.py --manifest <results>/reader/manifest.json \
  --out <results>/reader/run1 --claims-dir <results>/reader/claims \
  --author <model> --reader <model1> --reader <model2> \
  --route '<model>=<https-endpoint>,<KEY_ENV>' \
  --route '<model1>=<https-endpoint>,<KEY_ENV>' \
  --route '<model2>=<https-or-local-endpoint>,<KEY_ENV>'
```

Each model has an explicit OpenAI-compatible endpoint and credential environment
variable; localhost HTTP is accepted, other HTTP is refused. The project's `.env`
loader fills missing environment variables; never put keys on the command line.
An explicit route does not prove that the endpoint serves the model: verify that
separately before spending. Costs and routes require approval before running.
The shared claims directory reuses a list only if the document fingerprint and
author match and every saved quotation still matches; a mismatch is refused.
For extraction and reading, each alphanumeric character in quotations and source
is lowercased and all other characters are discarded. A quotation must have at least 12 characters and
occur in the source, or have at least 40 and its first 40 occur in the source.
Unmatched extraction quotations are counted and dropped. Readers see only the
report and shuffled claims, including two foreign claims. A `oui` or `partie`
without a matching report quotation becomes `non`; the count is reported by
document, form and reader, and initial answer, final answer, quotation and reason
are recorded. Invalid JSON is retried up to three attempts; missing answers refuse
the pass. Each reading is saved immediately. On resumption an existing reading
is reused only if its report fingerprint, complete ordered claims, and evidence
match; checkpoints also carry a checksum to detect accidental changes or
truncation. Older checkpoints without a checksum are refused; they are not
overwritten. The checksum is not authentication against deliberate tampering. The
table is refused above 5% accepted foreign claims per reader or below 80%
binary agreement across all forms and own claims.

## 2. When to launch

A cycle is worth paying when merged fixes have not been measured on the panel
yet. Write the criterion and the expected cost in the dispatch before
launching. Orders of magnitude from the last cycles, for ten documents: about
11 $ on the OpenRouter key (pipeline and six passes of an OpenRouter judge),
about 2 $ for six passes of an Anthropic judge through Message Batches, under
1 $ for the classification of §5. The real spend is read after the run, never
assumed (§4).

Before paying, in this order:

1. `git status` is clean and `HEAD` is the commit to measure. **Do not check
   out, pull or switch branch in this clone while the pipeline runs**: the
   documents would not all run the same code, and the runner stops the cycle
   when it sees `HEAD` move. Do not run a cycle from a `git worktree` either:
   the JVM side of the pipeline reads untracked files of the main clone.
   A separate full clone keeps the main one free, but Git does not carry what
   the formal phases need. Copy `libs/tweety/`, `portable_jdk/` and
   `ext_tools/` from the main clone, then the panel files under
   `evaluation/results/` and the vector cache. If the Java machine was tried
   before the copy, `libs/tweety/.assembly-incomplete` was left behind and
   still blocks the start: compare the folder with the main clone, then move
   that file away. **Start the Java machine once in the clone before
   launching**: `python -m argumentation_analysis.core.jvm_preflight` says
   whether it starts and, when it does not, why. The batch runs the same check
   before its first document and stops there if it fails (#4214);
   `--without-java` runs without it on purpose, and each recorded state then
   says Java was declined.
2. Run from the seat's environment (`docs/guides/DEV_ENV_SEATS.md`). The
   runner launches every command with the interpreter that launched it.
3. `python scripts/panel/openrouter_credit.py` — the key must have more left
   than the cycle costs. `--min-credit` makes the runner refuse otherwise.
4. The semantic lens has a route: the seat declares
   `SEMANTIC_INDEX_EMBEDDING_API_KEY` and `SEMANTIC_INDEX_EMBEDDING_BASE_URL`
   as a pair, with `SEMANTIC_INDEX_EMBEDDING_MODEL` when the endpoint does
   not serve the default model (#3548). The named Anthropic chat route serves
   no `/v1/embeddings`, so without the pair the phase reads
   `skipped: no_embedding_route` on every document (c22: 9 of 9). The pair's
   values stay in the seat's `.env`, never in a tracked file. Chunks are cut
   at `MAX_CHUNK_CHARS` for the narrowest window served (#3876); a batch the
   route still refuses names its longest input in `corpus_reason`.
5. Print the plan and read it: every command, in order, with the paid ones
   marked.

```bash
R=argumentation_analysis/evaluation/results
python scripts/panel/run_cycle.py --tag <cycle> \
    --panel-file $R/panel_v1/panel.txt --zeroshot-dir $R/panel_v1/zeroshot \
    --judge g=gemini-4-argon,env.OPENROUTER_CHAT_MODEL_ID=google/gemini-4-argon \
    --judge s=claude-sonnet-5-5,batch \
    --passes 6 --partial-consensus 3 --compare-with-tag <previous cycle> \
    --min-credit 12 --plan
```

A judge is `NAME=MODEL`: the name enters the directory names, so keep the same
letter from one cycle to the next or `--compare-with-tag` finds nothing. The
judge must be of another family than the pipeline's model (the judge script
refuses otherwise). `batch` routes an Anthropic judge through Message Batches
at half price. `env.KEY=VALUE` is set for that judge's commands only: an
OpenRouter judge needs the model id of its route there. `max_tokens=N` is the
judge's output budget (default 16,384, #3887). A judge that counts its
reasoning in the completion needs more: on 06/12, `glm-5.3` and
`deepseek-v4-pro` were cut on every document at the default, and
`deepseek-v4-pro` answered at `max_tokens=65536`. A cut answer is counted
`UNPARSED`, never guessed into a verdict, so the symptom is a pass that exits 2.
Such a judge also spends time: at c24 (07/12), `deepseek-v4-pro` answered in
187 to 280 s and 3 of 10 calls were cut at the 600 s default, so give it
`timeout=S` as well. Probe one document before launching six passes.
`strict` declares a **series judge** (#3887): every record whose served model
is not the requested one is refused, never counted, and the pass exits 2 so
the runner stops before the consensus and the pass is replayed. The
comparison is between the models the ids name, so `gc@glm-5.4` requested and
`glm-5.4` served match; `glm-5.3` served for it does not. The two series
judges carry it.

The two families can be judged in one invocation or in two. Condition 2 reads
every family whose consensus over every pass the cycle recorded green in
`status.jsonl`, in any invocation, and still complete on disk (#3892). An
earlier family set aside is named in the `condition2_earlier_families` status
line, and a reading never replaces a `condition2.json` that names a family it
lacks: it is written beside it, with a hold. The trace reads the same families
(#3938): a family judged in its own invocation keeps the cycle's trace whole,
and a trace that lacks a family the recorded `trace.jsonl` names is written
beside it (`trace.<families>.jsonl`) and stops the cycle. Two families judged in one
invocation each need their own route: the judge script checks the model against one canonical
route (`OPENAI_CHAT_MODEL_ID`), so pin it per family. The two series judges
since 07/12:
`--judge l6=gpt-6-luna,strict,env.OPENAI_CHAT_MODEL_ID=gpt-6-luna --judge
g5=gc@glm-5.4,strict,serial,stream,max_tokens=65536,timeout=1800,env.OPENAI_CHAT_MODEL_ID=gc@glm-5.4`.
Without the pin, the second family's dry run refuses: « no named route exists ».

The second family was `z2` = `deepseek-v4-pro` up to c25. The user retired it
on 07/12 (#3929): it is the model `deepseek-v4-flash` was distilled from, and
below every current model. No newer DeepSeek exists, so the second family is
another one: `g5` = `gc@glm-5.4` (Zhipu, served by the claudish hub). Its first
byte took 37–42 s under load, and the hub refuses concurrent calls (z.ai code
1302): `serial` runs its passes one at a time, and a failed pass stops the ones
after it. Stop at the first burst of 1302
or at a « 5 hour » usage limit — past that wall the hub can serve another
model, which the strict judge refuses anyway.

g5 also carries `stream` (#3942). The hub holds an unstreamed answer until it
is complete, and the seat sidecar's relay gives up waiting for its headers
after 360 s (600 s at most, by design). A g5 judgement takes longer: on 08/12,
5 of the first pass's 10 calls hit that deadline and were replayed locally, and
2 of those met 1302. Streamed, the headers come back in about 2 s, and
`timeout` bounds the whole call. A streamed answer carries no failover notice:
the chunks' `model` and the `x-claudish-served-model` header are what the
strict rule reads. Before a g5 pass, send one one-word streamed call: if it is
not served by `glm-5.4`, the plan is exhausted and the pass waits. The call is
`scripts/panel/judge_route_probe.py --judge "<the pass's spec>"`, run between
passes and never beside one (the hub refuses concurrent calls). It sends the
pass's own request: route, output budget, stream flag and timeout, through
`call_judge`, with a one-word prompt. Exit 0 = served by the requested model,
2 = the pass waits (refused, 1302, the « 5 hour » wall, another model), 3 =
the answer was cut at the output cap before any text. 3 is a verdict on the
probe, not on the route: from 16/12 to 20/12 an ad hoc probe asked for 16
tokens, `glm-5.4` spent them reasoning, and its empty text was read as « g5
is down ». With the budget raised, the same route answered « ok »,
`finish_reason: stop`, in 2.8 s.

A third family, `mf` = `mmc@MiniMax-M3.1-Flash`, was added on 10/12 (user
decision A9 (b), #3965): GLM stays the planned second family as soon as it
answers, and `mf` covers the gap. MiniMax is the only family on the seat
sidecar that is neither the pipeline's, `l6`'s, an arm's, retired nor GLM.
Request it by its routed id: the nominal `MiniMax-M3` answers a one-word probe
itself, but two judge-length requests of two were served by
`MiniMax-M3.1-Flash` under a failover notice, which `strict` refuses. Spec:
`mf=mmc@MiniMax-M3.1-Flash,strict,serial,stream,max_tokens=65536,timeout=1800,env.OPENAI_CHAT_MODEL_ID=mmc@MiniMax-M3.1-Flash`.
On c25 its six passes took about 2 h 50 one at a time, 60 of 60 records served
by the requested model; one stream ended without a `finish_reason` (a
transport cut, `status_code` 0), so that pass was replayed whole. The model is
also the fleet's haiku fallback: its plan is shared, so judge it serially and
stop at the first refusal burst. It credits far more surplus than the other
families (226 items on c25, against 144 for `z2` and 77 for `l6`), so its
condition-2 reading needs a cycle judged by `mf` on each side.

A streamed call's usage can arrive incomplete — on 08/12 its usage object
carried `prompt_tokens: 0`. The pass then records `judge_cost: None` and
`usage_incomplete` on the row, the table's header names the documents per
case, and the judge's total line says how many documents it leaves out
(#3946). Read that line with its count: the figure covers the measured
documents only. A judge the price table does not know (`gc@glm-5.4` had no
row) is named as unpriced on that same line, and a pass where nothing was
measured prints no figure at all instead of `0.0000 $` (#3950).

The sampling pins (`LLM_ANTHROPIC_THINKING` and the rest) are read from the
compared tag before the pipeline's first paid call (#3851): a cycle whose
acts were sampled under another regime is refused, naming the pin. Declare
the change with `--declare-act-pin-change <PIN>` (repeatable) when the
change is intended — the condition-2 counter then starts a new series
instead of chaining the compared tag's reading.

The **analysis** regime is compared too (#3907 ask 3). A replay tag re-ran
the acts only: its analysis ran under its **source tag**, read from the
replay's `pipeline.json` (`source_cycle`) and, for a plain cycle, from its
own signatures' manifest. A certain difference stops the cycle the same way,
and declaring it opens a new series. The acts are compared **effectively** —
the thinking pin applied to each act phase through its scope — so giving a
cycle the act scope (`LLM_ANTHROPIC_THINKING_PHASES=act1_framing,…`) is not
read as a change to its acts against a tag that pinned them run-wide; what
the acts do is unchanged, and the analysis is what the scope protects.

**Where the thinking pin applies (#3907).** `LLM_ANTHROPIC_THINKING=disabled`
was measured on the acts (R1224, #3658): under the default, Act II spends its
cap on hidden reasoning. It was never measured on the analysis phases. Run
wide, it reached the extraction, which then classified the panel's header
document as non-argumentative in 0 draws of 12, against 6 of 6 at the default
(c24: a severe defect under both judge families). A full pipeline therefore sets the
scope with the pin:
`LLM_ANTHROPIC_THINKING_PHASES=act1_framing,act2_narrative,act3_conclusion`.
The listed phases run under the pin; every other call runs at the endpoint
default. A scope without the pin is refused at the first call. Moving the
analysis phases under the pin is a series decision, taken on a paired
measurement, never by a launcher's environment.

**A route that substitutes models.** A judge served through a route with a
failover cascade (the claudish sidecar) says so in the response header
`x-claudish-failover-notice`, never in the text. The judge script reads it:
the table names the substitution (`Failover : …`), and a model that cannot be
shown to differ from the pipeline's — or from an arm's — **refuses** the
document instead of counting it, so the pass exits 2 and the cycle stops
there instead of paying for the other passes. A notice that names no model is
flagged, never guessed into one. A model of another family than the requested
judge's that answered **without** a notice is counted, as for any third
family, and the header names it: « Servi par une autre famille que celle du
juge » (#3887). On 06/12, `glm-5.3` was answered as `deepseek-flash`. When that line appears,
the pass does not measure the family its label names. That is why a series
judge is declared `strict`: its table says « Juge strict », and every record
another model served, with or without a notice, is refused and named
(« servi(s) par un autre modèle que le juge demandé »).

**An empty answer stopped as `length`** (c24, #3887) is retried once, and the
first attempt rides in the row (`empty_length_retry`). The log line of a cut
names what the record holds — stop reason, empty or not, elapsed time, usage
as reported — and says « cut at N output tokens » only when the record's own
completion count reaches the budget.

## 3. Launch

The same command without `--plan`. It is long: start it in the background and
read `status.jsonl` when it ends — one observer, no polling loop on top.

What the runner does, and where it stops (each stop was paid for once):

| Step | Stops the cycle when |
|---|---|
| reads the panel, the zero-shot arm and the credit | a panel document has no zero-shot answer; the credit left is not above `--min-credit` |
| writer lock of `analysis_kb/` | another pipeline of this clone holds it: nothing is started, the lock file is named |
| the arms of the run, read before the pipeline | a switch differs from its default and was not declared with its reason (`--arm NAME=VALUE "why"`), or the declaration is not the value the seat holds: nothing is started, the switch and the value the seat holds are named (#4379) |
| pipeline on the panel | its exit code is not 0 — no paid judge on a failed batch |
| reads `HEAD` again | it moved during the pipeline |
| harvest into `panel_cycles/<tag>/` | a panel document has no state or signature written during this run (an older file belongs to an earlier cycle) |
| per judge: dry-run | the dry-run fails: the route does not resolve, or an arm is degraded beyond the judge's threshold |
| per judge: passes | a synchronous judge's first pass did not judge the whole panel — the other passes are not paid |
| per judge: consensus | a pass is incomplete — no consensus of fewer passes than planned |
| free tracer on the full consensus of the families that completed, in this invocation or an earlier one | the trace lacks a family the recorded `trace.jsonl` names: the record is kept and this trace is written beside it (#3938) |
| condition-2 reading over the same families | the reading refuses the cycle or holds it (#3543, #3892) |

Exit code 0: the cycle ran whole. 1: it stopped, before any judge or after
them on a held trace or condition-2 reading. 2: a judge family did not
complete. 3: the pipeline was stopped by a configured memory limit; the reason
is recorded in `status.jsonl` and `pipeline.json`.

The optional `--min-available-gb N` stops the pipeline tree after two readings
below N GB at least 60 seconds apart; `--max-commit-gb M` stops it when the
observed tree commit exceeds M GB (Windows only). Both are off by default;
measurements are recorded in `logs/pipeline_memory.csv`. Termination of the
observed tree is best effort.

A panel pipeline writes states, signatures and checkpoints under its unique
`panel_cycles/<tag>/pipeline_runs/run-<unique>/` directory, not under
`analysis_kb`. Finished state/signature pairs are copied into the cycle as
they become available. `--plan` shows `run-<unique>` as a placeholder: the
actual directory is allocated at launch and recorded in `pipeline.json`.

**Resuming.** `--stage judges` re-runs the judges on a harvested cycle and
skips every pass whose stored rows already cover the panel: nothing is paid
twice. `--stage consensus` rebuilds the consensus and the trace and pays
nothing, whatever it finds. An Anthropic batch that was submitted but not
retrieved is resumed by hand with `judge_panel.py --batch-id` (its results
live 29 days), then `--stage consensus`. `--stage pipeline` runs the pipeline
and the harvest alone.

**Resuming a stopped pipeline.** A pipeline that died, failed or was stopped is
continued with the same command plus `--resume`, under the same tag:

```bash
python scripts/panel/run_cycle.py <the cycle's arguments> --stage pipeline --resume
```

It runs only the panel documents the cycle does not hold, in the same draw. A
document is held when its state is in the cycle and its signature says `ok` or
`non_argumentative`; any other one is run again, and the run prints how many it
takes. A plain second launch of an existing tag is still refused.

`--resume` is refused, and nothing is run, when:

- another pipeline of this clone is alive. Every pipeline holds the lock of
  `analysis_kb/.pipeline.lock` from before its first write until its process
  ends, however it ends. The refusal names the file. Let that pipeline finish,
  or stop it yourself: the runner neither waits nor kills;
- the commit, the panel file, an arm switch or the chat route differs from what
  was recorded at the first launch (the refusal names which), or tracked files
  differ from the commit;
- the cycle already holds every panel document, or the tag has no pipeline
  record.

A document cut in the middle by the stop, or run again, was paid and is not in
`computed_spend`; the record says so in `not_in_sum`. When a run was cut before
its end was recorded, the record cannot show that `HEAD` did not move during
it: only its starting commit is known.

A resume never rewrites what an earlier run did. `pipeline.json` is one record
per draw: the identity fixed at the first launch, a `runs` list with one entry
per launch (commit, exit code, why it stopped, the documents it brought), and
the totals. A run whose writer died is closed as `writer gone`. `--stage judges`
refuses a pipeline recorded as failed, for the reasons the full run stops on
(exit code, `HEAD` moved, incomplete harvest); resuming is not a way round
them. A memory stop or a dead writer passes only when the harvest is complete.
A cycle harvested without the runner has no record; the runner says so
(`pipeline_unrecorded` in `status.jsonl`) and the commit of its states is then
whatever the operator wrote down, not something the cycle can prove.

### The arms of a paired run

A paired run changes one thing between its two arms. The switches below do it by the
value of an environment variable, with the same code on both sides:

| Variable | Values | What the arm changes |
|---|---|---|
| `ARGUMENTATION_SKIP_PHASES` | phase names, separated by commas | the named phases are left out of the workflow (#3377) |
| `ARGUMENTATION_RESTS_ON` | `on` / `off` | the per-argument selection follows the recorded « rests on » links (#3511) |
| `ARGUMENTATION_FORMAL_PRIORITY` | `off`, `half_seats`, `every_target`, `pillars` | which units take the formal lenses' seats (#3903, #4064) |
| `ARGUMENTATION_WIDENET_OCCURRENCES` | `off`, `per_quote` | the fallacy descent opens one branch per passage instead of one per taxonomy node (#4066) |
| `ARGUMENTATION_UNIT_CUT` | `markers`, `blocks` | where the whole-text units start and end: at a connective's match, or at a paragraph, a turn, or a sentence that stands on its own (#4093) |
| `ARGUMENTATION_CARRYING_FALLACIES` | `off`, `on` | Acts II and III receive which passages carrying a fallacy of the speaker state a central claim, with the claim named (#4079) |
| `ARGUMENTATION_BUDGET_PRIORITY` | `off`, `central_claims` | at every budgeted selection, the passages stating the central claims take their seats first, at the same budget (#4081) |
| `ARGUMENTATION_BLIND_SPOT_CHECK` | `withdraw` (unset), `named`, `off` | what the historian and the strategist list as left out is searched for in the whole document before Act III prints it; a thing the document speaks of is taken off the list (#3748). `named` also asks, in one more call, whether the document names the actor of each thing still listed, and writes it on the record; no act reads it |
| `ARGUMENTATION_OPENING_CHECK` | `withdraw` (unset), `off` | a sentence of an act that places something at the opening is confronted with the first tenth of the document; when it sits elsewhere, « opens on » becomes « presents » (#4090) |
| `ARGUMENTATION_SPEAKER_PARTY_CHECK` | `on` (unset), `off` | one call asks the whole document who speaks, which parties it names, and whether a listed name is a character; Act I receives the passages found, instead of calling an unverified speaker what the document states (#3556) |
| `ARGUMENTATION_READ_FIRST` | `off`, `on` | the report opens, before Act I, on at most six passages that act on the audience: a free analysis of the whole document, then a list drawn from it; no act reads it (#4138) |
| `ARGUMENTATION_OBJECTION_AIM` | `on` (unset), `off` | one call per counter-argument asks whom it is aimed at; those that defend the speaker or answer a position the speaker only reports stay on the record, the acts do not receive them and the appendix counts them; when none is left, the map says so (#4176) |
| `ARGUMENTATION_ACT1_VOTE_APPENDIX` | `on` (unset), `off` | the voting rules, the ballots, the pivots and the count of discarded moves leave the prompt of Act I and go to the folded appendix; `off` keeps the former prompt (#4160) |
| `ARGUMENTATION_WRITERS_DOCUMENT_ONLY` | `off`, `on` | the writers of Acts II and III receive only what says something about the document: our own pass/fail checks, the « consistent » verdicts, the coverage of our instruments, the vote and the counts of what the run left aside no longer reach them (#4322). The evidence record, the method note and the appendix are unchanged |
| `ARGUMENTATION_DOCUMENT_REPLY` | `off`, `on` | one call per objection asks whether the document replies to each of the six best-scored ones; Acts II and III receive « something in the text replies » with its quote, or « no reply in the text » (#4176) |
| `ARGUMENTATION_ARGUMENT_MAP` | `on` (unset), `off` | a run that renders the report reads an argument map of the document on the pipeline's own route and prints it before Act I (#4203). **A panel cycle reads it too** (item 329): the batch takes the reading after the document's time limit, on the same route (`read_argument_map`), with that limit for itself, keeps it beside the state (`<run>/readings/<doc>.json`), and the judged text carries the card before Act I. Whatever the reading does changes nothing to the analysis's outcome: the signature's `argument_map` block says `completed`, `failed` (with its cause) or `not_read` (#4257). `off` keeps the report of the day, byte for byte, and the batch reads nothing. To replay recorded readings on their own, `scripts/panel/map_replay_4222.py` still does it |

Unset selects the default shown where specified, and today's behaviour otherwise.
An unknown value or phase name stops
the run
at setup, before any call. Each switch is read once per run, and the state names
the arm that ran (`phases_left_out`, `rests_on_armed`, `formal_priority_armed`,
`widenet_occurrences_armed`, `unit_cut_armed`, `carrying_fallacies_armed`,
`budget_priority_armed`, `blind_spot_check_armed`, `acts_read_armed`,
`opening_check_armed`, `speaker_party_check_armed`, `read_first_armed`,
`document_reply_armed`): read it
before comparing two draws. The argument map is the exception: the state does not
name it, the run's result does (`argument_map_status`). The unit cut changes every unit, so its two arms share no record: compare
the panel's figures, never one unit with another.

Set an arm in the launcher of that run, on that run's command, never in the
seat's `.env`: the loader would arm every later cycle of the seat, and the
series would change without a line saying so.

**Before the first call: the arms the seat carries (#4379).** The cycle reads
every switch of the table above through the code that reads it: once with the
variable absent (the default) and once in the environment the run will have (the
value). It then prints one line per switch whose value differs from its default
— `arm: NAME=value (default: D) — why` — and records the same list in
`pipeline.json`, under `arms`.

A switch that differs needs a reason, given on the command line of the run:

```
--arm ARGUMENTATION_BLIND_SPOT_CHECK=off "the historian's list is withdrawn, as in c29a"
```

Without such a reason the cycle stops before its first call and names the
switch, the value it holds and the default it departs from. A switch left at
its default needs none; declaring one that is already at its default is
refused, because the declaration would not be the one running. The declared
value must also be the value the seat holds: the run reads the seat's
environment, so a declaration that differs from it would be a lie about what
ran. The check reads the switches the same way the pipeline reads them — the
default is what that code answers with the variable absent — so a switch whose
default changes in the code changes this table with it.

## 4. Read the cycle

- The native-failure watch: `pipeline.json` carries `native_watch` — the
  per-family signature counts read from `pipeline.log` (or the absence
  named), and a count that meets a trigger is printed at the end of the
  cycle with its issue number. Signatures, triggers and the grep of each
  family: [NATIVE_FAILURES_WATCH.md](NATIVE_FAILURES_WATCH.md) (#3540).
- `panel_cycles/<tag>/pipeline.json` — the commit the states were produced
  at. This is the commit a cycle's verdict is about.
- `panel_cycles/<tag>/cycle.json` — the last invocation **that ran a paid
  step** (the pipeline or a judge pass): its command and its
  own `HEAD`, the exit code of every step, the credit before and after, the
  cycle's spend and the two provider deltas it is made of, and the pipeline
  record again under `pipeline`. After a
  resume the two commits differ, and the one that counts is the pipeline's.
  An unread credit is reported as unread, not as zero. Its `paid_steps` names
  the steps that spent.
  - `pipeline.computed_spend` (also in `pipeline.json` and the `pipeline`
    event) sums the harvested states' token costs from the price table, not a
    provider bill. `states_summed`, `states_expected`, `states_without_cost`,
    `unpriced_calls` and `unverified_price_calls` name its scope and limits;
    an absent state cost makes `computed_spent_usd` null. Unpriced calls mean
    the sum excludes those calls even when every state contributed. For an
    older record without the block, `current_states_computed_spend` reports
    current files separately, with attribution to the historical pipeline
    explicitly unverified; a free re-consolidation writes `cycle_free.json`.
    `judge_spend.stored_records_cost_usd` sums surviving judge rows only when
    all are priced. Overwritten attempts are absent, so actual judge spend
    remains `unmeasured`, not zero, even when all surviving rows are priced.
    `judge_attempts` and `judge_spend.attempts_by_family` report calls, kept
    rows, refusals by kind, and served calls before the limit refusal that
    closes each invocation's window, when every pass has a complete, finalized
    synchronous attempt journal. A usage limit always closes the window; a
    rate-limit 429 closes it only after a served call, since before one it
    says the window has not opened, and only when the judge did not wait and
    call again. `limit_reached` says which windows were
    closed by a refusal: for the others the count is a lower bound. Missing, interrupted, pre-journal and batch histories
    remain `unmeasured`. These call counts are not a provider bill. One writer
    at a time is required for each pass directory.
  - The provider credit reading `openrouter_spent` is the fall of the provider's
    `limit_remaining` over the cycle, and `openrouter_spent_field` says which
    field it reads. The change of each provider field is recorded under its
    own name — `openrouter_usage_delta` (the `usage` counter) and
    `openrouter_limit_remaining_delta` (the `limit_remaining` credit, signed:
    negative when the credit fell). The two counters are not two views of one
    budget, and they do not always agree: on the cycles of November 2026 the
    credit fell by about 10 USD while `usage` moved by a fraction of that, and
    on one paid run `usage` did not move at all.
  - `openrouter_spent_disagreement` says when the two figures differ by more
    than the margin in `openrouter_spent_disagreement_margin` (a quarter of
    the larger figure, and never less than five cents). It is `null` when one
    of the two figures is unread.
  - The three raw readings — before the pipeline, after it, and at the end —
    are in `credit_before`, `credit_after_pipeline` and `credit_after`, so the
    spend of each step is derivable. Each of them is also an event of the
    same name in `status.jsonl`, so it survives a later free re-consolidation
    of the cycle.
- `panel_cycles/<tag>/cycle_free.json` — the record of the last invocation
  that ran **no** paid step (`--stage consensus`, a resume whose passes are
  all stored, a cycle stopped before its first step): the same shape as
  `cycle.json`, written beside it, never over it (#3611). Once a cycle has
  been re-consolidated the paid spend therefore still reads from
  `cycle.json` — the re-consolidation touched only `cycle_free.json` — and
  the raw readings of every invocation, paid or free, read from the
  `credit_before` / `credit_after_pipeline` / `credit_after` events in
  `status.jsonl`.
- `judge_panel_3375_<tag>_<judge>_cons<k>/TABLE.md` — the verdict table of one
  family. `STABILITY.md` beside it compares the items kept with the previous
  cycle's.
- `panel_cycles/<tag>/condition2.json` — the cycle's own reading of the
  condition-2 counter (#3543): both roles' consensus directories compared,
  the verdict per family, the counter chained from the previous cycle's
  `condition2.json` (`--new-series` declares the first cycle of a series).
  The runner writes it after the consensus steps, then two classes of exit
  stop the cycle stopped-loud — never a green finish over an unread
  counter:
  - **rc 1 — a provenance refusal**: reused consensus directories, a series
    break, a foreign counter, an unreadable META.
  - **rc 3 — a held reading** (the runner passes `--refuse-holds`): the
    provenance does not hold — a role's judge families not two distinct
    recorded ones, an execution binding unproven or different, the judged
    pipeline run unproven (no `pipeline_run` record — the c2-c21 shape) or
    the same run in both roles. A hold is a diagnosis, not an error: run
    standalone without the flag, the same reading exits 0.
  One consequence, by construction: the first cycle compared with c21
  (whose META carry no `pipeline_run` record) stops loud with rc 3 — that
  stop is the expected signal that the pair cannot be read officially, not
  a defect; the reading itself stays diagnostic in `condition2.json` and
  the log's `hold:` lines.
- `logs/severe_rate.log` compares the recorded passes after condition 2 (#4072).
  It averages losses and surplus per valid record within each paired document,
  then across documents; unreadable records are counted separately, not as zero.
  The exact two-sided paired sign-flip test is diagnostic and does not change
  condition 2 or its counter. A family with fewer than two pass directories on
  either side is refused. Reproduce with `python scripts/panel/severe_rate.py
  --results-root <results> --before <tag> --after <tag> --judge <family>`;
  repeat `--judge` for each family. Surplus counts all S1–S5 items, not just
  the S1–S3 that determine the state. The output names unpaired documents,
  per-document pass coverage and recorded degraded or truncated arms; these
  rows remain included to reproduce the historical tables. A partial pairing
  or degraded arm limits the interpretation. The reader does not itself verify
  provenance or independence: consult condition 2 and the recorded pass metadata.
  More than 20 paired documents is refused rather than enumerating an unbounded
  exact test.
  For c27b versus c28, say “fewer severe losses” only if both l6 and the
  second family decrease and at least one paired test has p ≤ 0.05; otherwise
  say “no measured change”. This rule was written before c28.
- An Anthropic judge's cost is in its pass tables (`judge_cost` per row); it
  is not on the OpenRouter key.

The cycle's report (the coordinator's `DONE`) carries the verdict table per
family and the count for condition 2 of the exhaustion rule: two consecutive
cycles without the pipeline-versus-zero-shot verdict progressing. The count
reads from `condition2.json` (`counter_after`).

Read the renders too. A table is a report about the output; the mandate is the
output (`docs/guides/RENDER_REPRODUCIBILITY.md`).

## 5. From the verdict to defect classes

All of this is free except the last two commands, and all of it reads the
recorded cycle: no pipeline run.

**Where each item was lost.** The runner already wrote it:

```bash
python scripts/panel/trace_items.py --states-dir $R/panel_cycles/<tag>/states \
    --consensus-dir $R/judge_panel_3375_<tag>_g_cons6 $R/judge_panel_3375_<tag>_s_cons6 \
    --out $R/panel_cycles/<tag>/trace.jsonl
```

Name every family of the cycle in `--consensus-dir`: one family alone gives a
narrower trace, which is written beside the recorded one and leaves the
command at exit 0. The runner adds `--refuse-holds`, which makes that case
stop the cycle (#3938).

For an observation the judge says the analysis misses (M1), the stage is the
first hop that fails: the quote is not found in the document (`unlocated`);
no reading names the passage and no unit covers it (`not_named_no_unit`); the
first reading names it but no unit covers it (`named_no_unit`); a unit covers
it but the per-argument pass did not examine it (`unit_not_examined`); it was
examined and nothing was retained (`examined_no_finding`); a finding exists
and no act renders it (`found_not_rendered`); an act carries the passage and
the judge still raised it (`rendered_judge_disagrees`). For a claim the
document contradicts (M2), the stage names the acts that carry it.

**Which lens each credit came from** — the gain side (#3883). The judge's
surplus codes are lens-typed (S1 formal, S2 Dung, S3 convergence of named
methods, S4 declared coverage, S5 virtue). Read every pass, not only the
consensus: a lens credited in 3 of 6 passes is the signal the consensus erases.

```bash
python scripts/panel/credit_items.py --states-dir $R/panel_cycles/<tag>/states \
    --pass-dir $R/judge_panel_3375_<tag>_<family>_p{1,2,3,4,5,6} \
    --out $R/panel_cycles/<tag>/credit.jsonl \
    --ledger argumentation_analysis/evaluation/lens_credit_ledger.json --tag <tag>
```

`--pass-dir` takes the passes of both families in one run, or one family per
run: the ledger keeps the tag's other family either way.

That command files a new cycle. After a change of the reader itself, refile
every block with `scripts/panel/regenerate_credit_ledger.py` instead: the
passes of c23b, c24 and c25 were re-verified under #3968, and a plain run on
the original directories loses up to a fifth of their items. A new cycle takes
one line in its `RUNS`; a block without a line turns
`test_regenerate_credit_ledger_3883.py` red.

A lens that is present, discriminates, is printed in the judged text and is
credited by no pass is **latent**: its finding reaches the reader in a form the
judge does not credit. That is an orchestration defect (#3882), not a lens one.
A lens that is latent under both families is not one judge's blind spot.

**What filing a cycle changes in a report.** Little, and it is worth a check before
the next draw. `credit_routes` gives a route to every lens, but a route is read in
two places only: a "consistent" finding of the three logics (propositional, first
order, modal) leaves the findings when its lens has no credit, and a passage enters
the named convergence only through lenses that discriminate, credited or not. Read
on the ten c29a states: the tables of c28b, c29a and c29b give the same Act II
evidence, although five routes of 22 differ between c28b and either of the others;
with every credit set to zero, nine documents of ten change. A credit is also not always a
credit for the finding: the 12 credits of the SETAF lens on c29b are all S4, for the
sentence that says it found no attack.

**Could a lens have answered otherwise?** (#3883) Before reading a lens's
credits, check that its line can differ from one document to the next:

```bash
python scripts/panel/lens_answers.py \
    --states-dir $R/panel_cycles/<tag1>/states $R/panel_cycles/<tag2>/states \
    [--skeletons $R/lens_answers_<tags>.json]
```

A row marked `fixed` handed every document the same line once the documents' own
words are removed: the line adds only what it quotes.

**Would a change to the selection examine more of them?** Check out the
change, then:

```bash
python scripts/panel/replay_selection.py --states-dir $R/panel_cycles/<tag>/states \
    --passages-from $R/judge_panel_3375_<tag>_g_p[1-6] --min-chars 6016 \
    [--budget 45 60] [--moves-dir <draws>/d1 <draws>/d2 <draws>/d3]
```

`today` is what the checked-out code would select on the recorded states; the
other columns force a budget or replace the first reading's moves.
`--min-chars 6016` keeps the documents longer than one extraction call
(`WHOLE_TEXT_CALL_CAPACITY` in `core/reading_window.py`): the only ones where
a budget rations.

**Does the recorded first reading name them?**

```bash
python scripts/panel/first_reading_draws.py calibrate \
    --states-dir $R/panel_cycles/<tag>/states \
    --passages-from $R/judge_panel_3375_<tag>_g_p[1-6] --min-chars 6016
```

Three rules decide whether one of these counts means anything. Each has cost a
paid cycle or a wrong conclusion; the incidents are in
[`MEASUREMENT_DISCIPLINE.md`](MEASUREMENT_DISCIPLINE.md).

1. **Fidelity.** A replay is a measure only where it reproduces the recorded
   selection: same unit ids, same population size. Each line says which
   population did (`production`, `merged_only` for a state recorded before
   #3518), `no_record`, or `unfaithful`. On an `unfaithful` document nothing
   is a measure, and `replay_selection.py` exits 2.
2. **The random control.** "X of Y passages examined" is read against the same
   passages redrawn elsewhere in the text. Two controls, printed under their
   own names: `random-side` redraws each passage **on its side of the
   record** — the passages a cycle's own judge raises are the ones that
   cycle missed, so drawn anywhere some would land where the run did examine,
   and a real gain would read as chance; `random-anywhere` draws it anywhere
   in the text. Measured on cycle 6 at budget 45, on the 33 passages with an
   unexamined unit: 12 examined, against 12.3 drawn anywhere and 7.7 drawn
   where the run had not examined. `random-side` is the control of a CHANGE:
   on the recorded selection, or on `today` with unchanged code, it gives
   back the count by construction and the line prints `random-side = count,
   unchanged selection`; the chance control there is the passage drawn
   anywhere. The reading's control (`first_reading_draws.py`) redraws the
   anchors and is not matched this way. Either way, confirm a change on the
   passages of the next cycle.
3. **Three draws.** A step with a model call upstream is read on three draws
   or more: minimum, mean, spread. One draw that passes a bar shows the bar
   can be passed once.

**Paid, optional.** A stronger model sorts the traced items into defect
classes (under 1 $; `--dry-run` first prints the estimate):

```bash
python scripts/panel/classify_items.py --states-dir $R/panel_cycles/<tag>/states \
    --trace $R/panel_cycles/<tag>/trace.jsonl \
    --out $R/panel_cycles/<tag>/classes.json --dry-run
```

and the first reading is redrawn live on the checked-out code (one call per
document and per draw; the draws feed `replay_selection.py --moves-dir`):

```bash
python scripts/panel/first_reading_draws.py paid --draws 3 \
    --states-dir $R/panel_cycles/<tag>/states \
    --passages-from $R/judge_panel_3375_<tag>_g_p[1-6] --min-chars 6016 \
    --out-dir $R/panel_cycles/<tag>/first_reading_draws
```

The tracer's stage is the measure; the model's class is a reading of it.
`RENDERED_UNSEEN` and `JUDGE_WRONG` are not pipeline defects and open no
issue.

### One label, one document (#3910)

« `d<N>` » is a document's **panel position** — its line in
`panel_v1/panel.txt`, the convention the verdict tables are written in. Every
free instrument that prints a `d<N>` label takes it from one father,
`_common.doc_labels`, and accepts `--panel-file`; when the states directory
belongs to a cycle, the cycle's own panel is the default (`cycle.json`
records `panel_file`). Each of them prints a `labels:` line that says which
order its labels follow and names the panel file they come from — under
another panel the same `d<N>` is another document.

- **No panel** (none given, none recorded, or the recorded one is absent on
  the seat): the labels are `s<N>`, sorted state-file order. The two orders
  differ on the current panel, and an `s<N>` is never read as a panel
  position. A document the panel does not list keeps the `s<N>` form.
- **A panel file that cannot be read** — missing, or holding no id — is
  named and refuses the run (exit `2`): file-order labels under a panel that
  was asked for would put another document behind the same label.
- **Several states directories**: an instrument either reads them into one
  list — a second reading of a document is then `s<N>` — or labels each
  directory on its own behind its own header line (`== <path>`, `--- <path>`
  or `=== <name>`). The instrument's row in
  [`RENDER_REPRODUCIBILITY.md`](RENDER_REPRODUCIBILITY.md) says which.

`tests/unit/scripts/panel/test_panel_labels_3910.py` censuses the
instruments that build a `d<N>` of their own: a new one reddens until it
takes the father's label or is exempted with its reason.

## 6. From classes to the next batch

One issue per class, never one per item, with the class's count and stage in
the body and opaque ids only. Sort by severity; a worker takes several per
cycle. An issue whose whole contract runs on a keyless clone gets the label
`seat-free` ([`AGENTS.md`](../../AGENTS.md)) and follows
`.github/ISSUE_TEMPLATE/dispatchable.md`; any other issue names the seat it
needs.

A fix is measured free before it is measured paid: replay the recorded states
through the fix (§5) and state the control. The next cycle is launched when
the criterion of §2 holds again.

## Closing counts — recorded-state preparation

The commands below are **offline replays or reading populations, not closure
verdicts**. Run with the recorded states and the matching panel file; do not
replace a human classification with a keyword count. For the private reading
population, supply the directory of recorded judged texts as well:

```bash
python -I scripts/panel/closing_reading_population_401.py <states-dir> \
  --renders <judged-text-dir> --panel-file <panel.txt> \
  --out argumentation_analysis/evaluation/results/<new-reading-file>.json
```

The exporter writes a **new** private file, including the complete source,
recorded acts and judged text. It refuses to overwrite an existing file or to
write outside the gitignored results tree. Sentences are reading aids: headings
and segmentation can matter, so read the complete text too. If a render is
missing, the exporter refuses the run. `s<N>` is sorted file order, **not** a
panel position; use `--panel-file` for `d<N>`. No classification is automatic.

| Issue | Closing bar and recorded-state route |
| --- | --- |
| #4138 | Closing bar: within 10 percentage points of same-model zero-shot on 12 selected passages across seven documents, or measured architectural impossibility. The separate post-wiring intermediate bar is at least 60% warned on eight passages from four long documents, with no loss on short documents. Read the full report against the private reference list, then run `python -I scripts/panel/closing_passages_4138.py <reference.json> <private-population.json> <reading.json>`: the reading contains an `answers` list with `id`, `label` (`NAMED`, `SCENE`, `ABSENT`) and a verbatim report `quote` (empty for `ABSENT`). The command checks completeness and evidence, not the human's classification. |
| #4224 | The issue's recorded-state bar is no belief-revision line in either the Act III prompt or synthesis briefing on the 20 c28a/c29a states, while the appendix retains the record; a linked-unit positive control and byte comparison of the other prompt content are also required. The coordinator's next-cycle sentence count is separate. Manually classify full judged reports from the private export for that count: the exporter does not replay the prompts, and an unavailable keyless replay is not a zero. |
| #4271 | Zero English findings or printed internal argument identifiers; manually read the findings and the full judged text, distinguishing prose from annexes. `python -I scripts/panel/closing_identifiers_4271.py <private-population.json>` counts literal `arg_N` in acts and reports, including positions before and after the first pipeline-notes heading; absent acts and headings are reported separately. Numbered anchors in the notes are intentional (#3393); count identifiers before the heading for the closing bar. It does not reconstruct the map or classify language, and text after a heading is not automatically classified as a note. |
| #4301 step 1 | Zero sentences claiming a modal verdict without a modal formula; manually read the complete judged reports against the main-phase modal results. Save an `answers` list of `doc` and exact `quote` in a private reading, then run `python -I scripts/panel/closing_modal_reading_4301.py <private-population.json> <reading.json>`. It checks quoted evidence and duplicates, then counts sentences separately for no recorded main-phase result, a result with an operator, and results without operators. An operator-bearing result is not this defect; the command cannot establish that the human found or classified every sentence. Coverage-review translations and the separate modal-pair study are not this count. |
| #4309 | Every contest told by the arbitration note carries definitions for both faults, once per name per note. Run `python -I scripts/panel/arbitration_definitions_4309.py <states-dir>`: it replays both current note forms, checks each resolved lookup against the rendered note, counts unresolved names and reports character growth against the same note with definitions suppressed. Omitted contests and the next-draw human reading remain separate; this is not the historical prompt. |
| #4288 | Zero printed external-fact objections not declared as such; manually compare the objections with the source passage, retaining a borderline class. The passage-swap control is separate. |
| #3544 | `python scripts/panel/bipolar_attacks_census_3544.py <states-dir> --panel-file <panel.txt>`; compare the number of documents with an attack reaching the solver to the issue's threshold, and report fidelity flags. |
| #3560 | Act II movements and coverage-review items must each be treated or included in an explicit drop count; Act III needs a stated rule for its finding populations. `python -I scripts/panel/closing_contract_motifs_3560.py <states-dir>` aggregates recorded producer motifs and the coverage partition where measurement was unproven; no motif is not proof of a pass. `python scripts/panel/act3_uncounted_findings_census.py <states-dir> --panel-file <panel.txt>` replays writer-uncounted findings, not faithful rendering or the Act II contract. Read the recorded prose and counts separately. |

A missing selected population, render, or recorded field is **not zero**.
The human-reading rows still require a classified reading and an issue-specific
count; the exporter alone does not close them.

## 7. Privacy

- Every instrument refuses to write where git would track the file.
- stdout carries counts and the ids the script was given; quotes go to the
  gitignored outputs only.
- On GitHub (commits, PR and issue text): opaque ids, counts, classes. Scan
  before pushing: `python scripts/security/scan_indexed_surfaces.py --commits <range>`.
- Private RooSync dashboards and messages may name documents.
