"""#4367 — the one rule that says an analysis ended with an empty act.

Three readers, one rule. The judge reads it to refuse the arm (#3458,
#3817); the batch reads it to write the document's outcome; the panel's
runner reads it to decide what is finished. Until #4367 only the judge
held it, so one and the same state read "finished" to the runner and
"cannot be judged" to the judge: on the panel run c30 a document whose
Act II and Act III came out empty was recorded ``ok``, a resume kept it
as finished and skipped it, and the judge refused the pass.

An empty act alone is not the finding. A document with no acts BY DESIGN
(``non_argumentative``) has three; a campaign that renders no report
leaves them empty on every document. The finding is an empty act AND the
trace a writer leaves when it gives up: the act's entry in
``restitution_acts_degraded`` (the recorded motifs), or an error the
executor recorded (``state.errors``, #3817). Either half alone names
nothing.

The module stands alone on purpose — no import of the judge: the batch
and the runner read the judge's rule without loading the judge.

What a finding carries: ``act`` (the first empty act, in reading order),
``empty_acts``, ``trace`` (which of the two traces was read) and
``reason``. A reason is the closed vocabulary of the act writers (the
motif codes and their notes), never the document's text; an error count
is a count, never the messages.
"""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Tuple

# #3458 — the three act keys the rule reads; all three live at the
# state's root, the same level the fiche renderer reads them at.
ACT_KEYS: Tuple[str, ...] = ("act1_framing", "act2_narrative", "act3_conclusion")

# The outcome of a document whose analysis ended with an empty act. It is
# neither a success nor a cut: the run came back on its own, and one of its
# acts is missing. The runner keeps it out of its finished statuses.
EMPTY_ACT_STATUS = "degraded_empty_act"

DEGRADED_MAP = "restitution_acts_degraded"
ERRORS = "errors"


def state_of(state: Any) -> Mapping[str, Any]:
    """The analysis state inside what a dump or a signature holds.

    A signature keeps it under ``state``; a state dump is the state. The
    unwrapping is ``judge_panel.arm_health``'s own.
    """
    if not isinstance(state, Mapping):
        return {}
    inner = state.get("state")
    return inner if isinstance(inner, Mapping) and inner else state


def _empty_keys(st: Mapping[str, Any]) -> List[str]:
    return [key for key in ACT_KEYS if not str(st.get(key) or "").strip()]


def empty_act_keys(state: Any) -> List[str]:
    """The acts a report holds and this state does not, in reading order."""
    return _empty_keys(state_of(state))


def empty_act_finding(state: Any) -> Optional[Dict[str, Any]]:
    """The rule: an empty act AND a trace that a writer gave up.

    ``None`` when the state names nothing — every act rendered, or empty
    acts with no trace (a document with no acts by design).
    """
    st = state_of(state)
    empty = _empty_keys(st)
    if not empty:
        return None
    reported = st.get(DEGRADED_MAP)
    errors = st.get(ERRORS)
    count = len(errors) if isinstance(errors, list) else 0
    # #3458 — the report is the trace, as ``arm_health`` reads it: its
    # presence is what counts. Its entries are the act writers' own
    # account; a report of another shape still names its trace.
    reasons: Dict[str, Any] = {
        key: dict(reported[key])
        for key in ACT_KEYS
        if isinstance(reported, Mapping)
        and isinstance(reported.get(key), Mapping)
        and reported[key]
    }
    if reported:
        trace = DEGRADED_MAP
    elif count:
        # #3817 — no act ran, so no report: the executor's failure sink is
        # the only trace. Its messages stay in the state; a count travels.
        trace = ERRORS
        reasons = {ERRORS: count}
    else:
        return None
    return {
        "act": empty[0],
        "empty_acts": empty,
        "trace": trace,
        "reason": reasons,
    }
