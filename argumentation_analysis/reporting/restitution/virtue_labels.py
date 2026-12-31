"""The reader-facing name of each quality virtue (#3244).

The state's identifiers (``clarte``, ``refutation_constructive``…) are the
vocabulary of the machinery. The reader is given their French name: « clarté »,
« réfutation constructive ». The report's verdict sentence reached the reader
with the identifier interpolated (R1111a: « refutation_constructive »,
« redondance_faible »; R1110b: « clarte »).

The identifiers are NOT renamed: ``VERTUES``, the quality plugin and every
reader keyed by them keep the ids. An id missing here falls through as itself.

The table sits in a module of its own because two readers need it and the
report's own module (``act3_conclusion_plugin``) costs twelve seconds to
import: the « Spectacular » tab (#4347) reads a table of nine names, not the
whole report.
"""

from __future__ import annotations

from typing import Dict

VIRTUE_DISPLAY_FR: Dict[str, str] = {
    "clarte": "clarté",
    "pertinence": "pertinence",
    "presence_sources": "présence de sources",
    "refutation_constructive": "réfutation constructive",
    "structure_logique": "structure logique",
    "analogie_pertinente": "analogie pertinente",
    "fiabilite_sources": "fiabilité des sources",
    "exhaustivite": "exhaustivité",
    "redondance_faible": "faible redondance",
}
