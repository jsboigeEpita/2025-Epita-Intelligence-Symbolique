"""Experimental relocation of the strategist's voting details (#4160)."""

import os

ACT1_VOTE_APPENDIX_ENV = "ARGUMENTATION_ACT1_VOTE_APPENDIX"


def act1_vote_appendix_enabled() -> bool:
    """On by default; reject unrecognised values rather than silently changing arms."""
    value = os.environ.get(ACT1_VOTE_APPENDIX_ENV, "").strip().lower()
    if value in ("", "on"):
        return True
    if value == "off":
        return False
    raise ValueError(f"{ACT1_VOTE_APPENDIX_ENV}: expected on or off")
