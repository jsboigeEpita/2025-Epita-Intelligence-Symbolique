"""Offline, single-writer journal for a resumable panel draw.

The caller supplies run_cycle's identity and validates preserved artifacts.
Setting values are stored as individual hashes, never as plaintext. A recovered
interruption remains blocked until the caller supplies independent evidence of
the run's final HEAD; the journal cannot verify that evidence itself.
"""

import hashlib
import json
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path


class ResumeError(ValueError):
    """The journal or requested operation is unsafe."""


def _now():
    return datetime.now(timezone.utc).isoformat()


# Mirrors pipeline_identity's allowlist; unknown names are never persisted.
_SETTINGS = frozenset(
    {
        "ARGUMENTATION_BLIND_SPOT_CHECK",
        "ARGUMENTATION_BUDGET_PRIORITY",
        "ARGUMENTATION_CARRYING_FALLACIES",
        "ARGUMENTATION_FORMAL_PRIORITY",
        "ARGUMENTATION_RESTS_ON",
        "ARGUMENTATION_SKIP_PHASES",
        "ARGUMENTATION_UNIT_CUT",
        "ARGUMENTATION_WIDENET_OCCURRENCES",
        "TAXONOMY_REGIME",
        "LLM_DETERMINISTIC_MODE",
        "LLM_TEMPERATURE",
        "LLM_SEED",
        "LLM_REASONING_EFFORT",
        "LLM_ANTHROPIC_THINKING",
        "LLM_ANTHROPIC_THINKING_BUDGET",
        "LLM_ANTHROPIC_THINKING_PHASES",
        "OPENAI_CHAT_MODEL_ID",
        "OPENROUTER_CHAT_MODEL_ID",
        "ANTHROPIC_CHAT_MODEL_ID",
        "LLM_FORCE_SAMPLING_PARAMS",
    }
)


def _identity(identity, stored=False):
    keys = {
        "head",
        "panel_sha256",
        "settings",
        "openrouter_enabled",
        "anthropic_key_present",
    }
    if not isinstance(identity, dict) or set(identity) != keys:
        raise ResumeError("identity missing or incomplete")
    if not isinstance(identity["head"], str) or not re.fullmatch(
        r"[0-9a-f]{40}|[0-9a-f]{64}", identity["head"]
    ):
        raise ResumeError("invalid identity field: head")
    if not isinstance(identity["panel_sha256"], str) or not re.fullmatch(
        r"[0-9a-f]{64}", identity["panel_sha256"]
    ):
        raise ResumeError("invalid identity field: panel_sha256")
    if any(
        type(identity[k]) is not bool
        for k in ("openrouter_enabled", "anthropic_key_present")
    ):
        raise ResumeError("invalid route flags")
    settings = identity["settings"]
    if not isinstance(settings, dict) or set(settings) != _SETTINGS:
        raise ResumeError("settings missing or unclassified")
    hashes = {}
    for name, value in settings.items():
        if stored:
            if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value):
                raise ResumeError("invalid stored setting")
            hashes[name] = value
        else:
            if value is not None and not isinstance(value, str):
                raise ResumeError("invalid setting: " + name)
            hashes[name] = hashlib.sha256(
                json.dumps(value, ensure_ascii=True).encode("ascii")
            ).hexdigest()
    return {**identity, "settings": hashes}


def _documents(documents):
    if (
        not isinstance(documents, list)
        or not documents
        or any(
            not isinstance(doc, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", doc)
            for doc in documents
        )
        or len(set(documents)) != len(documents)
    ):
        raise ResumeError("invalid document list")
    return list(documents)


def _save(path, record):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    name = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, delete=False
        ) as stream:
            name = stream.name
            json.dump(record, stream, sort_keys=True, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
        name = None
        if os.name != "nt":
            fd = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
    finally:
        if name is not None:
            os.unlink(name)


def _load(path):
    try:
        with open(path, encoding="utf-8") as stream:
            record = json.load(stream)
        if (
            not isinstance(record, dict)
            or set(record) != {"version", "identity", "documents", "runs"}
            or record["version"] != 1
        ):
            raise ResumeError("invalid journal schema")
        identity = _identity(record["identity"], stored=True)
        panel = _documents(record["documents"])
        runs = record["runs"]
        if not isinstance(runs, list):
            raise ResumeError("invalid runs")
        for i, run in enumerate(runs):
            if not isinstance(run, dict) or set(run) != {
                "started",
                "head",
                "head_after",
                "rc",
                "stop_reason",
                "documents",
                "evidence_sha256",
            }:
                raise ResumeError("invalid run")
            if (
                not isinstance(run["started"], str)
                or not run["started"]
                or run["head"] != identity["head"]
            ):
                raise ResumeError("invalid run provenance")
            if (
                not isinstance(run["documents"], list)
                or len(set(run["documents"])) != len(run["documents"])
                or any(doc not in panel for doc in run["documents"])
            ):
                raise ResumeError("invalid run documents")
            if run["rc"] is None:
                if (
                    i != len(runs) - 1
                    or run["head_after"] is not None
                    or run["stop_reason"] is not None
                    or run["documents"]
                    or run["evidence_sha256"] is not None
                ):
                    raise ResumeError("invalid interrupted run")
            elif (
                type(run["rc"]) is not int
                or not isinstance(run["stop_reason"], str)
                or not run["stop_reason"]
                or (
                    run["head_after"] is not None
                    and (
                        not isinstance(run["head_after"], str)
                        or not re.fullmatch(
                            r"[0-9a-f]{40}|[0-9a-f]{64}", run["head_after"]
                        )
                    )
                )
                or (run["head_after"] is None and run["stop_reason"] != "interrupted")
                or (
                    run["evidence_sha256"] is not None
                    and (
                        not isinstance(run["evidence_sha256"], str)
                        or not re.fullmatch(r"[0-9a-f]{64}", run["evidence_sha256"])
                    )
                )
                or (
                    run["stop_reason"] == "interrupted"
                    and (run["head_after"] is None) != (run["evidence_sha256"] is None)
                )
                or (
                    run["stop_reason"] != "interrupted"
                    and run["evidence_sha256"] is not None
                )
            ):
                raise ResumeError("invalid completed run")
        return record
    except (OSError, ValueError, TypeError, KeyError) as exc:
        if isinstance(exc, ResumeError):
            raise
        raise ResumeError("cannot read journal") from exc


def initialize(path, identity, documents):
    """Create a draw journal, refusing to overwrite an existing one."""
    identity = _identity(identity)
    documents = _documents(documents)
    if Path(path).exists():
        raise ResumeError("journal already exists")
    _save(
        path, {"version": 1, "identity": identity, "documents": documents, "runs": []}
    )


def read(path, identity):
    """Read and validate a journal and the caller's complete draw identity."""
    identity = _identity(identity)
    record = _load(path)
    changed = [
        key
        for key in identity
        if key != "settings" and identity[key] != record["identity"][key]
    ]
    changed.extend(
        name
        for name in sorted(_SETTINGS)
        if identity["settings"][name] != record["identity"]["settings"][name]
    )
    if changed:
        raise ResumeError("identity changed: " + ", ".join(sorted(changed)))
    return record


def start(path, identity):
    """Durably record a run before launching it; return its index."""
    record = read(path, identity)
    if record["runs"] and record["runs"][-1]["rc"] is None:
        raise ResumeError("interrupted or active run requires reconciliation")
    if any(run["head_after"] != identity["head"] for run in record["runs"]):
        raise ResumeError("HEAD changed during a previous run")
    record["runs"].append(
        {
            "started": _now(),
            "head": identity["head"],
            "head_after": None,
            "rc": None,
            "stop_reason": None,
            "documents": [],
            "evidence_sha256": None,
        }
    )
    _save(path, record)
    return len(record["runs"]) - 1


def finish(path, identity, run_index, head_after, rc, stop_reason, documents):
    """Record a supervised end, or an interruption with unknown head_after.

    Never pass the current HEAD as an interrupted run's observed final HEAD.
    """
    record = read(path, identity)
    runs = record["runs"]
    if (
        type(run_index) is not int
        or run_index != len(runs) - 1
        or not runs
        or runs[-1]["rc"] is not None
    ):
        raise ResumeError("run is not active")
    if (
        type(rc) is not int
        or not isinstance(stop_reason, str)
        or not re.fullmatch(r"[a-z0-9_-]+", stop_reason)
    ):
        raise ResumeError("invalid run result")
    if stop_reason == "interrupted":
        if head_after is not None:
            raise ResumeError("interrupted run HEAD is unknown")
    elif not isinstance(head_after, str) or not re.fullmatch(
        r"[0-9a-f]{40}|[0-9a-f]{64}", head_after
    ):
        raise ResumeError("invalid head_after")
    if (
        not isinstance(documents, list)
        or any(
            not isinstance(doc, str) or doc not in record["documents"]
            for doc in documents
        )
        or len(set(documents)) != len(documents)
    ):
        raise ResumeError("invalid run documents")
    runs[-1].update(
        head_after=head_after, rc=rc, stop_reason=stop_reason, documents=list(documents)
    )
    _save(path, record)


def reconcile_interrupted(path, identity, run_index, head_after, evidence_sha256):
    """Record independently verified final-HEAD evidence, not the current HEAD.

    The caller must assess independent evidence of HEAD continuity throughout
    the run, not merely equality at its end. Only its digest is stored; this
    function cannot establish that the evidence actually proves continuity.
    """
    record = read(path, identity)
    runs = record["runs"]
    if type(run_index) is not int or run_index != len(runs) - 1 or not runs:
        raise ResumeError("invalid run index")
    run = runs[run_index]
    if run["stop_reason"] != "interrupted" or run["head_after"] is not None:
        raise ResumeError("run has no unknown interrupted HEAD")
    if not isinstance(head_after, str) or not re.fullmatch(
        r"[0-9a-f]{40}|[0-9a-f]{64}", head_after
    ):
        raise ResumeError("invalid evidenced HEAD")
    if not isinstance(evidence_sha256, str) or not re.fullmatch(
        r"[0-9a-f]{64}", evidence_sha256
    ):
        raise ResumeError("independent evidence digest required")
    run.update(head_after=head_after, evidence_sha256=evidence_sha256)
    _save(path, record)


def pending(path, identity):
    """Return panel documents not recorded as preserved by completed runs."""
    record = read(path, identity)
    if any(run["rc"] is None for run in record["runs"]):
        raise ResumeError("interrupted or active run requires reconciliation")
    if any(run["head_after"] != identity["head"] for run in record["runs"]):
        raise ResumeError("HEAD changed during a run")
    done = {doc for run in record["runs"] for doc in run["documents"]}
    return [doc for doc in record["documents"] if doc not in done]


def require_judgeable(path, identity):
    """Refuse judging until the draw is complete and has a single HEAD."""
    remaining = pending(path, identity)
    if remaining:
        raise ResumeError("incomplete draw: " + ", ".join(remaining))
