/**
 * The example of the « Spectacular » tab (#4347).
 *
 * It is **invented**: no run wrote it, no analysis was made. It leaves the
 * automatic path — the tab draws it only when its own button is pressed, and
 * every view that shows it says it is an example. Asking for a run removes
 * it: the run takes the tab's place.
 *
 * Its shape is the shape the route answers: the closed list of the sections
 * and of their fields, in the route's own order (#4350), so that the same
 * drawing serves the run and the example. The parts of an item carry the
 * names the page gives them — the same the reader sends. What it says is a
 * plausible text about tramways: it names nothing, and it comes from nowhere.
 */

export const EXAMPLE_MARKER =
  "L'exemple : un tramway gratuit augmenterait l'usage des transports en ville.";

const EXAMPLE_COUNTER =
  "L'exemple : un tramway gratuit ne sert à rien si la ligne ne passe pas où habitent les voyageurs.";

const EXAMPLE_ARGUMENT =
  "L'exemple : la gratuité coûterait moins que la construction d'une nouvelle route.";

export const EXAMPLE_SPECTACULAR = {
  run_id: 'exemple',
  status: 'completed',
  phases_done: 12,
  phases_total: 12,
  error: null,
  started_at: null,
  completed_at: null,
  expires_at: null,
  retention_seconds: 0,
  sections: [
    {
      key: 'extraction',
      title: 'Extraction',
      status: 'written',
      cause: null,
      fields: [
        {
          key: 'arguments',
          label: 'Arguments repérés',
          kind: 'items',
          value: [
            {
              Argument: EXAMPLE_MARKER,
              Passage: 'un tramway gratuit augmenterait l’usage des transports en ville',
            },
            { Argument: EXAMPLE_ARGUMENT },
          ],
        },
        {
          key: 'revendications',
          label: 'Revendications vérifiables',
          kind: 'items',
          value: [
            {
              Revendication: "L'exemple : la ligne desservirait douze quartiers.",
              Passage: 'la ligne desservirait douze quartiers',
            },
          ],
        },
      ],
    },
    {
      key: 'sophismes',
      title: 'Sophismes',
      status: 'written',
      cause: null,
      fields: [
        {
          key: 'sophismes',
          label: 'Sophismes repérés',
          kind: 'items',
          value: [
            {
              Type: 'Simplification abusive',
              Famille: 'Insuffisance',
              Passage: 'augmenterait l’usage des transports en ville',
              Cible: EXAMPLE_MARKER,
              Justification:
                "L'exemple ne pèse aucun des autres moyens d'augmenter l'usage des transports.",
              Confiance: 0.6,
            },
          ],
        },
      ],
    },
    {
      key: 'contre_arguments',
      title: 'Contre-arguments',
      status: 'written',
      cause: null,
      fields: [
        {
          key: 'contre_arguments',
          label: 'Contre-arguments',
          kind: 'items',
          value: [
            {
              'Contre-argument': EXAMPLE_COUNTER,
              Argument: EXAMPLE_MARKER,
              Vise: 'une prémisse',
              Force: 0.445,
            },
          ],
        },
      ],
    },
    {
      key: 'qualite',
      title: 'Qualité',
      status: 'written',
      cause: null,
      fields: [
        {
          key: 'scores',
          label: 'Scores de qualité',
          kind: 'items',
          value: [
            {
              Argument: EXAMPLE_ARGUMENT,
              Note: '3,70 sur 6',
              Vertus: {
                clarté: 0.8,
                pertinence: 0.9,
                'structure logique': 0.6,
                'présence de sources': 0.4,
                'faible redondance': 0.5,
                'réfutation constructive': 0.5,
              },
              Appréciation:
                "L'exemple : l'argument est clair, mais il ne dit pas comment le coût a été compté.",
            },
          ],
        },
      ],
    },
    {
      key: 'dung',
      title: 'Attaques entre arguments',
      status: 'written',
      cause: null,
      fields: [
        {
          key: 'attaques',
          label: 'Qui attaque qui',
          kind: 'items',
          value: [{ Attaque: EXAMPLE_COUNTER, Cible: EXAMPLE_MARKER }],
        },
        {
          key: 'bilan',
          label: 'Qui reste debout',
          kind: 'text',
          value:
            '2 des 3 arguments du graphe restent debout ; 1 est écarté par une attaque.',
        },
        {
          key: 'debout',
          label: 'Les arguments qui restent debout',
          kind: 'items',
          value: [EXAMPLE_COUNTER, EXAMPLE_ARGUMENT],
        },
        {
          key: 'écartés',
          label: 'Arguments écartés',
          kind: 'items',
          value: [EXAMPLE_MARKER],
        },
      ],
    },
    // #4349 (queue row 411) — the argument our fallacy search set aside, with
    // its author named; and what rests on what.
    // The two sentences are the route's own wording.
    {
      key: 'retraits',
      title: 'Arguments mis de côté',
      status: 'written',
      cause: null,
      fields: [
        {
          key: 'bilan',
          label: 'Le compte, et ce qui tombe',
          kind: 'text',
          value:
            "1 argument a été mis de côté par la recherche de sophismes. L'analyse n'a enregistré aucun autre argument qui tombe avec lui.",
        },
        {
          key: 'retraits',
          label: 'Arguments mis de côté',
          kind: 'items',
          value: [
            {
              Argument: EXAMPLE_MARKER,
              Type: 'Simplification abusive',
              Famille: 'Insuffisance',
              Justification:
                "L'exemple ne pèse aucun des autres moyens d'augmenter l'usage des transports.",
              'Contre-argument': EXAMPLE_COUNTER,
            },
          ],
        },
        {
          key: 'appuis',
          label: 'Ce qui repose sur quoi',
          kind: 'items',
          value: [
            {
              Argument:
                "L'exemple : la ville a compté le coût de la gratuité sur dix ans.",
              'Perdrait son appui': [EXAMPLE_ARGUMENT],
              'Le reste': 'tient',
            },
          ],
        },
      ],
    },
    // #4370 — the one set that says something of the text: the set that
    // leaves out the argument our fallacy search flagged, with the argument
    // it keeps. The sentence is the route's own wording. The example's two
    // arguments give three sets: both, the one without the flagged argument,
    // the first alone.
    {
      key: 'ensembles',
      title: 'Arguments acceptés ensemble',
      status: 'written',
      cause: null,
      fields: [
        {
          key: 'constat',
          label: "Ce que l'analyse a enregistré",
          kind: 'text',
          value:
            "L'analyse a essayé 3 ensembles d'arguments acceptés ensemble, " +
            'bâtis sur 2 arguments : 1 tient, 2 se contredisent. ' +
            'Un ensemble ne se contredit ici que ' +
            "parce qu'il accepte un argument que notre recherche de sophismes a signalé. " +
            'Notre recherche de sophismes signale 1 des 2 arguments retenus ; ' +
            "sans lui, l'autre ne se contredit pas. " +
            "L'ensemble entier, lui, se contredit. " +
            'Ce que ces ensembles disent du texte vient de là : ' +
            'ici, un ensemble ne se contredit que ' +
            "s'il garde un argument signalé. " +
            'Les ensembles formés par rang et par note — tous sauf le dernier, ' +
            'les mieux notés, le premier seul — ne sont pas montrés : ' +
            "ce qu'ils en concluent s'appuie sur la place des arguments " +
            "dans le texte, non sur ce qu'ils disent.",
        },
        {
          key: 'ensemble',
          label: 'Les arguments qui restent quand on écarte ceux que notre recherche signale',
          kind: 'items',
          value: [{ Argument: EXAMPLE_ARGUMENT }],
        },
      ],
    },
    {
      key: 'debat',
      title: 'Débat',
      status: 'written',
      cause: null,
      fields: [
        {
          key: 'débats',
          label: 'Débats',
          kind: 'items',
          value: [
            {
              Échanges: [
                {
                  Passage:
                    "L'exemple : là où l'on gare sans payer, les gens viennent plus souvent.",
                  Défense:
                    "L'exemple : la gratuité fait monter l'usage partout où elle a été essayée.",
                  Objection:
                    "L'exemple : la montée vient surtout des marcheurs, pas des automobilistes.",
                },
              ],
              Issue: 'match nul',
            },
          ],
        },
      ],
    },
    {
      key: 'vote',
      title: 'Vote',
      status: 'written',
      cause: null,
      fields: [
        {
          key: 'décisions',
          label: 'Décisions',
          kind: 'items',
          value: [
            {
              Gagnant: EXAMPLE_ARGUMENT,
              Origine: 'le vote de la délibération',
              Soutien:
                'par une large majorité des scrutins (7 des 9 scrutins : majorité, Borda, Condorcet, vote unique transférable, Copeland, Schulze, vote par approbation), plus deux protocoles de consensus',
              'Autres gagnants': [EXAMPLE_MARKER],
            },
          ],
        },
      ],
    },
    {
      key: 'actes',
      title: 'Les trois actes',
      status: 'written',
      cause: null,
      fields: [
        {
          key: 'acte_i',
          label: 'Acte I — cadrage',
          kind: 'text',
          value:
            "### Ce que le texte demande\n\nL'exemple : le texte demande l'ouverture du soir. Il s'adresse à un lecteur qui connaît les horaires des équipements publics.",
        },
        {
          key: 'acte_ii',
          label: 'Acte II — récit',
          kind: 'text',
          value:
            "### Ce que le récit fait\n\nL'exemple : une thèse pratique, appuyée sur une constatation tirée du lieu lui-même, puis une objection concédée sans être réfutée.",
        },
        {
          key: 'acte_iii',
          label: 'Acte III — conclusion',
          kind: 'text',
          value:
            "### Ce qu'il reste à trancher\n\nL'exemple : la thèse tient sur une prémisse non établie. Une demande claire, une objection ouverte.",
        },
      ],
    },
    {
      key: 'lentille_semantique',
      title: 'La lentille sémantique',
      status: 'written',
      cause: null,
      fields: [
        {
          key: 'etat',
          label: 'État de la lentille',
          kind: 'text',
          value:
            "L'exemple : la lentille sémantique a été appliquée au document (1 passage prioritaire).",
        },
      ],
    },
  ],
};
