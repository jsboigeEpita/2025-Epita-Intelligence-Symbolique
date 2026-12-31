import React from 'react';
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react';
import SpectacularDashboard from './SpectacularDashboard';
import { EXAMPLE_MARKER } from '../../services/spectacularExample';

// #4347 — the tab draws the run the visitor asked for on the analysis page.
// These are the states of that page, one test each: no run asked, a run in
// progress, a run written, a run written with an empty section, a run that
// failed, a run that is no longer readable, and the example asked for.
//
// The last test is the mutation: the invented state must never be drawn
// without its own button. Change the page to draw the example always, and
// this test goes red.

const RUN_ID = 'course-1';

const section = (key, title, status, fields = [], cause = null) => ({
  key,
  title,
  status,
  cause,
  fields,
});

const runState = (overrides = {}) => ({
  run_id: RUN_ID,
  status: 'completed',
  phases_done: 4,
  phases_total: 4,
  error: null,
  started_at: '2026-12-30T09:00:00',
  completed_at: '2026-12-30T09:02:00',
  expires_at: '2026-12-30T10:02:00',
  retention_seconds: 3600,
  sections: [
    section('extraction', 'Extraction', 'written', [
      {
        key: 'arguments',
        label: 'Arguments repérés',
        kind: 'items',
        value: [
          {
            Argument: 'Les bibliothèques de quartier devraient rester ouvertes le soir.',
            Passage: 'les bibliothèques de quartier devraient rester ouvertes le soir',
          },
        ],
      },
    ]),
    section('contre_arguments', 'Contre-arguments', 'written', [
      {
        key: 'contre_arguments',
        label: 'Contre-arguments',
        kind: 'items',
        value: [
          {
            'Contre-argument': 'La fermeture fait perdre aux étudiants leur lieu calme.',
            Argument: 'Les bibliothèques de quartier devraient rester ouvertes le soir.',
            Vise: 'une prémisse',
            Force: 0.445,
          },
        ],
      },
    ]),
    section('actes', 'Les trois actes', 'written', [
      {
        key: 'acte_i',
        label: 'Acte I — cadrage',
        kind: 'text',
        value: '### Ce que le texte demande\n\nLe texte demande l’ouverture du soir.',
      },
    ]),
    section('vote', 'Vote', 'empty'),
  ],
  ...overrides,
});

const mockFetch = (payload, status = 200) => {
  global.fetch = jest.fn(() =>
    Promise.resolve({
      ok: status >= 200 && status < 300,
      status,
      json: () => Promise.resolve(payload),
    })
  );
};

describe("SpectacularDashboard — l'onglet dessine la course demandée", () => {
  const originalFetch = global.fetch;

  beforeEach(() => {
    window.localStorage.clear();
    mockFetch(runState());
  });

  afterEach(() => {
    global.fetch = originalFetch;
    window.localStorage.clear();
  });

  test("sans course demandée, la page dit qu'il n'y en a pas", async () => {
    render(<SpectacularDashboard />);
    expect(await screen.findByTestId('spectacular-no-run')).toBeInTheDocument();
    expect(screen.queryByTestId('spectacular-sections')).not.toBeInTheDocument();
  });

  test('une course en cours est lue comme telle', async () => {
    window.localStorage.setItem('epita:report-run', RUN_ID);
    mockFetch(runState({ status: 'running', phases_done: 2, phases_total: 9 }));
    render(<SpectacularDashboard />);
    await screen.findByTestId('spectacular-progress');
    await waitFor(() =>
      expect(screen.getByTestId('spectacular-progress')).toHaveTextContent(
        'Analyse en cours : 2 / 9 phases'
      )
    );
  });

  test('une course écrite est dessinée section par section', async () => {
    window.localStorage.setItem('epita:report-run', RUN_ID);
    render(<SpectacularDashboard />);
    expect(await screen.findByTestId('section-extraction')).toBeInTheDocument();
    expect(screen.getByTestId('status-extraction')).toHaveTextContent(
      'Écrit par cette course'
    );
    // The same argument is shown in two sections: the one that is read is
    // the extraction's own.
    expect(
      within(screen.getByTestId('section-extraction')).getByText(
        'Les bibliothèques de quartier devraient rester ouvertes le soir.'
      )
    ).toBeInTheDocument();
  });

  test("une section vide dit quelle cause s'applique", async () => {
    window.localStorage.setItem('epita:report-run', RUN_ID);
    render(<SpectacularDashboard />);
    expect(await screen.findByTestId('status-vote')).toHaveTextContent(
      "La phase a tourné et n'a rien trouvé"
    );
  });

  test('une décimale garde sa virgule', async () => {
    window.localStorage.setItem('epita:report-run', RUN_ID);
    render(<SpectacularDashboard />);
    expect(await screen.findByTestId('section-contre_arguments')).toBeInTheDocument();
    expect(screen.getByText('0,445')).toBeInTheDocument();
  });

  test('un champ sans valeur n’est pas dessiné', async () => {
    window.localStorage.setItem('epita:report-run', RUN_ID);
    mockFetch(
      runState({
        sections: [
          section('extraction', 'Extraction', 'written', [
            {
              key: 'arguments',
              label: 'Arguments repérés',
              kind: 'items',
              value: [
                {
                  Argument: 'Les bibliothèques de quartier devraient rester ouvertes le soir.',
                  Passage: null,
                },
              ],
            },
          ]),
        ],
      })
    );
    render(<SpectacularDashboard />);
    expect(await screen.findByTestId('section-extraction')).toBeInTheDocument();
    expect(screen.queryByText('null')).not.toBeInTheDocument();
    expect(screen.queryByText('Passage')).not.toBeInTheDocument();
  });

  test('les trois actes sont dessinés comme le rapport les dessine', async () => {
    window.localStorage.setItem('epita:report-run', RUN_ID);
    render(<SpectacularDashboard />);
    expect(await screen.findByTestId('section-actes')).toBeInTheDocument();
    // The report's own reader turns the act's Markdown into elements: the
    // heading is a heading, not a line of « ## ».
    expect(
      screen.getByRole('heading', { name: 'Ce que le texte demande' })
    ).toBeInTheDocument();
    // The field's own label is drawn apart from the act's own title: on the
    // ten recorded states, every act begins with a title of its own.
    expect(
      within(screen.getByTestId('section-actes')).getByText('Acte I — cadrage')
    ).toBeInTheDocument();
  });

  test('une course qui a échoué dit sa cause nommée', async () => {
    window.localStorage.setItem('epita:report-run', RUN_ID);
    mockFetch(runState({ status: 'failed', error: 'the run failed (RuntimeError)' }));
    render(<SpectacularDashboard />);
    const failed = await screen.findByTestId('spectacular-failed');
    expect(failed).toHaveTextContent('the run failed (RuntimeError)');
  });

  test("une course qui n'est plus lisible est dite telle", async () => {
    window.localStorage.setItem('epita:report-run', RUN_ID);
    mockFetch({ detail: 'not found' }, 404);
    render(<SpectacularDashboard />);
    expect(await screen.findByTestId('spectacular-gone')).toBeInTheDocument();
    await waitFor(() =>
      expect(window.localStorage.getItem('epita:report-run')).toBeNull()
    );
  });

  test("l'exemple demandé est dessiné, et dit qu'il est un exemple", async () => {
    render(<SpectacularDashboard />);
    fireEvent.click(screen.getByTestId('load-example'));
    expect(await screen.findByTestId('example-badge')).toHaveTextContent(
      'Exemple inventé'
    );
    expect(screen.getByTestId('example-note')).toHaveTextContent(
      "aucune analyse n'a été faite"
    );
    // The same argument is shown in several sections: the example is drawn
    // whole, not once.
    expect(screen.getAllByText(EXAMPLE_MARKER).length).toBeGreaterThan(0);
  });

  test("l'exemple demandé prend la place de la course dessinée, sans l'oublier", async () => {
    window.localStorage.setItem('epita:report-run', RUN_ID);
    mockFetch(runState({ status: 'running', phases_done: 2, phases_total: 9 }));
    render(<SpectacularDashboard />);
    expect(await screen.findByTestId('spectacular-progress')).toBeInTheDocument();
    fireEvent.click(screen.getByTestId('load-example'));
    expect(await screen.findByTestId('example-badge')).toHaveTextContent(
      'Exemple inventé'
    );
    // The example takes the tab's place: the run's own notice leaves it.
    expect(screen.queryByTestId('spectacular-progress')).not.toBeInTheDocument();
    expect(screen.getAllByText(EXAMPLE_MARKER).length).toBeGreaterThan(0);
    // The run is the analysis page's: the tab does not forget it.
    expect(window.localStorage.getItem('epita:report-run')).toBe(RUN_ID);
  });

  test('une course demandée pendant l’exemple reprend sa place, et l’exemple ne revient pas', async () => {
    render(<SpectacularDashboard />);
    fireEvent.click(screen.getByTestId('load-example'));
    expect(await screen.findByTestId('example-badge')).toBeInTheDocument();
    mockFetch(
      runState({ status: 'failed', error: 'the run failed (RuntimeError)' })
    );
    // The analysis page, in another window, asks for a run.
    window.localStorage.setItem('epita:report-run', RUN_ID);
    fireEvent(window, new StorageEvent('storage', { key: 'epita:report-run' }));
    expect(await screen.findByTestId('spectacular-failed')).toBeInTheDocument();
    expect(screen.queryByTestId('example-badge')).not.toBeInTheDocument();
    // The run is forgotten there: the tab says there is none. It does not
    // draw the example again — nobody asked for it.
    window.localStorage.removeItem('epita:report-run');
    fireEvent(window, new StorageEvent('storage', { key: 'epita:report-run' }));
    expect(await screen.findByTestId('spectacular-no-run')).toBeInTheDocument();
    expect(screen.queryAllByText(EXAMPLE_MARKER)).toHaveLength(0);
  });

  test("MUTATION — l'état inventé n'est jamais dessiné sans son bouton", async () => {
    render(<SpectacularDashboard />);
    expect(await screen.findByTestId('spectacular-no-run')).toBeInTheDocument();
    expect(screen.queryAllByText(EXAMPLE_MARKER)).toHaveLength(0);
    expect(screen.queryByTestId('example-badge')).not.toBeInTheDocument();
  });
});
