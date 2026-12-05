"""#3859 — an unreadable failover notice refuses the record; the header names
"absent" and "unreadable" apart.

The cross-review of #3852 found two facts the verdict table conflated.

* **An unreadable notice still says a substitution served.** The route set
  the header and the header could not be read: the model that served is
  unknown, and the provider's own ``body.model`` can echo the requested id,
  so the record cannot be shown to come from another family. It is refused
  — under **its own reason**, the way an unknown family is.
* **"Absent" and "unreadable" are two facts.** A record refused on the
  provider's field alone, with no header at all, printed
  ``aucun (notice illisible ou sans modèle)``: it claimed a substitution
  that never happened, and called an absent header unreadable. The header
  is where a reader forms the diagnosis.

One witness per ask, plus the **mutation control**: the unreadable notice
is what refuses — a reader that never sees one lets the record count.

No network, no key, no paid call: the HTTP client and the judge call are
replaced, and the panel is synthetic.
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from typing import Any, Dict, List

import httpx
import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT))

from scripts.dataset import judge_failover  # noqa: E402
from scripts.dataset import judge_panel as jp  # noqa: E402
from tests.unit.scripts.test_judge_panel_3375 import (  # noqa: E402,F401
    PANEL,
    _argv,
    _no_named_route,
    _synthetic_documents,
    _with_panel_file,
    make_world,
)
from tests.unit.scripts.test_judge_panel_failover_3852 import (  # noqa: E402
    JUDGE,
    PIPELINE_MODEL,
    _chat_body,
    _Client,
    _encoded,
    _notice,
    _NoticeJudge,
    _open_route,
    _Response,
)

#: A header that is present and cannot be read: not base64.
UNREADABLE = "not base64 !!"

#: What a notice that is read, and that names no model, is called in the table.
NAMELESS = "lisible sans modèle nommé"


def _failover_lines(table: str) -> List[str]:
    """The Failover lines of a table — the block the reader diagnoses on."""
    return [line for line in table.splitlines() if line.startswith("- Failover")]


def _wire(
    monkeypatch: pytest.MonkeyPatch,
    body: Dict[str, Any],
    headers: Dict[str, str],
) -> None:
    """The judge's route as the panel uses it: the OpenAI-compatible wire,
    answering one canned response — never the network."""
    _open_route(monkeypatch)
    _Client.response = _Response(body, headers)
    monkeypatch.setattr(httpx, "AsyncClient", _Client)


def _unreadable_pass(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A pass whose judge answers, and whose header nobody could read.

    The wire is the real ``call_judge``: the header is read off the response
    and the record carries the reason it could not be read. Returns the
    pass's directory.
    """
    world = _with_panel_file(make_world(tmp_path))
    _wire(monkeypatch, _chat_body(JUDGE), {judge_failover.NOTICE_HEADER: UNREADABLE})

    code = asyncio.run(jp.run(_argv(world, judge_model=JUDGE)))

    assert code == 2, "the pass must report the refused records as an incomplete panel"
    return world["out"]


def _row_judged_before_the_rule(world: Dict[str, Any]) -> Path:
    """A stored row as a pass that ran **before** the rule wrote it.

    Counted, with a notice nobody could read: the old code flagged it and
    counted it. The row is written by hand here, so the witness does not
    depend on the code it witnesses.
    """
    asyncio.run(jp.run(_argv(world, judge_model=JUDGE), judge_call=_NoticeJudge(None)))
    out = world["out"]
    for path in sorted(out.glob("*.json")):
        if path.name == jp.META_FILENAME:
            continue
        row = json.loads(path.read_text(encoding="utf-8"))
        row["failover_notice_problem"] = (
            f"the {judge_failover.NOTICE_HEADER} header is not readable base64: boom"
        )
        row.pop("failover_refused", None)
        row.pop("failover_refused_kind", None)
        path.write_text(json.dumps(row, ensure_ascii=False, indent=1), encoding="utf-8")
    return out


# ---------------------------------------------------------------------------
# Ask 1 — an unreadable notice refuses the record
# ---------------------------------------------------------------------------


class TestTheUnreadableNoticeRefusesTheRecord:
    def test_a_header_nobody_could_read_refuses_the_record(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        out = _unreadable_pass(tmp_path, monkeypatch)
        rows = jp.load_rows(out)

        assert all(row["state"] == "UNPARSED" for row in rows)
        assert all(row["kept"] == [] for row in rows)
        assert all(row["failover_refused"] for row in rows)

    def test_the_refusal_is_the_notice_own_reason_and_not_a_family(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The model that answered is of another family: the family rule
        passes, and the notice's own reason refuses the record."""
        out = _unreadable_pass(tmp_path, monkeypatch)

        for row in jp.load_rows(out):
            reason = str(row["failover_refused"])
            assert (
                judge_failover.NOTICE_HEADER in reason
            ), "the refusal must name the notice that could not be read"
            assert row["failover_refused_kind"] == judge_failover.REFUSED_FOR_NOTICE

    def test_the_refused_document_is_unjudged_to_the_cycle_runner(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        out = _unreadable_pass(tmp_path, monkeypatch)

        failed, truncated = jp.unjudged_documents(jp.load_rows(out))

        assert failed == list(PANEL)
        assert truncated == []

    def test_a_record_judged_before_the_rule_is_refused_when_it_is_read_again(
        self, tmp_path: Path
    ) -> None:
        """The rule is the reading code's, not the pass's: a record the old
        code counted is refused when the new code reads it back."""
        world = _with_panel_file(make_world(tmp_path))
        out = _row_judged_before_the_rule(world)

        rows = jp.load_rows(out)

        assert all(
            row["state"] == "UNPARSED" for row in rows
        ), "a stored record with an unreadable notice must be refused on read"
        assert all(row["kept"] == [] for row in rows)
        assert all(
            row["failover_refused_kind"] == judge_failover.REFUSED_FOR_NOTICE
            for row in rows
        )
        failed, _truncated = jp.unjudged_documents(rows)
        assert failed == list(PANEL)

    def test_a_notice_nobody_could_read_names_no_model_and_none_is_invented(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The reader is not turned into a guess: no model is named, and the
        record is refused for the notice, not for an invented model."""
        out = _unreadable_pass(tmp_path, monkeypatch)

        rows = jp.load_rows(out)
        assert all(row["failover_models"] == [] for row in rows)
        assert all(row["failover_notice"] is None for row in rows)


# ---------------------------------------------------------------------------
# Ask 3 — the header names "absent" and "unreadable" apart
# ---------------------------------------------------------------------------


class TestTheHeaderNamesTheStatesApart:
    def test_a_refused_record_with_no_header_at_all_says_the_header_was_absent(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The provider's own field says a model of the pipeline's family
        answered. No header was set: the table says so."""
        world = _with_panel_file(make_world(tmp_path))
        _wire(monkeypatch, _chat_body(PIPELINE_MODEL), {})
        asyncio.run(jp.run(_argv(world, judge_model=JUDGE)))

        table = (world["out"] / "TABLE.md").read_text(encoding="utf-8")
        lines = _failover_lines(table)

        assert lines, "a refused record must leave a Failover line"
        assert any(
            "absent" in line for line in lines
        ), "the header must say the notice was ABSENT, not unreadable"
        assert not any(
            "illisible" in line for line in lines
        ), "an absent header is not an unreadable one"
        assert "aucun (notice illisible ou sans modèle)" not in table

    def test_an_unreadable_header_is_named_unreadable_and_never_absent(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        out = _unreadable_pass(tmp_path, monkeypatch)
        lines = _failover_lines((out / "TABLE.md").read_text(encoding="utf-8"))

        assert any(
            "illisible" in line for line in lines
        ), "the header must say the notice was UNREADABLE"
        assert not any(
            "absent" in line for line in lines
        ), "a header nobody could read is not an absent one"
        assert any("REFUS" in line for line in lines)

    def test_a_readable_header_that_names_no_model_is_said_readable(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The third state: a notice was read and it names no model (a
        recovery line). It is neither absent nor unreadable."""
        world = _with_panel_file(make_world(tmp_path))
        _wire(
            monkeypatch,
            _chat_body(JUDGE),
            {judge_failover.NOTICE_HEADER: _encoded(_notice())},
        )
        code = asyncio.run(jp.run(_argv(world, judge_model=JUDGE)))

        lines = _failover_lines((world["out"] / "TABLE.md").read_text(encoding="utf-8"))
        assert code == 0
        assert any(
            NAMELESS in line for line in lines
        ), "a notice that names no model must be named in the header"
        assert not any("absent" in line for line in lines)
        assert not any("illisible" in line for line in lines)

    def test_a_readable_header_naming_a_model_is_neither_of_the_two(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A guard, green before the fix: a notice that names the pipeline's
        family is flagged and refused, and is called neither absent nor
        unreadable."""
        world = _with_panel_file(make_world(tmp_path))
        _wire(
            monkeypatch,
            _chat_body(JUDGE),
            {judge_failover.NOTICE_HEADER: _encoded(_notice(f"cx@{PIPELINE_MODEL}"))},
        )
        asyncio.run(jp.run(_argv(world, judge_model=JUDGE)))

        lines = _failover_lines((world["out"] / "TABLE.md").read_text(encoding="utf-8"))
        assert not any("absent" in line for line in lines)
        assert not any("illisible" in line for line in lines)
        assert any(f"cx@{PIPELINE_MODEL}" in line for line in lines)

    def test_a_record_whose_call_carried_no_notice_leaves_the_header_silent(
        self, tmp_path: Path
    ) -> None:
        """A guard, green before the fix: a panel judged without a notice
        and without a refusal has no Failover line — the table of a clean
        pass is not changed by the rule."""
        world = _with_panel_file(make_world(tmp_path))
        asyncio.run(
            jp.run(_argv(world, judge_model=JUDGE), judge_call=_NoticeJudge(None))
        )

        table = (world["out"] / "TABLE.md").read_text(encoding="utf-8")
        rows = jp.load_rows(world["out"])

        assert _failover_lines(table) == []
        assert all(row["failover_refused"] is None for row in rows)
        assert all(row["state"] in jp.STATES for row in rows)

    def test_the_row_cell_names_the_cause_of_its_refusal(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The header names the documents; the cell names the reason, where
        the reader stands — and the two causes do not read alike."""
        out = _unreadable_pass(tmp_path, monkeypatch)
        table = (out / "TABLE.md").read_text(encoding="utf-8")

        assert "refusé" in table
        assert "n'a pas pu être lu" in table
        assert "n'est pas montré différent du pipeline" not in table

    def test_the_console_names_the_cause_of_the_refusal(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: Any
    ) -> None:
        _unreadable_pass(tmp_path, monkeypatch)

        out = capsys.readouterr().out

        assert "record(s) refused" in out
        assert "judging call(s) failed" not in out
        assert "notice" in out


# ---------------------------------------------------------------------------
# Ask 1 (mutation control) — the unreadable notice is what refuses
# ---------------------------------------------------------------------------


class TestTheMutationControl:
    def test_a_reader_that_never_sees_an_unreadable_notice_makes_the_witness_fail(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The refusal is the notice's: a reader that never sees an
        unreadable notice lets the record count, and the refusal witness
        fails — the witness measures the rule, not the tree."""
        monkeypatch.setattr(judge_failover, "unreadable_refusal", lambda record: None)

        with pytest.raises(AssertionError) as caught:
            _unreadable_pass(tmp_path, monkeypatch)

        assert "the pass must report the refused records" in str(caught.value)
