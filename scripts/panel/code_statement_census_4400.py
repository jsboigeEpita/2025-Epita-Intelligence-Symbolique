#!/usr/bin/env python3
"""Partial #4400 census of code-composed statements.

Replay producers to enumerate emitted findings, then independently check selected
components against recorded specialist, convergence and structured-argument data.
A matching component does not validate the full statement or underlying analysis;
remaining templates and interpretations are explicitly counted as unverified.
An applied penalty contradicts the reader-visible independence contract (#3394);
its absence is not proof of independence.

Standard output contains aggregate counts, not document identifiers or statements.
Imported production modules may write environment diagnostics to standard error;
those diagnostics must not be copied to public surfaces.
"""

from __future__ import annotations

import argparse
import html
import json
import math
import re
import sys
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Mapping, Sequence

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from argumentation_analysis.agents.core.synthesis.deep_synthesis_agent import (  # noqa: E402
    DeepSynthesisAgent,
)
from argumentation_analysis.core.document_voices import say_who_speaks  # noqa: E402
from argumentation_analysis.core.passage_groups import passage_groups  # noqa: E402
from argumentation_analysis.orchestration.selection import (  # noqa: E402
    anchored_units_for_named_moves,
    merged_population_units,
)
from argumentation_analysis.reporting.restitution.act2_narrative_plugin import (  # noqa: E402
    _UNATTACHED_MAX_FINDINGS,
    _assemble_act2_prompt,
    build_act2_evidence,
    build_act2_prompt,
)
from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (  # noqa: E402
    _COUNTER_LIST_CAP,
    _assemble_act3_prompt,
    _collect_structured_arg_findings,
    build_act3_evidence,
    build_act3_prompt,
    discourse_virtue_reader_sentence,
)
from argumentation_analysis.reporting.restitution.appendix import (
    render_appendix,
)  # noqa: E402
from argumentation_analysis.reporting.restitution.state_adapter import (  # noqa: E402
    state_to_appendix_mapping,
)
from argumentation_analysis.reporting.restitution.lens_convergence import (  # noqa: E402
    LENS_ASPIC,
    LENS_BIPOLAR,
    LENS_DUNG,
    LENS_FALLACY,
    ROLE_PORTEUR,
    _sentence_and_anchor,
    apply_convergence_sentences,
    unit_passages,
)
from argumentation_analysis.reporting.restitution.global_projection import (  # noqa: E402
    project_global_findings,
)
from argumentation_analysis.reporting.restitution.native_dung import (  # noqa: E402
    arbitration_note,
)
from argumentation_analysis.reporting.restitution.reading_record import (  # noqa: E402
    format_coverage_ledger,
)
from argumentation_analysis.reporting.restitution.specialist_roles import (  # noqa: E402
    ROLE_CORROBORANT,
    classify_specialist_roles,
)
from argumentation_analysis.reporting.restitution.unit_labels import (  # noqa: E402
    RAW_UNIT_ID_RE,
    unit_letters,
)
from argumentation_analysis.reporting.restitution.writer_record import (  # noqa: E402
    act2_document_record,
    act3_document_record,
)

COVERAGE_PHASES = (
    "nl_to_logic",
    "fallacy_per_argument",
    "quality",
    "af_family_frame",
    "propositional_logic",
    "fol_reasoning",
    "atms",
    "counter",
    "stakes",
    "jtms",
    "debate",
    "governance",
    "governance_vote",
    "synthesis_args",
    "synthesis_fallacies",
)

# Falsification criteria for each reading, not just a stored component.
# Identifiers are fixed and safe to print; source records never enter the output.
DIRECT_READING_FALSIFIERS = {
    "bipolar_support": "no_other_argument_supported_by_passage",
    "bipolar_cycle": "no_support_cycle_through_passage",
    "jtms": "no_belief_for_passage_was_withdrawn",
    "aspic": "no_objection_attacks_inference_from_passage",
    "delp_warranted": "no_rule_or_recorded_objection_overturns_conclusion",
    "delp_defeated": "no_rule_or_recorded_objections_do_not_overturn_conclusion",
    "delp_undecided": "no_rule_or_recorded_objections_do_not_leave_conclusion_undecided",
    "delp_mixed": "no_rules_in_both_camps_or_no_opposite_outcomes",
    "delp_contested": "no_supporting_rules_or_conclusions_neither_defeated_nor_undecided",
    "fallacy": "no_speaker_fallacy_on_passage_or_printed_kind_incorrect",
    "other": "not_classified_no_falsifier_established",
}

STRUCTURED_CAPABILITIES = (
    "aspic_plus_reasoning",
    "bipolar_argumentation",
    "belief_revision",
    "aba_reasoning",
    "setaf_reasoning",
    "weighted_argumentation",
    "delp_reasoning",
    "delp_fol_coverage",
    "eaf_reasoning",
    "adf_reasoning",
    "fol_reasoning",
)


def aspic_template(statement: str) -> str:
    if statement.startswith("le cadre ASPIC+ qualifie des attaques"):
        return "attack_scopes"
    if statement.startswith("des enchaînements de raisonnement s'excluent"):
        return "contested_sets"
    return "other"


def aspic_scope_verdict(state: Mapping[str, Any], statement: str) -> str:
    """Check the printed attack scope counts against raw records, not interpretation."""
    printed = re.findall(r"(\d+) « (undercut|rebut|undermine|unresolved) »", statement)
    if not printed or len({scope for _, scope in printed}) != len(printed):
        return "unknown"
    entries = state.get("aspic_results")
    if not isinstance(entries, list) or not entries:
        return "unknown"
    counts: Counter[str] = Counter()
    for entry in entries:
        if not isinstance(entry, dict) or not isinstance(entry.get("attacks"), list):
            return "unknown"
        for attack in entry["attacks"]:
            if not isinstance(attack, dict):
                return "unknown"
            premises = attack.get("attacker_premises")
            if (
                isinstance(premises, (list, tuple))
                and premises
                and all(isinstance(p, str) and p.startswith("wk_ca_") for p in premises)
            ):
                continue
            scope = str(attack.get("scope", "unresolved"))
            counts[
                (
                    scope
                    if scope in ("undercut", "rebut", "undermine", "unresolved")
                    else "unresolved"
                )
            ] += 1
    return (
        "true"
        if dict(counts) == {scope: int(number) for number, scope in printed}
        else "false"
    )


def delp_rule_lines_verdict(state: Mapping[str, Any], statement: str) -> str:
    """Check cited line numbers and rule arrows, not the coverage join."""
    claims = re.findall(r"ligne (\d+) \(règle (stricte|défaisable)\)", statement)
    if not claims or len(claims) != len(re.findall(r"ligne \d+", statement)):
        return "unknown"
    reports = state.get("formal_synthesis_reports")
    first = reports[0] if isinstance(reports, list) and reports else None
    phases = first.get("phase_results") if isinstance(first, dict) else None
    delp = phases.get("delp_reasoning") if isinstance(phases, dict) else None
    program = delp.get("program") if isinstance(delp, dict) else None
    if not isinstance(program, str) or not program:
        return "unknown"
    lines = program.splitlines()
    for number, kind in claims:
        index = int(number) - 1
        if index < 0 or index >= len(lines):
            return "false"
        arrow = "<-" if kind == "stricte" else "-<"
        if not re.match(r"^\s*\S.*\s" + re.escape(arrow) + r"\s.+\.\s*$", lines[index]):
            return "false"
    return "true"


def delp_sources_verdict(state: Mapping[str, Any], statement: str) -> str:
    """Check whether each line has recorded sources, not whether they join."""
    claims = re.findall(
        r"ligne (\d+) \(règle (?:stricte|défaisable)\) — « (all|some|none|unjoined|unsourced) »",
        statement,
    )
    if not claims or len(claims) != len(re.findall(r"ligne \d+", statement)):
        return "unknown"
    reports = state.get("formal_synthesis_reports")
    first = reports[0] if isinstance(reports, list) and reports else None
    phases = first.get("phase_results") if isinstance(first, dict) else None
    delp = phases.get("delp_reasoning") if isinstance(phases, dict) else None
    sources = delp.get("program_sources") if isinstance(delp, dict) else None
    if not isinstance(sources, list):
        return "unknown"
    for number, coverage in claims:
        index = int(number) - 1
        if index < 0 or index >= len(sources) or not isinstance(sources[index], list):
            return "unknown"
        has_source = any(isinstance(source, str) for source in sources[index])
        if has_source == (coverage == "unsourced"):
            return "false"
    return "true"


def delp_coverage_verdict(
    state: Mapping[str, Any], statement: str, *, strict: bool = False
) -> str:
    """Recompute the text join or strict provenance join against recorded FOL units."""
    claims = re.findall(
        r"ligne (\d+) \(règle (?:stricte|défaisable)\) — « (all|some|none|unjoined|unsourced) »[^;]*?(?: : (\d+)/(\d+))?(?= ;| \(sur |$)",
        statement,
    )
    if not claims or len(claims) != len(re.findall(r"ligne \d+", statement)):
        return "unknown"
    reports = state.get("formal_synthesis_reports")
    first = reports[0] if isinstance(reports, list) and reports else None
    phases = first.get("phase_results") if isinstance(first, dict) else None
    delp = phases.get("delp_reasoning") if isinstance(phases, dict) else None
    extract = phases.get("extract") if isinstance(phases, dict) else None
    sources = delp.get("program_sources") if isinstance(delp, dict) else None
    arguments = extract.get("arguments") if isinstance(extract, dict) else None
    identified = state.get("identified_arguments")
    fol = state.get("fol_analysis_results")
    if not all(
        (
            isinstance(sources, list),
            isinstance(arguments, list),
            isinstance(identified, dict),
            isinstance(fol, list),
        )
    ):
        return "unknown"
    assert isinstance(sources, list) and isinstance(arguments, list)
    assert isinstance(identified, dict) and isinstance(fol, list)

    def normalized(value: Any) -> str:
        return " ".join(str(value or "").lower().split())

    inventory = []
    for arg in arguments:
        text = arg.get("text", "") if isinstance(arg, dict) else arg
        if isinstance(text, str) and text.strip():
            inventory.append(arg)
            if len(inventory) == 40:
                break
    covered: set[str] = set()
    for record in fol:
        if not isinstance(record, dict):
            continue
        formulas, formula_sources = record.get("formulas"), record.get(
            "formula_sources"
        )
        if not isinstance(formulas, list) or not isinstance(formula_sources, list):
            continue
        for formula, cited in zip(formulas, formula_sources):
            if not isinstance(formula, str) or not formula.strip():
                continue
            for unit in cited if isinstance(cited, list) else [cited]:
                if isinstance(unit, str) and unit:
                    covered.add(unit)
    provenance = state.get("argument_provenance")
    provenance = provenance if isinstance(provenance, dict) else {}
    segments = re.split(r"(?=ligne \d+ \(règle )", statement)[1:]
    if len(segments) != len(claims):
        return "unknown"
    for (number, coverage, numerator, denominator), segment in zip(claims, segments):
        index = int(number) - 1
        if index < 0 or index >= len(sources) or not isinstance(sources[index], list):
            return "unknown"
        source_ids = [s for s in sources[index] if isinstance(s, str)]
        joined: set[str] = set()
        exact_joined: set[str] = set()
        exact_unique = True
        for source in source_ids:
            match = re.fullmatch(r"arg([1-9]\d*)", source)
            if not match or int(match.group(1)) > len(inventory):
                exact_unique = False
                continue
            arg = inventory[int(match.group(1)) - 1]
            quote = normalized(arg.get("source_quote")) if isinstance(arg, dict) else ""
            exact = set()
            if quote:
                joined.update(
                    str(key)
                    for key, text in identified.items()
                    if quote in normalized(text)
                )
                for key in identified:
                    prov = provenance.get(key)
                    unit_quote = (
                        prov.get("source_quote", "") if isinstance(prov, dict) else ""
                    )
                    if normalized(unit_quote) == quote:
                        exact.add(str(key))
            exact_unique = exact_unique and len(exact) == 1
            exact_joined.update(exact)
        found = len(joined & covered)
        actual = (
            "unsourced"
            if not source_ids
            else (
                "unjoined"
                if not joined
                else "all" if found == len(joined) else "some" if found else "none"
            )
        )
        if strict:
            exact_found = len(exact_joined & covered)
            exact_coverage = (
                "unsourced"
                if not source_ids
                else (
                    "partial_join"
                    if not exact_unique
                    else (
                        "unjoined"
                        if not exact_joined
                        else (
                            "all"
                            if exact_found == len(exact_joined)
                            else "some" if exact_found else "none"
                        )
                    )
                )
            )
            strict_mentions = re.findall(r"jointure stricte « (\w+) »", segment)
            if len(strict_mentions) > 1:
                return "unknown"
            stated = strict_mentions[0] if strict_mentions else coverage
            if stated != exact_coverage or (strict_mentions and stated == coverage):
                return "false"
            continue
        if actual != coverage:
            return "false"
        if actual in ("all", "some", "none") and (
            not numerator
            or not denominator
            or (int(numerator), int(denominator)) != (found, len(joined))
        ):
            return "false"
    return "true"


def delp_strict_exclusion_verdict(state: Mapping[str, Any], statement: str) -> str:
    """Check named answers against strict heads, using an independent parser.

    Unsupported program syntax, truncated queries and missing programs are unknown.
    This checks the exclusion contract, not the underlying dialectic.
    """
    sections = re.findall(
        r"requêtes? (?:ressort garantie|ressortent garanties|est renversée|sont renversées) \((« .*? »(?:, « .*? »)*)\)",
        statement,
        flags=re.DOTALL,
    )
    markers = re.findall(
        r"requêtes? (?:ressort garantie|ressortent garanties|est renversée|sont renversées)",
        statement,
    )
    if not sections or len(sections) != len(markers):
        return "unknown"
    queries = [q for section in sections for q in re.findall(r"« (.*?) »", section)]
    reports = state.get("formal_synthesis_reports")
    first = reports[0] if isinstance(reports, list) and reports else None
    phases = first.get("phase_results") if isinstance(first, dict) else None
    delp = phases.get("delp_reasoning") if isinstance(phases, dict) else None
    program = delp.get("program") if isinstance(delp, dict) else None
    if not isinstance(program, str) or not program.strip() or not queries:
        return "unknown"

    def literal(text: str) -> tuple[str, tuple[str, ...]] | None:
        match = re.fullmatch(
            r"\s*~?\s*([a-z_][A-Za-z0-9_]*)\s*(?:\(([^()]*)\))?\s*", text
        )
        if not match:
            return None
        raw_args = match.group(2)
        args = tuple(part.strip() for part in raw_args.split(",")) if raw_args else ()
        if any(not re.fullmatch(r"[A-Za-z0-9_]+", part) for part in args):
            return None
        return match.group(1), args

    parsed_queries = [literal(query) for query in queries]
    if any(query is None for query in parsed_queries):
        return "unknown"
    heads = []
    incomplete = False
    for line in program.splitlines():
        line = line.strip()
        if not line or line.startswith(("%", "#")) or "-<" in line:
            continue
        head_text = line.split("<-", 1)[0].strip().removesuffix(".").strip()
        parsed = literal(head_text)
        if parsed is None:
            incomplete = True
        else:
            heads.append(parsed)
    for query in parsed_queries:
        assert query is not None
        for head in heads:
            if (
                head[0] == query[0]
                and len(head[1]) == len(query[1])
                and all(
                    left == right or left[:1].isupper() or right[:1].isupper()
                    for left, right in zip(head[1], query[1])
                )
            ):
                return "false"
    return "unknown" if incomplete else "true"


def reader_passages_verdict(
    state: Mapping[str, Any], statement: str, *, allow_cut_prefix: bool = False
) -> str:
    """Check quoted text (or marked prefixes), not their interpretation."""
    document = state.get("raw_text")
    quotes = re.findall(r"«\s*(.*?)\s*»", statement, flags=re.DOTALL)
    if not isinstance(document, str) or not document.strip() or len(quotes) < 2:
        return "unknown"
    normalized = " ".join(document.split())
    verdicts = []
    for quote in quotes:
        words = " ".join(quote.split())
        if allow_cut_prefix and words.endswith(" […]"):
            words = words.removesuffix(" […]").rstrip()
        if not words or "[…]" in words or "..." in words or "…" in words:
            verdicts.append("unknown")
        else:
            verdicts.append("true" if words in normalized else "false")
    return (
        "false"
        if "false" in verdicts
        else "unknown" if "unknown" in verdicts else "true"
    )


def delp_recorded_answers_verdict(state: Mapping[str, Any], statement: str) -> str:
    """Check named YES/NO answers only, not strict exclusion or dialectic."""
    markers = re.findall(
        r"requêtes? (?:ressort garantie|ressortent garanties|est renversée|sont renversées)",
        statement,
    )
    sections = re.findall(
        r"requêtes? (ressort garantie|ressortent garanties|est renversée|sont renversées) \((« .*? »(?:, « .*? »)*)\)",
        statement,
        flags=re.DOTALL,
    )
    if not markers or len(markers) != len(sections):
        return "unknown"
    frameworks = state.get("dung_frameworks")
    if not isinstance(frameworks, dict):
        return "unknown"
    recorded: dict[str, set[str]] = {}
    for frame in frameworks.values():
        extensions = frame.get("extensions") if isinstance(frame, dict) else None
        answers = (
            extensions.get("delp_query_results")
            if isinstance(extensions, dict)
            else None
        )
        if not isinstance(answers, list):
            continue
        for item in answers:
            if not isinstance(item, dict):
                continue
            query = str(item.get("query", "")).strip()
            label = query if len(query) <= 120 else query[:120].rstrip() + " […]"
            if label:
                recorded.setdefault(label, set()).add(
                    str(item.get("answer", "")).strip().upper()
                )
    verdicts = []
    for phrase, listed in sections:
        names = re.findall(r"« (.*?) »", listed, flags=re.DOTALL)
        if not names or ", ".join(f"« {name} »" for name in names) != listed:
            return "unknown"
        expected = "YES" if phrase.startswith("ressort") else "NO"
        for name in names:
            answers = recorded.get(name, set())
            verdicts.append(
                "unknown"
                if len(answers) != 1
                else "true" if expected in answers else "false"
            )
    return (
        "false"
        if "false" in verdicts
        else "unknown" if "unknown" in verdicts else "true"
    )


def bipolar_template(statement: str) -> str:
    """Classify the emitted template without deciding whether it is true."""
    if any(
        marker in statement
        for marker in (
            "se soutient lui-même",
            "se soutiennent mutuellement",
            "forment un cycle de soutien",
        )
    ):
        return "cycle"
    if (
        "s'appuient sur ce passage" in statement
        or "s'appuie sur ce passage" in statement
    ):
        return "multi_dependent"
    if "» appuie «" in statement:
        return "pairs"
    return "other"


def bipolar_pairs_verdict(state: Mapping[str, Any], statement: str) -> str:
    """Check only whether each printed support pair exists in recorded edges."""
    claims = re.findall(r"« (.*?) » appuie « (.*?) »", statement, flags=re.DOTALL)
    if not claims or len(claims) != statement.count("» appuie «"):
        return "unknown"
    entries = state.get("bipolar_results")
    if not isinstance(entries, list):
        return "unknown"
    rendered_edges = set()
    readable = False
    incomplete = False
    for entry in entries:
        if not isinstance(entry, dict) or not isinstance(entry.get("supports"), list):
            incomplete = True
            continue
        readable = True
        labels = entry.get("argument_labels")
        if not isinstance(labels, dict):
            labels = {}

        def display(raw: Any) -> str:
            key = str(raw).strip()
            if key in labels:
                value = str(labels[key]).strip()
            elif key.startswith("¬") and key[1:] in labels:
                value = "¬" + str(labels[key[1:]]).strip()
            else:
                value = key
            return value

        for pair in entry["supports"]:
            if isinstance(pair, (list, tuple)) and len(pair) == 2:
                rendered_edges.add((display(pair[0]), display(pair[1])))
            else:
                incomplete = True
    if not readable:
        return "unknown"

    def matches(shown: str, original: str) -> bool:
        if shown.endswith(" […]"):
            prefix = shown.removesuffix(" […]")
            return (
                bool(prefix)
                and original.startswith(prefix)
                and len(original) > len(prefix)
            )
        return shown == original

    return (
        "true"
        if all(
            any(
                matches(source, raw_source) and matches(target, raw_target)
                for raw_source, raw_target in rendered_edges
            )
            for source, target in claims
        )
        else "unknown" if incomplete else "false"
    )


def bipolar_multi_verdict(state: Mapping[str, Any], statement: str) -> str:
    """Check whether at least one named dependent has a recorded support edge."""
    clauses = re.findall(
        r"« (.*?) » : au moins un argument parmi (.*?) s'appuie sur ce passage",
        statement,
        flags=re.DOTALL,
    )
    if not clauses or len(clauses) != statement.count(" : au moins un argument parmi "):
        return "unknown"
    verdicts = []
    for node, listed in clauses:
        dependents = re.findall(r"« (.*?) »", listed, flags=re.DOTALL)
        if not dependents or ", ".join(f"« {item} »" for item in dependents) != listed:
            verdicts.append("unknown")
            continue
        matches = [
            bipolar_pairs_verdict(state, f"« {node} » appuie « {dependent} »")
            for dependent in dependents
        ]
        verdicts.append(
            "true"
            if "true" in matches
            else "unknown" if "unknown" in matches else "false"
        )
    if "false" in verdicts:
        return "false"
    return "unknown" if "unknown" in verdicts else "true"


def bipolar_cycle_screen(state: Mapping[str, Any]) -> Counter[str]:
    """Count recorded cycles and incoming support, not emitted statements or anchors."""
    result: Counter[str] = Counter()
    entries = state.get("bipolar_results")
    if not isinstance(entries, list):
        return result
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        groups = entry.get("support_cycles")
        if not isinstance(groups, list):
            continue
        for group in groups:
            if not isinstance(group, list) or not group:
                continue
            result["groups"] += 1
            edges = entry.get("supports")
            if not isinstance(edges, (list, tuple)):
                result["unreadable"] += 1
                continue
            members = {str(node).strip() for node in group}
            if any(
                isinstance(edge, (list, tuple))
                and len(edge) == 2
                and str(edge[0]).strip() not in members
                and str(edge[1]).strip() in members
                for edge in edges
            ):
                result["external_in"] += 1
    return result


def setaf_attacker_screen(state: Mapping[str, Any]) -> Counter[str]:
    """Count raw attacks with repeated non-empty members, not emitted claims."""
    result: Counter[str] = Counter()
    frameworks = state.get("dung_frameworks")
    if not isinstance(frameworks, dict):
        return result
    for frame in frameworks.values():
        if not isinstance(frame, dict):
            continue
        sidecar = frame.get("formalism_specific")
        attacks = sidecar.get("set_attacks") if isinstance(sidecar, dict) else None
        if not isinstance(attacks, list):
            continue
        for attack in attacks:
            if not isinstance(attack, dict) or not isinstance(
                attack.get("attackers"), list
            ):
                continue
            members = [str(x).strip() for x in attack["attackers"] if str(x).strip()]
            result["attacks"] += 1
            if len(members) != len(set(members)):
                result["repeated"] += 1
    return result


def setaf_component_verdict(
    state: Mapping[str, Any], statement: str, component: str
) -> str:
    """Check member counts or smaller attacks in the recorded frame."""
    if component not in ("members", "singletons", "subsets"):
        raise ValueError("unknown SETAF component")
    claims = re.findall(
        r"une coalition de (\d+) arguments \((.*?)\) renverse « (.*?) »", statement
    )
    frames = state.get("dung_frameworks")
    if (
        not claims
        or len(claims) != statement.count("une coalition de ")
        or not isinstance(frames, dict)
    ):
        return "unknown"

    def displayed(value: Any) -> str:
        text = str(value).strip()
        return text if len(text) <= 120 else text[:120].rstrip() + " […]"

    verdicts = []
    for number, listed, target in claims:
        candidates: list[bool | None] = []
        for frame in frames.values():
            sidecar = (
                frame.get("formalism_specific") if isinstance(frame, dict) else None
            )
            attacks = sidecar.get("set_attacks") if isinstance(sidecar, dict) else None
            if not isinstance(attacks, list):
                continue
            for attack in attacks:
                if not isinstance(attack, dict) or not isinstance(
                    attack.get("attackers"), list
                ):
                    continue
                members = [
                    str(x).strip() for x in attack["attackers"] if str(x).strip()
                ]
                rendered = ", ".join(f"« {displayed(x)} »" for x in members)
                if rendered == listed and displayed(attack.get("target")) == target:
                    if component == "members":
                        candidates.append(len(set(members)) == int(number))
                    else:
                        raw_target = str(attack.get("target")).strip()
                        smaller_found = False
                        unreadable = False
                        for other in attacks:
                            if not isinstance(other, dict) or not isinstance(
                                other.get("target"), str
                            ):
                                unreadable = True
                                continue
                            if other["target"].strip() != raw_target:
                                continue
                            raw_members = other.get("attackers")
                            if not isinstance(raw_members, list) or not all(
                                isinstance(x, str) and x.strip() for x in raw_members
                            ):
                                unreadable = True
                                continue
                            subset = {x.strip() for x in raw_members}
                            if subset and (
                                (component == "subsets" and subset < set(members))
                                or (
                                    component == "singletons"
                                    and len(subset) == 1
                                    and subset <= set(members)
                                )
                            ):
                                smaller_found = True
                                break
                        candidates.append(
                            False if smaller_found else None if unreadable else True
                        )
        if not candidates or len(set(candidates)) != 1 or candidates[0] is None:
            verdicts.append("unknown")
        else:
            verdicts.append("true" if candidates[0] else "false")
    if "false" in verdicts:
        return "false"
    return "unknown" if "unknown" in verdicts else "true"


def setaf_member_verdict(state: Mapping[str, Any], statement: str) -> str:
    return setaf_component_verdict(state, statement, "members")


def penalty_verdict(state: Mapping[str, Any], argument: str) -> str:
    """Check the recorded penalty, without using the producer's quality reader.

    False means the stated independence violates #3394's display contract;
    unknown covers every other case, not a finding of independence.
    """
    quality = state.get("argument_quality_scores")
    entry = quality.get(argument) if isinstance(quality, dict) else None
    penalty = entry.get("fallacy_penalty") if isinstance(entry, dict) else None
    if isinstance(penalty, dict) and penalty.get("applied") is True:
        return "false"
    return "unknown"


def global_dung_graph_verdict(state: Mapping[str, Any], argument: str) -> str:
    """Independently derive grounded rejection from raw native attack graphs.

    This checks the graph component only, not independence from other methods.
    """
    frameworks = state.get("dung_frameworks")
    if not isinstance(frameworks, Mapping):
        return "unknown"
    verdicts: list[str] = []
    for frame in frameworks.values():
        if not isinstance(frame, Mapping) or not str(
            frame.get("name") or ""
        ).startswith("verification_"):
            continue
        args, attacks = frame.get("arguments"), frame.get("attacks")
        if (
            not isinstance(args, list)
            or not all(isinstance(a, str) for a in args)
            or not isinstance(attacks, list)
        ):
            verdicts.append("unknown")
            continue
        if not all(
            isinstance(e, (list, tuple))
            and len(e) == 2
            and all(isinstance(x, str) for x in e)
            for e in attacks
        ):
            verdicts.append("unknown")
            continue
        if argument not in args:
            verdicts.append("unknown")
            continue
        edges = {(edge[0], edge[1]) for edge in attacks}
        nodes = set(args) | {node for edge in edges for node in edge}
        accepted: set[str] = set()
        while True:
            attacked = {target for source, target in edges if source in accepted}
            defended = {
                node
                for node in nodes
                if all(source in attacked for source, target in edges if target == node)
            }
            if defended == accepted:
                break
            accepted = defended
        verdicts.append(
            "true"
            if any(
                source in accepted and target == argument for source, target in edges
            )
            else "false"
        )
    return (
        "true"
        if "true" in verdicts
        else "unknown" if not verdicts or "unknown" in verdicts else "false"
    )


def global_fallacy_verdict(state: Mapping[str, Any], argument: str) -> str:
    """Check only whether a recorded fallacy targets the cited argument."""
    fallacies = state.get("identified_fallacies")
    if not isinstance(fallacies, dict):
        return "unknown"
    if any(
        isinstance(record, dict) and record.get("target_argument_id") == argument
        for record in fallacies.values()
    ):
        return "true"
    if any(
        not isinstance(record, dict) or "target_argument_id" not in record
        for record in fallacies.values()
    ):
        return "unknown"
    return "false"


def global_counter_presence_verdict(state: Mapping[str, Any], argument: str) -> str:
    """An absent raw target refutes the counter claim; presence is inconclusive."""
    counters = state.get("counter_arguments")
    if not isinstance(counters, list):
        return "unknown"
    if any(
        not isinstance(c, dict)
        or not isinstance(c.get("target_arg_id"), str)
        or not c["target_arg_id"]
        or c["target_arg_id"] == argument
        for c in counters
    ):
        return "unknown"
    return "false"


def global_counter_sample_verdict(state: Mapping[str, Any], argument: str) -> str:
    """Check recorded printable targets and sample coverage, not independence."""
    counters = state.get("counter_arguments")
    coverage = state.get("analysis_coverage")
    entry = coverage.get("counter") if isinstance(coverage, dict) else None
    sample = entry.get("unit_ids") if isinstance(entry, dict) else None
    if not isinstance(counters, list) or not isinstance(sample, list) or not sample:
        return "unknown"
    if any(not isinstance(unit, str) or not unit for unit in sample) or any(
        not isinstance(counter, dict)
        or not isinstance(counter.get("target_arg_id"), str)
        or not counter["target_arg_id"]
        for counter in counters
    ):
        return "unknown"
    targets = {
        c.get("target_arg_id")
        for c in counters
        if isinstance(c, dict)
        and isinstance(c.get("target_arg_id"), str)
        and c.get("objection_aim") not in ("defence", "reported", "other")
    }
    return (
        "true"
        if argument in targets and any(str(unit) not in targets for unit in sample)
        else "false"
    )


def global_quality_fraction_verdict(state: Mapping[str, Any], argument: str) -> str:
    """Check weak-score threshold and a population above it, not independence."""
    quality = state.get("argument_quality_scores")
    if not isinstance(quality, dict):
        return "unknown"

    def fraction(entry: Any) -> float | None:
        if not isinstance(entry, dict):
            return None
        scores = entry.get("scores")
        if not isinstance(scores, dict) or not scores:
            return None
        score = entry.get("overall")
        penalty = entry.get("fallacy_penalty")
        if isinstance(penalty, dict) and penalty.get("applied"):
            original = penalty.get("original_score")
            if isinstance(original, (int, float)):
                score = original
        return float(score) / len(scores) if isinstance(score, (int, float)) else None

    target = fraction(quality.get(argument))
    if target is None:
        return "unknown"
    population = [
        value for entry in quality.values() if (value := fraction(entry)) is not None
    ]
    return (
        "true"
        if target < 0.5 and any(value >= 0.5 for value in population)
        else "false"
    )


def formal_count_verdict(state: Mapping[str, Any], axis: str, statement: str) -> str:
    """Check only the formal count and recorded boolean verdicts, not interpretation."""
    match = re.search(r"a vérifié (\d+) ", statement)
    if match is None:
        return "unknown"
    field = {
        "PL": "propositional_analysis_results",
        "FOL": "fol_analysis_results",
        "modal": "modal_analysis_results",
    }[axis]
    records = state.get(field)
    if not isinstance(records, list):
        return "unknown"
    verdicts = []
    for record in records:
        if not isinstance(record, dict):
            continue
        if axis == "modal":
            formulas = record.get("formulas")
            if isinstance(formulas, str):
                formulas = [formulas]
            if not isinstance(formulas, (list, tuple)) or not any(
                "[]" in str(formula) or "<>" in str(formula) for formula in formulas
            ):
                continue
            verdict = record.get("valid")
        else:
            verdict = (
                record.get("satisfiable") if axis == "PL" else record.get("consistent")
            )
        if axis == "PL" and verdict is None:
            verdict = record.get("consistent")
        if isinstance(verdict, bool):
            verdicts.append(verdict)
    if not verdicts or False in verdicts or int(match.group(1)) != len(verdicts):
        return "false"
    return "true"


def dung_opposition_verdict(
    state: Mapping[str, Any], target: str, statement: str
) -> str:
    """Check quoted endpoints of a recorded attack, not its grounded labelling."""
    match = re.fullmatch(
        r"Graphe de Dung : l'analyse met ces deux passages en opposition : « (.*?) » et « (.*?) »\.",
        statement,
        flags=re.DOTALL,
    )
    frameworks = state.get("dung_frameworks")
    provenance = state.get("argument_provenance")
    raw = state.get("raw_text")
    if (
        match is None
        or not isinstance(frameworks, dict)
        or not isinstance(provenance, dict)
        or not isinstance(raw, str)
    ):
        return "unknown"

    def matches(printed: str, value: Any) -> bool:
        if not isinstance(value, str) or not value.strip() or value not in raw:
            return False
        quote = value.strip()
        if printed.endswith(" […]"):
            return quote.startswith(printed.removesuffix(" […]")) and len(quote) > 120
        return printed == quote and len(quote) <= 120

    target_entry = provenance.get(target)
    target_quote = (
        target_entry.get("source_quote") if isinstance(target_entry, dict) else None
    )
    if not matches(match.group(1), target_quote):
        return "unknown"
    readable = False
    for frame in frameworks.values():
        if not isinstance(frame, dict) or not str(frame.get("name", "")).startswith(
            "verification_"
        ):
            continue
        attacks = frame.get("attacks")
        if not isinstance(attacks, list):
            continue
        readable = True
        for edge in attacks:
            if (
                not isinstance(edge, (tuple, list))
                or len(edge) != 2
                or edge[1] != target
            ):
                continue
            entry = provenance.get(edge[0])
            quote = entry.get("source_quote") if isinstance(entry, dict) else None
            if matches(match.group(2), quote):
                return "true"
    return "false" if readable else "unknown"


def dung_extension_verdict(state: Mapping[str, Any], cited: str) -> str:
    """Check the extension's shape independently, not the graph's shape."""
    frameworks = state.get("dung_frameworks")
    if not isinstance(frameworks, dict) or not cited.startswith("Dung "):
        return "unknown"
    label = cited.removeprefix("Dung ")
    matches = []
    for frame in frameworks.values():
        if not isinstance(frame, dict):
            continue
        name = str(frame.get("name") or "")
        if not name.startswith("verification_"):
            continue
        if (
            str(frame.get("semantics") or name[len("verification_") :] or "grounded")
            == label
        ):
            matches.append(frame)
    if len(matches) != 1:
        return "unknown"
    ext = matches[0].get("extensions")

    def list_shape(value: Any) -> bool:
        return isinstance(value, list) and all(
            isinstance(item, str)
            or (isinstance(item, list) and all(isinstance(part, str) for part in item))
            for item in value
        )

    if isinstance(ext, dict):
        if "all_members" in ext:
            members = ext["all_members"]
            decodable = isinstance(members, list) and all(
                isinstance(item, str) for item in members
            )
        else:
            decodable = bool(ext) and all(list_shape(value) for value in ext.values())
    else:
        decodable = list_shape(ext)
    return "false" if decodable else "true"


def quality_population_verdict(state: Mapping[str, Any], statement: str) -> str:
    """Check the population figures; the inference remains a separate claim."""
    match = re.search(r"(\d+)/(\d+) notes mesurées", statement)
    quality = state.get("argument_quality_scores")
    if match is None or not isinstance(quality, dict):
        return "unknown"
    fractions = []
    for entry in quality.values():
        if not isinstance(entry, dict):
            continue
        scores = entry.get("scores")
        if not isinstance(scores, dict) or not scores:
            continue
        score = entry.get("overall")
        penalty = entry.get("fallacy_penalty")
        if isinstance(penalty, dict) and penalty.get("applied"):
            original = penalty.get("original_score")
            if isinstance(original, (int, float)):
                score = original
        if isinstance(score, (int, float)):
            fractions.append(score / len(scores))
    if not fractions:
        return "false"
    actual = len(fractions)
    displayed = (int(match.group(1)), int(match.group(2)))
    return (
        "true"
        if displayed == (actual, actual) and all(f < 0.5 for f in fractions)
        else "false"
    )


def quality_percentage_verdict(
    state: Mapping[str, Any], argument: str, statement: str
) -> str:
    """Check the displayed quality percentage, not the claimed disagreement."""
    match = re.search(r"\((\d+)% du maximum applicable\)", statement)
    quality = state.get("argument_quality_scores")
    entry = quality.get(argument) if isinstance(quality, dict) else None
    if match is None or not isinstance(entry, dict):
        return "unknown"
    scores = entry.get("scores")
    if not isinstance(scores, dict) or not scores:
        return "unknown"
    score = entry.get("overall")
    penalty = entry.get("fallacy_penalty")
    if isinstance(penalty, dict) and penalty.get("applied"):
        original = penalty.get("original_score")
        if isinstance(original, (int, float)):
            score = original
    if not isinstance(score, (int, float)):
        return "unknown"
    displayed = f"{score / len(scores):.0%}"
    return "true" if displayed == f"{match.group(1)}%" else "false"


def arbitration_target_screen(state: Mapping[str, Any]) -> Counter[str]:
    """Check raw attack endpoints' target IDs, not the arbitration narrative."""
    result: Counter[str] = Counter()
    frameworks = state.get("dung_frameworks")
    if not isinstance(frameworks, dict):
        return result
    frame = next(
        (
            v
            for v in frameworks.values()
            if isinstance(v, dict) and v.get("name") == "dung_arbitration"
        ),
        None,
    )
    if frame is None:
        return result
    ext = frame.get("extensions")
    if not isinstance(ext, dict) or not ext.get("enabled"):
        return result
    provenance = ext.get("candidates_provenance")
    candidates: dict[str, list[dict[str, Any]]] = {}
    if isinstance(provenance, list):
        for item in provenance:
            if isinstance(item, dict) and item.get("id"):
                candidates.setdefault(str(item["id"]), []).append(item)
    attacks = frame.get("attacks")
    if not isinstance(attacks, list):
        return result
    pairs = {
        frozenset((str(pair[0]), str(pair[1])))
        for pair in attacks
        if isinstance(pair, (list, tuple))
        and len(pair) >= 2
        and str(pair[0]) != str(pair[1])
    }
    for pair in pairs:
        targets = [
            (
                str(candidates[cid][0].get("target_argument") or "").strip()
                if len(candidates.get(cid, [])) == 1
                else ""
            )
            for cid in pair
        ]
        verdict = (
            "unknown"
            if not all(targets)
            else "same" if targets[0] == targets[1] else "different"
        )
        result["pairs"] += 1
        result[verdict] += 1
        families = [
            (
                str(candidates[cid][0].get("family") or "").strip().casefold()
                if len(candidates.get(cid, [])) == 1
                else ""
            )
            for cid in pair
        ]
        family_verdict = (
            "unknown"
            if not all(families)
            else "same" if families[0] == families[1] else "different"
        )
        result[f"families_{family_verdict}"] += 1
    return result


def arbitration_partition_screen(state: Mapping[str, Any]) -> Counter[str]:
    """Check whether recorded candidate outcomes form a complete partition.

    This checks the recorded bookkeeping, not the soundness of the arbitration.
    """
    result: Counter[str] = Counter()
    frameworks = state.get("dung_frameworks")
    if not isinstance(frameworks, Mapping):
        return result
    for frame in frameworks.values():
        if not isinstance(frame, Mapping) or frame.get("name") != "dung_arbitration":
            continue
        ext = frame.get("extensions")
        if not isinstance(ext, Mapping) or not ext.get("enabled"):
            continue
        result["frames"] += 1
        provenance = ext.get("candidates_provenance")
        surviving = ext.get("surviving_ids")
        eliminated = ext.get("eliminated_ids")
        if (
            not isinstance(provenance, list)
            or not all(
                isinstance(item, dict)
                and isinstance(item.get("id"), str)
                and bool(item["id"])
                for item in provenance
            )
            or not isinstance(surviving, list)
            or not all(isinstance(item, str) and item for item in surviving)
            or not isinstance(eliminated, dict)
            or not all(isinstance(item, str) and item for item in eliminated)
        ):
            result["unknown"] += 1
            continue
        ids = [item["id"] for item in provenance]
        if len(set(ids)) != len(ids) or len(set(surviving)) != len(surviving):
            result["unknown"] += 1
            continue
        kept, dropped = set(surviving), set(eliminated)
        result[
            (
                "matches"
                if not kept & dropped and kept | dropped == set(ids)
                else "different"
            )
        ] += 1
    return result


def arbitration_grounded_screen(state: Mapping[str, Any]) -> Counter[str]:
    """Compare recorded survivors to the grounded extension of the stored graph."""
    result: Counter[str] = Counter()
    frameworks = state.get("dung_frameworks")
    if not isinstance(frameworks, Mapping):
        return result
    for frame in frameworks.values():
        if not isinstance(frame, Mapping) or frame.get("name") != "dung_arbitration":
            continue
        ext = frame.get("extensions")
        if not isinstance(ext, Mapping) or not ext.get("enabled"):
            continue
        result["frames"] += 1
        nodes = frame.get("arguments")
        edges = frame.get("attacks")
        surviving = ext.get("surviving_ids")
        if (
            not isinstance(nodes, list)
            or not all(isinstance(node, str) for node in nodes)
            or len(set(nodes)) != len(nodes)
            or not isinstance(edges, list)
            or not all(
                isinstance(edge, (list, tuple))
                and len(edge) == 2
                and all(isinstance(endpoint, str) for endpoint in edge)
                for edge in edges
            )
            or not isinstance(surviving, list)
            or not all(isinstance(node, str) for node in surviving)
        ):
            result["unknown"] += 1
            continue
        universe = set(nodes)
        if any(
            source not in universe or target not in universe for source, target in edges
        ):
            result["unknown"] += 1
            continue
        attackers = {
            node: {source for source, target in edges if target == node}
            for node in universe
        }
        accepted: set[str] = set()
        while True:
            defended = {
                node
                for node in universe
                if all(
                    any(
                        source in accepted and target == attacker
                        for source, target in edges
                    )
                    for attacker in attackers[node]
                )
            }
            if defended == accepted:
                break
            accepted = defended
        result["matches" if accepted == set(surviving) else "different"] += 1
    return result


def weighted_distribution_verdict(state: Mapping[str, Any], statement: str) -> str:
    """Check printed weight statistics against the recorded attacks, not their meaning."""
    match = re.search(
        r"gradue (\d+) attaques? selon leur force \(poids de "
        r"(-?\d+\.\d+) à (-?\d+\.\d+), moyenne (-?\d+\.\d+)\)",
        statement,
    )
    frames = state.get("dung_frameworks")
    if match is None or not isinstance(frames, dict):
        return "unknown"
    weights: list[float] = []
    for frame in frames.values():
        if not isinstance(frame, dict):
            continue
        sidecar = frame.get("formalism_specific")
        if not isinstance(sidecar, dict) or not sidecar.get("attack_weights"):
            continue
        attacks = sidecar["attack_weights"]
        if not isinstance(attacks, list):
            return "unknown"
        for attack in attacks:
            if not isinstance(attack, dict):
                return "unknown"
            value = attack.get("weight")
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
            ):
                return "unknown"
            weights.append(float(value))
    if not weights:
        return "unknown"
    expected = (
        str(len(weights)),
        f"{min(weights):.2f}",
        f"{max(weights):.2f}",
        f"{sum(weights) / len(weights):.2f}",
    )
    return "true" if match.groups() == expected else "false"


def coverage_count_screen(state: Mapping[str, Any]) -> Counter[str]:
    """Compare printed selection counts to recorded IDs, not actual phase execution."""
    result: Counter[str] = Counter()
    table = state.get("analysis_coverage")
    if not isinstance(table, dict):
        return result
    lines = format_coverage_ledger(SimpleNamespace(**state))
    line = next(
        (s for s in lines if s.startswith("Unités examinées à chaque étape : ")), ""
    )
    entries = [
        (phase, fig)
        for phase, fig in sorted(table.items())
        if phase != "anchor_census" and isinstance(fig, dict) and "k" in fig
    ]
    segments = line.partition(": ")[2].split(" ; ") if line else []
    for index, (phase, fig) in enumerate(entries):
        result["said"] += 1
        ids = fig.get("unit_ids")
        match = (
            re.search(r" (-?\d+) sur (?:\d+|\?)(?: |$)", segments[index])
            if index < len(segments)
            else None
        )
        if (
            not isinstance(ids, list)
            or not all(isinstance(x, str) for x in ids)
            or match is None
        ):
            verdict = "unknown"
        else:
            verdict = "true" if int(match.group(1)) == len(ids) else "false"
        result[verdict] += 1
        safe_phase = phase if phase in COVERAGE_PHASES else "other"
        result[f"phase_{safe_phase}_said"] += 1
        result[f"phase_{safe_phase}_{verdict}"] += 1
    return result


def coverage_population_screen(state: Mapping[str, Any]) -> Counter[str]:
    """Compare printed denominators with current recorded populations."""
    result: Counter[str] = Counter()
    table = state.get("analysis_coverage")
    if not isinstance(table, dict):
        return result
    lines = format_coverage_ledger(SimpleNamespace(**state))
    line = next(
        (s for s in lines if s.startswith("Unités examinées à chaque étape : ")), ""
    )
    entries = [
        (phase, fig)
        for phase, fig in sorted(table.items())
        if phase != "anchor_census" and isinstance(fig, dict) and "k" in fig
    ]
    segments = line.partition(": ")[2].split(" ; ") if line else []
    fields = {
        "synthesis_args": "identified_arguments",
        "synthesis_fallacies": "identified_fallacies",
        "counter": "identified_arguments",
        "atms": "identified_arguments",
        "jtms": "identified_arguments",
        "debate": "identified_arguments",
        "governance": "identified_arguments",
        "governance_vote": "identified_arguments",
        "nl_to_logic": "identified_arguments",
        "quality": "identified_arguments",
        "stakes": "identified_arguments",
        "propositional_logic": "identified_arguments",
        "fol_reasoning": "identified_arguments",
        "af_family_frame": "identified_arguments",
        "fallacy_per_argument": "identified_arguments",
    }
    for index, (phase, _) in enumerate(entries):
        if phase not in fields:
            continue
        result[f"{phase}_said"] += 1
        match = (
            re.search(r" -?\d+ sur (\d+|\?)(?: |$)", segments[index])
            if index < len(segments)
            else None
        )
        population = state.get(fields[phase])
        if (
            match is None
            or match.group(1) == "?"
            or not isinstance(population, dict)
            or (
                phase not in {"synthesis_args", "synthesis_fallacies"}
                and not population
            )
        ):
            verdict = "unknown"
        else:
            size = len(population)
            if phase == "fallacy_per_argument":
                view = SimpleNamespace(**state)
                units = [
                    unit
                    for unit in merged_population_units(view)
                    if len(unit.text.strip()) > 20
                ]
                size = len(units) + len(anchored_units_for_named_moves(view, units))
            verdict = "matches" if int(match.group(1)) == size else "different"
        result[f"{phase}_{verdict}"] += 1
    return result


def coverage_span_screen(state: Mapping[str, Any]) -> Counter[str]:
    """Compare printed spans to current recorded positions, not historical execution."""
    result: Counter[str] = Counter()
    table = state.get("analysis_coverage")
    if not isinstance(table, dict):
        return result
    lines = format_coverage_ledger(SimpleNamespace(**state))
    line = next(
        (s for s in lines if s.startswith("Unités examinées à chaque étape : ")), ""
    )
    entries = [
        (phase, fig)
        for phase, fig in sorted(table.items())
        if phase != "anchor_census" and isinstance(fig, dict) and "k" in fig
    ]
    segments = line.partition(": ")[2].split(" ; ") if line else []
    text, arguments, provenance = (
        state.get("raw_text"),
        state.get("identified_arguments"),
        state.get("argument_provenance"),
    )
    for index, (phase, fig) in enumerate(entries):
        if "span_start" not in fig or "span_end" not in fig:
            continue
        result["said"] += 1
        match = (
            re.search(r"\((-?\d+\.\d+)–(-?\d+\.\d+) du texte\)", segments[index])
            if index < len(segments)
            else None
        )
        ids = fig.get("unit_ids")
        if (
            match is None
            or not isinstance(text, str)
            or not text
            or not isinstance(arguments, dict)
            or not isinstance(provenance, dict)
            or not isinstance(ids, list)
            or not all(isinstance(item, str) for item in ids)
        ):
            result["unknown"] += 1
            continue
        spans = []
        unresolved = False
        anchors: dict[str, Any] = {}
        if phase == "fallacy_per_argument":
            view = SimpleNamespace(**state)
            population = [
                item
                for item in merged_population_units(view)
                if len(item.text.strip()) > 20
            ]
            anchors = {
                item.unit_id: item
                for item in anchored_units_for_named_moves(view, population)
            }
        for unit in ids:
            if unit in anchors:
                anchor = anchors[unit]
                offset = anchor.offset
                if isinstance(offset, int) and not isinstance(offset, bool):
                    key = anchor.source_quote or anchor.text
                    spans.append((offset, min(offset + len(key), len(text))))
                continue
            if phase == "synthesis_fallacies":
                fallacies = state.get("identified_fallacies")
                finding = fallacies.get(unit) if isinstance(fallacies, dict) else None
                if not isinstance(finding, dict):
                    unresolved = True
                    continue
                target = finding.get("target_argument_id")
                entry = provenance.get(target) if isinstance(target, str) else None
                if not isinstance(entry, dict):
                    # The synthesis selector gives a missing target provenance
                    # no offset; that unit contributes no positioned span.
                    continue
                key = str(finding.get("justification") or unit)
            else:
                entry = provenance.get(unit)
                if unit not in arguments or not isinstance(entry, dict):
                    unresolved = True
                    continue
                quote = entry.get("source_quote")
                key = (
                    quote if isinstance(quote, str) and quote else str(arguments[unit])
                )
            offset = entry.get("offset")
            if isinstance(offset, bool) or not isinstance(offset, int):
                continue
            spans.append((offset, min(offset + len(key), len(text))))
        if unresolved or not spans:
            result["unknown"] += 1
            result["unknown_unresolved" if unresolved else "unknown_unpositioned"] += 1
            continue
        expected = (
            f"{min(start for start, _ in spans) / len(text):.2f}",
            f"{max(end for _, end in spans) / len(text):.2f}",
        )
        result["matches" if expected == match.groups() else "different"] += 1
    return result


def anchor_count_screen(state: Mapping[str, Any]) -> Counter[str]:
    """Check the printed anchor count against current provenance, not its validity."""
    lines = format_coverage_ledger(SimpleNamespace(**state))
    line = next(
        (s for s in lines if s.startswith("Unités situées dans le texte : ")), ""
    )
    if not line:
        return Counter()
    result: Counter[str] = Counter(said=1)
    match = re.fullmatch(r"Unités situées dans le texte : (\d+) sur (\d+)", line)
    provenance = state.get("argument_provenance")
    if (
        match is None
        or not isinstance(provenance, dict)
        or not all(isinstance(item, dict) for item in provenance.values())
    ):
        result["unknown"] = 1
    else:
        located = sum(item.get("offset") is not None for item in provenance.values())
        verdict = (
            "true"
            if (int(match.group(1)), int(match.group(2))) == (located, len(provenance))
            else "false"
        )
        result[verdict] = 1
    return result


def arbitration_empty_graph_verdict(state: Mapping[str, Any]) -> str:
    """Check only whether the recorded arbitration graph has no attacks."""
    frameworks = state.get("dung_frameworks")
    if not isinstance(frameworks, Mapping):
        return "unknown"
    matches = [
        row
        for row in frameworks.values()
        if isinstance(row, Mapping) and row.get("name") == "dung_arbitration"
    ]
    if len(matches) != 1:
        return "unknown"
    attacks = matches[0].get("attacks")
    if not isinstance(attacks, list):
        return "unknown"
    if not attacks:
        return "true"
    if all(isinstance(edge, (list, tuple)) and len(edge) >= 2 for edge in attacks):
        return "false"
    return "unknown"


def appendix_coverage_screen(state: Mapping[str, Any]) -> Counter[str]:
    """Check selection counts only when their ledger line reaches the appendix."""
    view = SimpleNamespace(**state)
    ledger = format_coverage_ledger(view)
    projected = state_to_appendix_mapping(view)
    appendix = render_appendix(projected, reading_ledger=ledger)
    line = next(
        (
            text
            for text in ledger
            if text.startswith("Unités examinées à chaque étape : ")
        ),
        "",
    )
    if not line:
        return Counter()
    if f"- {line.strip()}" not in appendix:
        return Counter({"line_unresolved": 1})
    result = Counter({"line_rendered": 1})
    for key, value in coverage_count_screen(state).items():
        if key in ("said", "true", "false", "unknown"):
            result[key] += value
    return result


def appendix_arbitration_screen(state: Mapping[str, Any]) -> Counter[str]:
    """Check the no-contest phrase on the actual current appendix projection."""
    projected = state_to_appendix_mapping(SimpleNamespace(**state))
    note = arbitration_note(SimpleNamespace(**projected), appendix=True)
    appendix = render_appendix(projected)
    counts: Counter[str] = Counter()
    if note:
        counts[
            "note_rendered" if html.escape(note) in appendix else "note_unresolved"
        ] += 1
    phrase = "aucune famille rivale ne conteste"
    if phrase in note and phrase in appendix:
        counts["no_contest_said"] += 1
        counts[f"no_contest_{arbitration_empty_graph_verdict(state)}"] += 1
    return counts


def cross_passage_writer_screen(
    state: Mapping[str, Any], evidence: Any, prompt: str
) -> Counter[str]:
    """Check visible located-pair bookkeeping, not semantic contradiction."""
    note = act2_document_record(evidence).cross_passage
    if not note:
        return Counter()
    raw_prompt = _assemble_act2_prompt(evidence)
    letters = unit_letters(raw_prompt)
    labelled = RAW_UNIT_ID_RE.sub(
        lambda match: letters.get(match.group(), match.group()), note
    )
    attributed = say_who_speaks(labelled, evidence.speaker.document)
    if not any(
        candidate and candidate in prompt for candidate in (note, labelled, attributed)
    ):
        return Counter({"prompt_unresolved": 1})
    counts: Counter[str] = Counter({"prompt_present": 1})
    record = state.get("cross_passage_consistency")
    findings = record.get("findings") if isinstance(record, dict) else None
    document = state.get("raw_text")
    if not isinstance(findings, list) or not isinstance(document, str):
        counts["record_unknown"] += 1
        return counts
    for finding in findings:
        if not isinstance(finding, dict):
            continue
        left, right = finding.get("left"), finding.get("right")
        if not isinstance(left, dict) or not isinstance(right, dict):
            continue
        counts["pairs"] += 1
        offsets = []
        for entry in (left, right):
            quote, offset = entry.get("quote"), entry.get("offset")
            if not isinstance(quote, str) or not quote or type(offset) is not int:
                counts["quote_unknown"] += 1
                continue
            offsets.append(offset)
            if offset < 0 or offset + len(quote) > len(document):
                counts["quote_false"] += 1
            else:
                counts[
                    (
                        "quote_true"
                        if document[offset : offset + len(quote)] == quote
                        else "quote_false"
                    )
                ] += 1
        gap = finding.get("gap")
        if len(offsets) != 2 or type(gap) is not int:
            counts["gap_unknown"] += 1
        else:
            counts[
                "gap_true" if abs(offsets[1] - offsets[0]) == gap else "gap_false"
            ] += 1
    return counts


def quality_writer_screen(
    state: Mapping[str, Any], evidence: Any, prompt: str, page: str | None = None
) -> Counter[str]:
    """Check visible quality bases against scores, using the producer's grouping.

    This checks the recorded arithmetic, not the quality of the scores or the
    grouping; an exact historical match does not establish how it was composed.
    """
    result: Counter[str] = Counter()
    sentence = discourse_virtue_reader_sentence(evidence.quality_strengths)
    if not sentence:
        return result
    if sentence not in prompt:
        return Counter({"prompt_unresolved": 1})
    result["prompt_present"] += 1
    if page is not None:
        result["historical_exact" if sentence in page else "historical_unresolved"] += 1
    args = state.get("identified_arguments")
    quality = state.get("argument_quality_scores")
    if not isinstance(args, dict) or not isinstance(quality, dict):
        result["record_unknown"] += 1
        return result
    groups = passage_groups(
        (str(key) for key in args), unit_passages(SimpleNamespace(**state))
    )
    group_for = {unit: i for i, group in enumerate(groups) for unit in group}
    evaluated: dict[str, set[Any]] = {}
    top: dict[str, set[Any]] = {}
    for unit, entry in quality.items():
        if not isinstance(entry, dict):
            continue
        scores = entry.get("scores")
        if not isinstance(scores, dict):
            scores = entry.get("scores_par_vertu")
        if not isinstance(scores, dict):
            continue
        for virtue, score in scores.items():
            if not isinstance(score, (int, float)):
                continue
            name = str(virtue)
            group = group_for.get(str(unit), str(unit))
            evaluated.setdefault(name, set()).add(group)
            if score >= 1:
                top.setdefault(name, set()).add(group)
    for strength in evidence.quality_strengths:
        if (
            not strength.args_evaluated
            or strength.args_at_top / strength.args_evaluated < 0.75
        ):
            continue
        result["virtues_checked"] += 1
        expected = (
            len(top.get(strength.virtue, set())),
            len(evaluated.get(strength.virtue, set())),
            len(groups),
        )
        observed = (strength.args_at_top, strength.args_evaluated, strength.units_total)
        result["record_matches" if observed == expected else "record_different"] += 1
    return result


def writer_boundary_screen(
    act2_evidence: Any,
    act3_evidence: Any,
    prompts: Mapping[str, str],
    state: Mapping[str, Any] | None = None,
) -> Counter[str]:
    """Count records at the writer boundary; an unmatched string is not absence.

    Check exact text, then the production relabelling and speaker attribution.
    An unresolved match is not proof of absence.
    """
    counts: Counter[str] = Counter()
    act2 = act2_document_record(act2_evidence)
    act3 = act3_document_record(act3_evidence)
    raw_prompts = {
        "act2": _assemble_act2_prompt(act2_evidence),
        "act3": _assemble_act3_prompt(act3_evidence),
    }

    def presence(statement: str, act: str) -> str:
        if statement and statement in prompts[act]:
            return "exact"
        letters = unit_letters(raw_prompts[act])
        labelled = RAW_UNIT_ID_RE.sub(
            lambda match: letters.get(match.group(), match.group()), statement
        )
        if labelled and labelled != statement and labelled in prompts[act]:
            return "labelled"
        evidence = act2_evidence if act == "act2" else act3_evidence
        attributed = say_who_speaks(labelled, evidence.speaker.document)
        if attributed and attributed != labelled and attributed in prompts[act]:
            return "attributed"
        return "unresolved"

    for role in act2.role_assignments:
        prefix = f"act2_role_{role.role}"
        counts[f"{prefix}_selected"] += 1
        suffix = presence(role.statement, "act2")
        counts[f"{prefix}_{suffix}"] += 1
        if suffix != "unresolved" and state is not None and role.cites:
            if role.role == "decisif":
                verdict = dung_opposition_verdict(state, role.cites[0], role.statement)
                counts[f"{prefix}_recorded_edge_{verdict}"] += 1
            elif role.role == "contradictoire":
                verdict = global_fallacy_verdict(state, role.cites[0])
                counts[f"{prefix}_recorded_target_{verdict}"] += 1
    for act, evidence in (("act2", act2), ("act3", act3)):
        prefix = f"{act}_global_convergence"
        for global_finding in evidence.global_findings:
            counts[f"{prefix}_selected"] += 1
            suffix = presence(global_finding.statement, act)
            counts[f"{prefix}_{suffix}"] += 1
            if (
                suffix in ("exact", "labelled", "attributed")
                and state is not None
                and global_finding.cites
            ):
                unit, methods = global_finding.cites[0], global_finding.cites[1:]
                checks = (
                    ("dung", "rejet Dung", global_dung_graph_verdict),
                    ("fallacy", "sophisme", global_fallacy_verdict),
                    ("quality", "qualite faible", penalty_verdict),
                    ("counter", "contre-argument", global_counter_presence_verdict),
                )
                for name, method, check in checks:
                    if method in methods:
                        verdict = check(state, unit)
                        counts[f"{prefix}_recorded_{name}_{verdict}"] += 1
    for finding in act3.structured_findings:
        capability = finding.capability
        name = capability if capability in STRUCTURED_CAPABILITIES else "other"
        prefix = f"act3_structured_{name}"
        counts[f"{prefix}_selected"] += 1
        suffix = presence(finding.statement, "act3")
        counts[f"{prefix}_{suffix}"] += 1
        if suffix != "unresolved" and state is not None:
            if capability == "setaf_reasoning":
                verdict = setaf_member_verdict(state, finding.statement)
                counts[f"{prefix}_recorded_members_{verdict}"] += 1
                verdict = reader_passages_verdict(state, finding.statement)
                counts[f"{prefix}_document_passages_{verdict}"] += 1
                verdict = reader_passages_verdict(
                    state, finding.statement, allow_cut_prefix=True
                )
                counts[f"{prefix}_document_printed_prefixes_{verdict}"] += 1
            elif capability == "bipolar_argumentation":
                template = bipolar_template(finding.statement)
                if template == "pairs":
                    verdict = bipolar_pairs_verdict(state, finding.statement)
                    counts[f"{prefix}_recorded_pairs_{verdict}"] += 1
                elif template == "multi_dependent":
                    verdict = bipolar_multi_verdict(state, finding.statement)
                    counts[f"{prefix}_recorded_multi_{verdict}"] += 1
            elif capability == "delp_reasoning":
                verdict = delp_recorded_answers_verdict(state, finding.statement)
                counts[f"{prefix}_recorded_answers_{verdict}"] += 1
                verdict = reader_passages_verdict(state, finding.statement)
                counts[f"{prefix}_document_passages_{verdict}"] += 1
                verdict = reader_passages_verdict(
                    state, finding.statement, allow_cut_prefix=True
                )
                counts[f"{prefix}_document_printed_prefixes_{verdict}"] += 1
    return counts


def measure(state: Mapping[str, Any]) -> Counter[str]:
    """Count emitted corroboration statements by independent penalty check."""
    counts: Counter[str] = Counter()
    cycles = bipolar_cycle_screen(state)
    counts["bipolar_cycle_groups"] = cycles["groups"]
    counts["bipolar_external_in"] = cycles["external_in"]
    counts["bipolar_cycle_unreadable"] = cycles["unreadable"]
    screened = setaf_attacker_screen(state)
    counts["setaf_attacks"] = screened["attacks"]
    counts["setaf_repeated"] = screened["repeated"]
    counts["setaf_states_with_repeated"] = int(screened["repeated"] > 0)
    view = SimpleNamespace(**state)
    for kind, decided in (("full", False), ("decided", True)):
        note = arbitration_note(view, decided_only=decided)
        if note:
            counts[f"arbitration_{kind}_bundles_unknown"] += 1
        if not decided and "aucune famille rivale ne conteste" in note:
            verdict = arbitration_empty_graph_verdict(state)
            counts[f"arbitration_empty_graph_{verdict}"] += 1
    for role in classify_specialist_roles(view):
        if role.role == "decisif":
            counts["dung_opposition_unknown"] += 1
            counts["dung_unbalanced_quotes"] += int(
                role.statement.count("«") != role.statement.count("»")
            )
            verdict = dung_opposition_verdict(state, role.cites[0], role.statement)
            counts[f"dung_opposition_edge_{verdict}"] += 1
        elif role.role == "contradictoire":
            counts["tension_unknown"] += 1
            verdict = global_fallacy_verdict(state, role.cites[0])
            counts[f"tension_target_{verdict}"] += 1
        elif role.role == "non_discriminant":
            if role.cites[0] == "qualite":
                counts["quality_nondiscriminant_unknown"] += 1
                counts["quality_population_said"] += 1
                verdict = quality_population_verdict(state, role.statement)
                counts[f"quality_population_{verdict}"] += 1
            elif role.cites[0].startswith("Dung "):
                counts["dung_extension_said"] += 1
                verdict = dung_extension_verdict(state, role.cites[0])
                counts[f"dung_extension_{verdict}"] += 1
            elif role.cites[0] in ("PL", "FOL", "modal"):
                counts[f"{role.cites[0]}_interpretation_unknown"] += 1
            else:
                counts["unclassified_role_unknown"] += 1
        elif role.role != ROLE_CORROBORANT:
            counts["unclassified_role_unknown"] += 1
        if role.role == ROLE_CORROBORANT:
            counts["said"] += 1
            counts[penalty_verdict(state, role.cites[0])] += 1
        if role.role in (ROLE_CORROBORANT, "contradictoire"):
            kind = role.role
            counts[f"{kind}_percentage_said"] += 1
            verdict = quality_percentage_verdict(state, role.cites[0], role.statement)
            counts[f"{kind}_percentage_{verdict}"] += 1
        elif role.role == "non_discriminant" and role.cites[0] in (
            "PL",
            "FOL",
            "modal",
        ):
            axis = role.cites[0]
            counts[f"{axis}_said"] += 1
            verdict = formal_count_verdict(state, axis, role.statement)
            counts[f"{axis}_{verdict}"] += 1
    global_findings = project_global_findings(view)
    counts["global_convergence_unknown"] = len(global_findings)
    for global_finding in global_findings:
        if len(global_finding.cites) > 1 and "rejet Dung" in global_finding.cites[1:]:
            counts["global_dung_said"] += 1
            verdict = global_dung_graph_verdict(state, global_finding.cites[0])
            counts[f"global_dung_{verdict}"] += 1
        if (
            len(global_finding.cites) > 1
            and "contre-argument" in global_finding.cites[1:]
        ):
            counts["global_counter_said"] += 1
            verdict = global_counter_presence_verdict(state, global_finding.cites[0])
            counts[f"global_counter_{verdict}"] += 1
            verdict = global_counter_sample_verdict(state, global_finding.cites[0])
            counts[f"global_counter_sample_{verdict}"] += 1
        if len(global_finding.cites) > 1 and "sophisme" in global_finding.cites[1:]:
            counts["global_fallacy_said"] += 1
            verdict = global_fallacy_verdict(state, global_finding.cites[0])
            counts[f"global_fallacy_{verdict}"] += 1
        if (
            len(global_finding.cites) > 1
            and "qualite faible" in global_finding.cites[1:]
        ):
            counts["global_quality_said"] += 1
            verdict = penalty_verdict(state, global_finding.cites[0])
            counts[f"global_quality_{verdict}"] += 1
            verdict = global_quality_fraction_verdict(state, global_finding.cites[0])
            counts[f"global_quality_fraction_{verdict}"] += 1
    for finding in _collect_structured_arg_findings(view):
        capability = finding.capability
        name = capability if capability in STRUCTURED_CAPABILITIES else "other"
        counts[f"structured_{name}_unknown"] += 1
        if capability == "weighted_argumentation":
            counts["weighted_distribution_said"] += 1
            verdict = weighted_distribution_verdict(state, finding.statement)
            counts[f"weighted_distribution_{verdict}"] += 1
        if capability == "delp_fol_coverage":
            counts["delp_lines_said"] += 1
            verdict = delp_rule_lines_verdict(state, finding.statement)
            counts[f"delp_lines_{verdict}"] += 1
            verdict = delp_sources_verdict(state, finding.statement)
            counts[f"delp_sources_{verdict}"] += 1
            verdict = delp_coverage_verdict(state, finding.statement)
            counts[f"delp_coverage_{verdict}"] += 1
            verdict = delp_coverage_verdict(state, finding.statement, strict=True)
            counts[f"delp_strict_coverage_{verdict}"] += 1
        if capability == "delp_reasoning":
            counts["delp_answers_said"] += 1
            verdict = delp_recorded_answers_verdict(state, finding.statement)
            counts[f"delp_answers_{verdict}"] += 1
            verdict = delp_strict_exclusion_verdict(state, finding.statement)
            counts[f"delp_strict_exclusion_{verdict}"] += 1
        if capability == "aspic_plus_reasoning":
            aspic_kind = aspic_template(finding.statement)
            counts[f"aspic_template_{aspic_kind}"] += 1
            if aspic_kind == "attack_scopes":
                verdict = aspic_scope_verdict(state, finding.statement)
                counts[f"aspic_scope_{verdict}"] += 1
        if capability == "bipolar_argumentation":
            template = bipolar_template(finding.statement)
            counts[f"bipolar_template_{template}"] += 1
            if template == "pairs":
                verdict = bipolar_pairs_verdict(state, finding.statement)
                counts[f"bipolar_pairs_{verdict}"] += 1
            elif template == "multi_dependent":
                verdict = bipolar_multi_verdict(state, finding.statement)
                counts[f"bipolar_multi_{verdict}"] += 1
        if capability == "setaf_reasoning":
            counts["setaf_members_said"] += 1
            verdict = setaf_member_verdict(state, finding.statement)
            counts[f"setaf_members_{verdict}"] += 1
            verdict = setaf_component_verdict(state, finding.statement, "singletons")
            counts[f"setaf_singletons_{verdict}"] += 1
            verdict = setaf_component_verdict(state, finding.statement, "subsets")
            counts[f"setaf_subsets_{verdict}"] += 1
    return counts


def direct_bipolar_edge_verdict(state: Mapping[str, Any], unit: str) -> str:
    """Check only an outgoing recorded support, not its textual interpretation."""
    entries = state.get("bipolar_results")
    if not isinstance(entries, list):
        return "unknown"
    readable = False
    malformed = False
    for entry in entries:
        if not isinstance(entry, Mapping) or not isinstance(
            entry.get("supports"), list
        ):
            malformed = True
            continue
        readable = True
        for edge in entry["supports"]:
            if not isinstance(edge, (list, tuple)) or len(edge) != 2:
                malformed = True
                continue
            if edge[0] == unit and isinstance(edge[1], str) and edge[1] != unit:
                return "true"
    return "false" if readable and not malformed else "unknown"


def direct_aspic_decision_verdict(state: Mapping[str, Any], unit: str) -> str:
    """Find a recorded undercut decision, without certifying the decision or join."""
    entries = state.get("aspic_results")
    if not isinstance(entries, list):
        return "unknown"
    for entry in entries:
        if not isinstance(entry, Mapping):
            continue
        decisions = entry.get("aspic_undercut_decisions")
        if isinstance(decisions, list) and any(
            isinstance(row, Mapping) and row.get("target_unit") == unit
            for row in decisions
        ):
            return "true"
    # Other attacks can generate the same sentence; absence is not a verdict.
    return "unknown"


def direct_aspic_counter_verdict(state: Mapping[str, Any], unit: str) -> str:
    """Check a uniquely joined undercut counter, not ASPIC's inference itself."""
    entries, counters = state.get("aspic_results"), state.get("counter_arguments")
    if not isinstance(entries, list) or not isinstance(counters, list):
        return "unknown"
    decisions = [
        decision
        for entry in entries
        if isinstance(entry, Mapping)
        for decision in entry.get("aspic_undercut_decisions", []) or []
        if isinstance(decision, Mapping) and decision.get("target_unit") == unit
    ]
    if not decisions:
        return "unknown"
    outcomes = []
    for decision in decisions:
        identity = decision.get("counter_id")
        if not isinstance(identity, str) or not identity or identity.startswith("#"):
            outcomes.append("unknown")
            continue
        matches = [
            counter
            for counter in counters
            if isinstance(counter, Mapping) and counter.get("id") == identity
        ]
        if len(matches) != 1:
            outcomes.append("unknown")
            continue
        counter = matches[0]
        validation = counter.get("validation")
        if not isinstance(validation, Mapping):
            outcomes.append("unknown")
            continue
        target = counter.get("target_unit_id") or counter.get("target_arg_id")
        component = counter.get("attacked_component")
        valid = validation.get("is_valid_attack")
        if (
            not isinstance(target, str)
            or not isinstance(component, str)
            or not isinstance(valid, bool)
        ):
            outcomes.append("unknown")
        else:
            outcomes.append(
                "true"
                if target == unit and component == "inference" and valid
                else "false"
            )
    return (
        "true"
        if "true" in outcomes
        else "unknown" if "unknown" in outcomes else "false"
    )


def writer_source_presence_screen(
    state: Mapping[str, Any], prompts: Mapping[str, str]
) -> Counter[str]:
    """Count records found whole in current prompts; absence is not a truncation verdict."""
    counts: Counter[str] = Counter()
    normalized_prompts = {
        act: " ".join(prompt.split()) for act, prompt in prompts.items()
    }
    for field, attr, kind in (
        ("identified_fallacies", "justification", "reason"),
        ("counter_arguments", "counter_content", "objection"),
    ):
        raw = state.get(field)
        rows = list(raw.values()) if isinstance(raw, Mapping) else raw
        if not isinstance(rows, (list, tuple)):
            counts[f"{kind}_missing_records"] += 1
            continue
        for row in rows:
            if not isinstance(row, Mapping) or not isinstance(row.get(attr), str):
                continue
            text = row[attr]
            if kind == "reason":
                text = text.split("| Reasoning path", 1)[0]
                text = re.sub(r"\s*\[(?:taxonomy|trace):[^\]]*\]", "", text)
            text = " ".join(text.split())
            if not text:
                continue
            for act, prompt in normalized_prompts.items():
                counts[f"{act}_{kind}_candidates"] += 1
                outcome = "whole_present" if text in prompt else "not_found"
                counts[f"{act}_{kind}_{outcome}"] += 1
    return counts


def selected_act2_reasons_screen(
    state: Mapping[str, Any], evidence: Any, prompt: str
) -> Counter[str]:
    """Check selected detector reasons by recorded fallacy ID."""
    counts: Counter[str] = Counter()
    records = state.get("identified_fallacies")
    shown = [
        item
        for movement in evidence.movements
        for argument in movement.arguments
        for item in argument.fallacies
    ] + evidence.unattached_findings[:_UNATTACHED_MAX_FINDINGS]
    prompt = " ".join(prompt.split())
    for item in shown:
        counts["selected"] += 1
        row = records.get(item.fallacy_id) if isinstance(records, Mapping) else None
        value = row.get("justification") if isinstance(row, Mapping) else None
        if not isinstance(value, str):
            counts["unknown"] += 1
            continue
        value = value.split("| Reasoning path", 1)[0]
        value = re.sub(r"\s*\[(?:taxonomy|trace):[^\]]*\]", "", value)
        value = " ".join(value.split())
        text = " ".join(item.justification.split())
        if not value:
            counts["empty_source"] += 1
        elif value == text and text in prompt:
            counts["whole_in_prompt"] += 1
        else:
            counts["different_or_absent"] += 1
    return counts


def selected_act3_reasons_screen(
    state: Mapping[str, Any], evidence: Any, prompt: str
) -> Counter[str]:
    """Check selected fallacy details against uniquely matching raw reasons."""
    counts: Counter[str] = Counter()
    records = state.get("identified_fallacies")
    points = evidence.weak_points
    carrying = evidence.carrying_fallacies
    cap = 8
    if carrying is not None:

        def on_claim(point: Any) -> bool:
            return point.source == "fallacy" and bool(
                carrying.has_claim.get(point.target_arg_id)
            )

        points = sorted(points, key=lambda point: 0 if on_claim(point) else 1)
        cap = max(cap, sum(1 for point in points if on_claim(point)))
    prompt = " ".join(prompt.split())
    for point in points[:cap]:
        if point.source != "fallacy":
            continue
        counts["selected"] += 1
        text = " ".join(point.detail.split())
        if not text or not isinstance(records, Mapping):
            counts["unknown"] += 1
            continue
        matches = []
        for row in records.values():
            if not isinstance(row, Mapping) or not isinstance(
                row.get("justification"), str
            ):
                continue
            value = row["justification"].split("| Reasoning path", 1)[0]
            value = re.sub(r"\s*\[(?:taxonomy|trace):[^\]]*\]", "", value)
            value = " ".join(value.split())
            if value.startswith(text.removesuffix(" […]")):
                matches.append(value)
        if len(matches) != 1:
            counts["unknown"] += 1
        elif text == matches[0] and text in prompt:
            counts["whole_in_prompt"] += 1
        else:
            counts["different_or_absent"] += 1
    return counts


def selected_act2_objections_screen(
    state: Mapping[str, Any], evidence: Any, prompt: str
) -> Counter[str]:
    """Check objections attached to the movements shown to the Act II writer."""
    shown = [
        item
        for movement in evidence.movements
        for argument in movement.arguments
        for item in argument.counter_args
    ]
    return selected_objections_screen(state, shown, prompt)


def selected_act3_objections_screen(
    state: Mapping[str, Any], evidence: Any, prompt: str
) -> Counter[str]:
    """Check selected snippets against uniquely matched raw records and the prompt."""
    shown = sorted(evidence.counter_strategies, key=lambda item: not item.reply_note)[
        :_COUNTER_LIST_CAP
    ]
    return selected_objections_screen(state, shown, prompt)


def selected_objections_screen(
    state: Mapping[str, Any], shown: Sequence[Any], prompt: str
) -> Counter[str]:
    """Check selected snippets against uniquely matched raw records and the prompt."""
    counts: Counter[str] = Counter()
    rows = state.get("counter_arguments")
    prompt = " ".join(prompt.split())
    for item in shown:
        counts["selected"] += 1
        snippet = " ".join(item.snippet.split())
        if not snippet or not isinstance(rows, list):
            counts["unknown"] += 1
            continue
        matches = [
            row
            for row in rows
            if isinstance(row, Mapping)
            and str(row.get("target_arg_id") or "") == item.target_arg_id
            and isinstance(row.get("counter_content"), str)
            and " ".join(row["counter_content"].split()).startswith(
                snippet.removesuffix(" […]")
            )
        ]
        if len(matches) != 1:
            counts["unknown"] += 1
            continue
        text = " ".join(matches[0]["counter_content"].split())
        if text == snippet and text in prompt:
            counts["whole_in_prompt"] += 1
        else:
            counts["not_whole_or_absent"] += 1
    return counts


def standalone_fallacy_span_screen(state: Mapping[str, Any]) -> Counter[str]:
    """Replay standalone diagnoses; compare quoted spans to the recorded document.

    This is a current-code replay, not evidence that a standalone report was read.
    """
    counts: Counter[str] = Counter()
    document = state.get("raw_text")
    fallacies = state.get("identified_fallacies")
    if not isinstance(fallacies, Mapping):
        counts["missing_records"] += 1
        return counts
    diagnoses = DeepSynthesisAgent._build_fallacy_diagnoses(SimpleNamespace(**state))
    for diagnosis in diagnoses:
        if diagnosis.fallacy_id not in fallacies:
            continue
        span = diagnosis.textual_span
        if isinstance(span, str) and not span:
            counts["withheld"] += 1
            continue
        counts["said"] += 1
        if not isinstance(span, str) or not isinstance(document, str) or not document:
            counts["unknown"] += 1
        elif span in document:
            counts["in_document"] += 1
        else:
            counts["not_in_document"] += 1
    return counts


def direct_delp_opposed_heads_verdict(state: Mapping[str, Any], records: Any) -> str:
    """Find both exact literal heads, without asserting rule bodies are satisfied."""
    reports = state.get("formal_synthesis_reports")
    first = reports[0] if isinstance(reports, list) and reports else None
    phases = first.get("phase_results") if isinstance(first, Mapping) else None
    delp = phases.get("delp_reasoning") if isinstance(phases, Mapping) else None
    program = delp.get("program") if isinstance(delp, Mapping) else None
    if (
        not isinstance(program, str)
        or not isinstance(records, (list, tuple))
        or not records
    ):
        return "unknown"
    for link in records:
        if not isinstance(link, (list, tuple)) or len(link) != 3:
            return "unknown"
        ref = link[0]
        if not isinstance(ref, str) or not ref.startswith("delp:") or not ref[5:]:
            return "unknown"
        atom = ref[5:]
        pattern = r"(?m)^\s*(~?)\s*" + re.escape(atom) + r"\s*-<\s*.+"
        if set(re.findall(pattern, program)) != {"", "~"}:
            return "unknown"
    return "true"


def direct_delp_strict_exclusion_verdict(state: Mapping[str, Any], records: Any) -> str:
    """Check cited atoms against strict heads, not the derivation-to-unit join."""
    if not isinstance(records, (list, tuple)) or not records:
        return "unknown"
    verdicts = []
    for link in records:
        if not isinstance(link, (list, tuple)) or len(link) != 3:
            return "unknown"
        ref = link[0]
        if not isinstance(ref, str) or not ref.startswith("delp:") or not ref[5:]:
            return "unknown"
        statement = f"1 requête ressort garantie (« {ref[5:]} »)"
        verdicts.append(delp_strict_exclusion_verdict(state, statement))
    if "false" in verdicts:
        return "false"
    return "unknown" if "unknown" in verdicts else "true"


def direct_delp_undecided_verdict(state: Mapping[str, Any], records: Any) -> str:
    """Check cited atoms have unique recorded UNDECIDED answers, not derivation joins."""
    frameworks = state.get("dung_frameworks")
    if not isinstance(frameworks, Mapping) or not isinstance(records, (list, tuple)):
        return "unknown"
    if not records:
        return "unknown"
    for link in records:
        if not isinstance(link, (list, tuple)) or len(link) != 3:
            return "unknown"
        ref = link[0]
        if not isinstance(ref, str) or not ref.startswith("delp:") or not ref[5:]:
            return "unknown"
        atom = ref[5:]
        queries = {atom, "~" + atom, "-" + atom, "!" + atom}
        answers = []
        for frame in frameworks.values():
            ext = frame.get("extensions") if isinstance(frame, Mapping) else None
            rows = ext.get("delp_query_results") if isinstance(ext, Mapping) else None
            if not isinstance(rows, list):
                continue
            for row in rows:
                if not isinstance(row, Mapping) or not isinstance(
                    row.get("query"), str
                ):
                    return "unknown"
                if row["query"].strip() in queries:
                    answers.append(str(row.get("answer", "")).strip().upper())
        if answers != ["UNDECIDED"]:
            return "unknown"
    return "true"


def direct_fallacy_author_verdict(
    state: Mapping[str, Any], unit: str, records: Any
) -> str:
    """Check explicit attribution of the cited record, not its fallacy analysis."""
    fallacies = state.get("identified_fallacies")
    if not isinstance(fallacies, Mapping) or not isinstance(records, (list, tuple)):
        return "unknown"
    outcomes = []
    for link in records:
        if not isinstance(link, (list, tuple)) or len(link) != 3:
            outcomes.append("unknown")
            continue
        reference = link[0]
        if not isinstance(reference, str) or not reference.startswith("fallacy:"):
            outcomes.append("unknown")
            continue
        record = fallacies.get(reference[len("fallacy:") :])
        if not isinstance(record, Mapping) or record.get("target_argument_id") != unit:
            outcomes.append("unknown")
            continue
        author = record.get("move_author")
        outcomes.append("true" if author == "speaker" else "unknown")
    return "true" if "true" in outcomes else "unknown"


def direct_convergence_screen(
    state: Mapping[str, Any], page: str | None = None
) -> Counter[str]:
    """Replay direct Act II insertion; presence is not a truth verdict.

    Dung rewrites the sentence after construction and is left unclassified.
    A missing recorded narrative is not treated as an empty act.
    """
    counts: Counter[str] = Counter()
    narrative = state.get("act2_narrative")
    if not isinstance(narrative, str) or not narrative:
        counts["missing_narrative"] += 1
        return counts
    view = SimpleNamespace(**state)
    evidence = build_act2_evidence(view)
    rendered, _ = apply_convergence_sentences(narrative, evidence, view)
    document = state.get("raw_text")
    units = state.get("identified_arguments")
    if not isinstance(document, str) or not isinstance(units, Mapping):
        counts["missing_sources"] += 1
        return counts
    sentences: set[str] = set()
    for convergence in evidence.lens_convergences:
        counts["candidates"] += 1
        if any(signal.lens == LENS_DUNG for signal in convergence.signals):
            counts["dung_unclassified"] += 1
            continue
        sentence, anchor = _sentence_and_anchor(
            convergence, str(units.get(convergence.unit_id, "")), document
        )
        if sentence and sentence in rendered and sentence not in sentences:
            sentences.add(sentence)
            if page is not None:
                counts["page_present" if sentence in page else "page_unresolved"] += 1
            # Exact normalized presence is positive evidence only: the producer's
            # citation rule also admits variants this simple comparison cannot judge.
            quoted = anchor.removesuffix(" […]").strip()
            if quoted and " ".join(quoted.split()) in " ".join(document.split()):
                counts["anchor_document_true"] += 1
            else:
                counts["anchor_document_unknown"] += 1
            if any(
                signal.lens == LENS_BIPOLAR and ROLE_PORTEUR in signal.roles
                for signal in convergence.signals
            ):
                verdict = direct_bipolar_edge_verdict(state, convergence.unit_id)
                counts[f"bipolar_edge_{verdict}"] += 1
            if any(signal.lens == LENS_ASPIC for signal in convergence.signals):
                verdict = direct_aspic_counter_verdict(state, convergence.unit_id)
                counts[f"aspic_counter_{verdict}"] += 1
                verdict = direct_aspic_decision_verdict(state, convergence.unit_id)
                counts[f"aspic_decision_{verdict}"] += 1
            for signal in convergence.signals:
                # Record the rendered reading template separately from the
                # narrower source-record checks; no complete reading is certified.
                if signal.lens == LENS_BIPOLAR:
                    template = (
                        "bipolar_support"
                        if ROLE_PORTEUR in signal.roles
                        else "bipolar_cycle"
                    )
                elif signal.lens == "delp":
                    # Unknown kinds use the producer's contested fallback.
                    kind = signal.kind
                    template = (
                        f"delp_{kind}"
                        if kind in ("warranted", "defeated", "undecided", "mixed")
                        else "delp_contested"
                    )
                elif signal.lens in ("jtms", "aspic", "fallacy"):
                    template = signal.lens
                else:
                    template = "other"
                counts[f"reading_{template}_unknown"] += 1
                if signal.lens == "delp":
                    verdict = direct_delp_opposed_heads_verdict(state, signal.records)
                    counts[f"delp_opposed_heads_{verdict}"] += 1
                    verdict = direct_delp_strict_exclusion_verdict(
                        state, signal.records
                    )
                    counts[f"delp_strict_exclusion_{verdict}"] += 1
                    if signal.kind == "undecided":
                        verdict = direct_delp_undecided_verdict(state, signal.records)
                        counts[f"delp_undecided_answer_{verdict}"] += 1
                if signal.lens == LENS_FALLACY:
                    verdict = direct_fallacy_author_verdict(
                        state, convergence.unit_id, signal.records
                    )
                    counts[f"fallacy_author_{verdict}"] += 1
    counts["present_unverified"] = len(sentences)
    counts["already_present"] = sum(sentence in narrative for sentence in sentences)
    counts["newly_inserted"] = len(sentences) - counts["already_present"]
    return counts


def map_quote_screen(state: Mapping[str, Any], report: str) -> Counter[str]:
    """Check map blockquotes against the recorded text, ignoring whitespace."""
    result: Counter[str] = Counter()
    document = state.get("raw_text")
    normalized = " ".join(document.split()) if isinstance(document, str) else None
    sections = re.findall(
        r"(?ms)^### Le document, mouvement par mouvement\s*\n(.*?)(?=^### |\Z)",
        report,
    )
    result["sections"] = len(sections)
    for section in sections:
        for quote in re.findall(r"(?m)^> « (.+?) »\s*$", section):
            result["said"] += 1
            verdict = (
                "unknown"
                if normalized is None
                else "true" if " ".join(quote.split()) in normalized else "false"
            )
            result[verdict] += 1
    return result


def map_heading_quote_screen(state: Mapping[str, Any], report: str) -> Counter[str]:
    """Check quoted movement starts, including grouped headings, against the text."""
    result: Counter[str] = Counter()
    document = state.get("raw_text")
    normalized = " ".join(document.split()) if isinstance(document, str) else None
    sections = re.findall(
        r"(?ms)^### Le document, mouvement par mouvement\s*\n(.*?)(?=^### |\Z)",
        report,
    )
    for section in sections:
        headings = re.findall(r"(?m)^\*\*\d+(?: à \d+)?\. (.*?)\*\*", section)
        for heading in headings:
            for quote in re.findall(r"« (.*?) \[…] »", heading):
                result["said"] += 1
                if normalized is None or not quote.strip():
                    result["unknown"] += 1
                else:
                    verdict = (
                        "true" if " ".join(quote.split()) in normalized else "false"
                    )
                    result[verdict] += 1
    return result


def map_movement_count_screen(state: Mapping[str, Any], report: str) -> Counter[str]:
    """Compare a printed map count with the separately recorded reading."""
    result: Counter[str] = Counter()
    numbers = re.findall(
        r"\*\*Ce que cette carte ne dit pas\.\*\* Le texte compte (\d+) mouvements\.",
        report,
    )
    reading = state.get("argument_map_reading")
    movements = reading.get("mouvements") if isinstance(reading, Mapping) else None
    for number in numbers:
        result["said"] += 1
        verdict = (
            "unknown"
            if not isinstance(movements, list)
            else "true" if int(number) == len(movements) else "false"
        )
        result[verdict] += 1
    return result


def map_unexamined_screen(state: Mapping[str, Any], report: str) -> Counter[str]:
    """Check printed unexamined movement numbers against recorded unit IDs."""
    result: Counter[str] = Counter()
    pattern = (
        r"\*\*Ce que cette carte ne dit pas\.\*\*[^\n]*?"
        r"Aucun passage n'a été examiné un par un pour les sophismes dans "
        r"(?:les mouvements |le mouvement )(\d+(?:, \d+)*)\."
    )
    matches = re.findall(pattern, report)
    reading = state.get("argument_map_reading")
    movements = reading.get("mouvements") if isinstance(reading, Mapping) else None
    coverage = state.get("analysis_coverage")
    phase = (
        coverage.get("fallacy_per_argument") if isinstance(coverage, Mapping) else None
    )
    ids = phase.get("unit_ids") if isinstance(phase, Mapping) else None
    provenance = state.get("argument_provenance")
    arguments = state.get("identified_arguments")
    valid = (
        isinstance(movements, list)
        and all(isinstance(m, Mapping) for m in movements)
        and isinstance(ids, list)
        and all(isinstance(x, str) for x in ids)
        and isinstance(provenance, Mapping)
        and isinstance(arguments, Mapping)
    )
    bounds: list[tuple[int, int]] = []
    examined: set[int] = set()
    if valid:
        assert isinstance(movements, list)
        assert isinstance(ids, list)
        assert isinstance(provenance, Mapping)
        assert isinstance(arguments, Mapping)
        last = -1
        for index, movement in enumerate(movements):
            start = movement.get("start")
            if start is None:
                continue
            if not isinstance(start, int) or isinstance(start, bool):
                valid = False
                break
            if start > last:
                bounds.append((index, start))
                last = start
        for unit, item in provenance.items():
            if not isinstance(item, Mapping):
                valid = False
                break
            offset = item.get("offset")
            if offset is None or unit not in ids:
                continue
            try:
                position = (
                    int(offset)
                    + len(str(item.get("source_quote") or arguments.get(unit) or ""))
                    // 2
                )
            except (TypeError, ValueError, OverflowError):
                valid = False
                break
            eligible = [index for index, start in bounds if start <= position]
            if eligible:
                examined.add(eligible[-1] + 1)
    for match in matches:
        result["said"] += 1
        if not valid:
            result["unknown"] += 1
        else:
            assert isinstance(movements, list)
            printed = {int(number) for number in match.split(", ")}
            expected = set(range(1, len(movements) + 1)) - examined
            result["true" if printed == expected else "false"] += 1
    return result


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("states", type=Path, help="directory of recorded states")
    parser.add_argument(
        "--reports", type=Path, help="directory of recorded judged texts"
    )
    args = parser.parse_args(argv)
    files = sorted(args.states.glob("state_full_*.json"))
    if not files:
        print("no states loaded; no measurement")
        return 2
    totals: Counter[str] = Counter()
    affected = 0
    for path in files:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ValueError("state is not an object")
        inner = raw.get("state")
        state = inner if isinstance(inner, dict) else raw
        report_text: str | None = None
        if args.reports is not None:
            report = args.reports / f"{path.stem.removeprefix('state_full_')}.txt"
            if report.is_file():
                totals["map_reports_read"] += 1
                text = report.read_text(encoding="utf-8")
                report_text = text
                totals.update(
                    {
                        f"map_quote_{key}": value
                        for key, value in map_quote_screen(state, text).items()
                    }
                )
                totals.update(
                    {
                        f"map_heading_quote_{key}": value
                        for key, value in map_heading_quote_screen(state, text).items()
                    }
                )
                totals.update(
                    {
                        f"map_movement_{key}": value
                        for key, value in map_movement_count_screen(state, text).items()
                    }
                )
                totals.update(
                    {
                        f"map_unexamined_{key}": value
                        for key, value in map_unexamined_screen(state, text).items()
                    }
                )
            else:
                totals["map_reports_missing"] += 1
        view = SimpleNamespace(**state)
        act2_evidence = build_act2_evidence(view)
        act3_evidence = build_act3_evidence(view)
        prompts = {
            "act2": build_act2_prompt(act2_evidence),
            "act3": build_act3_prompt(act3_evidence),
        }
        totals.update(
            writer_boundary_screen(act2_evidence, act3_evidence, prompts, state)
        )
        totals.update(
            {
                f"cross_passage_writer_{key}": value
                for key, value in cross_passage_writer_screen(
                    state, act2_evidence, prompts["act2"]
                ).items()
            }
        )
        totals.update(
            {
                f"quality_writer_{key}": value
                for key, value in quality_writer_screen(
                    state, act3_evidence, prompts["act3"], report_text
                ).items()
            }
        )
        totals.update(
            {
                f"appendix_arbitration_{key}": value
                for key, value in appendix_arbitration_screen(state).items()
            }
        )
        totals.update(
            {
                f"appendix_coverage_{key}": value
                for key, value in appendix_coverage_screen(state).items()
            }
        )
        totals.update(writer_source_presence_screen(state, prompts))
        totals.update(
            {
                f"selected_act3_reason_{key}": value
                for key, value in selected_act3_reasons_screen(
                    state, act3_evidence, prompts["act3"]
                ).items()
            }
        )
        totals.update(
            {
                f"selected_act2_reason_{key}": value
                for key, value in selected_act2_reasons_screen(
                    state, act2_evidence, prompts["act2"]
                ).items()
            }
        )
        totals.update(
            {
                f"selected_act2_{key}": value
                for key, value in selected_act2_objections_screen(
                    state, act2_evidence, prompts["act2"]
                ).items()
            }
        )
        selected = selected_act3_objections_screen(
            state, act3_evidence, prompts["act3"]
        )
        totals.update(
            {f"selected_act3_{key}": value for key, value in selected.items()}
        )
        counts = measure(state)
        totals.update(counts)
        totals.update(
            {f"coverage_ids_{k}": v for k, v in coverage_count_screen(state).items()}
        )
        totals.update(coverage_population_screen(state))
        totals.update({f"anchor_{k}": v for k, v in anchor_count_screen(state).items()})
        totals.update(
            {f"coverage_span_{k}": v for k, v in coverage_span_screen(state).items()}
        )
        totals.update(
            {
                f"arbitration_targets_{k}": v
                for k, v in arbitration_target_screen(state).items()
            }
        )
        totals.update(
            {
                f"arbitration_grounded_{k}": v
                for k, v in arbitration_grounded_screen(state).items()
            }
        )
        totals.update(
            {
                f"arbitration_partition_{k}": v
                for k, v in arbitration_partition_screen(state).items()
            }
        )
        totals.update(
            {
                f"direct_{k}": v
                for k, v in direct_convergence_screen(state, report_text).items()
            }
        )
        totals.update(
            {
                f"standalone_{k}": v
                for k, v in standalone_fallacy_span_screen(state).items()
            }
        )
        affected += bool(counts["false"])
    print(f"states={len(files)}")
    print(
        "writer.boundary: selected after document filtering; unresolved is not absence"
    )
    for key in sorted(totals):
        if key.startswith(
            (
                "act2_role_",
                "act3_structured_",
                "act2_global_",
                "act3_global_",
                "quality_writer_",
            )
        ):
            print(f"writer.boundary.{key}={totals[key]}")
    print(
        "writer.cross_passage "
        f"present={totals['cross_passage_writer_prompt_present']} "
        f"unresolved={totals['cross_passage_writer_prompt_unresolved']} "
        f"pairs={totals['cross_passage_writer_pairs']} "
        f"quote_true={totals['cross_passage_writer_quote_true']} "
        f"quote_false={totals['cross_passage_writer_quote_false']} "
        f"quote_unknown={totals['cross_passage_writer_quote_unknown']} "
        f"gap_true={totals['cross_passage_writer_gap_true']} "
        f"gap_false={totals['cross_passage_writer_gap_false']} "
        f"gap_unknown={totals['cross_passage_writer_gap_unknown']} "
        f"record_unknown={totals['cross_passage_writer_record_unknown']}"
    )
    for key in sorted(totals):
        if key.startswith(("appendix_arbitration_", "appendix_coverage_")):
            print(f"page.{key}={totals[key]}")
    print(
        "producer census follows: production alone does not establish writer or page reach"
    )
    print(
        "writer.selected_act2_reasons "
        f"selected={totals['selected_act2_reason_selected']} "
        f"whole_in_prompt={totals['selected_act2_reason_whole_in_prompt']} "
        f"different_or_absent={totals['selected_act2_reason_different_or_absent']} "
        f"empty_source={totals['selected_act2_reason_empty_source']} "
        f"unknown={totals['selected_act2_reason_unknown']}"
    )
    print(
        "writer.selected_act3_reasons "
        f"selected={totals['selected_act3_reason_selected']} "
        f"whole_in_prompt={totals['selected_act3_reason_whole_in_prompt']} "
        f"different_or_absent={totals['selected_act3_reason_different_or_absent']} "
        f"unknown={totals['selected_act3_reason_unknown']}"
    )
    for act in ("act2", "act3"):
        prefix = f"selected_{act}"
        print(
            f"writer.{prefix}_objections "
            f"selected={totals[f'{prefix}_selected']} "
            f"whole_in_prompt={totals[f'{prefix}_whole_in_prompt']} "
            f"not_whole_or_absent={totals[f'{prefix}_not_whole_or_absent']} "
            f"unknown={totals[f'{prefix}_unknown']}"
        )
    for act in ("act2", "act3"):
        for kind in ("reason", "objection"):
            prefix = f"{act}_{kind}"
            print(
                f"writer.record_presence.{act}.{kind} "
                f"candidates={totals[f'{prefix}_candidates']} "
                f"whole_present={totals[f'{prefix}_whole_present']} "
                f"not_found={totals[f'{prefix}_not_found']} "
                f"missing_records={totals[f'{kind}_missing_records']}"
            )
    if args.reports is not None:
        print(
            f"map.recorded_quotes sections={totals['map_quote_sections']} "
            f"said={totals['map_quote_said']} true={totals['map_quote_true']} "
            f"false={totals['map_quote_false']} unknown={totals['map_quote_unknown']}"
        )
        print(
            f"map.recorded_heading_quotes said={totals['map_heading_quote_said']} "
            f"true={totals['map_heading_quote_true']} false={totals['map_heading_quote_false']} "
            f"unknown={totals['map_heading_quote_unknown']}"
        )
        print(
            f"map.recorded_movement_count reports={totals['map_reports_read']} "
            f"missing_reports={totals['map_reports_missing']} "
            f"said={totals['map_movement_said']} true={totals['map_movement_true']} "
            f"false={totals['map_movement_false']} unknown={totals['map_movement_unknown']}"
        )
        print(
            f"map.recorded_unexamined said={totals['map_unexamined_said']} "
            f"true={totals['map_unexamined_true']} false={totals['map_unexamined_false']} "
            f"unknown={totals['map_unexamined_unknown']}"
        )
    print(
        f"arbitration.recorded_pair_targets pairs={totals['arbitration_targets_pairs']} "
        f"same={totals['arbitration_targets_same']} "
        f"different={totals['arbitration_targets_different']} "
        f"unknown={totals['arbitration_targets_unknown']}"
    )
    print(
        f"arbitration.recorded_pair_families pairs={totals['arbitration_targets_pairs']} "
        f"different={totals['arbitration_targets_families_different']} "
        f"same={totals['arbitration_targets_families_same']} "
        f"unknown={totals['arbitration_targets_families_unknown']}"
    )
    print(
        f"arbitration.recorded_grounded frames={totals['arbitration_grounded_frames']} "
        f"matches={totals['arbitration_grounded_matches']} "
        f"different={totals['arbitration_grounded_different']} "
        f"unknown={totals['arbitration_grounded_unknown']}"
    )
    print(
        f"arbitration.recorded_partition frames={totals['arbitration_partition_frames']} "
        f"matches={totals['arbitration_partition_matches']} "
        f"different={totals['arbitration_partition_different']} "
        f"unknown={totals['arbitration_partition_unknown']}"
    )
    print(
        f"unverified.arbitration full_bundles={totals['arbitration_full_bundles_unknown']} "
        f"decided_bundles={totals['arbitration_decided_bundles_unknown']}"
    )
    print(
        "arbitration.no_contest_recorded_graph "
        f"said={sum(totals[f'arbitration_empty_graph_{v}'] for v in ('true', 'false', 'unknown'))} "
        f"true={totals['arbitration_empty_graph_true']} "
        f"false={totals['arbitration_empty_graph_false']} "
        f"unknown={totals['arbitration_empty_graph_unknown']}"
    )
    print(
        f"coverage.recorded_spans said={totals['coverage_span_said']} "
        f"matches={totals['coverage_span_matches']} "
        f"different={totals['coverage_span_different']} "
        f"unknown={totals['coverage_span_unknown']} "
        f"unknown_unresolved={totals['coverage_span_unknown_unresolved']} "
        f"unknown_unpositioned={totals['coverage_span_unknown_unpositioned']}"
    )
    print(
        f"coverage.recorded_anchor_count said={totals['anchor_said']} "
        f"true={totals['anchor_true']} false={totals['anchor_false']} "
        f"unknown={totals['anchor_unknown']}"
    )
    print(
        f"coverage.recorded_selection_count said={totals['coverage_ids_said']} "
        f"true={totals['coverage_ids_true']} false={totals['coverage_ids_false']} "
        f"unknown={totals['coverage_ids_unknown']}"
    )
    for phase in (
        "synthesis_args",
        "synthesis_fallacies",
        "counter",
        "atms",
        "jtms",
        "debate",
        "governance",
        "governance_vote",
        "nl_to_logic",
        "quality",
        "stakes",
        "propositional_logic",
        "fol_reasoning",
        "af_family_frame",
        "fallacy_per_argument",
    ):
        print(
            f"coverage.population.{phase} said={totals[f'{phase}_said']} "
            f"matches={totals[f'{phase}_matches']} "
            f"different={totals[f'{phase}_different']} "
            f"unknown={totals[f'{phase}_unknown']}"
        )
    for phase in (*COVERAGE_PHASES, "other"):
        prefix = f"coverage_ids_phase_{phase}"
        print(
            f"coverage.selection.{phase} said={totals[f'{prefix}_said']} "
            f"true={totals[f'{prefix}_true']} false={totals[f'{prefix}_false']} "
            f"unknown={totals[f'{prefix}_unknown']}"
        )
    print(
        f"unverified.direct_convergence candidates={totals['direct_candidates']} "
        f"present={totals['direct_present_unverified']} "
        f"already_present={totals['direct_already_present']} "
        f"newly_inserted={totals['direct_newly_inserted']} "
        f"missing_narrative={totals['direct_missing_narrative']} "
        f"missing_sources={totals['direct_missing_sources']} "
        f"dung_unclassified={totals['direct_dung_unclassified']}"
    )
    if args.reports is not None:
        print(
            f"direct_convergence.recorded_report exact={totals['direct_page_present']} "
            f"unresolved={totals['direct_page_unresolved']} "
            f"reports_read={totals['map_reports_read']} missing={totals['map_reports_missing']}"
        )
    print(
        f"standalone_replay.fallacy_span said={totals['standalone_said']} "
        f"in_document={totals['standalone_in_document']} "
        f"not_in_document={totals['standalone_not_in_document']} "
        f"unknown={totals['standalone_unknown']} "
        f"withheld={totals['standalone_withheld']} "
        f"missing_records={totals['standalone_missing_records']}"
    )
    for template, falsifier in DIRECT_READING_FALSIFIERS.items():
        unknown = totals[f"direct_reading_{template}_unknown"]
        print(
            f"unverified.direct_reading.{template} "
            "source=lens_convergence.py::_reading "
            f"false_if={falsifier} said={unknown} true=0 false=0 unknown={unknown}"
        )
    print(
        "direct_convergence.anchor_document_presence "
        f"said={totals['direct_anchor_document_true'] + totals['direct_anchor_document_unknown']} "
        f"true={totals['direct_anchor_document_true']} false=0 "
        f"unknown={totals['direct_anchor_document_unknown']}"
    )
    print(
        "direct_convergence.bipolar_recorded_edge "
        f"true={totals['direct_bipolar_edge_true']} "
        f"false={totals['direct_bipolar_edge_false']} "
        f"unknown={totals['direct_bipolar_edge_unknown']}"
    )
    print(
        "direct_convergence.aspic_recorded_undercut_decision "
        f"true={totals['direct_aspic_decision_true']} "
        f"unknown={totals['direct_aspic_decision_unknown']}"
    )
    print(
        "direct_convergence.aspic_counter_join "
        f"true={totals['direct_aspic_counter_true']} "
        f"false={totals['direct_aspic_counter_false']} "
        f"unknown={totals['direct_aspic_counter_unknown']}"
    )
    print(
        "direct_convergence.delp_opposed_recorded_heads "
        f"true={totals['direct_delp_opposed_heads_true']} "
        f"unknown={totals['direct_delp_opposed_heads_unknown']}"
    )
    print(
        "direct_convergence.delp_strict_exclusion "
        f"true={totals['direct_delp_strict_exclusion_true']} "
        f"false={totals['direct_delp_strict_exclusion_false']} "
        f"unknown={totals['direct_delp_strict_exclusion_unknown']}"
    )
    print(
        "direct_convergence.delp_undecided_recorded_answer "
        f"true={totals['direct_delp_undecided_answer_true']} "
        f"unknown={totals['direct_delp_undecided_answer_unknown']}"
    )
    print(
        "direct_convergence.fallacy_explicit_author "
        f"true={totals['direct_fallacy_author_true']} "
        f"unknown={totals['direct_fallacy_author_unknown']}"
    )
    print(
        "specialist_roles.corroborant "
        f"said={totals['said']} false={totals['false']} "
        f"unknown={totals['unknown']} affected_states={affected}"
    )
    for template in (
        "dung_opposition",
        "tension",
        "quality_nondiscriminant",
        "PL_interpretation",
        "FOL_interpretation",
        "modal_interpretation",
        "unclassified_role",
        "global_convergence",
    ):
        print(
            f"unverified.{template} said={totals[f'{template}_unknown']} unknown={totals[f'{template}_unknown']}"
        )
    print(
        f"specialist_roles.tension_recorded_target said={totals['tension_unknown']} "
        f"true={totals['tension_target_true']} false={totals['tension_target_false']} "
        f"unknown={totals['tension_target_unknown']}"
    )
    print(
        f"dung.recorded_opposition said={totals['dung_opposition_unknown']} "
        f"true={totals['dung_opposition_edge_true']} false={totals['dung_opposition_edge_false']} "
        f"unknown={totals['dung_opposition_edge_unknown']} "
        f"unbalanced_quotes={totals['dung_unbalanced_quotes']}"
    )
    for component in (
        "global_fallacy",
        "global_quality",
        "global_counter",
        "global_dung",
    ):
        print(
            f"global_convergence.{component} said={totals[f'{component}_said']} "
            f"true={totals[f'{component}_true']} false={totals[f'{component}_false']} "
            f"unknown={totals[f'{component}_unknown']}"
        )
    print(
        f"global_convergence.counter_sample said={totals['global_counter_said']} "
        f"true={totals['global_counter_sample_true']} false={totals['global_counter_sample_false']} "
        f"unknown={totals['global_counter_sample_unknown']}"
    )
    print(
        f"global_convergence.quality_fraction said={totals['global_quality_said']} "
        f"true={totals['global_quality_fraction_true']} false={totals['global_quality_fraction_false']} "
        f"unknown={totals['global_quality_fraction_unknown']}"
    )
    print(
        f"screen.bipolar_cycles groups={totals['bipolar_cycle_groups']} "
        f"external_in={totals['bipolar_external_in']} "
        f"unreadable={totals['bipolar_cycle_unreadable']}"
    )
    print(
        f"screen.setaf_attacks total={totals['setaf_attacks']} "
        f"repeated={totals['setaf_repeated']} "
        f"states_with_repeated={totals['setaf_states_with_repeated']}"
    )
    print(
        f"structured.weighted.distribution said={totals['weighted_distribution_said']} "
        f"true={totals['weighted_distribution_true']} "
        f"false={totals['weighted_distribution_false']} "
        f"unknown={totals['weighted_distribution_unknown']}"
    )
    print(
        "unverified.setaf.collective "
        "source=act3_conclusion_plugin.py::_setaf_finding "
        "false_if=coalition_or_attack_missing_or_proper_subset_attacks_same_target "
        f"said={totals['structured_setaf_reasoning_unknown']} true=0 false=0 "
        f"unknown={totals['structured_setaf_reasoning_unknown']}"
    )
    print(
        f"structured.setaf.member_count said={totals['setaf_members_said']} "
        f"true={totals['setaf_members_true']} false={totals['setaf_members_false']} "
        f"unknown={totals['setaf_members_unknown']}"
    )
    print(
        f"structured.setaf.recorded_singletons said={totals['setaf_members_said']} "
        f"true={totals['setaf_singletons_true']} false={totals['setaf_singletons_false']} "
        f"unknown={totals['setaf_singletons_unknown']}"
    )
    print(
        f"structured.setaf.recorded_subsets said={totals['setaf_members_said']} "
        f"true={totals['setaf_subsets_true']} false={totals['setaf_subsets_false']} "
        f"unknown={totals['setaf_subsets_unknown']}"
    )
    aspic_falsifiers = {
        "attack_scopes": "scope_count_or_qualification_incorrect",
        "contested_sets": "listed_derivations_not_mutually_exclusive",
        "other": "not_classified_no_falsifier_established",
    }
    for template, falsifier in aspic_falsifiers.items():
        count = totals[f"aspic_template_{template}"]
        print(
            f"unverified.aspic.{template} source=act3_conclusion_plugin.py::_aspic_finding "
            f"false_if={falsifier} said={count} true=0 false=0 unknown={count}"
        )
    print(
        f"aspic.recorded_scopes said={totals['aspic_template_attack_scopes']} "
        f"true={totals['aspic_scope_true']} false={totals['aspic_scope_false']} "
        f"unknown={totals['aspic_scope_unknown']}"
    )
    bipolar_falsifiers = {
        "cycle": "named_support_cycle_or_named_external_support_incorrect",
        "multi_dependent": "none_of_listed_arguments_relies_on_named_passage_or_player_incorrect",
        "pairs": "named_support_relation_incorrect",
        "other": "not_classified_no_falsifier_established",
    }
    for template, falsifier in bipolar_falsifiers.items():
        count = totals[f"bipolar_template_{template}"]
        print(
            f"unverified.bipolar.{template} source=act3_conclusion_plugin.py::_bipolar_finding "
            f"false_if={falsifier} said={count} true=0 false=0 unknown={count}"
        )
    print(
        f"bipolar.recorded_pairs said={totals['bipolar_template_pairs']} "
        f"true={totals['bipolar_pairs_true']} false={totals['bipolar_pairs_false']} "
        f"unknown={totals['bipolar_pairs_unknown']}"
    )
    print(
        f"bipolar.recorded_multi said={totals['bipolar_template_multi_dependent']} "
        f"true={totals['bipolar_multi_true']} false={totals['bipolar_multi_false']} "
        f"unknown={totals['bipolar_multi_unknown']}"
    )
    print(
        f"delp.recorded_rule_lines said={totals['delp_lines_said']} "
        f"true={totals['delp_lines_true']} false={totals['delp_lines_false']} "
        f"unknown={totals['delp_lines_unknown']}"
    )
    print(
        f"delp.recorded_sources said={totals['delp_lines_said']} "
        f"true={totals['delp_sources_true']} false={totals['delp_sources_false']} "
        f"unknown={totals['delp_sources_unknown']}"
    )
    print(
        f"delp.recorded_text_coverage said={totals['delp_lines_said']} "
        f"true={totals['delp_coverage_true']} false={totals['delp_coverage_false']} "
        f"unknown={totals['delp_coverage_unknown']}"
    )
    print(
        f"delp.recorded_strict_coverage said={totals['delp_lines_said']} "
        f"true={totals['delp_strict_coverage_true']} false={totals['delp_strict_coverage_false']} "
        f"unknown={totals['delp_strict_coverage_unknown']}"
    )
    print(
        f"delp.recorded_named_answers said={totals['delp_answers_said']} "
        f"true={totals['delp_answers_true']} false={totals['delp_answers_false']} "
        f"unknown={totals['delp_answers_unknown']}"
    )
    print(
        f"delp.named_strict_exclusion said={totals['delp_answers_said']} "
        f"true={totals['delp_strict_exclusion_true']} "
        f"false={totals['delp_strict_exclusion_false']} "
        f"unknown={totals['delp_strict_exclusion_unknown']}"
    )
    for capability in (*STRUCTURED_CAPABILITIES, "other"):
        count = totals[f"structured_{capability}_unknown"]
        print(f"unverified.structured.{capability} said={count} unknown={count}")
    print(
        f"specialist_roles.quality_population said={totals['quality_population_said']} "
        f"true={totals['quality_population_true']} false={totals['quality_population_false']} "
        f"unknown={totals['quality_population_unknown']}"
    )
    print(
        f"specialist_roles.dung_extension said={totals['dung_extension_said']} "
        f"true={totals['dung_extension_true']} false={totals['dung_extension_false']} "
        f"unknown={totals['dung_extension_unknown']}"
    )
    for kind in ("corroborant", "contradictoire"):
        prefix = f"{kind}_percentage"
        print(
            f"specialist_roles.{prefix} "
            f"said={totals[f'{prefix}_said']} true={totals[f'{prefix}_true']} "
            f"false={totals[f'{prefix}_false']} unknown={totals[f'{prefix}_unknown']}"
        )
    for axis in ("PL", "FOL", "modal"):
        print(
            f"specialist_roles.{axis}.recorded_count "
            f"said={totals[f'{axis}_said']} true={totals[f'{axis}_true']} "
            f"false={totals[f'{axis}_false']} unknown={totals[f'{axis}_unknown']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
