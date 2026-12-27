"""Private frozen-state replay for the panel's two map forms.

The engine renders the long form directly. This module owns the optional
serialized experiment and never writes corpus-bearing data outside results/.
"""

import hashlib
import json
import math
from pathlib import Path
from typing import Any, Callable, Dict, Mapping, Optional

from argumentation_analysis.reporting.restitution.argument_map import restore_map
from argumentation_analysis.reporting.restitution.pipeline_adapter import (
    render_spectacular_restitution,
)
from argumentation_analysis.reporting.restitution.readability_gate import GateVerdict
from argumentation_analysis.reporting.restitution.reference_map import (
    reading_from_map,
    render_forms,
    report_boundaries,
)
from argumentation_analysis.reporting.restitution.reference_reading import (
    read_reference,
)
from argumentation_analysis.reporting.restitution.renderer import RenderedReport


def render_spectacular_map_forms(
    state: Any,
    reader: Callable[[str], Mapping[str, Any]],
    source_id: Optional[str] = None,
    *,
    frozen_report: str,
    provenance: Optional[Mapping[str, Any]] = None,
) -> Dict[str, RenderedReport]:
    report_boundaries(frozen_report)
    return render_serialized_map_forms(
        build_serialized_map_state(
            state,
            reader,
            frozen_report=frozen_report,
            source_id=source_id,
            provenance=provenance,
        ),
        source_id,
        frozen_report=frozen_report,
        provenance=provenance,
    )


def _require_lossless_json(value: Any, path: str = "state") -> None:
    if type(value) is tuple:
        raise ValueError(
            f"non-JSON tuple at {path}: replay refuses lossy tuple-to-list conversion; "
            "semantic priority spans may contain tuples"
        )
    if value is None or type(value) in (str, bool, int):
        return
    if type(value) is float:
        if math.isfinite(value):
            return
    elif type(value) is list:
        for index, item in enumerate(value):
            _require_lossless_json(item, f"{path}[{index}]")
        return
    elif type(value) is dict:
        for key, item in value.items():
            if type(key) is not str:
                raise ValueError(f"non-string JSON key at {path}")
            _require_lossless_json(item, f"{path}.{key}")
        return
    raise ValueError(f"non-JSON value at {path}: {type(value).__name__}")


def _encode_snapshot(state: Mapping[str, Any]) -> tuple[dict[str, Any], list[int]]:
    """Encode only the known list of integer-pair spans; reject other tuples."""
    snapshot = dict(state)
    indices: list[int] = []
    spans = snapshot.get("semantic_priority_spans")
    if isinstance(spans, list):
        encoded_spans = []
        for index, span in enumerate(spans):
            if type(span) is tuple:
                if len(span) != 2 or any(type(value) is not int for value in span):
                    raise ValueError(
                        f"invalid semantic priority span tuple at index {index}"
                    )
                indices.append(index)
                encoded_spans.append(list(span))
            else:
                encoded_spans.append(span)
        snapshot["semantic_priority_spans"] = encoded_spans
    _require_lossless_json(snapshot)
    return snapshot, indices


def _restore_priority_spans(snapshot: dict[str, Any], indices: Any) -> None:
    if not isinstance(indices, list) or any(type(i) is not int for i in indices):
        raise ValueError("invalid semantic priority span tuple indices")
    if indices != sorted(set(indices)):
        raise ValueError("invalid semantic priority span tuple indices")
    if not indices:
        return
    spans = snapshot.get("semantic_priority_spans")
    if not isinstance(spans, list):
        raise ValueError("missing semantic priority spans")
    for index in indices:
        if not 0 <= index < len(spans):
            raise ValueError("invalid semantic priority span tuple index")
        span = spans[index]
        if (
            not isinstance(span, list)
            or len(span) != 2
            or any(type(x) is not int for x in span)
        ):
            raise ValueError("invalid saved semantic priority span")
        spans[index] = tuple(span)


def _state_digest(state: Mapping[str, Any]) -> str:
    snapshot, indices = _encode_snapshot(state)
    encoded = json.dumps(
        snapshot,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
    if indices:
        encoded = (
            b"semantic-priority-tuples-v1\0"
            + json.dumps(indices).encode("ascii")
            + b"\0"
            + encoded
        )
    return hashlib.sha256(encoded).hexdigest()


def _validate_reference_report(
    state: Mapping[str, Any],
    report: str,
    source_id: Optional[str],
    provenance: Optional[Mapping[str, Any]] = None,
) -> None:
    """Check a caller-supplied independent manifest or the current render.

    A manifest is a caller assertion, not an authenticated proof of origin. It
    must be obtained independently and supplied again on replay; deriving it from
    the very pair being checked would not establish their historical association.
    """
    report_boundaries(report)
    if provenance is not None:
        if (
            provenance.get("state_sha256") != _state_digest(state)
            or provenance.get("report_sha256")
            != hashlib.sha256(report.encode("utf-8")).hexdigest()
            or "source_id" not in provenance
            or provenance["source_id"] != source_id
        ):
            raise ValueError(
                "independent provenance does not match state, report and source"
            )
        return
    expected = render_spectacular_restitution(state, source_id=source_id).markdown
    if report != expected:
        raise ValueError("frozen reference report does not match the state render")


def build_serialized_map_state(
    state: Any,
    reader: Callable[[str], Mapping[str, Any]],
    *,
    frozen_report: str,
    source_id: Optional[str] = None,
    provenance: Optional[Mapping[str, Any]] = None,
) -> str:
    if isinstance(state, dict):
        raw_snapshot = state
    else:
        raw_snapshot = {
            k: v for k, v in vars(state).items() if not k.startswith("_logger")
        }
    encoded_snapshot, tuple_indices = _encode_snapshot(raw_snapshot)
    snapshot = json.loads(
        json.dumps(encoded_snapshot, ensure_ascii=False, allow_nan=False)
    )
    _restore_priority_spans(snapshot, tuple_indices)
    if "argument_map_4203" in snapshot:
        raise ValueError("state already contains an argument map")
    document = snapshot.get("raw_text")
    if not isinstance(document, str) or not document.strip():
        raise ValueError("a non-empty raw_text is required to produce the map")
    _validate_reference_report(snapshot, frozen_report, source_id, provenance)
    state_sha256 = _state_digest(snapshot)
    reading = read_reference(document, reader)
    _require_lossless_json(reading, "reading")
    snapshot["argument_map_4203"] = {
        "state_sha256": state_sha256,
        "report_sha256": hashlib.sha256(frozen_report.encode("utf-8")).hexdigest(),
        "source_id": source_id,
        "document_sha256": hashlib.sha256(document.encode("utf-8")).hexdigest(),
        "reading": reading,
        "reading_sha256": hashlib.sha256(
            json.dumps(
                reading, ensure_ascii=False, sort_keys=True, separators=(",", ":")
            ).encode("utf-8")
        ).hexdigest(),
    }
    if tuple_indices:
        snapshot["argument_map_4203"][
            "semantic_priority_span_tuple_indices"
        ] = tuple_indices
    return json.dumps(snapshot, ensure_ascii=False)


def validate_map_state_path(path: Path) -> Path:
    root = (
        Path(__file__).resolve().parents[2]
        / "argumentation_analysis"
        / "evaluation"
        / "results"
    )
    resolved = path.resolve()
    if not resolved.is_relative_to(root.resolve()):
        raise ValueError("map state must be saved under evaluation/results")
    if resolved.exists():
        raise FileExistsError("map state already exists")
    return resolved


def save_serialized_map_state(serialized_state: str, path: Path) -> None:
    resolved = validate_map_state_path(path)
    resolved.parent.mkdir(parents=True, exist_ok=True)
    with resolved.open("x", encoding="utf-8") as handle:
        handle.write(serialized_state)


def render_serialized_map_forms(
    serialized_state: str,
    source_id: Optional[str] = None,
    *,
    frozen_report: str,
    provenance: Optional[Mapping[str, Any]] = None,
) -> Dict[str, RenderedReport]:
    forms = render_frozen_reference_forms(
        serialized_state, frozen_report, source_id, provenance=provenance
    )
    return {
        form: RenderedReport(
            markdown=text,
            verdict=GateVerdict(
                band="WARN",
                reasons=[
                    "Le contrôle de lisibilité n'a pas été exécuté sur cette forme de carte."
                ],
            ),
        )
        for form, text in forms.items()
    }


def render_frozen_reference_forms(
    serialized_state: str,
    report: str,
    source_id: Optional[str] = None,
    *,
    provenance: Optional[Mapping[str, Any]] = None,
) -> Dict[str, str]:
    snapshot = json.loads(serialized_state)
    document = snapshot.get("raw_text")
    if not isinstance(document, str):
        raise ValueError("serialized state has no raw_text")
    record = snapshot.pop("argument_map_4203")
    _restore_priority_spans(
        snapshot, record.get("semantic_priority_span_tuple_indices", [])
    )
    if record.get("state_sha256") != _state_digest(snapshot):
        raise ValueError("saved reading does not match the state digest")
    if (
        record.get("report_sha256")
        != hashlib.sha256(report.encode("utf-8")).hexdigest()
    ):
        raise ValueError("frozen reference report does not match its digest")
    if record.get("source_id") != source_id:
        raise ValueError("frozen reference report source does not match")
    _validate_reference_report(snapshot, report, source_id, provenance)
    if (
        record.get("document_sha256")
        != hashlib.sha256(document.encode("utf-8")).hexdigest()
    ):
        raise ValueError("saved reading does not match document")
    if "reading" in record:
        reading = record["reading"]
        digest = hashlib.sha256(
            json.dumps(
                reading, ensure_ascii=False, sort_keys=True, separators=(",", ":")
            ).encode("utf-8")
        ).hexdigest()
        if record.get("reading_sha256") != digest:
            raise ValueError("saved reading does not match its digest")
    else:
        argument_map = restore_map(document, record)
        reading = reading_from_map(argument_map, document)
    return render_forms(report, snapshot, reading)
