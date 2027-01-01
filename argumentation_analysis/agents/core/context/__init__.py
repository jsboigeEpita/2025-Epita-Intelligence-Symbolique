"""Personas that read the situation before the analysis (#3377, Epic #3374).

Two producers live here, each on its own capability, each read downstream by a
production phase:

- :mod:`~argumentation_analysis.agents.core.context.historian` — what was
  at stake when the document was said, and for whom (capability
  ``historical_context``);
- :mod:`~argumentation_analysis.agents.core.context.confirmed_details` — the
  figures and names a statement of the historian carries, looked up in the
  document and its record (#4442): a statement with one found nowhere is
  withdrawn;
- :mod:`~argumentation_analysis.agents.core.context.strategist` — the game being
  played: players, options, preference profile, and the manipulability the
  governance engine actually COMPUTES (capability ``strategic_read``);
- :mod:`~argumentation_analysis.agents.core.context.stated_dates` — the explicit
  dates a document states, read deterministically with quote and offset
  (#3479): not a persona and no capability of its own — the historian's
  instrument, so its dating is confronted with the text's own references.

Both write MODEL KNOWLEDGE: what the model brings to the document, never what
the document says. The measured gap (#2841 M1) is exactly this one — the
pipeline forbids itself what the model knows, the same-model zero-shot does not,
and on an undated document the render says "the date is only a deduction from
the content" while the zero-shot dates it in its title line.

The labelling discipline is the whole point, so it is stamped by the producer
and never read from the model's reply: `stamp_basis` walks the items and writes
``basis`` itself. A model that forgets the label — or claims another one —
cannot pass its guess off as the text's own content.
"""

from __future__ import annotations

from typing import Any, Dict, Iterable

#: The only basis a persona item may carry. Downstream readers compare against
#: this constant, never against a literal, so a rename cannot leave a consumer
#: silently accepting an unlabelled claim.
MODEL_KNOWLEDGE_BASIS = "model_knowledge"

#: French label the restitution renders. The report is French; the state stays
#: language-neutral so an English renderer can map it differently.
MODEL_KNOWLEDGE_LABEL_FR = "savoir du modèle"

#: Basis written by a producer that read the document itself. Kept distinct so
#: a reader can tell "the text says it" from "the model knows it" without
#: parsing prose.
TEXT_BASIS = "text"

#: #3748 — #3461's negation rule, in ONE text. The rule forbids a writer to
#: say what the TEXT LACKS (« le texte ne dit pas X »): a provenance says WHERE
#: a claim comes from, never what the document omits. The rule lived inline in
#: Act I's prompt, so the producers upstream of it were never told — on the
#: panel cycle c22a the historian wrote the absence claim and Act I relayed it
#: (the trace, 0 LLM calls, is in #3748's issue). The rule now travels: the
#: historian's prompt and Act I's read THIS constant, and Act I renders it
#: byte for byte as it rendered it inline — the bullet's own line breaks are
#: part of the text (#3461's witness scans Act I's prompt for the one-line
#: negation, and this bullet breaks that line).
ABSENCE_CLAIM_RULE = (
    "- N'ÉCRIS JAMAIS « le texte ne dit pas X », « le texte ne l'énonce\n"
    "  pas » ni aucune variante de cette négation, SAUF pour une citation\n"
    "  étiquetée non ancrée : là SEULEMENT un contrôle a réellement tourné\n"
    "  (la citation proposée n'a pas été retrouvée telle quelle — jamais\n"
    "  « le texte ne porte pas ce passage », #3556). Une position « savoir\n"
    "  du modèle » se présente comme une lecture non vérifiée contre le\n"
    "  texte — jamais comme une absence dans le texte."
)


# #3748: shared verbatim by the Act II and Act III writer prompts.
ABSENCE_SCOPE_RULE = (
    "- QUESTION — PORTÉE D'UNE ABSENCE : une absence que tu constates ne\n"
    "  porte JAMAIS sur le texte, toujours sur ce que l'analyse en a\n"
    "  porté. Dis ce que les unités analysées n'établissent pas (« les\n"
    "  revendications citées ici n'en portent pas la trace nette »),\n"
    "  jamais que le texte ne le montre ou ne le contient pas. Tu n'as lu\n"
    "  que ces unités : une absence dans l'analyse n'est pas une absence\n"
    "  dans le texte.\n"
)

# #4322: the same guard for a writer that receives only what speaks of the
# document. The rule above tells the writer to say what « the analysis » or
# « the analysed units » did not carry, which is a sentence about our run.
ABSENCE_IN_THE_TEXT_RULE = (
    "- N'AFFIRME AUCUNE ABSENCE DANS LE TEXTE : tu n'en as reçu que les\n"
    "  passages ci-dessus. D'un passage cité, tu peux dire ce qu'il ne donne\n"
    "  pas ; du texte entier, n'écris jamais qu'il ne dit pas, ne montre pas\n"
    "  ou ne prouve pas quelque chose.\n"
)


def stamp_basis(items: Iterable[Dict[str, Any]], basis: str = MODEL_KNOWLEDGE_BASIS):
    """Stamp ``basis`` on every item produced by a persona.

    Returns a new list of new dicts: the caller's objects are never mutated, so
    a caller cannot hand back a half-labelled item by reusing one.

    The stamp is unconditional by design. A producer that let the model choose
    its own basis would turn the one guarantee this module exists for into a
    convention — and the first model that answers ``"text"`` would launder a
    deduction into a quotation.
    """
    stamped: list = []
    for item in items or []:
        if not isinstance(item, dict):
            continue
        copy = dict(item)
        copy["basis"] = basis
        stamped.append(copy)
    return stamped


__all__ = [
    "ABSENCE_CLAIM_RULE",
    "ABSENCE_IN_THE_TEXT_RULE",
    "ABSENCE_SCOPE_RULE",
    "MODEL_KNOWLEDGE_BASIS",
    "MODEL_KNOWLEDGE_LABEL_FR",
    "TEXT_BASIS",
    "stamp_basis",
]
