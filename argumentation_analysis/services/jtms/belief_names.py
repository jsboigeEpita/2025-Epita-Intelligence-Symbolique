"""Names reserved by JTMS bookkeeping rather than discourse beliefs.

This convention recognises the names used by the retraction machinery; it
cannot distinguish a free-text claim that itself begins with a reserved prefix.
"""

CONTRADICTION_BELIEF = "_CONTRADICTION_"


def is_discourse_belief(name: str) -> bool:
    """Whether a name is outside the reserved retraction bookkeeping names."""
    return name != CONTRADICTION_BELIEF and not name.startswith(("FALLACY:", "defeat:"))
