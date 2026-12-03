"""
Orchestration Sherlock-Watson-Moriarty Oracle Enhanced
Système d'orchestration multi-agents avec Oracle authentique

DEPRECATION NOTICE (#215):
- RealLLMOrchestrator is deprecated. Use UnifiedPipeline or ConversationOrchestrator instead.
- See docs/architecture/ORCHESTRATION_MODES.md for migration guidance.

The three re-exports below are LAZY (#2855 doctrine: package ``__init__``s stay
light on the import path of their consumers). Importing a submodule for one
lightweight constant — ``from argumentation_analysis.orchestration.fol_cause
import FORMAL_CAUSE_NAMING_RULE`` — used to run this package body, which pulled
``cluedo_extended_orchestrator`` -> ``group_chat`` -> ``core.environment`` and
its import-time ``.env`` auto-load (#2130). That loader prints on stdout when a
checkout has no ``.env``, which is the CI shape: an offline, key-free auditor
was printing an environment warning it has no business triggering (#3640).
"""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING, Any, Dict, Tuple

if TYPE_CHECKING:  # pragma: no cover - names for type checkers only
    from .cluedo_extended_orchestrator import CluedoExtendedOrchestrator
    from .conversation_orchestrator import ConversationOrchestrator
    from .strategies import CyclicSelectionStrategy, OracleTerminationStrategy

# LogiqueComplexeOrchestrator removed (#885) — stub, superseded by FOL/Tweety via Registry
# RealLLMOrchestrator removed (#885) — shim, superseded by UnifiedPipeline

__all__ = [
    "CluedoExtendedOrchestrator",
    "ConversationOrchestrator",
    "CyclicSelectionStrategy",
    "OracleTerminationStrategy",
]

# name -> (submodule, attribute)
_LAZY_EXPORTS: Dict[str, Tuple[str, str]] = {
    "CluedoExtendedOrchestrator": (
        ".cluedo_extended_orchestrator",
        "CluedoExtendedOrchestrator",
    ),
    "ConversationOrchestrator": (
        ".conversation_orchestrator",
        "ConversationOrchestrator",
    ),
    "CyclicSelectionStrategy": (".strategies", "CyclicSelectionStrategy"),
    "OracleTerminationStrategy": (".strategies", "OracleTerminationStrategy"),
}


def __getattr__(name: str) -> Any:
    """Resolve a re-export on first access, then cache it in the module globals."""
    try:
        module_name, attribute = _LAZY_EXPORTS[name]
    except KeyError:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}") from None
    value = getattr(import_module(module_name, __name__), attribute)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
