"""#4026 — a zero-shot briefed for the restitution's deliverable, stamped and never mixed.

The panel's comparator was asked for a classical analysis while the judged
text is the three-act restitution (#4026). Free half, one witness per ask:

- the second prompt (``briefed``) sits beside the generic one, which stays
  byte-identical to what every arm ran under before;
- the arm selects it by name and stamps every answer with the name and the
  template's sha256 — a non-default prompt writes beside the generic arm;
- the judge reads the stamp and records the comparator in its rows, its
  META and its table; answers produced before the stamp are recorded
  ``unstamped``, never ``generic``; a directory mixing two prompts is
  refused before any judge call;
- one helper refuses a reading that spans two prompts; ``condition2`` and
  ``run_cycle --compare-with-tag`` both call it, and ``unstamped`` with
  ``generic`` is one comparator.

No network, no dataset, no key: the judge, the document loader and the
route are replaced; the arm's call is replaced. **Zero paid call.**
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import string
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT))

from scripts.dataset import judge_panel as jp  # noqa: E402
from scripts.dataset import run_zeroshot_arm as arm  # noqa: E402
from scripts.dataset import zeroshot_prompt as zp  # noqa: E402
from scripts.panel import condition2  # noqa: E402
from scripts.panel import run_cycle  # noqa: E402
from tests.unit.scripts.test_condition2_3543 import _row, _write_dir  # noqa: E402
from tests.unit.scripts.test_judge_panel_3375 import (  # noqa: E402,F401
    PANEL,
    _argv,
    _no_named_route,
    _synthetic_documents,
    _with_panel_file,
    make_world,
)

# sha256 of ``ZEROSHOT_PROMPT`` as ``origin/main`` carried it at the commit
# this branch was cut from (2026-12-19), computed with ``git show
# origin/main:scripts/dataset/zeroshot_prompt.py`` executed in a scratch
# namespace (750 characters, 765 bytes in UTF-8). The generic prompt is the
# arm every cycle before #4026 was judged against: a byte that moves is a
# new comparator under the old name.
GENERIC_PROMPT_SHA256 = (
    "d1a902bac61a284a74b77b256a5ab391481b612400ae4d163061fed73da2f329"
)
# sha256 of ``ZEROSHOT_PROMPT_BRIEFED`` as #4026 designed it (1 255
# characters): the coordinator's text, pinned so an edit is a decision.
BRIEFED_PROMPT_SHA256 = (
    "8536867e41f0599934f59335d59107a5e84c297c2cabc2219983f38f9af3d1d8"
)


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _fields(template: str) -> List[Any]:
    """The format fields of a template, as ``string.Formatter`` reads them:
    ``(field_name, format_spec, conversion)`` for each field, in order."""
    return [
        (field, spec, conversion)
        for _, field, spec, conversion in string.Formatter().parse(template)
        if field is not None
    ]


# ---------------------------------------------------------------------------
# The prompts
# ---------------------------------------------------------------------------


class TestTheMappedPrompt:
    def test_exact_template_and_unchanged_default(self):
        mapped = zp.ZEROSHOT_PROMPTS["mapped"]
        assert len(mapped) == 1571
        assert (
            _sha(mapped)
            == "8f7033909fb3acbb0a95808cf0249fea39620ee2d25dbf76fedb13a2bcce14b7"
        )
        assert not mapped.endswith("\n")
        assert _fields(mapped) == [("text", "", None)]
        assert zp.DEFAULT_PROMPT_NAME == "generic"
        assert (
            _sha(zp.ZEROSHOT_PROMPTS[zp.DEFAULT_PROMPT_NAME]) == GENERIC_PROMPT_SHA256
        )
        assert arm.build_prompt("invented", prompt_name="mapped") == mapped.format(
            text="invented"
        )
        assert arm.prompt_stamp("mapped")["prompt_sha256"] == _sha(mapped)
        assert not zp.same_comparator("mapped", "generic")


class TestTheTwoPrompts:
    def test_the_generic_prompt_is_byte_identical_to_origin_main(self):
        assert _sha(zp.ZEROSHOT_PROMPT) == GENERIC_PROMPT_SHA256
        assert len(zp.ZEROSHOT_PROMPT) == 750
        assert zp.ZEROSHOT_PROMPTS["generic"] is zp.ZEROSHOT_PROMPT

    def test_the_briefed_prompt_is_the_designed_text_with_one_text_slot(self):
        assert _sha(zp.ZEROSHOT_PROMPT_BRIEFED) == BRIEFED_PROMPT_SHA256
        assert zp.ZEROSHOT_PROMPTS["briefed"] is zp.ZEROSHOT_PROMPT_BRIEFED
        assert zp.ZEROSHOT_PROMPT_BRIEFED.count("{text}") == 1
        assert _fields(zp.ZEROSHOT_PROMPT_BRIEFED) == [("text", "", None)]
        assert _fields(zp.ZEROSHOT_PROMPT) == [("text", "", None)]
        for template in zp.ZEROSHOT_PROMPTS.values():
            assert template.count("{") == template.count("}") == 1

    def test_both_templates_format_cleanly(self):
        text = "Texte synthétique avec une {accolade} et un % signe."
        for name, template in zp.ZEROSHOT_PROMPTS.items():
            formatted = template.format(text=text)
            assert formatted.count(text) == 1
            assert formatted.endswith(text + "\n---")
            assert "{text}" not in formatted

    def test_the_briefed_prompt_asks_for_the_three_acts_and_the_cap(self):
        prompt = zp.ZEROSHOT_PROMPT_BRIEFED
        for act in ("Acte I", "Acte II", "Acte III"):
            assert act in prompt
        # The Cap (CLAUDE.md): the same map for every side, never a partisan
        # verdict; a report a non-specialist can read.
        assert "lecteur non spécialiste" in prompt
        assert "la même carte pour chaque camp, jamais un verdict partisan" in prompt
        assert "le même traitement à chaque partie" in prompt

    def test_the_briefed_prompt_names_no_instrument_and_no_state(self):
        """The arm has no formal instrument, and a prompt must carry nothing
        of a state: no solver, no gate, no band, no phase name."""
        lowered = zp.ZEROSHOT_PROMPT_BRIEFED.lower()
        for token in (
            "tweety",
            "dung",
            "aspic",
            "jtms",
            "delp",
            "bipola",
            "fol",
            "solveur",
            "porte",
            "gate",
            "bande",
            "band",
            "phase",
            "act1_framing",
            "act2_narrative",
            "act3_conclusion",
            "restitution_acts",
        ):
            assert token not in lowered, token


# ---------------------------------------------------------------------------
# The arm: the selector and its stamp
# ---------------------------------------------------------------------------


def _wire_arm(monkeypatch, tmp_path) -> List[Dict[str, Any]]:
    """The arm's surroundings: no corpus, no endpoint, a replaced CALL that
    records the keyword arguments it was given."""
    monkeypatch.setattr(arm, "RESULTS_DIR", tmp_path / "plain")
    monkeypatch.setattr(arm, "load_definitions", lambda: [])
    monkeypatch.setattr(arm, "parse_doc_ids", lambda *args: None)
    monkeypatch.setattr(
        arm,
        "expand_corpus",
        lambda *args: (
            [
                {
                    "opaque_id": "doc_A",
                    "full_text": "synthetic text",
                    "metadata": {"genre": "synthetic"},
                }
            ],
            [],
            0,
        ),
    )
    monkeypatch.setattr(
        arm,
        "resolve_arm_endpoint",
        lambda: {
            "model_id": "model",
            "base_url": "https://example.invalid",
            "api_key": "synthetic",
        },
    )
    calls: List[Dict[str, Any]] = []

    async def fake_call(endpoint, text, timeout, **kwargs):
        calls.append(dict(kwargs))
        return {
            "status_code": 200,
            "answer": "synthetic answer",
            "finish_reason": "stop",
        }

    monkeypatch.setattr(arm, "call_zeroshot", fake_call)
    return calls


def _read(path: Path) -> Dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


class TestTheArmSelectsAndStamps:
    def test_the_stamp_names_the_prompt_and_hashes_the_template(self):
        generic = arm.prompt_stamp()
        briefed = arm.prompt_stamp("briefed")
        assert generic == {
            "prompt_name": "generic",
            "prompt_sha256": GENERIC_PROMPT_SHA256,
        }
        assert briefed == {
            "prompt_name": "briefed",
            "prompt_sha256": BRIEFED_PROMPT_SHA256,
        }
        # The hash is of the TEMPLATE, before .format: the brief, not the
        # document it was applied to.
        assert briefed["prompt_sha256"] != _sha(arm.build_prompt("doc"))

    def test_the_stamp_rides_in_the_provenance_header(self):
        header = arm.provenance_header("m", "https://gw.example/v1", 0)
        assert header["prompt_name"] == "generic"
        assert header["prompt_sha256"] == GENERIC_PROMPT_SHA256
        assert "--prompt" not in header["command"]
        briefed = arm.provenance_header(
            "m", "https://gw.example/v1", 0, prompt_name="briefed"
        )
        assert briefed["prompt_name"] == "briefed"
        assert briefed["prompt_sha256"] == BRIEFED_PROMPT_SHA256
        # #2353: the recorded line replays the same arm.
        assert briefed["command"].endswith("--prompt briefed")

    def test_an_unknown_prompt_name_is_a_named_error(self):
        for call in (
            lambda: arm.build_prompt("text", prompt_name="other"),
            lambda: arm.provenance_header(
                "m", "https://gw.example/v1", 0, prompt_name=""
            ),
            lambda: arm.build_payload("m", "text", prompt_name="brief"),
        ):
            with pytest.raises(ValueError, match="unknown zero-shot prompt"):
                call()

    def test_the_default_builds_the_historical_bytes_and_the_name_selects(self):
        text = "Texte synthétique."
        assert arm.build_prompt(text) == zp.ZEROSHOT_PROMPT.format(text=text)
        assert arm.build_prompt(
            text, prompt_name="generic"
        ) == zp.ZEROSHOT_PROMPT.format(text=text)
        assert arm.build_prompt(
            text, prompt_name="briefed"
        ) == zp.ZEROSHOT_PROMPT_BRIEFED.format(text=text)
        assert zp.ZEROSHOT_PROMPT.format(
            text=text
        ) != zp.ZEROSHOT_PROMPT_BRIEFED.format(text=text)

    def test_the_source_header_precedes_the_selected_template(self):
        text = "Texte synthétique."
        metadata = {"author": "synthetic-author", "genre": "synthetic-genre"}
        content = arm.build_payload(
            "model", text, source_metadata=metadata, prompt_name="briefed"
        )["messages"][0]["content"]
        header, body = content.split("\n\n", 1)
        assert (
            json.loads(header.removeprefix("Métadonnées de la source : ")) == metadata
        )
        assert body == zp.ZEROSHOT_PROMPT_BRIEFED.format(text=text)

    def test_the_live_call_sends_the_selected_template(self, monkeypatch):
        captured = {}

        class _FakeResponse:
            status_code = 200

            def json(self):
                return {
                    "choices": [
                        {"message": {"content": "answer"}, "finish_reason": "stop"}
                    ],
                    "usage": {"total_tokens": 42},
                }

        class _FakeClient:
            def __init__(self, timeout=None):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *exc):
                return False

            async def post(self, url, json=None, headers=None):
                captured["payload"] = json
                return _FakeResponse()

        import httpx

        monkeypatch.setattr(httpx, "AsyncClient", _FakeClient)
        asyncio.run(
            arm.call_zeroshot(
                {"api_key": "k", "base_url": "https://gw.example/v1", "model_id": "m"},
                "doc",
                timeout=30,
                prompt_name="briefed",
            )
        )
        assert captured["payload"]["messages"][0]["content"] == (
            zp.ZEROSHOT_PROMPT_BRIEFED.format(text="doc")
        )

    async def test_the_run_stamps_each_answer_and_writes_beside_the_generic_arm(
        self, monkeypatch, tmp_path
    ):
        calls = _wire_arm(monkeypatch, tmp_path)
        assert await arm.run_arm(["--prompt", "briefed"]) == 0
        briefed = _read(tmp_path / "plain_briefed" / "doc_A.json")
        assert briefed["provenance"]["prompt_name"] == "briefed"
        assert briefed["provenance"]["prompt_sha256"] == BRIEFED_PROMPT_SHA256
        assert briefed["provenance"]["command"].endswith("--prompt briefed")
        assert calls[0]["prompt_name"] == "briefed"
        # The generic arm's directory is not touched by a briefed run.
        assert not (tmp_path / "plain").exists()

        assert await arm.run_arm([]) == 0
        generic = _read(tmp_path / "plain" / "doc_A.json")
        assert generic["provenance"]["prompt_name"] == "generic"
        assert generic["provenance"]["prompt_sha256"] == GENERIC_PROMPT_SHA256
        assert "--prompt" not in generic["provenance"]["command"]
        # The default reaches the call exactly as before #4026: no new keyword.
        assert calls[1] == {"max_completion_tokens": arm.DEFAULT_MAX_COMPLETION_TOKENS}

        assert await arm.run_arm(["--prompt", "briefed", "--with-source-header"]) == 0
        header = _read(tmp_path / "plain_with_header_briefed" / "doc_A.json")
        assert header["provenance"]["prompt_name"] == "briefed"
        assert header["provenance"]["source_header"] is True
        assert calls[2]["prompt_name"] == "briefed"
        assert calls[2]["source_metadata"] == {"genre": "synthetic"}

    async def test_a_witness_call_that_knows_no_prompt_name_still_runs_the_default(
        self, monkeypatch, tmp_path
    ):
        """The #3460 witness replaces ``call_zeroshot`` with a signature that
        predates #4026: the default run must keep calling it as it did."""
        calls = _wire_arm(monkeypatch, tmp_path)

        async def _old_call(endpoint, doc_text, timeout, max_completion_tokens=32000):
            calls.append({"max_completion_tokens": max_completion_tokens})
            return {
                "status_code": 200,
                "answer": "synthetic answer",
                "finish_reason": "stop",
            }

        monkeypatch.setattr(arm, "call_zeroshot", _old_call)
        assert await arm.run_arm([]) == 0
        assert calls == [{"max_completion_tokens": 32000}]

    async def test_an_unknown_prompt_is_refused_before_the_corpus_is_read(
        self, monkeypatch, tmp_path
    ):
        def _no_corpus():
            raise AssertionError("argparse must refuse the name before any read")

        monkeypatch.setattr(arm, "load_definitions", _no_corpus)
        with pytest.raises(SystemExit) as stopped:
            await arm.run_arm(["--prompt", "other"])
        assert stopped.value.code == 2
        assert not (tmp_path / "plain").exists()

    async def test_the_dry_run_names_the_prompt_and_calls_nothing(
        self, monkeypatch, tmp_path, capsys
    ):
        calls = _wire_arm(monkeypatch, tmp_path)
        assert await arm.run_arm(["--prompt", "briefed", "--dry-run"]) == 0
        out = capsys.readouterr().out
        assert f"prompt: briefed (sha256 {BRIEFED_PROMPT_SHA256})" in out
        assert calls == []
        assert not (tmp_path / "plain_briefed").exists()


# ---------------------------------------------------------------------------
# The judge: the stamp is read back, and a mixed directory is refused
# ---------------------------------------------------------------------------


class _Judge:
    """A judge that answers, and reads nothing."""

    def __init__(self) -> None:
        self.calls: List[str] = []

    async def __call__(self, endpoint, prompt, timeout=600):
        self.calls.append(prompt)
        return {
            "status_code": 200,
            "answer": json.dumps(
                {
                    "identification": "1",
                    "state": "PIPELINE_SUPPLIES",
                    "items": [],
                    "style_notes": [],
                    "conclusion": "Le surplus est formel.",
                }
            ),
            "prompt_tokens": 2000,
            "completion_tokens": 400,
            "usage": {},
        }


def _stamped_world(
    tmp_path: Path, prompt_name: Optional[str] = "briefed", ids=PANEL
) -> Dict[str, Any]:
    """``make_world`` with every zero-shot answer stamped BY THE ARM (its own
    ``provenance_header``): the stamp the judge reads is the stamp the arm
    writes. ``None`` leaves the answers as the pre-#4026 arm wrote them."""
    world = _with_panel_file(make_world(tmp_path, ids=ids))
    if prompt_name is not None:
        for doc_id in ids:
            path = world["zeroshots"] / f"{doc_id}.json"
            record = _read(path)
            record["provenance"] = arm.provenance_header(
                "gpt-5.6-luna", "https://example.invalid/v1", 0, prompt_name=prompt_name
            )
            path.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
    return world


def _pass(world, judge=None, extra=()) -> int:
    return asyncio.run(jp.run(_argv(world, extra=extra), judge_call=judge or _Judge()))


def _with_dir(argv: List[str], flag: str, path: Path) -> List[str]:
    replaced = list(argv)
    replaced[replaced.index(flag) + 1] = str(path)
    return replaced


class TestTheJudgeRecordsTheComparator:
    def test_the_arm_stamp_is_read_back_in_the_rows_the_meta_and_the_table(
        self, tmp_path
    ):
        world = _stamped_world(tmp_path, "briefed")
        assert _pass(world) == 0
        stamp = {"name": "briefed", "sha256": BRIEFED_PROMPT_SHA256}
        meta = _read(world["out"] / jp.META_FILENAME)
        assert meta[jp.ZEROSHOT_PROMPT_KEY] == stamp
        for doc_id in PANEL:
            assert (
                _read(world["out"] / f"{doc_id}.json")[jp.ZEROSHOT_PROMPT_KEY] == stamp
            )
        table = (world["out"] / "TABLE.md").read_text(encoding="utf-8")
        assert "- Consigne du zero-shot comparé : `briefed`" in table
        assert "unstamped" not in table

    def test_the_arm_stamp_of_the_generic_prompt_is_read_back_as_generic(
        self, tmp_path
    ):
        world = _stamped_world(tmp_path, "generic")
        assert _pass(world) == 0
        meta = _read(world["out"] / jp.META_FILENAME)
        assert meta[jp.ZEROSHOT_PROMPT_KEY] == {
            "name": "generic",
            "sha256": GENERIC_PROMPT_SHA256,
        }

    def test_an_answer_without_the_stamp_is_recorded_unstamped_never_generic(
        self, tmp_path
    ):
        world = _stamped_world(tmp_path, None)
        assert _pass(world) == 0
        meta = _read(world["out"] / jp.META_FILENAME)
        assert meta[jp.ZEROSHOT_PROMPT_KEY] == {"name": "unstamped", "sha256": None}
        for doc_id in PANEL:
            row = _read(world["out"] / f"{doc_id}.json")
            assert row[jp.ZEROSHOT_PROMPT_KEY] == {"name": "unstamped", "sha256": None}
        line = next(
            line
            for line in (world["out"] / "TABLE.md")
            .read_text(encoding="utf-8")
            .splitlines()
            if line.startswith("- Consigne du zero-shot comparé")
        )
        assert "`unstamped`" in line
        assert "generic" not in line

    def test_the_reader_names_an_absent_stamp_unstamped(self):
        assert jp.zeroshot_record_prompt({"answer": "x"}) == {
            "name": "unstamped",
            "sha256": None,
        }
        assert jp.zeroshot_record_prompt({"provenance": {"model": "m"}}) == {
            "name": "unstamped",
            "sha256": None,
        }
        assert jp.zeroshot_record_prompt(
            {"provenance": {"prompt_name": "briefed"}}
        ) == {"name": "briefed", "sha256": None}
        assert jp.recorded_comparator_prompt({}) == "unstamped"
        assert (
            jp.recorded_comparator_prompt({jp.ZEROSHOT_PROMPT_KEY: {}}) == "unstamped"
        )
        assert (
            jp.recorded_comparator_prompt({jp.ZEROSHOT_PROMPT_KEY: {"name": "briefed"}})
            == "briefed"
        )

    def test_a_directory_mixing_two_prompts_is_refused_before_any_judge_call(
        self, tmp_path
    ):
        world = _stamped_world(tmp_path, "briefed")
        path = world["zeroshots"] / f"{PANEL[1]}.json"
        record = _read(path)
        record["provenance"] = arm.provenance_header(
            "gpt-5.6-luna", "https://example.invalid/v1", 0
        )
        path.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
        judge = _Judge()
        with pytest.raises(ValueError, match="mixes prompts"):
            _pass(world, judge=judge)
        assert judge.calls == []
        assert not world["out"].exists()

    def test_a_stamp_beside_unstamped_answers_is_refused_too(self, tmp_path):
        """Answers produced before #4026 beside answers stamped after it:
        two names in one directory, refused — the equivalence of the two
        names is the COMPARISON's rule, never a directory's licence."""
        world = _stamped_world(tmp_path, None)
        path = world["zeroshots"] / f"{PANEL[0]}.json"
        record = _read(path)
        record["provenance"] = arm.provenance_header(
            "gpt-5.6-luna", "https://example.invalid/v1", 0
        )
        path.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
        judge = _Judge()
        with pytest.raises(ValueError, match="mixes prompts") as refused:
            _pass(world, judge=judge)
        assert "`generic` on 1 document(s)" in str(refused.value)
        assert "`unstamped` on" in str(refused.value)
        assert judge.calls == []

    def test_one_name_over_two_templates_is_refused(self, tmp_path):
        world = _stamped_world(tmp_path, "briefed")
        path = world["zeroshots"] / f"{PANEL[2]}.json"
        record = _read(path)
        record["provenance"]["prompt_sha256"] = "f" * 64
        path.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
        judge = _Judge()
        with pytest.raises(ValueError, match="mixes prompts"):
            _pass(world, judge=judge)
        assert judge.calls == []

    def test_the_dry_run_names_the_comparator(self, tmp_path, capsys):
        world = _stamped_world(tmp_path, "briefed")
        assert _pass(world, extra=("--dry-run",)) == 0
        out = capsys.readouterr().out
        assert f"zero-shot prompt: briefed (sha256 {BRIEFED_PROMPT_SHA256[:12]})" in out

    def test_the_dry_run_names_an_unstamped_directory_as_read(self, tmp_path, capsys):
        world = _stamped_world(tmp_path, None)
        assert _pass(world, extra=("--dry-run",)) == 0
        out = capsys.readouterr().out
        assert "zero-shot prompt: unstamped (the answers carry no stamp" in out

    def test_the_dry_run_refuses_a_mixed_directory_without_a_call(self, tmp_path):
        world = _stamped_world(tmp_path, "briefed")
        path = world["zeroshots"] / f"{PANEL[0]}.json"
        record = _read(path)
        del record["provenance"]["prompt_name"]
        del record["provenance"]["prompt_sha256"]
        path.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
        judge = _Judge()
        with pytest.raises(ValueError, match="mixes prompts"):
            _pass(world, judge=judge, extra=("--dry-run",))
        assert judge.calls == []


class TestTheConsensusReadsOneComparator:
    def _two_passes(self, tmp_path, second_prompt):
        world = _stamped_world(tmp_path, "generic")
        assert _pass(world) == 0
        other = tmp_path / "zeroshots_other"
        other.mkdir()
        for doc_id in PANEL:
            record = _read(world["zeroshots"] / f"{doc_id}.json")
            record["provenance"] = arm.provenance_header(
                "gpt-5.6-luna",
                "https://example.invalid/v1",
                0,
                prompt_name=second_prompt,
            )
            (other / f"{doc_id}.json").write_text(
                json.dumps(record, ensure_ascii=False), encoding="utf-8"
            )
        out2 = tmp_path / "out2"
        argv = _with_dir(_argv(world), "--zeroshot-dir", other)
        argv[argv.index("--out-dir") + 1] = str(out2)
        assert asyncio.run(jp.run(argv, judge_call=_Judge())) == 0
        return world["out"], out2

    def test_a_consensus_carries_the_comparator_of_its_passes(self, tmp_path):
        first, second = self._two_passes(tmp_path, "generic")
        consensus = tmp_path / "cons"
        argv = [
            "--consensus",
            str(first),
            str(second),
            "--panel-file",
            str(tmp_path / "panel.txt"),
            "--out-dir",
            str(consensus),
        ]
        assert asyncio.run(jp.run(argv, judge_call=None)) == 0
        meta = _read(consensus / jp.META_FILENAME)
        assert meta[jp.ZEROSHOT_PROMPT_KEY]["name"] == "generic"

    def test_a_consensus_over_passes_judged_against_two_prompts_is_refused(
        self, tmp_path
    ):
        first, second = self._two_passes(tmp_path, "briefed")
        consensus = tmp_path / "cons"
        argv = [
            "--consensus",
            str(first),
            str(second),
            "--panel-file",
            str(tmp_path / "panel.txt"),
            "--out-dir",
            str(consensus),
        ]
        with pytest.raises(SystemExit, match="different zero-shot prompts"):
            asyncio.run(jp.run(argv, judge_call=None))
        assert not consensus.exists()

    def test_unstamped_and_generic_passes_are_one_consensus(self, tmp_path):
        """A pass re-run after #4026 (stamped ``generic``) beside passes
        stored before it (``unstamped``): one comparator, one consensus."""
        world = _stamped_world(tmp_path, None)
        assert _pass(world) == 0
        # The same directory, read under the stamp: the second pass's answers
        # carry the generic stamp.
        stamped = tmp_path / "zeroshots_stamped"
        stamped.mkdir()
        for doc_id in PANEL:
            record = _read(world["zeroshots"] / f"{doc_id}.json")
            record["provenance"] = arm.provenance_header(
                "gpt-5.6-luna", "https://example.invalid/v1", 0
            )
            (stamped / f"{doc_id}.json").write_text(
                json.dumps(record, ensure_ascii=False), encoding="utf-8"
            )
        out2 = tmp_path / "out2"
        argv = _with_dir(_argv(world), "--zeroshot-dir", stamped)
        argv[argv.index("--out-dir") + 1] = str(out2)
        assert asyncio.run(jp.run(argv, judge_call=_Judge())) == 0
        consensus = tmp_path / "cons"
        argv = [
            "--consensus",
            str(world["out"]),
            str(out2),
            "--panel-file",
            str(tmp_path / "panel.txt"),
            "--out-dir",
            str(consensus),
        ]
        assert asyncio.run(jp.run(argv, judge_call=None)) == 0
        # The consensus carries its FIRST pass's stamp, recorded as read.
        meta = _read(consensus / jp.META_FILENAME)
        assert meta[jp.ZEROSHOT_PROMPT_KEY] == {"name": "unstamped", "sha256": None}
        assert "`unstamped`" in (consensus / "TABLE.md").read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# The ONE helper, and the two instruments that compare two readings
# ---------------------------------------------------------------------------


class TestTheCompareHelper:
    def test_it_refuses_generic_against_briefed_and_names_both_sides(self):
        with pytest.raises(SystemExit) as refused:
            zp.refuse_comparator_mix(
                "generic",
                "briefed",
                side_a="the previous cycle",
                side_b="the current cycle",
            )
        message = str(refused.value)
        assert "`generic`" in message and "`briefed`" in message
        assert "the previous cycle" in message and "the current cycle" in message
        assert "#4026" in message

    def test_it_refuses_briefed_against_unstamped(self):
        with pytest.raises(SystemExit, match="`unstamped`"):
            zp.refuse_comparator_mix("briefed", "unstamped", side_a="a", side_b="b")

    @pytest.mark.parametrize(
        "name_a, name_b",
        [
            ("unstamped", "generic"),
            ("generic", "unstamped"),
            ("generic", "generic"),
            ("unstamped", "unstamped"),
            ("briefed", "briefed"),
        ],
    )
    def test_it_accepts_unstamped_with_generic_and_each_name_with_itself(
        self, name_a, name_b
    ):
        zp.refuse_comparator_mix(name_a, name_b, side_a="a", side_b="b")
        assert zp.same_comparator(name_a, name_b)


def _tagged(root: Path, tag: str, judge: str, rows, prompt=None) -> Path:
    """A consensus directory as tag mode resolves it, with the comparator its
    META records (``None``: a consensus recorded before #4026)."""
    path = _write_dir(
        root / f"judge_panel_3375_{tag}_{judge}_cons6",
        rows,
        judge_family=judge,
    )
    if prompt is not None:
        meta_path = path / jp.META_FILENAME
        meta = _read(meta_path)
        meta[jp.ZEROSHOT_PROMPT_KEY] = {"name": prompt, "sha256": None}
        meta_path.write_text(json.dumps(meta), encoding="utf-8")
    return path


def _condition2(root: Path, current: str, previous: str, out: Path) -> int:
    return condition2.main(
        [
            "--tag",
            current,
            "--previous-tag",
            previous,
            "--judge",
            "l",
            "--results-root",
            str(root),
            "--out",
            str(out),
        ]
    )


class TestCondition2RefusesAChangeOfComparator:
    def _pair(self, tmp_path, current_prompt, previous_prompt):
        root = tmp_path / "results"
        _tagged(
            root, "t_cur", "l", [_row("doc_A", core=True, severe=False)], current_prompt
        )
        _tagged(
            root,
            "t_prev",
            "l",
            [_row("doc_A", core=False, severe=False)],
            previous_prompt,
        )
        return root, tmp_path / "condition2.json"

    def test_a_pair_judged_against_two_prompts_is_refused(self, tmp_path):
        root, out = self._pair(tmp_path, "briefed", "generic")
        with pytest.raises(SystemExit, match="zero-shot prompt"):
            _condition2(root, "t_cur", "t_prev", out)
        assert not out.exists()

    def test_the_refusal_names_both_comparators_and_the_way_out(self, tmp_path):
        root, out = self._pair(tmp_path, "briefed", "generic")
        with pytest.raises(SystemExit) as refused:
            _condition2(root, "t_cur", "t_prev", out)
        message = str(refused.value)
        assert "`generic`" in message and "`briefed`" in message
        assert "--new-series" in message

    def test_a_briefed_cycle_against_an_unstamped_one_is_refused(self, tmp_path):
        root, out = self._pair(tmp_path, "briefed", None)
        with pytest.raises(SystemExit, match="zero-shot prompt"):
            _condition2(root, "t_cur", "t_prev", out)

    def test_unstamped_with_generic_is_one_comparator_and_the_reading_records_both(
        self, tmp_path
    ):
        root, out = self._pair(tmp_path, "generic", None)
        assert _condition2(root, "t_cur", "t_prev", out) == 0
        result = _read(out)
        assert result["comparator_prompt"] == {
            "previous": "unstamped",
            "current": "generic",
        }
        assert result["provenance"]["comparator_prompts"] == {
            "previous": {"l": "unstamped"},
            "current": {"l": "generic"},
        }

    def test_two_briefed_cycles_are_compared(self, tmp_path):
        root, out = self._pair(tmp_path, "briefed", "briefed")
        assert _condition2(root, "t_cur", "t_prev", out) == 0
        assert _read(out)["comparator_prompt"] == {
            "previous": "briefed",
            "current": "briefed",
        }

    def test_the_families_of_one_role_must_judge_one_comparator(self, tmp_path):
        root = tmp_path / "results"
        _tagged(root, "t_cur", "l", [_row("doc_A", core=True, severe=False)], "generic")
        _tagged(root, "t_cur", "g", [_row("doc_A", core=True, severe=False)], "briefed")
        _tagged(
            root, "t_prev", "l", [_row("doc_A", core=False, severe=False)], "generic"
        )
        _tagged(
            root, "t_prev", "g", [_row("doc_A", core=False, severe=False)], "generic"
        )
        with pytest.raises(SystemExit, match="the current family l"):
            condition2.main(
                [
                    "--tag",
                    "t_cur",
                    "--previous-tag",
                    "t_prev",
                    "--judge",
                    "l",
                    "--judge",
                    "g",
                    "--results-root",
                    str(root),
                    "--out",
                    str(tmp_path / "condition2.json"),
                ]
            )

    def test_a_baseline_names_its_comparator(self, tmp_path):
        root = tmp_path / "results"
        _tagged(root, "t_new", "l", [_row("doc_A", core=True, severe=False)], "briefed")
        out = tmp_path / "condition2.json"
        rc = condition2.main(
            [
                "--new-series",
                "--tag",
                "t_new",
                "--judge",
                "l",
                "--results-root",
                str(root),
                "--out",
                str(out),
            ]
        )
        assert rc == 0
        assert _read(out)["comparator_prompt"] == {"current": "briefed"}


HEAD = {"head": "a" * 40, "tree": "b" * 40, "dirty": False}
CREDIT = {"usage": 0.0, "limit": 100.0, "limit_remaining": 100.0}


def _cycle_config(root: Path, prompt=None, compared="c26", **extra) -> run_cycle.Config:
    panel_file = root / "panel.txt"
    panel_file.write_text("doc_A\n", encoding="utf-8")
    zeroshot = root / "zeroshot"
    zeroshot.mkdir(exist_ok=True)
    record = {"answer": "an invented zero-shot reading"}
    if prompt is not None:
        record["provenance"] = arm.prompt_stamp(prompt)
    (zeroshot / "doc_A.json").write_text(json.dumps(record), encoding="utf-8")
    return run_cycle.Config(
        tag="c27",
        panel_file=panel_file,
        zeroshot_dir=zeroshot,
        judges=[run_cycle.parse_judge("g=invented-model")],
        passes=3,
        compare_with_tag=compared,
        stage="all",
        results_root=root / "results",
        kb_root=root / "kb",
        **extra,
    )


def _run_cycle(cfg: run_cycle.Config) -> Dict[str, Any]:
    calls: List[str] = []

    def runner(step: run_cycle.Step) -> int:
        calls.append(step.name)
        step.log.parent.mkdir(parents=True, exist_ok=True)
        return 0

    summary = run_cycle.run_cycle(
        cfg,
        runner=runner,
        credit=lambda: dict(CREDIT),
        head=lambda: dict(HEAD),
    )
    summary["_calls"] = calls
    return summary


def _compared_tag(root: Path, tag: str = "c26", prompt=None) -> Path:
    """The compared tag's directory, with the cycle record a runner wrote
    (``None``: a tag that recorded no comparator — every cycle before
    #4026)."""
    cycle_dir = root / "results" / "panel_cycles" / tag
    cycle_dir.mkdir(parents=True)
    record: Dict[str, Any] = {"tag": tag}
    if prompt is not None:
        record[jp.ZEROSHOT_PROMPT_KEY] = {"name": prompt, "sha256": None}
    (cycle_dir / run_cycle.CYCLE_RECORD).write_text(
        json.dumps(record), encoding="utf-8"
    )
    return cycle_dir


class TestTheCycleRecordsItsComparatorAndRefusesAChange:
    def test_the_cycle_record_carries_the_comparator_prompt(self, tmp_path):
        cfg = _cycle_config(tmp_path, "briefed", compared=None)
        summary = _run_cycle(cfg)
        assert summary["zeroshot_prompt"]["name"] == "briefed"
        assert summary["zeroshot_prompt"]["sha256"] == BRIEFED_PROMPT_SHA256
        assert summary["zeroshot_prompt"] == {
            "name": "briefed",
            "sha256": BRIEFED_PROMPT_SHA256,
            "stamped": 1,
            "unstamped": 0,
        }
        record = _read(cfg.cycle_dir / run_cycle.CYCLE_RECORD)
        assert record["zeroshot_prompt"] == summary["zeroshot_prompt"]

    def test_an_unstamped_directory_is_recorded_as_read(self, tmp_path):
        cfg = _cycle_config(tmp_path, None, compared=None)
        summary = _run_cycle(cfg)
        assert summary["zeroshot_prompt"] == {
            "name": "unstamped",
            "sha256": None,
            "stamped": 0,
            "unstamped": 1,
        }

    def test_a_compared_tag_judged_against_another_prompt_stops_the_cycle_before_it_spends(
        self, tmp_path
    ):
        cfg = _cycle_config(tmp_path, "briefed")
        _compared_tag(tmp_path, prompt="generic")
        summary = _run_cycle(cfg)
        assert summary["_calls"] == []
        assert summary["exit_code"] == run_cycle.EXIT_STOPPED
        assert "`briefed`" in str(summary["stopped"])
        assert "`generic`" in str(summary["stopped"])
        assert "tag c26" in str(summary["stopped"])
        # No paid step ran: the free record carries the stop and the comparator.
        free = _read(cfg.cycle_dir / run_cycle.FREE_RECORD)
        assert free["stopped"] == summary["stopped"]
        assert free["zeroshot_prompt"]["name"] == "briefed"
        assert not (cfg.cycle_dir / run_cycle.CYCLE_RECORD).exists()
        events = [
            json.loads(line)
            for line in (cfg.cycle_dir / "status.jsonl")
            .read_text(encoding="utf-8")
            .splitlines()
        ]
        assert [event["event"] for event in events].count("comparator_refused") == 1

    def test_a_briefed_cycle_against_a_tag_without_a_record_is_refused(self, tmp_path):
        """A tag that recorded nothing is ``unstamped`` — one comparator
        with ``generic``, never with ``briefed``."""
        cfg = _cycle_config(tmp_path, "briefed")
        (tmp_path / "results" / "panel_cycles" / "c26").mkdir(parents=True)
        summary = _run_cycle(cfg)
        assert summary["_calls"] == []
        assert "`unstamped`" in str(summary["stopped"])

    def test_an_unstamped_cycle_against_a_generic_tag_is_not_refused(self, tmp_path):
        cfg = _cycle_config(tmp_path, None)
        _compared_tag(tmp_path, prompt="generic")
        summary = _run_cycle(cfg)
        assert "pipeline" in summary["_calls"]

    def test_a_generic_cycle_against_a_tag_without_a_record_is_not_refused(
        self, tmp_path
    ):
        cfg = _cycle_config(tmp_path, "generic")
        (tmp_path / "results" / "panel_cycles" / "c26").mkdir(parents=True)
        summary = _run_cycle(cfg)
        assert "pipeline" in summary["_calls"]

    def test_a_directory_mixing_two_prompts_stops_the_cycle_before_the_pipeline(
        self, tmp_path
    ):
        cfg = _cycle_config(tmp_path, "briefed", compared=None)
        path = cfg.zeroshot_dir / "doc_B.json"
        path.write_text(json.dumps({"answer": "another reading"}), encoding="utf-8")
        cfg.panel_file.write_text("doc_A\ndoc_B\n", encoding="utf-8")
        summary = _run_cycle(cfg)
        assert summary["_calls"] == []
        assert summary["exit_code"] == run_cycle.EXIT_STOPPED
        assert "mixes prompts" in str(summary["stopped"])

    def test_the_paid_record_is_read_before_the_free_one(self, tmp_path):
        cycle_dir = tmp_path / "cycle"
        cycle_dir.mkdir()
        (cycle_dir / run_cycle.FREE_RECORD).write_text(
            json.dumps({jp.ZEROSHOT_PROMPT_KEY: {"name": "briefed"}}), encoding="utf-8"
        )
        assert run_cycle.compared_comparator_prompt(cycle_dir) == "briefed"
        (cycle_dir / run_cycle.CYCLE_RECORD).write_text(
            json.dumps({jp.ZEROSHOT_PROMPT_KEY: {"name": "generic"}}), encoding="utf-8"
        )
        assert run_cycle.compared_comparator_prompt(cycle_dir) == "generic"
        assert run_cycle.compared_comparator_prompt(None) == "unstamped"
        assert run_cycle.compared_comparator_prompt(tmp_path / "absent") == "unstamped"


class TestTheMutationControl:
    """The refusals are the helper's: with the helper made to agree on
    everything, each refused pair goes through — so the witnesses above
    measure the helper and not an accident of their fixtures."""

    def test_condition2_lets_the_pair_through_when_the_helper_always_agrees(
        self, tmp_path, monkeypatch
    ):
        root = tmp_path / "results"
        _tagged(root, "t_cur", "l", [_row("doc_A", core=True, severe=False)], "briefed")
        _tagged(
            root, "t_prev", "l", [_row("doc_A", core=False, severe=False)], "generic"
        )
        monkeypatch.setattr(condition2, "refuse_comparator_mix", lambda *a, **k: None)
        assert _condition2(root, "t_cur", "t_prev", tmp_path / "condition2.json") == 0

    def test_the_cycle_pays_when_the_helper_always_agrees(self, tmp_path, monkeypatch):
        cfg = _cycle_config(tmp_path, "briefed")
        _compared_tag(tmp_path, prompt="generic")
        monkeypatch.setattr(run_cycle, "refuse_comparator_mix", lambda *a, **k: None)
        summary = _run_cycle(cfg)
        assert "pipeline" in summary["_calls"]
