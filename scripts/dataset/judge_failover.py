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

Nothing here calls a model and reads no corpus: the notice is decoded from
the response the call already brought.
"""

from __future__ import annotations

import base64
import binascii
import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

from argumentation_analysis.evaluation.model_family import assert_judge_differs

#: The header claudish sets the notice in (both the streaming and the JSON
#: response; a relay passes it through).
NOTICE_HEADER = "x-claudish-failover-notice"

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


def assess(
    record: Dict[str, Any],
    pipeline_model: str,
    arm_models: Sequence[str] = (),
) -> Dict[str, Any]:
    """What the record says served it: the models a notice names, and the refusal.

    Every model the record says answered goes through ``assert_judge_differs``
    — the provider's own ``answered_model`` first, then the models the notice
    names. Two fields, one rule: a substitution can leave the requested id in
    ``body.model`` (the notice catches it), or overwrite it (the field
    catches it), and either way the model of the pipeline's family must not
    count. A model whose family cannot be established refuses the record too:
    "cannot be shown to differ" is not "differs".

    ``refused`` is ``None`` when the record may be counted. It carries the
    reason when it may not, and the reason names the model — a reader of the
    record knows which substitution broke the bar, not merely that something
    did.

    ``models`` are the notice's — what the flag names. A notice that names no
    model, or a header nobody could read, is flagged through the record's
    ``failover_notice`` / ``failover_notice_problem`` and refuses nothing: no
    model was named, so no family was contradicted. The reader is not turned
    into a guess.
    """
    text = record.get("failover_notice")
    notice_models = [
        str(model) for model in (record.get("failover_models") or named_models(text))
    ]
    answered = record.get("answered_model")
    candidates = ([str(answered)] if answered else []) + notice_models
    refused: Optional[str] = None
    for model in dict.fromkeys(candidates):
        try:
            assert_judge_differs(model, pipeline_model, arm_models=arm_models)
        except ValueError as exc:
            # UnknownModelFamily is a ValueError: a family that cannot be
            # established refuses the record, exactly like the judge's own id.
            refused = str(exc)
            break
    return {
        "notice": bool(text) or bool(notice_models),
        "models": notice_models,
        "refused": refused,
    }
