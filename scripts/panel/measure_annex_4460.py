#!/usr/bin/env python3
"""Compare annexes to the pre-#4460 renderer; print aggregate counts only.

Run from the checkout root with isolated Python and a directory of saved state
JSON files: python -I scripts/panel/measure_annex_4460.py <states-directory>.
The state directory may contain sensitive text; no state content is printed.
The baseline commit must be present in the local Git object database.
"""

import collections
import contextlib
import html
import hashlib
import json
import os
import pathlib
import re
import subprocess
import sys
import types
from types import SimpleNamespace

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from argumentation_analysis.reporting.restitution import (
    appendix as current,
)  # noqa: E402
from argumentation_analysis.reporting.restitution import (  # noqa: E402
    act1_framing_plugin,
    act2_narrative_plugin,
    act3_conclusion_plugin,
)
from argumentation_analysis.reporting.restitution import (
    native_dung as native,
)  # noqa: E402
from argumentation_analysis.reporting.restitution.act1_vote_setting import (  # noqa: E402
    ACT1_VOTE_APPENDIX_ENV,
)
from argumentation_analysis.reporting.restitution.state_adapter import (  # noqa: E402
    state_to_appendix_mapping,
)
from argumentation_analysis.reporting.restitution.strategic_vote_appendix import (  # noqa: E402
    _LABELS,
    strategic_vote_section,
)
from argumentation_analysis.utils import taxonomy_loader  # noqa: E402

BASELINE = "0ec0abd7a"
PACKAGE = "argumentation_analysis.reporting.restitution."


def baseline_module(name):
    path = f"argumentation_analysis/reporting/restitution/{name}.py"
    source = subprocess.check_output(
        ["git", "-C", str(ROOT), "show", f"{BASELINE}:{path}"]
    ).decode("utf-8")
    module = types.ModuleType(PACKAGE + "_baseline_" + name)
    module.__package__ = PACKAGE[:-1]
    exec(compile(source, path, "exec"), module.__dict__)
    return module


@contextlib.contextmanager
def baseline_bindings(old_native, old_appendix):
    """Temporarily use the baseline modules, including direct imported functions."""
    changed = []
    replacements = ((native, old_native), (current, old_appendix))
    for module_name, module in list(sys.modules.items()):
        if not module_name.startswith(PACKAGE) or module is None:
            continue
        for key, value in list(vars(module).items()):
            for new, old in replacements:
                if getattr(value, "__module__", None) == new.__name__ and hasattr(
                    old, key
                ):
                    changed.append((module, key, value))
                    setattr(module, key, getattr(old, key))
                    break
    saved = {PACKAGE + "native_dung": native, PACKAGE + "appendix": current}
    sys.modules[PACKAGE + "native_dung"] = old_native
    sys.modules[PACKAGE + "appendix"] = old_appendix
    try:
        yield
    finally:
        sys.modules.update(saved)
        for module, key, value in reversed(changed):
            setattr(module, key, value)


def writer_prompts(state):
    prompts = []
    for n, module in enumerate(
        (act1_framing_plugin, act2_narrative_plugin, act3_conclusion_plugin), 1
    ):
        evidence = getattr(module, f"build_act{n}_evidence")(state)
        prompts.append(getattr(module, f"build_act{n}_prompt")(evidence))
    return prompts


def vote_value_coverage(vote):
    """Check leaf presence, not multiplicity or each leaf's association."""
    text = "\n".join(strategic_vote_section(vote))
    game = vote.get("game")
    options = game.get("options", []) if isinstance(game, dict) else []
    options = options if isinstance(options, list) else []
    translations = {
        "ok": "calcul effectué",
        "ok_completed": "calcul effectué avec classements complétés",
        "insufficient_profile": "profil insuffisant",
        "no_condorcet_winner": "pas de vainqueur Condorcet",
        "no_borda_winner": "pas de vainqueur Borda",
        "capped": "limite atteinte",
        "entry": "à l'entrée",
        "pair_search": "pendant la recherche de paires",
        "governance.social_choice.condorcet_winner": "règle de Condorcet",
        "governance.social_choice.borda_winner": "règle de Borda",
    }
    counts = collections.Counter()
    for number, option_value in enumerate(options, 1):
        value = html.escape(str(option_value)).replace("|", "&#124;").replace("\n", " ")
        expected = f"| option {number} | {value} |"
        counts["vote_option_rows_checked"] += 1
        counts["missing_vote_option_rows"] += expected not in text.splitlines()

    def visit(value, field="", in_options=False):
        if isinstance(value, dict):
            for k, v in value.items():
                if field in {
                    "preferences",
                    "ballot_matches",
                    "unmatched",
                    "completed",
                    "ballots",
                }:
                    counts["vote_player_names_checked"] += 1
                    label = (
                        html.escape(str(k)).replace("|", "&#124;").replace("\n", " ")
                    )
                    counts["missing_vote_player_names"] += label not in text
                    visit(v)
                else:
                    counts["vote_schema_keys_checked"] += 1
                    counts["unknown_vote_schema_keys"] += str(k) not in _LABELS
                    visit(v, str(k), field == "game" and k == "options")
        elif isinstance(value, list):
            for item in value:
                visit(item, field, in_options)
        else:
            counts["vote_values_checked"] += 1
            if value is None:
                rendered = "non enregistré"
            elif isinstance(value, bool):
                rendered = "oui" if value else "non"
            elif isinstance(value, str) and field in {"status", "engine", "cut"}:
                rendered = translations.get(value, value)
            elif (
                isinstance(value, str)
                and not in_options
                and field not in {"player", "players"}
                and value in options
            ):
                rendered = f"option {options.index(value) + 1}"
            else:
                rendered = str(value)
            rendered = html.escape(rendered).replace("|", "&#124;").replace("\n", " ")
            counts["missing_vote_values"] += rendered not in text

    visit(vote)

    # Compare multiplicities of scalar field/value associations. This does not
    # establish the enclosing record: dedicated move controls below do that.
    associations = collections.Counter()

    def scalar_fields(value, field=""):
        if isinstance(value, dict):
            for key, item in value.items():
                if isinstance(item, (dict, list)):
                    scalar_fields(item, str(key))
                elif field in {"completed", "unmatched", "ballots"}:
                    continue
                elif key in _LABELS:
                    if item is None:
                        rendered = "non enregistré"
                    elif isinstance(item, bool):
                        rendered = "oui" if item else "non"
                    elif isinstance(item, str) and key in {"status", "engine", "cut"}:
                        rendered = translations.get(item, item)
                    elif (
                        isinstance(item, str)
                        and key not in {"player", "players"}
                        and item in options
                    ):
                        rendered = f"option {options.index(item) + 1}"
                    else:
                        rendered = str(item)
                    label = (
                        html.escape(_LABELS[key])
                        .replace("|", "&#124;")
                        .replace("\n", " ")
                    )
                    rendered = (
                        html.escape(rendered).replace("|", "&#124;").replace("\n", " ")
                    )
                    associations[f"{label} : {rendered}"] += 1
        elif isinstance(value, list):
            for item in value:
                scalar_fields(item)

    if isinstance(game, dict):
        scalar_fields(game)
    for association, expected in associations.items():
        counts["vote_scalar_associations_checked"] += expected
        actual = len(re.findall(re.escape(association) + r"(?=;|\)|\.|\n|$)", text))
        counts["missing_vote_scalar_associations"] += max(0, expected - actual)

    # Check lists of scalar values as ordered field/value associations too.
    # Options have their own numbered table, and nested records are checked below.
    list_associations = collections.Counter()

    def list_fields(value, field=""):
        if isinstance(value, dict):
            for key, item in value.items():
                if (
                    field not in {"completed", "unmatched", "ballots"}
                    and key != "options"
                    and key in _LABELS
                    and isinstance(item, list)
                    and all(not isinstance(v, (dict, list)) for v in item)
                ):
                    parts = []
                    for v in item:
                        if v is None:
                            rendered = "non enregistré"
                        elif isinstance(v, bool):
                            rendered = "oui" if v else "non"
                        elif (
                            isinstance(v, str)
                            and key not in {"player", "players"}
                            and v in options
                        ):
                            rendered = f"option {options.index(v) + 1}"
                        else:
                            rendered = str(v)
                        parts.append(
                            html.escape(rendered)
                            .replace("|", "&#124;")
                            .replace("\n", " ")
                        )
                    list_associations[
                        f"{_LABELS[key]} : " + (" ; ".join(parts) or "aucun")
                    ] += 1
                elif isinstance(item, (dict, list)):
                    list_fields(item, str(key))
        elif isinstance(value, list):
            for item in value:
                list_fields(item, field)

    if isinstance(game, dict):
        list_fields(game)
    for association, expected in list_associations.items():
        counts["vote_list_associations_checked"] += expected
        actual = len(re.findall(re.escape(association) + r"(?=;|\)|\.|\n|$)", text))
        counts["missing_vote_list_associations"] += max(0, expected - actual)

    # Independently check complete Borda move records, not just their leaves.
    # The producer's documented schemas use positional players/ballots.
    def escape(value):
        return html.escape(str(value)).replace("|", "&#124;").replace("\n", " ")

    def option(value):
        return (
            f"option {options.index(value) + 1}" if value in options else escape(value)
        )

    preferences = vote.get("preferences")
    matches = vote.get("ballot_matches")
    if isinstance(preferences, dict) and isinstance(matches, dict):
        for player in dict.fromkeys([*preferences, *matches]):
            counts["vote_participant_rows_seen"] += 1
            pref, match = preferences.get(player), matches.get(player)
            if not isinstance(pref, list) or not isinstance(match, list):
                continue
            if not all(
                isinstance(item, dict) and set(item) == {"declared", "matched_option"}
                for item in match
            ):
                continue
            pref_text = " ; ".join(option(v) for v in pref) or "aucun"
            entries = []
            matching = 0
            for item in match:
                if (
                    item["matched_option"] is not None
                    and item["declared"] == item["matched_option"]
                ):
                    matching += 1
                    continue
                declared = option(item["declared"])
                matched = (
                    "non enregistré"
                    if item["matched_option"] is None
                    else option(item["matched_option"])
                )
                entries.append(
                    f"(entrée déclarée : {declared}; option correspondante : {matched})"
                )
            parts = (
                [f"{matching} correspondance(s) identique(s)"] if matching else []
            ) + entries
            match_text = " ; ".join(parts) or "aucune correspondance enregistrée"
            expected = f"| {escape(player)} | {pref_text} | {match_text} |"
            counts["vote_participant_rows_checked"] += 1
            counts["missing_vote_participant_rows"] += expected not in text

    if isinstance(game, dict):
        for field in ("completed", "unmatched"):
            entries = game.get(field)
            if not isinstance(entries, dict):
                continue
            for player, values in entries.items():
                counts["vote_completion_rows_seen"] += 1
                if not isinstance(values, list) or not all(
                    isinstance(v, str) for v in values
                ):
                    continue
                expected = f"{escape(player)} : " + (
                    " ; ".join(option(v) for v in values) or "aucun"
                )
                counts["vote_completion_rows_checked"] += 1
                counts["missing_vote_completion_rows"] += expected not in text
        for entry in game.get("single_player", []):
            counts["condorcet_moves_seen"] += 1
            if not isinstance(entry, dict) or set(entry) != {
                "player",
                "reports",
                "winner",
            }:
                continue
            expected = (
                f"(participant : {escape(entry['player'])}; "
                f"option déclarée : {option(entry['reports'])}; "
                f"option retenue : {option(entry['winner'])})"
            )
            counts["condorcet_moves_checked"] += 1
            counts["missing_condorcet_moves"] += expected not in text
        for entry in game.get("coalitions", []):
            counts["condorcet_coalitions_seen"] += 1
            if (
                not isinstance(entry, dict)
                or set(entry) != {"players", "report", "winner"}
                or not isinstance(entry["players"], list)
            ):
                continue
            expected = (
                "(participants : "
                + " ; ".join(escape(p) for p in entry["players"])
                + f"; option déclarée : {option(entry['report'])}; "
                + f"option retenue : {option(entry['winner'])})"
            )
            counts["condorcet_coalitions_checked"] += 1
            counts["missing_condorcet_coalitions"] += expected not in text

    borda = game.get("borda") if isinstance(game, dict) else None
    if isinstance(borda, dict):
        for entry in borda.get("single_player", []):
            counts["borda_moves_seen"] += 1
            if not isinstance(entry, dict) or set(entry) != {
                "player",
                "ballot",
                "winner",
            }:
                continue
            if not isinstance(entry["ballot"], list):
                continue
            expected = (
                f"(participant : {escape(entry['player'])}; bulletin : "
                + " ; ".join(option(v) for v in entry["ballot"])
                + f"; option retenue : {option(entry['winner'])})"
            )
            counts["borda_moves_checked"] += 1
            counts["missing_borda_moves"] += expected not in text
        for entry in borda.get("coalitions", []):
            counts["borda_coalitions_seen"] += 1
            if not isinstance(entry, dict) or set(entry) != {
                "players",
                "ballots",
                "winner",
            }:
                continue
            players, ballots = entry["players"], entry["ballots"]
            if (
                not isinstance(players, list)
                or not isinstance(ballots, list)
                or not all(isinstance(b, list) for b in ballots)
            ):
                continue
            ballot_text = " ; ".join(
                "(" + " ; ".join(option(v) for v in ballot) + ")" for ballot in ballots
            )
            expected = (
                "(participants : "
                + " ; ".join(escape(p) for p in players)
                + "; bulletins : "
                + ballot_text
                + f"; option retenue : {option(entry['winner'])})"
            )
            counts["borda_coalitions_checked"] += 1
            counts["missing_borda_coalitions"] += expected not in text
    return counts


def definition_associations(note, headings):
    """Collect per-passage definition markers without disclosing their source."""
    found = set()
    for line in note.splitlines():
        for heading in headings:
            if line.startswith("  • " + heading + " : "):
                for token in re.findall(r"ZZDEF[0-9a-f]{64}ZZ", line):
                    found.add((heading, token))
                break
    return found


def multi_extension_coverage(state, rendered):
    """Check every numbered alternative and legend against its source frame."""
    from argumentation_analysis.reporting.restitution.cited_units import (
        truncate_at_boundary,
    )
    from argumentation_analysis.reporting.restitution.dung_reader import appendix_ref

    counts = collections.Counter()
    sections = re.split(r"(?=^#### )", rendered, flags=re.M)
    frames = state.get("dung_frameworks") or {}
    arguments = state.get("identified_arguments") or {}
    # The current renderer shares one legend across frames. Reconstruct its
    # numbering from recorded frame order, then check the legend itself below.
    labels = {}
    for frame in frames.values():
        if not isinstance(frame, dict) or not str(frame.get("name", "")).startswith(
            "verification_"
        ):
            continue
        for member in frame.get("arguments") or []:
            labels.setdefault(str(member), len(labels) + 1)
        for edge in frame.get("attacks") or []:
            if isinstance(edge, (list, tuple)):
                for member in edge[:2]:
                    labels.setdefault(str(member), len(labels) + 1)
        for member in sorted(
            native.decode_accepted_members(frame.get("extensions")) or [], key=str
        ):
            labels.setdefault(str(member), len(labels) + 1)
    for fw in frames.values():
        if not isinstance(fw, dict) or not str(fw.get("name", "")).startswith(
            "verification_"
        ):
            continue
        ext = fw.get("extensions")
        if isinstance(ext, dict):
            ext = ext.get("extensions")
        if (
            not isinstance(ext, list)
            or not ext
            or not all(
                isinstance(item, list) and all(isinstance(x, str) for x in item)
                for item in ext
            )
        ):
            continue
        alternatives = {tuple(sorted(set(item))) for item in ext}
        if len(alternatives) < 2:
            continue
        counts["multi_extension_frames_seen"] += 1
        ref = appendix_ref(native.native_semantics_label(fw))
        candidates = [
            s for s in sections if s.startswith("#### ") and ref in s.splitlines()[0]
        ]
        if len(candidates) != 1:
            counts["multi_extension_mismatches"] += 1
            continue
        section = candidates[0]
        members = sorted({member for alt in alternatives for member in alt})
        if any(member not in labels for member in members):
            counts["multi_extension_mismatches"] += 1
            continue
        expected = {
            "  - passages " + (", ".join(str(labels[m]) for m in alt) or "aucun")
            for alt in alternatives
        }
        actual = {
            line for line in section.splitlines() if line.startswith("  - passages ")
        }
        valid = expected == actual
        for member in members:
            raw = arguments.get(member)
            text = raw.get("text") if isinstance(raw, dict) else raw
            if isinstance(text, str) and text.strip():
                words = (
                    "« "
                    + html.escape(truncate_at_boundary(" ".join(text.split()), 120))
                    + " »"
                )
                valid = valid and f"- passage {labels[member]} : {words}" in rendered
        counts["multi_extension_frames_checked"] += 1
        counts["multi_extension_mismatches"] += not valid
    return counts


def compare(states_dir):
    old_native = baseline_module("native_dung")
    old = baseline_module("appendix")
    totals = collections.Counter()
    paths = sorted(pathlib.Path(states_dir).glob("*.json"))
    if not paths:
        raise ValueError("No state JSON files found")
    os.environ[ACT1_VOTE_APPENDIX_ENV] = "on"
    head = subprocess.check_output(
        ["git", "-C", str(ROOT), "rev-parse", "HEAD"], text=True
    ).strip()
    dirty = bool(
        subprocess.check_output(
            ["git", "-C", str(ROOT), "status", "--porcelain"], text=True
        ).strip()
    )
    print(
        json.dumps(
            {
                "baseline": BASELINE,
                "head": head,
                "dirty": dirty,
                "state_order": "sorted filenames, not panel order",
                "model_calls": 0,
            }
        )
    )
    for path in paths:
        raw_state = json.loads(path.read_text(encoding="utf-8"))
        state = state_to_appendix_mapping(raw_state)
        vote = state.get("strategic_vote")
        if isinstance(vote, dict) and vote:
            totals.update(vote_value_coverage(current._strip_nested_leak_keys(vote)))
        with baseline_bindings(old_native, old):
            old_prompts = writer_prompts(raw_state)
        new_prompts = writer_prompts(raw_state)
        totals["writer_prompts_compared"] += len(new_prompts)
        totals["writer_prompt_differences"] += sum(
            a != b for a, b in zip(old_prompts, new_prompts)
        )
        sys.modules[PACKAGE + "native_dung"] = old_native
        try:
            before = old.render_appendix(state)
        finally:
            sys.modules[PACKAGE + "native_dung"] = native
        after = current.render_appendix(state)
        totals.update(multi_extension_coverage(state, after))
        view = SimpleNamespace(**state)
        totals["states"] += 1
        totals["writer_arbitration_differences"] += sum(
            old_native.arbitration_note(view, decided_only=mode)
            != native.arbitration_note(view, decided_only=mode)
            for mode in (False, True)
        )
        # Resolve the old renderer's synthetic unit labels to their recorded
        # passages for association comparison only; the size baseline is untouched.
        old_state = dict(state)
        old_arguments = dict(state.get("identified_arguments") or {})
        for unit, words in (state.get("arbitration_passages") or {}).items():
            old_arguments.setdefault(unit, words)
        old_state["identified_arguments"] = old_arguments
        old_view = SimpleNamespace(**old_state)
        # Stub definitions identically so pair/outcome associations can be
        # compared without parsing arbitrary parenthesized definitions.
        original_definition = taxonomy_loader.taxonomy_definition
        original_choices = taxonomy_loader.taxonomy_definition_choices
        taxonomy_loader.taxonomy_definition = lambda *args: ""
        taxonomy_loader.taxonomy_definition_choices = lambda *args: []
        try:
            old_note = old_native.arbitration_note(old_view, appendix=True)
            new_note = native.arbitration_note(view, appendix=True)
        finally:
            taxonomy_loader.taxonomy_definition = original_definition
            taxonomy_loader.taxonomy_definition_choices = original_choices
        headings = [
            line[4:].split(" : lectures : ", 1)[0]
            for line in new_note.splitlines()
            if line.startswith("  • ") and " : lectures : " in line
        ]
        totals["old_noncontest_bullets"] += sum(
            line.startswith("  • ") and "se contestent sur la même unité" not in line
            for line in old_note.splitlines()
        )
        old_pairs = collections.Counter()
        for line in old_note.splitlines():
            if "se contestent sur la même unité" not in line:
                continue
            for heading in headings:
                lead = "  • " + heading + " : "
                if line.startswith(lead):
                    detail = line[len(lead) :].replace(" (définition indisponible)", "")
                    old_pairs[(heading, detail)] += 1
                    break
            else:
                totals["unmatched_old_pair_lines"] += 1
        new_pairs = collections.Counter()
        heading = None
        for line in new_note.splitlines():
            if line.startswith("  • ") and " : lectures : " in line:
                heading = line[4:].split(" : lectures : ", 1)[0]
            elif line.startswith("    - ") and heading is not None:
                new_pairs[(heading, line[6:])] += 1
        totals["pair_association_differences"] += sum((old_pairs - new_pairs).values())
        totals["pair_association_differences"] += sum((new_pairs - old_pairs).values())
        totals["old_pairs"] += sum(old_pairs.values())
        totals["new_pairs"] += sum(new_pairs.values())
        totals["new_passage_headings"] += len(headings)
        totals["duplicate_passage_headings"] += len(headings) - len(set(headings))

        # Give each (name, taxonomy path) a stable synthetic definition and
        # compare the per-passage sets, independently of actual definition text.
        def marker(name, path=None):
            value = json.dumps([name, path], ensure_ascii=True).encode("utf-8")
            return "ZZDEF" + hashlib.sha256(value).hexdigest() + "ZZ"

        taxonomy_loader.taxonomy_definition = marker
        taxonomy_loader.taxonomy_definition_choices = lambda *args: []
        try:
            old_definition_note = old_native.arbitration_note(old_view, appendix=True)
            new_definition_note = native.arbitration_note(view, appendix=True)
            old_definitions = definition_associations(old_definition_note, headings)
            new_definitions = definition_associations(new_definition_note, headings)
            totals["new_definition_occurrences"] += len(
                re.findall(r"ZZDEF[0-9a-f]{64}ZZ", new_definition_note)
            )
        finally:
            taxonomy_loader.taxonomy_definition = original_definition
            taxonomy_loader.taxonomy_definition_choices = original_choices
        totals["old_passage_definitions"] += len(old_definitions)
        totals["new_passage_definitions"] += len(new_definitions)
        totals["definition_association_differences"] += len(
            old_definitions.symmetric_difference(new_definitions)
        )
        totals["old_characters"] += len(before)
        totals["new_characters"] += len(after)
        totals["old_dung_sections"] += len(
            re.findall(r"^#### Annexe Dung\[", before, re.M)
        )
        totals["new_dung_sections"] += len(
            re.findall(r"^#### Annexe Dung\[", after, re.M)
        )
        for label, rendered in (
            ("old_dung_machine_ids", before),
            ("dung_machine_ids", after),
        ):
            for section in re.split(r"(?=^#{3,4} )", rendered, flags=re.M):
                if section.startswith("#### Annexe Dung["):
                    totals[label] += len(re.findall(r"\barg_\d+\b", section))
        old_refs = set(re.findall(r"Annexe Dung\[[^\]\n]+\]", before))
        new_refs = set(re.findall(r"Annexe Dung\[[^\]\n]+\]", after))
        totals["missing_dung_refs"] += len(old_refs - new_refs)
        print(
            json.dumps(
                {
                    "state_index": totals["states"],
                    "old_characters": len(before),
                    "new_characters": len(after),
                }
            )
        )
    print(json.dumps({"baseline": BASELINE, "aggregate": dict(totals)}, sort_keys=True))


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(
            "usage: python -I scripts/panel/measure_annex_4460.py <states-directory>"
        )
    compare(sys.argv[1])
