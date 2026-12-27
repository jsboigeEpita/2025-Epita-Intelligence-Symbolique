"""#3375 — the v1 panel's blind judge, witnessed without a paid call.

The dispatch's DoD, one witness per clause:

- a fake judge with a deterministic seed;
- a same-family judge is refused;
- an invented citation drops the item **and it is counted**;
- the dry-run lists exactly the panel;
- the verdict table is produced on synthetic arm outputs.

Tranche 3 (R1140): the judge reads the SOURCE DOCUMENT (third prompt block,
decrypted in memory, never persisted) and verifies ``document_quote``
mechanically against it; the judged pipeline text IS the fiche's full-text
section — one producer, two callers — so a non-argumentative document shows
the judge its terminal classification instead of an empty string.

Plus the shapes that would make the instrument lie quietly: an unparsed
answer coerced into a verdict, an M1 unprovable by construction, a cost
printed as 0.0000 $ because the model is not priced (#1019 tri-state), a
table built on a subset of the panel and reported as the panel.

No network, no dataset, no key: every call goes through the injected
``judge_call``, the endpoint resolver and the document loader are replaced.
**Zero paid call, zero corpus read.**
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import random
import shutil
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT))

from scripts.dataset import judge_panel as jp  # noqa: E402

# The real resolver, saved before the autouse fixture below replaces it, so
# the R1143 route witnesses measure the function production calls.
_REAL_RESOLVE_JUDGE_ENDPOINT = jp.resolve_judge_endpoint

# --- synthetic arms -------------------------------------------------------
# Deliberately unlike the corpus: no real name, no real excerpt. What matters
# is that a quote can be found (or not) mechanically.
PIPELINE_TEXT = (
    "Acte I — cadrage. Le graphe rejette la these alpha dans la semantique "
    "stable et l'accepte dans la semantique preferee ; aucun argument ne "
    "survit aux deux."
)
ZEROSHOT_TEXT = (
    "Le document defend la these beta en s'appuyant sur un exemple date, et "
    "ne discute jamais la semantique preferee."
)
DOCUMENT_TEXT = (
    "Discours synthetique de test. La these centrale affirme que la mesure "
    "de 1998 a reduit le deficit de moitie, et le texte appuie cette "
    "affirmation sur trois chiffres dates."
)
DOC_QUOTE = "la mesure de 1998 a reduit le deficit de moitie"
GAP_TEXT = "la semantique preferee"  # present in the reading, absent from the analysis

PANEL = ["aaaa1111", "bbbb2222", "cccc3333"]
SEED = 3375


def _write_json(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def make_world(tmp_path: Path, ids=PANEL, zeroshot_model="gpt-5.6-luna"):
    """A tiny stand-in for the campaign: both arms, on synthetic text."""
    states = tmp_path / "states"
    signatures = tmp_path / "signatures"
    zeroshots = tmp_path / "zeroshots"
    for doc_id in ids:
        _write_json(
            states / f"state_full_{doc_id}.json",
            {
                "state": {
                    "act1_framing": PIPELINE_TEXT,
                    "interpretive_question": "Quelle premisse reste sans appui ?",
                }
            },
        )
        _write_json(
            signatures / f"signature_{doc_id}.json",
            {
                "opaque_id": doc_id,
                "llm_usage": {
                    "phase_1": {"prompt_tokens": 1200, "completion_tokens": 300}
                },
            },
        )
        _write_json(
            zeroshots / f"{doc_id}.json",
            {
                "opaque_id": doc_id,
                "provenance": {"model": zeroshot_model, "git_head": "deadbeef"},
                "usage": {"prompt_tokens": 900, "completion_tokens": 250},
                "answer": ZEROSHOT_TEXT,
            },
        )
    return {
        "states": states,
        "signatures": signatures,
        "zeroshots": zeroshots,
        "out": tmp_path / "out",
    }


def _answer(
    state="PIPELINE_SUPPLIES",
    items=None,
    identification="1",
    conclusion="Le surplus est formel.",
):
    return json.dumps(
        {
            "identification": identification,
            "state": state,
            "items": items or [],
            "style_notes": ["l'analyse est plus longue"],
            "conclusion": conclusion,
        },
        ensure_ascii=False,
    )


class FakeJudge:
    """Counts its calls and answers from a fixed table — never the network."""

    def __init__(self, answer=None):
        self.calls = []
        self._answer = answer or (lambda doc, prompt: _answer())

    async def __call__(self, endpoint, prompt, timeout=600):
        self.calls.append(prompt)
        return {
            "status_code": 200,
            "answer": self._answer(None, prompt),
            "prompt_tokens": 2000,
            "completion_tokens": 400,
            "usage": {},
        }


def _argv(world, judge_model="claude-sonnet-5-5", extra=()):
    return [
        "--judge-model",
        judge_model,
        "--panel-file",
        str(world["panel_file"]),
        "--seed",
        str(SEED),
        "--states-dir",
        str(world["states"]),
        "--signatures-dir",
        str(world["signatures"]),
        "--zeroshot-dir",
        str(world["zeroshots"]),
        "--out-dir",
        str(world["out"]),
        *extra,
    ]


def _with_panel_file(world, ids=PANEL):
    panel_file = world["states"].parent / "panel.txt"
    panel_file.write_text("\n".join(ids) + "\n", encoding="utf-8")
    return {**world, "panel_file": panel_file}


@pytest.fixture(autouse=True)
def _no_named_route(monkeypatch):
    """The judge's route is replaced: a witness must never need a real key."""
    monkeypatch.setattr(
        jp,
        "resolve_judge_endpoint",
        lambda model: {
            "api_key": "not-a-key",
            "base_url": "https://example.invalid/v1",
            "model_id": model,
            "family": "anthropic",
            "host": "example.invalid",
            "route": "test",
        },
    )


@pytest.fixture(autouse=True)
def _synthetic_documents(monkeypatch):
    """The document loader is replaced: no witness ever reads the corpus.

    The real loader decrypts the encrypted dataset in memory (privacy rule 5)
    — a test touching it would put source text in test output. Every witness
    judges a synthetic document instead.
    """
    monkeypatch.setattr(
        jp,
        "load_document_texts",
        lambda panel: {doc_id: DOCUMENT_TEXT for doc_id in panel},
    )


# ---------------------------------------------------------------------------
# The draw
# ---------------------------------------------------------------------------


class TestTheDraw:
    def test_same_seed_and_document_always_give_the_same_order(self):
        first = [jp.draw_order(doc, SEED) for doc in PANEL]
        second = [jp.draw_order(doc, SEED) for doc in PANEL]
        assert first == second

    def test_the_order_is_drawn_per_document_not_once_for_the_panel(self):
        """A single global order lets a position bias dress up as an effect."""
        draws = {jp.draw_order(f"doc{i:04d}", SEED) for i in range(64)}
        assert draws == {
            True,
            False,
        }, "every document fell on the same side: the draw is not per document"

    def test_positions_are_a_permutation_of_one_and_two(self):
        for doc in PANEL:
            pos = jp.positions(doc, SEED)
            assert pos["pipeline"] in (1, 2)
            assert pos["zeroshot"] in (1, 2)
            assert pos["pipeline"] != pos["zeroshot"]

    def test_positions_match_the_draw(self):
        """The permutation is the draw's, checked against the stdlib directly."""
        for doc in PANEL:
            expected = random.Random(f"{SEED}:{doc}").random() < 0.5
            assert jp.draw_order(doc, SEED) is expected

    def test_a_different_seed_can_change_the_order(self):
        """A seed that changes nothing is a seed that is not read."""
        for doc in PANEL:
            other = jp.draw_order(doc, SEED + 1)
            if other != jp.draw_order(doc, SEED):
                return
        pytest.fail("no document changed side across two seeds — the seed is not read")


# ---------------------------------------------------------------------------
# Why the judge must be another family
# ---------------------------------------------------------------------------


class TestTheJuryIsNotTheAuthor:
    def test_same_family_is_refused_with_both_ids_named(self):
        with pytest.raises(ValueError) as excinfo:
            jp.assert_judge_differs("gpt-5.6-luna", "gpt-5.6-luna")
        message = str(excinfo.value)
        assert "gpt-5.6-luna" in message
        assert "same" in message.lower() or "both" in message.lower()

    def test_another_family_passes_and_returns_both_families(self):
        assert jp.assert_judge_differs("claude-sonnet-5-5", "gpt-5.6-luna") == (
            "anthropic",
            "openai",
        )

    def test_an_unknown_family_raises_instead_of_being_guessed(self):
        with pytest.raises(ValueError):
            jp.model_family("a-model-nobody-priced")

    def test_the_model_of_the_seat_is_judged_by_another_family(self):
        """The free cycles are written by the model served on the seat: its
        routed id has a family, distinct from each judge of the panel, and
        a judge of its own family is still refused."""
        writer = "vllm-myia@swift-1.5-27b"
        assert jp.model_family(writer) == "swift"
        for judge in ("gpt-6-luna", "mmc@MiniMax-M3.1-Flash", "gc@glm-5.4"):
            assert jp.assert_judge_differs(judge, writer)[1] == "swift"
        with pytest.raises(ValueError, match="both swift"):
            jp.assert_judge_differs("swift-1.5-27b", writer)

    def test_the_minimax_judge_has_its_own_family(self):
        """The sidecar serves and echoes ``MiniMax-M3`` (mixed case). The id is
        read case-folded, so the requested and the served forms land on one
        row, and that family differs from the pipeline's and from l6's."""
        assert jp.model_family("MiniMax-M3") == "minimax"
        assert jp.model_family("minimax-m3") == "minimax"
        assert jp.assert_judge_differs(
            "MiniMax-M3", "claude-haiku-5-5", arm_models=("claude-haiku-5-5",)
        ) == ("minimax", "anthropic")
        assert jp.model_family("MiniMax-M3") != jp.model_family("gpt-6-luna")

    def test_a_longer_prefix_wins_over_its_own_shorter_prefix(self, monkeypatch):
        """Longest-first is the MATCH's rule, not the table's declaration order.

        A vendor row added above its own extension (``x-`` before ``x-long-``)
        must not shadow it — the comment said so before the code did (R1140).
        """
        import argumentation_analysis.evaluation.model_family as mf

        monkeypatch.setattr(
            mf,
            "_FAMILY_PREFIXES",
            (("x-", "family_a"), ("x-long-", "family_b")),
        )
        assert mf.model_family("x-long-1") == "family_b"
        assert mf.model_family("x-other-1") == "family_a"

    def test_the_runner_refuses_before_any_call(self, tmp_path):
        """The refusal is a stop, not a warning printed next to a running pass."""
        world = _with_panel_file(make_world(tmp_path))
        judge = FakeJudge()
        with pytest.raises(ValueError):
            asyncio.run(
                jp.run(
                    _argv(world, judge_model="gpt-5.6-luna", extra=("--dry-run",)),
                    judge_call=judge,
                )
            )
        assert judge.calls == []


# ---------------------------------------------------------------------------
# Citations: an item without a findable quote does not exist
# ---------------------------------------------------------------------------


class TestCitations:
    def test_an_invented_citation_drops_the_item_and_is_counted(self):
        kept, dropped = jp.validate_items(
            [
                {
                    "code": "S2",
                    "analysis_quote": "un argument que le document ne contient nulle part",
                    "note": "inventé",
                }
            ],
            PIPELINE_TEXT,
            ZEROSHOT_TEXT,
            DOCUMENT_TEXT,
        )
        assert kept == []
        assert len(dropped) == 1
        assert dropped[0]["code"] == "S2"
        assert dropped[0]["reason"] == "quote_not_in_pipeline_text"

    def test_a_real_citation_survives(self):
        """The control: the same item with a true quote is KEPT.

        Without it, the drop witness would pass on an instrument that drops
        everything.
        """
        kept, dropped = jp.validate_items(
            [
                {
                    "code": "S2",
                    "analysis_quote": "l'accepte dans la semantique preferee",
                }
            ],
            PIPELINE_TEXT,
            ZEROSHOT_TEXT,
            DOCUMENT_TEXT,
        )
        assert dropped == []
        assert len(kept) == 1
        assert kept[0]["code"] == "S2"

    def test_whitespace_and_line_wrapping_do_not_break_a_citation(self):
        wrapped = PIPELINE_TEXT.replace(" ", "\n   ", 3)
        assert jp.is_cited(wrapped, "l'accepte dans la semantique preferee")

    def test_a_paraphrase_is_not_a_citation(self):
        assert not jp.is_cited(
            PIPELINE_TEXT, "le graphe accepte la these alpha dans la semantique stable"
        )

    def test_a_bare_keyword_is_not_a_citation(self):
        """It occurs in every text, so it proves nothing about this one."""
        assert not jp.is_cited(PIPELINE_TEXT, "alpha")

    def test_a_quote_from_the_wrong_side_drops_the_item(self):
        kept, dropped = jp.validate_items(
            [{"code": "S1", "analysis_quote": ZEROSHOT_TEXT}],
            PIPELINE_TEXT,
            ZEROSHOT_TEXT,
            DOCUMENT_TEXT,
        )
        assert kept == []
        assert dropped[0]["reason"] == "quote_not_in_pipeline_text"

    def test_an_m1_needs_only_the_reading_quote(self):
        """An M1 is an ABSENCE: demanding an analysis quote makes it unprovable."""
        kept, dropped = jp.validate_items(
            [
                {
                    "code": "M1",
                    "reading_quote": "ne discute jamais la semantique preferee",
                    "on_central_thesis": True,
                }
            ],
            PIPELINE_TEXT,
            ZEROSHOT_TEXT,
            DOCUMENT_TEXT,
        )
        assert dropped == []
        assert kept[0]["code"] == "M1"

    def test_an_m1_with_no_reading_quote_is_dropped(self):
        kept, dropped = jp.validate_items(
            [{"code": "M1", "analysis_quote": "Le graphe rejette la these alpha"}],
            PIPELINE_TEXT,
            ZEROSHOT_TEXT,
            DOCUMENT_TEXT,
        )
        assert kept == []
        assert dropped[0]["reason"] == "missing_zeroshot_quote"

    def test_an_m2_quotes_all_three_sides(self):
        kept, dropped = jp.validate_items(
            [
                {
                    "code": "M2",
                    "analysis_quote": "Le graphe rejette la these alpha",
                    "reading_quote": "Le document defend la these beta",
                    "document_quote": DOC_QUOTE,
                }
            ],
            PIPELINE_TEXT,
            ZEROSHOT_TEXT,
            DOCUMENT_TEXT,
        )
        assert dropped == []
        assert kept[0]["code"] == "M2"
        assert kept[0]["document_quote"] == DOC_QUOTE

    def test_an_unknown_code_is_dropped_not_kept_under_another_name(self):
        kept, dropped = jp.validate_items(
            [{"code": "S9", "analysis_quote": PIPELINE_TEXT}],
            PIPELINE_TEXT,
            ZEROSHOT_TEXT,
            DOCUMENT_TEXT,
        )
        assert kept == []
        assert dropped[0]["reason"] == "unknown_code"

    # --- #3968: a verbatim quote filed under the WRONG text ----------------
    #
    # The witness is the recorded shape, not an invented one: on c25 the
    # judge l6 filed an exact sentence of the ANALYSIS in the optional
    # ``reading_quote`` of an S item (22 of 111 S items; z2 0 of 146, mf 0 of
    # 254). The words exist, one field over, so the old rule called them
    # fabricated and threw away the surplus with its evidence.

    def test_a_verbatim_analysis_quote_in_the_reading_field_keeps_the_item(self):
        kept, dropped = jp.validate_items(
            [
                {
                    "code": "S3",
                    "analysis_quote": "l'accepte dans la semantique preferee",
                    "reading_quote": "Le graphe rejette la these alpha",
                    "note": "convergence nommee, extrait mal range",
                }
            ],
            PIPELINE_TEXT,
            ZEROSHOT_TEXT,
            DOCUMENT_TEXT,
        )
        assert dropped == []
        assert len(kept) == 1
        assert kept[0]["code"] == "S3"
        # The misfiled side is DISCARDED, not published as the reading's
        # words: the record cannot say the zero-shot wrote the analysis.
        assert kept[0]["zeroshot_quote"] == ""
        assert kept[0]["misplaced_sides"] == [
            {
                "side": "zeroshot",
                "found_in": "pipeline",
                "reason": jp.MISPLACED_QUOTE_SIDE,
            }
        ]

    def test_a_quote_found_in_no_text_still_drops_the_item(self):
        """The relaxation is about a MISFILED quote, never an invented one."""
        kept, dropped = jp.validate_items(
            [
                {
                    "code": "S3",
                    "analysis_quote": "l'accepte dans la semantique preferee",
                    "reading_quote": "une phrase qui n'existe dans aucun des trois",
                }
            ],
            PIPELINE_TEXT,
            ZEROSHOT_TEXT,
            DOCUMENT_TEXT,
        )
        assert kept == []
        assert dropped[0]["reason"] == "quote_not_in_zeroshot_text"

    def test_a_misplaced_quote_does_not_save_a_failing_required_side(self):
        """The item is kept only when its REQUIRED evidence verifies."""
        kept, dropped = jp.validate_items(
            [
                {
                    "code": "S3",
                    "analysis_quote": "un argument que rien ne porte",
                    "reading_quote": "Le graphe rejette la these alpha",
                }
            ],
            PIPELINE_TEXT,
            ZEROSHOT_TEXT,
            DOCUMENT_TEXT,
        )
        assert kept == []
        assert dropped[0]["reason"] == "quote_not_in_pipeline_text"

    def test_the_table_counts_the_discarded_sides_beside_the_drops(self):
        rows = [
            {
                "opaque_id": "aaaa1111",
                "positions": {"pipeline": 1, "zeroshot": 2},
                "state": "PIPELINE_SUPPLIES",
                "reported_state": "PIPELINE_SUPPLIES",
                "kept": [
                    {
                        "code": "S3",
                        "severity": None,
                        "on_central_thesis": False,
                        "pipeline_quote": "l'accepte dans la semantique preferee",
                        "zeroshot_quote": "",
                        "document_quote": "",
                        "misplaced_sides": [
                            {
                                "side": "zeroshot",
                                "found_in": "pipeline",
                                "reason": jp.MISPLACED_QUOTE_SIDE,
                            }
                        ],
                        "note": "",
                    }
                ],
                "dropped": [],
                "style_notes": [],
                "conclusion": "",
                "costs": {},
            }
        ]
        table = jp.render_table(
            rows,
            {
                "judge_model": "claude-sonnet-5-5",
                "judge_family": "anthropic",
                "pipeline_model": "gpt-5.6-luna",
                "pipeline_family": "openai",
                "seed": SEED,
                "judge_temperature": None,
                "command": "cmd",
            },
        )
        assert "**1** citation(s) verbatim" in table
        assert "reading_quote" not in table  # no internal field name leaks
        assert "misplaced_quote_side" in table


class TestReverify3968:
    """The free route a rule change takes over recorded passes.

    A stored row carries its own ``answer``, so the citation rule can be run
    again on it: no call, no new series, and the before/after is written on
    the row instead of claimed in prose.
    """

    _TEXTS = {"aaaa1111": (PIPELINE_TEXT, ZEROSHOT_TEXT, DOCUMENT_TEXT)}

    def _stored_row(self, answer, state="PARITY"):
        """What the OLD rule left: the item dropped as fabricated."""
        return {
            "opaque_id": "aaaa1111",
            "positions": {"pipeline": 1, "zeroshot": 2},
            "state": state,
            "reported_state": "PIPELINE_SUPPLIES",
            "kept": [],
            "dropped": [
                {"index": 0, "code": "S3", "reason": "quote_not_in_zeroshot_text"}
            ],
            "style_notes": [],
            "conclusion": "",
            "answer": answer,
        }

    def test_a_stored_row_is_reverified_from_its_own_answer(self):
        row = self._stored_row(
            _answer(
                items=[
                    {
                        "code": "S3",
                        "analysis_quote": "l'accepte dans la semantique preferee",
                        "reading_quote": "Le graphe rejette la these alpha",
                    }
                ]
            )
        )
        (rewritten,) = jp.reverify_rows([row], self._TEXTS)
        assert len(rewritten["kept"]) == 1
        assert rewritten["dropped"] == []
        assert rewritten["state"] == "PIPELINE_SUPPLIES"
        assert rewritten["reverification"] == {
            "rule": "3968",
            "kept_before": 0,
            "kept_after": 1,
            "dropped_before": 1,
            "dropped_after": 0,
            "misplaced_sides": 1,
            "state_before": "PARITY",
            "state_after": "PIPELINE_SUPPLIES",
        }

    def test_second_reverification_preserves_original_before_values(self):
        row = self._stored_row(
            _answer(items=[{"code": "S3", "analysis_quote": PIPELINE_TEXT}])
        )
        jp.reverify_rows([row], self._TEXTS)
        first = dict(row["reverification"])
        jp.reverify_rows([row], self._TEXTS)
        assert row["reverification"] == first
        assert first["kept_before"] == 0
        assert first["dropped_before"] == 1
        assert first["state_before"] == "PARITY"

    def test_a_refused_row_is_left_exactly_as_it_was(self):
        """A row refused for the model that served it has no verified items."""
        row = {
            "opaque_id": "aaaa1111",
            "state": "UNPARSED",
            "kept": [],
            "dropped": [
                {"index": None, "code": None, "reason": "served_by_other_family"}
            ],
            "answer": _answer(items=[{"code": "S1", "analysis_quote": PIPELINE_TEXT}]),
        }
        (rewritten,) = jp.reverify_rows([row], self._TEXTS)
        assert "reverification" not in rewritten
        assert rewritten["state"] == "UNPARSED"
        assert rewritten["kept"] == []

    def test_an_invented_quote_is_still_dropped_on_reverification(self):
        """The control: the free route is the same rule, not a looser one."""
        row = self._stored_row(
            _answer(
                items=[
                    {
                        "code": "S3",
                        "analysis_quote": "l'accepte dans la semantique preferee",
                        "reading_quote": "une phrase qui n'existe dans aucun des trois",
                    }
                ]
            ),
            state="PARITY",
        )
        (rewritten,) = jp.reverify_rows([row], self._TEXTS)
        assert rewritten["kept"] == []
        assert rewritten["dropped"][0]["reason"] == "quote_not_in_zeroshot_text"
        assert rewritten["state"] == "PARITY"


class TestTheReverifyRouteCallsNoJudge:
    """``judge_panel.py --reverify`` end to end, on the recorded shape."""

    _MISFILED = {
        "code": "S3",
        "analysis_quote": "l'accepte dans la semantique preferee",
        "reading_quote": "Le graphe rejette la these alpha",
    }

    def _pass_as_the_old_rule_left_it(self, tmp_path, with_meta):
        """Rows and table as the pass wrote them: the item dropped as
        fabricated, and — for a pass from before #3417 — no meta beside them."""
        out = tmp_path / "out"
        out.mkdir()
        for doc in PANEL:
            row = {
                "opaque_id": doc,
                "positions": jp.positions(doc, SEED),
                "state": "PARITY",
                "reported_state": "PIPELINE_SUPPLIES",
                "kept": [],
                "dropped": [
                    {"index": 0, "code": "S3", "reason": "quote_not_in_zeroshot_text"}
                ],
                "style_notes": [],
                "conclusion": "",
                "costs": {"pipeline": 0.01, "zeroshot": 0.001},
                "answer": _answer(items=[self._MISFILED]),
            }
            (out / f"{doc}.json").write_text(json.dumps(row), encoding="utf-8")
        (out / "TABLE.md").write_text(
            "# Table de verdicts — juge à l'aveugle (#3375)\n\n"
            "- Juge : `claude-sonnet-5-5` (famille `anthropic`)\n"
            "- Commande : `recorded`\n\n## Par document\n\nold body\n",
            encoding="utf-8",
        )
        if with_meta:
            _write_json(
                out / jp.META_FILENAME,
                {
                    "judge_model": "claude-sonnet-5-5",
                    "judge_family": "anthropic",
                    "pipeline_model": "gpt-5.6-luna",
                    "pipeline_family": "openai",
                    "seed": SEED,
                    "judge_temperature": None,
                    "command": "recorded",
                },
            )
        return out

    def _add_fingerprints(self, world, out):
        path = out / jp.META_FILENAME
        meta = json.loads(path.read_text(encoding="utf-8"))
        texts = jp.panel_texts(
            PANEL, world["states"], world["signatures"], world["zeroshots"]
        )
        meta["pipeline_run"] = {
            "input_fingerprint": {
                doc: hashlib.sha256(texts[doc][0].encode("utf-8")).hexdigest()
                for doc in PANEL
            }
        }
        _write_json(path, meta)

    def _reverify(self, world, out, destination=None):
        destination = destination or out.parent / "verified"
        argv = [
            "--reverify",
            "--reverify-output",
            str(destination),
            "--panel-file",
            str(world["panel_file"]),
            "--out-dir",
            str(out),
            "--states-dir",
            str(world["states"]),
            "--signatures-dir",
            str(world["signatures"]),
            "--zeroshot-dir",
            str(world["zeroshots"]),
        ]
        # No judge: a re-verification that reached one would raise here.
        return asyncio.run(jp.run(argv, judge_call=None))

    def test_the_rows_are_reverified_and_the_old_table_kept(self, tmp_path):
        world = _with_panel_file(make_world(tmp_path))
        source = self._pass_as_the_old_rule_left_it(tmp_path, True)
        self._add_fingerprints(world, source)
        before = {p.name: p.read_bytes() for p in source.iterdir()}
        assert self._reverify(world, source) == 0
        assert before == {p.name: p.read_bytes() for p in source.iterdir()}
        out = tmp_path / "verified"
        assert self._reverify(world, out, tmp_path / "verified_again") == 0
        for doc in PANEL:
            row = json.loads((out / f"{doc}.json").read_text(encoding="utf-8"))
            assert row["state"] == "PIPELINE_SUPPLIES"
            assert len(row["kept"]) == 1
            assert row["kept"][0]["zeroshot_quote"] == ""
            assert row["reverification"]["state_before"] == "PARITY"
            assert row["reverification"]["kept_before"] == 0
            assert row["reverification"]["kept_after"] == 1
        preserved = (out / "TABLE.before-reverify.md").read_text(encoding="utf-8")
        assert "old body" in preserved
        table = (out / "TABLE.md").read_text(encoding="utf-8")
        assert "old body" not in table
        assert table.startswith("# Table de verdicts — juge à l'aveugle (#3375)")
        assert "- Commande : `recorded`" in table
        assert "Re-vérifié sans appel du juge" in table
        assert "**3** citation(s) verbatim" in table
        assert "misplaced_quote_side" in table
        assert (
            json.loads((out / jp.META_FILENAME).read_text())["reverified_rule"]
            == jp.REVERIFY_RULE
        )
        for doc in PANEL:
            first = json.loads((out / f"{doc}.json").read_text())
            second = json.loads(
                (tmp_path / "verified_again" / f"{doc}.json").read_text()
            )
            assert first["reverification"] == second["reverification"]

    @pytest.mark.parametrize(
        "problem",
        [
            "missing_meta",
            "missing_fingerprint",
            "wrong_fingerprint",
            "consensus",
            "no_meta_or_table",
        ],
    )
    def test_unproven_input_is_refused_without_writes(self, tmp_path, problem):
        world = _with_panel_file(make_world(tmp_path))
        source = self._pass_as_the_old_rule_left_it(tmp_path, True)
        self._add_fingerprints(world, source)
        meta_path = source / jp.META_FILENAME
        meta = json.loads(meta_path.read_text())
        if problem in ("missing_meta", "no_meta_or_table"):
            meta_path.unlink()
            if problem == "no_meta_or_table":
                (source / "TABLE.md").unlink()
        else:
            if problem == "missing_fingerprint":
                del meta["pipeline_run"]["input_fingerprint"]
            elif problem == "wrong_fingerprint":
                meta["pipeline_run"]["input_fingerprint"][PANEL[0]] = "bad"
            else:
                meta["consensus_of"] = ["a", "b"]
            _write_json(meta_path, meta)
        before = {p.name: p.read_bytes() for p in source.iterdir()}
        with pytest.raises(SystemExit):
            self._reverify(world, source)
        assert before == {p.name: p.read_bytes() for p in source.iterdir()}
        assert not (tmp_path / "verified").exists()

    def test_two_read_modes_are_refused_before_any_work(self, tmp_path):
        world = _with_panel_file(make_world(tmp_path))
        out = self._pass_as_the_old_rule_left_it(tmp_path, True)
        argv = [
            "--reverify",
            "--rerender",
            "--panel-file",
            str(world["panel_file"]),
            "--out-dir",
            str(out),
        ]
        with pytest.raises(SystemExit):
            asyncio.run(jp.run(argv, judge_call=None))
        # Nothing was rewritten: the refusal came before the rows were read.
        row = json.loads((out / f"{PANEL[0]}.json").read_text(encoding="utf-8"))
        assert row["state"] == "PARITY"
        assert not (out / "TABLE.before-reverify.md").exists()


class TestADesignatedRenderingIsProvenByTheFingerprint:
    """``--designated-pipeline-texts``: a rendering another renderer produced
    is used where — and only where — it reproduces the recorded fingerprint
    (#3968; #3932 re-rendered the non-argumentative notice)."""

    #: What an earlier renderer printed after today's full-text section.
    EARLIER_SUFFIX = "\n\nNotice d'un rendu anterieur."

    def _pass(self, tmp_path):
        world = _with_panel_file(make_world(tmp_path))
        return world, self._source(tmp_path)

    def _source(self, tmp_path, name="out"):
        """The rows and table as the old rule left them, in ``<tmp>/<name>``."""
        holder = TestTheReverifyRouteCallsNoJudge()
        if name == "out":
            return holder._pass_as_the_old_rule_left_it(tmp_path, True)
        staging = tmp_path / f"_staging_{name}"
        staging.mkdir()
        built = holder._pass_as_the_old_rule_left_it(staging, True)
        moved = tmp_path / name
        shutil.move(str(built), str(moved))
        staging.rmdir()
        return moved

    def _read(self, world, doc):
        state = json.loads(
            (world["states"] / f"state_full_{doc}.json").read_text(encoding="utf-8")
        )
        signature = json.loads(
            (world["signatures"] / f"signature_{doc}.json").read_text(encoding="utf-8")
        )
        return state, signature

    def _earlier_text(self, world, doc):
        state, signature = self._read(world, doc)
        state["state"]["act1_framing"] += self.EARLIER_SUFFIX
        return jp.pipeline_text_from_state(state, signature)

    def _todays_text(self, world, doc):
        state, signature = self._read(world, doc)
        return jp.pipeline_text_from_state(state, signature)

    @staticmethod
    def _fingerprint(text):
        return hashlib.sha256(text.encode("utf-8")).hexdigest()

    def _judged(self, out, fingerprints):
        meta_path = out / jp.META_FILENAME
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        meta["pipeline_run"] = {"input_fingerprint": fingerprints}
        _write_json(meta_path, meta)

    def _fingerprints_of(self, world, earlier):
        """The pass judged the EARLIER rendering on ``earlier``, today's on
        the rest."""
        return {
            doc: self._fingerprint(
                self._earlier_text(world, doc)
                if doc in earlier
                else self._todays_text(world, doc)
            )
            for doc in PANEL
        }

    def _designated(self, tmp_path, texts):
        directory = tmp_path / "designated"
        directory.mkdir()
        for doc, text in texts.items():
            # Bytes, as an operator dumps a rendering: no newline translation.
            (directory / f"{doc}.txt").write_bytes(text.encode("utf-8"))
        return directory

    def _argv(self, world, out, destination, designated=None, extra=()):
        argv = [
            "--reverify",
            "--reverify-output",
            str(destination),
            "--panel-file",
            str(world["panel_file"]),
            "--out-dir",
            str(out),
            "--states-dir",
            str(world["states"]),
            "--signatures-dir",
            str(world["signatures"]),
            "--zeroshot-dir",
            str(world["zeroshots"]),
        ]
        if designated is not None:
            argv += ["--designated-pipeline-texts", str(designated)]
        return [*argv, *extra]

    def _run(self, argv):
        # No judge: a re-verification that reached one would raise here.
        return asyncio.run(jp.run(argv, judge_call=None))

    @staticmethod
    def _bytes(out):
        return {p.name: p.read_bytes() for p in out.iterdir() if p.is_file()}

    def test_an_earlier_rendering_is_refused_today_and_proven_by_a_designated_text(
        self, tmp_path
    ):
        world, source = self._pass(tmp_path)
        self._judged(source, self._fingerprints_of(world, PANEL))
        before = self._bytes(source)
        destination = tmp_path / "verified"
        # Today's renderer does not rebuild what this pass judged: refused,
        # and the pass is never re-verified on today's text.
        with pytest.raises(SystemExit) as refused:
            self._run(self._argv(world, source, destination))
        assert str(source) in str(refused.value)
        assert f"{PANEL[0]} (fingerprint not reproduced by: rebuilt)" in str(
            refused.value
        )
        assert not destination.exists()
        assert self._bytes(source) == before
        # The rendering the pass judged, designated: accepted, by fingerprint.
        designated = self._designated(
            tmp_path, {doc: self._earlier_text(world, doc) for doc in PANEL}
        )
        assert self._run(self._argv(world, source, destination, designated)) == 0
        assert self._bytes(source) == before
        meta = json.loads((destination / jp.META_FILENAME).read_text(encoding="utf-8"))
        assert meta["reverification_input"]["pipeline_text_source"] == {
            doc: jp.DESIGNATED_SOURCE for doc in PANEL
        }
        row = json.loads((destination / f"{PANEL[0]}.json").read_text(encoding="utf-8"))
        assert row["state"] == "PIPELINE_SUPPLIES"
        assert len(row["kept"]) == 1

    def test_a_designated_text_is_used_only_where_it_reproduces_the_fingerprint(
        self, tmp_path
    ):
        world, source = self._pass(tmp_path)
        # Judged: the earlier rendering on the first document, today's on the
        # other two. Designated: the earlier rendering on the first and the
        # third, today's on the second.
        self._judged(source, self._fingerprints_of(world, PANEL[:1]))
        destination = tmp_path / "verified"
        designated = self._designated(
            tmp_path,
            {
                PANEL[0]: self._earlier_text(world, PANEL[0]),
                PANEL[1]: self._todays_text(world, PANEL[1]),
                PANEL[2]: self._earlier_text(world, PANEL[2]),
            },
        )
        assert self._run(self._argv(world, source, destination, designated)) == 0
        meta = json.loads((destination / jp.META_FILENAME).read_text(encoding="utf-8"))
        # The third document was judged on today's rendering: the designated
        # text does not reproduce it, and is not used for it. On the second
        # the two renderings are the same text: the record says so.
        assert meta["reverification_input"]["pipeline_text_source"] == {
            PANEL[0]: jp.DESIGNATED_SOURCE,
            PANEL[1]: jp.BOTH_SOURCES,
            PANEL[2]: jp.REBUILT_SOURCE,
        }

    def test_a_document_no_text_reproduces_is_refused_and_named(self, tmp_path):
        world, source = self._pass(tmp_path)
        fingerprints = self._fingerprints_of(world, PANEL[:1])
        # A third rendering, which neither side holds.
        fingerprints[PANEL[0]] = hashlib.sha256(b"never rendered").hexdigest()
        self._judged(source, fingerprints)
        before = self._bytes(source)
        destination = tmp_path / "verified"
        designated = self._designated(
            tmp_path, {doc: self._earlier_text(world, doc) for doc in PANEL}
        )
        with pytest.raises(SystemExit) as refused:
            self._run(self._argv(world, source, destination, designated))
        assert str(source) in str(refused.value)
        assert f"{PANEL[0]} (fingerprint not reproduced by: designated, rebuilt)" in (
            str(refused.value)
        )
        assert self._bytes(source) == before
        # Nothing was left behind: no destination, no staging directory.
        assert not destination.exists()
        assert not [p for p in tmp_path.iterdir() if p.name.startswith(".verified")]

    def test_a_missing_fingerprint_for_one_document_is_refused_by_name(self, tmp_path):
        world, source = self._pass(tmp_path)
        fingerprints = self._fingerprints_of(world, ())
        del fingerprints[PANEL[1]]
        self._judged(source, fingerprints)
        with pytest.raises(SystemExit) as refused:
            self._run(self._argv(world, source, tmp_path / "verified"))
        assert f"{PANEL[1]} (no fingerprint recorded)" in str(refused.value)
        assert not (tmp_path / "verified").exists()

    def test_a_destination_inside_the_pass_is_refused_without_writes(self, tmp_path):
        world = _with_panel_file(make_world(tmp_path))
        source = self._source(tmp_path)
        self._judged(source, self._fingerprints_of(world, ()))
        before = {p.name for p in source.iterdir()}
        with pytest.raises(SystemExit) as refused:
            self._run(self._argv(world, source, source / "verified"))
        assert "lies inside the pass" in str(refused.value)
        assert {p.name for p in source.iterdir()} == before

    def test_a_failed_write_leaves_no_destination(self, tmp_path, monkeypatch):
        world = _with_panel_file(make_world(tmp_path))
        source = self._source(tmp_path)
        self._judged(source, self._fingerprints_of(world, ()))
        real_write_text = Path.write_text

        def failing_write_text(self, data, *args, **kwargs):
            if self.name == "TABLE.md" and self.parent.name.startswith(".verified"):
                raise OSError("disk full")
            return real_write_text(self, data, *args, **kwargs)

        monkeypatch.setattr(Path, "write_text", failing_write_text)
        destination = tmp_path / "verified"
        with pytest.raises(OSError):
            self._run(self._argv(world, source, destination))
        assert not destination.exists()
        assert not [p for p in tmp_path.iterdir() if p.name.startswith(".verified")]

    def test_a_malformed_reverification_block_is_refused_without_writes(self, tmp_path):
        world = _with_panel_file(make_world(tmp_path))
        source = self._source(tmp_path)
        self._judged(source, self._fingerprints_of(world, ()))
        path = source / f"{PANEL[0]}.json"
        row = json.loads(path.read_text(encoding="utf-8"))
        row["reverification"] = ["not", "an", "object"]
        path.write_text(json.dumps(row), encoding="utf-8")
        before = self._bytes(source)
        with pytest.raises(SystemExit) as refused:
            self._run(self._argv(world, source, tmp_path / "verified"))
        assert f"row {PANEL[0]}" in str(refused.value)
        assert self._bytes(source) == before
        assert not (tmp_path / "verified").exists()

    def test_compare_with_writes_the_stability_report_into_the_destination(
        self, tmp_path
    ):
        world, source = self._pass(tmp_path)
        self._judged(source, self._fingerprints_of(world, ()))
        other = self._source(tmp_path, name="other")
        self._judged(other, self._fingerprints_of(world, ()))
        before = self._bytes(source)
        destination = tmp_path / "verified"
        assert (
            self._run(
                self._argv(
                    world, source, destination, extra=["--compare-with", str(other)]
                )
            )
            == 0
        )
        report = json.loads(
            (destination / "STABILITY.json").read_text(encoding="utf-8")
        )
        assert report["name_a"] == "verified"
        assert report["name_b"] == "other"
        assert (destination / "STABILITY.md").exists()
        # The input pass is never written to: the report is the destination's.
        assert self._bytes(source) == before
        assert not (other / "STABILITY.md").exists()

    def test_a_designated_directory_that_is_not_one_is_refused_before_any_work(
        self, tmp_path
    ):
        world, source = self._pass(tmp_path)
        self._judged(source, self._fingerprints_of(world, ()))
        before = self._bytes(source)
        with pytest.raises(SystemExit):
            self._run(
                self._argv(world, source, tmp_path / "verified", tmp_path / "absent")
            )
        assert self._bytes(source) == before
        assert not (tmp_path / "verified").exists()


class TestPanelTexts:
    """The three texts a re-verification reads, and what it refuses."""

    def test_the_three_texts_come_from_the_pass_own_inputs(self, tmp_path):
        world = make_world(tmp_path)
        texts = jp.panel_texts(
            list(PANEL),
            world["states"],
            world["signatures"],
            world["zeroshots"],
        )
        assert set(texts) == set(PANEL)
        for pipeline_text, zeroshot_text, document_text in texts.values():
            assert "Le graphe rejette la these alpha" in pipeline_text
            assert zeroshot_text == ZEROSHOT_TEXT
            assert document_text == DOCUMENT_TEXT

    def test_a_document_the_corpus_does_not_carry_is_refused(self, tmp_path):
        world = make_world(tmp_path)
        with pytest.raises(SystemExit) as refused:
            jp.panel_texts(
                list(PANEL) + ["zzzz9999"],
                world["states"],
                world["signatures"],
                world["zeroshots"],
            )
        assert "zzzz9999" in str(refused.value)

    def test_an_empty_zero_shot_answer_is_refused(self, tmp_path):
        world = make_world(tmp_path)
        _write_json(world["zeroshots"] / f"{PANEL[0]}.json", {"answer": ""})
        with pytest.raises(SystemExit, match="no zero-shot answer"):
            jp.panel_texts(
                list(PANEL), world["states"], world["signatures"], world["zeroshots"]
            )

    def test_a_failed_zero_shot_request_is_refused_as_such(self, tmp_path):
        # #3968 — the arm's own record says the request did not succeed
        # (run_zeroshot_arm writes ``status_code`` and no answer): a wrong arm
        # output, named as the failure it is.
        world = make_world(tmp_path)
        _write_json(
            world["zeroshots"] / f"{PANEL[1]}.json",
            {"status_code": 503, "error_body_head": "upstream unavailable"},
        )
        with pytest.raises(SystemExit, match="zero-shot request failed: HTTP 503"):
            jp.panel_texts(
                list(PANEL), world["states"], world["signatures"], world["zeroshots"]
            )

    def test_a_zero_shot_record_that_says_it_succeeded_is_read(self, tmp_path):
        # Control for the witness above: the status of a request that
        # succeeded is not a failure.
        world = make_world(tmp_path)
        record = json.loads(
            (world["zeroshots"] / f"{PANEL[1]}.json").read_text(encoding="utf-8")
        )
        record["status_code"] = 200
        record["finish_reason"] = "stop"
        _write_json(world["zeroshots"] / f"{PANEL[1]}.json", record)
        texts = jp.panel_texts(
            list(PANEL), world["states"], world["signatures"], world["zeroshots"]
        )
        assert texts[PANEL[1]][1] == ZEROSHOT_TEXT

    def test_a_document_without_an_arm_output_is_refused(self, tmp_path):
        world = make_world(tmp_path)
        (world["zeroshots"] / f"{PANEL[0]}.json").unlink()
        with pytest.raises(SystemExit) as refused:
            jp.panel_texts(
                list(PANEL),
                world["states"],
                world["signatures"],
                world["zeroshots"],
            )
        assert "no zero-shot answer" in str(refused.value)


# ---------------------------------------------------------------------------
# Severity is the runner's rule, not the judge's opinion
# ---------------------------------------------------------------------------


class TestSeverity:
    def test_m2_is_always_severe(self):
        assert jp.severity_of("M2") == "severe"
        assert jp.severity_of("M2", on_central_thesis=False) == "severe"

    def test_m1_on_the_central_thesis_is_severe(self):
        assert jp.severity_of("M1", on_central_thesis=True) == "severe"

    def test_m1_elsewhere_is_moderate(self):
        assert jp.severity_of("M1", on_central_thesis=False) == "moderate"

    def test_a_supply_has_no_severity(self):
        for code in ("S1", "S2", "S3", "S4", "S5"):
            assert jp.severity_of(code) is None


# ---------------------------------------------------------------------------
# The judge's answer
# ---------------------------------------------------------------------------


class TestTheAnswer:
    def test_bare_json_parses(self):
        assert jp.parse_judge_answer('{"state":"PARITY"}')["state"] == "PARITY"

    def test_json_wrapped_in_prose_parses(self):
        answer = 'Voici mon verdict.\n```json\n{"state":"PARITY"}\n```\nFin.'
        assert jp.parse_judge_answer(answer)["state"] == "PARITY"

    def test_nested_objects_do_not_truncate_the_parse(self):
        answer = '{"state":"PARITY","items":[{"code":"S1"}]}'
        parsed = jp.parse_judge_answer(answer)
        assert parsed["items"] == [{"code": "S1"}]

    def test_an_unreadable_answer_is_counted_not_coerced(self):
        row = jp._judge_one(
            "doc0", PIPELINE_TEXT, ZEROSHOT_TEXT, DOCUMENT_TEXT, SEED, "je ne sais pas"
        )
        assert row["state"] == "UNPARSED"
        assert row["kept"] == []
        assert row["dropped"][0]["code"] is None

    def test_an_unknown_state_is_not_silently_mapped_to_parity(self):
        row = jp._judge_one(
            "doc0",
            PIPELINE_TEXT,
            ZEROSHOT_TEXT,
            DOCUMENT_TEXT,
            SEED,
            _answer(state="PROBABLY_FINE"),
        )
        assert row["state"] == "UNPARSED"

    def test_the_identification_is_compared_with_the_draw(self):
        doc = PANEL[0]
        drawn_first = jp.positions(doc, SEED)["pipeline"] == 1
        row_one = jp._judge_one(
            doc,
            PIPELINE_TEXT,
            ZEROSHOT_TEXT,
            DOCUMENT_TEXT,
            SEED,
            _answer(identification="1"),
        )
        row_two = jp._judge_one(
            doc,
            PIPELINE_TEXT,
            ZEROSHOT_TEXT,
            DOCUMENT_TEXT,
            SEED,
            _answer(identification="2"),
        )
        assert row_one["identification_ok"] is drawn_first
        assert row_two["identification_ok"] is (not drawn_first)


# ---------------------------------------------------------------------------
# The prompt
# ---------------------------------------------------------------------------


class TestThePrompt:
    def test_no_arm_label_is_used(self):
        prompt = jp.build_judge_prompt(ZEROSHOT_TEXT, PIPELINE_TEXT, DOCUMENT_TEXT)
        assert "zeroshot_2841" not in prompt
        assert "zero-shot" not in prompt.lower()

    def test_the_prompt_never_says_which_position_is_which(self):
        prompt = jp.build_judge_prompt(ZEROSHOT_TEXT, PIPELINE_TEXT, DOCUMENT_TEXT)
        assert "Texte 1 est" not in prompt
        assert "Texte 2 est" not in prompt
        assert prompt.count("## Texte 1") == 1
        assert prompt.count("## Texte 2") == 1

    def test_both_texts_are_carried_verbatim(self):
        prompt = jp.build_judge_prompt(ZEROSHOT_TEXT, PIPELINE_TEXT, DOCUMENT_TEXT)
        assert ZEROSHOT_TEXT in prompt
        assert PIPELINE_TEXT in prompt

    def test_the_roles_are_described_so_the_codes_are_answerable(self):
        prompt = jp.build_judge_prompt(ZEROSHOT_TEXT, PIPELINE_TEXT, DOCUMENT_TEXT)
        assert "analyse multi-méthodes" in prompt
        assert "lecture en un seul passage" in prompt

    def test_the_citation_rule_is_stated(self):
        prompt = jp.build_judge_prompt(ZEROSHOT_TEXT, PIPELINE_TEXT, DOCUMENT_TEXT)
        assert "mot pour mot" in prompt

    def test_style_is_explicitly_not_a_gap(self):
        prompt = jp.build_judge_prompt(ZEROSHOT_TEXT, PIPELINE_TEXT, DOCUMENT_TEXT)
        assert "forme" in prompt and "pas un M" in prompt

    def test_the_texts_land_in_the_drawn_order(self):
        doc = PANEL[0]
        pos = jp.positions(doc, SEED)
        prompt = jp.build_judge_prompt(
            *(
                (PIPELINE_TEXT, ZEROSHOT_TEXT)
                if pos["pipeline"] == 1
                else (ZEROSHOT_TEXT, PIPELINE_TEXT)
            ),
            DOCUMENT_TEXT,
        )
        first_body = PIPELINE_TEXT if pos["pipeline"] == 1 else ZEROSHOT_TEXT
        assert prompt.index(first_body) < prompt.index(
            ZEROSHOT_TEXT if pos["pipeline"] == 1 else PIPELINE_TEXT
        )


# ---------------------------------------------------------------------------
# The source document — a third block, quoted by its own field
# ---------------------------------------------------------------------------


class TestTheDocument:
    def test_the_document_block_rides_in_the_prompt(self):
        """Without the source, the single-pass reading is the oracle of the
        M2s it itself produced — the judge must read what is contradicted."""
        prompt = jp.build_judge_prompt(PIPELINE_TEXT, ZEROSHOT_TEXT, DOCUMENT_TEXT)
        assert prompt.count("## Document") == 1
        assert DOCUMENT_TEXT in prompt

    def test_the_document_is_not_a_third_contender(self):
        """The document is the source, not a third analysis: exactly two
        numbered texts, and the M2 rule names the document line."""
        prompt = jp.build_judge_prompt(PIPELINE_TEXT, ZEROSHOT_TEXT, DOCUMENT_TEXT)
        assert prompt.count("## Texte 1") == 1
        assert prompt.count("## Texte 2") == 1
        assert "document_quote" in prompt

    def test_a_fabricated_document_quote_drops_the_item(self):
        kept, dropped = jp.validate_items(
            [
                {
                    "code": "M2",
                    "analysis_quote": "Le graphe rejette la these alpha",
                    "reading_quote": "Le document defend la these beta",
                    "document_quote": "une ligne que le document n'a jamais portee",
                }
            ],
            PIPELINE_TEXT,
            ZEROSHOT_TEXT,
            DOCUMENT_TEXT,
        )
        assert kept == []
        assert dropped[0]["reason"] == "quote_not_in_document_text"

    def test_an_m2_without_a_document_quote_is_dropped(self):
        """An M2 the source cannot be shown to contradict is an opinion."""
        kept, dropped = jp.validate_items(
            [
                {
                    "code": "M2",
                    "analysis_quote": "Le graphe rejette la these alpha",
                    "reading_quote": "Le document defend la these beta",
                }
            ],
            PIPELINE_TEXT,
            ZEROSHOT_TEXT,
            DOCUMENT_TEXT,
        )
        assert kept == []
        assert dropped[0]["reason"] == "missing_document_quote"

    def test_a_true_m2_with_its_document_line_survives(self):
        kept, dropped = jp.validate_items(
            [
                {
                    "code": "M2",
                    "analysis_quote": "Le graphe rejette la these alpha",
                    "reading_quote": "Le document defend la these beta",
                    "document_quote": DOC_QUOTE,
                }
            ],
            PIPELINE_TEXT,
            ZEROSHOT_TEXT,
            DOCUMENT_TEXT,
        )
        assert dropped == []
        assert kept[0]["code"] == "M2"
        assert kept[0]["document_quote"] == DOC_QUOTE

    def test_a_fabricated_document_quote_drops_even_a_code_that_does_not_require_one(
        self,
    ):
        """Required only for M2, VERIFIED wherever present: an invented
        citation is an invented citation, whatever code carries it."""
        kept, dropped = jp.validate_items(
            [
                {
                    "code": "S2",
                    "analysis_quote": "l'accepte dans la semantique preferee",
                    "document_quote": "le deficit a triple en 2004",
                }
            ],
            PIPELINE_TEXT,
            ZEROSHOT_TEXT,
            DOCUMENT_TEXT,
        )
        assert kept == []
        assert dropped[0]["reason"] == "quote_not_in_document_text"

    def test_an_s_item_with_a_true_document_quote_keeps_it(self):
        """Accepted for S*: the quote strengthens the item and is recorded."""
        kept, dropped = jp.validate_items(
            [
                {
                    "code": "S2",
                    "analysis_quote": "l'accepte dans la semantique preferee",
                    "document_quote": DOC_QUOTE,
                }
            ],
            PIPELINE_TEXT,
            ZEROSHOT_TEXT,
            DOCUMENT_TEXT,
        )
        assert dropped == []
        assert kept[0]["document_quote"] == DOC_QUOTE


# ---------------------------------------------------------------------------
# The judged text IS the fiche's text — one producer, two callers
# ---------------------------------------------------------------------------


def _facts(opaque_id, classification=None, outcome=None):
    """The fiche's facts dict, minimal but complete for render_fiche."""
    return {
        "title": "Titre synthetique",
        "speaker": "Orateur synthetique",
        "year": "2001",
        "opaque_id": opaque_id,
        "workflow": "standard",
        "status": "ok",
        "chars": 300,
        "args": 2,
        "fallacies": 1,
        "fol": 3,
        "pl": 1,
        "modal": 0,
        "wall_s": 12.0,
        "calls": 5,
        "cost": 0.0123,
        "reading_window_status": None,
        "restitution_acts_degraded": None,
        "classification": classification,
        "outcome": outcome or {},
    }


class TestTheJudgedTextIsTheFiche:
    def _fiche_section(self, tmp_path, state, signature, facts):
        from scripts.dataset import render_campaign_reading_folder as rcr

        zeroshot = {
            "answer": ZEROSHOT_TEXT,
            "elapsed_seconds": 4,
            "usage": {"prompt_tokens": 10, "completion_tokens": 5},
            "provenance": {"model": "gpt-5.6-luna", "git_head": "deadbeef"},
        }
        fiche = rcr.render_fiche(
            facts, state, zeroshot, "deadbeef", "gpt-5.6-luna", "cmd"
        )
        head = "## Le pipeline, en texte intégral\n\n"
        tail = "\n## La réponse zero-shot, intégrale"
        start = fiche.index(head) + len(head)
        return fiche[start : fiche.index(tail)]

    def test_the_judged_text_is_what_the_fiche_prints(self, tmp_path):
        """The judge reads the SAME string the reader reads — headings,
        placeholders and all. A second copy diverges (that is how the
        non-argumentative document reached the judge empty)."""
        state = {
            "state": {
                "act1_framing": PIPELINE_TEXT,
                "interpretive_question": "Quelle premisse reste sans appui ?",
            }
        }
        signature = {"opaque_id": "aaaa1111"}
        section = self._fiche_section(tmp_path, state, signature, _facts("aaaa1111"))
        assert section == jp.pipeline_text_from_state(state, signature)
        # and the section really carries the fiche's shapes, not bare blocks
        assert "### Acte I — cadrage" in section
        assert "*(absent de l'état" in section  # act II missing → placeholder

    def test_a_non_argumentative_document_is_not_judged_as_an_empty_text(
        self, tmp_path
    ):
        """#3278: the terminal classification is a READER-facing sentence —
        the judge that does not see it cannot even see why there is nothing.

        #3392: the reader's sentence is the French paragraph built from the
        recorded material. The batch runner's English line left the reader's
        surface (and with it the judge's text); it stays in the log.
        """
        state = {"state": {"act1_framing": "", "raw_text": "x" * 300}}
        signature = {
            "opaque_id": "aaaa1111",
            "document_classification": "non_argumentative",
            "outcome": {"status": "non_argumentative", "phase": "extraction"},
        }
        judged = jp.pipeline_text_from_state(state, signature)
        assert (
            judged.strip()
        ), "the judged text of a non-argumentative document is EMPTY"
        assert "non-argumentatif" in judged
        assert "n'a pas été lu comme une argumentation" in judged
        assert "classified non-argumentative" not in judged

    def test_the_non_argumentative_fiche_section_is_the_judged_text(self, tmp_path):
        state = {"state": {"act1_framing": "", "raw_text": "x" * 300}}
        signature = {
            "opaque_id": "aaaa1111",
            "document_classification": "non_argumentative",
            "outcome": {"status": "non_argumentative", "phase": "extraction"},
        }
        section = self._fiche_section(
            tmp_path,
            state,
            signature,
            _facts("aaaa1111", "non_argumentative", signature["outcome"]),
        )
        assert section == jp.pipeline_text_from_state(state, signature)


# ---------------------------------------------------------------------------
# The document loader — decrypted in memory, never persisted, whole
# ---------------------------------------------------------------------------


class TestTheDocumentLoader:
    def test_definitions_map_to_whole_texts_under_their_opaque_id(self, monkeypatch):
        monkeypatch.setenv("OPAQUE_ID_SALT", "test-salt-3375")
        from argumentation_analysis.evaluation.opaque_id import opaque_id as _oid

        doc_id = _oid("Source synthetique")
        definitions = [
            {
                "source_name": "Source synthetique",
                "extracts": [{"extract_text": DOCUMENT_TEXT}],
            }
        ]
        texts = jp.document_texts_from_definitions(definitions, [doc_id])
        assert texts[doc_id] == DOCUMENT_TEXT

    def test_the_run_stops_when_the_corpus_does_not_carry_a_panel_document(
        self, tmp_path
    ):
        """The judge rules on documents it can read — a panel id with no
        corpus text is a stop naming it, never a silent skip."""
        world = _with_panel_file(make_world(tmp_path))
        with pytest.raises(SystemExit) as excinfo:
            asyncio.run(
                jp.run(
                    _argv(world, extra=("--dry-run",)),
                    judge_call=FakeJudge(),
                    document_loader=lambda panel: {
                        doc_id: DOCUMENT_TEXT for doc_id in list(panel)[:-1]
                    },
                )
            )
        assert PANEL[-1] in str(excinfo.value)

    def test_no_passphrase_stops_the_run_before_any_corpus_read(self, monkeypatch):
        """Privacy rule 5 cuts both ways: no key, no document — and no
        fallback to judging without the source."""
        monkeypatch.delenv("TEXT_CONFIG_PASSPHRASE", raising=False)
        monkeypatch.setattr("dotenv.load_dotenv", lambda *a, **k: None)
        with pytest.raises(SystemExit) as excinfo:
            jp._passphrase_or_exit()
        assert "TEXT_CONFIG_PASSPHRASE" in str(excinfo.value)


# ---------------------------------------------------------------------------
# The dry-run — the panel, the sizes, the cost, and no call
# ---------------------------------------------------------------------------


class TestDryRun:
    def test_it_lists_exactly_the_panel(self, tmp_path, capsys):
        world = _with_panel_file(make_world(tmp_path))
        judge = FakeJudge()
        assert (
            asyncio.run(jp.run(_argv(world, extra=("--dry-run",)), judge_call=judge))
            == 0
        )
        out = capsys.readouterr().out
        for doc in PANEL:
            assert doc in out
        assert "not-in-the-panel" not in out
        assert f"candidate documents: {len(PANEL)}" in out
        assert judge.calls == [], "the dry-run made a call"
        assert "no call made" in out

    def test_it_prints_an_estimate_and_never_a_made_up_zero(self, tmp_path, capsys):
        world = _with_panel_file(make_world(tmp_path))
        asyncio.run(jp.run(_argv(world, extra=("--dry-run",)), judge_call=FakeJudge()))
        out = capsys.readouterr().out
        assert "estimated judge cost:" in out
        assert "unpriced" in out or "$" in out

    def test_an_unpriced_judge_says_unpriced(self, tmp_path, capsys):
        world = _with_panel_file(make_world(tmp_path))
        asyncio.run(
            jp.run(
                _argv(world, judge_model="claude-unpriced-9", extra=("--dry-run",)),
                judge_call=FakeJudge(),
            )
        )
        out = capsys.readouterr().out
        assert "unpriced" in out
        assert "0.0000 $" not in out

    def test_the_dry_run_prints_the_document_size_too(self, tmp_path, capsys):
        """The document rides in every prompt: its size is the number that
        decides whether the prompt fits the judge's context — printed BEFORE
        any call, so an oversize document is visible without paying for it."""
        world = _with_panel_file(make_world(tmp_path))
        asyncio.run(jp.run(_argv(world, extra=("--dry-run",)), judge_call=FakeJudge()))
        out = capsys.readouterr().out
        assert "document=" in out

    def test_a_panel_document_without_an_arm_stops_the_run(self, tmp_path):
        world = _with_panel_file(
            make_world(tmp_path, ids=PANEL[:2]), ids=PANEL + ["dddd4444"]
        )
        with pytest.raises(SystemExit) as excinfo:
            asyncio.run(
                jp.run(_argv(world, extra=("--dry-run",)), judge_call=FakeJudge())
            )
        assert "dddd4444" in str(excinfo.value)

    def test_no_panel_at_all_is_refused(self, tmp_path):
        world = make_world(tmp_path)
        world["panel_file"] = None
        argv = [
            "--judge-model",
            "claude-sonnet-5-5",
            "--states-dir",
            str(world["states"]),
            "--signatures-dir",
            str(world["signatures"]),
            "--zeroshot-dir",
            str(world["zeroshots"]),
            "--out-dir",
            str(world["out"]),
            "--dry-run",
        ]
        with pytest.raises(SystemExit):
            asyncio.run(jp.run(argv, judge_call=FakeJudge()))


# ---------------------------------------------------------------------------
# The table, on synthetic arms
# ---------------------------------------------------------------------------


class TestTheTable:
    def _run(self, world, judge):
        return asyncio.run(jp.run(_argv(world), judge_call=judge))

    def test_the_table_is_written_and_names_the_facts_it_was_given(self, tmp_path):
        world = _with_panel_file(make_world(tmp_path))

        def answer(_doc, _prompt):
            return _answer(
                state="PIPELINE_SUPPLIES_WITH_GAP",
                items=[
                    {
                        "code": "S2",
                        "analysis_quote": "l'accepte dans la semantique preferee",
                    },
                    {
                        "code": "M1",
                        "reading_quote": "ne discute jamais la semantique preferee",
                        "on_central_thesis": True,
                    },
                    {
                        "code": "S1",
                        "analysis_quote": "une phrase qui n'existe dans aucun des deux textes",
                    },
                ],
            )

        judge = FakeJudge(answer)
        assert self._run(world, judge) == 0
        assert len(judge.calls) == len(PANEL), "one call per document, no more"

        table = (world["out"] / "TABLE.md").read_text(encoding="utf-8")
        assert "PIPELINE_SUPPLIES_WITH_GAP" in table
        assert "`claude-sonnet-5-5`" in table
        assert "`gpt-5.6-luna`" in table
        assert str(SEED) in table
        assert "aveugle à l'ordre, pas au style" in table
        # one invented item per document, and every one of them counted
        assert f"**{len(PANEL)}** item(s) tombés" in table
        assert "quote_not_in_pipeline_text" in table

    def test_the_distribution_counts_every_document(self, tmp_path):
        world = _with_panel_file(make_world(tmp_path))
        judge = FakeJudge(lambda *_: _answer(state="PARITY"))
        self._run(world, judge)
        table = (world["out"] / "TABLE.md").read_text(encoding="utf-8")
        assert f"`PARITY` : **{len(PANEL)}**" in table

    def test_an_unparsed_answer_shows_up_as_unparsed(self, tmp_path):
        world = _with_panel_file(make_world(tmp_path))
        judge = FakeJudge(lambda *_: "je préfère ne pas répondre")
        self._run(world, judge)
        table = (world["out"] / "TABLE.md").read_text(encoding="utf-8")
        assert f"`UNPARSED` : **{len(PANEL)}**" in table

    def test_each_document_record_is_written_with_its_draw(self, tmp_path):
        world = _with_panel_file(make_world(tmp_path))
        self._run(world, FakeJudge())
        for doc in PANEL:
            record = json.loads(
                (world["out"] / f"{doc}.json").read_text(encoding="utf-8")
            )
            assert record["opaque_id"] == doc
            assert record["positions"] == jp.positions(doc, SEED)
            assert record["status_code"] == 200

    def test_costs_are_priced_per_arm(self, tmp_path):
        world = _with_panel_file(make_world(tmp_path))
        self._run(world, FakeJudge())
        table = (world["out"] / "TABLE.md").read_text(encoding="utf-8")
        assert "pipeline : **" in table
        assert "zero-shot : **" in table
        assert "unpriced" not in table.split("## Coût par arm")[1]

    def test_an_unpriced_arm_prints_unpriced_never_zero(self, tmp_path):
        # A known family, an id the price table does not carry: the honest
        # case. An unknown FAMILY stops the run even earlier (#3375), which is
        # its own witness above.
        world = _with_panel_file(
            make_world(tmp_path, zeroshot_model="gpt-9-unpriced-preview")
        )
        self._run(world, FakeJudge())
        table = (world["out"] / "TABLE.md").read_text(encoding="utf-8")
        assert "unpriced" in table

    def test_a_zeroshot_record_without_a_provenance_model_exits_by_name(self, tmp_path):
        world = _with_panel_file(make_world(tmp_path))
        record = json.loads(
            (world["zeroshots"] / f"{PANEL[0]}.json").read_text(encoding="utf-8")
        )
        record["provenance"] = {}
        _write_json(world["zeroshots"] / f"{PANEL[0]}.json", record)
        with pytest.raises(SystemExit) as excinfo:
            asyncio.run(jp.run(_argv(world), judge_call=FakeJudge()))
        assert PANEL[0] in str(excinfo.value)

    def test_nothing_is_written_by_a_dry_run(self, tmp_path):
        world = _with_panel_file(make_world(tmp_path))
        asyncio.run(jp.run(_argv(world, extra=("--dry-run",)), judge_call=FakeJudge()))
        assert not world["out"].exists()

    def test_the_command_line_is_replayable(self, tmp_path):
        """#2353: the recorded command carries the panel selectors — a line
        without them re-runs whatever the directory holds, not the panel."""
        world = _with_panel_file(make_world(tmp_path))
        self._run(world, FakeJudge())
        table = (world["out"] / "TABLE.md").read_text(encoding="utf-8")
        assert "--panel-file" in table
        assert str(world["panel_file"]) in table

    def test_a_failed_call_shows_its_http_code_in_the_row(self, tmp_path):
        """A prompt over the judge's context answers 400: the document is
        UNPARSED and the reader sees WHY — loud, never silent truncation."""

        class Refused:
            async def __call__(self, endpoint, prompt, timeout=600):
                return {"status_code": 400, "error_body_head": "prompt too long"}

        world = _with_panel_file(make_world(tmp_path))
        self._run(world, Refused())
        table = (world["out"] / "TABLE.md").read_text(encoding="utf-8")
        assert "HTTP 400" in table
        assert f"`UNPARSED` : **{len(PANEL)}**" in table

    def test_a_pass_with_failed_calls_exits_non_zero(self, tmp_path):
        """R1141: ten 404s wrote a table and exited 0. A pass that did not
        judge the panel is not a run of the panel, and the exit code says so."""

        class NotFound:
            async def __call__(self, endpoint, prompt, timeout=600):
                return {"status_code": 404, "error_body_head": "not found"}

        world = _with_panel_file(make_world(tmp_path))
        assert self._run(world, NotFound()) == 2
        table = (world["out"] / "TABLE.md").read_text(encoding="utf-8")
        assert f"{len(PANEL)} appel(s) échoué(s), sans réponse du juge" in table
        assert "réponse(s) illisible(s)" not in table

    def test_an_unreadable_answer_is_not_called_a_failed_call(self, tmp_path):
        world = _with_panel_file(make_world(tmp_path))
        assert self._run(world, FakeJudge(lambda *_: "pas de JSON")) == 0
        table = (world["out"] / "TABLE.md").read_text(encoding="utf-8")
        assert f"{len(PANEL)} réponse(s) illisible(s)" in table
        assert "appel(s) échoué(s)" not in table

    def test_the_table_names_the_route_and_the_model_that_answered(self, tmp_path):
        class Answered(FakeJudge):
            async def __call__(self, endpoint, prompt, timeout=600):
                record = await super().__call__(endpoint, prompt, timeout)
                return {**record, "answered_model": "claude-sonnet-5-5-20261001"}

        world = _with_panel_file(make_world(tmp_path))
        self._run(world, Answered())
        table = (world["out"] / "TABLE.md").read_text(encoding="utf-8")
        assert "Route du juge : `test` → hôte `example.invalid`" in table
        assert "`claude-sonnet-5-5-20261001`" in table
        record = json.loads(
            (world["out"] / f"{PANEL[0]}.json").read_text(encoding="utf-8")
        )
        assert record["answered_model"] == "claude-sonnet-5-5-20261001"


class TestAnUnparsedRowCanBeDiagnosed:
    """R1141: 7 of 10 paid answers came back UNPARSED with nothing kept to
    say why — no answer, no stop reason, no refused word."""

    def _run(self, world, judge):
        return asyncio.run(jp.run(_argv(world), judge_call=judge))

    def test_the_answer_and_the_call_facts_are_kept(self, tmp_path):
        class Answering(FakeJudge):
            async def __call__(self, endpoint, prompt, timeout=600):
                record = await super().__call__(endpoint, prompt, timeout)
                return {**record, "stop_reason": "end_turn"}

        world = _with_panel_file(make_world(tmp_path))
        assert self._run(world, Answering()) == 0
        record = json.loads(
            (world["out"] / f"{PANEL[0]}.json").read_text(encoding="utf-8")
        )
        assert record["answer"] == _answer()
        assert record["stop_reason"] == "end_turn"
        assert record["prompt_tokens"] == 2000
        assert record["completion_tokens"] == 400

    def test_a_truncated_answer_is_named_and_the_pass_exits_2(self, tmp_path):
        class CutShort:
            async def __call__(self, endpoint, prompt, timeout=600):
                return {
                    "status_code": 200,
                    "answer": '{"identification": "1", "state": "PIPELINE_SUP',
                    "prompt_tokens": 2000,
                    "completion_tokens": jp.JUDGE_MAX_TOKENS,
                    "usage": {},
                    "stop_reason": "max_tokens",
                }

        world = _with_panel_file(make_world(tmp_path))
        assert self._run(world, CutShort()) == 2
        table = (world["out"] / "TABLE.md").read_text(encoding="utf-8")
        assert "tronquée à la limite de sortie" in table
        assert f"{len(PANEL)} réponse(s) tronquée(s)" in table
        assert "réponse(s) illisible(s)" not in table

    def test_a_state_outside_the_grid_is_kept_by_name(self, tmp_path):
        world = _with_panel_file(make_world(tmp_path))
        judge = FakeJudge(lambda *_: _answer(state="PIPELINE_WINS"))
        assert self._run(world, judge) == 0
        record = json.loads(
            (world["out"] / f"{PANEL[0]}.json").read_text(encoding="utf-8")
        )
        assert record["state"] == "UNPARSED"
        assert record["reported_state"] == "PIPELINE_WINS"
        table = (world["out"] / "TABLE.md").read_text(encoding="utf-8")
        assert "état hors grille : `PIPELINE_WINS`" in table

    def test_the_output_cap_is_not_the_one_that_cut_cycle_0(self):
        assert jp.JUDGE_MAX_TOKENS > 4096


class TestTheAnthropicRoute:
    """R1141: the SDK's ANTHROPIC_BASE_URL has no ``/v1``; the judge posted
    to ``<host>/messages`` and every call of the cycle-0 panel answered 404."""

    def test_the_sdk_form_gets_its_v1_segment(self):
        assert (
            jp.anthropic_messages_url("http://127.0.0.1:3002")
            == "http://127.0.0.1:3002/v1/messages"
        )

    def test_a_base_that_already_ends_in_v1_is_not_doubled(self):
        assert (
            jp.anthropic_messages_url("https://api.anthropic.com/v1/")
            == "https://api.anthropic.com/v1/messages"
        )

    def test_the_default_is_the_vendors_host(self):
        assert (
            jp.anthropic_messages_url(jp.ANTHROPIC_DEFAULT_BASE_URL)
            == "https://api.anthropic.com/v1/messages"
        )

    def test_the_call_posts_to_the_v1_messages_url(self, monkeypatch):
        import httpx

        seen = {}

        class FakeResponse:
            status_code = 200
            text = ""
            # A real response always carries headers (#3852 reads the route's
            # failover notice off them).
            headers: dict = {}

            def json(self):
                return {
                    "model": "claude-sonnet-5-5",
                    "content": [{"type": "text", "text": "{}"}],
                    "usage": {"input_tokens": 3, "output_tokens": 1},
                }

        class FakeClient:
            def __init__(self, *args, **kwargs):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *exc):
                return False

            async def post(self, url, json=None, headers=None):
                seen["url"] = url
                return FakeResponse()

        monkeypatch.setattr(httpx, "AsyncClient", FakeClient)
        endpoint = {
            "api_key": "not-a-key",
            "base_url": "http://127.0.0.1:3002",
            "model_id": "claude-sonnet-5-5",
            "family": "anthropic",
        }
        record = asyncio.run(jp.call_judge(endpoint, "prompt"))
        assert seen["url"] == "http://127.0.0.1:3002/v1/messages"
        assert record["answered_model"] == "claude-sonnet-5-5"


class TestTheJudgeSamplesAtAFixedTemperature:
    """#3423: two passes over identical inputs agreed on the derived state on
    4 of 10 documents, with no temperature set. The temperature is fixed by
    default, recorded, and printed."""

    @pytest.fixture
    def posted(self, monkeypatch):
        import httpx

        seen = []

        class FakeResponse:
            status_code = 200
            text = ""
            # A real response always carries headers (#3852 reads the route's
            # failover notice off them).
            headers: dict = {}

            def json(self):
                return {
                    "model": "m",
                    "content": [{"type": "text", "text": "{}"}],
                    "choices": [{"message": {"content": "{}"}}],
                    "usage": {},
                }

        class FakeClient:
            def __init__(self, *args, **kwargs):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *exc):
                return False

            async def post(self, url, json=None, headers=None):
                seen.append(json)
                return FakeResponse()

        monkeypatch.setattr(httpx, "AsyncClient", FakeClient)
        return seen

    @pytest.mark.parametrize("family", ["anthropic", "openai"])
    def test_the_payload_carries_the_endpoint_temperature(self, posted, family):
        endpoint = {
            "api_key": "not-a-key",
            "base_url": "https://example.invalid/v1",
            "model_id": "m",
            "family": family,
            "temperature": 0.0,
        }
        asyncio.run(jp.call_judge(endpoint, "prompt"))
        assert posted[-1]["temperature"] == 0.0

    def test_no_temperature_leaves_the_provider_default(self, posted):
        endpoint = {
            "api_key": "not-a-key",
            "base_url": "https://example.invalid/v1",
            "model_id": "m",
            "family": "anthropic",
            "temperature": None,
        }
        asyncio.run(jp.call_judge(endpoint, "prompt"))
        assert "temperature" not in posted[-1]

    def _run(self, world, extra=()):
        endpoints = []

        async def judge(endpoint, prompt, timeout=600):
            endpoints.append(endpoint)
            return {"status_code": 200, "answer": _answer(), "usage": {}}

        code = asyncio.run(jp.run(_argv(world, extra=extra), judge_call=judge))
        return code, endpoints

    def test_a_fixed_temperature_reaches_the_call_and_is_recorded(self, tmp_path):
        world = _with_panel_file(make_world(tmp_path))
        code, endpoints = self._run(world, ("--judge-temperature", "0"))
        assert code == 0
        assert {e["temperature"] for e in endpoints} == {0.0}
        meta = json.loads((world["out"] / jp.META_FILENAME).read_text("utf-8"))
        assert meta["judge_temperature"] == 0.0
        assert "--judge-temperature 0" in meta["command"]
        table = (world["out"] / "TABLE.md").read_text(encoding="utf-8")
        assert "- Température du juge : `0.0`" in table

    def test_the_default_is_the_provider_and_the_table_says_so(self, tmp_path):
        # claude-sonnet-5-5 answers 400 to any ``temperature`` (measured
        # 2026-11-05): a default of 0 would fail every call of the panel.
        world = _with_panel_file(make_world(tmp_path))
        _code, endpoints = self._run(world)
        assert {e["temperature"] for e in endpoints} == {None}
        meta = json.loads((world["out"] / jp.META_FILENAME).read_text("utf-8"))
        assert meta["judge_temperature"] is None
        assert "--judge-temperature provider" in meta["command"]
        table = (world["out"] / "TABLE.md").read_text(encoding="utf-8")
        assert "défaut du fournisseur (non fixée)" in table

    def test_a_pass_from_before_says_its_temperature_was_not_recorded(self):
        assert "non enregistrée" in jp._temperature_label({})

    @pytest.mark.parametrize("text", ["-1", "hot"])
    def test_a_bad_temperature_is_refused(self, text):
        import argparse

        with pytest.raises(argparse.ArgumentTypeError):
            jp.parse_temperature(text)


class TestTheRouteIsOnePair:
    """R1143: the key came from the repository's ``.env`` and the base URL
    from the harness's process (``ANTHROPIC_BASE_URL`` = its local proxy), so
    all ten cycle-1 judging calls answered 401 from ``127.0.0.1:3002``. The
    URL now follows the key's source."""

    PROXY = "http://127.0.0.1:3002"

    @pytest.fixture
    def seat(self, tmp_path, monkeypatch):
        """A checkout whose ``.env`` carries a key and no URL, run under a
        harness that exports its own proxy URL — the cycle-1 seat."""
        from scripts.dataset import run_corpus_batch

        (tmp_path / ".env").write_text("ANTHROPIC_API_KEY=file-key\n", encoding="utf-8")
        monkeypatch.setattr(run_corpus_batch, "REPO_ROOT", tmp_path)
        monkeypatch.setenv("ANTHROPIC_BASE_URL", self.PROXY)
        # ``load_dotenv`` already copied the file's key into the process.
        monkeypatch.setenv("ANTHROPIC_API_KEY", "file-key")
        from argumentation_analysis.core import llm_service

        monkeypatch.setattr(
            llm_service,
            "resolve_chat_endpoint",
            lambda: ("pipeline-key", "https://example.invalid/v1", "gpt-5.6-luna"),
        )
        return tmp_path

    def test_the_file_key_reaches_the_vendor_not_the_harness_proxy(self, seat):
        endpoint = _REAL_RESOLVE_JUDGE_ENDPOINT("claude-sonnet-5-5")
        assert endpoint["api_key"] == "file-key"
        assert endpoint["host"] == "api.anthropic.com", endpoint["base_url"]
        assert endpoint["route"] == "named-anthropic (.env)"

    def test_a_url_in_the_file_travels_with_its_key(self, seat):
        (seat / ".env").write_text(
            "ANTHROPIC_API_KEY=file-key\nANTHROPIC_BASE_URL=https://gw.invalid\n",
            encoding="utf-8",
        )
        assert jp.anthropic_route_pair() == ("file-key", "https://gw.invalid", ".env")

    def test_a_process_key_keeps_the_process_url(self, seat, monkeypatch):
        monkeypatch.setenv("ANTHROPIC_API_KEY", "process-key")
        assert jp.anthropic_route_pair() == ("process-key", self.PROXY, "process")

    def test_without_a_file_the_process_pair_is_used(self, seat, monkeypatch):
        (seat / ".env").unlink()
        assert jp.anthropic_route_pair() == ("file-key", self.PROXY, "process")

    def test_no_key_anywhere_is_still_no_route(self, seat, monkeypatch):
        (seat / ".env").unlink()
        monkeypatch.delenv("ANTHROPIC_API_KEY")
        with pytest.raises(SystemExit, match="ANTHROPIC_API_KEY"):
            _REAL_RESOLVE_JUDGE_ENDPOINT("claude-sonnet-5-5")


# ---------------------------------------------------------------------------
# #3417 — the state is derived from the verified items, never the label
# ---------------------------------------------------------------------------

_S2 = {"code": "S2", "analysis_quote": "l'accepte dans la semantique preferee"}
_M1_CENTRAL = {
    "code": "M1",
    "reading_quote": "ne discute jamais la semantique preferee",
    "on_central_thesis": True,
}
_M1_ELSEWHERE = {**_M1_CENTRAL, "on_central_thesis": False}
_M2 = {
    "code": "M2",
    "analysis_quote": "Le graphe rejette la these alpha",
    "reading_quote": "Le document defend la these beta",
    "document_quote": DOC_QUOTE,
}
_S4 = {"code": "S4", "analysis_quote": "aucun argument ne survit aux deux"}


def _row(items, label):
    return jp._judge_one(
        "doc0",
        PIPELINE_TEXT,
        ZEROSHOT_TEXT,
        DOCUMENT_TEXT,
        SEED,
        _answer(state=label, items=items),
    )


class TestTheStateIsDerivedFromTheItems:
    """Cycle 1: the same single item gave PARITY in one cycle and
    ZEROSHOT_WINS in the next. The state that decides exhaustion condition 2
    must be a function of the verified items."""

    def test_identical_items_give_the_identical_state_whatever_the_label(self):
        states = {
            _row([_M1_CENTRAL], label)["state"]
            for label in ("PARITY", "ZEROSHOT_WINS", "PIPELINE_SUPPLIES")
        }
        assert states == {"ZEROSHOT_WINS"}

    def test_the_label_is_kept_beside_the_derived_state(self):
        row = _row([_M1_CENTRAL], "PARITY")
        assert row["state"] == "ZEROSHOT_WINS"
        assert row["reported_state"] == "PARITY"

    @pytest.mark.parametrize(
        "items, expected",
        [
            ([_S2], "PIPELINE_SUPPLIES"),
            ([_S2, _M1_ELSEWHERE], "PIPELINE_SUPPLIES"),
            ([_S2, _M1_CENTRAL], "PIPELINE_SUPPLIES_WITH_GAP"),
            ([_S2, _M2], "PIPELINE_SUPPLIES_WITH_GAP"),
            ([_S4], "PARITY"),
            ([_S4, _M1_ELSEWHERE], "PARITY"),
            ([_S4, _M1_CENTRAL], "ZEROSHOT_WINS"),
            ([_M2], "ZEROSHOT_WINS"),
            ([], "PARITY"),
        ],
    )
    def test_the_grid_rule_on_the_codes(self, items, expected):
        assert _row(items, "PIPELINE_SUPPLIES")["state"] == expected

    def test_both_abstain_needs_the_label_and_an_empty_list(self):
        assert _row([], "BOTH_ABSTAIN")["state"] == "BOTH_ABSTAIN"
        assert _row([_S4], "BOTH_ABSTAIN")["state"] == "PARITY"

    def test_a_dropped_item_derives_nothing(self):
        invented = {"code": "S1", "analysis_quote": "une phrase absente des deux"}
        row = _row([invented], "PIPELINE_SUPPLIES")
        assert row["kept"] == []
        assert row["state"] == "PARITY"

    def test_a_label_off_the_grid_still_makes_the_row_unparsed(self):
        assert _row([_S2], "PIPELINE_WINS")["state"] == "UNPARSED"


class TestTheTableSaysWhereTheLabelDiffers:
    def _run(self, world, judge):
        return asyncio.run(jp.run(_argv(world), judge_call=judge))

    def test_the_label_prints_beside_the_state_and_is_counted(self, tmp_path):
        world = _with_panel_file(make_world(tmp_path))
        judge = FakeJudge(lambda *_: _answer(state="PARITY", items=[_S2]))
        assert self._run(world, judge) == 0
        table = (world["out"] / "TABLE.md").read_text(encoding="utf-8")
        assert "`PIPELINE_SUPPLIES` (juge : `PARITY`)" in table
        assert f"`PIPELINE_SUPPLIES` : **{len(PANEL)}**" in table
        assert f"étiquette du juge ≠ état dérivé : **{len(PANEL)}**" in table
        assert "dérivé des items vérifiés" in table

    def test_an_agreeing_label_prints_nothing_extra(self, tmp_path):
        world = _with_panel_file(make_world(tmp_path))
        judge = FakeJudge(lambda *_: _answer(state="PIPELINE_SUPPLIES", items=[_S2]))
        self._run(world, judge)
        table = (world["out"] / "TABLE.md").read_text(encoding="utf-8")
        assert "(juge :" not in table
        assert "étiquette du juge ≠ état dérivé" not in table

    def test_a_pass_stores_its_meta_beside_its_rows(self, tmp_path):
        world = _with_panel_file(make_world(tmp_path))
        self._run(world, FakeJudge())
        meta_path = world["out"] / jp.META_FILENAME
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        assert meta["judge_model"] == "claude-sonnet-5-5"
        assert meta["seed"] == SEED
        # The meta file is not a row.
        assert [row["opaque_id"] for row in jp.load_rows(world["out"])] == PANEL


class TestARerenderCallsNoJudge:
    def _pre_3417_pass(self, tmp_path, items, label):
        """Rows and table as a pass before #3417 wrote them: the state is the
        judge's label, and no meta sits beside the rows."""
        out = tmp_path / "out"
        out.mkdir()
        for doc in PANEL:
            row = _row(items, label)
            row["opaque_id"] = doc
            row["state"] = label  # what the old code stored
            row["costs"] = {"pipeline": 0.01, "zeroshot": 0.001}
            (out / f"{doc}.json").write_text(json.dumps(row), encoding="utf-8")
        (out / "TABLE.md").write_text(
            "# Table de verdicts — juge à l'aveugle (#3375)\n\n"
            "- Juge : `claude-sonnet-5-5` (famille `anthropic`)\n"
            "- Commande : `recorded`\n\n## Par document\n\nold body\n",
            encoding="utf-8",
        )
        return out

    def test_the_rows_and_table_are_rederived_and_the_old_table_kept(self, tmp_path):
        out = self._pre_3417_pass(tmp_path, [_M1_CENTRAL], "PARITY")
        panel_file = tmp_path / "panel.txt"
        panel_file.write_text("\n".join(PANEL) + "\n", encoding="utf-8")
        argv = ["--rerender", "--panel-file", str(panel_file), "--out-dir", str(out)]
        # No judge, no loader: a re-render must reach neither.
        assert asyncio.run(jp.run(argv, judge_call=None, document_loader=None)) == 0
        for doc in PANEL:
            row = json.loads((out / f"{doc}.json").read_text(encoding="utf-8"))
            assert row["state"] == "ZEROSHOT_WINS"
            assert row["reported_state"] == "PARITY"
        table = (out / "TABLE.md").read_text(encoding="utf-8")
        assert table.startswith("# Table de verdicts — juge à l'aveugle (#3375)")
        assert "- Commande : `recorded`" in table
        assert "Re-rendu sans appel du juge" in table
        assert f"`ZEROSHOT_WINS` : **{len(PANEL)}**" in table
        preserved = (out / "TABLE.before-rerender.md").read_text(encoding="utf-8")
        assert "old body" in preserved

    def test_a_second_rerender_keeps_the_first_preserved_table(self, tmp_path):
        out = self._pre_3417_pass(tmp_path, [_S2], "PARITY")
        jp.rerender(out, PANEL)
        jp.rerender(out, PANEL)
        preserved = (out / "TABLE.before-rerender.md").read_text(encoding="utf-8")
        assert "old body" in preserved

    def test_a_rerender_without_a_panel_row_refuses(self, tmp_path):
        out = self._pre_3417_pass(tmp_path, [_S2], "PIPELINE_SUPPLIES")
        (out / f"{PANEL[0]}.json").unlink()
        with pytest.raises(SystemExit, match="absent"):
            jp.rerender(out, PANEL)


class TestTwoPassesAreCompared:
    def _rows(self, items_by_doc, label="PARITY"):
        rows = []
        for doc, items in items_by_doc.items():
            row = _row(items, label)
            row["opaque_id"] = doc
            rows.append(row)
        return rows

    def test_a_wider_cut_of_the_same_quote_is_the_same_item(self):
        wider = {**_S2, "analysis_quote": "et l'accepte dans la semantique preferee ;"}
        a = self._rows({"d1": [_S2, _M1_CENTRAL]})
        b = self._rows({"d1": [wider]})
        (entry,) = jp.compare_passes(a, b)
        assert entry["stable"] == 1
        assert entry["stable_codes"] == ["S2"]
        assert (entry["items_a"], entry["items_b"]) == (2, 1)

    def test_another_code_on_the_same_quote_is_not_stable(self):
        a = self._rows({"d1": [_S2]})
        b = self._rows({"d1": [{**_S2, "code": "S3"}]})
        assert jp.compare_passes(a, b)[0]["stable"] == 0

    def test_the_stability_table_counts_states_and_labels(self):
        a = self._rows({"d1": [_M1_CENTRAL], "d2": [_S2]}, label="PARITY")
        b = self._rows({"d1": [_M1_CENTRAL], "d2": [_S2]}, label="ZEROSHOT_WINS")
        text = jp.render_stability(jp.compare_passes(a, b), "a", "b")
        assert "état dérivé identique : **2** document(s) sur 2" in text
        assert "étiquette du juge identique : **0** document(s) sur 2" in text


# ---------------------------------------------------------------------------
# #3423 — the consensus of N passes over the same inputs
# ---------------------------------------------------------------------------


class TestTheConsensusIsTheMajorityAnswer:
    """Two passes over identical inputs agreed on the derived state on 4 of
    10 documents; the judge refuses a fixed temperature. Each pass answers
    the rule's two questions from its own verified items, the state is the
    majority answer, and a non-unanimous answer makes the document fragile.
    Recurring items are listed with their support."""

    def _pass(self, items, label="PIPELINE_SUPPLIES", doc="d1"):
        row = _row(items, label)
        row["opaque_id"] = doc
        row["costs"] = {"pipeline": 0.01, "zeroshot": 0.001}
        row["judge_cost"] = 0.1
        return row

    def test_an_item_two_passes_of_three_keep_counts(self):
        rows = [
            self._pass([_S2, _S4]),
            self._pass([_S2]),
            self._pass([_S4, _M1_ELSEWHERE]),
        ]
        row = jp.consensus_row(rows, ["p1", "p2", "p3"])
        assert sorted((i["code"], i["support"]) for i in row["kept"]) == [
            ("S2", 2),
            ("S4", 2),
        ]
        assert [(i["code"], i["support"]) for i in row["minority"]] == [("M1", 1)]
        assert row["state"] == "PIPELINE_SUPPLIES"
        # S2 or S4 alone: the surplus answer is 2 of 3, not unanimous.
        assert row["consensus"]["votes"]["core"] == 2
        assert row["consensus"]["fragile"] is True
        assert row["judge_cost"] == pytest.approx(0.3)

    def test_the_same_observation_quoted_three_ways_still_decides(self):
        # Measured on six real passes: the same severe M1 is quoted with a
        # different span by each pass, so an item consensus kept none of it
        # and called the document PARITY. Each pass's answer still counts.
        spans = [
            "Le document defend la these beta",
            "en s'appuyant sur un exemple date",
            "ne discute jamais la semantique preferee",
        ]
        rows = [self._pass([{**_M1_CENTRAL, "reading_quote": s}]) for s in spans]
        row = jp.consensus_row(rows, ["a", "b", "c"])
        assert row["kept"] == []
        assert len(row["minority"]) == 3
        assert row["state"] == "ZEROSHOT_WINS"
        assert row["consensus"]["fragile"] is False

    def test_the_central_flag_decides_by_the_passes_votes(self):
        # The cycle-1 case: the same M1, central in one pass and not in the
        # other. One central vote of three leaves the document supplied…
        one = [
            self._pass([_S2, _M1_CENTRAL]),
            self._pass([_S2, _M1_ELSEWHERE]),
            self._pass([_S2, _M1_ELSEWHERE]),
        ]
        row = jp.consensus_row(one, ["a", "b", "c"])
        assert row["state"] == "PIPELINE_SUPPLIES"
        assert row["consensus"]["fragile"] is True
        # …two of three give it a gap, and the recurring M1 is listed severe.
        two = [
            self._pass([_S2, _M1_CENTRAL]),
            self._pass([_S2, _M1_CENTRAL]),
            self._pass([_S2, _M1_ELSEWHERE]),
        ]
        row = jp.consensus_row(two, ["a", "b", "c"])
        assert row["state"] == "PIPELINE_SUPPLIES_WITH_GAP"
        (m1,) = [i for i in row["kept"] if i["code"] == "M1"]
        assert m1["severity"] == "severe"

    def test_unanimous_answers_are_not_fragile(self):
        rows = [self._pass([_S2, _M2]) for _ in range(3)]
        row = jp.consensus_row(rows, ["a", "b", "c"])
        assert row["state"] == "PIPELINE_SUPPLIES_WITH_GAP"
        assert row["consensus"]["fragile"] is False

    def test_a_rerender_of_a_consensus_reads_the_votes(self):
        rows = [self._pass([_M1_CENTRAL]) for _ in range(2)] + [self._pass([_S4])]
        row = jp.consensus_row(rows, ["a", "b", "c"])
        assert row["state"] == "ZEROSHOT_WINS"
        # The listed items alone (one recurring M1, severe) would say the
        # same here; the votes are what a re-render must read.
        row["kept"] = []
        assert jp.rederive_row_state(row) == "ZEROSHOT_WINS"

    def test_the_label_is_the_majority_label_and_never_decides_alone(self):
        rows = [
            self._pass([_M1_CENTRAL], "PARITY"),
            self._pass([_M1_CENTRAL], "PARITY"),
            self._pass([_M1_CENTRAL], "ZEROSHOT_WINS"),
        ]
        row = jp.consensus_row(rows, ["a", "b", "c"])
        assert row["reported_state"] == "PARITY"
        assert row["state"] == "ZEROSHOT_WINS"

    def test_a_document_a_majority_could_not_read_stays_unparsed(self):
        broken = self._pass([_S2], "PIPELINE_WINS")  # off the grid: UNPARSED
        rows = [self._pass([_S2]), broken, dict(broken)]
        row = jp.consensus_row(rows, ["a", "b", "c"])
        assert row["state"] == "UNPARSED"
        assert jp.rederive_row_state(row) == "UNPARSED"

    def _write_pass(self, root, name, items_by_doc, label="PARITY"):
        out = root / name
        out.mkdir()
        for doc, items in items_by_doc.items():
            row = self._pass(items, label, doc)
            (out / f"{doc}.json").write_text(json.dumps(row), encoding="utf-8")
        (out / "TABLE.md").write_text(
            f"# Table de verdicts — juge à l'aveugle (#3375)\n\n"
            f"- Commande : `{name}`\n\n## Par document\n\nold\n",
            encoding="utf-8",
        )
        return out

    def test_the_cli_writes_the_consensus_with_no_judge_call(self, tmp_path):
        docs = {"d1": [_S2, _M1_CENTRAL], "d2": [_S4]}
        passes = [
            self._write_pass(tmp_path, "p1", docs),
            self._write_pass(tmp_path, "p2", {"d1": [_S2], "d2": [_S4]}),
            self._write_pass(tmp_path, "p3", docs, label="ZEROSHOT_WINS"),
        ]
        out = tmp_path / "consensus"
        argv = ["--consensus", *map(str, passes), "--out-dir", str(out)]
        assert asyncio.run(jp.run(argv, judge_call=None, document_loader=None)) == 0
        rows = {row["opaque_id"]: row for row in jp.load_rows(out)}
        assert rows["d1"]["state"] == "PIPELINE_SUPPLIES_WITH_GAP"
        assert rows["d2"]["state"] == "PARITY"
        meta = json.loads((out / jp.META_FILENAME).read_text(encoding="utf-8"))
        assert meta["consensus_of"] == ["p1", "p2", "p3"]
        table = (out / "TABLE.md").read_text(encoding="utf-8")
        assert "**Consensus de 3 passages**" in table
        assert "- Commande : `p1`" in table
        # d1's severe answer is 2 of 3 (p2 kept no M1): the cell says so.
        assert "votes : surplus 3/3, sévère 2/3 **fragile**" in table
        assert "**fragiles** (minorité d'au moins un tiers des passages" in table

    @pytest.mark.parametrize(
        "yes, parsed, fragile",
        [(3, 3, False), (2, 3, True), (1, 3, True), (0, 3, False)]
        + [(6, 6, False), (5, 6, False), (4, 6, True), (3, 6, True), (1, 6, False)],
    )
    def test_fragility_is_a_minority_of_a_third(self, yes, parsed, fragile):
        # Six passes over the cycle-1 inputs: one dissent of six is a decided
        # document, three of six is one the judge does not decide.
        votes = {"core": parsed, "severe": yes, "parsed": parsed, "need": 2}
        assert jp.votes_are_fragile(votes) is fragile

    def test_two_consensuses_count_their_decided_contradictions(self, tmp_path):
        a = [
            self._write_pass(tmp_path, f"a{k}", {"d1": [_S2], "d2": [_M1_CENTRAL]})
            for k in range(3)
        ]
        b = [
            self._write_pass(tmp_path, f"b{k}", {"d1": [_S2], "d2": [_S2]})
            for k in range(3)
        ]
        ra, _ = jp.build_consensus(a, tmp_path / "ca")
        rb, _ = jp.build_consensus(b, tmp_path / "cb")
        text = jp.render_stability(jp.compare_passes(ra, rb), "ca", "cb")
        assert "tranchés (non fragiles) des deux côtés : **2** document(s), " in text
        assert "dont **1** d'états différents — `d2`" in text

    def test_the_consensus_never_overwrites_a_pass(self, tmp_path):
        p1 = self._write_pass(tmp_path, "p1", {"d1": [_S2]})
        p2 = self._write_pass(tmp_path, "p2", {"d1": [_S2]})
        with pytest.raises(SystemExit, match="one of the passes"):
            jp.build_consensus([p1, p2], p1)

    def test_one_pass_is_not_a_consensus(self, tmp_path):
        p1 = self._write_pass(tmp_path, "p1", {"d1": [_S2]})
        with pytest.raises(SystemExit, match="at least two"):
            jp.build_consensus([p1], tmp_path / "out")


# ---------------------------------------------------------------------------
# #3598 — the cluster's identity is the document passage, its centrality is
# its own majority
# ---------------------------------------------------------------------------

_CUTS = (
    "Le document defend la these beta",
    "en s'appuyant sur un exemple date",
    "ne discute jamais la semantique preferee",
    "et ne discute jamais",
    "la these beta en s'appuyant",
    "un exemple date, et",
)

#: A second passage of the same synthetic document: a different item.
DOC_QUOTE_B = "le texte appuie cette affirmation sur trois chiffres dates"


def _m1(reading, document=DOC_QUOTE, central=True):
    return {
        "code": "M1",
        "reading_quote": reading,
        "document_quote": document,
        "on_central_thesis": central,
    }


class TestClusterIdentityIsTheDocumentPassage3598:
    """#3598 — c15: six passes pointed at the same document passage and
    quoted the zero-shot with six cuts that do not nest. The consensus
    split them into singletons, and a cluster below ``need`` could never be
    central, so 0 severe items were listed while the passes said severe 6
    of 6. Identity moves to the document passage (measured: every kept M1
    of c10-c15, 1002 of 1002, carries a document_quote found in the
    document's raw_text); centrality becomes the cluster's own majority.
    Born red on ``main`` both ways: there the six cuts are six items, and a
    minority cluster is never central."""

    def _six_rows(self, cuts=_CUTS, document=DOC_QUOTE):
        return [_row([_m1(c, document)], "ZEROSHOT_WINS") for c in cuts]

    def test_six_cuts_of_one_document_passage_make_one_severe_kept_item(self):
        # The split the issue measured: no cut contains another once
        # normalised, so nesting zero-shot quotes cannot join them.
        for i, a in enumerate(_CUTS):
            for b in _CUTS[i + 1 :]:
                na, nb = jp.normalise(a), jp.normalise(b)
                assert not (na in nb or nb in na), (a, b)

        row = jp.consensus_row(self._six_rows(), [f"p{i}" for i in range(6)])

        (kept,) = row["kept"]
        assert kept["support"] == 6
        assert kept["severity"] == "severe"
        assert kept["on_central_thesis"] is True
        assert row["minority"] == []
        # The state still reads the per-pass votes, not the clusters.
        assert row["state"] == "ZEROSHOT_WINS"
        assert row["consensus"]["votes"]["severe"] == 6

    def test_a_minority_cluster_keeps_its_severity_and_never_decides(self):
        """Three passes of six point at one passage, three at another: two
        clusters of 3, both below ``need``. Both are listed — severe,
        minority — and neither decides anything: kept stays empty and the
        state stays the passes' votes."""
        rows = [_row([_m1(c, DOC_QUOTE)], "ZEROSHOT_WINS") for c in _CUTS[:3]] + [
            _row([_m1(c, DOC_QUOTE_B)], "ZEROSHOT_WINS") for c in _CUTS[3:]
        ]

        row = jp.consensus_row(rows, [f"p{i}" for i in range(6)])

        assert row["kept"] == []
        assert sorted(i["support"] for i in row["minority"]) == [3, 3]
        assert all(i["severity"] == "severe" for i in row["minority"])
        assert all(i["on_central_thesis"] is True for i in row["minority"])
        # Never deciding: the state is the majority of the per-pass answers.
        assert row["state"] == "ZEROSHOT_WINS"

    def test_two_different_document_passages_are_two_items(self):
        """The control: identity by passage must not merge two genuinely
        different omissions — the two passages do not nest, so two
        clusters."""
        rows = [_row([_m1(_CUTS[0], DOC_QUOTE)], "ZEROSHOT_WINS") for _ in range(4)] + [
            _row([_m1(_CUTS[1], DOC_QUOTE_B)], "ZEROSHOT_WINS") for _ in range(2)
        ]

        row = jp.consensus_row(rows, [f"p{i}" for i in range(6)])

        (kept,) = row["kept"]
        assert kept["support"] == 4
        (minority,) = row["minority"]
        assert minority["support"] == 2
        # The majority cluster decides its own severity; the minority keeps
        # what its members said without ever deciding.
        assert kept["severity"] == "severe"
        assert minority["severity"] == "severe"


# ---------------------------------------------------------------------------
# #3543 — the META records WHICH pipeline run was judged
# ---------------------------------------------------------------------------


class TestPipelineRunRecord:
    """#3639 review v4: c2-c20 all record the same (model, family, seed,
    run_head) — that tuple distinguishes neither two cycles nor a cycle
    judged against itself. The judge knows which run it read: the states
    and signatures directories, the code_shas read, and a fingerprint of
    the judged pipeline texts. The consensus propagates the record when
    its passes agree, and refuses one consensus over mixed runs."""

    def test_the_pass_meta_names_the_pipeline_run(self, tmp_path):
        world = _with_panel_file(make_world(tmp_path))
        judge = FakeJudge()
        asyncio.run(jp.run(_argv(world), judge_call=judge))
        meta = json.loads((world["out"] / "META.json").read_text(encoding="utf-8"))
        record = meta["pipeline_run"]
        assert record["states_dir"].endswith("states")
        assert record["signatures_dir"].endswith("signatures")
        assert sorted(record["code_shas"]) == []  # the fixture carries none
        # The fingerprint is over the judged texts: one entry per document.
        assert set(record["input_fingerprint"].keys()) == set(PANEL)

    def test_the_fingerprint_tracks_the_judged_texts(self, tmp_path):
        # A pipeline run whose one document's text changed is ANOTHER run.
        world = _with_panel_file(make_world(tmp_path))
        judge = FakeJudge()
        asyncio.run(jp.run(_argv(world), judge_call=judge))
        meta_a = json.loads((world["out"] / "META.json").read_text(encoding="utf-8"))
        # Second pass over the same inputs -> same fingerprint.
        world["out"] = tmp_path / "out2"
        asyncio.run(jp.run(_argv(world), judge_call=judge))
        meta_b = json.loads((world["out"] / "META.json").read_text(encoding="utf-8"))
        assert meta_a["pipeline_run"] == meta_b["pipeline_run"]
        # Now change ONE judged pipeline text: the fingerprint must move.
        changed = world["states"] / f"state_full_{PANEL[0]}.json"
        state = json.loads(changed.read_text(encoding="utf-8"))
        state["state"]["act1_framing"] = "Une analyse differente, autre run."
        changed.write_text(json.dumps(state), encoding="utf-8")
        world["out"] = tmp_path / "out3"
        asyncio.run(jp.run(_argv(world), judge_call=judge))
        meta_c = json.loads((world["out"] / "META.json").read_text(encoding="utf-8"))
        assert meta_c["pipeline_run"] != meta_a["pipeline_run"]
        # ...and it is the TEXTS that moved: only that document's hash differs.
        a, c = meta_a["pipeline_run"], meta_c["pipeline_run"]
        assert a["states_dir"] == c["states_dir"]
        diff = {
            d for d in PANEL if a["input_fingerprint"][d] != c["input_fingerprint"][d]
        }
        assert diff == {PANEL[0]}

    def test_the_consensus_propagates_an_agreeing_record(self, tmp_path):
        world = _with_panel_file(make_world(tmp_path))
        judge = FakeJudge()
        passes = []
        for i in (1, 2, 3):
            world["out"] = tmp_path / f"p{i}"
            asyncio.run(jp.run(_argv(world), judge_call=judge))
            passes.append(world["out"])
        out = tmp_path / "cons3"
        jp.build_consensus(passes, out, PANEL)
        meta = json.loads((out / "META.json").read_text(encoding="utf-8"))
        expected = json.loads(
            (tmp_path / "p1" / "META.json").read_text(encoding="utf-8")
        )["pipeline_run"]
        assert meta["pipeline_run"] == expected

    def test_mixed_reverification_rules_are_refused_before_writing(self, tmp_path):
        world = _with_panel_file(make_world(tmp_path))
        passes = []
        for i in (1, 2):
            world["out"] = tmp_path / f"p{i}"
            asyncio.run(jp.run(_argv(world), judge_call=FakeJudge()))
            passes.append(world["out"])
        meta_path = passes[1] / "META.json"
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        meta["reverified_rule"] = jp.REVERIFY_RULE
        _write_json(meta_path, meta)
        out = tmp_path / "consensus"
        with pytest.raises(SystemExit, match="mixes re-verification rules"):
            jp.build_consensus(passes, out, PANEL)
        assert not out.exists()

    def test_a_consensus_over_two_pipeline_runs_is_refused(self, tmp_path):
        world = _with_panel_file(make_world(tmp_path))
        judge = FakeJudge()
        passes = []
        for i in (1, 2, 3):
            if i == 3:
                # The third pass judged ANOTHER pipeline run.
                changed = world["states"] / f"state_full_{PANEL[0]}.json"
                state = json.loads(changed.read_text(encoding="utf-8"))
                state["state"]["act1_framing"] = "Autre run pour la passe trois."
                changed.write_text(json.dumps(state), encoding="utf-8")
            world["out"] = tmp_path / f"p{i}"
            asyncio.run(jp.run(_argv(world), judge_call=judge))
            passes.append(world["out"])
        with pytest.raises(SystemExit, match="pipeline run"):
            jp.build_consensus(passes, tmp_path / "cons3", PANEL)

    def test_a_first_pass_without_the_record_and_a_later_one_with_it_is_refused(
        self, tmp_path
    ):
        # #3543 item 2 — the refusal reads PRESENCE, not position. The old
        # gate raised only when ``pass_records[0]`` carried a record: a first
        # pass without one and a later pass with one produced a consensus
        # that silently named no run, contradicting "refuses a mixed
        # consensus". Same three passes as the agreeing witness, with the
        # FIRST pass's record removed.
        world = _with_panel_file(make_world(tmp_path))
        judge = FakeJudge()
        passes = []
        for i in (1, 2, 3):
            world["out"] = tmp_path / f"p{i}"
            asyncio.run(jp.run(_argv(world), judge_call=judge))
            passes.append(world["out"])
        first_meta = passes[0] / "META.json"
        meta = json.loads(first_meta.read_text(encoding="utf-8"))
        del meta["pipeline_run"]
        first_meta.write_text(json.dumps(meta), encoding="utf-8")
        with pytest.raises(SystemExit, match="mixes"):
            jp.build_consensus(passes, tmp_path / "cons3", PANEL)

    def test_a_consensus_over_passes_that_all_lack_the_record_names_none(
        self, tmp_path
    ):
        # The c2-c21 shape stays silent: every pass without a record is not a
        # mixed consensus, and the consensus must not invent one.
        world = _with_panel_file(make_world(tmp_path))
        judge = FakeJudge()
        passes = []
        for i in (1, 2, 3):
            world["out"] = tmp_path / f"p{i}"
            asyncio.run(jp.run(_argv(world), judge_call=judge))
            meta_path = world["out"] / "META.json"
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            del meta["pipeline_run"]
            meta_path.write_text(json.dumps(meta), encoding="utf-8")
            passes.append(world["out"])
        out = tmp_path / "cons3"
        jp.build_consensus(passes, out, PANEL)
        meta = json.loads((out / "META.json").read_text(encoding="utf-8"))
        assert "pipeline_run" not in meta
