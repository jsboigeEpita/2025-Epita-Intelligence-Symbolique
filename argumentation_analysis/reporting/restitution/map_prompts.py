"""French prompts used by the measured document-map reading.

The reader is an injected callable, so this route has no inherent model-context
limit. Its explicit resource policy refuses documents above 50,000 Unicode
code points, the maximum offered by the sibling agent API (not a measured model
limit). The complete prompt is separately capped at 60,000 code points: this
leaves room for the fixed instructions and the reader-produced thesis. Neither
cap is a token-count guarantee; providers may impose stricter context limits.
"""

MAX_DOCUMENT_CHARS = 50_000
MAX_PROMPT_CHARS = 60_000


def require_document_size(document: str) -> None:
    if len(document) > MAX_DOCUMENT_CHARS:
        raise ValueError(
            f"document exceeds map reader limit of {MAX_DOCUMENT_CHARS} characters"
        )


def require_prompt_size(prompt: str) -> None:
    if len(prompt) > MAX_PROMPT_CHARS:
        raise ValueError(
            f"prompt exceeds map reader limit of {MAX_PROMPT_CHARS} characters"
        )


DOCUMENT_PROMPT = (
    "<document>\n{doc}\n</document>\n\n"
    "Tu viens de lire ce document en entier. Dresse sa carte argumentative, mouvement par mouvement, dans l'ordre du texte, pour un lecteur qui n'est pas spécialiste.\n\n"
    "Un mouvement est un passage continu où le texte fait une chose : raconter, poser une thèse, donner une raison, concéder, répondre à un adversaire, accuser, exhorter. "
    "Couvre le document du premier mot au dernier, sans rien sauter : la fin du texte compte autant que le début. Selon la longueur, entre 5 et 30 mouvements.\n\n"
    "Pour chaque mouvement :\n"
    '- "debut" : les 8 à 15 premiers mots du passage, recopiés EXACTEMENT du document, dans sa langue ;\n'
    '- "citation" : la phrase qui porte le passage, recopiée EXACTEMENT du document ;\n'
    '- "fait" : ce que le texte fait ici, en une phrase, en français ;\n'
    '- "these" : ce que le passage veut faire admettre, en français ; null si le passage ne fait que raconter ;\n'
    "- \"raisons\" : les raisons que le texte donne lui-même, en français (liste, vide s'il n'en donne pas) ;\n"
    "- \"non_dit\" : ce qu'il faut admettre sans que le texte le dise pour que le passage porte, en une phrase ; null s'il n'y en a pas ;\n"
    '- "role" : "these_centrale", "pilier", "recit", "concession", "reponse_adversaire", "accusation", "exhortation" ou "autre" ;\n'
    "- \"sert\" : le numéro du mouvement que celui-ci aide à établir (les mouvements sont numérotés à partir de 1) ; null s'il n'en sert aucun ;\n"
    '- "repond_a" : si le passage répond à une objection ou à une position adverse, la dire en une phrase ; sinon null.\n\n'
    "Puis, pour le document entier :\n"
    '- "these_d_ensemble" : ce que le document veut faire admettre ou faire faire, en deux phrases au plus ;\n'
    '- "ouverture" : comment il s\'ouvre, en une phrase ; "cloture" : comment il se termine, en une phrase.\n\n'
    "Ne juge pas le texte et ne nomme aucun sophisme : dis ce qu'il fait.\n"
    "Réponds par un seul objet JSON, sans rien autour : "
    '{{"mouvements": [{{"debut": "...", "citation": "...", "fait": "...", "these": "...", "raisons": ["..."], "non_dit": "...", "role": "...", "sert": 1, "repond_a": null}}], '
    '"these_d_ensemble": "...", "ouverture": "...", "cloture": "..."}}'
)

WINDOW_PROMPT = (
    "<extrait>\n{win}\n</extrait>\n\n"
    "Cet extrait est un passage continu d'un document plus long. Ce que le document entier veut faire admettre ou faire faire : {these}\n\n"
    "Dresse la carte argumentative de cet extrait seulement, mouvement par mouvement, dans l'ordre du texte, pour un lecteur qui n'est pas spécialiste.\n\n"
    "Un mouvement est un passage continu où le texte fait une chose : raconter, poser une thèse, donner une raison, concéder, répondre à un adversaire, accuser, exhorter. "
    "Couvre l'extrait du premier mot au dernier, sans rien sauter. Entre {lo} et {hi} mouvements.\n\n"
    "Pour chaque mouvement :\n"
    '- "debut" : les 8 à 15 premiers mots du passage, recopiés EXACTEMENT de l\'extrait, dans sa langue ;\n'
    '- "citation" : la phrase qui porte le passage, recopiée EXACTEMENT de l\'extrait ;\n'
    '- "fait" : ce que le texte fait ici, en une phrase, en français ;\n'
    '- "these" : ce que le passage veut faire admettre, en français ; null si le passage ne fait que raconter ;\n'
    "- \"raisons\" : les raisons que le texte donne lui-même, en français (liste, vide s'il n'en donne pas) ;\n"
    "- \"non_dit\" : ce qu'il faut admettre sans que le texte le dise pour que le passage porte, en une phrase ; null s'il n'y en a pas ;\n"
    '- "role" : "these_centrale", "pilier", "recit", "concession", "reponse_adversaire", "accusation", "exhortation" ou "autre" ;\n'
    "- \"sert\" : le numéro du mouvement DE CET EXTRAIT que celui-ci aide à établir (numérotés à partir de 1) ; null s'il n'en sert aucun dans l'extrait ;\n"
    '- "repond_a" : si le passage répond à une objection ou à une position adverse, la dire en une phrase ; sinon null.\n\n'
    "Ne juge pas le texte et ne nomme aucun sophisme : dis ce qu'il fait.\n"
    "Réponds par un seul objet JSON, sans rien autour : "
    '{{"mouvements": [{{"debut": "...", "citation": "...", "fait": "...", "these": "...", "raisons": ["..."], "non_dit": "...", "role": "...", "sert": 1, "repond_a": null}}]}}'
)
