"""#3852 — the claudish failover notice, read into the judge record.

The claudish route has a cascade: when the requested model cannot answer,
the hub serves the request with another model. It says so in the response
header ``x-claudish-failover-notice`` — base64 of a UTF-8 markdown notice —
and **never in the text**, because a programmatic consumer reads a notice in
the content as its answer (that is how an empty model output passed a code
review on 2026-09-23, on the claudish side).

The panel's family claim — "the judge is another family than the pipeline"
(#3375, #3816) — rests on the model the provider says answered
(``body.model``). On this route that field can echo the requested id whatever
really served, so the notice is read too:

- the notice is **decoded** and kept in the record, next to ``answered_model``;
- the model ids it names are read from its own line — the substitution that
  served, and not the label that describes it;
- every model the record says answered — ``answered_model`` **and** the ones
  the notice names — is checked with **the same rule as**
  ``assert_judge_differs``: a model of the pipeline's family, or of an arm's
  family, refuses the record instead of counting it, and a model whose family
  cannot be established refuses it as well ("cannot be shown to differ" is not
  "differs"). The provider's own field is checked because a substitution can
  overwrite it as well as leave it echoing the requested id.

A record whose call carried a notice is **flagged** in the verdict table and
in the consensus, refused or not: a reader of a panel must see that the judge
was served by a substitution.

The notice has a **state** of its own (#3859), and the states are not read
alike:

- ``absent`` — the route set no header: no substitution was signalled;
- ``unreadable`` — the route set a header and it could not be read. A
  substitution was served, and the model that served is unknown: the record
  is **refused**, under the notice's own reason, exactly as a model whose
  family cannot be established is;
- ``readable`` — a notice was read; it names models or none.

Nothing here calls a model and reads no corpus: the notice is decoded from
the response the call already brought.
"""

from __future__ import annotations

import base64
import binascii
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from argumentation_analysis.evaluation.model_family import (
    assert_judge_differs,
    named_model,
)

#: The header claudish sets the notice in (both the streaming and the JSON
#: response; a relay passes it through).
NOTICE_HEADER = "x-claudish-failover-notice"

#: The states of the route's notice on a record (#3859).
#:
#: ``NOTICE_UNKNOWN`` is the state of a record that carries no notice field
#: at all — a pass judged before #3852 read the header, a record the batch
#: route returns, a consensus row: nothing says a header was absent, and
#: nothing is claimed. ``NOTICE_ABSENT`` is a reading: the header was read
#: and the route set none.
NOTICE_UNKNOWN = "unknown"
NOTICE_ABSENT = "absent"
NOTICE_UNREADABLE = "unreadable"
NOTICE_READABLE = "readable"

#: Why a record was refused (#3859): the model that served cannot be shown
#: to differ, or the notice nobody could read. #3887 — or, for a judge
#: declared strict, a model other than the requested one served it.
REFUSED_FOR_MODEL = "model"
REFUSED_FOR_NOTICE = "notice"
REFUSED_FOR_STRICT = "strict"
REFUSAL_KINDS = (REFUSED_FOR_MODEL, REFUSED_FOR_NOTICE, REFUSED_FOR_STRICT)

#: The notice's own line, as claudish writes it:
#:
#:     - `cx` is being served by **Lune** (`cx@gpt-6-luna`) - the 1st fallback
#:
#: The model id is the backticked target of that line — the substitution that
#: served. The role in front of it is a seat name, not a model.
_SERVED = re.compile(r"is being served by \*\*(.+?)\*\*\s*\(`([^`]+)`\)")


def decode_notice(header: Optional[str]) -> Tuple[Optional[str], Optional[str]]:
    """The notice's text, and why it is unreadable when it is.

    ``(None, None)`` when the header is absent: no notice, nothing to read.
    A header that is present but unreadable returns ``(None, reason)`` — the
    reason is kept, because a notice nobody could read is not a notice
    nobody had.
    """
    if header is None:
        return None, None
    try:
        raw = base64.b64decode(header, validate=True)
    except (binascii.Error, ValueError) as exc:
        return None, f"the {NOTICE_HEADER} header is not readable base64: {exc}"
    try:
        return raw.decode("utf-8"), None
    except UnicodeDecodeError as exc:
        return None, f"the {NOTICE_HEADER} header is not UTF-8: {exc}"


def named_models(text: Optional[str]) -> Tuple[str, ...]:
    """The model ids the notice names — the substitutions that served.

    Only the ``is being served by ... (`id`)`` lines are read: they are the
    ones that name a model. A notice that names none (a recovery line, or a
    shape this reader does not know) names none here too — it is not
    guessed into one.
    """
    if not text:
        return ()
    seen: List[str] = []
    for match in _SERVED.finditer(text):
        model = match.group(2).strip()
        if model and model not in seen:
            seen.append(model)
    return tuple(seen)


def notice_state(record: Mapping[str, Any]) -> str:
    """The state of the route's notice on a record (#3859).

    ``NOTICE_UNKNOWN`` when the record carries no notice field: nothing says
    a header was read, so nothing is claimed. Otherwise the reading itself —
    ``NOTICE_UNREADABLE`` when a header was set and could not be read,
    ``NOTICE_READABLE`` when a notice was read (it names models or none),
    ``NOTICE_ABSENT`` when the header was read and the route set none. These
    are different facts, and a reader of a table tells them apart by this.
    """
    if "failover_notice" not in record and "failover_notice_problem" not in record:
        return NOTICE_UNKNOWN
    if record.get("failover_notice_problem"):
        return NOTICE_UNREADABLE
    if record.get("failover_notice") or record.get("failover_models"):
        return NOTICE_READABLE
    return NOTICE_ABSENT


def unreadable_refusal(record: Mapping[str, Any]) -> Optional[str]:
    """The refusal an unreadable notice carries — its own reason.

    ``None`` when the record carries no unreadable notice. A header that was
    set and could not be read still says a substitution served, and the
    provider's own field can echo the requested id: the model that served is
    not shown to differ either. The reason is the notice's — the one the
    record carries for why it could not be read.

    It reads the record's stored fields alone, so it is one rule on a re-read
    and on the pass that judged: a record the code before #3859 counted is
    refused when the reading code meets it again.
    """
    problem = record.get("failover_notice_problem")
    if not problem:
        return None
    return (
        f"{problem}; the route set a notice, so a substitution served, and "
        "the model that served cannot be shown to differ from the pipeline"
    )


def strict_refusal(
    record: Mapping[str, Any], served: Sequence[str], strict_model: str
) -> Optional[str]:
    """The refusal a strict judge gives a record another model served (#3887).

    Decided on #3887 (State of 2026-12-07): a series judge measures the family
    its label names only if every counted record was served by the requested
    model. The comparison is between the models the ids name
    (``named_model``), so a claudish route prefix does not count as a
    difference. It holds with or without a notice, and within a family as
    across one: ``glm-5.3`` served for ``glm-5.4`` is refused too.

    ``served`` are the models the record says answered — the provider's
    field, then the models a notice names, then those a stream names (#3942). A record that names none cannot be
    shown to have been served by the requested model and is refused as well.
    A call that did not answer 200 is already a failed document: it gets no
    reason here.
    """
    if record.get("status_code", 200) != 200:
        return None
    wanted = named_model(strict_model)
    if not served:
        return (
            f"strict judge {strict_model!r}: the record names no served model, "
            f"so it cannot be shown to have been served by {wanted!r} (#3887)"
        )
    for model in served:
        if named_model(model) != wanted:
            return (
                f"strict judge {strict_model!r}: the record was served by "
                f"{model!r}, not by {wanted!r} — a series judge counts only "
                f"the model it requested (#3887)"
            )
    return None


def assess(
    record: Dict[str, Any],
    pipeline_model: str,
    arm_models: Sequence[str] = (),
    strict_model: Optional[str] = None,
) -> Dict[str, Any]:
    """What the record says served it: the models a notice names, and the refusal.

    Every model the record says answered goes through ``assert_judge_differs``
    — the provider's own ``answered_model`` first, then the models the notice
    names. Two fields, one rule: a substitution can leave the requested id in
    ``body.model`` (the notice catches it), or overwrite it (the field
    catches it), and either way the model of the pipeline's family must not
    count. A model whose family cannot be established refuses the record too:
    "cannot be shown to differ" is not "differs".

    A notice nobody could read refuses the record as well (#3859), under its
    own reason. The notice's rule runs when no model was refused, so a
    refusal names the model when there is one, and the notice otherwise.

    ``strict_model`` (#3887) — the judge's requested id, when the judge is
    declared strict: a record served by any other model is refused
    (``strict_refusal``), after the two rules above. Without it, a model of a
    third family is counted and flagged, as #3852 decided.

    ``refused`` is ``None`` when the record may be counted. It carries the
    reason when it may not, and the reason names the model — a reader of the
    record knows which substitution broke the bar, not merely that something
    did. ``refused_kind`` says which rule refused: the model's, or the
    notice's.

    ``models`` are the notice's — what the flag names. A notice that was read
    and names no model is flagged through the record's ``failover_notice``
    and refuses nothing: no family was contradicted. The reader is not turned
    into a guess.

    ``stream_models`` (#3942) are the models a streamed call's chunks or
    served-model header named beside the provider's own (the record's
    ``stream_served_models``). They go through the same rules as the notice's
    and are reported apart: on a stream no notice named them.
    """
    text = record.get("failover_notice")
    notice_models = [
        str(model) for model in (record.get("failover_models") or named_models(text))
    ]
    stream_models = [
        str(model)
        for model in (record.get("stream_served_models") or [])
        if str(model) not in notice_models
    ]
    answered = record.get("answered_model")
    candidates = ([str(answered)] if answered else []) + notice_models + stream_models
    refused: Optional[str] = None
    refused_kind: Optional[str] = None
    for model in dict.fromkeys(candidates):
        try:
            assert_judge_differs(model, pipeline_model, arm_models=arm_models)
        except ValueError as exc:
            # UnknownModelFamily is a ValueError: a family that cannot be
            # established refuses the record, exactly like the judge's own id.
            refused = str(exc)
            refused_kind = REFUSED_FOR_MODEL
            break
    if refused is None:
        refused = unreadable_refusal(record)
        if refused is not None:
            refused_kind = REFUSED_FOR_NOTICE
    if refused is None and strict_model:
        # #3887 — after the two rules above, so a model of the pipeline's
        # family, or a notice nobody could read, keeps its own (stronger)
        # reason.
        refused = strict_refusal(record, list(dict.fromkeys(candidates)), strict_model)
        if refused is not None:
            refused_kind = REFUSED_FOR_STRICT
    state = notice_state(record)
    return {
        "notice": state in (NOTICE_READABLE, NOTICE_UNREADABLE),
        "models": notice_models,
        "stream_models": stream_models,
        "refused": refused,
        "refused_kind": refused_kind,
    }
