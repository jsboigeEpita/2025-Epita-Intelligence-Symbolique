"""Experimental relocation of the strategist's voting details (#4160)."""

import os

ACT1_VOTE_APPENDIX_ENV = "ARGUMENTATION_ACT1_VOTE_APPENDIX"


def act1_vote_appendix_enabled() -> bool:
    """Off by default; reject unrecognised values rather than silently changing arms."""
    value = os.environ.get(ACT1_VOTE_APPENDIX_ENV, "").strip().lower()
    if value in ("", "off"):
        return False
    if value == "on":
        return True
    raise ValueError(f"{ACT1_VOTE_APPENDIX_ENV}: expected on or off")
