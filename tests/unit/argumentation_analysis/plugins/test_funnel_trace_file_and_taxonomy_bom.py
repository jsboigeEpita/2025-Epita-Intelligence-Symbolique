"""The descent's trace file parses, and a taxonomy file with a BOM is read.

Two defects of ``FallacyWorkflowPlugin``, both silent:

- ``trace_log_path`` receives the descent log, then the structured JSON record.
  The log's handler was still open, in mode ``"w"``, when the record was
  written: the next log line landed at the handler's old offset, the gap filled
  with NUL bytes, and ``json.load`` raised ``Extra data``.
- the taxonomy CSV was read as plain ``utf-8``. On a file that opens with a
  BOM the first column is then named ``\\ufeffPK``, no row carries a ``PK``,
  the wide net resolves no candidate, and the run answers in one-shot.

Both were met on the CoursIA copy of this module, whose taxonomy mirror carries
a BOM. Synthetic text only.
"""

import csv
import json
import logging
from unittest.mock import create_autospec

import pytest
from semantic_kernel.contents import ChatMessageContent, FunctionCallContent
from semantic_kernel.contents.utils.author_role import AuthorRole
from semantic_kernel.kernel import Kernel

from argumentation_analysis.plugins.fallacy_workflow_plugin import (
    FallacyWorkflowPlugin,
)

UNIT = "Ceux qui contestent le projet n'ont rien bâti, donc leur avis ne pèse rien."

_COLUMNS = (
    "PK",
    "path",
    "depth",
    "text_fr",
    "text_en",
    "desc_fr",
    "desc_en",
    "example_fr",
    "example_en",
    "nom_vulgarisé",
)
_ROWS = [
    ("10", "2", "1", "Hors sujet", "Irrelevance", "Sans rapport", "Unrelated"),
    ("11", "2.1", "2", "Ad Hominem", "Ad Hominem", "Vise la personne", "Person"),
]
TAXONOMY = [dict(zip(_COLUMNS, (*row, "", "", row[3]))) for row in _ROWS]

_WIDE_NET = json.dumps(
    [{"fallacy_name": "Ad Hominem", "root_category": "Hors sujet", "confidence": 0.9}]
)
_ONE_SHOT = json.dumps(
    {"fallacy_name": "Ad Hominem", "explanation": "e", "confidence": 0.6}
)


class _ScriptedLLM:
    """The wide net names one leaf; the descent confirms it, or calls nothing."""

    service_id = "scripted-funnel-llm"

    def __init__(self, confirms: bool):
        self.confirms = confirms
        self.wide_net_done = False

    async def get_chat_message_content(self, chat_history, settings=None, kernel=None):
        if self.wide_net_done:
            return _ONE_SHOT
        self.wide_net_done = True
        return _WIDE_NET

    async def get_chat_message_contents(self, chat_history, settings=None, kernel=None):
        if not self.confirms:
            return []
        call = FunctionCallContent(
            id="call_1",
            name="Exploration-confirm_fallacy",
            arguments=json.dumps(
                {
                    "node_pk": "11",
                    "confidence": "0.9",
                    "justification": "L'avis est écarté par la personne.",
                },
                ensure_ascii=False,
            ),
        )
        return [ChatMessageContent(role=AuthorRole.ASSISTANT, items=[call])]


def _plugin(llm, **taxonomy) -> FallacyWorkflowPlugin:
    plugin = FallacyWorkflowPlugin(
        master_kernel=create_autospec(Kernel, instance=True),
        llm_service=llm,
        **taxonomy,
    )
    plugin.descent_sequential = True
    return plugin


def _write_taxonomy(path, encoding: str) -> str:
    with open(path, "w", encoding=encoding, newline="") as out:
        writer = csv.DictWriter(out, fieldnames=_COLUMNS)
        writer.writeheader()
        writer.writerows(TAXONOMY)
    return str(path)


class TestTheTraceFileParses:
    @pytest.mark.parametrize(
        "confirms, regime", [(True, "funnel"), (False, "one_shot")]
    )
    async def test_the_file_is_the_json_record_and_nothing_else(
        self, tmp_path, caplog, confirms, regime
    ):
        trace = tmp_path / "trace.json"
        plugin = _plugin(_ScriptedLLM(confirms), taxonomy_data=TAXONOMY)
        # The log writes nothing below INFO, and a silent handler has no offset
        # to come back to: the defect needs the level a real run logs at.
        caplog.set_level(logging.INFO, logger=plugin.logger.name)
        before = list(plugin.logger.handlers)

        answer = json.loads(
            await plugin.run_guided_analysis(UNIT, trace_log_path=str(trace))
        )

        assert answer["analysis_regime"] == regime, answer
        raw = trace.read_bytes()
        assert b"\x00" not in raw
        record = json.loads(raw.decode("utf-8"))
        assert ("traversal_paths" if confirms else "trace_note") in record
        assert plugin.logger.handlers == before


class TestATaxonomyFileWithABomIsRead:
    @pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig"])
    async def test_the_wide_net_resolves_its_candidate(self, tmp_path, encoding):
        """The BOM-less file is the control: same answer, before and after."""
        path = _write_taxonomy(tmp_path / "taxonomy.csv", encoding)
        plugin = _plugin(_ScriptedLLM(True), taxonomy_file_path=path)

        assert plugin.taxonomy_state == "loaded"
        assert plugin.taxonomy_navigator.get_node("11") is not None
        answer = json.loads(await plugin.run_guided_analysis(UNIT))
        assert answer["analysis_regime"] == "funnel", answer
