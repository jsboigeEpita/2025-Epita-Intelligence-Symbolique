"""Detect a writer addressing the requester instead of producing an act (#4036).

Only an explicit first-person inability/refusal to produce or write the requested
material is a marker. Ordinary caveats, questions, and quoted objections alone
are not enough. This is intentionally a bounded form check, not a classifier of
facts or of the subject matter of an act.
"""

import re

_REFUSAL = re.compile(
    r"\bje\s+(?:ne\s+)?(?:peux|puis|saurais|vais)\s+(?:pas|plus)\s+"
    r"(?:vous\s+)?(?:produire|rédiger|rediger|écrire|ecrire|réécrire|reecrire|fournir|"
    r"présenter|presenter|faire|tisser|construire|livrer|analyser|aider)\b",
    re.IGNORECASE,
)


def is_act_refusal(text: str) -> bool:
    """Whether the writer explicitly refuses to produce the requested act.

    Balanced French and double-quoted spans are data, not the writer's reply.
    Unbalanced quotes are not removed: they cannot reliably delimit a quotation.
    """
    unquoted = re.sub(r'«[^«»]*»|"[^"\n]*"', " ", text)
    return bool(_REFUSAL.search(unquoted))
