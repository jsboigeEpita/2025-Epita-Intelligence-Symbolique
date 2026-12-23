"""The whole document in front of the model that writes an act (#4114).

The three acts are written from the recorded state. Their prompts never carry
the document, so a record that is wrong about it (how it opens, who speaks,
where) is repeated, and nothing in the prompt lets the writer notice.

``records`` is the control: each act's prompt goes out as it was built.
``document`` puts the whole document first, then one paragraph, then that same
prompt, byte for byte. Retries go through the same call and get the same thing.
"""

from __future__ import annotations

import os
from typing import Any

ACTS_READ_ENV_VAR = "ARGUMENTATION_ACTS_READ"
ACTS_READ_RECORDS = "records"
ACTS_READ_DOCUMENT = "document"
ACTS_READ_VALUES = (ACTS_READ_RECORDS, ACTS_READ_DOCUMENT)

#: What stands between the document and the act's own prompt.
DOCUMENT_RULE = (
    "[LE DOCUMENT CI-DESSUS EST DEVANT TOI, EN ENTIER]\n"
    "Les données qui suivent sont des lectures partielles de ce document, "
    "faites par d'autres. Elles restent la matière de ton texte : ce que les "
    "analyses ont trouvé passe dans ton récit. Mais tout ce que tu écris SUR "
    "le document se vérifie dans le document : comment il s'ouvre et se "
    "ferme, qui parle, à qui, où et quand, de quel genre il est, ce qu'il dit "
    "et ce qu'il ne dit pas. Quand une donnée le contredit, le document "
    "l'emporte : ne reprends pas la donnée. Ce que le document dit n'est pas "
    "un savoir du modèle. Une citation se copie mot pour mot, depuis les "
    "données ou depuis le document."
)


def parse_acts_read_value(raw: str, *, env_var: str = ACTS_READ_ENV_VAR) -> str:
    """The arm a raw value names; empty is the control, unknown raises."""
    value = (raw or "").strip().lower()
    if not value:
        return ACTS_READ_RECORDS
    if value not in ACTS_READ_VALUES:
        raise ValueError(
            f"{env_var}={raw!r}: expected one of {', '.join(ACTS_READ_VALUES)}"
        )
    return value


def acts_read_from_env(env_var: str = ACTS_READ_ENV_VAR) -> str:
    """The arm the environment names, read once at pipeline setup."""
    return parse_acts_read_value(os.environ.get(env_var, ""), env_var=env_var)


def acts_read_state_value(arm: str) -> str:
    """What the state records: empty under the control."""
    return arm if arm == ACTS_READ_DOCUMENT else ""


def with_document(state: Any, prompt: str) -> str:
    """The prompt an act sends: as built, or behind the whole document.

    An armed run whose state holds no document raises: a report written
    without it would be read as the arm's result.
    """
    if getattr(state, "acts_read_armed", "") != ACTS_READ_DOCUMENT:
        return prompt
    document = (getattr(state, "raw_text", "") or "").strip()
    if not document:
        raise ValueError("acts_read=document, and the state holds no document")
    # The prompt is a Semantic Kernel template: ``{{`` opens a block in it.
    document = document.replace("{{", "{ {")
    return (
        "=== DÉBUT DU DOCUMENT ===\n"
        f"{document}\n"
        "=== FIN DU DOCUMENT ===\n\n"
        f"{DOCUMENT_RULE}\n\n"
        f"{prompt}"
    )
