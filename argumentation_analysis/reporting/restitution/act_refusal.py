"""Detect a writer addressing the requester instead of producing an act (#4036).

The marker is the writer speaking in the first person about the text it was asked
for: an inability or a refusal to write it (« je ne peux toutefois pas
reproduire… », « je ne rédigerai pas… »), or a word about having written it or
being about to (« j'ai rédigé l'acte », « je vais donc rédiger le récit »).
Ordinary caveats (« je ne les déduis pas »), questions, and quoted objections
alone are not enough. This is intentionally a bounded form check, not a
classifier of facts or of the subject matter of an act.
"""

import re

#: An adverb the writer slips in: « je ne peux toutefois pas », « je vais donc ».
_ADVERB = r"(?:(?:donc|toutefois|cependant|malheureusement|pourtant|en revanche)\s+)?"
#: What the writer was asked for, named as such.
_REQUESTED = (
    r"(?:l['’]acte|(?:le|ce|un|votre)\s+(?:récit|rapport|cadrage|acte|texte)"
    r"|(?:la|cette|une|votre)\s+(?:conclusion|narration|version|synthèse))\b"
)

_REFUSAL = re.compile(
    rf"\bje\s+(?:ne\s+)?(?:peux|puis|saurais|vais)\s+{_ADVERB}(?:pas|plus)\s+"
    r"(?:vous\s+)?(?:produire|reproduire|rédiger|rediger|écrire|ecrire|réécrire|"
    r"reecrire|fournir|présenter|presenter|faire|tisser|construire|livrer|analyser|"
    r"aider)\b"
    rf"|\bje\s+ne\s+(?:rédigerai|écrirai|réécrirai|produirai|fournirai|livrerai)\s+"
    rf"{_ADVERB}(?:pas|plus)\b"
    rf"|\bj['’]ai\s+{_ADVERB}(?:rédigé|écrit|réécrit|produit)\s+{_REQUESTED}"
    rf"|\bje\s+vais\s+{_ADVERB}(?:rédiger|écrire|réécrire|produire)\s+{_REQUESTED}",
    re.IGNORECASE,
)


def is_act_refusal(text: str) -> bool:
    """Whether the writer talks to the requester about the act it was asked for.

    Balanced French and double-quoted spans are data, not the writer's reply.
    Unbalanced quotes are not removed: they cannot reliably delimit a quotation.
    """
    unquoted = re.sub(r'«[^«»]*»|"[^"\n]*"', " ", text)
    return bool(_REFUSAL.search(unquoted))
