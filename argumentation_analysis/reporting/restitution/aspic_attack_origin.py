"""Identify ASPIC attacks whose premises were authored by this report."""

from typing import Any, Mapping


def is_report_authored_attack(attack: Mapping[str, Any]) -> bool:
    """Only a nonempty list exclusively of minted counter atoms proves origin."""
    premises = attack.get("attacker_premises")
    return (
        isinstance(premises, (list, tuple))
        and bool(premises)
        and all(isinstance(p, str) and p.startswith("wk_ca_") for p in premises)
    )
