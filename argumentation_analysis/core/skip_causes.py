"""#4419/#4420 — les causes qu'un appelable peut déclarer quand il n'a rien fait.

Un appelable qui n'a pas fait son travail le dit dans sa propre sortie :
``{"status": "skipped: <cause>", "reason": "<phrase du fournisseur>"}``. Ce
qui suit ``skipped:`` est un CODE de la liste fermée ci-dessous ; ``reason``
est le message du fournisseur, qui peut porter une adresse, une clé ou une
empreinte.

Le code est la seule part que l'exécuteur, le record et les lecteurs
conservent. Une liste de motifs interdits manque toujours un cas — une adresse
inconnue passe, une clé mal nommée passe ; une liste de codes autorisés ne
peut pas en manquer un. Un code hors liste devient ``not_declared`` : le
lecteur est dit « la phase n'a pas été exécutée », jamais reçu un texte libre.

Les phrases sont en français : le rapport l'est, le message du fournisseur ne
l'est pas.
"""

from __future__ import annotations

from typing import Any, Dict, Optional

#: La cause déclarée quand l'appelable n'en donne pas, ou en donne une qui
#: n'est pas dans la liste ci-dessous.
SKIP_CAUSE_UNDECLARED = "not_declared"

#: Une phrase française par cause. Les codes sont ceux qu'un appelable
#: déclare aujourd'hui dans le ``status`` de sa phase après ``skipped:`` :
#: la lentille sémantique (cinq), le débat sans argument (un), le modèle
#: local (deux), le contrôle croisé ASP (deux). Le lecteur de corpus nomme
#: ses absences dans ``corpus_status``, à part : il n'entre pas ici.
SKIP_CAUSE_SENTENCES: Dict[str, str] = {
    "no_embedding_route": ("aucune route d'embedding n'est configurée sur ce serveur"),
    "no_reading_query": "la lecture n'a fourni aucune thèse à chercher",
    "no_document_text": ("le texte analysé est absent ou trop court pour être découpé"),
    "embedding_failed": "le service d'embedding a refusé ou échoué",
    "no_chunk_span": "aucun passage du texte n'a pu être repéré",
    "no_arguments_upstream": ("l'extraction n'a trouvé aucun argument dans le texte"),
    "not_configured": "aucun modèle local n'est configuré sur ce serveur",
    "endpoint_unavailable": "le modèle local est injoignable",
    "no_argumentation_framework": "la phase amont n'a écrit aucun argument à trancher",
    "no_tweety_stable_extensions": "aucune extension stable n'a été calculée à comparer",
}

#: La phrase dite quand rien n'est connu de la cause.
SKIP_CAUSE_UNKNOWN_SENTENCE = "la phase n'a pas été exécutée et n'a pas dit pourquoi"


def declared_skip_cause(status: Any) -> Optional[str]:
    """La cause qu'un statut déclaré porte, ou ``None`` s'il n'en porte pas.

    ``"skipped: no_embedding_route"`` → ``"no_embedding_route"`` ;
    ``"skipped"`` → ``"not_declared"`` ; ``"ran"`` → ``None``.

    ``reason`` n'est jamais lu ici : c'est le texte du fournisseur, et il
    peut porter une adresse ou une clé.
    """
    if not isinstance(status, str):
        return None
    head, _, code = status.strip().partition(":")
    if head.strip().lower() != "skipped":
        return None
    code = code.strip().lower()
    if code in SKIP_CAUSE_SENTENCES:
        return code
    return SKIP_CAUSE_UNDECLARED


def skip_cause_sentence(cause: Any) -> str:
    """La phrase française d'une cause, pour un rapport en français."""
    if isinstance(cause, str):
        code = cause.strip().lower()
        sentence = SKIP_CAUSE_SENTENCES.get(code)
        if sentence:
            return sentence
    return SKIP_CAUSE_UNKNOWN_SENTENCE
