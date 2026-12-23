"""The annex of the formal findings the act refuses (#3560, item 108).

The section of the act (:mod:`~.act3_render_contract`) carries the statements
the reader's gate admits, and counts the others. A count is not a finding:
measured free on the c23a states, the 19 refused are three whole frames —
assumption-based argumentation, belief revision, collective attacks — that the
act could not show at all. The repository's own rule says where they go:
« la machinerie vit en annexe » (#1908).

So the document closes on a second fold, beside the dimensional appendix.
Under the title of its frame, every refused statement is printed verbatim,
with the reason it is here. The act does not change: no statement is added to
it, no prose is rewritten.

Since #4115 two more kinds live here: the records of a frame that teach
the reader of the document nothing (« relevé du cadre »: counts of our own
program's lines, one argument backing another), and the full form of a finding the
act prints in a shorter one (« forme complète »).

Two contracts, kept apart on purpose:

* the **dimensional appendix** stays « agrégats de traçabilité uniquement —
  pas de contenu de corpus »; a refused statement quotes the document as
  the acts do, so it does not enter that block;
* this fold says what it carries: the formal statements as the frames word
  them, document excerpts included. It is folded by default, like the
  appendix — nothing here reaches the reader's surface unopened.

The fold holds exactly what the act does not print whole, nothing else: it is
not a dump of the machinery, it is the complement of the act, item by item.

Deterministic, no LLM.
"""

from __future__ import annotations

from typing import Dict, List, Sequence

from .act3_render_contract import RefusedFinding
from .fr_accord import accord

#: The fold's title — what the reader sees before unfolding.
REFUSED_ANNEX_TITLE = "Annexe — constats formels hors de l'acte III"

#: What the fold is, read once on unfold.
REFUSED_ANNEX_LEAD = (
    "Ce que les cadres formels ont établi et que l'acte III ne reproduit pas "
    "tel quel. Chaque constat est donné mot pour mot, sous le titre de son "
    "cadre, avec la raison de sa place ici : « relevé du cadre » pour un "
    "constat qui n'apprend rien au lecteur du document, « forme complète » "
    "quand l'acte en donne une version courte, et sinon ce qui l'empêche de "
    "se lire en prose."
)


def render_refused_annex(refused: Sequence[RefusedFinding]) -> str:
    """The folded annex: every finding the act does not print whole, under its
    frame, with its class.

    Empty when nothing was refused — a fold that holds nothing would say no
    more than the act already does. The frames are printed in the order the
    findings come, and the findings of one frame in the evidence's order.
    """
    if not refused:
        return ""
    frames: Dict[str, List[RefusedFinding]] = {}
    order: List[str] = []
    for item in refused:
        if item.frame not in frames:
            frames[item.frame] = []
            order.append(item.frame)
        frames[item.frame].append(item)

    lines = [
        "",
        "<details>",
        f"<summary>{REFUSED_ANNEX_TITLE} (repliée par défaut)</summary>",
        "",
        REFUSED_ANNEX_LEAD,
        "",
        f"- {accord(len(refused), 'constat', 'constats')} ; "
        f"{accord(len(order), 'cadre', 'cadres')}",
        "",
    ]
    for frame in order:
        lines.append(f"#### {frame}")
        lines.append("")
        for item in frames[frame]:
            lines.append(f"- *({item.klass})* — {item.statement}")
        lines.append("")
    lines.append("</details>")
    return "\n".join(lines) + "\n"
