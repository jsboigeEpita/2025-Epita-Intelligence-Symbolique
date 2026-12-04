# North-Star Gap Analysis — Components Not Yet Selectable/Comparable

> Created: 2026-06-03 · Track 13 #922 · READ-ONLY scoping (no application code modified)
> Instance n°1 status: 8 CLI selectors + 4/4 API parity axes merged (R327)

## Methodology

For each candidate, we ground the **consumer** by its **definition** — the settings
field, the context key and the function that reads it — to ensure any future selector
is non-inerte from design (contrat anti-inerte R321b applied at scoping stage). "N/A"
means the consumer exists in pipeline mode but is genuinely unreachable in the target
context — documented honestly, not papered over.

---

## 1. Solver Selectors (LOW effort, HIGH value)

What each selector is read from, on `main` (re-read 12/2026, #3792):

- **1a**: the consumer reads the settings field `modal_solver`. No context key carries it.
- **1b**: `pl_solver` is a settings field, and no module of `argumentation_analysis/` reads it.
- **1c**: `pysat_solver` is a settings field that `PLHandler` reads; the pipeline callable `_invoke_sat` reads the context key `solver` instead.
- **1d**: no settings field, no environment variable and no context read selects a solver.

The settings are fields of `ArgAnalysisSettings` (`argumentation_analysis/core/config.py`), a `BaseSettings` with `env_prefix="ARG_ANALYSIS_"`: `ARG_ANALYSIS_MODAL_SOLVER`, `ARG_ANALYSIS_PL_SOLVER` and `ARG_ANALYSIS_PYSAT_SOLVER` each set their field (measured at runtime). No CLI flag and no API field does: `run_orchestration.py` has `--fol-solver` only, and `CustomWorkflowRequest` has no solver field.

### 1a. Modal Solver (`tweety` vs `spass`)

| Aspect | Detail |
|--------|--------|
| **Consumer** | `_invoke_modal_logic` (`argumentation_analysis/orchestration/invoke_callables.py`) reads the solver from the settings: the `modal_solver` field of the `settings` instance in `argumentation_analysis/core/config.py`. From the context it takes the formulas, the `nl_to_logic` output and `modal_logic_type` — none of them a solver. The `context.get("modal_solver", "tweety")` read this row used to quote is gone from the file |
| **Config enum** | `ModalSolverChoice(TWEETY, SPASS)` in `argumentation_analysis/core/config.py` |
| **Secondary consumer** | `ModalHandler._resolve_active_solver_choice` (`argumentation_analysis/agents/core/logic/modal_handler.py`) — reads `settings.modal_solver` and `settings.modal_prefer_spass_when_available` |
| **CLI** | ❌ No `--modal-solver` flag in `run_orchestration.py` |
| **API** | ❌ No `modal_solver` field in `CustomWorkflowRequest` |
| **Effort** | LOW — the field and its environment variable exist: `ARG_ANALYSIS_MODAL_SOLVER` sets `modal_solver` through the `env_prefix` of `ArgAnalysisSettings`. What is missing is the CLI flag (parallel to `--fol-solver`) and the API Literal field |
| **Risque-inerte** | HALF — a flag that sets only `modal_solver` is half-inert. Pinning TWEETY takes two settings: `modal_solver = TWEETY` **and** `modal_prefer_spass_when_available = False` (the #1339 note in `argumentation_analysis/core/config.py`). With the second left at its `True` default, `_resolve_active_solver_choice` and `_invoke_modal_logic` route TWEETY to SPASS as soon as a vendored SPASS binary is detected, around the pin. The pair governs these two reasoning sites; the external-solver lane, `_invoke_external_modal_solver`, runs SPASS when its service is requested and the binary is present, whatever the settings, and gives the setting back after the call (#1845) |
| **Valeur produit** | HIGH — enables benchmarking Tweety vs SPASS on modal logic tasks |

### 1b. PL Solver (`tweety` vs `pysat`)

| Aspect | Detail |
|--------|--------|
| **Consumer** | None on `main`. `pl_solver` is a field of `ArgAnalysisSettings` (`argumentation_analysis/core/config.py`) that `ARG_ANALYSIS_PL_SOLVER` sets, and no module of `argumentation_analysis/` reads it: its only readers are a line of `scripts/verify_base_provers_live.py` and the asserts of `tests/unit/argumentation_analysis/agents/core/logic/test_sat_handler.py`. The `_invoke_sat` read this row used to quote selects a PySAT solver name (the context key `solver`), not a `PLSolverChoice`. `PLHandler` picks its backend by availability — PySAT when it is importable, Tweety otherwise |
| **Config enum** | `PLSolverChoice(TWEETY, PYSAT)` in `argumentation_analysis/core/config.py` |
| **CLI** | ❌ No `--pl-solver` flag |
| **API** | ❌ No `pl_solver` field |
| **Effort** | LOW |
| **Valeur produit** | MEDIUM — niche, but parity with FOL solver |

### 1c. SAT Solver Variant (`cadical195`/`glucose42`/etc.)

| Aspect | Detail |
|--------|--------|
| **Consumer** | `_invoke_sat` (`argumentation_analysis/orchestration/invoke_callables.py`, `async def _invoke_sat`) reads `context.get("solver", "cadical195")` — the PySAT solver name. No CLI flag or API field writes the key |
| **Config** | `pysat_solver: str = "cadical195"` with 6 options, in `argumentation_analysis/core/config.py`, set by `ARG_ANALYSIS_PYSAT_SOLVER`. `PLHandler` (`argumentation_analysis/agents/core/logic/pl_handler.py`) reads that field; `_invoke_sat` does not — it takes the name from the context |
| **CLI** | ❌ No `--sat-solver` flag |
| **API** | ❌ No selector |
| **Effort** | LOW |
| **Valeur produit** | MEDIUM — solver comparison for SAT-based analysis |

### 1d. ASP/Clingo Solver

| Aspect | Detail |
|--------|--------|
| **Consumer** | `_invoke_asp_reasoning` (`argumentation_analysis/orchestration/invoke_callables.py`, `async def _invoke_asp_reasoning`) (JVM + Python clingo). It takes the program, `max_models` and the Dung phase output from the context; it selects no solver, and no settings field or environment variable exists for one |
| **Registry** | capability `asp_reasoning` in the `tweety_handlers` table (`argumentation_analysis/orchestration/registry_setup.py`) |
| **CLI** | ❌ No `--asp-solver` flag |
| **API** | ❌ No selector |
| **Effort** | LOW |
| **Valeur produit** | LOW — ASP is niche, but completeness |

---

## 2. Workflow Catalog Parity (LOW effort, MEDIUM value)

The `WorkflowBuilder` catalog has **25+ workflows** (`get_workflow_catalog()` in
`argumentation_analysis/orchestration/workflows.py`), but
the API `CustomWorkflowRequest.workflow` field documents only `light/standard/full/auto`.
The field is `str` (not `Literal`), so any catalog name IS accepted at runtime — the gap
is discoverability and documentation.

**Not listed in API `/capabilities` endpoint:**

| Workflow | CLI `--workflow` | API | Consumer (builds in) | Value |
|----------|-----------------|-----|----------------------|-------|
| `spectacular` | ✅ | ✅ (undocumented) | `build_spectacular_workflow()` 20-phase full chain | HIGH — benchmark max config |
| `formal_extended` | ✅ | ✅ (undocumented) | `build_formal_extended_workflow()` 15-phase formal chain | HIGH — formal logic focus |
| `iterative` | ✅ | ✅ (undocumented) | `build_iterative_analysis_workflow()` multi-pass refinement | MEDIUM |
| `quality_gated` | ✅ | ✅ (undocumented) | `build_quality_gated_counter_workflow()` quality threshold gate | MEDIUM |
| `debate_governance` | ✅ | ✅ (undocumented) | `build_debate_governance_loop_workflow()` debate + vote combo | MEDIUM |
| `jtms_dung` | ✅ | ✅ (undocumented) | `build_jtms_dung_loop_workflow()` JTMS + Dung chain | LOW |
| `democratech` | ✅ | ✅ | `build_democratech_workflow()` (`argumentation_analysis/workflows/democratech.py`) deliberation workflow | HIGH |
| `debate_tournament` | ✅ | ✅ | `build_debate_tournament_workflow()` (`argumentation_analysis/workflows/debate_tournament.py`) tournament bracket | MEDIUM |
| `fact_check` | ✅ | ✅ | `build_fact_check_workflow()` (`argumentation_analysis/workflows/fact_check_pipeline.py`) fact verification | MEDIUM |
| `neural_symbolic` | ✅ | ✅ (undocumented) | `build_neural_symbolic_fallacy_workflow()` neural+symbolic | LOW |
| `formal_debate` | ✅ | ✅ (undocumented) | `build_formal_debate_workflow()` (`argumentation_analysis/workflows/formal_debate.py`) formal argumentation | LOW |
| `belief_dynamics` | ✅ | ✅ (undocumented) | `build_belief_dynamics_workflow()` (`argumentation_analysis/workflows/belief_dynamics.py`) belief revision | LOW |
| `argument_strength` | ✅ | ✅ (undocumented) | `build_argument_strength_workflow()` (`argumentation_analysis/workflows/argument_strength.py`) strength scoring | LOW |
| `formal_verification` | ✅ | ✅ (undocumented) | `build_formal_verification_workflow()` (`argumentation_analysis/workflows/formal_verification.py`) verification chain | LOW |
| `comprehensive` | ✅ | ✅ (undocumented) | `build_comprehensive_analysis_workflow()` (`argumentation_analysis/workflows/comprehensive_analysis.py`) everything enabled | MEDIUM |
| `hierarchical_fallacy` | ✅ | ✅ (undocumented) | `build_hierarchical_fallacy_workflow()` per-arg fallacy | LOW |
| `nl_to_logic` | ✅ | ✅ (undocumented) | `build_nl_to_logic_workflow()` NL→formal | LOW |

**Effort:** LOW — update `/capabilities` endpoint listing + API docs. No code change needed.

---

## 3. Agent-Set Selector (MEDIUM effort, MEDIUM value)

| Aspect | Detail |
|--------|--------|
| **Consumer** | `WorkflowExecutor._execute_phase` (`argumentation_analysis/orchestration/workflow_dsl.py`) — `provider = next((p for p in providers if p.invoke is not None), providers[0])` |
| **Registry** | `CapabilityRegistry.find_for_capability()` (`argumentation_analysis/core/capability_registry.py`) returns list, no selection |
| **Phase model** | class `WorkflowPhase` (`argumentation_analysis/orchestration/workflow_dsl.py`) has no `provider_selector` field |
| **Conversational** | Hardcoded `AGENT_SPECIALITY_MAP` — agents fixed per speciality |
| **Effort** | MEDIUM — requires `provider_selector` on `WorkflowPhase` + resolution logic |
| **Valeur produit** | MEDIUM — enables A/B comparison of different agents for same capability |
| **Risque-inerte** | MEDIUM — resolution must be wired at execution time, not just registration |

---

## 4. Conversational Mode Selector Gaps (grounded)

PR #921 forwarded `selector_context` to `_run_parent_harness_fallback()`, which only
invokes fallacy detection functions. The consumers for other selectors live in pipeline-
only phases.

| Selector | Pipeline Consumer | Conversational Consumer | Verdict |
|----------|-------------------|------------------------|---------|
| `fallacy_tier` | `_invoke_hierarchical_fallacy` (`invoke_callables.py`, `async def _invoke_hierarchical_fallacy`) | ✅ Same consumer via harness | Active |
| `shield_preset` | `_invoke_ai_shield` (`invoke_callables.py`, `async def _invoke_ai_shield`); on `main` it reads `shield_config.preset`, and `shield_preset` does not appear in the file | ❌ ai_shield never invoked | **N/A** — shield is pipeline-phase |
| `vote_method` | `_invoke_governance` (`invoke_callables.py`, `async def _invoke_governance`); on `main` `vote_method` does not appear in the file | ❌ governance via LLM tool-call | **N/A** — GovernanceAgent uses tool JSON args |
| `consensus_threshold` | `_invoke_governance` (`invoke_callables.py`, `async def _invoke_governance`) | ❌ same as vote_method | **N/A** — same reason |

**Root cause:** `_run_parent_harness_fallback` only calls `_invoke_hierarchical_fallacy` and
`_invoke_hierarchical_fallacy_per_argument`. These functions only read `fallacy_tier`.
The governance/shield consumers are in separate pipeline phases never reached from
conversational mode.

**Recommendation:** Document as N/A definitively. The conversational orchestrator's
GovernanceAgent selects method dynamically via LLM function calling (tool JSON args),
not via context key — a fundamentally different pattern that doesn't benefit from
a static selector.

---

## 5. Configuration Selectors (MEDIUM effort, MEDIUM value)

| Parameter | Consumer | CLI | API | Effort |
|-----------|----------|-----|-----|--------|
| Phase timeout | `WorkflowPhase.timeout_seconds` (`argumentation_analysis/orchestration/workflow_dsl.py`) | ❌ | ❌ | MEDIUM |
| Loop max iterations | `WorkflowPhase.loop_config` (`LoopConfig`, `argumentation_analysis/orchestration/workflow_dsl.py`) | ❌ | ❌ | LOW |
| Parallelism limit | `WorkflowExecutor._execute_impl` — `asyncio.gather(*tasks)` over one DAG level (`argumentation_analysis/orchestration/workflow_dsl.py`) | ❌ | ❌ | MEDIUM |
| LLM budget ceiling | `llm_budget_scope` (`invoke_callables.py`, `def llm_budget_scope`) | ❌ | ❌ | LOW |
| Checkpoint resume | `run_unified_analysis(..., resume_from=...)` (`argumentation_analysis/orchestration/unified_pipeline.py`) | ❌ | ❌ | LOW |
| Narrative synthesis mode | `invoke_callables.py` `_invoke_narrative_synthesis` | ❌ | ❌ | LOW |

---

## 6. Dung Provider (#908 — ✅ CLOSED via multi-backend comparison, I5 #1430)

| Aspect | Detail |
|--------|--------|
| **Original gap** | `_invoke_dung_extensions` hardcoded AFHandler — no backend selection |
| **Resolution** | Multi-backend **comparison** (not selection): `dung_mode=compare` routes to `_compare_dung_backends` (`invoke_callables.py`, `async def _compare_dung_backends`), running Tweety + student (`abs_arg_dung`) and surfacing per-semantics agreement/disagreement verbatim (never reconciled). Livré #1432/#1434/#1436. |
| **Note** | The pivot from "select one provider" → "compare all providers" supersedes the original `--dung-provider` selector framing. Disagreement between backends is a **result**, not masked (#1019). |

---

## 7. NORTH-STAR Consolidation — ✅ MECHANISMS COMPLETE, selectable (R606)

> Updated 2026-07-11 (po-2025, base `994baf93`). All NORTH-STAR mechanisms are
> now **complete and pipeline-selectable**. The **only** remaining open gap is
> the real-corpus run (ATT-3) — honestly left OPEN; since 2026-11-22 it is a
> planned post-v1 run (user decision, §7d).

### 7a. Text→structured translators — 5/5 ✅ CLOSED

| Formalism | Capability | Handler | Status |
|-----------|-----------|---------|--------|
| Bipolar AF | `bipolar_argumentation` | `_invoke_bipolar` (`invoke_callables.py`, `async def _invoke_bipolar`) | ✅ #1422 |
| ABA | `aba_reasoning` | `_invoke_aba` (`invoke_callables.py`, `async def _invoke_aba`) | ✅ #1422 |
| ASPIC+ | `aspic_plus_reasoning` | `_invoke_aspic` (`invoke_callables.py`, `async def _invoke_aspic`) | ✅ #1427 |
| SetAF | `setaf_reasoning` | `_invoke_setaf` (`invoke_callables.py`, `async def _invoke_setaf`) | ✅ #1428 |
| Weighted AF | `weighted_argumentation` | `_invoke_weighted` (`invoke_callables.py`, `async def _invoke_weighted`) | ✅ #1431 |

> **Honest nuance (#1442, verified firsthand 2026-07-12)**: 5/5 translators are
> coded AND genuine-extraction-capable. Probe scratchpad confirms SetAF extracts
> collective attacks (4-attacker joint attack on a corpus_A excerpt) and weighted
> derives varied weights from text (0.95 vs 0.2). The ATT-3 run nonetheless
> surfaced `degraded=true` for SetAF+weighted on its 3 political corpora while
> bipolar/ABA/ASPIC+ passed `evaluated` — this is **honest LLM-non-determinism
> on the specific run's inventory, not a translator defect** (a re-run can flip
> it). The `degraded` flag is the correct anti-théâtre signal when the LLM
> extraction returns empty; it is never masked into a synthetic `evaluated`.

> **GE-1 honest-degraded diagnosis (#1450, verified firsthand 2026-07-14)**: the
> ATT-3-degraded finding for SetAF+weighted is now **mechanically explained** on
> the 3 real corpora (the `#1442` nuance called it "LLM non-determinism"; this
> pass discriminates its source).

**Genuine-extraction matrix (corpus_A/B/C, `structured_arg_status` firsthand)**:

| Translator | corpus_A | corpus_B | corpus_C |
|------------|----------|----------|----------|
| SetAF      | degraded-honnête | degraded-honnête | degraded-honnête |
| Weighted   | degraded-honnête | **genuine evaluated** | degraded-honnête |

**Causal diagnosis** (multi-sample, single event loop, ≥2 runs per case — anti [[reference_llm_run_nondeterminism]]):

1. **corpus_A — auto-promotional speech.** All 10 arguments are parallel
   self-praise (« grandeur », « redressement », « faute admin »); no mutual
   attacks. Raw LLM (`_llm_extract_relations`) returns `{"attacks": []}`
   honestly: the translator sees no structure to extract. **Genuine-absence,
   not translator defect.**
2. **corpus_B — manifesto with oppositions.** Weighted extracts genuine
   dyadic attacks on the baseline run. SetAF returns `[]` on the same window
   on 2/3 re-probes and singleton-only sets on the 1/3 successful run — the
   few hits are singletons (= dyadic, already captured by weighted), never a
   true joint (`attacker-set-size > 1`). Stochasticity is LLM-native on hard
   text, not a window-size artefact.
3. **corpus_C — placeholder synthetic.** Neither formalism finds extractable
   structure; the handler falls back to auto-shaped synthetic flagged
   `degraded=true`. Documented in `state_writers._record_structured_arg_status`.

**Window-size hypothesis REFUTED** (`_llm_extract_relations` in
`argumentation_analysis/orchestration/structured_arg_translator.py` builds its prompt with
`selected_text(input_text, LLM_EXTRACTION_WINDOW, "structured_arg_relations")`, where
`LLM_EXTRACTION_WINDOW = 3000` lives in `argumentation_analysis/core/reading_window.py`).
Window-isolation probe N=3 per window:

| window | SetAF success on corpus_B |
|--------|---------------------------|
| `[:3000]` (production) | 0/3 |
| `[:30000]`             | 1/3 |
| `[:60000]` (full)      | 0/3 |

Widening the window does **not** improve extraction → the [:3000] cap is not
the bottleneck. The stochasticity is genuine LLM variance on hard text, not
a leakable artifact of the prompt construction.

**Positive control (decisive)**: synthetic corpus with a known 3→1 joint
attack (3 independent considerations jointly defeat a proposal) → SetAF
**reliably extracts `attacker-set-size=[3]` (2/2 samples)**. This proves the
prompt and translator are **genuine-capable**; the degraded status on the
real corpora is a property of the **material** (absence of collective-attack
structure in A and C; only dyadic structure in B), not a property of the
code.

**Conclusion**: SetAF+weighted are honest translators — coded correctly,
genuinely reachable when the source text carries the structure, and
correctly marked `degraded` (anti-théâtre #1019) when it does not. No code
fix is warranted. Forcing a populated SetAF on corpus_A auto-promotion or
on corpus_C would be **théâtre** — fabricating joint attacks the text does
not carry.

### 7b. Multi-backend comparison axes — 3/3 ✅ CLOSED

| Axis | Comparator | Backends | Status |
|------|-----------|----------|--------|
| FOL | `FOLHandler.compare_fol_backends` (`argumentation_analysis/agents/core/logic/fol_handler.py`) | EProver/Prover9/Mace4 | ✅ (pre-existing) |
| Dung | `_compare_dung_backends` (`invoke_callables.py`, `async def _compare_dung_backends`) | Tweety/student | ✅ #1432-#1436 |
| Sophism | `compare_sophism_backends` (`argumentation_analysis/agents/core/informal/neuro_symbolic_arbitrator.py`) | neural/neuro-symbolic | ✅ #1433/#1435 |

### 7c. Unified harness + pipeline-selectable capability — harness ✅, capability RETIRED

- `compare_all_axes` (`invoke_callables.py`, `async def compare_all_axes`) — router + uniform aggregator over the 3 axes, zero re-implementation. ✅ #1438. After the capability's retirement it has 0 production callers; it stays as the harness owning the #2491 defect witnesses and the post-v1 ATT-3 run (§7d) — owner record #2929.
- ~~`_invoke_multi_axis_compare` → capability `multi_axis_compare`, registered `multi_axis_compare_service`~~ — **RETIRED #1604** (Cleanup Gate, R1062 step 4): zero production demanders (no phase, no capability table, no router entry, not in the MCP advertised tools) and no downstream reader of the comparison differential — the retirement stands on demand alone. The retirement also left `llm_neural_detect_async` with 0 production callers: kept deliberately, parked with a named consumer (the Dung stage's second provenance) — owner record #2928.

### 7d. ⏳ STILL OPEN — real-corpus multi-axis run (ATT-3)

The terminal data-feeding run over the real (encrypted) corpus is **not done**.
**User decision 2026-11-22: kept, planned for after v1.** The v1 bar is the
10-document panel and the five-engine comparison (#3378); ATT-3 does not
replace either, and it does not run before v1 is declared done. Execution
ai-01-local (nominative artefacts, non-delegable). The harness it would use,
`compare_all_axes`, stays (#2929). **Honestly left OPEN** — not coché.

> All pointers above verified via `git grep` (verify-before-assert, mandate R563).
> No invented capabilities; only merged code is cited as ✅.

---

## Priority Recommendations (Top-3)

| Rank | Track | Value | Effort | Why |
|------|-------|-------|--------|-----|
| **1** | Solver selectors (modal, PL, SAT, ASP) | HIGH | LOW | Wiring exists, just surface flags. Enables benchmarking different formal reasoning backends. |
| **2** | Workflow catalog API parity | MEDIUM | LOW | `/capabilities` already lists some; fill the 14 gaps for discoverability. |
| **3** | Agent-set selector | MEDIUM | MEDIUM | Enables A/B agent comparison. Requires architectural change to `WorkflowPhase`. |

**Deprioritized:** Phase timeout, parallelism limit, checkpoint resume — nice-to-have but
no user demand yet. Narrative synthesis mode is already accessible via workflow selection
(`spectacular`, `full`).

---

## Appendix: Already-Exposed Selectors (baseline for completeness)

| Selector | CLI Flag | API Field | Consumer |
|----------|----------|-----------|----------|
| Orchestration mode | `--mode` | `orchestration_mode` | `run_custom_workflow` dispatches on it (POST `/workflow/custom`, `api/proposal_endpoints.py`) |
| Fallacy tier | `--fallacy-tier` | `fallacy_tier` | `_invoke_hierarchical_fallacy` (`invoke_callables.py`, `async def _invoke_hierarchical_fallacy`) |
| Shield preset | `--shield-preset` | `shield_preset` | `_invoke_ai_shield` (`invoke_callables.py`, `async def _invoke_ai_shield`); on `main` it reads `shield_config.preset` |
| Vote method | `--vote-method` | `vote_method` | `_invoke_governance` (`invoke_callables.py`, `async def _invoke_governance`); on `main` `vote_method` does not appear in the file |
| Consensus threshold | `--consensus-threshold` | `consensus_threshold` | `_invoke_governance` (`invoke_callables.py`, `async def _invoke_governance`) |
| FOL solver | `--fol-solver` | ❌ | `_invoke_fol_reasoning` (`invoke_callables.py`, `async def _invoke_fol_reasoning`) |
| Counter strategy | `--counter-strategy` | ❌ | `invoke_callables.py` `_invoke_counter_argument` |
| Formal extension | `--formal-extension` | ❌ | `workflows.py` `filter_formal_extensions()` |
| Dung provider | ❌ (superseded) | ❌ (superseded) | ✅ CLOSED §6 — multi-backend **comparison** via `dung_mode=compare` (`_invoke_dung_extensions`, `invoke_callables.py`, `async def _invoke_dung_extensions`), not single-provider selection |
