"""Synthetic controls for the act-writer refusal marker (#4036)."""

from argumentation_analysis.reporting.restitution.act_refusal import is_act_refusal


def test_explicit_writer_refusal_is_detected():
    assert is_act_refusal(
        "Je ne peux pas produire ce récit. Quel format préférez-vous ?"
    )
    assert is_act_refusal("Je ne peux pas rédiger ce rapport sous cette forme.")


def test_questions_and_reservations_alone_are_not_refusals():
    assert not is_act_refusal(
        "Cette lecture provisoire reste à vérifier. Que conclure ?"
    )
    assert not is_act_refusal(
        "Le personnage répond : je ne peux pas accepter cette idée."
    )
    assert not is_act_refusal("Le rapport ne peut pas fournir une preuve définitive.")
