"""Shared wording for the quality ranking's measured base."""

import re

PASSAGE_BASE_LABEL = "passages évalués"
LEGACY_BASE_LABEL = "unités évaluées"
BASE_EXAMPLE = f"N {PASSAGE_BASE_LABEL} sur M"
_LABEL_PATTERN = "|".join(
    r"\s+".join(map(re.escape, label.split()))
    for label in (PASSAGE_BASE_LABEL, LEGACY_BASE_LABEL)
)
BASE_PATTERN = re.compile(rf"\d+\s+(?:{_LABEL_PATTERN})\s+sur\s+\d+", re.IGNORECASE)
