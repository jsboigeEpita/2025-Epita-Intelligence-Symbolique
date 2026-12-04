"""Text→structured translator for bipolar/ABA formalisms (TR-1 #1419 / FP-17 #1236).

The structured-argumentation reasoners read formalism-specific artifacts from
the pipeline ``context`` — ``supports`` for bipolar argumentation, ``contraries``
for ABA. Until now nothing populated those keys from real text, so the five
structured formalisms ran on auto-shaped synthetic input and were honestly
labelled ``absent_no_translator`` by
:func:`state_writers._record_structured_arg_status`.

This module wires the FIRST translator: an LLM that, given the already-extracted
arguments + the source text, derives genuine **support** relations (bipolar) and
**assumption↔contrary** pairs (ABA) *from the text*. It is invoked lazily inside
``_invoke_bipolar`` / ``_invoke_aba`` (:mod:`invoke_callables`) only when no
genuine structured input was supplied by the caller — so a caller that already
provides real artifacts is never overridden.

Anti-théâtre HARD (#1019)
-------------------------
Relations returned by the LLM are **validated against the real argument
inventory**. The arguments are handed to the LLM as an enumerated list
(``arg1``..``argN``) and it must cite relations *by id*. Any relation that
references an id not in the inventory, or is otherwise malformed, is dropped.
If after validation nothing remains, the translator returns a
``TranslationResult`` whose ``cause`` discriminates *why* (the LLM ran and
found no genuine relations · no API key configured · the call raised) — never a
fabricated evaluation ("soustraire le gap, pas contourner le garde"). The
caller propagates ``cause`` into the context so
``_record_structured_arg_status`` labels the axis with its true status
(``no_genuine_relations`` / ``translator_unconfigured`` / ``translator_failed``)
instead of the #1236-era ``absent_no_translator`` catch-all (#1608). The
honest-absent gate itself is never modified: this module only feeds it genuine
input + a discriminated cause.

Privacy HARD
------------
LLM user content is the source text (truncated) + argument labels — never
committed. Outputs (supports/contraries referencing opaque arg labels) live in
gitignored state artifacts.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from functools import partial
from typing import Any, Callable, Dict, List, Optional, Tuple

from argumentation_analysis.core.endpoint_compat import resolved_json_response_format
from argumentation_analysis.core.reading_window import (
    LLM_EXTRACTION_WINDOW,
    selected_text,
)

logger = logging.getLogger("UnifiedPipeline")


class TranslatorUnconfigured(RuntimeError):
    """No LLM API key configured (#1608).

    Distinct from a runtime failure: the translator could not even attempt
    the work. Raised inside ``_llm_extract_relations`` and caught by each
    translator, which labels the axis ``translator_unconfigured`` rather than
    collapsing onto ``absent_no_translator``.
    """


# Discriminated causes for a structured-arg translation (#1608). The four
# values map 1:1 to the four statuses the recorder emits — a translator must
# never silently return an empty result without one of them.
CAUSE_EVALUATED = "evaluated"
CAUSE_TRANSLATOR_FAILED = "translator_failed"
CAUSE_NO_GENUINE_RELATIONS = "no_genuine_relations"
CAUSE_TRANSLATOR_UNCONFIGURED = "translator_unconfigured"


@dataclass
class TranslationResult:
    """Outcome of a structured-arg translation, carrying the discriminated cause.

    Replaces the bare ``[]`` / ``{}`` return that collapsed four distinct
    causes (translator raised · translator ran and found nothing · no API key
    · empty inventory) onto a single ``absent_no_translator`` label. The
    caller propagates ``cause`` into the pipeline context so
    :func:`state_writers._record_structured_arg_status` can label the axis
    honestly — *fail loud, not fail hard* (#1597): the run still completes,
    but the reason it ran degraded is now visible and attributed to its true
    cause, not the #1236-era "no translator" story.
    """

    relations: Any  # list | dict — the validated relations (empty when none)
    cause: str  # one of the CAUSE_* constants above
    error: str = ""  # exception type name, only when cause == translator_failed


# Cap the argument inventory handed to the LLM so prompt + response stay bounded
# (mirrors the [:40] cap in _extract_arguments_from_context, #708). Bipolar/ABA
# relations over a larger inventory would blow the JSON token ceiling without
# adding analytical value for a PoC.
_MAX_INVENTORY = 20


def _raw_count(data: object, key: str) -> int:
    """Count the items the LLM proposed under ``key``, tolerating any payload.

    Must be at least as tolerant as the ``_validate_*`` helpers (which return
    ``[]``/``{}`` on any non-list payload): a malformed LLM response (int/dict
    where a list is expected) must never raise here — ``len(non-sized)`` would
    crash the whole translation for the sake of a diagnostic.
    """
    if not isinstance(data, dict):
        return 0
    raw = data.get(key)
    return len(raw) if isinstance(raw, list) else 0


def _log_translation_yield(
    axis: str, data: object, raw_keys: Tuple[str, ...], kept: int
) -> None:
    """Record raw / kept / dropped for one translator call — UNCONDITIONALLY.

    ``CAUSE_NO_GENUINE_RELATIONS`` conflates two disjoint facts about a run:
    the model proposed **nothing**, or it proposed items that were **all
    dropped** at validation (unknown/fabricated ids → bare ``continue``). The
    cause is documented as a statement about the *source* (``state_writers``
    l.190) and fires identically in both cases, so downstream nobody can tell
    a silent model from a silent validator.

    #1649 answered exactly that question on the ASPIC axis, and only because an
    **unconditional** line carried the counts: an absence proves nothing when
    the only instrument is conditional on presence. This generalises that
    instrument to every axis. Emitting on every call (including the ``raw=0,
    kept=0`` case) is the whole point — a line that only prints when there is
    something to report cannot distinguish "nothing happened" from "the
    instrument was not reached".

    Diagnostic only: never changes what the translator returns.
    """
    raw = sum(_raw_count(data, k) for k in raw_keys)
    logger.info(
        "%s translator yield (#1706): raw=%d kept=%d dropped=%d [keys: %s]. "
        "raw=0 ⇒ the model proposed none; raw>0 & kept=0 ⇒ every proposal was "
        "dropped at validation. Both report no_genuine_relations.",
        axis,
        raw,
        kept,
        raw - kept,
        "/".join(raw_keys),
    )


def _build_inventory(
    arguments: List[str],
) -> Tuple[Dict[str, str], List[Dict[str, str]]]:
    """Enumerate the real arguments as ``{id: text}`` + the LLM-facing list.

    Skips empty/whitespace entries. Returns ``(arg_by_id, listed)`` where
    ``arg_by_id`` maps ``arg1``..``argN`` → canonical text and ``listed`` is the
    JSON-serializable ``[{"id": "arg1", "text": "..."}]`` handed to the LLM.
    """
    cleaned = [a.strip() for a in arguments if isinstance(a, str) and a.strip()]
    cleaned = cleaned[:_MAX_INVENTORY]
    arg_by_id: Dict[str, str] = {f"arg{i + 1}": text for i, text in enumerate(cleaned)}
    listed = [{"id": k, "text": v} for k, v in arg_by_id.items()]
    return arg_by_id, listed


# #3096 — the wire form of each relation kind's reply contract. The prose
# ``shape`` strings in ``_llm_extract_relations`` remain the prompt's source of
# truth; these schemas are the SAME contract in strict ``json_schema`` form
# (every property required, ``additionalProperties: false`` throughout — the
# form Anthropic's OpenAI-compatible endpoint accepts, measured 20/10). The two
# live one screen apart so a shape change without its schema is visible.
def _rationale() -> Dict[str, Any]:
    return {"type": "string"}


_STRICT_REPLY_SCHEMAS: Dict[str, Tuple[str, Dict[str, Any]]] = {
    "supports": (
        "structured_arg_supports",
        {
            "type": "object",
            "properties": {
                "supports": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "source": {"type": "string"},
                            "target": {"type": "string"},
                            "rationale": _rationale(),
                        },
                        "required": ["source", "target", "rationale"],
                        "additionalProperties": False,
                    },
                }
            },
            "required": ["supports"],
            "additionalProperties": False,
        },
    ),
    "contraries": (
        "structured_arg_contraries",
        {
            "type": "object",
            "properties": {
                "contraries": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "assumption": {"type": "string"},
                            "contrary": {"type": "string"},
                            "rationale": _rationale(),
                        },
                        "required": ["assumption", "contrary", "rationale"],
                        "additionalProperties": False,
                    },
                }
            },
            "required": ["contraries"],
            "additionalProperties": False,
        },
    ),
    "aspic_rules": (
        "structured_arg_aspic_rules",
        {
            "type": "object",
            "properties": {
                "rules": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "premises": {"type": "array", "items": {"type": "string"}},
                            "conclusion": {"type": "string"},
                            "name": {"type": "string"},
                            "rationale": _rationale(),
                        },
                        "required": ["premises", "conclusion", "name", "rationale"],
                        "additionalProperties": False,
                    },
                },
                "contradictions": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "attacker": {"type": "string"},
                            "target": {"type": "string"},
                            "rationale": _rationale(),
                        },
                        "required": ["attacker", "target", "rationale"],
                        "additionalProperties": False,
                    },
                },
                "undercuts": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "attacker": {"type": "string"},
                            "target_rule": {"type": "string"},
                            "rationale": _rationale(),
                        },
                        "required": ["attacker", "target_rule", "rationale"],
                        "additionalProperties": False,
                    },
                },
            },
            "required": ["rules", "contradictions", "undercuts"],
            "additionalProperties": False,
        },
    ),
    "setaf_attacks": (
        "structured_arg_setaf_attacks",
        {
            "type": "object",
            "properties": {
                "attacks": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "attackers": {"type": "array", "items": {"type": "string"}},
                            "target": {"type": "string"},
                            "rationale": _rationale(),
                        },
                        "required": ["attackers", "target", "rationale"],
                        "additionalProperties": False,
                    },
                }
            },
            "required": ["attacks"],
            "additionalProperties": False,
        },
    ),
    "dung_attacks": (
        "structured_arg_dung_attacks",
        {
            "type": "object",
            "properties": {
                "attacks": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "source": {"type": "string"},
                            "target": {"type": "string"},
                            "rationale": _rationale(),
                        },
                        "required": ["source", "target", "rationale"],
                        "additionalProperties": False,
                    },
                }
            },
            "required": ["attacks"],
            "additionalProperties": False,
        },
    ),
    "weighted_attacks": (
        "structured_arg_weighted_attacks",
        {
            "type": "object",
            "properties": {
                "attacks": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "source": {"type": "string"},
                            "target": {"type": "string"},
                            "weight": {"type": "number"},
                            "rationale": _rationale(),
                        },
                        "required": ["source", "target", "weight", "rationale"],
                        "additionalProperties": False,
                    },
                }
            },
            "required": ["attacks"],
            "additionalProperties": False,
        },
    ),
    "delp_program": (
        "structured_arg_delp_program",
        {
            "type": "object",
            "properties": {
                "facts": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "predicate": {"type": "string"},
                            "args": {
                                "type": "array",
                                "items": {"type": "string"},
                            },
                            "source": {
                                "type": "array",
                                "items": {"type": "string"},
                            },
                            "rationale": _rationale(),
                        },
                        "required": ["predicate", "args", "source", "rationale"],
                        "additionalProperties": False,
                    },
                },
                "strict_rules": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "head": {"type": "string"},
                            "body": {
                                "type": "array",
                                "items": {"type": "string"},
                            },
                            "source": {
                                "type": "array",
                                "items": {"type": "string"},
                            },
                            "rationale": _rationale(),
                        },
                        "required": ["head", "body", "source", "rationale"],
                        "additionalProperties": False,
                    },
                },
                "defeasible_rules": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "head": {"type": "string"},
                            "body": {
                                "type": "array",
                                "items": {"type": "string"},
                            },
                            "source": {
                                "type": "array",
                                "items": {"type": "string"},
                            },
                            "rationale": _rationale(),
                        },
                        "required": ["head", "body", "source", "rationale"],
                        "additionalProperties": False,
                    },
                },
                "queries": {
                    "type": "array",
                    "items": {"type": "string"},
                },
            },
            "required": ["facts", "strict_rules", "defeasible_rules", "queries"],
            "additionalProperties": False,
        },
    ),
}


async def _llm_extract_relations(
    input_text: str, arguments: List[str], relation_kind: str
) -> Dict[str, Any]:
    """Call the LLM to extract ``relation_kind`` relations over the inventory.

    Mirrors the :func:`_invoke_fact_extraction` call shape (guarded completion,
    determinism params, JSON mode, ``_parse_json_from_llm``). Returns the parsed
    JSON dict (possibly empty). Raises on no-API-key / unrecoverable call failure
    so the caller can fall back to honest-absent.

    ``relation_kind`` is ``"supports"`` or ``"contraries"`` and drives the prompt
    + the expected JSON shape.

    #3096 — the JSON MODE is the one per-provider decision
    (:mod:`argumentation_analysis.core.endpoint_compat`): providers that reject
    ``json_object`` receive the reply contract as ``json_schema`` with
    ``strict: true`` (the same contract the prompt states in prose — the shapes
    below are their wire form); other providers keep ``json_object``, the mode
    every existing cassette was recorded with.
    """
    # Lazy import: invoke_callables imports this module lazily from the handlers,
    # so importing its helpers here is safe at call time (no module-load cycle).
    from argumentation_analysis.orchestration.invoke_callables import (
        _get_determinism_params,
        _get_openai_client,
        _guarded_chat_completion,
        _parse_json_from_llm,
    )

    arg_by_id, listed = _build_inventory(arguments)
    if not arg_by_id:
        logger.debug(
            "%s translator: empty argument inventory — nothing to relate.",
            relation_kind,
        )
        return {}

    client, model_id = _get_openai_client()
    if client is None:
        logger.info(
            "%s translator: no LLM API key configured — cannot translate.",
            relation_kind,
        )
        raise TranslatorUnconfigured("no LLM API key configured")

    inventory_json = ", ".join(
        f'{{"id":"{a["id"]}","text":"{a["text"][:140]}"}}' for a in listed
    )

    if relation_kind == "supports":
        task = (
            "Identify SUPPORT relations between these arguments: a support is a "
            "pair (source, target) where the source argument *reinforces or "
            "entails* the target argument's conclusion. Only relate arguments "
            "present in the inventory (cite by id)."
        )
        shape = (
            '{"supports": [{"source": "argN", "target": "argM", '
            '"rationale": "one short sentence"}]}'
        )
    elif relation_kind == "contraries":
        task = (
            "Identify ASSUMPTIONS and their CONTRARIES among these arguments: an "
            "assumption is a premise taken on faith (arguable), and its contrary "
            "is the sentence that would defeat it (often its negation). Only name "
            "assumptions present in the inventory (cite by id); the contrary is "
            "free-form text."
        )
        shape = (
            '{"contraries": [{"assumption": "argN", "contrary": "defeating sentence", '
            '"rationale": "one short sentence"}]}'
        )
    elif relation_kind == "aspic_rules":
        task = (
            "Identify DEFEASIBLE INFERENCE rules, CONTRADICTIONS, and UNDERCUTS "
            "among these arguments:\n"
            "- A RULE is (premises, conclusion) where the premise argument(s) "
            "defeasibly lead to — justify — the conclusion argument. Give each "
            "rule a short stable `name` so an undercut can reference it.\n"
            "- A CONTRADICTION is (attacker, target): the attacker argument "
            "gives a reason AGAINST the target argument (rebuts its conclusion "
            "or undermines its premise). Cite both by id.\n"
            "- An UNDERCUT is (attacker, target_rule): the attacker contests the "
            "RIGHT TO INFER of a rule you named above (not its premise or "
            "conclusion, but the inference itself). `target_rule` must be a name "
            "you gave to a rule in this same response.\n"
            "Cite every attacker/target/premise/conclusion by id present in the "
            "inventory. Report a relation ONLY when the text genuinely supports "
            "it — do NOT connect unrelated arguments."
        )
        shape = (
            '{"rules": [{"premises": ["argN"], "conclusion": "argM", '
            '"name": "rule_id", "rationale": "one short sentence"}], '
            '"contradictions": [{"attacker": "argN", "target": "argM", '
            '"rationale": "one short sentence"}], '
            '"undercuts": [{"attacker": "argN", "target_rule": "rule_id", '
            '"rationale": "one short sentence"}]}'
        )
    elif relation_kind == "setaf_attacks":
        task = (
            "Identify SET (collective) ATTACKS among these arguments: a SetAF "
            "attack is a SET of arguments that JOINTLY defeat a target argument "
            "— no single attacker defeats it alone, but together they do (a "
            "joint attack). Report an ordinary pairwise attack as a singleton "
            "attacker set. Cite every attacker AND the target by id; every id "
            "must be present in the inventory. Report an attack ONLY when the "
            "text genuinely presents the attackers as undermining the target — "
            "do NOT connect unrelated arguments."
        )
        shape = (
            '{"attacks": [{"attackers": ["argN"], "target": "argM", '
            '"rationale": "one short sentence"}]}'
        )
    elif relation_kind == "dung_attacks":
        task = (
            "Identify ATTACK relations among these arguments: an attack is a "
            "pair (source, target) where the source argument DEFEATS the target "
            "— it rebuts the target's conclusion or undermines a premise the "
            "target rests on. Cite source AND target by id; every id must be "
            "present in the inventory. The attacker must itself be one of the "
            "listed arguments: name the argument that carries the objection, "
            "never the name of a fallacy or of a counter-argument that is not "
            "in the list. Report an attack ONLY when the text genuinely "
            "presents the source as defeating the target — do NOT connect "
            "unrelated arguments."
        )
        shape = (
            '{"attacks": [{"source": "argN", "target": "argM", '
            '"rationale": "one short sentence"}]}'
        )
    elif relation_kind == "weighted_attacks":
        task = (
            "Identify WEIGHTED ATTACKS among these arguments: a weighted attack "
            "is a pair (source, target) where the source argument attacks the "
            "target, together with a WEIGHT in [0.0, 1.0] expressing how strongly "
            "the source defeats the target (1.0 = total defeat, 0.0 = negligible). "
            "Cite source AND target by id; every id must be present in the "
            "inventory. Report an attack ONLY when the text genuinely presents "
            "the source as undermining the target — do NOT connect unrelated "
            "arguments."
        )
        shape = (
            '{"attacks": [{"source": "argN", "target": "argM", "weight": 0.8, '
            '"rationale": "one short sentence"}]}'
        )
    elif relation_kind == "delp_program":
        # #3546 (asks 2-6): one producer derives the defeasible KB from the
        # run's own units. Atoms are OPAQUE snake_case identifiers (privacy:
        # the program is the surface #1702 scrubs — no source text rides in
        # an atom). ``source`` cites the inventory ids each entry rests on.
        task = (
            "Build a DEFEASIBLE LOGIC PROGRAM (DeLP) from these arguments:\n"
            "- FACTS: unconditional statements the text asserts (predicate "
            "over lowercase constants).\n"
            "- STRICT RULES: inferences that hold WITHOUT exception in the "
            "text (head <- body).\n"
            "- DEFEASIBLE RULES: inferences that hold USUALLY (head -< "
            "body) — the text's 'usually', 'as a rule', 'in general'.\n"
            "- QUERIES: the CONTESTED conclusion(s) — the literal(s) the "
            "defeasible rules pull in opposite directions.\n"
            "Predicates and constants: lowercase snake_case ASCII (letters, "
            "digits, underscore), no spaces. Variables: Uppercase first "
            "letter. Strong negation: '~' before the predicate. Cite in "
            "`source` the id(s) of the argument(s) each entry rests on; "
            "every id must be in the inventory. Report an entry ONLY when "
            "the text genuinely supports it."
        )
        shape = (
            '{"facts": [{"predicate": "city_funded", "args": ["annex"], '
            '"source": ["argN"], "rationale": "one short sentence"}], '
            '"strict_rules": [{"head": "city_funded(X)", "body": '
            '["heritage_zone(X)"], "source": ["argN"], "rationale": '
            '"one short sentence"}], '
            '"defeasible_rules": [{"head": "gets_permit(X)", "body": '
            '["city_funded(X)"], "source": ["argN"], "rationale": '
            '"one short sentence"}], '
            '"queries": ["gets_permit(annex)"]}'
        )
    else:
        raise ValueError(f"unknown relation_kind: {relation_kind!r}")

    system_content = (
        "You are an expert in formal argumentation theory. "
        + task
        + " If no genuine relations of this kind exist in the text, return an empty "
        "list — do NOT invent relations. "
        "Respond with ONLY a JSON object of this shape:\n" + shape
    )
    user_content = (
        f"Source text (excerpt):\n"
        f"{selected_text(input_text, LLM_EXTRACTION_WINDOW, 'structured_arg_relations')}\n\n"
        f"Arguments (id → text):\n[{inventory_json}]\n\n"
        f"Return the {relation_kind} JSON."
    )

    det_params = _get_determinism_params()
    llm_kwargs: Dict[str, Any] = dict(det_params)
    # #3096 — the ONE JSON-mode decision, per provider. ``json_object`` is a
    # measured 400 on Anthropic's OpenAI-compatible endpoint; there the reply
    # contract travels as ``json_schema`` with ``strict: true`` (the only
    # accepted form). On providers without a schema the decision returns None
    # and the key stays unset (prompt-only JSON).
    schema_name, reply_schema = _STRICT_REPLY_SCHEMAS[relation_kind]
    response_format, _base_url = resolved_json_response_format(
        schema_name, reply_schema
    )
    if response_format is not None:
        llm_kwargs["response_format"] = response_format
    # #3658 follow-up (R1203): an explicit cap - the DeLP/ASPIC phases that
    # call this translator stopped at claudish's 4096 ingress default on the
    # measured doc_J pass. The shared PHASE_MAX_TOKENS ceiling sizes thinking
    # plus the JSON; 0 omits the param. A model whose endpoint rejects the
    # max_tokens spelling keeps the existing 400-driven refusal below.
    from argumentation_analysis.orchestration.invoke_callables import (
        _PHASE_MAX_TOKENS,
    )

    if _PHASE_MAX_TOKENS and "max_tokens" not in llm_kwargs:
        llm_kwargs["max_tokens"] = _PHASE_MAX_TOKENS
    response = await _guarded_chat_completion(
        client,
        model=model_id,
        messages=[
            {"role": "system", "content": system_content},
            {"role": "user", "content": user_content},
        ],
        **llm_kwargs,
    )
    raw = response.choices[0].message.content or ""
    data = _parse_json_from_llm(raw)
    return data


def _validate_supports(
    data: Dict[str, Any], arg_by_id: Dict[str, str]
) -> List[List[str]]:
    """Validate LLM support pairs against the real inventory.

    Drops any pair whose source/target id is unknown or equal (self-support is
    meaningless). Re-maps ids → canonical argument text so the bipolar framework
    connects real nodes. Dedup preserves first-seen order.
    """
    raw = data.get("supports", []) if isinstance(data, dict) else []
    if not isinstance(raw, list):
        return []
    seen: set[Tuple[str, str]] = set()
    out: List[List[str]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        src_id = str(item.get("source", "")).strip()
        tgt_id = str(item.get("target", "")).strip()
        if src_id not in arg_by_id or tgt_id not in arg_by_id:
            continue  # fabricated / malformed → dropped (anti-théâtre)
        if src_id == tgt_id:
            continue  # self-support is not a genuine relation
        src, tgt = arg_by_id[src_id], arg_by_id[tgt_id]
        key = (src, tgt)
        if key in seen:
            continue
        seen.add(key)
        out.append([src, tgt])
    return out


def _validate_contraries(
    data: Dict[str, Any], arg_by_id: Dict[str, str]
) -> Dict[str, str]:
    """Validate LLM assumption↔contrary pairs against the real inventory.

    Drops any pair whose assumption id is unknown. Re-maps the assumption id →
    canonical argument text. The contrary stays as the LLM's defeating sentence.
    Last-write-wins on duplicate assumptions.
    """
    raw = data.get("contraries", []) if isinstance(data, dict) else []
    if not isinstance(raw, list):
        return {}
    out: Dict[str, str] = {}
    for item in raw:
        if not isinstance(item, dict):
            continue
        asump_id = str(item.get("assumption", "")).strip()
        contrary = str(item.get("contrary", "")).strip()
        if asump_id not in arg_by_id or not contrary:
            continue  # fabricated / malformed → dropped (anti-théâtre)
        out[arg_by_id[asump_id]] = contrary
    return out


def _sanitize_rule_name(raw: Any) -> str:
    """Reduce a free-form rule name to a stable, collision-safe identifier.

    Rule names are Tweety ``Proposition`` names when negated (the undercut path,
    #1678) — they must be ``[A-Za-z0-9_]``. We prefix ``def_`` so a rule name
    never collides with an argument atom (``arg_*``) or a strict-rule head. The
    mapping is lossy by design: PL labels are opaque.
    """
    import re as _re

    cleaned = _re.sub(r"[^A-Za-z0-9_]+", "_", str(raw)).strip("_").lower()
    if not cleaned:
        return "def_rule"
    return f"def_{cleaned}"[:48]


def _validate_aspic_rules(
    data: Dict[str, Any],
    arg_by_id: Dict[str, str],
    atom_fn: Callable[[str], str],
) -> List[Dict[str, Any]]:
    """Validate LLM defeasible-rule proposals against the real inventory.

    A genuine defeasible rule links real arguments: the conclusion id **and every
    premise id** must be in the inventory (a rule citing any absent id is a
    fabricated relation → the whole rule is dropped, anti-théâtre #1019), and at
    least one premise must remain after removing any premise equal to the
    conclusion (a rule concluding one of its own premises is vacuous).

    Ids are mapped to canonical argument text, then to stable PL atoms via
    ``atom_fn`` — called with the member ONLY (#3064: the declared contract is
    ``Callable[[str], str]``; the ``arg`` prefix binding belongs to the callable
    — the default is ``_pl_atom`` bound to ``arg`` — never to the validators).
    All argument atoms share that prefix so that an argument
    used as a conclusion of one rule and as a premise of another maps to the SAME
    atom — genuine ASPIC+ rule chaining. Returns handler-shaped
    ``{head, body, name}`` dicts. Dedup on ``(head, frozenset(body))``.

    A caller-supplied ``name`` (#1678) is preserved (sanitized) so the LLM can
    target a rule by its own name in an undercut; otherwise a stable
    ``def_rule_N`` is assigned. Names are guaranteed unique.
    """
    raw = data.get("rules", []) if isinstance(data, dict) else []
    if not isinstance(raw, list):
        return []
    seen: set[Tuple[str, frozenset[str]]] = set()
    used_names: set[str] = set()
    out: List[Dict[str, Any]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        premises = item.get("premises", [])
        if isinstance(premises, str):
            premises = [premises]
        if not isinstance(premises, list):
            continue
        concl_id = str(item.get("conclusion", "")).strip()
        prem_ids = [str(p).strip() for p in premises]
        # Every cited id must be real — a rule citing any unknown id is dropped
        # wholesale (never salvaged into a partly-fabricated rule).
        if concl_id not in arg_by_id:
            continue
        if not prem_ids or any(pid not in arg_by_id for pid in prem_ids):
            continue
        prem_ids = [pid for pid in prem_ids if pid != concl_id]
        if not prem_ids:
            continue  # only premise was the conclusion itself → vacuous
        head_atom = atom_fn(arg_by_id[concl_id])
        body_atoms: List[str] = []
        body_seen: set[str] = set()
        for pid in prem_ids:
            a = atom_fn(arg_by_id[pid])
            if a not in body_seen:
                body_seen.add(a)
                body_atoms.append(a)
        key = (head_atom, frozenset(body_atoms))
        if key in seen:
            continue
        seen.add(key)
        # #1678: preserve a caller-supplied name (sanitized + unique) so an
        # undercut can target it; else a stable positional name.
        name = _unique_rule_name(
            (
                _sanitize_rule_name(item.get("name"))
                if item.get("name")
                else f"def_rule_{len(out) + 1}"
            ),
            used_names,
        )
        used_names.add(name)
        out.append({"head": head_atom, "body": body_atoms, "name": name})
    return out


def _unique_rule_name(base: str, used: set[str]) -> str:
    """Return ``base`` made unique against ``used`` (suffix _2, _3, …)."""
    if base not in used:
        return base
    i = 2
    while f"{base}_{i}" in used:
        i += 1
    return f"{base}_{i}"


def _validate_aspic_contradictions(
    data: Dict[str, Any],
    arg_by_id: Dict[str, str],
    atom_fn: Callable[[str], str],
    used_names: set[str],
) -> List[Dict[str, Any]]:
    """Validate LLM contradiction proposals into negated-head defeasible rules.

    #1678: a contradiction ``{attacker, target}`` says *the attacker argument
    provides a reason against the target argument*. It is rendered as a
    defeasible rule whose conclusion is ``Negation(atome(target))`` and whose
    body is ``[atome(attacker)]``. The handler qualifies the scope (rebut if the
    negated atom is a conclusion elsewhere, undermine if it is a premise)
    structurally — never from keywords.

    Both ids must be in the inventory; any absent id drops the whole relation
    (anti-théâtre #1019). A self-contradiction (attacker == target) is vacuous
    and dropped.
    """
    raw = data.get("contradictions", []) if isinstance(data, dict) else []
    if not isinstance(raw, list):
        return []
    out: List[Dict[str, Any]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        atk_id = str(item.get("attacker", "")).strip()
        tgt_id = str(item.get("target", "")).strip()
        if atk_id not in arg_by_id or tgt_id not in arg_by_id:
            continue  # fabricated id → dropped
        if atk_id == tgt_id:
            continue  # self-contradiction → vacuous
        head_atom = atom_fn(arg_by_id[tgt_id])
        body_atom = atom_fn(arg_by_id[atk_id])
        name = _unique_rule_name("def_con", used_names)
        used_names.add(name)
        out.append(
            {
                "head": head_atom,
                "body": [body_atom],
                "name": name,
                "head_negated": True,
            }
        )
    return out


def _validate_aspic_undercuts(
    data: Dict[str, Any],
    arg_by_id: Dict[str, str],
    atom_fn: Callable[[str], str],
    valid_rule_names: set[str],
    used_names: set[str],
) -> List[Dict[str, Any]]:
    """Validate LLM undercut proposals into negated-rule-name defeasible rules.

    #1678: an undercut ``{attacker, target_rule}`` contests the RIGHT TO INFER
    of a rule (the asymmetric attack unique to ASPIC+). It is rendered as a
    defeasible rule whose conclusion is ``Negation(Proposition(target_rule))``
    and whose body is ``[atome(attacker)]``. ``target_rule`` must be the name of
    a rule the LLM itself supplied and that survived validation (sanitized
    identically on both sides so the match is exact); any other name drops the
    relation (anti-théâtre #1019).
    """
    raw = data.get("undercuts", []) if isinstance(data, dict) else []
    if not isinstance(raw, list):
        return []
    out: List[Dict[str, Any]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        atk_id = str(item.get("attacker", "")).strip()
        tgt_rule = str(item.get("target_rule", "")).strip()
        if atk_id not in arg_by_id:
            continue
        # The target must be a rule the LLM named AND that survived validation.
        # Sanitize identically to _validate_aspic_rules so the names match.
        sanitized = _sanitize_rule_name(tgt_rule) if tgt_rule else ""
        if not sanitized or sanitized not in valid_rule_names:
            continue  # references a rule that does not exist → dropped
        body_atom = atom_fn(arg_by_id[atk_id])
        name = _unique_rule_name("def_unc", used_names)
        used_names.add(name)
        out.append(
            {
                "head": sanitized,
                "body": [body_atom],
                "name": name,
                "head_negated": True,
            }
        )
    return out


def _validate_setaf_attacks(
    data: Dict[str, Any], arg_by_id: Dict[str, str]
) -> List[Dict[str, Any]]:
    """Validate LLM SetAF joint-attack proposals against the real inventory.

    A SetAF (Set Argumentation Framework) attack is collective: a SET of
    arguments jointly attacks a target. The target id AND every attacker id must
    be in the inventory — a joint-attack citing any absent id is dropped
    wholesale (never salvaged into a partly-fabricated attack, anti-théâtre
    #1019). The target is removed from the attacker set (self-attack is
    vacuous), and the attack is dropped if no attacker remains. Ids are re-mapped
    to canonical argument text so the framework connects real nodes. Returns
    handler-shaped ``{attackers, target}`` dicts. Dedup on
    ``(frozenset(attackers), target)``.
    """
    raw = data.get("attacks", []) if isinstance(data, dict) else []
    if not isinstance(raw, list):
        return []
    seen: set[Tuple[frozenset[str], str]] = set()
    out: List[Dict[str, Any]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        attackers = item.get("attackers", [])
        if isinstance(attackers, str):
            attackers = [attackers]
        if not isinstance(attackers, list):
            continue
        tgt_id = str(item.get("target", "")).strip()
        atk_ids = [str(a).strip() for a in attackers]
        # Target and every attacker must be real — any unknown id drops the
        # whole joint-attack (never a partly-fabricated attacker set).
        if tgt_id not in arg_by_id:
            continue
        if not atk_ids or any(aid not in arg_by_id for aid in atk_ids):
            continue
        atk_ids = [aid for aid in atk_ids if aid != tgt_id]
        if not atk_ids:
            continue  # only attacker was the target itself → vacuous self-attack
        # Dedup attacker ids within the set (preserve first-seen order).
        uniq_ids: List[str] = []
        id_seen: set[str] = set()
        for aid in atk_ids:
            if aid not in id_seen:
                id_seen.add(aid)
                uniq_ids.append(aid)
        atk_texts = [arg_by_id[aid] for aid in uniq_ids]
        tgt_text = arg_by_id[tgt_id]
        key = (frozenset(atk_texts), tgt_text)
        if key in seen:
            continue
        seen.add(key)
        out.append({"attackers": atk_texts, "target": tgt_text})
    return out


def _validate_dung_attacks(
    data: Dict[str, Any], arg_by_id: Dict[str, str]
) -> List[List[str]]:
    """Validate LLM pairwise attack proposals against the real inventory (#1698).

    A Dung attack is the degenerate SetAF case — a single attacker and a target
    — so this is :func:`_validate_setaf_attacks` with an attacker set of size
    one, returning the ``[source, target]`` pair shape the Dung-family handlers
    consume (identical to what ``_generate_attacks_from_args`` returned).

    Both endpoints must be inventory members. That is the whole point of #1698:
    the producer this replaces minted ``fallacy_{i}_{label}`` and ``CA: {text}``
    sources, neither of which is ever a node of the frame, so every edge landed
    outside the graph and nothing could ever be rejected. Here an edge naming
    any unknown id is dropped (anti-théâtre #1019) — never salvaged by promoting
    the attacker to a node, which would make it an unattacked argument that
    always wins.

    Self-attacks are dropped (not a genuine relation between two arguments).
    Ids are re-mapped to canonical argument text so the frame connects real
    nodes. Dedup on ``(source, target)``; direction is preserved, never
    symmetrised — ``a`` attacking ``b`` does not make ``b`` attack ``a``.
    """
    raw = data.get("attacks", []) if isinstance(data, dict) else []
    if not isinstance(raw, list):
        return []
    seen: set[Tuple[str, str]] = set()
    out: List[List[str]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        src_id = str(item.get("source", "")).strip()
        tgt_id = str(item.get("target", "")).strip()
        if src_id not in arg_by_id or tgt_id not in arg_by_id:
            continue  # fabricated / malformed → dropped (anti-théâtre #1019)
        if src_id == tgt_id:
            continue  # self-attack is not a genuine relation
        src, tgt = arg_by_id[src_id], arg_by_id[tgt_id]
        key = (src, tgt)
        if key in seen:
            continue
        seen.add(key)
        out.append([src, tgt])
    return out


def _validate_weighted_attacks(
    data: Dict[str, Any], arg_by_id: Dict[str, str]
) -> List[Tuple[str, str, float]]:
    """Validate LLM weighted-attack proposals against the real inventory.

    A weighted attack is a ``(source, target, weight)`` triple: the source and
    target ids must both be in the inventory and distinct (self-attack is not
    genuine), and the weight must be a number in ``[0, 1]``. A triple citing any
    unknown id is dropped (anti-théâtre #1019); a non-numeric weight is dropped
    (no fabricated confidence). Weights outside ``[0, 1]`` are CLAMPED — the
    attack relation is genuine, only the magnitude needs sanitising to the valid
    range. Ids are re-mapped to canonical argument text. Returns
    ``(source_text, target_text, weight)`` tuples. Dedup on ``(source, target)``
    keeps the first weight seen.
    """
    raw = data.get("attacks", []) if isinstance(data, dict) else []
    if not isinstance(raw, list):
        return []
    seen: set[Tuple[str, str]] = set()
    out: List[Tuple[str, str, float]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        src_id = str(item.get("source", "")).strip()
        tgt_id = str(item.get("target", "")).strip()
        if src_id not in arg_by_id or tgt_id not in arg_by_id:
            continue  # fabricated / malformed → dropped (anti-théâtre)
        if src_id == tgt_id:
            continue  # self-attack is not a genuine relation
        try:
            w = float(item.get("weight", 0.5))
        except (TypeError, ValueError):
            continue  # non-numeric weight → dropped (no fabricated confidence)
        # Clamp to the valid [0, 1] range — the relation is genuine, the
        # magnitude is sanitised rather than invented or discarded.
        w = max(0.0, min(1.0, w))
        src, tgt = arg_by_id[src_id], arg_by_id[tgt_id]
        key = (src, tgt)
        if key in seen:
            continue
        seen.add(key)
        out.append((src, tgt, w))
    return out


async def translate_to_bipolar_supports(
    input_text: str, arguments: List[str]
) -> TranslationResult:
    """Derive genuine bipolar support relations from the text + arguments.

    Returns a ``TranslationResult`` whose ``relations`` is a list of
    ``[source, target]`` pairs (canonical argument texts), validated against
    the real inventory. The ``cause`` discriminates why the axis is absent
    when ``relations`` is empty: ``no_genuine_relations`` (ran, found none —
    an analytical result), ``translator_unconfigured`` (no API key), or
    ``translator_failed`` (the call raised — ``error`` carries the type).
    Anti-théâtre #1019 / #1608: the caller labels the axis from ``cause``,
    never fabricating supports.
    """
    arg_by_id, _ = _build_inventory(arguments)
    if not arg_by_id:
        return TranslationResult(relations=[], cause=CAUSE_NO_GENUINE_RELATIONS)
    try:
        data = await _llm_extract_relations(input_text, arguments, "supports")
    except TranslatorUnconfigured:
        return TranslationResult(relations=[], cause=CAUSE_TRANSLATOR_UNCONFIGURED)
    except Exception as e:  # network / parse / budget — never fatal to the run
        logger.warning(
            "Bipolar supports translator failed (%s) — staying absent.",
            type(e).__name__,
        )
        return TranslationResult(
            relations=[], cause=CAUSE_TRANSLATOR_FAILED, error=type(e).__name__
        )
    supports = _validate_supports(data, arg_by_id)
    _log_translation_yield("Bipolar", data, ("supports",), len(supports))
    if supports:
        logger.info(
            "Bipolar translator: derived %d genuine support relation(s) from text.",
            len(supports),
        )
        return TranslationResult(relations=supports, cause=CAUSE_EVALUATED)
    return TranslationResult(relations=[], cause=CAUSE_NO_GENUINE_RELATIONS)


async def translate_to_aba_contraries(
    input_text: str, arguments: List[str]
) -> TranslationResult:
    """Derive genuine ABA assumption↔contrary pairs from the text + arguments.

    Returns a ``TranslationResult`` whose ``relations`` is an
    ``{assumption_text: contrary_sentence}`` dict validated against the real
    inventory. See :func:`translate_to_bipolar_supports` for the ``cause``
    contract (#1608).
    """
    arg_by_id, _ = _build_inventory(arguments)
    if not arg_by_id:
        return TranslationResult(relations={}, cause=CAUSE_NO_GENUINE_RELATIONS)
    try:
        data = await _llm_extract_relations(input_text, arguments, "contraries")
    except TranslatorUnconfigured:
        return TranslationResult(relations={}, cause=CAUSE_TRANSLATOR_UNCONFIGURED)
    except Exception as e:  # network / parse / budget — never fatal to the run
        logger.warning(
            "ABA contraries translator failed (%s) — staying absent.",
            type(e).__name__,
        )
        return TranslationResult(
            relations={}, cause=CAUSE_TRANSLATOR_FAILED, error=type(e).__name__
        )
    contraries = _validate_contraries(data, arg_by_id)
    _log_translation_yield("ABA", data, ("contraries",), len(contraries))
    if contraries:
        logger.info(
            "ABA translator: derived %d genuine contrary pair(s) from text.",
            len(contraries),
        )
        return TranslationResult(relations=contraries, cause=CAUSE_EVALUATED)
    return TranslationResult(relations={}, cause=CAUSE_NO_GENUINE_RELATIONS)


async def translate_to_aspic_rules(
    input_text: str,
    arguments: List[str],
    atomizer: Optional[Callable[[str], str]] = None,
) -> TranslationResult:
    """Derive genuine ASPIC+ defeasible inference rules from the text + arguments.

    Returns a ``TranslationResult`` whose ``relations`` is a list of
    handler-shaped ``{head, body, name}`` rule dicts with PL-atom
    heads/bodies, validated against the real inventory. See
    :func:`translate_to_bipolar_supports` for the ``cause`` contract (#1608).

    ``atomizer`` maps an inventory member to its PL atom — injectable so the
    caller can mint unit ids as atoms (#3014: a member's atom is its ``arg_N``
    when the population minted one). Defaults to ``_pl_atom`` bound to the
    ``arg`` prefix (slug + hash). It is called with the member only — the
    prefix binding belongs to the callable, never to the validators (#3064).

    Only **defeasible** rules are derived: natural-language argumentation is
    defeasible, and strict rules / preference orderings are not reliably
    extractable from prose (they stay auto-shaped, honestly not a genuine strict
    layer). Feeding genuine defeasible rules is sufficient to flip the
    honest-absent gate to ``evaluated`` — ``_STRUCTURED_ARG_INPUT_KEYS[
    'aspic_plus_reasoning']`` accepts ``defeasible_rules``. The gate itself is
    never modified.
    """
    arg_by_id, _ = _build_inventory(arguments)
    if not arg_by_id:
        return TranslationResult(relations=[], cause=CAUSE_NO_GENUINE_RELATIONS)
    try:
        data = await _llm_extract_relations(input_text, arguments, "aspic_rules")
    except TranslatorUnconfigured:
        return TranslationResult(relations=[], cause=CAUSE_TRANSLATOR_UNCONFIGURED)
    except Exception as e:  # network / parse / budget — never fatal to the run
        logger.warning(
            "ASPIC+ rules translator failed (%s) — staying absent.",
            type(e).__name__,
        )
        return TranslationResult(
            relations=[], cause=CAUSE_TRANSLATOR_FAILED, error=type(e).__name__
        )
    # _pl_atom lives in invoke_callables (lazy import — no module-load cycle).
    from argumentation_analysis.orchestration.invoke_callables import _pl_atom

    # #3064: the declared contract is Callable[[str], str] — the validators
    # call the atomizer with the member only. The default keeps producing the
    # very same atoms as before (slug + hash under ``arg``) by binding the
    # prefix HERE instead of passing it at each validator call site.
    _atoms = atomizer if atomizer is not None else partial(_pl_atom, prefix="arg")
    rules = _validate_aspic_rules(data, arg_by_id, _atoms)
    # #1678: the contradictions + undercuts channels. Contradictions render as
    # negated-head rules (rebut/undermine, qualified structurally by the
    # handler); undercuts render as negated-rule-name rules. Undercuts may only
    # target rules that survived validation (ids/names validated identically),
    # so they run AFTER rules. All three share the used-names namespace.
    used_names = {r["name"] for r in rules}
    contradictions = _validate_aspic_contradictions(data, arg_by_id, _atoms, used_names)
    undercuts = _validate_aspic_undercuts(
        data, arg_by_id, _atoms, set(used_names), used_names
    )

    # #1649 diagnostics (coord R783): on real corpus the handler emits 0 attack
    # even though this translator ran (status "evaluated", axioms_count>0 ⇒
    # #1679 leaf-atom derivation fired). The axis is alive end-to-end but
    # produces no attack because no ``head_negated`` rule reaches the handler.
    # This counter distinguishes the two remaining hypotheses WITHOUT further
    # code — a corpus run's log answers it:
    #   - raw>0, kept=0  ⇒ the LLM DID emit contradictions/undercuts, all
    #     SILENTLY DROPPED at validation (fabricated id / self / non-existent
    #     rule → bare ``continue`` in _validate_aspic_*).
    #   - raw=0          ⇒ the LLM emitted NONE (a prompt/LLM question, not
    #     plumbing).
    # Surfaced as a warning so it is visible even when base rules make
    # ``relations`` non-empty and the info log below hides the drop. The count
    # tolerates any payload shape — see :func:`_raw_count` (hoisted to module
    # level in #1706 so every axis gets the same instrument).
    _raw_contradictions = _raw_count(data, "contradictions")
    _raw_undercuts = _raw_count(data, "undercuts")
    if _raw_contradictions or _raw_undercuts:
        logger.warning(
            "ASPIC+ #1649 diagnostics: LLM proposed %d contradiction(s) "
            "(kept %d, dropped %d) and %d undercut(s) (kept %d, dropped %d). "
            "Drops = fabricated/self ids or non-existent rule names "
            "(anti-#1019 validation). If kept==0, no head_negated rule reaches "
            "the handler ⇒ 0 attack.",
            _raw_contradictions,
            len(contradictions),
            _raw_contradictions - len(contradictions),
            _raw_undercuts,
            len(undercuts),
            _raw_undercuts - len(undercuts),
        )
    relations = rules + contradictions + undercuts
    # The ASPIC info log below is conditional on ``relations`` being non-empty:
    # its coverage on the #1649 runs was accidental (base rules happened to be
    # non-empty). The unconditional line is the one that makes an absence
    # readable.
    _log_translation_yield(
        "ASPIC+", data, ("rules", "contradictions", "undercuts"), len(relations)
    )
    if relations:
        logger.info(
            "ASPIC+ translator: derived %d rule(s) (%d base, %d contradiction(s), "
            "%d undercut(s)) from text.",
            len(relations),
            len(rules),
            len(contradictions),
            len(undercuts),
        )
        return TranslationResult(relations=relations, cause=CAUSE_EVALUATED)
    return TranslationResult(relations=[], cause=CAUSE_NO_GENUINE_RELATIONS)


async def translate_to_setaf_attacks(
    input_text: str, arguments: List[str]
) -> TranslationResult:
    """Derive genuine SetAF joint attacks from the text + arguments.

    Returns a ``TranslationResult`` whose ``relations`` is a list of
    handler-shaped ``{attackers, target}`` joint-attack dicts (canonical
    argument texts), validated against the real inventory. See
    :func:`translate_to_bipolar_supports` for the ``cause`` contract (#1608).
    The gate ``_STRUCTURED_ARG_INPUT_KEYS['setaf_reasoning']`` accepts
    ``set_attacks``; the gate itself is never modified.
    """
    arg_by_id, _ = _build_inventory(arguments)
    if not arg_by_id:
        return TranslationResult(relations=[], cause=CAUSE_NO_GENUINE_RELATIONS)
    try:
        data = await _llm_extract_relations(input_text, arguments, "setaf_attacks")
    except TranslatorUnconfigured:
        return TranslationResult(relations=[], cause=CAUSE_TRANSLATOR_UNCONFIGURED)
    except Exception as e:  # network / parse / budget — never fatal to the run
        logger.warning(
            "SetAF attacks translator failed (%s) — staying absent.",
            type(e).__name__,
        )
        return TranslationResult(
            relations=[], cause=CAUSE_TRANSLATOR_FAILED, error=type(e).__name__
        )
    attacks = _validate_setaf_attacks(data, arg_by_id)
    _log_translation_yield("SetAF", data, ("attacks",), len(attacks))
    if attacks:
        # #1647: this line used to say "derived %d genuine joint attack(s)" for
        # a count that includes singleton attacker sets — the instrument named
        # *joint* a property nothing in the path tested. Report the split
        # instead; the singleton count is what a reader needs to see.
        collective = sum(
            1
            for a in attacks
            if isinstance(a.get("attackers"), list) and len(a["attackers"]) >= 2
        )
        logger.info(
            "SetAF translator: derived %d attack(s) from text (%d singleton, "
            "%d collective).",
            len(attacks),
            len(attacks) - collective,
            collective,
        )
        return TranslationResult(relations=attacks, cause=CAUSE_EVALUATED)
    return TranslationResult(relations=[], cause=CAUSE_NO_GENUINE_RELATIONS)


async def translate_to_weighted_attacks(
    input_text: str, arguments: List[str]
) -> TranslationResult:
    """Derive genuine weighted attacks from the text + arguments.

    Returns a ``TranslationResult`` whose ``relations`` is a list of
    ``(source, target, weight)`` triples (canonical argument texts, weight
    clamped to ``[0, 1]``), validated against the real inventory. See
    :func:`translate_to_bipolar_supports` for the ``cause`` contract (#1608).
    The gate ``_STRUCTURED_ARG_INPUT_KEYS['weighted_argumentation']`` accepts
    ``weighted_attacks``; the gate itself is never modified.
    """
    arg_by_id, _ = _build_inventory(arguments)
    if not arg_by_id:
        return TranslationResult(relations=[], cause=CAUSE_NO_GENUINE_RELATIONS)
    try:
        data = await _llm_extract_relations(input_text, arguments, "weighted_attacks")
    except TranslatorUnconfigured:
        return TranslationResult(relations=[], cause=CAUSE_TRANSLATOR_UNCONFIGURED)
    except Exception as e:  # network / parse / budget — never fatal to the run
        logger.warning(
            "Weighted attacks translator failed (%s) — staying absent.",
            type(e).__name__,
        )
        return TranslationResult(
            relations=[], cause=CAUSE_TRANSLATOR_FAILED, error=type(e).__name__
        )
    attacks = _validate_weighted_attacks(data, arg_by_id)
    _log_translation_yield("Weighted", data, ("attacks",), len(attacks))
    if attacks:
        logger.info(
            "Weighted translator: derived %d genuine weighted attack(s) from text.",
            len(attacks),
        )
        return TranslationResult(relations=attacks, cause=CAUSE_EVALUATED)
    return TranslationResult(relations=[], cause=CAUSE_NO_GENUINE_RELATIONS)


async def translate_to_dung_attacks(
    input_text: str, arguments: List[str]
) -> TranslationResult:
    """Derive genuine pairwise attacks from the text + arguments (#1698).

    The sixth sibling of this family, and the one that feeds the **central**
    Dung frame — the one whose extensions back every "this argument does not
    survive" statement in a conclusion.

    Returns a ``TranslationResult`` whose ``relations`` is a list of
    ``[source, target]`` pairs of canonical argument texts, validated against
    the real inventory. See :func:`translate_to_bipolar_supports` for the
    ``cause`` contract (#1608).

    Unlike its five siblings this axis has **no** honest-absent gate entry —
    ``_STRUCTURED_ARG_INPUT_KEYS`` covers the five structured formalisms only,
    and #1698 does not touch it. The cause is still propagated into the
    pipeline context by the caller, so an empty attack graph carries *why* it
    is empty instead of being indistinguishable from "no attacks in the text".
    """
    arg_by_id, _ = _build_inventory(arguments)
    if not arg_by_id:
        return TranslationResult(relations=[], cause=CAUSE_NO_GENUINE_RELATIONS)
    try:
        data = await _llm_extract_relations(input_text, arguments, "dung_attacks")
    except TranslatorUnconfigured:
        return TranslationResult(relations=[], cause=CAUSE_TRANSLATOR_UNCONFIGURED)
    except Exception as e:  # network / parse / budget — never fatal to the run
        logger.warning(
            "Dung attacks translator failed (%s) — staying absent.",
            type(e).__name__,
        )
        return TranslationResult(
            relations=[], cause=CAUSE_TRANSLATOR_FAILED, error=type(e).__name__
        )
    attacks = _validate_dung_attacks(data, arg_by_id)
    _log_translation_yield("Dung", data, ("attacks",), len(attacks))
    if attacks:
        logger.info(
            "Dung translator: derived %d genuine attack(s) from text — both "
            "endpoints are inventory members by construction (#1698).",
            len(attacks),
        )
        return TranslationResult(relations=attacks, cause=CAUSE_EVALUATED)
    return TranslationResult(relations=[], cause=CAUSE_NO_GENUINE_RELATIONS)


# --- #3546: the DeLP program producer (asks 2-6) ---

#: A DeLP literal over opaque snake_case predicates and constants:
#: ``~?predicate(term, ...)`` where a term is an Uppercase variable or a
#: lowercase constant. Atoms are opaque identifiers — no source text rides
#: in an atom (privacy: the program is a surface #1702 scrubs).
_DELP_LITERAL_RE = re.compile(
    r"^(~?)([a-z][a-z0-9_]*)\(\s*([A-Za-z0-9_]+(?:\s*,\s*[A-Za-z0-9_]+)*)\s*\)$"
)
_DELP_TERM_SPLIT_RE = re.compile(r"\s*,\s*")


def _delp_literal_is_valid(literal: Any) -> bool:
    """One DeLP literal, syntactically whole — never prose (#1215)."""
    if not isinstance(literal, str) or not literal.strip():
        return False
    m = _DELP_LITERAL_RE.match(literal.strip())
    if m is None:
        return False
    terms = _DELP_TERM_SPLIT_RE.split(m.group(3))
    return all(t and (t[0].isupper() or t[0].islower()) for t in terms)


def _delp_fact_line(entry: Any) -> Optional[str]:
    """``{"predicate", "args"}`` → ``predicate(a, b).`` — None if malformed."""
    if not isinstance(entry, dict):
        return None
    predicate = entry.get("predicate")
    args = entry.get("args")
    if not isinstance(predicate, str) or not isinstance(args, list) or not args:
        return None
    literal = f"{predicate}({', '.join(str(a) for a in args)})"
    return f"{literal}." if _delp_literal_is_valid(literal) else None


def _delp_rule_line(entry: Any, arrow: str) -> Optional[str]:
    """``{"head", "body"}`` → ``head arrow body1, body2.`` — None if malformed."""
    if not isinstance(entry, dict):
        return None
    head = entry.get("head")
    body = entry.get("body")
    if not isinstance(head, str) or not isinstance(body, list) or not body:
        return None
    if not _delp_literal_is_valid(head):
        return None
    body_lits = [b for b in body if isinstance(b, str)]
    if len(body_lits) != len(body) or not all(
        _delp_literal_is_valid(b) for b in body_lits
    ):
        return None
    return f"{head.strip()} {arrow} {', '.join(b.strip() for b in body_lits)}."


def _delp_sources_valid(entry: Any, arg_by_id: Dict[str, str]) -> bool:
    """Every cited source id must be a real inventory member."""
    if not isinstance(entry, dict):
        return False
    source = entry.get("source", [])
    if not isinstance(source, list):
        return False
    return all(isinstance(s, str) and s in arg_by_id for s in source)


def _delp_entry_sources(entry: Any) -> List[str]:
    """The inventory ids an entry cites — the join a reader cannot rebuild.

    The reply already carries them (the validator checks them against the
    inventory); until #3545 they were consumed and dropped, so the join
    between a program line and the unit it came from existed nowhere (#3545
    item 94: the pair→unit count was not readable on the recorded states).
    The ids are positional (``arg1..argN`` over the extract phase's
    arguments) — no source text rides them.
    """
    source = entry.get("source", []) if isinstance(entry, dict) else []
    if not isinstance(source, list):
        return []
    return [s for s in source if isinstance(s, str)]


def _validate_delp_program(data: Any, arg_by_id: Dict[str, str]) -> Dict[str, Any]:
    """Filter the LLM's reply down to a whole, syntactically valid program.

    Returns ``{"program_text": str, "queries": [str], "sources": [[str]]}`` —
    empty dict when nothing valid remains. Every line of ``program_text`` is
    a DeLP fact or rule (``fact.`` / ``head <- body.`` / ``head -< body.``);
    every query is a whole literal. An entry with a dangling source id is
    dropped, not repaired (#1215: prose is never parsed as DeLP — and a
    fabricated citation is not a program the run's units support).

    ``sources`` carries, for each line of ``program_text`` and in the order
    of the lines, the inventory ids that line was derived from (#3545): the
    join from a program line to the unit it cites is otherwise lost, and
    with it the count of pairs a state actually supports.
    """
    if not isinstance(data, dict):
        return {}
    facts, strict, defeasible = [], [], []
    fact_sources, strict_sources, defeasible_sources = [], [], []
    for entry in data.get("facts", []) or []:
        if not _delp_sources_valid(entry, arg_by_id):
            continue
        line = _delp_fact_line(entry)
        if line:
            facts.append(line)
            fact_sources.append(_delp_entry_sources(entry))
    for entry in data.get("strict_rules", []) or []:
        if not _delp_sources_valid(entry, arg_by_id):
            continue
        line = _delp_rule_line(entry, "<-")
        if line:
            strict.append(line)
            strict_sources.append(_delp_entry_sources(entry))
    for entry in data.get("defeasible_rules", []) or []:
        if not _delp_sources_valid(entry, arg_by_id):
            continue
        line = _delp_rule_line(entry, "-<")
        if line:
            defeasible.append(line)
            defeasible_sources.append(_delp_entry_sources(entry))
    queries = [
        q.strip()
        for q in data.get("queries", []) or []
        if isinstance(q, str) and _delp_literal_is_valid(q)
    ]
    return {
        "program_text": "\n".join(facts + strict + defeasible),
        "queries": queries,
        "defeasible_count": len(defeasible),
        # One list per program line, in the order of the lines.
        "sources": fact_sources + strict_sources + defeasible_sources,
    }


async def translate_to_delp_program(
    input_text: str, arguments: List[str]
) -> TranslationResult:
    """Derive a DeLP program (facts, strict rules, defeasible rules) + the
    contested queries from the text + arguments (#3546, asks 2-6).

    Returns a ``TranslationResult`` whose ``relations`` is
    ``{"program_text": str, "queries": [str], "sources": [[str]]}`` — the
    whole program, every line syntactically valid DeLP, atoms opaque (no
    source text in an atom, #1702), and per line the inventory ids it was
    derived from (#3545). A program with no defeasible rule or no query
    cannot produce a verdict, so it is not a program:
    ``CAUSE_NO_GENUINE_RELATIONS``.

    #1215 stands: the DOCUMENT's prose is never handed to the DeLP parser —
    only this validated, atom-opaque program is.
    """
    arg_by_id, _ = _build_inventory(arguments)
    if not arg_by_id:
        return TranslationResult(relations={}, cause=CAUSE_NO_GENUINE_RELATIONS)
    try:
        data = await _llm_extract_relations(input_text, arguments, "delp_program")
    except TranslatorUnconfigured:
        return TranslationResult(relations={}, cause=CAUSE_TRANSLATOR_UNCONFIGURED)
    except Exception as e:  # network / parse / budget — never fatal to the run
        logger.warning(
            "DeLP program translator failed (%s) — staying absent.",
            type(e).__name__,
        )
        return TranslationResult(
            relations={}, cause=CAUSE_TRANSLATOR_FAILED, error=type(e).__name__
        )
    program = _validate_delp_program(data, arg_by_id)
    _log_translation_yield(
        "DeLP",
        data,
        ("facts", "strict_rules", "defeasible_rules"),
        program.get("defeasible_count", 0),
    )
    if program.get("defeasible_count") and program.get("queries"):
        logger.info(
            "DeLP translator: derived a %d-line program with %d contested "
            "query(ies) from text.",
            len(program["program_text"].splitlines()),
            len(program["queries"]),
        )
        return TranslationResult(relations=program, cause=CAUSE_EVALUATED)
    return TranslationResult(relations={}, cause=CAUSE_NO_GENUINE_RELATIONS)


__all__ = [
    "translate_to_bipolar_supports",
    "translate_to_aba_contraries",
    "translate_to_aspic_rules",
    "translate_to_setaf_attacks",
    "translate_to_weighted_attacks",
    "translate_to_dung_attacks",
    "translate_to_delp_program",
    "TranslationResult",
    "TranslatorUnconfigured",
    "CAUSE_EVALUATED",
    "CAUSE_TRANSLATOR_FAILED",
    "CAUSE_NO_GENUINE_RELATIONS",
    "CAUSE_TRANSLATOR_UNCONFIGURED",
    "_build_inventory",
    "_validate_supports",
    "_validate_contraries",
    "_validate_aspic_rules",
    "_validate_aspic_contradictions",
    "_validate_aspic_undercuts",
    "_sanitize_rule_name",
    "_unique_rule_name",
    "_validate_setaf_attacks",
    "_validate_weighted_attacks",
    "_validate_dung_attacks",
    "_validate_delp_program",
]
