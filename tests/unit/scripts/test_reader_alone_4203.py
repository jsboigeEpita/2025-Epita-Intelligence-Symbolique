"""Synthetic controls for reader-alone aggregation; no model or network."""

from itertools import product

import pytest

from scripts.panel.reader_alone import (
    InvalidExperiment,
    extract,
    make_items,
    measure,
    read_report,
)

# #4247 — `live_call` asks its client through the accounting point, a module
# of the package. It is loaded HERE: a test that stands a fake SDK into
# ``sys.modules`` and let this import happen under the stand-in would read a
# package that does not exist.
import argumentation_analysis.services.llm_cache  # noqa: E402,F401

# Independent oracle: verbatim copies of the measured c28a/c29a prompts,
# transcribed here from the coordinator's review, NOT imported from the
# module. Editing a prompt constant without updating this oracle fails.
EXPECTED_EXTRACT_PROMPT = """<document>
{doc}
</document>

Tu viens de lire ce document en entier. Dresse la liste de ce qu'il cherche à faire admettre à son public : ses affirmations principales, dans l'ordre du texte, du début à la fin. Entre 3 et 14 selon la longueur. S'il fait parler plusieurs voix, retiens ce que chacune soutient et nomme la voix.

Pour chacune :
- "affirmation" : une phrase en français, assez précise pour qu'on ne la confonde pas avec une autre ;
- "citation" : la phrase du document qui la porte, recopiée EXACTEMENT, dans sa langue ;
- "poids" : "centrale" ou "importante".

Ne juge pas le texte. Réponds par un seul objet JSON, sans rien autour : {"affirmations": [{"affirmation": "...", "citation": "...", "poids": "centrale"}]}"""

EXPECTED_READ_PROMPT = """<rapport>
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


def experiment():
    docs, forms, readers = ["a", "b"], ["report", "short"], ["r1", "r2"]
    claims = {d: {**{f"o{i}": "own" for i in range(5)}, "x": "decoy"} for d in docs}
    readings = {
        (d, f, r, c): "non"
        for d, f, r in product(docs, forms, readers)
        for c in claims[d]
    }
    return docs, forms, readers, claims, readings


def test_counts_partial_separately_and_agreement_is_binary():
    args = experiment()
    rows = args[-1]
    rows["a", "report", "r1", "o0"] = "partie"
    rows["a", "report", "r2", "o0"] = "oui"
    result = measure(*args)
    assert result["table"]["r1", "report"] == [0, 1, 10]
    assert result["agreement"] == (19, 20)
    assert result["decoys"]["r1"] == [0, 4]


def test_refuses_missing_extra_and_unknown():
    for mutation in ("missing", "extra", "unknown"):
        args = experiment()
        rows = args[-1]
        key = next(iter(rows))
        if mutation == "missing":
            del rows[key]
        elif mutation == "extra":
            rows["a", "report", "r1", "bogus"] = "non"
        else:
            rows[key] = "missing"
        with pytest.raises(InvalidExperiment):
            measure(*args)


def test_global_agreement_boundary():
    args = experiment()
    keys = [
        (d, f, "r1", c)
        for d, f in product(args[0], args[1])
        for c in args[3][d]
        if c != "x"
    ]
    for key in keys[:4]:
        args[-1][key] = "oui"
    assert measure(*args)["agreement"] == (16, 20)
    args[-1][keys[4]] = "oui"
    with pytest.raises(InvalidExperiment, match="agreement"):
        measure(*args)


def test_decoys_checked_per_reader():
    args = experiment()
    args[-1]["a", "report", "r1", "x"] = "oui"
    with pytest.raises(InvalidExperiment, match="decoy"):
        measure(*args)


def test_decoy_exact_five_percent_accepted():
    args = experiment()
    docs, forms, readers, claims, readings = args
    for d in docs:
        for i in range(1, 5):
            claims[d][f"x{i}"] = "decoy"
            for f, r in product(forms, readers):
                readings[d, f, r, f"x{i}"] = "non"
    readings["a", "report", "r1", "x"] = "oui"
    assert measure(*args)["decoys"]["r1"] == [1, 20]


def test_exact_extraction_and_missing_quote():
    result = extract(
        "A fox jumps high. A bird flies.",
        lambda _: {
            "claims": [
                {"claim": "fox", "quote": "A fox jumps high.", "poids": "centrale"},
                {"claim": "bird", "quote": "A bird swims.", "poids": "importante"},
            ]
        },
    )
    assert len(result["claims"]) == 1 and result["dropped"] == 1
    with pytest.raises(InvalidExperiment, match="poids"):
        extract(
            "A fox jumps high.",
            lambda _: {"claims": [{"claim": "fox", "quote": "A fox jumps high."}]},
        )
    with pytest.raises(InvalidExperiment):
        extract(
            "A fox jumps.",
            lambda _: {
                "claims": [{"claim": "fox", "quote": "fox swims", "poids": "centrale"}]
            },
        )


def test_blind_reading_and_exact_quotation():
    lists = {
        "a": {"claims": [{"claim": "fox"}]},
        "b": {"claims": [{"claim": "bird"}, {"claim": "fish"}]},
    }
    items = make_items("a", lists)

    def fake(prompt):
        assert "<document>" not in prompt and "DOCUMENT:" not in prompt
        assert "<rapport>" in prompt
        assert "équivalent clair" in prompt
        assert "aucune connaissance extérieure" in prompt
        assert '"oui"' in prompt and '"partie"' in prompt and '"non"' in prompt
        assert "fox" in prompt and "bird" in prompt and "fish" in prompt
        return {
            "reponses": [{"n": i, "reponse": "non", "phrase": ""} for i in range(1, 4)]
        }

    assert set(read_report("The fox jumps.", items, fake).values()) == {"non"}

    def invented(_):
        return {
            "reponses": [
                {"n": i, "reponse": "oui", "phrase": "invented"} for i in range(1, 4)
            ]
        }

    evidence = []
    assert set(read_report("The fox jumps.", items, invented, evidence).values()) == {
        "non"
    }
    assert all(
        r["initial_answer"] == "oui"
        and r["final_answer"] == "non"
        and r["reason"] == "quote_not_found"
        for r in evidence
    )


def test_run_with_injected_caller(tmp_path, monkeypatch):
    from scripts.panel import reader_alone

    monkeypatch.setattr(reader_alone, "RESULTS_ROOT", tmp_path)
    files = {}
    for doc in ("a", "b"):
        path = tmp_path / (doc + ".txt")
        path.write_text("First sentence. Second sentence.", encoding="utf-8")
        files[doc] = str(path)
    manifest = {"documents": files, "forms": {"report": files}}
    calls = []

    def fake(model, prompt):
        calls.append(model)
        if model == "author":
            return {
                "claims": [
                    {"claim": "first", "quote": "First sentence.", "poids": "centrale"},
                    {
                        "claim": "second",
                        "quote": "Second sentence.",
                        "poids": "importante",
                    },
                ]
            }
        return {"answers": [{"n": i, "answer": "non"} for i in range(1, 5)]}

    result = reader_alone.run(
        manifest,
        tmp_path / "out",
        "author",
        ["r1", "r2"],
        fake,
        claims_dir=tmp_path / "claims",
    )
    assert result["agreement"] == (4, 4)
    assert calls.count("author") == 2 and len(calls) == 6
    assert (tmp_path / "out" / "table.json").exists()
    import json
    import sys

    records = list((tmp_path / "out").glob("reading_*.json"))
    assert len(records) == 4
    assert all(json.loads(p.read_text(encoding="utf-8"))["rows"] for p in records)
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    import types

    monkeypatch.setitem(
        sys.modules,
        "argumentation_analysis.config.env_loader",
        types.SimpleNamespace(load_env_file=lambda *a, **k: None),
    )
    monkeypatch.setenv("TEST_READER_KEY", "synthetic")
    monkeypatch.setattr(
        reader_alone, "live_call", lambda model, prompt, *, routes: fake(model, prompt)
    )
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "reader_alone",
            "--manifest",
            str(manifest_path),
            "--out",
            str(tmp_path / "cli"),
            "--author",
            "author",
            "--reader",
            "r1",
            "--reader",
            "r2",
            "--claims-dir",
            str(tmp_path / "claims"),
            "--route",
            "author=https://example.invalid/v1,TEST_READER_KEY",
            "--route",
            "r1=https://example.invalid/v1,TEST_READER_KEY",
            "--route",
            "r2=http://localhost:3002/v1,TEST_READER_KEY",
        ],
    )
    assert reader_alone.main() == 0
    assert calls.count("author") == 2  # second run reuses both lists
    with pytest.raises(InvalidExperiment, match="already exists"):
        reader_alone.run(
            manifest,
            tmp_path / "out",
            "author",
            ["r1", "r2"],
            fake,
            claims_dir=tmp_path / "claims",
        )
    with pytest.raises(InvalidExperiment, match="author"):
        reader_alone.run(
            manifest,
            tmp_path / "third",
            "another",
            ["r1", "r2"],
            fake,
            claims_dir=tmp_path / "claims",
        )
    claim_file = tmp_path / "claims" / ("claims_" + reader_alone.digest("a") + ".json")
    original = json.loads(claim_file.read_text(encoding="utf-8"))
    for i, bad in enumerate(
        (
            [],
            [{"claim": "", "quote": "First sentence."}],
            [{"claim": "first", "quote": "fabricated"}],
            [None],
        )
    ):
        damaged = dict(original, claims=bad)
        claim_file.write_text(json.dumps(damaged), encoding="utf-8")
        with pytest.raises(InvalidExperiment, match="invalid claims or quotations"):
            reader_alone.run(
                manifest,
                tmp_path / f"bad{i}",
                "author",
                ["r1", "r2"],
                fake,
                claims_dir=tmp_path / "claims",
            )
    claim_file.write_text(json.dumps(original), encoding="utf-8")
    (tmp_path / "a.txt").write_text("changed", encoding="utf-8")
    with pytest.raises(InvalidExperiment, match="document"):
        reader_alone.run(
            manifest,
            tmp_path / "fourth",
            "author",
            ["r1", "r2"],
            fake,
            claims_dir=tmp_path / "claims",
        )


def test_invalid_routes_refused():
    from scripts.panel.reader_alone import validate_routes

    with pytest.raises(InvalidExperiment):
        validate_routes(["a=http://remote.invalid/v1,KEY"], ["a"], {"KEY": "x"})
    with pytest.raises(InvalidExperiment):
        validate_routes(["a=https://example.invalid/v1,KEY"], ["a", "b"], {"KEY": "x"})
    with pytest.raises(InvalidExperiment):
        validate_routes(["a=https://example.invalid/v1,KEY"], ["a"], {})


def test_normalized_quote_thresholds():
    from scripts.panel.reader_alone import quote_matches

    assert quote_matches("HELLO, WORLD 12!", "hello world 12")
    assert not quote_matches("hello world", "hello world")
    prefix = "abcdefghijklmnopqrstuvwxyz12345678901234"
    assert quote_matches(prefix + " invented ending", prefix + " other ending")
    assert not quote_matches(prefix[:39] + " invented", prefix + " other")
    # U+0130 lowercases to two code points: filtering happens before lowercasing.
    assert quote_matches("İ" * 12, "İ" * 12)
    assert not quote_matches("İ" * 12, "i" * 12)


def test_invalid_json_retries():
    import json
    from scripts.panel.reader_alone import call_json

    attempts = []

    def malformed(_):
        attempts.append(1)
        raise json.JSONDecodeError("bad", "x", 0)

    with pytest.raises(InvalidExperiment, match="three attempts"):
        call_json(malformed, "")
    assert len(attempts) == 3


def test_resume_and_changed_checkpoints(tmp_path, monkeypatch):
    import json
    from scripts.panel import reader_alone as module

    monkeypatch.setattr(module, "RESULTS_ROOT", tmp_path)
    files = {}
    for doc in ("a", "b"):
        path = tmp_path / (doc + ".txt")
        path.write_text("First sentence. Second sentence.", encoding="utf-8")
        files[doc] = str(path)
    manifest = {"documents": files, "forms": {"report": files}}
    calls = []

    def caller(model, prompt):
        calls.append(model)
        if model == "author":
            return {
                "claims": [
                    {"claim": "first", "quote": "First sentence.", "poids": "centrale"},
                    {
                        "claim": "second",
                        "quote": "Second sentence.",
                        "poids": "importante",
                    },
                ]
            }
        return {"answers": [{"n": i, "answer": "non"} for i in range(1, 5)]}

    def run():
        return module.run(
            manifest,
            tmp_path / "out",
            "author",
            ["r1", "r2"],
            caller,
            claims_dir=tmp_path / "claims",
        )

    run()
    (tmp_path / "out" / "table.json").unlink()
    calls.clear()
    run()
    assert calls == []
    (tmp_path / "out" / "table.json").unlink()
    record_file = next((tmp_path / "out").glob("reading_*.json"))
    original = json.loads(record_file.read_text(encoding="utf-8"))
    for changed in (
        dict(original, rows=original["rows"][:-1]),
        dict(original, report_sha256="changed"),
        dict(original, items=[]),
    ):
        record_file.write_text(json.dumps(changed), encoding="utf-8")
        with pytest.raises(InvalidExperiment):
            run()
    record_file.write_text(json.dumps(original), encoding="utf-8")
    (tmp_path / "a.txt").write_text(
        "First sentence. Second sentence. Changed.", encoding="utf-8"
    )
    with pytest.raises(InvalidExperiment):
        run()


def test_unmatched_quote_counts_distinguish_forms_and_readers(tmp_path, monkeypatch):
    from scripts.panel import reader_alone as module

    monkeypatch.setattr(module, "RESULTS_ROOT", tmp_path)
    docs = {}
    forms = {"one": {}, "two": {}}
    for doc in ("a", "b"):
        path = tmp_path / f"{doc}.txt"
        path.write_text("First sentence. Second sentence.", encoding="utf-8")
        docs[doc] = str(path)
        for form in forms:
            report = tmp_path / f"{doc}_{form}.txt"
            report.write_text(
                f"Report form {form} has enough content.", encoding="utf-8"
            )
            forms[form][doc] = str(report)

    def caller(model, prompt):
        if model == "author":
            return {
                "claims": [
                    {"claim": "first", "quote": "First sentence.", "poids": "centrale"},
                    {
                        "claim": "second",
                        "quote": "Second sentence.",
                        "poids": "importante",
                    },
                ]
            }
        missing = 1 if "Report form one" in prompt else 2
        if model == "r2":
            missing = 0
        return {
            "answers": [
                {
                    "n": n,
                    "answer": "oui" if n <= missing else "non",
                    "quote": "invented",
                }
                for n in range(1, 5)
            ]
        }

    result = module.run(
        {"documents": docs, "forms": forms},
        tmp_path / "out",
        "author",
        ["r1", "r2"],
        caller,
        claims_dir=tmp_path / "claims",
    )
    for doc in docs:
        assert result["unmatched_reader_quotes"][doc] == {
            "one": {"r1": 1, "r2": 0},
            "two": {"r1": 2, "r2": 0},
        }
        assert {"document": doc, "form": "one", "reader": "r1", "count": 1} in result[
            "unmatched_reader_quotes_table"
        ]
        assert {"document": doc, "form": "two", "reader": "r1", "count": 2} in result[
            "unmatched_reader_quotes_table"
        ]


def test_live_call_extracts_outer_json_without_network(monkeypatch):
    import json
    import sys
    import types
    from scripts.panel.reader_alone import live_call

    content = ['prefix ```json\n{"claims": [{"claim": "x"}]}\n``` suffix']
    response = types.SimpleNamespace(
        choices=[
            types.SimpleNamespace(
                finish_reason="stop", message=types.SimpleNamespace(content=None)
            )
        ]
    )

    def create(**kwargs):
        response.choices[0].message.content = content[0]
        return response

    client = types.SimpleNamespace(
        chat=types.SimpleNamespace(completions=types.SimpleNamespace(create=create))
    )
    monkeypatch.setitem(
        sys.modules, "openai", types.SimpleNamespace(OpenAI=lambda **kwargs: client)
    )
    monkeypatch.setenv("SYNTHETIC_KEY", "unused")
    # #4247 — the routed call reads the cache mode; a live reading needs off.
    monkeypatch.setenv("LLM_CACHE_MODE", "off")
    routes = {"test": ("https://example.invalid", "SYNTHETIC_KEY")}
    assert live_call("test", "prompt", routes=routes) == {"claims": [{"claim": "x"}]}
    content[0] = "not json"
    with pytest.raises(json.JSONDecodeError):
        live_call("test", "prompt", routes=routes)


def test_prompts_are_the_measured_french_texts():
    from scripts.panel import reader_alone

    captured = {}

    def author(prompt):
        captured["extract"] = prompt
        return {
            "affirmations": [
                {
                    "affirmation": "Le renard saute.",
                    "citation": "Le renard saute haut.",
                    "poids": "centrale",
                },
                {
                    "affirmation": "L'oiseau vole.",
                    "citation": "L'oiseau vole haut dans le ciel.",
                    "poids": "importante",
                },
            ]
        }

    assert reader_alone.EXTRACT_PROMPT == EXPECTED_EXTRACT_PROMPT
    assert reader_alone.READ_PROMPT == EXPECTED_READ_PROMPT
    result = extract("Le renard saute haut. L'oiseau vole haut dans le ciel.", author)
    assert captured["extract"] == EXPECTED_EXTRACT_PROMPT.replace(
        "{doc}", "Le renard saute haut. L'oiseau vole haut dans le ciel."
    )
    assert {row["claim"]: row["poids"] for row in result["claims"]} == {
        "Le renard saute.": "centrale",
        "L'oiseau vole.": "importante",
    }
    lists = {
        "a": {"claims": result["claims"]},
        "b": {
            "claims": [
                {"claim": "Autre.", "quote": "Autre phrase ici."},
                {"claim": "Troisieme.", "quote": "Troisieme phrase ici."},
            ]
        },
    }
    items = make_items("a", lists)

    def reader(prompt):
        captured["read"] = prompt
        return {
            "reponses": [
                {"n": i, "reponse": "non", "phrase": ""}
                for i in range(1, len(items) + 1)
            ]
        }

    read_report("Rapport de test.", items, reader)
    assert captured["read"] == EXPECTED_READ_PROMPT.replace(
        "{txt}", "Rapport de test."
    ).replace(
        "{claims}",
        "\n".join(f"{i}. {item['claim']}" for i, item in enumerate(items, 1)),
    )
    assert "{doc}" not in captured["extract"] and "{txt}" not in captured["read"]


def test_run_keeps_poids_and_counts_centrale(tmp_path, monkeypatch):
    from scripts.panel import reader_alone

    monkeypatch.setattr(reader_alone, "RESULTS_ROOT", tmp_path)
    files = {}
    for doc in ("a", "b"):
        path = tmp_path / (doc + ".txt")
        path.write_text("First sentence. Second sentence.", encoding="utf-8")
        files[doc] = str(path)

    def caller(model, prompt):
        if model == "author":
            return {
                "affirmations": [
                    {
                        "affirmation": "first",
                        "citation": "First sentence.",
                        "poids": "centrale",
                    },
                    {
                        "affirmation": "second",
                        "citation": "Second sentence.",
                        "poids": "importante",
                    },
                ]
            }
        return {"reponses": [{"n": i, "reponse": "non"} for i in range(1, 5)]}

    result = reader_alone.run(
        {"documents": files, "forms": {"report": files}},
        tmp_path / "out",
        "author",
        ["r1", "r2"],
        caller,
        claims_dir=tmp_path / "claims",
    )
    assert result["centrale_counts"] == {"a": 1, "b": 1}
    assert all(row["centrale"] == 2 for row in result["table"])
    import json

    saved = json.loads(
        (
            tmp_path / "claims" / ("claims_" + reader_alone.digest("a") + ".json")
        ).read_text(encoding="utf-8")
    )
    assert [row["poids"] for row in saved["claims"]] == ["centrale", "importante"]


def test_centrale_numerator_differs_by_reader(tmp_path, monkeypatch):
    import re

    from scripts.panel import reader_alone

    monkeypatch.setattr(reader_alone, "RESULTS_ROOT", tmp_path)
    docs = {}
    words = ["First", "Second", "Third", "Fourth", "Fifth"]
    for doc, word in (("a", "alpha"), ("b", "beta")):
        path = tmp_path / (doc + ".txt")
        path.write_text(
            " ".join(f"{w} sentence {word}." for w in words), encoding="utf-8"
        )
        docs[doc] = str(path)

    def caller(model, prompt):
        if model == "author":
            word = "alpha" if "alpha" in prompt else "beta"
            return {
                "affirmations": [
                    {
                        "affirmation": f"{w.lower()} {word}",
                        "citation": f"{w} sentence {word}.",
                        "poids": "centrale" if w == "First" else "importante",
                    }
                    for w in words
                ]
            }
        # Fake only: identify the own claims from the report text (the
        # production prompt never leaks source labels to the reader).
        report = prompt.split("<rapport>", 1)[1].split("</rapport>", 1)[0]
        own = "alpha" if "alpha" in report else "beta"
        answers = []
        for n, claim in re.findall(r"^(\d+)\. (.+)$", prompt, flags=re.M):
            if claim == f"first {own}":
                answers.append(
                    {
                        "n": int(n),
                        "reponse": "oui" if model == "r1" else "partie",
                        "phrase": f"First sentence {own}.",
                    }
                )
            else:
                answers.append({"n": int(n), "reponse": "non", "phrase": ""})
        return {"reponses": answers}

    result = reader_alone.run(
        {"documents": docs, "forms": {"report": docs}},
        tmp_path / "out",
        "author",
        ["r1", "r2"],
        caller,
        claims_dir=tmp_path / "claims",
    )
    by_reader = {row["reader"]: row for row in result["table"]}
    # Same denominator (2 centrale claims across both documents) ...
    assert by_reader["r1"]["centrale_total"] == 2 == by_reader["r2"]["centrale_total"]
    assert by_reader["r1"]["centrale"] == 2
    # ... different numerators.
    assert (by_reader["r1"]["centrale_yes"], by_reader["r1"]["centrale_partial"]) == (
        2,
        0,
    )
    assert (by_reader["r2"]["centrale_yes"], by_reader["r2"]["centrale_partial"]) == (
        0,
        2,
    )


def test_old_checkpoints_without_poids_or_prompt_stamp_are_refused(
    tmp_path, monkeypatch
):
    import json

    from scripts.panel import reader_alone as module

    monkeypatch.setattr(module, "RESULTS_ROOT", tmp_path)
    files = {}
    for doc in ("a", "b"):
        path = tmp_path / (doc + ".txt")
        path.write_text("First sentence. Second sentence.", encoding="utf-8")
        files[doc] = str(path)

    def caller(model, prompt):
        if model == "author":
            return {
                "claims": [
                    {
                        "claim": "first",
                        "quote": "First sentence.",
                        "poids": "centrale",
                    },
                    {
                        "claim": "second",
                        "quote": "Second sentence.",
                        "poids": "importante",
                    },
                ]
            }
        return {"answers": [{"n": i, "answer": "non"} for i in range(1, 5)]}

    def run(out):
        return module.run(
            {"documents": files, "forms": {"report": files}},
            out,
            "author",
            ["r1", "r2"],
            caller,
            claims_dir=tmp_path / "claims",
        )

    run(tmp_path / "out")
    claim_file = tmp_path / "claims" / ("claims_" + module.digest("a") + ".json")

    def restamp(path, data):
        data.pop("checkpoint_sha256", None)
        data["checkpoint_sha256"] = module.checkpoint_digest(data)
        path.write_text(json.dumps(data), encoding="utf-8")

    # Old list: no poids, but a fresh valid checkpoint.
    data = json.loads(claim_file.read_text(encoding="utf-8"))
    for row in data["claims"]:
        row.pop("poids", None)
    restamp(claim_file, data)
    with pytest.raises(InvalidExperiment, match="invalid claims or quotations"):
        run(tmp_path / "second")
    # Old list: no extract-prompt stamp.
    data = json.loads(claim_file.read_text(encoding="utf-8"))
    for row in data["claims"]:
        row["poids"] = "centrale"
    data.pop("extract_prompt_sha256", None)
    restamp(claim_file, data)
    with pytest.raises(InvalidExperiment, match="measured extract prompt"):
        run(tmp_path / "third")
    # Restore the valid list, then tamper a reading checkpoint's stamp.
    data.pop("extract_prompt_sha256", None)
    data["extract_prompt_sha256"] = module.EXTRACT_PROMPT_SHA256
    restamp(claim_file, data)
    (tmp_path / "out" / "table.json").unlink()
    record_file = next((tmp_path / "out").glob("reading_*.json"))
    record = json.loads(record_file.read_text(encoding="utf-8"))
    record.pop("read_prompt_sha256", None)
    restamp(record_file, record)
    with pytest.raises(InvalidExperiment, match="measured read prompt"):
        run(tmp_path / "out")


def test_live_call_parameters_remote_and_local(monkeypatch):
    import sys
    import types
    from scripts.panel.reader_alone import live_call

    seen = {}

    def create(**kwargs):
        seen["create"] = kwargs
        return types.SimpleNamespace(
            choices=[
                types.SimpleNamespace(
                    finish_reason="stop",
                    message=types.SimpleNamespace(content='{"ok": true}'),
                )
            ]
        )

    client = types.SimpleNamespace(
        chat=types.SimpleNamespace(completions=types.SimpleNamespace(create=create))
    )

    def factory(**kwargs):
        seen["client"] = kwargs
        return client

    monkeypatch.setitem(sys.modules, "openai", types.SimpleNamespace(OpenAI=factory))
    monkeypatch.setenv("SYNTHETIC_KEY", "unused")
    # #4247 — the routed call reads the cache mode; a live reading needs off.
    monkeypatch.setenv("LLM_CACHE_MODE", "off")
    live_call(
        "remote",
        "p",
        routes={"remote": ("https://example.invalid/v1", "SYNTHETIC_KEY")},
    )
    assert seen["client"]["timeout"] == 1800
    assert seen["create"]["max_tokens"] == 20000
    assert "temperature" not in seen["create"]
    # The hub on localhost also serves remote models: the host decides nothing.
    hub = ("http://localhost:3002/v1", "SYNTHETIC_KEY")
    live_call("gpt-remote", "p", routes={"gpt-remote": hub})
    assert "temperature" not in seen["create"]
    live_call("vllm-seat@local", "p", routes={"vllm-seat@local": hub})
    assert seen["create"]["temperature"] == 0.2
    assert seen["create"]["max_tokens"] == 20000
    assert "response_format" not in seen["create"]
