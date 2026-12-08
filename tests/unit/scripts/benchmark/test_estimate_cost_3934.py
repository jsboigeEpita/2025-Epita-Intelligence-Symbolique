"""Witness for #3934: _estimate_cost follows the tri-state rule.

An unpriced model returns None (unpriced), never a fabricated rate.
Born red on main: the fallback {"input": 1.0, "output": 4.0} returns 0.003
((1000*1.0 + 500*4.0)/1M) for an unknown model instead of None.
"""

import csv
import sys
from pathlib import Path

# Ensure the scripts directory is importable
project_root = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(project_root))

from scripts.benchmark import multi_model_run as mmr  # noqa: E402
from scripts.benchmark.multi_model_run import _estimate_cost  # noqa: E402


class TestEstimateCostTriState:
    """The tri-state rule: priced → float, unpriced → None, never a default rate."""

    def test_priced_model_returns_float(self):
        """A model in COST_TABLE returns a non-None cost."""
        # gpt-5.6-luna is priced: 0.20 input / 1.20 output per MTok
        result = _estimate_cost("gpt-5.6-luna", input_tokens=1000, output_tokens=500)
        assert result is not None
        assert isinstance(result, float)
        expected = (1000 * 0.20 + 500 * 1.20) / 1_000_000
        assert abs(result - expected) < 1e-9

    def test_unpriced_model_returns_none_not_default_rate(self):
        """An unpriced model returns None, never the old {input:1.0, output:4.0} fallback.

        Born red: on main _estimate_cost('gpt-6-luna', ...) returns 0.003
        ((1000*1.0 + 500*4.0)/1M) instead of None.
        """
        result = _estimate_cost("gpt-6-luna", input_tokens=1000, output_tokens=500)
        assert result is None, (
            f"Expected None for unpriced model 'gpt-6-luna', got {result!r}. "
            "The tri-state rule requires None, never a fabricated rate."
        )

    def test_unknown_model_returns_none(self):
        """Any model absent from COST_TABLE returns None."""
        result = _estimate_cost(
            "totally-unknown-model", input_tokens=5000, output_tokens=2000
        )
        assert result is None

    def test_zero_tokens_priced_model_returns_zero(self):
        """Zero tokens on a priced model returns 0.0, not None."""
        result = _estimate_cost("gpt-5.6-luna", input_tokens=0, output_tokens=0)
        assert result is not None
        assert result == 0.0


def _cell(model, cost, success=True):
    return {
        "model": model,
        "text_id": "science",
        "success": success,
        "duration_seconds": 1.0,
        "phases_completed": 1,
        "phases_total": 1,
        "input_tokens": 1000,
        "output_tokens": 500,
        "estimated_cost_usd": cost,
        "arguments_extracted": 0,
        "fallacies_detected": 0,
        "fol_validated": 0,
        "counter_arguments": 0,
    }


class TestReportSaysUnpriced:
    """The report never adds an unpriced cell's made-up price to a total."""

    def test_an_unpriced_model_line_is_marked_not_totalled(self, tmp_path, monkeypatch):
        monkeypatch.setattr(mmr, "RESULTS_DIR", tmp_path)
        report = mmr.generate_report([_cell("gpt-6-luna", None)])
        line = next(
            line for line in report.splitlines() if line.startswith("| gpt-6-luna ")
        )
        assert "unpriced (0/1 cells priced: $0.0000)" in line

    def test_a_priced_line_keeps_its_total(self, tmp_path, monkeypatch):
        monkeypatch.setattr(mmr, "RESULTS_DIR", tmp_path)
        report = mmr.generate_report([_cell("gpt-5.6-luna", 0.0032)])
        line = next(
            line for line in report.splitlines() if line.startswith("| gpt-5.6-luna ")
        )
        assert "$0.0032" in line
        assert "unpriced" not in line

    def test_a_mixed_model_line_says_how_many_cells_are_priced(
        self, tmp_path, monkeypatch
    ):
        monkeypatch.setattr(mmr, "RESULTS_DIR", tmp_path)
        report = mmr.generate_report(
            [_cell("gpt-6-luna", None), _cell("gpt-6-luna", 0.002)]
        )
        line = next(
            line for line in report.splitlines() if line.startswith("| gpt-6-luna ")
        )
        assert "1/2 cells priced: $0.0020" in line

    def test_the_csv_round_trip_keeps_none_instead_of_zero(self, tmp_path, monkeypatch):
        """--report reloads the CSV: an unpriced cell comes back None, not 0.0."""
        monkeypatch.setattr(mmr, "RESULTS_DIR", tmp_path)
        monkeypatch.setattr(mmr, "RAW_CSV_PATH", tmp_path / "raw.csv")
        mmr.save_raw_csv([_cell("gpt-6-luna", None)])
        report = mmr.generate_report(None)
        line = next(
            line for line in report.splitlines() if line.startswith("| gpt-6-luna ")
        )
        assert "unpriced" in line

    def test_the_report_is_written_under_the_gitignored_results_dir(
        self, tmp_path, monkeypatch
    ):
        monkeypatch.setattr(mmr, "RESULTS_DIR", tmp_path)
        mmr.generate_report([_cell("gpt-6-luna", None)])
        assert (tmp_path / "multi_model_comparison.md").is_file()
