"""One panel cycle, from the pipeline run to the traced judge items.

    python scripts/panel/run_cycle.py --tag <cycle> \\
        --panel-file <panel> --zeroshot-dir <zero-shot arm> \\
        --judge g=gemini-4-argon,env.OPENROUTER_CHAT_MODEL_ID=google/gemini-4-argon \\
        --judge s=claude-sonnet-5-5,batch \\
        --passes 6 --partial-consensus 3 --compare-with-tag <previous cycle> \\
        --min-credit <expected OpenRouter cost>

    ... --plan            print every command of the cycle and run nothing
    ... --stage pipeline  the pipeline and the harvest only
    ... --stage pipeline --resume
                          the documents this tag's pipeline has not finished
    ... --stage judges    the judges, on a cycle already harvested
    ... --stage consensus the consensus and the trace only: pays nothing

A cycle is the unit of the v1 bar (CLAUDE.md, "When v1 Is Done"): the whole
panel through the pipeline once, each judge family over it several times, a
consensus per family, and the free tracer on the consensus. This runner is
that sequence with the stops a paid run has already cost us:

- **nothing paid on an unjudgeable cycle** — every panel document must have
  its zero-shot answer before the pipeline starts, and the OpenRouter key
  must have more left than ``--min-credit``;
- **nothing paid on a cycle whose comparison is already refused** (#4026) —
  the zero-shot directory is read before the pipeline starts: a directory
  mixing two zero-shot prompts stops the cycle, and a compared tag judged
  against another prompt than this cycle's is refused before the first
  paid step (the same check ``condition2`` applies to the pair);
- **no paid judge on a failed batch** (R1149) — a pipeline exit code other
  than 0 stops the cycle;
- **one commit per cycle** — ``HEAD`` is read before and after the pipeline;
  a checkout during the run means the documents did not all run the same
  code, and the cycle stops;
- **a stopped draw is resumed, not restarted** (#4111) — ``--resume`` runs
  only the documents the cycle does not hold, after taking the writer lock of
  the knowledge base, and refuses a changed commit, panel, switch or route;
- **no arm without its reason** (#4379) — before its first call the cycle
  reads every switch through the code that reads it, prints and records the
  ones that differ from their default, and stops when such a switch was not
  declared on the command line (``--arm NAME=VALUE "why"``) or when the
  declaration is not the one the seat holds; a switch left at its default
  needs nothing;
- **this cycle's states, not the last one's** — the harvest takes each panel
  document's state and signature only if the pipeline wrote them during this
  run; a missing or older file stops the cycle;
- **the judge's dry-run before its first paid pass** — it resolves the route
  and reads the arms exactly as the paid pass will;
- **one pass before five** — a synchronous family runs its first pass alone
  and the others in parallel only if it judged the whole panel (a batch
  family submits all its passes at once: nothing is saved by waiting);
- **no second spend** — a pass whose stored rows already cover the panel
  (``judge_panel.unjudged_documents``) is skipped, so ``--stage judges`` can
  be re-run after a failure;
- **a consensus of the planned passes or none** — a family with an incomplete
  pass builds no consensus;
- **a resume does not launder a failed batch** — the pipeline stage records
  its commit, exit code and harvest in ``pipeline.json``; ``--stage judges``
  reads that record back and refuses a pipeline it shows as failed, and every
  later ``cycle.json`` carries it, so the commit the states were produced at
  is never replaced by the commit of the invocation that judged them;
- **a free invocation replaces no paid record** (#3611) — an invocation that
  ran no paid step (``--stage consensus``, a resume whose passes are all
  stored, a cycle stopped before its first step) writes its record to
  ``cycle_free.json``, so the paid ``cycle.json`` keeps the readings and the
  spend of the invocation that paid; a step skipped because its rows are
  stored ran nothing, and pays nothing.

Everything is written under ``<results>/panel_cycles/<tag>/`` (gitignored):
``states/``, ``signatures/``, ``logs/``, ``pipeline.json`` (the pipeline
run: commit, tree, dirty flag, exit code, harvest), ``status.jsonl`` (one
event per line, as it happens — every credit reading of every invocation
as an event: ``credit_before``, ``credit_after_pipeline`` after a pipeline
stage, ``credit_after`` at the end), ``cycle.json`` (the record of the last
invocation that RAN a paid step — the pipeline or a judge pass: its command
and commit, exit codes, credit before and after, the cycle's spend and the
two provider deltas it is made of, the pipeline record and the zero-shot
prompt the cycle was judged against),
``cycle_free.json`` (the record of the last invocation that ran no paid step:
same shape, written beside the paid record, never over it) and
``trace.jsonl``. The judge's own directories keep their names,
``<results>/judge_panel_3375_<tag>_<judge>_p<i>`` and ``..._cons<k>``.

Exit code: 0 the cycle ran whole; 1 it stopped, before any judge or after
them on a held trace or condition-2 reading; 2 a judge family did not
complete. The panel is passed by path and stays local: this
file names no document.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Set, Tuple

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.dataset import act_health  # noqa: E402
from scripts.dataset import writer_lock  # noqa: E402
from scripts.panel import _common as c  # noqa: E402
from scripts.panel import act_pins  # noqa: E402
from scripts.panel import openrouter_credit  # noqa: E402
from scripts.panel import pipeline_arms  # noqa: E402
from scripts.panel import pipeline_monitor  # noqa: E402
from scripts.panel import pipeline_resume  # noqa: E402
from scripts.panel import trace_items  # noqa: E402
from scripts.dataset.zeroshot_prompt import refuse_comparator_mix  # noqa: E402

PASS_PREFIX = "judge_panel_3375"
PIPELINE_RECORD = "pipeline.json"
CYCLE_RECORD = "cycle.json"
FREE_RECORD = "cycle_free.json"
STAGES = ("all", "pipeline", "judges", "consensus")
DEFAULT_PASSES = 6
DEFAULT_PIPELINE_TIMEOUT = 7200
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")

EXIT_OK, EXIT_STOPPED, EXIT_JUDGES, EXIT_MEMORY_STOP = 0, 1, 2, 3


@dataclass(frozen=True)
class Judge:
    """One judge family: ``name`` enters its directory names."""

    name: str
    model: str
    batch: bool = False
    env: Mapping[str, str] = field(default_factory=dict)
    # #3887 — the judge's output budget, ``None`` for judge_panel's default.
    max_tokens: Optional[int] = None
    # R1269 — the judge's per-call timeout in seconds, ``None`` for
    # judge_panel's default (600). A judge that reasons spends its budget in
    # time as well as tokens: at c24, deepseek-v4-pro answered in 187-280 s
    # and 3 of 10 calls were cut at exactly 600 s.
    timeout: Optional[int] = None
    # #3887 — a series judge: a record another model served is refused and
    # the pass replayed (judge_panel ``--strict-judge``).
    strict: bool = False
    # #3929 — passes one at a time: a route that refuses concurrent calls
    # (the claudish hub's z.ai models answer 1302) is never given two.
    serial: bool = False
    # #3942 — the judge reads its answer on a stream (judge_panel
    # ``--judge-stream``): the claudish relay gives up on an unstreamed
    # answer's headers after 360 s, and a reasoning judge takes longer.
    stream: bool = False


@dataclass(frozen=True)
class Step:
    """One command of the cycle."""

    name: str
    argv: List[str]
    log: Path
    env: Mapping[str, str] = field(default_factory=dict)
    paid: bool = False


Runner = Callable[[Step], int]


def parse_judge(spec: str) -> Judge:
    """``NAME=MODEL[,batch][,strict][,serial][,stream][,max_tokens=N][,timeout=S][,env.K=V]``"""
    head, _, rest = spec.partition(",")
    name, sep, model = head.partition("=")
    if not sep or not _NAME.match(name) or not model.strip():
        raise ValueError(
            f"judge spec {spec!r}: expected NAME=MODEL[,batch][,strict]"
            "[,serial][,stream][,max_tokens=N][,timeout=S][,env.K=V]"
        )
    batch = False
    strict = False
    serial = False
    stream = False
    max_tokens: Optional[int] = None
    timeout: Optional[int] = None
    env: Dict[str, str] = {}
    for option in filter(None, (part.strip() for part in rest.split(","))):
        if option == "batch":
            batch = True
        elif option == "strict":
            strict = True
        elif option == "serial":
            serial = True
        elif option == "stream":
            stream = True
        elif option.startswith("max_tokens="):
            value = option[len("max_tokens=") :]
            if not value.isdigit() or int(value) <= 0:
                raise ValueError(
                    f"judge spec {spec!r}: max_tokens must be a positive integer"
                )
            max_tokens = int(value)
        elif option.startswith("timeout="):
            value = option[len("timeout=") :]
            if not value.isdigit() or int(value) <= 0:
                raise ValueError(
                    f"judge spec {spec!r}: timeout must be a positive integer"
                    " (seconds)"
                )
            timeout = int(value)
        elif option.startswith("env.") and "=" in option:
            key, _, value = option[len("env.") :].partition("=")
            env[key] = value
        else:
            raise ValueError(f"judge spec {spec!r}: unknown option {option!r}")
    return Judge(
        name=name,
        model=model.strip(),
        batch=batch,
        env=env,
        max_tokens=max_tokens,
        timeout=timeout,
        strict=strict,
        serial=serial,
        stream=stream,
    )


@dataclass
class Config:
    tag: str
    panel_file: Path
    zeroshot_dir: Path
    judges: Sequence[Judge] = ()
    passes: int = DEFAULT_PASSES
    partial_consensus: Sequence[int] = ()
    compare_with_tag: Optional[str] = None
    seed: int = c.DEFAULT_SEED
    pipeline_timeout: int = DEFAULT_PIPELINE_TIMEOUT
    min_credit: float = 0.0
    stage: str = "all"
    results_root: Path = c.RESULTS_ROOT
    kb_root: Path = c.REPO_ROOT / "analysis_kb"
    repo_root: Path = c.REPO_ROOT
    python: str = sys.executable
    #: #3851 — the sampling pins whose change this run declares: the
    #: compared tag's acts ran under another regime, and the operator says
    #: so. A declared change reaches the condition-2 counter as a new
    #: series (the counter cannot chain a counter across a change).
    declared_pin_changes: Sequence[str] = ()
    #: #4379 — the arms this run declares: a switch whose value differs from
    #: its default, and the reason it is armed. A switch left at its default
    #: needs none, and a difference without a reason stops the cycle before
    #: its first call.
    arms: Sequence[pipeline_arms.Arm] = ()
    min_available_gb: Optional[float] = None
    max_commit_gb: Optional[float] = None
    #: #4111 — run only what this tag's recorded pipeline has not finished.
    resume: bool = False

    def __post_init__(self) -> None:
        if not _NAME.match(self.tag):
            raise ValueError(f"tag {self.tag!r}: letters, digits, '_', '.', '-' only")
        if self.stage not in STAGES:
            raise ValueError(f"stage {self.stage!r}: one of {STAGES}")
        if self.passes < 1:
            raise ValueError("passes must be at least 1")
        if self.resume and self.stage != "pipeline":
            raise ValueError("--resume goes with --stage pipeline")
        for name in ("min_available_gb", "max_commit_gb"):
            value = getattr(self, name)
            if value is not None and (not math.isfinite(value) or value <= 0):
                raise ValueError(f"{name} must be finite and positive")
        names = [judge.name for judge in self.judges]
        if len(set(names)) != len(names):
            raise ValueError(f"two judges share a name: {names}")
        for size in self.partial_consensus:
            if not 2 <= size < self.passes:
                raise ValueError(
                    f"partial consensus {size}: between 2 and passes-1 "
                    f"({self.passes - 1})"
                )
        # A declaration names a pin the comparison can see, and a
        # declaration needs a comparison: without a compared tag there is
        # nothing to declare a change against.
        try:
            self.declared_pin_changes = act_pins.declared_names(
                self.declared_pin_changes
            )
        except ValueError as exc:
            raise ValueError(str(exc)) from exc
        if self.declared_pin_changes and not self.compare_with_tag:
            raise ValueError(
                "a declared act pin change needs --compare-with-tag: without "
                "a compared tag there is nothing to declare a change against"
            )

    def declared_changes(self) -> Tuple[str, ...]:
        """The declared pin changes: the command line's, plus the ones this
        cycle's own pipeline record carries (a resumed cycle reads its
        declaration back instead of being told twice)."""
        names = set(self.declared_pin_changes)
        record = recorded_pipeline(self)
        block = record.get("act_pins") if isinstance(record, dict) else None
        if isinstance(block, dict):
            for name in block.get("declared") or []:
                try:
                    names.update(act_pins.declared_names([str(name)]))
                except ValueError:
                    continue
        return act_pins.declared_names(sorted(names))

    # -- where things live ---------------------------------------------------

    @property
    def cycle_dir(self) -> Path:
        return self.results_root / "panel_cycles" / self.tag

    @property
    def states_dir(self) -> Path:
        return self.cycle_dir / "states"

    @property
    def signatures_dir(self) -> Path:
        return self.cycle_dir / "signatures"

    @property
    def readings_dir(self) -> Path:
        """The card's readings (#4203) — beside the states they belong to.

        The reading is what the run read from the document; the judged text
        is built from the state, which carries it, and this copy is what the
        replay finds without a call.
        """
        return self.cycle_dir / "readings"

    @property
    def judged_text_dir(self) -> Path:
        """The cycle's frozen judged text (#4169) — beside the states.

        The first judged pass of the tag writes the rendered texts and
        their fingerprints there; every later pass, of any family, reads
        that copy, so a merge between two passes cannot change what the
        judge reads.
        """
        return self.cycle_dir / "judged_text"

    @property
    def logs_dir(self) -> Path:
        return self.cycle_dir / "logs"

    def pass_dir(self, judge: Judge, number: int, tag: Optional[str] = None) -> Path:
        return self.results_root / (
            f"{PASS_PREFIX}_{tag or self.tag}_{judge.name}_p{number}"
        )

    def consensus_dir(self, judge: Judge, size: int, tag: Optional[str] = None) -> Path:
        return self.results_root / (
            f"{PASS_PREFIX}_{tag or self.tag}_{judge.name}_cons{size}"
        )

    def consensus_sizes(self) -> List[int]:
        """The partial consensuses, then the one over every pass. One pass is
        not a consensus: a single-pass cycle builds none."""
        sizes = sorted(set(self.partial_consensus))
        if self.passes >= 2:
            sizes.append(self.passes)
        return sizes

    def previous_consensus(self, judge: Judge, size: int) -> Optional[Path]:
        """The consensus of ``compare_with_tag`` a new one is compared with:
        the same size when the previous cycle has it, else its largest."""
        if not self.compare_with_tag:
            return None
        same = self.consensus_dir(judge, size, self.compare_with_tag)
        if same.is_dir():
            return same
        prefix = f"{PASS_PREFIX}_{self.compare_with_tag}_{judge.name}_cons"
        found = []
        for path in self.results_root.glob(prefix + "*"):
            suffix = path.name[len(prefix) :]
            if path.is_dir() and suffix.isdigit():
                found.append((int(suffix), path))
        return max(found)[1] if found else None

    @property
    def previous_cycle_dir(self) -> Optional[Path]:
        """The compared cycle's directory — where its ``condition2.json``
        (the counter this cycle's reading chains from) lives, when a
        comparison cycle is configured."""
        if not self.compare_with_tag:
            return None
        return self.results_root / "panel_cycles" / self.compare_with_tag


# ---------------------------------------------------------------------------
# The commands
# ---------------------------------------------------------------------------


def pipeline_step(cfg: Config) -> Step:
    return Step(
        name="pipeline",
        argv=[
            cfg.python,
            "scripts/dataset/run_corpus_batch.py",
            "--panel-file",
            str(cfg.panel_file),
            "--timeout",
            str(cfg.pipeline_timeout),
        ],
        log=cfg.logs_dir / "pipeline.log",
        paid=True,
    )


def pipeline_output_step(step: Step, output_root: Path) -> Step:
    """Attach the isolated output root to a pipeline command."""
    return Step(
        name=step.name,
        argv=[*step.argv, "--run-output-root", str(output_root)],
        log=step.log,
        env=step.env,
        paid=step.paid,
    )


def pipeline_panel_step(step: Step, panel_file: Path) -> Step:
    """The same command over a narrower panel: a resume runs what is missing."""
    argv = list(step.argv)
    argv[argv.index("--panel-file") + 1] = str(panel_file)
    return replace(step, argv=argv)


def _judge_argv(cfg: Config, judge: Judge, number: int) -> List[str]:
    argv = [
        cfg.python,
        "scripts/dataset/judge_panel.py",
        "--judge-model",
        judge.model,
        "--panel-file",
        str(cfg.panel_file),
        "--seed",
        str(cfg.seed),
        "--states-dir",
        str(cfg.states_dir),
        "--signatures-dir",
        str(cfg.signatures_dir),
        "--zeroshot-dir",
        str(cfg.zeroshot_dir),
        "--out-dir",
        str(cfg.pass_dir(judge, number)),
        # #4169 — the cycle's frozen judged text: the first judged pass of
        # the tag writes it, every later pass reads it.
        "--judged-text-dir",
        str(cfg.judged_text_dir),
    ]
    if judge.batch:
        argv.append("--anthropic-batch")
    if judge.max_tokens is not None:
        argv += ["--judge-max-tokens", str(judge.max_tokens)]
    if judge.timeout is not None:
        argv += ["--timeout", str(judge.timeout)]
    if judge.strict:
        argv.append("--strict-judge")
    if judge.stream:
        argv.append("--judge-stream")
    if judge.serial and not judge.batch:
        argv.append("--judge-serial")
    return argv


def dry_run_step(cfg: Config, judge: Judge, number: int = 1) -> Step:
    return Step(
        name=f"{judge.name}.dry",
        argv=_judge_argv(cfg, judge, number) + ["--dry-run"],
        log=cfg.logs_dir / f"judge_{judge.name}_dry.log",
        env=dict(judge.env),
    )


def pass_step(cfg: Config, judge: Judge, number: int) -> Step:
    argv = _judge_argv(cfg, judge, number)
    out_dir = cfg.pass_dir(judge, number)
    # A crash while first publishing META can leave only its temporary file;
    # no judgment has been written in that case. Other files fail closed.
    if judge.serial and not judge.batch and out_dir.is_dir():
        from scripts.dataset.judge_panel import META_FILENAME

        initial_temp = f".judge-atomic-{META_FILENAME}-"
        if any(not p.name.startswith(initial_temp) for p in out_dir.iterdir()):
            argv.append("--resume")
    return Step(
        name=f"{judge.name}.p{number}",
        argv=argv,
        log=cfg.logs_dir / f"judge_{judge.name}_p{number}.log",
        env=dict(judge.env),
        paid=True,
    )


def consensus_step(cfg: Config, judge: Judge, size: int) -> Step:
    argv = [cfg.python, "scripts/dataset/judge_panel.py", "--consensus"]
    argv += [str(cfg.pass_dir(judge, number)) for number in range(1, size + 1)]
    argv += [
        "--panel-file",
        str(cfg.panel_file),
        "--out-dir",
        str(cfg.consensus_dir(judge, size)),
    ]
    previous = cfg.previous_consensus(judge, size)
    if previous is not None:
        argv += ["--compare-with", str(previous)]
    return Step(
        name=f"{judge.name}.cons{size}",
        argv=argv,
        log=cfg.logs_dir / f"judge_{judge.name}_cons{size}.log",
    )


def trace_step(
    cfg: Config, judges: Sequence[Judge], earlier: Sequence[str] = ()
) -> Step:
    """#3938: ``earlier`` names the families an earlier invocation of the same
    cycle judged (:func:`earlier_families`); they are read with the current
    ones, so a family judged in its own ``--stage judges`` invocation does not
    narrow the cycle's trace.

    ``--refuse-holds`` is the runner's mode of the tracer's own guard: a trace
    that lacks a family the recorded one names is written beside the record
    and exits ``trace_items.EXIT_HELD``, so the cycle stops instead of
    finishing green over a narrower trace."""
    argv = [
        cfg.python,
        "scripts/panel/trace_items.py",
        "--states-dir",
        str(cfg.states_dir),
        "--consensus-dir",
    ]
    argv += [str(cfg.consensus_dir(judge, cfg.passes)) for judge in judges]
    argv += [
        str(cfg.consensus_dir(Judge(name=name, model=""), cfg.passes))
        for name in earlier
    ]
    argv += ["--out", str(cfg.cycle_dir / "trace.jsonl"), "--refuse-holds"]
    return Step(name="trace", argv=argv, log=cfg.logs_dir / "trace.log")


def recorded_families(cfg: Config) -> List[str]:
    """The judge families whose consensus over every pass this cycle recorded
    green, in any invocation (#3892): a ``consensus`` event of size
    ``passes`` with exit 0 in the cycle's own ``status.jsonl``.

    The disk alone cannot say it. A graft tag ``<tag>_g`` judged by ``l6``
    writes the very directory names a family ``g_l6`` of ``<tag>`` would, so
    a directory scan would count a graft as one of the cycle's families.
    """
    path = cfg.cycle_dir / "status.jsonl"
    if not path.is_file():
        return []
    names: List[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict) or event.get("event") != "consensus":
            continue
        if event.get("size") != cfg.passes or event.get("rc") != 0:
            continue
        name = event.get("judge")
        if isinstance(name, str) and name not in names:
            names.append(name)
    return names


def consensus_complete(out_dir: Path, panel: Sequence[str]) -> bool:
    """A consensus directory holding its META and a readable record for every
    panel document."""
    from scripts.dataset import judge_panel as jp

    if not panel or not (out_dir / jp.META_FILENAME).is_file():
        return False
    for doc in panel:
        path = out_dir / f"{doc}.json"
        if not path.is_file():
            return False
        try:
            json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            return False
    return True


def earlier_families(
    cfg: Config, current: Sequence[str], panel: Sequence[str]
) -> Tuple[List[str], Dict[str, str]]:
    """The families condition 2 reads besides the current invocation's (#3892).

    A family judged in an earlier invocation of the same cycle counts when its
    consensus over every pass is still complete on disk. A family the current
    invocation names never comes from an earlier one: if it failed now, its
    older consensus does not stand in for it. Returns ``(counted, left_out)``,
    ``left_out`` mapping each family set aside to the reason, for the log.
    """
    counted: List[str] = []
    left_out: Dict[str, str] = {}
    for name in recorded_families(cfg):
        if name in current:
            continue
        if not _NAME.match(name):
            left_out[name] = "not a judge name"
            continue
        directory = cfg.consensus_dir(Judge(name=name, model=""), cfg.passes)
        if consensus_complete(directory, panel):
            counted.append(name)
        else:
            left_out[name] = f"consensus incomplete: {directory.name}"
    return counted, left_out


def condition2_step(
    cfg: Config, judges: Sequence[Judge], earlier: Sequence[str] = ()
) -> Step:
    """#3543: the condition-2 counter as the cycle's own step — the two
    roles' consensus directories in (one ``--judge`` per family, tag mode
    resolves them under ``--results-root``), the reading written to the
    cycle directory where the runbook files the cycle's artifacts. Two
    classes of exit stop the cycle, never a green finish: the standalone
    command's provenance refusals (rc 1), and — under ``--refuse-holds``,
    the runner's mode — a held reading (rc 3: unproven, not independent,
    or the same run in both roles).

    #3892: ``earlier`` names the families an earlier invocation of the same
    cycle judged (:func:`earlier_families`); they are read with the current
    ones, so a family judged in its own ``--stage judges`` invocation does not
    leave condition 2 a one-family reading."""
    argv = [
        cfg.python,
        "scripts/panel/condition2.py",
        "--tag",
        cfg.tag,
        "--passes",
        str(cfg.passes),
        "--results-root",
        str(cfg.results_root),
        "--cycle-dir",
        str(cfg.cycle_dir),
        "--panel-file",
        str(cfg.panel_file),
    ]
    for name in [judge.name for judge in judges] + list(earlier):
        argv += ["--judge", name]
    # #3851 — a declared pin change is a declared break of the series: the
    # counter restarts at 1 rather than chaining the compared tag's reading
    # (its acts were sampled under another regime — chaining it would file
    # the change as a verdict progression or a regression).
    if cfg.compare_with_tag and not cfg.declared_changes():
        argv += [
            "--previous-tag",
            cfg.compare_with_tag,
            "--previous-cycle-dir",
            str(cfg.previous_cycle_dir),
        ]
    else:
        argv += ["--new-series"]
    # R1199 review: the real command exits 0 on a held reading (a hold is a
    # diagnosis, not a refusal), so watching the rc alone would finish the
    # cycle green over an unread counter. The runner asks the counter to
    # refuse held readings: a non-empty hold list exits EXIT_HELD (3) and
    # the cycle stops; the standalone diagnostic replay keeps rc 0.
    argv += ["--refuse-holds"]
    return Step(name="condition2", argv=argv, log=cfg.logs_dir / "condition2.log")


def severe_rate_step(
    cfg: Config, judges: Sequence[Judge], earlier: Sequence[str] = ()
) -> Step:
    argv = [
        cfg.python,
        "scripts/panel/severe_rate.py",
        "--results-root",
        str(cfg.results_root),
        "--before",
        str(cfg.compare_with_tag),
        "--after",
        cfg.tag,
    ]
    for name in [judge.name for judge in judges] + list(earlier):
        argv += ["--judge", name]
    return Step(name="severe_rate", argv=argv, log=cfg.logs_dir / "severe_rate.log")


def plan(cfg: Config) -> List[Step]:
    """Every command the cycle can run, in order. ``--plan`` prints it; the
    run itself goes through the same builders."""
    steps: List[Step] = []
    if cfg.stage in ("all", "pipeline"):
        # The unique directory is allocated only at launch, not during --plan.
        output_root = cfg.cycle_dir.resolve() / "pipeline_runs" / "run-<unique>"
        step = pipeline_output_step(pipeline_step(cfg), output_root)
        if cfg.resume:
            step = pipeline_panel_step(step, Path("<documents not yet finished>"))
        steps.append(step)
    if cfg.stage != "pipeline":
        for judge in cfg.judges:
            if cfg.stage != "consensus":
                steps.append(dry_run_step(cfg, judge))
                steps += [pass_step(cfg, judge, n) for n in range(1, cfg.passes + 1)]
            steps += [consensus_step(cfg, judge, k) for k in cfg.consensus_sizes()]
        if cfg.judges and cfg.passes >= 2:
            # The plan prints before any run: a panel file not written yet
            # leaves no earlier family complete, it does not stop the listing.
            panel_file = cfg.panel_file
            panel = (
                c.read_panel(panel_file) or []
                if panel_file is not None and Path(panel_file).is_file()
                else []
            )
            earlier, _ = earlier_families(
                cfg, [judge.name for judge in cfg.judges], panel
            )
            steps.append(trace_step(cfg, cfg.judges, earlier))
            steps.append(condition2_step(cfg, cfg.judges, earlier))
            if cfg.compare_with_tag:
                steps.append(severe_rate_step(cfg, cfg.judges, earlier))
    return steps


def step_environment(step: Step, repo_root: Path) -> Dict[str, str]:
    """Build the same inherited environment for monitored and ordinary steps."""
    env = dict(os.environ)
    inherited = env.get("PYTHONPATH")
    env["PYTHONPATH"] = str(repo_root) + (os.pathsep + inherited if inherited else "")
    # A user-site package must not shadow the environment's (#2282 A0), and a
    # redirected child must not die encoding its own report.
    env.setdefault("PYTHONNOUSERSITE", "1")
    env.setdefault("PYTHONIOENCODING", "utf-8")
    env.update(step.env)
    return env


def subprocess_runner(step: Step, repo_root: Path = c.REPO_ROOT) -> int:
    """Run a step from the checkout root, its output in its log."""
    step.log.parent.mkdir(parents=True, exist_ok=True)
    env = step_environment(step, repo_root)
    with step.log.open("w", encoding="utf-8") as log:
        return subprocess.run(
            step.argv, cwd=repo_root, env=env, stdout=log, stderr=subprocess.STDOUT
        ).returncode


def run_parallel(runner: Runner, steps: Sequence[Step]) -> List[int]:
    if not steps:
        return []
    with ThreadPoolExecutor(max_workers=len(steps)) as pool:
        return list(pool.map(runner, steps))


# ---------------------------------------------------------------------------
# What the runner reads back
# ---------------------------------------------------------------------------


def git_head(repo_root: Path = c.REPO_ROOT) -> Dict[str, Any]:
    """``head``, ``tree`` and whether tracked files differ from the commit."""

    def git(*args: str) -> str:
        return subprocess.run(
            ["git", *args], cwd=repo_root, capture_output=True, text=True, check=True
        ).stdout.strip()

    return {
        "head": git("rev-parse", "HEAD"),
        "tree": git("rev-parse", "HEAD^{tree}"),
        "dirty": bool(git("status", "--porcelain", "--untracked-files=no")),
    }


def read_credit() -> Optional[Dict[str, Any]]:
    """The OpenRouter credit, or ``None`` when it cannot be read — an unread
    credit is reported as unread, never as zero."""
    try:
        return openrouter_credit.read_credit()
    except openrouter_credit.CreditUnavailable as exc:
        return {"unavailable": str(exc)}


def pipeline_verdict(log: Path) -> Optional[str]:
    """The pipeline's own ``Verdict:`` line (a status, no document text)."""
    if not log.is_file():
        return None
    for line in log.read_text(encoding="utf-8", errors="replace").splitlines():
        if line.startswith("Verdict:"):
            return line.strip()[:160]
    return None


# #3540 — the native-failure watch: ONE source for the three families'
# signatures. The page docs/guides/NATIVE_FAILURES_WATCH.md prints the very
# strings below (test_native_watch_3540 pins that): the grep it documents is
# the grep the runner counts. Exact, case-sensitive — a case-insensitive
# "GIL" matches French words of the prompts, and a Python traceback says
# "most recent call LAST" while only a faulthandler dump says "first".
# A faulthandler dump lists EVERY thread (its thread headers each carry
# "(most recent call first):" — 3 on the real #2080 positive-control dump,
# measured): counting the header would count THREADS, not dumps. The dump
# EVENT is its one-shot "Timeout (" line — exactly one per dump (same
# measurement), and a Python traceback never carries it.
NATIVE_PATTERNS: Dict[str, str] = {
    "teardown_armed": "teardown watchdog armed",
    "teardown_dumps": "Timeout (",
    "pybind11_signature": "pybind11::handle::dec_ref()",
    "fatal_abort": "Fatal Python error",
    "jpype_terminate": "_JTerminate",
}

# A count that meets a family's trigger is reported with the issue that
# named the trigger (ask 4). A report, never a gate: the cycle's exit
# status is unchanged. teardown_armed has NO print issue — its trigger is
# "armed followed by a dump" (the dump counts above), so arming alone is
# the healthy path; "most recent call first" printing #2005/#2080 reflects
# the threads that NAMED this signature (no common cause is asserted).
NATIVE_PRINT_ISSUES: Dict[str, str] = {
    "teardown_dumps": "#2080",
    "pybind11_signature": "#2005",
    "fatal_abort": "#2005",
    "jpype_terminate": "#2894",
}


def native_watch(text: str) -> Dict[str, int]:
    """#3540 ask 3 — count each family's signature in a batch log's text."""
    return {name: text.count(pattern) for name, pattern in NATIVE_PATTERNS.items()}


def native_watch_log(log: Path) -> Dict[str, Any]:
    """The count over a pipeline log — or the ABSENCE named, never a 0."""
    if not log.is_file():
        return {"absent": True}
    return native_watch(log.read_text(encoding="utf-8", errors="replace"))


def report_native_watch(counts: Dict[str, Any]) -> None:
    """#3540 ask 4 — print every count that meets a trigger, with its issue."""
    if counts.get("absent"):
        print("native-watch: no pipeline log — absence recorded, not a zero")
        return
    for name, issue in NATIVE_PRINT_ISSUES.items():
        value = counts.get(name, 0)
        if value:
            print(f"native-watch: {name}={value} (see {issue})")


def missing_zeroshot(cfg: Config, panel: Sequence[str]) -> List[str]:
    """Panel documents without a zero-shot answer: the judge would refuse
    them, after the pipeline was paid."""
    missing = []
    for doc in panel:
        path = cfg.zeroshot_dir / f"{doc}.json"
        try:
            answer = json.loads(path.read_text(encoding="utf-8")).get("answer")
        except (OSError, ValueError, AttributeError):
            answer = None
        if not answer:
            missing.append(doc)
    return missing


def comparator_reading(cfg: Config, panel: Sequence[str]) -> Dict[str, Any]:
    """#4026 — the zero-shot prompt this cycle is judged against, read from
    the arm's stamp on every panel answer (the judge's own reader).

    A directory mixing two prompts raises ``ValueError``: the cycle stops
    here, before the pipeline is paid, instead of at the judge's dry-run
    after it. The reading is recorded in the cycle record under
    ``zeroshot_prompt`` (``jp.ZEROSHOT_PROMPT_KEY``) — the key
    :func:`compared_comparator_prompt` reads back from a compared tag.
    """
    from scripts.dataset import judge_panel as jp

    return jp.zeroshot_prompt_reading(cfg.zeroshot_dir, panel)


def compared_comparator_prompt(cycle_dir: Optional[Path]) -> str:
    """The zero-shot prompt a compared tag was judged against (#4026).

    The name its cycle record carries — the paid record first, the free one
    then — or ``unstamped`` when it carries none: every cycle recorded
    before #4026 was judged against the generic prompt, and the comparison
    reads the two names as one comparator.
    """
    from scripts.dataset import judge_panel as jp

    if cycle_dir is not None:
        for name in (CYCLE_RECORD, FREE_RECORD):
            path = cycle_dir / name
            if not path.is_file():
                continue
            try:
                record = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if isinstance(record, dict):
                return jp.recorded_comparator_prompt(record)
    return jp.UNSTAMPED_PROMPT


def _finished_signature_data(signature: Any) -> bool:
    if not isinstance(signature, dict):
        return False
    outcome = signature.get("outcome")
    return isinstance(outcome, dict) and outcome.get("status") in (
        "ok",
        "non_argumentative",
    )


def finished_signature(path: Path) -> bool:
    """Only a readable signature with a successful outcome is complete.

    The outcome alone: a document with no acts by design (``non_argumentative``)
    and an ordinary success read the same here. #4367 — a PAIR is judged by
    ``finished_pair``, which reads the state under the signature too.
    """
    try:
        return _finished_signature_data(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return False


def empty_act_reason(signature: Any, state: Any) -> Optional[Dict[str, Any]]:
    """#4367 — the empty act and what the writer recorded, or ``None``.

    Two shapes reach here. The batch writes its finding in the outcome
    (``degraded_empty_act``, with the act and the reason). A signature
    written before #4367 says ``ok`` over the same state: the rule is then
    read from the state, as the judge reads it. A cut, a death and a
    document with no acts by design name nothing.
    """
    if not isinstance(signature, dict):
        return None
    outcome = signature.get("outcome")
    if (
        isinstance(outcome, dict)
        and outcome.get("status") == act_health.EMPTY_ACT_STATUS
    ):
        return {
            "act": outcome.get("act"),
            "empty_acts": list(outcome.get("empty_acts") or []),
            "trace": outcome.get("trace"),
            "reason": outcome.get("reason"),
        }
    if (
        not _finished_signature_data(signature)
        or signature.get("document_classification") == "non_argumentative"
    ):
        return None
    return act_health.empty_act_finding(state)


def finished_state(signature: Any, state: Any) -> bool:
    """#4367 — finished is what the outcome says AND what the state holds.

    A signature the batch called finished is not, when the analysis ended
    with an empty act: the judge refuses that state (#3458, #3817), and the
    rule is its own, ``scripts.dataset.act_health`` — one rule, three
    readers. Such a document is drawn again by a resume.
    """
    return (
        _finished_signature_data(signature)
        and empty_act_reason(signature, state) is None
    )


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def finished_pair(signature_path: Path, state_path: Path) -> bool:
    """``finished_state`` over two files; what does not read is not finished."""
    return finished_state(_read_json(signature_path), _read_json(state_path))


def _atomic_write(path: Path, data: bytes) -> None:
    """Publish a complete file in the same directory, never a partial marker."""
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as output:
            temporary = Path(output.name)
            output.write(data)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def harvest_finished(
    cfg: Config,
    panel: Sequence[str],
    started: float,
    source_root: Optional[Path] = None,
) -> List[str]:
    """Keep newly finished pairs without replacing already-kept documents."""
    source_root = source_root if source_root is not None else cfg.kb_root
    cfg.states_dir.mkdir(parents=True, exist_ok=True)
    cfg.signatures_dir.mkdir(parents=True, exist_ok=True)
    copied = []
    for doc in panel:
        state = source_root / "state_dumps" / f"state_full_{doc}.json"
        signature = source_root / "signatures" / f"signature_{doc}.json"
        # #4203 (item 329) — the card's reading travels with the state: it is
        # beside it in the run's output, and beside it in the cycle.
        reading = source_root / "readings" / f"{doc}.json"
        target_state = cfg.states_dir / state.name
        target_signature = cfg.signatures_dir / signature.name
        if target_state.is_file() and finished_pair(target_signature, target_state):
            continue
        try:
            if state.stat().st_mtime < started or signature.stat().st_mtime < started:
                continue
            signature_bytes = signature.read_bytes()
            state_bytes = state.read_bytes()
            # #4367 — the state is read with the outcome: an analysis that
            # ended with an empty act is not a finished pair. Reading it is
            # also what refuses a partial state.
            state_data = json.loads(state_bytes)
            if not finished_state(json.loads(signature_bytes), state_data):
                continue
            # Do not publish bytes changed while reading.
            if (
                signature.read_bytes() != signature_bytes
                or state.read_bytes() != state_bytes
            ):
                continue
            _atomic_write(target_state, state_bytes)
            # A complete signature is the completion marker; publish it last.
            _atomic_write(target_signature, signature_bytes)
            if reading.is_file():
                cfg.readings_dir.mkdir(parents=True, exist_ok=True)
                _atomic_write(cfg.readings_dir / reading.name, reading.read_bytes())
        except (OSError, ValueError):
            continue
        copied.append(doc)
    return copied


def harvest(
    cfg: Config,
    panel: Sequence[str],
    started: float,
    source_root: Optional[Path] = None,
) -> Dict[str, List[str]]:
    """Keep any remaining finished pairs and count without replacing copies.

    ``missing`` includes absent, unreadable and unsuccessful pairs; ``stale``
    identifies source pairs older than the start. Either stops the cycle.
    #4367 — a pair whose analysis ended with an empty act counts as missing,
    whether the batch wrote it ``ok`` or under its own status.
    """
    source_root = source_root if source_root is not None else cfg.kb_root
    harvest_finished(cfg, panel, started, source_root)
    report: Dict[str, List[str]] = {"copied": [], "missing": [], "stale": []}
    for doc in panel:
        state = cfg.states_dir / f"state_full_{doc}.json"
        signature = cfg.signatures_dir / f"signature_{doc}.json"
        if state.is_file() and finished_pair(signature, state):
            report["copied"].append(doc)
            continue
        sources = (
            source_root / "state_dumps" / state.name,
            source_root / "signatures" / signature.name,
        )
        try:
            stale = all(p.is_file() for p in sources) and any(
                p.stat().st_mtime < started for p in sources
            )
        except OSError:
            stale = False
        report["stale" if stale else "missing"].append(doc)
    return report


def kept_documents(cfg: Config, panel: Sequence[str]) -> List[str]:
    """Panel documents the cycle holds finished: a state whose analysis did
    not end with an empty act, and a signature whose outcome is ``ok`` or
    ``non_argumentative`` (#4367 — the judge's rule, read on the state)."""
    return [
        doc
        for doc in panel
        if finished_pair(
            cfg.signatures_dir / f"signature_{doc}.json",
            cfg.states_dir / f"state_full_{doc}.json",
        )
    ]


def empty_act_documents(
    cfg: Config, panel: Sequence[str], source_root: Optional[Path] = None
) -> List[Dict[str, Any]]:
    """#4367 — the panel's documents whose analysis ended with an empty act,
    each with the act and what the writer recorded.

    Two places hold a document's pair: the cycle (what it keeps) and the
    run's output (what it just drew). The cycle's pair is read first — when
    both read, it is the one a finished pair was copied over.
    """
    source_root = source_root if source_root is not None else cfg.kb_root
    found: List[Dict[str, Any]] = []
    for doc in panel:
        pairs = (
            (cfg.signatures_dir, cfg.states_dir),
            (source_root / "signatures", source_root / "state_dumps"),
        )
        for signature_dir, state_dir in pairs:
            signature = _read_json(signature_dir / f"signature_{doc}.json")
            state = _read_json(state_dir / f"state_full_{doc}.json")
            if signature is None or state is None:
                continue
            finding = empty_act_reason(signature, state)
            if finding is not None:
                found.append({"document": doc, **finding})
            break
    return found


def map_missing_documents(
    cfg: Config, documents: Sequence[str]
) -> List[Dict[str, Any]]:
    """#4367 — finished documents whose card was not read. #4257 keeps them
    finished (their acts are whole); the record says which, and why. A run
    that asked for no card carries none, and names nothing."""
    found: List[Dict[str, Any]] = []
    for doc in documents:
        signature = _read_json(cfg.signatures_dir / f"signature_{doc}.json")
        card = signature.get("argument_map") if isinstance(signature, dict) else None
        if isinstance(card, dict) and card.get("status") != "completed":
            found.append(
                {
                    "document": doc,
                    "status": card.get("status"),
                    "cause": card.get("cause"),
                }
            )
    return found


def close_cut_run(
    cfg: Config, panel: Sequence[str], runs: List[Dict[str, Any]]
) -> bool:
    """Close a run whose writer died before its record, keeping what it had
    finished and not yet copied. The caller holds proof the writer is gone."""
    run = pipeline_resume.cut_run(runs)
    if run is None:
        return False
    harvest_finished(cfg, panel, run["started_ts"], Path(run["output_root"]))
    run["stopped"] = pipeline_resume.WRITER_GONE
    run["documents"] = pipeline_resume.not_yet_attributed(
        kept_documents(cfg, panel), runs[:-1]
    )
    return True


def length_stop_phases(states_dir: Path, docs: Sequence[str]) -> List[str]:
    """Phase names whose harvested states count replies cut at the token cap
    (#3658 ask 2) — ``length_stops > 0`` in a state's ``llm_usage``.

    Reads the states this cycle just harvested (the copies, not the kb
    originals), unions the names across documents, sorts them. Only names:
    the counts stay in the state, where the reader who needs them looks. A
    missing or unreadable state is skipped — the harvest already named
    missing documents as its own stop.
    """
    phases = set()
    for doc in docs:
        try:
            usage = json.loads(
                (states_dir / f"state_full_{doc}.json").read_text(encoding="utf-8")
            ).get("llm_usage")
        except (OSError, ValueError, AttributeError):
            continue
        if not isinstance(usage, dict):
            continue
        for phase, bucket in usage.items():
            if isinstance(bucket, dict) and bucket.get("length_stops"):
                phases.add(str(phase))
    return sorted(phases)


def skipped_phases(states_dir: Path, docs: Sequence[str]) -> Dict[str, int]:
    """Phases a harvested state names ``skipped: …`` on, per document (#3667 ask 2).

    The phase table records ``completed`` over a skipped output (the c21
    split); this reads the OUTPUT — ``formal_synthesis_reports[*].phase_results
    .<phase>.status`` — and counts, per phase, the documents where at least
    one report skips it. Names and counts only: never a reason string, which
    could carry document text. A missing or unreadable state is skipped — the
    harvest already named missing documents as its own stop.
    """
    counts: Dict[str, int] = {}
    for doc in docs:
        try:
            state = json.loads(
                (states_dir / f"state_full_{doc}.json").read_text(encoding="utf-8")
            )
        except (OSError, ValueError):
            continue
        reports = state.get("formal_synthesis_reports")
        if not isinstance(reports, list):
            continue
        seen = set()
        for report in reports:
            if not isinstance(report, dict):
                continue
            results = report.get("phase_results")
            if not isinstance(results, dict):
                continue
            for phase, result in results.items():
                if (
                    isinstance(result, dict)
                    and str(result.get("status", "")).startswith("skipped:")
                    and phase not in seen
                ):
                    seen.add(phase)
                    counts[phase] = counts.get(phase, 0) + 1
    return dict(sorted(counts.items()))


def report_skipped_phases(counts: Dict[str, int]) -> None:
    """End-of-cycle print of :func:`skipped_phases` — a report, never a gate."""
    for phase, count in counts.items():
        print(f"skipped-phases: {phase} on {count} document(s)")


def recorded_pipeline(cfg: Config) -> Optional[Dict[str, Any]]:
    """What the pipeline stage recorded for this cycle — the commit its states
    were produced at, its exit code, the harvest — or ``None`` for a cycle
    harvested without the runner."""
    try:
        record = json.loads(
            (cfg.cycle_dir / PIPELINE_RECORD).read_text(encoding="utf-8")
        )
    except (OSError, ValueError):
        return None
    return record if isinstance(record, dict) else None


def judged_text_record(cfg: Config) -> Optional[Dict[str, Any]]:
    """The cycle's frozen judged text, as the cycle record carries it.

    #4169 — the freeze is written by the first judged pass of the tag, and
    the record says WHICH text every pass of this cycle read: the
    fingerprints are the ones the passes' own records carry, so a reading
    built later on the cycle's states can be tied to the text it judged.
    ``None`` for a cycle that judged nothing yet.
    """
    from scripts.dataset.judge_panel import JUDGED_TEXT_MANIFEST

    manifest_path = cfg.judged_text_dir / JUDGED_TEXT_MANIFEST
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(manifest, dict):
        return None
    return {
        "dir": str(cfg.judged_text_dir),
        "frozen_at": manifest.get("frozen_at"),
        "documents": manifest.get("documents"),
    }


def pipeline_problem(record: Mapping[str, Any]) -> Optional[str]:
    """Why a pipeline run cannot be judged, or ``None``. One rule for the run
    that just ended and for the record a resumed cycle reads back."""
    runs = record.get("runs")
    writer_gone = False
    if runs is not None:
        if not isinstance(runs, list) or not runs:
            return "pipeline runs missing or malformed"
        expected = record.get("head")
        mixed = "HEAD changed between or during pipeline runs"
        if not expected or any(
            not isinstance(run, dict) or run.get("head") != expected for run in runs
        ):
            return mixed
        moved = [
            run.get("head_after") != expected
            # A writer that died left no end to read: only its start is known.
            and not (
                run.get("head_after") is None
                and run.get("stopped") == pipeline_resume.WRITER_GONE
            )
            for run in runs
        ]
        # A move during the last run that the record itself shows is named
        # below, with both commits.
        if any(moved[:-1]) or (moved[-1] and record.get("head_after") == expected):
            return mixed
        writer_gone = runs[-1].get("stopped") == pipeline_resume.WRITER_GONE
    rc, harvested = record.get("rc"), record.get("harvest") or {}
    complete = (
        isinstance(harvested, dict)
        and all(harvested.get(key) == 0 for key in ("missing", "stale"))
        and bool(harvested.get("copied"))
    )
    if record.get("memory_stop") and not complete:
        return f"pipeline memory stop: {record['memory_stop']}; harvest incomplete"
    if rc != 0 and not record.get("memory_stop") and not (writer_gone and complete):
        return (
            f"pipeline exit {rc}: no paid judge on a failed batch (R1149)"
            f"{_empty_act_note(record)}"
        )
    before, after = str(record.get("head")), str(record.get("head_after"))
    if before != after:
        return (
            f"HEAD moved during the pipeline ({before[:9]} -> {after[:9]}): "
            "the documents did not all run the same code"
        )
    if harvested.get("missing") or harvested.get("stale"):
        return (
            f"harvest incomplete: {harvested.get('missing')} missing, "
            f"{harvested.get('stale')} older than the run{_empty_act_note(record)}"
        )
    return None


def _empty_act_note(record: Mapping[str, Any]) -> str:
    """#4367 — the end of a problem message, naming the documents whose
    analysis ended with an empty act; empty when there are none.

    "No paid judge on a failed batch" and "harvest incomplete" do not say
    what to do next: these documents are not broken, they are unfinished,
    and a resume draws them again.
    """
    empty_act = record.get("empty_act")
    if not isinstance(empty_act, list) or not empty_act:
        return ""
    named = ", ".join(
        (
            "{} ({})".format(item.get("document"), item.get("act"))
            if isinstance(item, dict)
            else str(item)
        )
        for item in empty_act
    )
    return (
        f" — {len(empty_act)} document(s) ended with an empty act: {named}; "
        "a resume draws them again"
    )


def unharvested(cfg: Config, panel: Sequence[str]) -> List[str]:
    """Panel documents the cycle holds no state or signature for."""
    return [
        doc
        for doc in panel
        if not (cfg.states_dir / f"state_full_{doc}.json").is_file()
        or not (cfg.signatures_dir / f"signature_{doc}.json").is_file()
    ]


# Only known non-secret switches are recorded. Unknown prefixed settings are
# refused rather than silently omitted or copied into a public run record.
_PIPELINE_ARM_SWITCHES = frozenset(
    {
        "ARGUMENTATION_ACT1_VOTE_APPENDIX",
        "ARGUMENTATION_ARGUMENT_MAP",
        "ARGUMENTATION_BLIND_SPOT_CHECK",
        "ARGUMENTATION_BUDGET_PRIORITY",
        "ARGUMENTATION_CARRYING_FALLACIES",
        "ARGUMENTATION_DOCUMENT_REPLY",
        "ARGUMENTATION_OBJECTION_AIM",
        "ARGUMENTATION_FORMAL_PRIORITY",
        "ARGUMENTATION_OPENING_CHECK",
        "ARGUMENTATION_READ_FIRST",
        "ARGUMENTATION_RESTS_ON",
        "ARGUMENTATION_SKIP_PHASES",
        "ARGUMENTATION_SPEAKER_PARTY_CHECK",
        "ARGUMENTATION_UNIT_CUT",
        "ARGUMENTATION_WIDENET_OCCURRENCES",
        "ARGUMENTATION_WRITERS_DOCUMENT_ONLY",
        "TAXONOMY_REGIME",
    }
)


def pipeline_identity(
    panel_file: Path, head: str, environment: Mapping[str, str]
) -> Dict[str, Any]:
    """Record only non-secret settings that define a pipeline draw."""
    unknown = sorted(
        name
        for name in environment
        if name.startswith("ARGUMENTATION_") and name not in _PIPELINE_ARM_SWITCHES
    )
    if unknown:
        raise ValueError(f"unclassified pipeline settings: {', '.join(unknown)}")
    names = (
        _PIPELINE_ARM_SWITCHES
        | set(act_pins.ACTING_PINS)
        | {
            "OPENAI_CHAT_MODEL_ID",
            "OPENROUTER_CHAT_MODEL_ID",
            "ANTHROPIC_CHAT_MODEL_ID",
            "LLM_FORCE_SAMPLING_PARAMS",
            "LLM_WALL_CLOCK_SCALE",
        }
    )
    return {
        "head": head,
        "panel_sha256": hashlib.sha256(panel_file.read_bytes()).hexdigest(),
        "settings": {name: environment.get(name) for name in sorted(names)},
        "openrouter_enabled": bool(
            environment.get("OPENROUTER_BASE_URL")
            and environment.get("OPENROUTER_API_KEY")
        ),
        "anthropic_key_present": bool(
            (environment.get("ANTHROPIC_API_KEY") or "").strip()
        ),
    }


def pipeline_environment(repo_root: Path) -> Dict[str, str]:
    """Resolve the child's dotenv and exported environment with shell precedence."""
    from dotenv.main import DotEnv

    dotenv_path = repo_root / ".env"
    # Match load_dotenv's override=False, including interpolation precedence.
    values = DotEnv(dotenv_path, override=False).dict() if dotenv_path.is_file() else {}
    result = {key: value for key, value in values.items() if value is not None}
    result.update(os.environ)
    return result


def identity_changes(before: Mapping[str, Any], after: Mapping[str, Any]) -> List[str]:
    """Name changed fields without ever returning their values."""
    differences = [
        name
        for name in (
            "head",
            "panel_sha256",
            "openrouter_enabled",
            "anthropic_key_present",
        )
        if name not in before or name not in after or before[name] != after[name]
    ]
    left, right = before.get("settings"), after.get("settings")
    if not isinstance(left, dict) or not isinstance(right, dict):
        return differences + ["settings missing"]
    differences.extend(
        name
        for name in sorted(left.keys() | right.keys())
        if name not in left or name not in right or left[name] != right[name]
    )
    return differences


def seat_environment() -> Dict[str, str]:
    """The environment the pipeline's acts will run in, pin by pin.

    The pipeline child loads the checkout's ``.env`` itself
    (``run_corpus_batch``), and an exported value wins over the file — so
    the reading has to be the same one, or it would describe another seat
    than the one that answers. Only the sampling pins are read: settings,
    never a passage, and never a secret.
    """
    env = {
        name: os.environ[name] for name in act_pins.ACTING_PINS if name in os.environ
    }
    try:
        from dotenv import dotenv_values

        values = dotenv_values(c.REPO_ROOT / ".env")
    except Exception:  # noqa: BLE001 — no file, no parser: the shell alone
        values = {}
    for name in act_pins.ACTING_PINS:
        if name not in env and values.get(name) is not None:
            env[name] = str(values[name])
    return env


def act_pin_comparison(cfg: Config) -> Dict[str, Any]:
    """What this seat's acts and analysis are sampled under, against the tag's.

    #3851 read the acts. #3907 ask 3 adds the **analysis** regime, which a
    replay tag does not own: a replay re-ran the acts only, so its analysis
    ran under its **source tag** (:func:`act_pins.analysis_reading` follows
    it). Both faces are read from this seat's environment and from the
    tag's own files — never from a paid call — so the comparison is settled
    **before** the first one. Three outcomes per face and never two:
    ``equal``, ``mismatch`` (a certain difference) and ``undecidable`` (a
    record that names no value). Only a certain mismatch stops the cycle,
    and only when the run does not declare the change.

    The declaration is **this invocation's** word. The cycle's own record
    carries it forward to the stages that follow (the condition-2 counter),
    but a stale declaration must not refuse a later run whose pins agree.
    A pin explains a declaration if **either** face differs on it: the
    analysis regime is not visible in the act pins, so declaring it must
    not read as a declaration that names no change.
    """
    ours = act_pins.env_pins(seat_environment())
    compared = cfg.previous_cycle_dir
    theirs = (
        act_pins.tag_pins(compared)
        if compared is not None
        else act_pins.TagReading({}, "no compared tag")
    )
    declared = tuple(cfg.declared_pin_changes)
    outcome = act_pins.compare_maps(ours, theirs.pins)
    # #3907 ask 3 — the thinking pair is read **effectively**: the pin applied
    # to each act phase through its scope, never the raw pin alone (a scope
    # that lists the acts pins them exactly as an unscoped pin does). The
    # other pins apply to every call alike and are read raw.
    ours_act = act_pins.act_regime(ours)
    theirs_act = act_pins.act_regime(theirs.pins)
    act_outcome, act_names = act_pins.compare_act_regimes(ours_act, theirs_act)
    ours_regime = act_pins.regime_of(ours, source="this seat")
    theirs_regime = (
        act_pins.analysis_reading(compared, cfg.results_root)
        if compared is not None
        else act_pins.Regime(None, source="no compared tag")
    )
    analysis_outcome = act_pins.compare_regimes(ours_regime, theirs_regime)
    faces = [
        {
            "name": "acts",
            "outcome": act_outcome,
            "declarable": act_names,
            "clause": (
                "the act phases' effective regime differs from the compared "
                f"tag {cfg.compare_with_tag}: this seat "
                f"{act_pins.describe_act_regime(ours_act)}; "
                f"{cfg.compare_with_tag} "
                f"{act_pins.describe_act_regime(theirs_act)}"
            ),
        }
    ]
    for name in act_pins.ACTING_PINS:
        if name in act_pins.ANALYSIS_PINS:
            continue
        faces.append(
            {
                "name": name,
                "outcome": outcome.get(name, act_pins.UNDECIDABLE),
                "declarable": (name,),
                "clause": (
                    f"{name} (this seat: {ours[name].describe()}; "
                    f"{cfg.compare_with_tag}: "
                    f"{theirs.pins[name].describe() if name in theirs.pins else 'not recorded'})"
                ),
            }
        )
    faces.append(
        {
            "name": "analysis",
            "outcome": analysis_outcome,
            "declarable": (act_pins.THINKING_PIN,),
            "clause": (
                f"the ANALYSIS phases of {cfg.compare_with_tag} ran under "
                f"{theirs_regime.describe()} ({theirs_regime.source}), and "
                f"this seat's would run under {ours_regime.describe()} — a "
                "replay tag's analysis belongs to its source tag, not to the "
                "acts it re-ran"
            ),
        }
    )
    mismatched_faces = [face for face in faces if face["outcome"] == act_pins.MISMATCH]
    undeclared_faces = [
        face
        for face in mismatched_faces
        if not any(name in declared for name in face["declarable"])
    ]
    explained = {name for face in mismatched_faces for name in face["declarable"]}
    agreed = {
        name
        for face in faces
        if face["outcome"] == act_pins.EQUAL
        for name in face["declarable"]
    }
    mismatched: List[str] = []
    for face in mismatched_faces:
        name = face["declarable"][0]
        if name not in mismatched:
            mismatched.append(name)
    spurious = [name for name in declared if name not in explained and name in agreed]
    unknown = list(act_pins.undecidable(outcome))
    refusal: Optional[str] = None
    if undeclared_faces:
        names = []
        for face in undeclared_faces:
            name = face["declarable"][0]
            if name not in names:
                names.append(name)
        refusal = (
            "the sampling regime differs from the compared tag "
            f"{cfg.compare_with_tag} on "
            + ", ".join(names)
            + ": "
            + ". ".join(face["clause"] for face in undeclared_faces)
            + ". Declare the change with --declare-act-pin-change "
            + ", ".join(names)
            + " (a declared change starts a new condition-2 series), or "
            "compare with another tag."
        )
    elif spurious:
        refusal = (
            "the declared act pin change names "
            + ", ".join(spurious)
            + f", and this seat and the compared tag {cfg.compare_with_tag} "
            "agree on it: there is no change to declare, and a declaration "
            "that names none must not open a series."
        )
    return {
        "compared_tag": cfg.compare_with_tag,
        "compared_source": theirs.source,
        "outcome": outcome,
        "mismatches": mismatched,
        "undecidable": unknown,
        "declared": list(declared),
        "ours": {name: ours[name].describe() for name in act_pins.ACTING_PINS},
        "theirs": {
            name: (theirs.pins[name].describe() if name in theirs.pins else "unknown")
            for name in act_pins.ACTING_PINS
        },
        # #3907 ask 3 — the two effective faces, beside the raw pin outcome:
        # the acts' per-phase thinking, and where the analysis ran.
        "faces": {face["name"]: face["outcome"] for face in faces},
        "acts": {
            "outcome": act_outcome,
            "ours": act_pins.describe_act_regime(ours_act),
            "theirs": act_pins.describe_act_regime(theirs_act),
        },
        "analysis": {
            "outcome": analysis_outcome,
            "ours": ours_regime.describe(),
            "theirs": theirs_regime.describe(),
            "read_from": theirs_regime.source,
            "problems": list(theirs_regime.problems),
        },
        "refused": refusal,
    }


def pass_complete(out_dir: Path, panel: Sequence[str]) -> bool:
    """A pass that judged the whole panel, by the judge's own rule."""
    from scripts.dataset import judge_panel as jp

    meta_path = out_dir / jp.META_FILENAME
    if not meta_path.is_file():
        return False
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return False
    if "resume_identity" in meta and (
        meta.get("finalized") is not True or not (out_dir / "TABLE.md").is_file()
    ):
        return False
    rows = []
    for doc in panel:
        path = out_dir / f"{doc}.json"
        if not path.is_file():
            return False
        try:
            row = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            return False
        if "resume_identity" in meta and (
            row.get("opaque_id") != doc
            or row.get("record_run", {}).get("identity") != meta["resume_identity"]
            or meta.get("record_runs", {}).get(doc) != row.get("record_run")
        ):
            return False
        rows.append(row)
    failed, truncated = jp.unjudged_documents(rows)
    return not failed and not truncated


class Status:
    """The cycle's events, one JSON line each, printed as they happen.

    The judge families run side by side and write here: one event at a time,
    or a line lands inside another and its reader passes over both (#4455).
    """

    def __init__(self, path: Path, now: Callable[[], float] = time.time) -> None:
        self.path, self.now = path, now
        self.events: List[Dict[str, Any]] = []
        self._one_writer = threading.Lock()

    def stamp(self) -> str:
        return datetime.fromtimestamp(self.now(), timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )

    def event(self, name: str, **fields: Any) -> None:
        with self._one_writer:
            record = {"at": self.stamp(), "event": name, **fields}
            line = json.dumps(record, ensure_ascii=False)
            self.events.append(record)
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as handle:
                handle.write(line + "\n")
            print(line, flush=True)


# ---------------------------------------------------------------------------
# The cycle
# ---------------------------------------------------------------------------


def run_family(
    cfg: Config, judge: Judge, panel: Sequence[str], runner: Runner, status: Status
) -> Dict[str, Any]:
    """One judge family: dry-run, passes, consensus."""
    result: Dict[str, Any] = {
        "model": judge.model,
        "batch": judge.batch,
        "max_tokens": judge.max_tokens,
        "strict": judge.strict,
        "serial": judge.serial,
        "stream": judge.stream,
        "passes": {},
        "consensus": {},
        "ok": False,
    }
    numbers = list(range(1, cfg.passes + 1))
    todo = []
    for number in numbers:
        if pass_complete(cfg.pass_dir(judge, number), panel):
            result["passes"][f"p{number}"] = "already complete"
            status.event("pass_skipped_complete", judge=judge.name, n=number)
        else:
            todo.append(number)
    if todo and cfg.stage == "consensus":
        # The stage that pays nothing: it reads the passes that exist.
        result["stopped"] = f"incomplete pass(es) {todo}: --stage consensus pays none"
        status.event("family_incomplete", judge=judge.name, passes=todo)
        return result
    if todo:
        rc = runner(dry_run_step(cfg, judge, todo[0]))
        status.event("judge_dry_run", judge=judge.name, rc=rc)
        if rc != 0:
            result["stopped"] = f"dry-run exit {rc}: no paid pass"
            return result
        # A batch family gains nothing by waiting on its first pass; a
        # synchronous one pays five more passes on whatever broke the first.
        # #3929 — a serial family runs every pass alone: its route refuses
        # concurrent calls (z.ai 1302), and a failed pass stops the rest.
        if judge.batch:
            groups = [todo]
        elif judge.serial:
            groups = [[number] for number in todo]
        else:
            groups = [todo[:1], todo[1:]]
        for group in groups:
            steps = [pass_step(cfg, judge, number) for number in group]
            for number, rc in zip(group, run_parallel(runner, steps)):
                result["passes"][f"p{number}"] = rc
                status.event("judge_pass", judge=judge.name, n=number, rc=rc)
            if any(result["passes"][f"p{number}"] != 0 for number in group):
                break
    incomplete = [
        number
        for number in numbers
        if not pass_complete(cfg.pass_dir(judge, number), panel)
    ]
    if incomplete:
        result["stopped"] = f"incomplete pass(es) {incomplete}: no consensus"
        status.event("family_incomplete", judge=judge.name, passes=incomplete)
        return result
    for size in cfg.consensus_sizes():
        step = consensus_step(cfg, judge, size)
        rc = runner(step)
        result["consensus"][f"cons{size}"] = rc
        status.event(
            "consensus",
            judge=judge.name,
            size=size,
            rc=rc,
            compared="--compare-with" in step.argv,
        )
    result["ok"] = all(rc == 0 for rc in result["consensus"].values())
    return result


def computed_pipeline_spend(
    states_dir: Path,
    documents: Sequence[str],
    harvested: Optional[Sequence[str]] = None,
) -> Dict[str, Any]:
    """Sum priced state usage; incomplete inputs cannot become a cycle total."""
    missing: List[str] = []
    priced: List[float] = []
    unpriced: Dict[str, int] = {}
    unverified: Dict[str, int] = {}
    for doc in documents:
        if harvested is not None and doc not in harvested:
            missing.append(doc)
            continue
        try:
            state = json.loads(
                (states_dir / f"state_full_{doc}.json").read_text(encoding="utf-8")
            )
            usage = state.get("llm_usage") or {}
            value = usage.get("computed_cost_usd")
        except (OSError, ValueError, AttributeError):
            usage, value = {}, None
        if (
            isinstance(value, (int, float))
            and not isinstance(value, bool)
            and math.isfinite(value)
            and value >= 0
        ):
            priced.append(value)
        else:
            missing.append(doc)
        if not isinstance(usage, dict):
            usage = {}
        for key, counts in (
            ("unpriced_calls", unpriced),
            ("unverified_price_calls", unverified),
        ):
            values = usage.get(key) or {}
            if isinstance(values, dict):
                for model, count in values.items():
                    if (
                        isinstance(count, int)
                        and not isinstance(count, bool)
                        and count >= 0
                    ):
                        counts[model] = counts.get(model, 0) + count
    return {
        "source": "computed from tokens and price table, not provider credit",
        "computed_spent_usd": (
            round(sum(priced), 6) if documents and not missing else None
        ),
        "states_summed": len(priced),
        "states_expected": len(documents),
        "states_without_cost": missing,
        "unpriced_calls": unpriced,
        "unverified_price_calls": unverified,
    }


def _attempt_matches_document(
    attempts: Sequence[Dict[str, Any]], attempt_id: Any, document_id: str
) -> bool:
    if not attempt_id:
        return False
    for attempt in reversed(attempts):
        if attempt.get("document_id") == document_id:
            return attempt.get("attempt_id") == attempt_id
    return False


def judge_attempts(cfg: Config, panel: Sequence[str]) -> Dict[str, Any]:
    """Count recorded attempts, refusing incomplete or malformed histories."""
    from scripts.dataset import judge_panel as jp

    families: Dict[str, Any] = {}
    for judge in cfg.judges:
        entries: List[Dict[str, Any]] = []
        kept = 0
        # A pass must have finalized metadata and a complete synchronous ledger.
        measured = cfg.passes > 0
        for number in range(1, cfg.passes + 1):
            directory = cfg.pass_dir(judge, number)
            try:
                state = json.loads(
                    (directory / "attempts-state.json").read_text(encoding="utf-8")
                )
                meta = json.loads((directory / "META.json").read_text(encoding="utf-8"))
                lines = (
                    (directory / "attempts.jsonl")
                    .read_text(encoding="utf-8")
                    .splitlines()
                )
                rows = [json.loads(line) for line in lines]
                ids = [row["attempt_id"] for row in rows]
                if (
                    not state.get("complete")
                    or meta.get("finalized") is not True
                    or not isinstance(meta.get("record_runs"), dict)
                    or state.get("pending")
                    or state.get("journal")
                    != jp._attempt_journal_fingerprint(directory / "attempts.jsonl")
                    or not ids
                    or len(ids) != len(set(ids))
                ):
                    raise ValueError("incomplete ledger")
                if any(
                    row["resume_identity"] != meta["resume_identity"]
                    or row["document_id"] not in panel
                    or not row["invocation_id"]
                    for row in rows
                ):
                    raise ValueError("invalid attempt provenance")
                for doc in panel:
                    row_path = directory / f"{doc}.json"
                    if not row_path.is_file() and any(
                        attempt["document_id"] == doc for attempt in rows
                    ):
                        raise ValueError("attempt has no finalized document row")
                    if row_path.is_file():
                        final = json.loads(row_path.read_text(encoding="utf-8"))
                        record_run = final.get("record_run")
                        if (
                            final.get("opaque_id") != doc
                            or not isinstance(record_run, dict)
                            or record_run.get("identity") != meta["resume_identity"]
                            or meta["record_runs"].get(doc) != record_run
                        ):
                            raise ValueError("final row provenance is inconsistent")
                        if not _attempt_matches_document(
                            rows, final.get("attempt_id"), doc
                        ):
                            raise ValueError(
                                "final row is not linked to its document's attempt"
                            )
                        if not any(jp.unjudged_documents([final])):
                            kept += 1
                entries.extend(rows)
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                measured = False

        def _retried(entry: Dict[str, Any]) -> bool:
            wait = entry.get("wait_seconds")
            return wait is not None and wait <= jp.MAX_RATE_LIMIT_WAIT_SECONDS

        refused: Dict[str, int] = {}
        before_limit: Dict[str, int] = {}
        stopped: Set[str] = set()
        for entry in entries:
            kind = entry.get("error_kind")
            if kind:
                refused[kind] = refused.get(kind, 0) + 1
            invocation = entry["invocation_id"]
            if invocation not in stopped:
                before_limit.setdefault(invocation, 0)
                if entry.get("status_code") == 200:
                    # A returned response consumes capacity even if the judge
                    # later refuses it or the answer is empty.
                    before_limit[invocation] += 1
                elif kind == "usage_limit_429" or (
                    # Read on the status, so a journal written before the
                    # rate-limit kind existed is counted too. A rate limit met
                    # before any served call says the window has not opened
                    # yet; after one, it closes the window unless the judge
                    # waited and called again (#4055).
                    entry.get("status_code") == 429
                    and before_limit[invocation]
                    and not _retried(entry)
                ):
                    stopped.add(invocation)
        families[judge.name] = {
            "status": "measured" if measured else "unmeasured",
            "calls": len(entries) if measured else None,
            "kept": kept if measured else None,
            "refused_by_kind": refused if measured else None,
            "served_before_limit": before_limit if measured else None,
            # Whether a refusal closed the window: without one, the count above
            # is a lower bound of the window's capacity.
            "limit_reached": (
                {invocation: invocation in stopped for invocation in before_limit}
                if measured
                else None
            ),
        }
    return families


def judge_stage_spend(cfg: Config, panel: Sequence[str]) -> Dict[str, Any]:
    """Price the stored pass records, not an inferred provider bill."""
    priced: List[float] = []
    unpriced = 0
    for judge in cfg.judges:
        for number in range(1, cfg.passes + 1):
            for doc in panel:
                try:
                    row = json.loads(
                        (cfg.pass_dir(judge, number) / f"{doc}.json").read_text(
                            encoding="utf-8"
                        )
                    )
                    cost = row.get("judge_cost")
                except (OSError, ValueError, AttributeError):
                    cost = None
                if (
                    isinstance(cost, (int, float))
                    and not isinstance(cost, bool)
                    and math.isfinite(cost)
                    and cost >= 0
                ):
                    priced.append(cost)
                else:
                    unpriced += 1
    return {
        "source": "sum of surviving judge records; excludes overwritten attempts",
        "stored_records_cost_usd": (
            round(sum(priced), 6) if priced and not unpriced else None
        ),
        "computed_spent_usd": None,
        "priced_records": len(priced),
        "unpriced_records": unpriced,
        "status": "unmeasured",
        "reason": "actual spend cannot be reconstructed from surviving rows",
    }


def refuse_existing_pipeline(cfg: Config) -> None:
    """Refuse a second launch, including an incomplete prior start event.

    Two writers at once are the writer lock's business, not this check's.
    """
    if (cfg.cycle_dir / PIPELINE_RECORD).exists():
        raise ValueError(
            "pipeline already started for this cycle; no automatic relaunch "
            "(--resume runs what it has not finished)"
        )
    for directory in (cfg.states_dir, cfg.signatures_dir):
        if directory.is_dir() and any(directory.iterdir()):
            raise ValueError("cycle already contains artifacts; no automatic relaunch")
    path = cfg.cycle_dir / "status.jsonl"
    if path.exists():
        try:
            with path.open(encoding="utf-8") as source:
                for line in source:
                    event = json.loads(line)
                    if not isinstance(event, dict):
                        raise ValueError("invalid status event")
                    if event.get("event") in ("pipeline_start", "pipeline"):
                        raise ValueError("pipeline already started for this cycle")
        except (OSError, ValueError) as exc:
            raise ValueError(f"cannot safely launch pipeline: {exc}") from exc


def run_cycle(
    cfg: Config,
    runner: Runner = subprocess_runner,
    credit: Callable[[], Optional[Dict[str, Any]]] = read_credit,
    head: Callable[[], Dict[str, Any]] = git_head,
    now: Callable[[], float] = time.time,
) -> Dict[str, Any]:
    """Run the cycle; the returned summary is what ``cycle.json`` holds."""
    memory_limits = cfg.min_available_gb is not None or cfg.max_commit_gb is not None
    if (
        memory_limits
        and cfg.stage in ("all", "pipeline")
        and runner is not subprocess_runner
    ):
        raise ValueError("memory limits require the built-in subprocess runner")
    if cfg.stage in ("all", "pipeline") and runner is subprocess_runner:
        pipeline_monitor.validate_monitor_options(
            cfg.min_available_gb, cfg.max_commit_gb
        )
    c.ensure_gitignored(cfg.cycle_dir, cfg.repo_root)
    previous: Optional[Dict[str, Any]] = None
    if cfg.stage in ("all", "pipeline"):
        if cfg.resume:
            previous = recorded_pipeline(cfg)
            if previous is None:
                raise ValueError("--resume: no readable pipeline record for this tag")
        else:
            refuse_existing_pipeline(cfg)
    # The campaign's one parser: it raises on a missing or empty panel file.
    panel = c.read_panel(cfg.panel_file) or []
    status = Status(cfg.cycle_dir / "status.jsonl", now)
    # The steps this invocation actually ran and paid for (#3611): the record
    # of an invocation that ran none of them (a re-consolidation, a resume
    # whose passes are all stored, a cycle stopped before its first step)
    # must not replace the record of an invocation that did.
    paid_steps: List[str] = []

    def dispatch(step: Step) -> int:
        if step.paid:
            paid_steps.append(step.name)
        return runner(step)

    at_start = head()
    summary: Dict[str, Any] = {
        "tag": cfg.tag,
        "stage": cfg.stage,
        "command": "python scripts/panel/run_cycle.py " + " ".join(sys.argv[1:]),
        "started": status.stamp(),
        **at_start,
        "panel_file": str(cfg.panel_file),
        "panel_size": len(panel),
        "zeroshot_dir": str(cfg.zeroshot_dir),
        "passes": cfg.passes,
        "judges": {},
        "stopped": None,
        "exit_code": EXIT_OK,
    }

    def finish(stopped: Optional[str], code: int) -> Dict[str, Any]:
        after = credit()
        summary["credit_after"] = after
        before = summary.get("credit_before")
        # The provider's two counters, each under a name that says which field
        # it reads. The spend is the FALL of the credit: the ``usage`` counter
        # moves by a fraction of it, and on one paid run did not move at all
        # (#3561). When the two disagree by more than the stated margin, the
        # record says so instead of carrying one of them silently.
        usage_delta = openrouter_credit.usage_delta_between(before, after)
        credit_delta = openrouter_credit.limit_remaining_delta_between(before, after)
        spent = openrouter_credit.credit_fall_between(before, after)
        summary["openrouter_usage_delta"] = usage_delta
        summary["openrouter_limit_remaining_delta"] = credit_delta
        summary["openrouter_spent"] = spent
        summary["openrouter_spent_field"] = "limit_remaining"
        summary["openrouter_spent_disagreement"] = openrouter_credit.spend_disagreement(
            usage_delta, spent
        )
        summary["openrouter_spent_disagreement_margin"] = {
            "relative": openrouter_credit.DISAGREEMENT_MARGIN,
            "floor_usd": openrouter_credit.DISAGREEMENT_FLOOR_USD,
        }
        summary["head_at_end"] = head()["head"]
        summary["stopped"], summary["exit_code"] = stopped, code
        summary["ended"] = status.stamp()
        summary["paid_steps"] = list(paid_steps)
        status.event("credit_after", **(after or {}))
        status.event(
            "end",
            stopped=stopped,
            exit_code=code,
            openrouter_spent=summary["openrouter_spent"],
            openrouter_spent_field=summary["openrouter_spent_field"],
            openrouter_usage_delta=summary["openrouter_usage_delta"],
            openrouter_limit_remaining_delta=summary[
                "openrouter_limit_remaining_delta"
            ],
            openrouter_spent_disagreement=summary["openrouter_spent_disagreement"],
        )
        record = CYCLE_RECORD if paid_steps else FREE_RECORD
        (cfg.cycle_dir / record).write_text(
            json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8"
        )
        return summary

    status.event(
        "start",
        tag=cfg.tag,
        stage=cfg.stage,
        panel_size=len(panel),
        judges=[judge.name for judge in cfg.judges],
        **at_start,
    )
    summary["credit_before"] = credit()
    status.event("credit_before", **(summary["credit_before"] or {}))
    if cfg.stage != "pipeline" and not cfg.judges:
        return finish("no judge given: pass --judge NAME=MODEL", EXIT_STOPPED)
    # #3658 item 46g-3 (R1220 c) — a tag that declares itself a probe is not a
    # panel, and no stage that reads the panel may read it as one. Two halves,
    # both named, and both BEFORE the zero-shot and harvest checks so the probe
    # is answered as a probe rather than as a cycle that is falling short: a
    # panel that is not the probe's covered set is refused with its scope in
    # the reason (the generic "unharvested"/"no zero-shot" leaves the reader
    # guessing whether the cycle is broken or the tag is a declared subset),
    # and a matching subset is graded with its scope in the summary, so nobody
    # takes that pass for the cycle's panel.
    probe = (recorded_pipeline(cfg) or {}).get("probe")
    if cfg.stage != "pipeline" and isinstance(probe, dict):
        covered = [str(doc) for doc in probe.get("covered") or []]
        if sorted(panel) != sorted(covered):
            return finish(
                f"the tag declares itself a probe on {len(covered)} of "
                f"{probe.get('cycle_documents')} document(s) "
                f"({', '.join(covered)}): the {cfg.stage} stage must be given "
                "that panel — a probe graded against another panel is not a "
                "measurement of the cycle",
                EXIT_STOPPED,
            )
        summary["probe"] = dict(probe)

    absent = missing_zeroshot(cfg, panel)
    if absent:
        status.event("zeroshot_missing", documents=absent)
        return finish(
            f"{len(absent)} panel document(s) have no zero-shot answer: the "
            "cycle could not be judged",
            EXIT_STOPPED,
        )

    # #4026 — the comparator's prompt is read from the zero-shot files
    # themselves, before anything is paid: the judge's dry-run would refuse a
    # mixed directory only after the pipeline was paid, and condition 2
    # would refuse a pair judged against two prompts only after the judges
    # were. A comparator change is a series break: the new comparator's
    # first cycle runs without --compare-with-tag.
    try:
        comparator = comparator_reading(cfg, panel)
    except ValueError as exc:
        status.event("comparator_refused", reason=str(exc))
        return finish(f"the zero-shot arm cannot be judged: {exc}", EXIT_STOPPED)
    summary["zeroshot_prompt"] = comparator
    # ``Status.event`` takes the event's name positionally: the reading's own
    # ``name`` rides under ``prompt``.
    status.event(
        "comparator_prompt",
        prompt=comparator["name"],
        sha256=comparator["sha256"],
        stamped=comparator["stamped"],
        unstamped=comparator["unstamped"],
    )
    if cfg.compare_with_tag:
        from scripts.panel.condition2 import _reject_variant

        try:
            _reject_variant(cfg.previous_cycle_dir)
            if cfg.stage != "pipeline":
                _reject_variant(cfg.cycle_dir)
        except SystemExit as refused:
            return finish(str(refused), EXIT_STOPPED)
        compared = compared_comparator_prompt(cfg.previous_cycle_dir)
        try:
            refuse_comparator_mix(
                compared,
                str(comparator["name"]),
                side_a=f"tag {cfg.compare_with_tag}",
                side_b=f"tag {cfg.tag} (this cycle)",
            )
        except SystemExit as refused:
            status.event(
                "comparator_refused",
                compared=compared,
                current=comparator["name"],
                reason=str(refused),
            )
            return finish(str(refused), EXIT_STOPPED)

    if cfg.stage in ("all", "pipeline"):
        remaining = (summary["credit_before"] or {}).get("limit_remaining")
        if isinstance(remaining, (int, float)) and remaining <= cfg.min_credit:
            return finish(
                f"OpenRouter credit left ({remaining}) is not above "
                f"--min-credit ({cfg.min_credit})",
                EXIT_STOPPED,
            )
        # #3851 — the compared tag's act pins, read before the first paid
        # call: a cycle whose acts are sampled under another regime cannot
        # be compared with the tag it names, and the run says so before it
        # spends rather than after.
        comparison: Optional[Dict[str, Any]] = None
        if cfg.compare_with_tag:
            comparison = act_pin_comparison(cfg)
            summary["act_pins"] = comparison
            status.event("act_pins", **comparison)
            if comparison["refused"]:
                return finish(str(comparison["refused"]), EXIT_STOPPED)
        # #4111 — one pipeline per clone. The child takes this lock before its
        # first write; asking first refuses before a run is journalled.
        if not writer_lock.is_free(cfg.kb_root):
            lock = writer_lock.lock_path(cfg.kb_root)
            status.event("writer_lock_held", lock=str(lock))
            return finish(
                f"another pipeline holds {lock}: nothing was started", EXIT_STOPPED
            )
        environment = pipeline_environment(cfg.repo_root)
        environment.update(pipeline_step(cfg).env)
        identity = pipeline_identity(cfg.panel_file, at_start["head"], environment)
        runs: List[Dict[str, Any]] = []
        pending = list(panel)
        if previous is not None:
            no_resume = pipeline_resume.resume_refusal(
                previous,
                identity_changes(previous.get("identity") or {}, identity),
                bool(at_start.get("dirty")),
            )
            cut = False
            if no_resume is None:
                runs = previous["runs"]
                cut = close_cut_run(cfg, panel, runs)
                kept = kept_documents(cfg, panel)
                pending = [doc for doc in panel if doc not in kept]
                if not pending and not cut:
                    no_resume = "the cycle holds every panel document"
            if no_resume:
                status.event("resume_refused", reason=no_resume)
                return finish(f"cannot resume: {no_resume}", EXIT_STOPPED)
            status.event("pipeline_resume", writer_gone=cut, documents=pending)
            print(f"resume: {len(pending)} document(s) to run")
            if comparison is None:
                comparison = previous.get("act_pins")
        # #4379 — the arms of this run, read by the code that reads them: a
        # switch that differs from its default is printed and recorded, and
        # one that was not declared with its reason stops the cycle here,
        # before its first call. The refusal comes after the one that says
        # the draw changed: a draw that is not resumed is not run either.
        armed, arm_refusal = pipeline_arms.preflight(environment, cfg.arms)
        if arm_refusal is not None:
            status.event("arm_refused", reason=arm_refusal)
            return finish(f"an arm is not declared: {arm_refusal}", EXIT_STOPPED)
        for row in armed:
            print(pipeline_arms.arm_line(row), flush=True)
        status.event("arms", armed=armed)
        memory_stop = None
        rc: Optional[int] = None
        seconds = 0
        if pending:
            started = now()
            step = pipeline_step(cfg)
            source_root = cfg.kb_root
            if runner is subprocess_runner:
                output_parent = cfg.cycle_dir.resolve() / "pipeline_runs"
                output_parent.mkdir(parents=True, exist_ok=True)
                source_root = Path(tempfile.mkdtemp(prefix="run-", dir=output_parent))
                step = pipeline_output_step(step, source_root)
            if previous is not None:
                number = len(runs) + 1
                subset = cfg.cycle_dir.resolve() / "pipeline_runs"
                subset.mkdir(parents=True, exist_ok=True)
                subset = subset / f"panel-run{number}.txt"
                _atomic_write(
                    subset, "".join(f"{doc}\n" for doc in pending).encode("utf-8")
                )
                step = replace(
                    pipeline_panel_step(step, subset),
                    log=cfg.logs_dir / f"pipeline_run{number}.log",
                )
            status.event(
                "pipeline_start", identity=identity, output_root=str(source_root)
            )
            with status.path.open("ab") as event_file:
                os.fsync(event_file.fileno())
            runs.append(
                pipeline_resume.new_run(
                    at_start,
                    summary["started"],
                    started,
                    source_root,
                    step.log,
                    pending,
                )
            )
            initial = {
                **at_start,
                "head_after": None,
                "rc": None,
                "identity": identity,
                "output_root": str(source_root),
                "act_pins": comparison,
                "arms": armed,
                "runs": runs,
            }
            _atomic_write(
                cfg.cycle_dir / PIPELINE_RECORD,
                json.dumps(initial, ensure_ascii=False, indent=1).encode("utf-8"),
            )
            if runner is subprocess_runner:
                paid_steps.append(step.name)
                result = pipeline_monitor.run_monitored(
                    step.argv,
                    lambda: harvest_finished(cfg, panel, started, source_root),
                    cfg.cycle_dir / "logs" / "pipeline_memory.csv",
                    cwd=cfg.repo_root,
                    env=step_environment(step, cfg.repo_root),
                    command_log=step.log,
                    min_available_gb=cfg.min_available_gb,
                    max_commit_gb=cfg.max_commit_gb,
                )
                rc, memory_stop = result.returncode, result.stop_reason
            else:
                rc = dispatch(step)
            seconds = round(now() - started)
            report = harvest(cfg, panel, started, source_root)
            head_after = head()["head"]
            runs[-1].update(
                head_after=head_after,
                rc=rc,
                stopped=f"memory stop: {memory_stop}" if memory_stop else None,
                documents=pipeline_resume.not_yet_attributed(
                    kept_documents(cfg, panel), runs[:-1]
                ),
            )
        else:
            # The cut run had finished every document: record it, run nothing.
            report = harvest(
                cfg, panel, runs[-1]["started_ts"], Path(runs[-1]["output_root"])
            )
            head_after = at_start["head"]
        log = Path(runs[-1]["log"])
        # #4367 — what the harvest count cannot say: which documents ended
        # with an empty act (not finished — a resume draws them again), and
        # which finished without their card (#4257 keeps them finished).
        empty_act = empty_act_documents(cfg, panel, Path(runs[-1]["output_root"]))
        map_missing = map_missing_documents(cfg, report["copied"])
        # #3540 ask 3 — the native-failure watch rides the pipeline record
        # beside the verdict: each family's count read from the log, or the
        # absence named. Ask 4: a count that meets a trigger is printed with
        # its issue; the cycle's exit status never changes (a report).
        native = native_watch_log(log)
        # #3667 ask 2 — the cycle names the lenses that were absent: phases
        # whose own output says ``skipped:`` on at least one document (the
        # phase table says ``completed`` over them). A report, not a gate.
        skipped = skipped_phases(cfg.states_dir, report["copied"])
        computed_spend = computed_pipeline_spend(
            cfg.states_dir, panel, report["copied"]
        )
        if any(run.get("stopped") or run.get("rc") != 0 for run in runs):
            computed_spend["not_in_sum"] = pipeline_resume.NOT_IN_SUM
        record = {
            **at_start,
            "head_after": head_after,
            "started": runs[0]["started"],
            "rc": rc,
            "identity": identity,
            "output_root": runs[-1]["output_root"],
            "verdict": pipeline_verdict(log),
            "native_watch": native,
            "skipped_phases": skipped,
            "computed_spend": computed_spend,
            "seconds": seconds,
            "harvest": {key: len(value) for key, value in report.items()},
            "empty_act": empty_act,
            "map_missing": map_missing,
            # #3851 — the comparison that was made before the run, and the
            # declaration that let it through: a resumed cycle reads them
            # back here.
            "act_pins": comparison,
            # #4379 — the switches that ran other than at their default, and
            # the reason each was armed.
            "arms": armed,
            "runs": runs,
        }
        if memory_stop:
            record["memory_stop"] = memory_stop
            status.event("pipeline_memory_stop", reason=memory_stop)
        report_native_watch(native)
        report_skipped_phases(skipped)
        _atomic_write(
            cfg.cycle_dir / PIPELINE_RECORD,
            json.dumps(record, ensure_ascii=False, indent=1).encode("utf-8"),
        )
        summary["pipeline"] = record
        status.event(
            "pipeline",
            **record,
            missing_documents=report["missing"],
            stale_documents=report["stale"],
            empty_act_documents=empty_act,
            map_missing_documents=map_missing,
            # #3658 ask 2 — a PASS with replies cut at the token cap must be
            # visible without opening the state.
            length_stop_phases=length_stop_phases(cfg.states_dir, report["copied"]),
        )
        summary["credit_after_pipeline"] = credit()
        status.event(
            "credit_after_pipeline", **(summary["credit_after_pipeline"] or {})
        )
        problem = pipeline_problem(record)
        if memory_stop:
            if problem:
                return finish(
                    f"pipeline memory stop: {memory_stop}; {problem}", EXIT_MEMORY_STOP
                )
            print(
                f"Pipeline memory stop: {memory_stop}; complete panel remains judgeable"
            )
        if problem:
            return finish(problem, EXIT_STOPPED)
    else:
        # A resumed cycle is judged on states an earlier invocation produced:
        # their commit is the pipeline's record, never this invocation's HEAD.
        summary["pipeline"] = recorded_pipeline(cfg)
        if (
            summary["pipeline"] is not None
            and "computed_spend" not in summary["pipeline"]
        ):
            summary["current_states_computed_spend"] = computed_pipeline_spend(
                cfg.states_dir, panel
            )
            summary["current_states_computed_spend"][
                "provenance"
            ] = "current files; attribution to recorded pipeline unverified"
        if summary["pipeline"] is None:
            status.event("pipeline_unrecorded")
        elif cfg.stage == "judges":
            problem = pipeline_problem(summary["pipeline"])
            if problem:
                return finish(
                    f"the recorded pipeline cannot be judged — {problem}",
                    EXIT_STOPPED,
                )
    if cfg.stage == "pipeline":
        return finish(None, EXIT_OK)

    absent = unharvested(cfg, panel)
    if absent:
        status.event("unharvested", documents=absent)
        return finish(
            f"{len(absent)} panel document(s) have no harvested state: run "
            "--stage pipeline first",
            EXIT_STOPPED,
        )
    with ThreadPoolExecutor(max_workers=len(cfg.judges)) as pool:
        results = list(
            pool.map(
                lambda judge: run_family(cfg, judge, panel, dispatch, status),
                cfg.judges,
            )
        )
    summary["judges"] = {
        judge.name: result for judge, result in zip(cfg.judges, results)
    }
    # #4169 — the cycle's judged text, frozen once and read by every pass.
    summary["judged_text"] = judged_text_record(cfg)
    summary["judge_attempts"] = judge_attempts(cfg, panel)
    summary["judge_spend"] = judge_stage_spend(cfg, panel)
    summary["judge_spend"]["attempts_by_family"] = summary["judge_attempts"]
    status.event("judge_spend", **summary["judge_spend"])
    judged = [judge for judge, result in zip(cfg.judges, results) if result["ok"]]
    if judged and cfg.passes >= 2:
        # #3938: read earlier_families before the trace, so the trace carries
        # the same families as condition 2 — a family judged in its own
        # --stage judges invocation does not narrow the cycle's trace.
        earlier, left_out = earlier_families(
            cfg, [judge.name for judge in cfg.judges], panel
        )
        if earlier or left_out:
            status.event(
                "condition2_earlier_families", counted=earlier, left_out=left_out
            )
        rc = dispatch(trace_step(cfg, judged, earlier))
        trace_families = [judge.name for judge in judged] + list(earlier)
        summary["trace"] = {"rc": rc, "families": trace_families}
        status.event("trace", **summary["trace"])
        # #3938: a trace that lacks a family the recorded one names never
        # replaces it — the tracer keeps the record, writes this one beside
        # and holds. The cycle stops there rather than finishing green over a
        # trace that lost a family, as it does on a held condition-2 reading.
        if rc == trace_items.EXIT_HELD:
            return finish(
                f"trace held the cycle (rc {rc}) — see {cfg.logs_dir / 'trace.log'}",
                EXIT_STOPPED,
            )
        # #3543: the condition-2 reading is part of the cycle — a refusal
        # (unproven provenance, reused directories, series break) stops the
        # cycle stopped-loud, never a green finish over an unread counter.
        # #3892: a family judged in an earlier invocation of this cycle is
        # read too; one whose consensus is no longer complete is named.
        rc = dispatch(condition2_step(cfg, judged, earlier))
        summary["condition2"] = {
            "rc": rc,
            "families": [judge.name for judge in judged] + earlier,
        }
        status.event("condition2", **summary["condition2"])
        if rc != 0:
            return finish(
                f"condition2 refused the cycle (rc {rc}) — see "
                f"{cfg.logs_dir / 'condition2.log'}",
                EXIT_STOPPED,
            )
        if cfg.compare_with_tag:
            rate_rc = dispatch(severe_rate_step(cfg, judged, earlier))
            summary["severe_rate"] = {"rc": rate_rc}
            status.event("severe_rate", rc=rate_rc)
            if rate_rc != 0:
                return finish(f"severe rate reader failed (rc {rate_rc})", EXIT_STOPPED)
    failed = [
        judge.name for judge, result in zip(cfg.judges, results) if not result["ok"]
    ]
    if failed:
        return finish(f"judge family not complete: {failed}", EXIT_JUDGES)
    return finish(None, EXIT_OK)


def _quote(arg: str) -> str:
    return f'"{arg}"' if (" " in arg or not arg) else arg


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__.split("\n\n", 1)[0],
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--tag", required=True, help="the cycle's name, e.g. c7")
    parser.add_argument("--panel-file", type=Path, required=True)
    parser.add_argument("--zeroshot-dir", type=Path, required=True)
    parser.add_argument(
        "--judge",
        action="append",
        default=[],
        metavar=(
            "NAME=MODEL[,batch][,strict][,serial][,stream][,max_tokens=N]"
            "[,timeout=S][,env.KEY=VALUE]"
        ),
        help="a judge family; repeat for several. 'batch' routes an Anthropic "
        "judge through Message Batches; max_tokens=N is the judge's output "
        "budget (#3887, for a judge that counts its reasoning in the "
        "completion); timeout=S is its per-call timeout in seconds (default "
        "600); 'stream' reads each answer on a stream (#3942, for a route "
        "that holds an unstreamed answer behind a header deadline); "
        "env.KEY=VALUE is set for that judge's commands only",
    )
    parser.add_argument("--passes", type=int, default=DEFAULT_PASSES)
    parser.add_argument(
        "--partial-consensus",
        type=int,
        nargs="*",
        default=[],
        help="also build a consensus over the first K passes",
    )
    parser.add_argument(
        "--compare-with-tag",
        default=None,
        help="the previous cycle: each consensus gets a STABILITY.md against it",
    )
    parser.add_argument(
        "--declare-act-pin-change",
        action="append",
        default=[],
        metavar="PIN",
        choices=list(act_pins.ACTING_PINS),
        help="the compared tag's acts ran under another setting for this pin, "
        "and the run declares the change (repeat per pin): the cycle is not "
        "refused on it, and the condition-2 counter starts a new series",
    )
    parser.add_argument(
        "--arm",
        action="append",
        default=[],
        nargs=2,
        metavar=("NAME=VALUE", "WHY"),
        help="a switch of the pipeline whose value differs from its default, "
        "and the reason it is armed (repeat per switch): a difference "
        "without a reason stops the cycle before its first call. A switch "
        "left at its default needs none.",
    )
    parser.add_argument("--seed", type=int, default=c.DEFAULT_SEED)
    parser.add_argument(
        "--pipeline-timeout", type=int, default=DEFAULT_PIPELINE_TIMEOUT
    )
    parser.add_argument(
        "--min-credit",
        type=float,
        default=0.0,
        help="USD the OpenRouter key must have left, strictly above, for the "
        "pipeline to start: pass the cycle's expected cost",
    )
    parser.add_argument(
        "--min-available-gb",
        type=float,
        default=None,
        help="stop after two low available-memory readings at least 60 seconds apart",
    )
    parser.add_argument(
        "--max-commit-gb",
        type=float,
        default=None,
        help="stop when observed pipeline-tree commit exceeds this many GB (Windows)",
    )
    parser.add_argument("--stage", choices=STAGES, default="all")
    parser.add_argument(
        "--resume",
        action="store_true",
        help="with --stage pipeline: run only the documents this tag's pipeline "
        "has not finished, in the same draw",
    )
    parser.add_argument("--plan", action="store_true")
    args = parser.parse_args(argv)
    try:
        cfg = Config(
            tag=args.tag,
            panel_file=args.panel_file,
            zeroshot_dir=args.zeroshot_dir,
            judges=[parse_judge(spec) for spec in args.judge],
            passes=args.passes,
            partial_consensus=args.partial_consensus,
            compare_with_tag=args.compare_with_tag,
            declared_pin_changes=args.declare_act_pin_change,
            arms=[pipeline_arms.parse_arm(spec, why) for spec, why in args.arm],
            seed=args.seed,
            pipeline_timeout=args.pipeline_timeout,
            min_credit=args.min_credit,
            min_available_gb=args.min_available_gb,
            max_commit_gb=args.max_commit_gb,
            stage=args.stage,
            resume=args.resume,
        )
    except ValueError as exc:
        parser.error(str(exc))
    if args.plan:
        for step in plan(cfg):
            env = " ".join(f"{key}={value}" for key, value in step.env.items())
            print(
                f"[{step.name}]{' PAID' if step.paid else ''} "
                f"{env + ' ' if env else ''}{' '.join(map(_quote, step.argv))}"
            )
        print("plan only: nothing was run")
        return 0
    try:
        summary = run_cycle(cfg)
    except (ValueError, c.OutputRefused) as exc:
        parser.error(str(exc))
    if summary["stopped"]:
        print(f"STOPPED: {summary['stopped']}")
    return int(summary["exit_code"])


if __name__ == "__main__":
    raise SystemExit(main())
