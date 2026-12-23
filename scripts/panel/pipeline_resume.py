"""Offline, single-writer journal for a resumable panel draw.

The caller supplies SHA-256 fingerprints of the panel, non-secret settings and
route configuration, and is responsible for preserving and validating finished
document artifacts. This module never executes a pipeline or a judge.
"""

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


def _identity(identity):
    keys = {"head", "panel_sha256", "settings_sha256", "route_sha256"}
    if not isinstance(identity, dict) or set(identity) != keys:
        raise ResumeError("identity missing or incomplete")
    for key, value in identity.items():
        pattern = r"[0-9a-f]{40}|[0-9a-f]{64}" if key == "head" else r"[0-9a-f]{64}"
        if not isinstance(value, str) or not re.fullmatch(pattern, value):
            raise ResumeError("invalid identity field: " + key)
    return dict(identity)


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
        identity = _identity(record["identity"])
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
                ):
                    raise ResumeError("invalid interrupted run")
            elif (
                type(run["rc"]) is not int
                or not isinstance(run["stop_reason"], str)
                or not run["stop_reason"]
                or not isinstance(run["head_after"], str)
                or not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", run["head_after"])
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
    changed = [key for key in identity if identity[key] != record["identity"][key]]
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
        }
    )
    _save(path, record)
    return len(record["runs"]) - 1


def finish(path, identity, run_index, head_after, rc, stop_reason, documents):
    """Record validated, preserved documents; also reconciles an interrupted run."""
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
    if not isinstance(head_after, str) or not re.fullmatch(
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
