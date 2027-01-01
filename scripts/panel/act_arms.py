"""The arms an act re-draw may switch, for both command lines (#4079, #3748).

``act_replay_live`` runs the acts and ``replay_acts`` launches it; the launcher
imports the runner only once live acts are asked for, so the table both parsers
read lives here, with no import beyond the standard library.
"""

from __future__ import annotations

import argparse
from typing import Dict, Tuple

#: The arms an act re-draw may switch: the pipeline's own context key, the
#: values it takes, and what it does. The recorded state never chooses one.
ACT_ARMS: Dict[str, Tuple[Tuple[str, ...], str]] = {
    "carrying_fallacies": (
        ("off", "on"),
        "name the central claims the flagged passages state (#4079)",
    ),
    "blind_spot_check": (
        ("off", "withdraw"),
        "withdraw from the personas' blind spots what the whole document speaks "
        "of (#3748); on when left out, its short calls are counted in the bound",
    ),
    "opening_check": (
        ("off", "withdraw"),
        "confront what an act places at the opening with the start of the "
        "document, and withdraw the place when it is elsewhere (#4090); on when "
        "left out, one short call per such sentence, counted in the bound",
    ),
    "speaker_party_check": (
        ("off", "on"),
        "ask the whole document who speaks and which parties it names before "
        "Act I calls them unverified (#3556); on when left out, one call, counted "
        "in the bound",
    ),
}


def add_arm_arguments(parser: argparse.ArgumentParser) -> None:
    """One switch per arm, on both command lines, from one table."""
    for name, (values, help_text) in ACT_ARMS.items():
        parser.add_argument(
            "--" + name.replace("_", "-"),
            choices=values,
            default=None,
            help=f"with live acts: {help_text}",
        )


def declared_arms(args: argparse.Namespace) -> Dict[str, str]:
    """The arms the command line names; an arm left out is not in the map."""
    return {
        name: value
        for name in ACT_ARMS
        if (value := getattr(args, name, None)) is not None
    }
