"""Single source of the zero-shot analyst prompts (#2841 retouche, #4026).

Moved verbatim from ``scripts/run_capstone_c1.py`` so importers do not
inherit that script's import-time side effects (``sys.path`` insertion,
``os.chdir`` to the repo root, ``load_dotenv``). The capstone script and
the corpus-campaign arm producer both import the prompt from here — a
copy would drift.

Three prompts, each with the same single ``{text}`` slot and
selected by name:

- ``generic`` — the #2841 prompt, byte-identical to what every arm ran
  under before #4026: a classical analysis (per argument, then a global
  evaluation);
- ``briefed`` — the brief of the deliverable the panel judges on the
  pipeline side (``docs/guides/RESTITUTION_REPORT.md`` §2, under the Cap):
  framing, the per-move narrative with quotes, the actionable conclusion,
  the same map for every side.

This module is also where the comparator rule lives, once: a reading is
compared with a reading judged against the SAME prompt, ``unstamped`` and
``generic`` being one comparator. The arm stamps each answer, the judge
records the stamp, and the instruments that compare two readings refuse a
pair that spans two prompts.
"""

ZEROSHOT_PROMPT = """Tu es un analyste rhétorique expert. Analyse le texte suivant de manière exhaustive.

Pour chaque argument identifié, fournis :
1. La thèse de l'argument
2. Les prémisses explicites et implicites
3. Le type de raisonnement (déductif, inductif, analogique, causal, etc.)
4. Tout sophisme ou erreur de raisonnement détecté (avec la famille : appel à l'autorité, homme de paille, faux dilemme, pente glissante, etc.)
5. La force persuasive de l'argument (1-10)

Ensuite, fournis une évaluation globale :
6. La structure argumentative du texte (nombre et types d'arguments)
7. Les stratégies rhétoriques employées
8. Les points forts et les faiblesses de l'argumentation
9. Une conclusion sur la qualité globale de l'argumentation

Texte :
---
{text}
---"""

# ---------------------------------------------------------------------------
# #4026 — the briefed prompt, the names, and the comparator rule
# ---------------------------------------------------------------------------

#: The brief of the deliverable the three acts produce (RESTITUTION_REPORT.md
#: §2, under the Cap: the same map for every side, never a partisan verdict).
#: It names no formal instrument (the arm has none) and none of the pipeline's
#: internal vocabulary; it has the generic prompt's single ``{text}`` slot.
ZEROSHOT_PROMPT_BRIEFED = """Tu es un analyste rhétorique expert. Tu écris pour un lecteur non spécialiste qui veut comprendre ce débat sans prendre parti : la même carte pour chaque camp, jamais un verdict partisan.

Rédige un rapport en trois actes sur le texte ci-dessous.

Acte I — Mise en situation. Le genre du discours ; les enjeux (pour qui, quelle asymétrie) ; les parties en présence et la position de chacune, telle que le texte la donne ; les sophismes qu'un auditeur averti peut attendre de ce genre de discours, avant de les chercher dans le texte.

Acte II — Le récit, mouvement par mouvement. Suis l'argumentation dans l'ordre où elle avance. Pour chaque mouvement : l'argument, ce qui le rend solide, ses dérapages (le sophisme, sa famille, et pourquoi c'en est un), chaque fois avec une citation exacte du texte.

Acte III — La conclusion actionnable. Une synthèse honnête, qui ne dit pas plus que ce que le texte établit ; les forces et les faiblesses du discours ; comment le contrer (les contre-arguments, les points faibles à viser) ; à quoi s'attendre ensuite de la part de chaque partie.

Applique le même traitement à chaque partie. Cite le texte mot pour mot. Quand une affirmation ne peut pas être vérifiée à partir du texte, dis-le.

Texte :
---
{text}
---"""

#: The well-posed witness measured in #4203, kept exactly as supplied.
ZEROSHOT_PROMPT_MAPPED = """Tu es un analyste rhétorique expert. Tu écris pour un lecteur non spécialiste, qui n'a pas lu le texte et qui veut comprendre ce débat sans prendre parti : la même carte pour chaque camp, jamais un verdict partisan.

Rédige un rapport en deux parties sur le texte ci-dessous.

Première partie — La carte de l'argumentation. Dis d'abord ce que le texte entier veut faire admettre ou faire faire. Puis suis le texte dans l'ordre, mouvement par mouvement, du premier mot au dernier, sans rien sauter : la fin compte autant que le début. Un mouvement est un passage continu où le texte fait une chose : raconter, poser une thèse, donner une raison, concéder, répondre à un adversaire, accuser, exhorter. Selon la longueur, entre 5 et 30 mouvements. Pour chaque mouvement :
- la phrase qui le porte, citée mot pour mot ;
- ce que le texte fait ici, et ce qu'il veut faire admettre ;
- les raisons que le texte donne lui-même ;
- ce qu'il faut admettre sans que le texte le dise, s'il y a lieu ;
- l'objection ou la position adverse à laquelle il répond, s'il y en a une ;
- le sophisme, s'il y en a un : la citation, sa famille, et pourquoi c'en est un ;
- l'objection la plus forte qu'on puisse lui faire.

Deuxième partie — La conclusion. Une synthèse honnête, qui ne dit pas plus que ce que le texte établit ; les forces et les faiblesses du discours ; comment y répondre ; à quoi s'attendre ensuite de la part de chaque partie.

Applique le même traitement à chaque partie. Quand une affirmation ne peut pas être vérifiée à partir du texte, dis-le.

Texte :
---
{text}
---"""

#: The prompt names the arm's ``--prompt`` accepts. ``generic`` remains the
#: default and the only prompt that existed before #4026.
GENERIC_PROMPT_NAME = "generic"
BRIEFED_PROMPT_NAME = "briefed"
MAPPED_PROMPT_NAME = "mapped"
DEFAULT_PROMPT_NAME = GENERIC_PROMPT_NAME

ZEROSHOT_PROMPTS = {
    GENERIC_PROMPT_NAME: ZEROSHOT_PROMPT,
    BRIEFED_PROMPT_NAME: ZEROSHOT_PROMPT_BRIEFED,
    MAPPED_PROMPT_NAME: ZEROSHOT_PROMPT_MAPPED,
}

#: What a reader records for a zero-shot answer produced before the stamp
#: existed: the file carries no ``prompt_name``, and the reader says what it
#: measured — an absence. It is never rewritten as ``generic`` here; the
#: EQUIVALENCE is stated once, below, where two readings are compared.
UNSTAMPED_PROMPT = "unstamped"


def same_comparator(name_a: str, name_b: str) -> bool:
    """True when two readings were judged against the same zero-shot prompt.

    ``unstamped`` and ``generic`` are ONE comparator (#4026): the only prompt
    that existed before the stamp did was the generic one, so a reading judged
    against answers that carry no stamp was judged against ``generic``. The
    record keeps ``unstamped`` because that is what was read; the comparison
    is where the two names meet. Every other pair of names is two
    comparators, and a margin measured against one says nothing about the
    other.
    """
    if name_a == name_b:
        return True
    generic_alike = {GENERIC_PROMPT_NAME, UNSTAMPED_PROMPT}
    return name_a in generic_alike and name_b in generic_alike


def refuse_comparator_mix(
    name_a: str, name_b: str, *, side_a: str, side_b: str
) -> None:
    """Refuse a reading that spans two zero-shot prompts (#4026).

    The ONE check every instrument that compares two readings calls —
    ``condition2`` on a pair of cycles, ``run_cycle --compare-with-tag``
    before it spends, ``judge_panel`` on a directory or a consensus — so
    the rule cannot be answered two ways. ``side_a``/``side_b`` name what is
    compared (a tag, a cycle, a family) for the message.
    """
    if same_comparator(name_a, name_b):
        return
    raise SystemExit(
        f"{side_a} was judged against the zero-shot prompt `{name_a}` and "
        f"{side_b} against `{name_b}`: a verdict reads ONE comparator, and "
        "the margin that holds against one brief is not the margin against "
        "another (#4026). `unstamped` and `generic` are one comparator — the "
        "only prompt before the stamp existed was the generic one. Judge "
        "both sides against the same zero-shot answers, or open a new "
        "series for the new comparator (condition2 --new-series; "
        "run_cycle without --compare-with-tag)."
    )
