"""EProver's lack of a proof is not necessarily a countermodel (#3545)."""

from unittest.mock import patch

import pytest

from argumentation_analysis.core.eprover_runner import EProverInputRejected, run_eprover


@pytest.mark.parametrize(
    "status,marker,code,expected",
    [
        ("Theorem", "# Proof found!", 0, True),
        ("CounterSatisfiable", "# No proof found!", 1, False),
    ],
)
def test_only_decisive_szs_statuses_are_verdicts(status, marker, code, expected):
    with patch("argumentation_analysis.core.eprover_runner.subprocess.Popen") as popen:
        process = popen.return_value
        process.returncode = code
        process.communicate.return_value = (f"{marker}\n# SZS status {status}\n", "")
        assert run_eprover("fof(q,conjecture,p).", "eprover") is expected


@pytest.mark.parametrize("status", ["GaveUp", "Timeout", "ResourceOut", "Unknown", ""])
def test_no_proof_without_countermodel_is_not_a_verdict(status):
    with patch("argumentation_analysis.core.eprover_runner.subprocess.Popen") as popen:
        process = popen.return_value
        process.returncode = 1
        process.communicate.return_value = (
            f"# No proof found!\n# SZS status {status}\n",
            "",
        )
        with pytest.raises(RuntimeError, match="without a verdict"):
            run_eprover("fof(q,conjecture,p).", "eprover")


def test_input_refusal_takes_precedence_over_a_marker():
    with patch("argumentation_analysis.core.eprover_runner.subprocess.Popen") as popen:
        process = popen.return_value
        process.returncode = 3
        process.communicate.return_value = (
            "# Proof found!\n# SZS status Theorem\n",
            "bad input",
        )
        with pytest.raises(EProverInputRejected):
            run_eprover("bad", "eprover")


def test_conflicting_szs_statuses_do_not_produce_a_verdict():
    with patch("argumentation_analysis.core.eprover_runner.subprocess.Popen") as popen:
        process = popen.return_value
        process.returncode = 1
        process.communicate.return_value = (
            "# No proof found!\n# SZS status CounterSatisfiable\n# SZS status GaveUp\n",
            "",
        )
        with pytest.raises(RuntimeError, match="without a verdict"):
            run_eprover("fof(q,conjecture,p).", "eprover")
