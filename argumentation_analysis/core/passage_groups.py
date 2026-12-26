"""Group units taking the same recorded words for printed counts only.

The state and graph identifiers remain untouched. As in #4200, a shorter
passage is counted first and a longer passage containing it is not counted
again; fewer than five words and missing passages prove no repetition.
"""

from typing import Iterable, List, Mapping


def passage_groups(
    units: Iterable[str], passages: Mapping[str, str]
) -> List[List[str]]:
    """Partition unit IDs using normalized passages and contiguous inclusion."""

    def words(unit: str) -> str:
        value = passages.get(unit, "")
        return value if len(value.split()) >= 5 else ""

    groups: List[List[str]] = []
    representatives: List[str] = []
    for unit in sorted(set(units), key=lambda u: (len(words(u)), u)):
        own = words(unit)
        match = next(
            (
                i
                for i, other in enumerate(representatives)
                if own and other and (other in own or own in other)
            ),
            None,
        )
        if match is None:
            groups.append([unit])
            representatives.append(own)
        else:
            groups[match].append(unit)
    return groups
