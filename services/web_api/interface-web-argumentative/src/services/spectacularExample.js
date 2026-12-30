/**
 * The example of the « Spectacular » tab (#4347).
 *
 * It is **invented**: no run wrote it, no analysis was made. It leaves the
 * automatic path — the tab draws it only when its own button is pressed, and
 * every view that shows it says it is an example. Asking for a run removes
 * it: the run takes the tab's place.
 *
 * Its shape is the shape the route answers (the closed list of the fields, a
 * state per section), so that the same drawing serves the run and the
 * example. What it says is a plausible text about tramways: it names nothing,
 * and it comes from nowhere.
 */

export const EXAMPLE_MARKER = "L'exemple : un tramway gratuit augmenterait l'usage des transports en ville.";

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
          value: [EXAMPLE_MARKER],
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
          key: 'fallacies',
          label: 'Sophismes repérés',
          kind: 'items',
          value: [
            {
              type: 'Faux dilemma',
              justification: "L'exemple oppose deux choix alors que d'autres existent.",
              gravité: 0.6,
            },
          ],
        },
      ],
    },
    {
      key: 'logique_formelle',
      title: 'Logique formelle',
      status: 'empty',
      cause: null,
      fields: [],
    },
    {
      key: 'jtms',
      title: 'JTMS',
      status: 'phase_not_run',
      cause: null,
      fields: [],
    },
  ],
};
