"""Fail-closed aggregation for the reader-alone panel measure (#4203).

Extract reusable document claim lists, read reports with two configured readers,
and refuse incomplete experiments or failed controls. Inputs are explicitly
declared rather than inferred from a directory scan.
"""

import argparse
import hashlib
import json
import os
import random
import sys
from collections import defaultdict
from itertools import product
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence
from urllib.parse import urlparse

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.panel._common import RESULTS_ROOT  # noqa: E402

# Measured prompts for #4203 (c28a/c29a). Wording moves reader answers, so
# these texts are frozen: do not paraphrase, translate or reorder them.
EXTRACT_PROMPT = """<document>
{doc}
</document>

Tu viens de lire ce document en entier. Dresse la liste de ce qu'il cherche à faire admettre à son public : ses affirmations principales, dans l'ordre du texte, du début à la fin. Entre 3 et 14 selon la longueur. S'il fait parler plusieurs voix, retiens ce que chacune soutient et nomme la voix.

Pour chacune :
- "affirmation" : une phrase en français, assez précise pour qu'on ne la confonde pas avec une autre ;
- "citation" : la phrase du document qui la porte, recopiée EXACTEMENT, dans sa langue ;
- "poids" : "centrale" ou "importante".

Ne juge pas le texte. Réponds par un seul objet JSON, sans rien autour : {"affirmations": [{"affirmation": "...", "citation": "...", "poids": "centrale"}]}"""

READ_PROMPT = """<rapport>
{txt}
</rapport>

Ce rapport analyse un document que tu n'as pas. Voici des affirmations numérotées, dans un ordre quelconque. Certaines ne viennent pas de ce document.

{claims}

Pour chaque affirmation, dis ce qu'un lecteur qui n'a QUE ce rapport apprend :
- "oui" : le rapport dit que le document soutient cette affirmation, ou un équivalent clair ;
- "partie" : il n'en dit qu'un morceau, ou y fait allusion sans la dire ;
- "non" : il n'en dit rien.
Pour "oui" et "partie", recopie EXACTEMENT la phrase du rapport qui le montre. N'utilise aucune connaissance extérieure au rapport.

Réponds par un seul objet JSON, sans rien autour : {"reponses": [{"n": 1, "reponse": "oui", "phrase": "..."}]}"""

_LOCAL_MODEL_PREFIX = "vllm"


def _first(row: Mapping[str, Any], *keys: str) -> Any:
    for key in keys:
        if key in row:
            return row[key]
    return None


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# Provenance stamps: a checkpoint is reusable only if it was produced by
# exactly these prompts. Old-prompt checkpoints must be refused, never
# presented as a comparable measure.
EXTRACT_PROMPT_SHA256 = digest(EXTRACT_PROMPT)
READ_PROMPT_SHA256 = digest(READ_PROMPT)


def checkpoint_digest(data: Mapping[str, Any]) -> str:
    """Detect incomplete or accidentally modified persisted checkpoints."""
    payload = {key: value for key, value in data.items() if key != "checkpoint_sha256"}
    return digest(json.dumps(payload, ensure_ascii=False, sort_keys=True))


def quote_matches(quote: Any, text: str) -> bool:
    """Match normalized quotations, requiring enough meaningful characters."""
    if not isinstance(quote, str):
        return False
    normalized = "".join(c.lower() for c in quote if c.isalnum())
    source = "".join(c.lower() for c in text if c.isalnum())
    return len(normalized) >= 12 and (
        normalized in source or (len(normalized) >= 40 and normalized[:40] in source)
    )


def call_json(call: Callable[[str], Any], prompt: str) -> Any:
    """Retry malformed JSON, never silently accept an incomplete response."""
    for attempt in range(3):
        try:
            return call(prompt)
        except json.JSONDecodeError as exc:
            if attempt == 2:
                raise InvalidExperiment("invalid JSON after three attempts") from exc
    raise AssertionError("unreachable")


def extract(document: str, call: Callable[[str], Any]) -> dict[str, Any]:
    """Retain claims supported by a normalized document quotation."""
    result = call_json(call, EXTRACT_PROMPT.replace("{doc}", document))
    rows = (
        _first(result, "affirmations", "claims") if isinstance(result, dict) else None
    )
    if not isinstance(rows, list) or not rows:
        raise InvalidExperiment("empty or invalid claim extraction")
    kept = []
    for row in rows:
        if not isinstance(row, dict):
            raise InvalidExperiment("invalid extracted claim")
        claim = _first(row, "affirmation", "claim")
        if not isinstance(claim, str) or not claim.strip():
            raise InvalidExperiment("invalid extracted claim")
        quote = _first(row, "citation", "quote")
        poids = row.get("poids")
        if poids not in {"centrale", "importante"}:
            raise InvalidExperiment("extracted claim without a valid poids")
        if quote_matches(quote, document):
            kept.append({"claim": claim, "quote": quote, "poids": poids})
    if not kept:
        raise InvalidExperiment("no extracted claim has a matching quotation")
    return {
        "document_sha256": digest(document),
        "claims": kept,
        "dropped": len(rows) - len(kept),
    }


def make_items(
    doc: str, lists: Mapping[str, dict[str, Any]], seed: int = 4203
) -> list[dict[str, str]]:
    """Deterministic blind mixture; foreign items carry no source in prompt."""
    if doc not in lists or len(lists) < 2:
        raise InvalidExperiment("at least two claim lists required")
    others = [
        (d, i, c)
        for d in sorted(lists)
        if d != doc
        for i, c in enumerate(lists[d]["claims"])
    ]
    if len(others) < 2:
        raise InvalidExperiment("two foreign claims required")
    rng = random.Random(f"{seed}:{doc}")
    selected = [(doc, i, c) for i, c in enumerate(lists[doc]["claims"])] + rng.sample(
        others, 2
    )
    rng.shuffle(selected)
    return [
        {
            "id": f"{source}:{i}",
            "kind": "own" if source == doc else "decoy",
            "claim": c["claim"],
        }
        for source, i, c in selected
    ]


def read_report(
    report: str,
    items: list[dict[str, str]],
    call: Callable[[str], Any],
    evidence: list[dict[str, Any]] | None = None,
) -> dict[str, str]:
    """The reader receives the report and claims, never source text or labels."""
    prompt = READ_PROMPT.replace("{txt}", report).replace(
        "{claims}",
        "\n".join(f"{i}. {item['claim']}" for i, item in enumerate(items, 1)),
    )
    result = call_json(call, prompt)
    rows = _first(result, "reponses", "answers") if isinstance(result, dict) else None
    if not isinstance(rows, list) or len(rows) != len(items):
        raise InvalidExperiment("missing reader answers")
    answers = {}
    for row in rows:
        if not isinstance(row, dict):
            raise InvalidExperiment("invalid reader answer")
        n, answer = row.get("n"), _first(row, "reponse", "answer")
        if (
            type(n) is not int
            or n < 1
            or n > len(items)
            or n in answers
            or not isinstance(answer, str)
            or answer not in {"oui", "partie", "non"}
        ):
            raise InvalidExperiment("invalid or duplicate reader answer")
        quote = _first(row, "phrase", "quote")
        missing_quote = answer in {"oui", "partie"} and (
            not quote_matches(quote, report)
        )
        final = "non" if missing_quote else answer
        answers[n] = final
        if evidence is not None:
            evidence.append(
                {
                    "id": items[n - 1]["id"],
                    "kind": items[n - 1]["kind"],
                    "initial_answer": answer,
                    "final_answer": final,
                    "reason": "quote_not_found" if missing_quote else None,
                    "quote": quote,
                }
            )
    return {item["id"]: answers[i] for i, item in enumerate(items, 1)}


def live_call(model: str, prompt: str, *, routes: Mapping[str, tuple[str, str]]) -> Any:
    """Each model has an explicit OpenAI-compatible endpoint and key variable.

    #4247 — the request goes through the accounting point, which counts it
    and reads the LLM cassette when one is set. A reading taken from a
    cassette is not a live reading: the experiment is refused here, never
    answered from a recording.
    """
    from argumentation_analysis.services.llm_cache import (
        cached_raw_chat_completion_sync,
        get_cache_mode,
    )

    cache_mode = get_cache_mode()
    if cache_mode != "off":
        raise InvalidExperiment(
            f"LLM_CACHE_MODE is {cache_mode!r}: a reading from a cassette is "
            "not a live reading. Unset it."
        )

    from openai import OpenAI

    url, key_env = routes[model]
    client = OpenAI(api_key=os.environ[key_env], base_url=url, timeout=1800)
    kwargs: dict[str, Any] = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": 20000,
    }
    # As measured: the setting follows the model, not the host. The hub on
    # localhost also serves remote models, which were asked without it.
    if model.startswith(_LOCAL_MODEL_PREFIX):
        kwargs["temperature"] = 0.2

    response = cached_raw_chat_completion_sync(client, **kwargs)
    if response.choices[0].finish_reason != "stop":
        raise InvalidExperiment("incomplete model response")
    content = response.choices[0].message.content
    if content is None:
        raise InvalidExperiment("empty model response")
    decoder = json.JSONDecoder()
    for index, character in enumerate(content):
        if character == "{":
            try:
                value, _ = decoder.raw_decode(content, index)
            except json.JSONDecodeError:
                continue
            if isinstance(value, dict):
                return value
    raise json.JSONDecodeError("no JSON object", content, 0)


def validate_routes(
    specs: Sequence[str], models: Sequence[str], env: Mapping[str, str]
) -> dict[str, tuple[str, str]]:
    """Require an explicit URL and credential environment variable for each model."""
    routes = {}
    for spec in specs:
        try:
            model, target = spec.split("=", 1)
            url, key = target.rsplit(",", 1)
        except ValueError as exc:
            raise InvalidExperiment("route must be MODEL=URL,KEY_ENV") from exc
        parsed = urlparse(url)
        if (
            not model
            or model in routes
            or not key
            or not env.get(key)
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or (
                parsed.scheme != "https"
                and not (
                    parsed.scheme == "http"
                    and parsed.hostname in {"localhost", "127.0.0.1", "::1"}
                )
            )
        ):
            raise InvalidExperiment(
                "invalid or duplicate route, or missing route credential"
            )
        routes[model] = (url, key)
    if set(routes) != set(models):
        raise InvalidExperiment("provide exactly one route for each model")
    return routes


def result_path(path: Path) -> Path:
    path = Path(path).resolve()
    if not path.is_relative_to(RESULTS_ROOT.resolve()):
        raise InvalidExperiment("output must be under evaluation/results")
    return path


def run(
    manifest: dict[str, Any],
    out: Path,
    author: str,
    readers: list[str],
    call: Callable[[str, str], Any],
    *,
    claims_dir: Path,
) -> dict[str, Any]:
    """Run one declared experiment; write private checkpoints, refuse incomplete runs."""
    out = result_path(out)
    claims_dir = result_path(claims_dir)
    if claims_dir == out:
        raise InvalidExperiment(
            "claim directory must be shared separately from run output"
        )
    docs = manifest["documents"]
    forms = manifest["forms"]
    if len(docs) < 2 or not forms or len(readers) != 2 or len(set(readers)) != 2:
        raise InvalidExperiment("need two documents, forms and two distinct readers")
    if any(set(files) != set(docs) for files in forms.values()):
        raise InvalidExperiment("every form must contain every document")
    out.mkdir(parents=True, exist_ok=True)
    if (out / "table.json").exists():
        raise InvalidExperiment("output table already exists; choose a fresh directory")
    claims_dir.mkdir(parents=True, exist_ok=True)
    lists = {}
    for doc, path in docs.items():
        document = Path(path).read_text(encoding="utf-8")
        file = claims_dir / ("claims_" + digest(doc) + ".json")
        if file.exists():
            data = json.loads(file.read_text(encoding="utf-8"))
            if not isinstance(data, dict) or (
                data.get("document_sha256") != digest(document)
                or data.get("author") != author
            ):
                raise InvalidExperiment(
                    "saved claim list does not match document or author"
                )
            if data.get("extract_prompt_sha256") != EXTRACT_PROMPT_SHA256:
                raise InvalidExperiment(
                    "saved claim list was not produced by the measured extract "
                    "prompt; refusing it as a comparable measure"
                )
            rows = data.get("claims")
            if data.get("checkpoint_sha256") != checkpoint_digest(data):
                raise InvalidExperiment(
                    "saved claim list has invalid claims or quotations (checkpoint changed)"
                )
            if (
                not isinstance(rows, list)
                or not rows
                or any(
                    not isinstance(row, dict)
                    or not isinstance(_first(row, "affirmation", "claim"), str)
                    or not _first(row, "affirmation", "claim").strip()
                    or row.get("poids") not in {"centrale", "importante"}
                    or not quote_matches(_first(row, "citation", "quote"), document)
                    for row in rows
                )
            ):
                raise InvalidExperiment(
                    "saved claim list has invalid claims or quotations"
                )
        else:
            data = extract(document, lambda p: call(author, p))
            data["author"] = author
            data["extract_prompt_sha256"] = EXTRACT_PROMPT_SHA256
            data["checkpoint_sha256"] = checkpoint_digest(data)
            with file.open("x", encoding="utf-8") as handle:
                json.dump(data, handle, ensure_ascii=False, indent=2)
        lists[doc] = data
    all_items = {doc: make_items(doc, lists) for doc in docs}
    claims = {
        d: {item["id"]: item["kind"] for item in items}
        for d, items in all_items.items()
    }
    readings = {}
    rejected_quotes: dict[str, dict[str, dict[str, int]]] = {
        doc: {form: {reader: 0 for reader in readers} for form in forms} for doc in docs
    }
    for doc, form, reader in product(docs, forms, readers):
        report = Path(forms[form][doc]).read_text(encoding="utf-8")
        items = all_items[doc]
        record_file = out / (
            "reading_" + digest(json.dumps([doc, form, reader])) + ".json"
        )
        evidence: list[dict[str, Any]] = []
        if record_file.exists():
            record = json.loads(record_file.read_text(encoding="utf-8"))
            if not isinstance(record, dict) or any(
                record.get(key) != value
                for key, value in {
                    "document": doc,
                    "form": form,
                    "reader": reader,
                    "report_sha256": digest(report),
                    "items": items,
                }.items()
            ):
                raise InvalidExperiment("saved reading does not match report or claims")
            if record.get("read_prompt_sha256") != READ_PROMPT_SHA256:
                raise InvalidExperiment(
                    "saved reading was not produced by the measured read "
                    "prompt; refusing it as a comparable measure"
                )
            if record.get("checkpoint_sha256") != checkpoint_digest(record):
                raise InvalidExperiment("saved reading checkpoint changed")
            rows = record.get("rows")
            if not isinstance(rows, list) or len(rows) != len(items):
                raise InvalidExperiment("incomplete saved reading")
            indexed = {item["id"]: i for i, item in enumerate(items, 1)}
            if any(
                not isinstance(row, dict)
                or not isinstance(row.get("id"), str)
                or row["id"] not in indexed
                for row in rows
            ):
                raise InvalidExperiment("invalid saved reading rows")
            replay = {
                "reponses": [
                    {
                        "n": indexed[row["id"]],
                        "reponse": row.get("initial_answer"),
                        "phrase": row.get("quote"),
                    }
                    for row in rows
                ]
            }
            answers = read_report(report, items, lambda _: replay, evidence)
            if evidence != rows:
                raise InvalidExperiment("inconsistent saved reading evidence")
        else:
            answers = read_report(report, items, lambda p: call(reader, p), evidence)
            record = {
                "document": doc,
                "form": form,
                "reader": reader,
                "report_sha256": digest(report),
                "items": items,
                "rows": evidence,
                "read_prompt_sha256": READ_PROMPT_SHA256,
            }
            record["checkpoint_sha256"] = checkpoint_digest(record)
            with record_file.open("x", encoding="utf-8") as handle:
                json.dump(record, handle, ensure_ascii=False, indent=2)
        rejected_quotes[doc][form][reader] = sum(
            row["reason"] == "quote_not_found" for row in evidence
        )
        readings.update(
            {(doc, form, reader, claim): answer for claim, answer in answers.items()}
        )
    result = measure(list(docs), list(forms), readers, claims, readings)
    centrale_counts = {
        doc: sum(
            1 for row in lists[doc].get("claims", []) if row.get("poids") == "centrale"
        )
        for doc in docs
    }
    # Numerator, not just the (reader/form-invariant) denominator: how many
    # of this document's own centrale claims each reader found, per form.
    # Decoy claims never count here, even when their source list marks them
    # centrale.
    centrale_ids = {
        doc: {
            f"{doc}:{i}"
            for i, row in enumerate(lists[doc].get("claims", []))
            if row.get("poids") == "centrale"
        }
        for doc in docs
    }
    centrale_stats: defaultdict[tuple[str, str], list[int]] = defaultdict(
        lambda: [0, 0, 0]
    )
    for doc, form, reader in product(docs, forms, readers):
        stat = centrale_stats[reader, form]
        for claim in centrale_ids[doc]:
            stat[2] += 1
            stat[0] += readings[doc, form, reader, claim] == "oui"
            stat[1] += readings[doc, form, reader, claim] == "partie"
    table = [
        {
            "reader": r,
            "form": f,
            "yes": row[0],
            "partial": row[1],
            "total": row[2],
            "centrale": sum(centrale_counts[doc] for doc in docs),
            "centrale_yes": centrale_stats[r, f][0],
            "centrale_partial": centrale_stats[r, f][1],
            "centrale_total": centrale_stats[r, f][2],
        }
        for (r, f), row in result["table"].items()
    ]
    result["table"] = table
    result["centrale_counts"] = centrale_counts
    result["centrale_table"] = [
        {
            "reader": r,
            "form": f,
            "centrale_yes": centrale_stats[r, f][0],
            "centrale_partial": centrale_stats[r, f][1],
            "centrale_total": centrale_stats[r, f][2],
        }
        for (r, f) in sorted(centrale_stats)
    ]
    result["unmatched_reader_quotes"] = rejected_quotes
    result["unmatched_reader_quotes_table"] = [
        {
            "document": doc,
            "form": form,
            "reader": reader,
            "count": rejected_quotes[doc][form][reader],
        }
        for doc, form, reader in product(docs, forms, readers)
    ]
    (out / "table.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--author", required=True)
    parser.add_argument("--reader", action="append", required=True)
    parser.add_argument("--claims-dir", required=True, type=Path)
    parser.add_argument(
        "--route", action="append", required=True, help="MODEL=URL,KEY_ENV"
    )
    args = parser.parse_args()
    try:
        from argumentation_analysis.config.env_loader import load_env_file

        load_env_file(Path(__file__).resolve().parents[2] / ".env", fill_only=True)
        routes = validate_routes(args.route, [args.author, *args.reader], os.environ)
        result = run(
            json.loads(args.manifest.read_text(encoding="utf-8")),
            args.out,
            args.author,
            args.reader,
            lambda model, prompt: live_call(model, prompt, routes=routes),
            claims_dir=args.claims_dir,
        )
    except (InvalidExperiment, KeyError, ValueError, OSError) as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2))
    return 0


class InvalidExperiment(ValueError):
    """The experiment cannot support a reader-alone verdict."""


def measure(
    documents: list[str],
    forms: list[str],
    readers: list[str],
    claims: dict[str, dict[str, str]],
    readings: dict[tuple[str, str, str, str], str],
) -> dict[str, Any]:
    """Aggregate a complete experiment; return counts only if both gates pass.

    ``claims`` maps each document to {claim_id: 'own'|'decoy'}; ``readings``
    maps (document, form, reader, claim_id) to 'oui', 'partie', or 'non'.
    Claim IDs must identify the same item for both readers and every form.
    Only own claims enter agreement; decoy acceptance is pooled per reader.
    """
    axes = (documents, forms, readers)
    if any(not axis or len(set(axis)) != len(axis) for axis in axes):
        raise InvalidExperiment("empty or duplicate experiment axis")
    if len(readers) != 2 or set(claims) != set(documents):
        raise InvalidExperiment("two readers and claims for every document required")
    expected: set[tuple[str, str, str, str]] = set()
    for doc in documents:
        items = claims[doc]
        if not items or set(items.values()) != {"own", "decoy"}:
            raise InvalidExperiment("every document needs own claims and decoys")
        expected.update(
            (doc, form, reader, claim)
            for form, reader, claim in product(forms, readers, items)
        )
    if set(readings) != expected or any(
        v not in {"oui", "partie", "non"} for v in readings.values()
    ):
        raise InvalidExperiment("missing, extra, or invalid reading")

    totals: defaultdict[tuple[str, str], list[int]] = defaultdict(lambda: [0, 0, 0])
    controls: defaultdict[str, list[int]] = defaultdict(lambda: [0, 0])
    agree = total = 0
    for doc, form, reader, claim in expected:
        answer = readings[doc, form, reader, claim]
        if claims[doc][claim] == "decoy":
            controls[reader][0] += answer == "oui"
            controls[reader][1] += 1
        else:
            row = totals[reader, form]
            row[0] += answer == "oui"
            row[1] += answer == "partie"
            row[2] += 1
    for doc in documents:
        for form in forms:
            for claim, kind in claims[doc].items():
                if kind == "own":
                    a, b = (readings[doc, form, r, claim] == "oui" for r in readers)
                    agree += a == b
                    total += 1
    if any(accepted * 20 > n for accepted, n in controls.values()):
        raise InvalidExperiment("decoy acceptance exceeds 5% for a reader")
    if agree * 5 < total * 4:
        raise InvalidExperiment("global reader agreement is below 80%")
    return {
        "table": dict(totals),
        "decoys": dict(controls),
        "agreement": (agree, total),
    }


if __name__ == "__main__":
    raise SystemExit(main())
