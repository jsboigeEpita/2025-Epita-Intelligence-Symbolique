"""What the writer may assert about a party and about a ranking (#3572, 2e).

## The gap this closes

The restitution writer is given, line by line, the provenance of what it
reads: a player's stance with the citation that anchors it (``basis=text``),
or the label saying no citation ran (``savoir du modèle, sans citation``);
the scores a ranking is computed on. Three measured rows show the writer
filling the gap between a label and a claim:

* the Act I stance gloss, kept twice — c14 doc_B (5 of 6) and c20 doc_C
  (6 of 6, central). The c20 row's words sit in exactly one place of the
  state, the act: the prompt gives a bare ``for`` and an anchored quote,
  and the writer enlarged the label into a thesis about what the document
  says the party wants. The state also carries a free-text ``interests``
  string on all 200 players of c19-c22 — a strategist gloss, not a verified
  field: rendering it would hand the writer a second-hand gloss, so the
  repair is a consigne, not a new block;
* the c12 tie, made by the writer and read from no phase output, while the
  numbers the prompt carries were not equal.

No existing consigne covered either class. ``_FAIL_LOUD_INSTRUCTION`` bars
an invented *metadata*; :data:`speaker_record.SPEAKER_NAMING_RULE` binds
the *speaker* to its recorded line; :data:`reading_record.READING_BASIS_RULE`
binds the *bounds* to their lines. A party's stance and a ranking's
equality had no line binding them to a field.

## The contract

One constant, one home, carried by the three act consignes — the gesture
#3082 and #3237 already made for the speaker rule and the cause rule: a
rule that only one act carries is a rule the other acts break.

## Scope

The writer's half only: no bar for the record half (that is #3741). The
bar says what the writer may write; it changes no producer and no field.
The paired read with a model, old prompt against new on fixed states, is a
paid spend and stays with the coordinator (#3572, decision (a)).
"""

#: #3572 item 2e — a stance, an aim or an equality the writer states must
#: be carried by a field shown in the act; when no field carries it, the
#: writer says the state does not record it, and never supplies one.
WRITER_CLAIM_RULE = (
    "- UNE STANCE, UN BUT OU UNE ÉGALITÉ QUE TU ÉCRIS SE LIT DANS UN CHAMP\n"
    "  CI-DESSUS, jamais dans ta propre lecture :\n"
    "  · la stance ou le but d'une partie se dit avec ce que le bloc des\n"
    "    joueurs en donne — la citation quand elle est ancrée, l'étiquette\n"
    "    quand elle n'en a pas. Une étiquette seule (« pour », « contre »)\n"
    "    se répète telle quelle : tu ne la développes pas en une thèse sur\n"
    "    ce que le document veut dire. Un « savoir du modèle, sans citation »\n"
    "    reste un savoir du modèle — jamais « le texte dit que » ;\n"
    "  · une égalité, une tête de classement ou un écart se lit dans les\n"
    "    nombres ci-dessus : tu n'écris « à égalité », « au même niveau » ou\n"
    "    « en tête » que si ces nombres le donnent. Quand ils diffèrent, tu\n"
    "    dis l'écart, jamais le rattachement.\n"
    "  Ce qu'aucun champ ne porte, tu ne l'écris pas : tu peux dire que le\n"
    "  state ne le renseigne pas.\n"
)
