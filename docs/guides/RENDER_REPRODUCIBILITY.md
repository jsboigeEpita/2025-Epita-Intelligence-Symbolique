# Render reproducibility — the metric mandate's convention (#2353)

The user's metric mandate: **the final judge is the perception of the text** —
read the output, never a report about the output. A PR satisfies it by showing
a real render. This page is the one place where the convention for doing so is
written.

## The rule

**A PR that invokes the metric mandate cites the command that reproduces its
render, not only the result.** A render without a reproducible command does not
count as satisfying the mandate: from any other seat it can only be believed,
which is exactly the "report about the output" the mandate rules out.

Concretely:

1. **The producer is tracked; its output is not.** The script that produces the
   render lives under `scripts/`. What it writes lives under
   `argumentation_analysis/evaluation/results/` (gitignored — dataset privacy
   rule 3). The two rules coexist: the *producer* is what gets shared, never
   the output. A producer must refuse to write to a path git would track.
2. **Every render opens with a provenance header**: resolved route, effective
   model, corpus label (opaque), HEAD sha and dirty flag, the exact command,
   LLM request counts, SDK versions — and the **shape of the units** the
   render judged (word counts, never text). Two renders from two seats are
   comparable only through it; without it, the gap between them cannot be
   interpreted. Measured (#2353): three renders of one document on one seat
   judged units of 1–25 words, and whether 7 of 9 quality virtues were even
   applicable swung with it (#2403).
3. **Reproduction compares a property, not decimals.** LLM output fluctuates.
   What a second seat must find again is the *qualitative* property the PR
   reported (e.g. "units become discernible", "a virtue stops being uniformly
   null"), stated so that it can fail. **One render is not a reproduction**
   when an LLM step sits upstream of the measured one: run it several times
   and report each, or the property describes a session, not the code.
   Count absence apart from zero: a virtue "null" on 1 scored unit and not
   applicable on 6 is not "null on 7".
4. **Use the producer that measures the claimed object.** A neighbouring
   harness with a similar name often measures something else (FB-29 calls the
   agentic detectors directly; it does not measure what the production phase
   builds). Check what an instrument measures before citing it.

## Producers in the tree

| Render | Producer | Path exercised |
|---|---|---|
| Quality phase, wired vs lexical, per unit | `scripts/analysis/render_quality_phase.py --doc B` | `setup_registry → find_for_capability → invoke` for `fact_extraction` then `argument_quality`; the lexical arm is the phase's own named degraded path on the same units |
| Zero-shot arm, one call per document, full text | `scripts/dataset/run_zeroshot_arm.py --max-chars 0 --timeout 600` | `expand_corpus` (same population as the corpus batch) → `resolve_chat_endpoint` (canonical resolver, no raw env read) → a single no-tools chat call; the answer is kept verbatim under the gitignored results tree with a provenance header per file (#2841) |
| Reading folder, the campaign's artifacts as one human-readable tree | `scripts/dataset/render_campaign_reading_folder.py` | the #2841 campaign's local artifacts only (stripped signatures + full state dumps + zero-shot records) assembled into `evaluation/results/campaign_2841_lecture/` — no network, no re-run; per-doc costs recomputed from measured tokens through the #3095 table; refuses any output path outside the gitignored results tree (#2841) |
| Panel verdict table, one judge family | `scripts/dataset/judge_panel.py` (passes, then `--consensus`) | the pipeline's render and the zero-shot answer of each panel document, judged blind by a model of another family; a row per document, `META.json`, `TABLE.md`, and `STABILITY.md` against the previous cycle (#3375) |
| One panel cycle, end to end | `scripts/panel/run_cycle.py --tag <cycle> … --plan`, then without `--plan` | pipeline on the panel → harvest → per judge: dry-run, passes, consensus → tracer; `pipeline.json` holds the commit the states were produced at, `cycle.json` the invocation and the spend read on the key (#3374, [`PANEL_CYCLE_RUNBOOK.md`](PANEL_CYCLE_RUNBOOK.md)) |
| Where the pipeline lost each item a judge raised | `scripts/panel/trace_items.py` | the recorded states and the consensus rows only — no model call; the stage is the first hop that fails, from the quote's location to the rendered act |
| Which lens produced each surplus a judge credited, and which lens outputs no pass credits | `scripts/panel/credit_items.py --states-dir <cycle>/states --pass-dir <the judge's pass directories> --out <cycle>/credit.jsonl --ledger argumentation_analysis/evaluation/lens_credit_ledger.json --tag <cycle>` (free) | the recorded states, the cycle's signatures and every judge PASS row (not the consensus) — no model call; the judged text is rebuilt by the judge's own producer (`arm_text_from_state`); each lens's verdict is read by a closed rule (`discriminates`, `consistent_only`, `undecided`, `unread`, `absent`); the jsonl with quotes stays gitignored, the ledger carries counts per lens and family and refuses a document id (#3883, Epic #3882) |
| What a selection change would examine, on recorded states | `scripts/panel/replay_selection.py` | `orchestration/selection.py` and the budgets of `core/reading_window.py`, as the checked-out code computes them; each line states whether the replay reproduced the recorded selection, and the same passages redrawn at random stand beside every count |
| What the first reading names, recorded or redrawn | `scripts/panel/first_reading_draws.py calibrate` (free) · `paid --draws 3` | `agents/core/reading.py`: the recorded moves, or `build_first_reading` called again on the checked-out code, one call per document and per draw |
| How many passage pairs the cross-passage check had to oppose, on recorded states | `scripts/panel/cross_passage_candidates_3488.py <cycle>/states` (free) | `agents/core/reading/cross_passage.py`: `_slot_entries`, `_positioned_pairs`, `_plan_batches` and `_cross_batch_not_decided` re-run on the recorded defining moves — no model call, no network, no JVM; per document the carrier slots, the candidate pairs, the translation lots and the pairs split across two lots, with the recorded count beside the recomputed one (`absent` / `unknown` / `yes` or `no`) so a replay cannot silently drift; counts and a position label (`d<N>`) only, and exit `2` when no state was loaded (#3488 item 113) |
| Whether a formal finding the Act III writer did not count reaches the render | `scripts/panel/act3_uncounted_section_replay.py <cycle>/states` (free) | the recorded states only — the render contract and the §4 readability gate applied again to each recorded act, with the evidence its own state carries; no model call, no network, no JVM (measured: the import starts no JVM); counts, the repository's frame labels and gate bands only, a document labelled by its position (`d<N>`), and exit `2` when no act was loaded. Per act: whether the recorded act is the one the reader received, the findings the section carries and the ones the gate refuses, the statements standing in the act before and after, the gate verdict before and after, and the annex that closes the document — how many refused findings it prints, how many stand there without a surface, and whether a note of the act points at it. It does **not** measure whether a prose treats a finding (#3560 items 103 and 108) |
| Defect classes of the traced items | `scripts/panel/classify_items.py` (`--dry-run` prints the estimate) | one call per document to a stronger model over the tracer's output; the class is a reading of the stage, never a replacement for it |
| Whether a recorded state reproduces the render, before an act replay | `scripts/panel/act_replay_fidelity.py --cycle-dir <cycle> [--renders-dir <folder>] [--panel-file <panel>]` | the recorded states and signatures only — no model call, no network, no JVM: every state and signature field perturbed in memory against the inputs read off the producers' source, the judge, fiche and replay constructions compared byte for byte, three negative controls, every digest recomputed in a child that reads no `.env`; the report opens with its provenance header (#3658 item 46c) |
| Whose move a one-shot detection files, under two asks | `scripts/panel/move_author_probe.py plan --states-dir <cycle>/states --panel-file <panel.txt>` (free) · `paid … --confirm-spend` | each arm is the `argumentation_analysis` package of one revision, read with `git archive` and imported in a child: its own `FallacyWorkflowPlugin.run_guided_analysis(use_one_shot=True)` on the recorded units whose walk stored `reported` against a unit stated `speaker`, statements and document frame rebuilt by the arm's production wrappers; the plan prices the calls and refuses the bound, a seat without the route and two arms asking the same words; `report.json` opens with its provenance (#3747 item 59b) |
| The formal findings the Act III writer did not count, and what carrying them would cost | `scripts/panel/act3_uncounted_findings_census.py <cycle>/states` (free) | the recorded states only — `build_act3_evidence` and the render contract's own reading of the writer's counted sentence; no model call, no network, no JVM; counts and the repository's frame labels only, a document labelled by its position (`d<N>`), and exit `2` when no state was loaded. It reports the findings handed over, the frames the writer left uncounted, the length the act would carry with those statements, and the corpus share of that text. It does **not** measure whether a prose renders a finding: no lexical measure of « rendered » is proven on this channel (64b), so the by-eye reading stays the authority (#3560 item 103) |
| Which DeLP rules rest on units the FOL translator formalised, on recorded states | `scripts/panel/delp_derivation_census.py <cycle>/states` (free) | `orchestration/delp_derivation.py`: the recorded `program`, `program_sources`, `extract` arguments and `formula_sources` only — no model call, no network, no JVM; one derivation per program line (a rule's premises and conclusion share the record's one source list), joined to the units by the argument's own quote, the unit's provenance quote as the stricter control; counts and opaque labels only, and exit `2` when no state was loaded (#3545 item 94b) |
| Whether the Act III prompt states each DeLP rule line's FOL coverage, before and after the projector | `scripts/panel/act3_delp_coverage_replay.py <cycle>/states` (free) | the recorded states only — `build_act3_evidence` and `build_act3_prompt` built twice, once with the projector and once with the collector wrapped to drop it, so the salience ranking is recomputed in both worlds; no model call, no network, no JVM; per document the rule lines stated before and after and the prompt's growth in characters, a document labelled by its position (`d<N>`), and exit `2` when no state was loaded. It measures what the prompt carries, not what the writer does with it (#3545 item 109) |
| Which passages several lenses see at once, and what the act carries about them, before and after | `scripts/panel/lens_convergence_replay.py <cycle>/states` (free) | the recorded states only — `build_act2_evidence` and `build_act2_prompt` on the checked-out code, the credit ledger (Track A, #3885) read for the routes, and the recorded Act II prose read with the credit tracer's own stems (`scripts/panel/credit_items.py`); no model call, no network, no JVM; per document the convergent passages (the unit, the lenses, the figure, the movement), how many of those lenses the recorded act already named, then the recorded act with the code's sentence grafted on it — where the sentence landed (the beat that designates the passage, else the closing paragraph), the anchor's size in characters and words (never its words), the lenses it names, the readability band before and after, the coverage lines the ledger moved out of the findings, and the prompt's size; a document labelled by its position (`d<N>`), and exit `2` when no state was loaded or none carried a recorded act — a zero is not a measure. It measures the act the code assembles, not what a writer would do under the same prompt (#3884) |
| Which document statements a unit is handed, by the geometry of the pair, on recorded states | `scripts/panel/document_statement_geometry.py <cycle>/states [<cycle>/states …]` (free) | `agents/core/reading/first_reading.py`: `document_statements_for_unit` itself, beside a geometry stated apart — no model call, no network, no JVM; per directory the pairs of every ordinary positioned unit with a recorded concession (adjacent, identity, containing, contained, partial), what the code carries against what an identity exclusion leaves, and on the anchored units (#3518) what the producer would carry if the descent's #3416 reader read them; counts and a position label (`d<N>`) only, the output opens with its provenance, and exit `2` when no state was loaded or none carried a positioned unit — a cycle directory handed over in place of its `states/` directory reads no unit and prints zeros no more (#3875 item 120). It measures what the producer hands over, not what the descent does with it |

Add a row when a new render gains a producer. A render cited in a PR with no
row here is the defect #2353 describes.
