"""Undo the deliberate wording changes of the act prompts, one entry per issue.

Several tests compare a prompt with a digest measured before their feature existed.
A later change of wording breaks that digest although the feature is still
inert. Each such change is declared here once: ``now`` is the text the act
builds today, ``former`` the text it replaced. ``restore_former_wording`` puts
the former text back and fails when a declared passage is missing, so an entry
cannot outlive the wording it describes.

Newest change first: an entry is undone on the text that existed when it landed.
For historical Act I vote fingerprints, select the explicit ``off`` arm before
building the prompt: moving a variable-sized record cannot be undone as wording.
"""

from __future__ import annotations

from typing import List, NamedTuple, Tuple

from argumentation_analysis.reporting.restitution.reading_record import (
    READING_BASIS_RULE,
)


class Reworded(NamedTuple):
    issue: str
    acts: Tuple[str, ...]
    now: str
    former: str
    #: how many times the passage is in the prompt of the test state.
    count: int = 1


_BOTH = ("act2", "act3")
_ALL = ("act1", "act2", "act3")

#: #4127: the prompts say « cette analyse » where they said « ce run ».
_WITHOUT_RUN_4127: List[Reworded] = [
    Reworded("#4127", acts, now, former, count)
    for acts, now, former, count in (
        (
            ("act2",),
            "indisponible dans cette analyse).",
            "indisponible sur ce run).",
            2,
        ),
        (
            ("act2",),
            "INDISPONIBLE dans cette analyse :",
            "INDISPONIBLE sur ce run :",
            1,
        ),
        (
            _BOTH,
            "LIGNES LECTURES DE L'ANALYSE ci-dessus",
            "LIGNES LECTURES DU RUN ci-dessus",
            1,
        ),
        (
            _BOTH,
            "La ligne BASE DE L'ANALYSE dit sur\n  quoi repose le reste de l'analyse (",
            "La ligne BASE DU RUN dit sur\n  quoi repose le reste du run (",
            1,
        ),
        (
            ("act3",),
            "pas concluable dans cette analyse »)",
            "pas concluable sur ce run »)",
            1,
        ),
        (
            ("act3",),
            "pas documentés par cette analyse ;",
            "pas documentés par ce run ;",
            1,
        ),
        (
            ("act3",),
            "tache aveugle nommée dans cette analyse",
            "tache aveugle nommée sur ce run",
            2,
        ),
        (
            ("act3",),
            "aucun résultat de cette analyse n'établit",
            "aucun résultat de ce run n'établit",
            1,
        ),
        (("act3",), "aucun axe de cette analyse ne", "aucun axe de ce run ne", 1),
    )
]

#: #4207: the rule on the cause of a refuted theory left both prompts with the
#: record it bound (a contradictory translation reaches no act any more).
_CAUSE_RULE_4207 = (
    "- Quand une théorie du premier ordre est inconsistante, ou que "
    "l'encodage propositionnel est insatisfiable, DIS LA CAUSE que le "
    "constat porte (elle est écrite dans CE QUE LES CADRES STRUCTURÉS "
    "ÉTABLISSENT : « contradiction entre voix », « auto-contradiction "
    "de … », « contradiction entre unités sources », « cause non "
    "établie ») ; n'attribue jamais cette inconsistance au raisonnement "
    "d'un locuteur en particulier, et jamais à la portée des "
    "quantificateurs quand la cause porte une paire de littéraux ground."
)

REWORDED: List[Reworded] = [
    # #4322: the labels tell the writer how to say a thing; none names one of
    # our controls any more, since the reports repeated them to the reader.
    Reworded(
        "#4322",
        ("act2",),
        "provisoires, écris chaque objection comme une objection et nomme",
        "provisoires, attribue les objections non vérifiées et nomme",
    ),
    Reworded(
        "#4322",
        ("act3",),
        "provisoires, écris chaque objection comme une objection et nomme",
        "provisoires, attribue les objections non vérifiées et nomme",
    ),
    Reworded(
        "#4322",
        ("act2",),
        "« [objection — à discuter, pas un fait établi] » : rien de ce qu'elle "
        "avance n'est un fait. Écris-la en objection (« on peut objecter "
        "que… », « une objection demande si… »), jamais en constat. Le lecteur "
        "sait déjà d'où viennent les objections : ne le redis pas.\n",
        "« [objection d'un générateur — non vérifiée, non sourcée] » : c'est une "
        "objection produite par un générateur, que rien n'a vérifiée. Rien de "
        "ce qu'elle avance n'est un fait du rapport : écris « un "
        "contre-argument objecte que… », jamais la thèse reprise comme un "
        "constat. Tu ne peux pas la vérifier — tu ne la signes donc pas.\n",
    ),
    Reworded(
        "#4322",
        _BOTH,
        "  un nom sans autre mention → nomme-le, sans dire d'où vient ce nom ;\n",
        "  « métadonnée enregistrée » → nomme-le comme un fait enregistré ;\n",
    ),
    Reworded(
        "#4322",
        ("act3",),
        "les blocs de données ci-dessus),\n",
        "les blocs de données ci-dessus, chacun avec sa provenance étiquetée),\n",
    ),
    Reworded(
        "#4322",
        ("act3",),
        "DONNÉES — chaque bloc dit d'où il vient, pour que tu saches comment "
        "l'écrire (ne citer que ces données ; « métadonnée enregistrée » = un "
        "fait, dit sans réserve ; « inférée du texte » = ce que le texte laisse "
        "lire). Ces étiquettes sont pour toi, le lecteur ne les reçoit pas :",
        "DONNÉES DU STATE — provenance étiquetée bloc à bloc (ne citer que ces "
        "données ; « métadonnée enregistrée » = lue à la source du corpus ; "
        "« inférée du texte » = lecture de modèle, jamais une donnée vérifiée) :",
    ),
    Reworded(
        "#4322",
        ("act3",),
        "— connu par ailleurs, pas lu dans le texte]",
        "— lecture des personas, connaissance du modèle]",
    ),
    Reworded(
        "#4322",
        ("act3",),
        " ci-dessus (une valeur INFÉRÉE du\n"
        "  texte s'écrit comme ce que le texte laisse lire : « le texte se\n"
        "  présente comme … ») — et en citant",
        " ci-dessus — chacun avec sa\n"
        "  provenance étiquetée : une valeur INFÉRÉE du texte se dit comme\n"
        "  telle, jamais comme vérifiée — et en citant",
    ),
    Reworded(
        "#4322",
        ("act3",),
        "marquée « à discuter »)",
        "marquée « jamais vérifiée »)",
    ),
    Reworded(
        "#4322",
        ("act3",),
        "ce bloc est connu par ailleurs, ce\n"
        "  n'est jamais un contenu du texte. Si tu t'en sers, écris-le « on peut\n"
        "  aussi se demander… » ou « on sait par ailleurs que… », sans citer le\n"
        "  texte à l'appui. Une ligne",
        "ce bloc est la lecture des personas\n"
        "  (l'historien, le stratège), étiquetée CONNAISSANCE DU MODÈLE — un\n"
        "  angle de vue que le modèle apporte, jamais un contenu du texte.\n"
        "  Présente-le comme tel si tu t'en sers (« ce que l'analyse éclaire\n"
        "  par contraste »), sans citer le texte à l'appui et sans le\n"
        "  présenter comme une extraction. Une ligne",
    ),
    # #4322: no heading, no example and no order of judgement names a vote the
    # writer does not receive. The states of these digests carry no decision
    # and no debate, so the whole section leaves with its heading.
    Reworded(
        "#4322",
        ("act2",),
        "RÔLES DES RÉSULTATS DE SPÉCIALISTES (",
        "DÉLIBÉRATION COLLECTIVE (governance + débat, à tisser dans le récit — "
        "le verdict de gouvernance ou un échange de débat peut appuyer un "
        "battement, jamais une sous-section isolée) :\n"
        "  (aucune délibération governance/débat non-triviale dans le state — "
        "ne la fabrique pas, note l'absence honnêtement si tu l'évoques)\n\n"
        "RÔLES DES RÉSULTATS DE SPÉCIALISTES (",
    ),
    Reworded(
        "#4322",
        ("act2",),
        "(« l'objection opposée à ce passage »). ",
        "(« l'argument arrivé en tête », « la méthode de vote employée »). ",
    ),
    Reworded(
        "#4322",
        ("act3",),
        "[CE QUE LES CADRES STRUCTURÉS ÉTABLISSENT]\n",
        "[DÉLIBÉRATION COLLECTIVE — governance + débat]\n"
        "  (aucune délibération governance/débat non-triviale — "
        "ne la fabrique pas)\n\n"
        "[CE QUE LES CADRES STRUCTURÉS ÉTABLISSENT]\n",
    ),
    Reworded(
        "#4322",
        ("act3",),
        "par leur RÔLE en français courant. L'opacité",
        "par leur RÔLE en français courant (« l'argument\n"
        "  arrivé en tête », « la méthode de vote employée »). L'opacité",
    ),
    Reworded(
        "#4322",
        ("act3",),
        "  sémantique : présente-les",
        "  sémantique ou de méthode de vote : présente-les",
    ),
    Reworded(
        "#4309",
        ("act1",),
        "  ne l'invente JAMAIS.",
        "  ne l'invente JAMAIS.\n"
        "- Le spectre est soit dérivé du genre, soit général — la note ci-dessous\n"
        "  dit pourquoi. Ne prétends pas une dérivation que tu n'as pas.",
    ),
    Reworded(
        "#4309",
        ("act2",),
        "  Pour Dung : si tu cites la volumétrie du graphe, reprends le pont ",
        "  Pour Dung : le graphe est BÂTI à partir des arguments retenus "
        "pour le graphe (pas un oracle externe) — cadre-le comme une "
        "réorganisation du matériau extrait, pas comme une vérification "
        "indépendante. Si tu cites la volumétrie du graphe, reprends le pont ",
    ),
    Reworded(
        "#4322",
        ("act3",),
        "  l'accompagnement. Un label hors\n",
        "  l'accompagnement. Un item [preference] est la préférence de la\n"
        "  délibération collective — le coup que son vote a placé en tête :\n"
        "  rends-le comme tel (un choix de la délibération, jamais une force\n"
        "  établie par un solveur) et jamais au-dessus d'un P1. Un label hors\n",
    ),
    # #4309: restore the former missing-axis instruction for older digests.
    Reworded(
        "#4309",
        ("act3",),
        "- Les axes manquants de la liste ne sont pas comptés parmi les axes\n"
        "  non triviaux de cette bande.\n",
        "- Si un axe est manquant (liste fournie), DIS-LE explicitement (« l'axe\n"
        "  qualité n'est pas concluable dans cette analyse »), ne le simule JAMAIS.\n",
    ),
    # #4322: no check of our own page is handed to a writer any more, so the
    # line that says there is no convergence stops naming one.
    Reworded(
        "#4322",
        _BOTH,
        "aucune convergence inter-axes ne se dégage",
        "aucune convergence inter-axes ni gate de synthèse ne se dégage",
    ),
    # #3556: the two shared records no longer name the stage that read them.
    Reworded(
        "#3556",
        _ALL,
        "ni inféré du texte)",
        "ni inféré du texte par l'extracteur d'enjeux)",
    ),
    Reworded(
        "#3556",
        _ALL,
        "ni inférée du texte)",
        "ni inférée du texte par l'extracteur d'enjeux)",
    ),
    # #3556: nor does the heading of the stakes, which only Act I carries.
    Reworded(
        "#3556",
        ("act1",),
        "[LES ENJEUX — inférés du texte (jamais « vérifiés »)",
        "[LES ENJEUX — inférés du texte par l'extracteur (jamais « vérifiés »)",
    ),
    # #4252: these historical witnesses have no announced points. Restore
    # their former empty block and instruction before comparing their digests.
    Reworded(
        "#4252",
        ("act3",),
        "[CE QUE LA THÈSE LAISSE DE CÔTÉ",
        "[POINTS À TRANCHER — ceux que la mise en situation a annoncés]\n"
        "  (la mise en situation n'a annoncé aucun point à trancher — "
        "n'en fabrique pas un rétroactif)\n\n"
        "[CE QUE LA THÈSE LAISSE DE CÔTÉ",
    ),
    Reworded(
        "#4252",
        ("act3",),
        "  qui reste ouvert. Si le document ne donne aucune des réponses\n"
        "  proposées par la question, dis-le sans en choisir une. Une conclusion\n"
        "  qui ne répond pas à la question posée en Acte I manque son objet.\n"
        "  Si le bloc dit qu'aucune question n'a été posée, n'en formule pas\n"
        "  une rétroactive.\n",
        "  qui reste ouvert. Une conclusion qui ne répond pas à la question\n"
        "  posée en Acte I manque son objet. Si le bloc dit qu'aucune question\n"
        "  n'a été posée, n'en formule pas une rétroactive.\n"
        "- POINTS À TRANCHER : le bloc POINTS À TRANCHER liste les points que\n"
        "  la mise en situation a annoncés. Chacun est CLOS, nommément : soit\n"
        "  tu dis ce que l'analyse établit sur lui (son verdict, appuyé sur la\n"
        "  hiérarchie du verdict), soit tu dis franchement qu'il n'a pas été\n"
        "  atteint — et alors tu ne laisses pas croire qu'il l'a été. Un point\n"
        "  annoncé puis passé sous silence est le défaut que ce bloc répare.\n"
        "  Si le bloc dit qu'aucun point n'a été annoncé, n'en invente aucun.\n",
    ),
    Reworded(
        "#4207",
        ("act2",),
        "- Un procédé relevé n'est pas un défaut par nature.",
        _CAUSE_RULE_4207 + "\n- Un procédé relevé n'est pas un défaut par nature.",
    ),
    Reworded(
        "#4207",
        ("act3",),
        "- « Le cadre d'argumentation isole cette revendication comme rejetée »\n"
        "  reste disponible — toujours au service du jugement du lecteur, jamais\n"
        "  en sous-section isolée.\n",
        _CAUSE_RULE_4207 + " « le cadre\n"
        "  d'argumentation isole cette revendication comme rejetée » reste\n"
        "  disponible — toujours au service du jugement du lecteur, jamais en\n"
        "  sous-section isolée.\n",
    ),
    # #3560: the writer is no longer asked for the movements' count — the
    # pipeline counts them.
    Reworded(
        "#3560",
        ("act2",),
        "nommé dans la clôture du récit. Les constats que la clôture ne reprend "
        "pas se comptent à la fin, sous la forme exacte « N constats de "
        "couverture non repris sur M ».\n",
        "nommé dans la clôture du récit. Ce que tu ne traites pas se compte à "
        "la fin, sous la forme exacte « N mouvements non traités sur M » — et, "
        "pour les constats que la clôture ne reprend pas, « N constats de "
        "couverture non repris sur M ». Un absent sans son compte est une "
        "perte silencieuse, jamais un choix mesuré.\n",
    ),
    *_WITHOUT_RUN_4127,
    # #4125: the prompts no longer say what a formal result is FOR, nor offer a
    # sentence saying that consistency confirms the reasoning.
    Reworded(
        "#4125",
        _BOTH,
        "- Un résultat formel ne fait jamais une sous-section isolée.",
        "- Le verdict formel appuie un battement narratif ; ce n'est jamais une\n"
        "  sous-section isolée.",
    ),
    Reworded(
        "#4125",
        ("act3",),
        "   prudence, ce qui est solide, et pourquoi.\n",
        "   prudence, ce qui est solide, et pourquoi. La machinerie formelle\n"
        "   (solveur, cadre de Dung) est un APPUI lisible, jamais un titre.\n",
    ),
    Reworded(
        "#4125",
        ("act3",),
        "- Si aucun point faible n'est localisé, titre sur les vertus mesurées.\n"
        "  Ne fabrique pas de sophisme pour remplir un bloc.",
        "- Si aucun point faible n'est localisé (texte vertueux), titre sur les\n"
        "  forces — la robustesse formelle, la tenue des schemes. Ne fabrique pas\n"
        "  de sophisme pour remplir un bloc.",
    ),
    Reworded(
        "#4125",
        ("act3",),
        "- Quand une théorie du premier ordre",
        "- Le verdict formel (Tweety/Dung) est un APPUI, jamais un titre. "
        "Quand une théorie du premier ordre",
    ),
    Reworded(
        "#4125",
        ("act3",),
        " « le cadre\n"
        "  d'argumentation isole cette revendication comme rejetée » reste\n"
        "  disponible — toujours",
        " « l'analyse formelle confirme la cohérence de ce\n"
        "  raisonnement » (théorie consistante — un résultat aussi) et « le cadre\n"
        "  d'argumentation isole cette revendication comme rejetée » restent\n"
        "  disponibles — toujours",
    ),
    # #4115: the passage the pipeline adds after the prose has a new name, and
    # the rule says what it now holds.
    Reworded(
        "#4115",
        _BOTH,
        "\n".join(READING_BASIS_RULE.splitlines()[-5:]),
        "  caractères ou d'unités ne sort de toi. Le passage « Bornes de lecture\n"
        "  du run », ajouté après ton texte, porte les lignes de l'enregistrement\n"
        "  telles quelles — chaque borne sous l'étiquette de son site. Ta prose\n"
        "  peut NOMMER ce que chaque lecture a alimenté ; les nombres viennent du\n"
        "  passage, jamais de toi.",
    ),
]

#: #4125: only in the prompt of a document on which nothing weak was found.
NO_WEAKNESS_4125 = Reworded(
    "#4125",
    ("act3",),
    "  (aucun point faible localisé)",
    "  (aucun point faible localisé — texte vertueux : titre sur la "
    "robustesse formelle et la tenue des schemes)",
)


def restore_4309_wording(prompt: str, act: str) -> str:
    """Restore the changed fragments for historical fingerprint fixtures."""
    fragments = {
        "act1": [
            ("Quatre paragraphes en prose", "Quatre battements en prose"),
            (
                "4 paragraphes thématiques,",
                "4 paragraphes thématiques (un par battement),",
            ),
            ("premier paragraphe (« Le texte »)", "premier battement (« Le texte »)"),
        ],
        "act2": [
            ("sur le paragraphe qui mobilise", "sur le battement qui mobilise"),
            ("dans le paragraphe du mouvement", "dans le battement du mouvement"),
            ("UN SEUL paragraphe de clôture", "UN SEUL battement de clôture"),
            ("PREUVE d'un paragraphe", "PREUVE d'un battement"),
            ("appuie le paragraphe. Le MOT", "appuie le battement. Le MOT"),
            ("appuyer un paragraphe, jamais", "appuyer un battement, jamais"),
            ("CONFIANCE d'un paragraphe", "CONFIANCE d'un battement"),
            ("tisse :", "tisse en UN battement :"),
            ("a droit à un paragraphe", "a droit à un battement"),
        ],
        "act3": [
            (
                "remplir un paragraphe (anti-pendule",
                "remplir un battement (anti-pendule",
            ),
            (
                "Si un paragraphe\nmanque de matière",
                "Si un battement\nmanque de matière",
            ),
            ("sur le paragraphe qui mobilise", "sur le battement qui mobilise"),
            ("sur le paragraphe concerné", "sur le battement concerné"),
            ("deuxième paragraphe", "deuxième battement"),
            ("DEUXIÈME paragraphe", "DEUXIÈME battement"),
            ("troisième paragraphe", "troisième battement"),
            ("Trois paragraphes en prose", "Trois battements en prose"),
            (
                "3 paragraphes thématiques,",
                "3 paragraphes thématiques (un par battement),",
            ),
        ],
    }
    pairs = fragments[act]
    assert any(now in prompt for now, _ in pairs), "#4309: no changed fragment"
    for now, former in pairs:
        prompt = prompt.replace(now, former)
    return prompt


def restore_former_wording(prompt: str, act: str, *extra: Reworded) -> str:
    """The prompt as it read before every declared change of wording."""
    prompt = restore_4309_wording(prompt, act)
    for change in (*extra, *REWORDED):
        if act not in change.acts:
            continue
        found = prompt.count(change.now)
        assert (
            found == change.count
        ), f"{change.issue}: passage found {found} times in {act}"
        prompt = prompt.replace(change.now, change.former)
    return prompt
