"""Witness for #3934: _estimate_cost follows the tri-state rule.

An unpriced model returns None (unpriced), never a fabricated rate.
Born red: today's fallback {"input": 1.0, "output": 4.0} returns 0.005
instead of None for an unknown model.
"""
import sys
from pathlib import Path

# Ensure the scripts directory is importable
project_root = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(project_root))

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

        Born red: today _estimate_cost('gpt-6-luna', ...) returns 0.005
        (1000*1.0 + 500*4.0)/1M instead of None.
        """
        result = _estimate_cost("gpt-6-luna", input_tokens=1000, output_tokens=500)
        assert result is None, (
            f"Expected None for unpriced model 'gpt-6-luna', got {result!r}. "
            "The tri-state rule requires None, never a fabricated rate."
        )

    def test_unknown_model_returns_none(self):
        """Any model absent from COST_TABLE returns None."""
        result = _estimate_cost("totally-unknown-model", input_tokens=5000, output_tokens=2000)
        assert result is None

    def test_zero_tokens_priced_model_returns_zero(self):
        """Zero tokens on a priced model returns 0.0, not None."""
        result = _estimate_cost("gpt-5.6-luna", input_tokens=0, output_tokens=0)
        assert result is not None
        assert result == 0.0
