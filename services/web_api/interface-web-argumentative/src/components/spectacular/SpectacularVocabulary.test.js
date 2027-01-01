import React from 'react';
import { render, screen, fireEvent } from '@testing-library/react';
import SpectacularDashboard from './SpectacularDashboard';
import { EXAMPLE_SPECTACULAR } from '../../services/spectacularExample';

// #4374 — the visitor's words.
//
// « course » was our calque of the English *run*: in French a visitor reads a
// race. The page says « analyse ».
//
// This witness reads what the visitor is shown — the sections the page draws,
// and the example it draws in their place — not the source files: a string
// that sits in the source and is never drawn is not what a visitor reads.
//
// It also holds the section « Arguments acceptés ensemble » off the page:
// #4370 names the cause (the one set that was meant to say something is never
// formed, so the section says nothing of the text), and its fix brings the
// section back.

const RUN_ID = 'analyse-1';

// The word of ours that a visitor reads as a race.
const THE_WORD = /\bcourse\b/i;

const section = (key, title, status, fields = [], cause = null) => ({
  key,
  title,
  status,
  cause,
  fields,
});

const RUN_SECTIONS = [
  section('extraction', 'Extraction', 'written', [
    {
      key: 'arguments',
      label: 'Arguments repérés',
      kind: 'items',
      value: [
        {
          Argument: 'Les bibliothèques de quartier devraient rester ouvertes le soir.',
        },
      ],
    },
  ]),
  // The section #4370 names. The page does not draw it while its cause stands.
  section('ensembles', 'Arguments acceptés ensemble', 'written', [
    {
      key: 'constat',
      label: "Ce que l'analyse a enregistré",
      kind: 'text',
      value:
        "L'analyse a essayé 3 ensembles d'arguments acceptés ensemble, bâtis sur 3 arguments : 2 tiennent, 1 se contredit.",
    },
  ]),
];

const runState = (overrides = {}) => ({
  run_id: RUN_ID,
  status: 'completed',
  phases_done: 4,
  phases_total: 4,
  error: null,
  sections: RUN_SECTIONS,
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

// Every string the example carries: its section titles, its field labels, and
// its values — whatever their kind.
const stringsOf = (value) => {
  if (typeof value === 'string') return [value];
  if (Array.isArray(value)) return value.flatMap(stringsOf);
  if (value && typeof value === 'object') {
    return Object.values(value).flatMap(stringsOf);
  }
  return [];
};

describe("#4374 — les mots du visiteur", () => {
  const originalFetch = global.fetch;

  beforeEach(() => {
    window.localStorage.clear();
    mockFetch(runState());
  });

  afterEach(() => {
    global.fetch = originalFetch;
    window.localStorage.clear();
  });

  test('aucune section dessinée ne dit « course »', async () => {
    window.localStorage.setItem('epita:report-run', RUN_ID);
    render(<SpectacularDashboard />);
    const sections = await screen.findByTestId('spectacular-sections');
    expect(sections.textContent).not.toMatch(THE_WORD);
  });

  test('la page sans analyse ne dit pas « course »', async () => {
    render(<SpectacularDashboard />);
    const empty = await screen.findByTestId('spectacular-no-run');
    expect(empty.textContent).not.toMatch(THE_WORD);
  });

  test('la page d’une analyse échouée ne dit pas « course »', async () => {
    window.localStorage.setItem('epita:report-run', RUN_ID);
    mockFetch(runState({ status: 'failed', error: 'the analysis failed' }));
    render(<SpectacularDashboard />);
    const failed = await screen.findByTestId('spectacular-failed');
    expect(failed.textContent).not.toMatch(THE_WORD);
  });

  test('l’exemple ne dit pas « course »', async () => {
    render(<SpectacularDashboard />);
    fireEvent.click(screen.getByTestId('load-example'));
    const sections = await screen.findByTestId('spectacular-sections');
    expect(sections.textContent).not.toMatch(THE_WORD);
    // The example is read as data too — every string it carries, whatever the
    // kind of the field that carries it.
    const every = stringsOf(EXAMPLE_SPECTACULAR);
    expect(every.length).toBeGreaterThan(0);
    every.forEach((text) => expect(text).not.toMatch(THE_WORD));
  });

  test('la section « Arguments acceptés ensemble » est hors de la page', async () => {
    window.localStorage.setItem('epita:report-run', RUN_ID);
    render(<SpectacularDashboard />);
    await screen.findByTestId('spectacular-sections');
    // The section is drawn by the API — it is the page that keeps it off,
    // until #4370's fix brings it back.
    expect(screen.queryByTestId('section-ensembles')).not.toBeInTheDocument();
    // Its neighbours are still drawn: the page does not lose a section it can
    // draw.
    expect(screen.getByTestId('section-extraction')).toBeInTheDocument();
  });

  test('l’exemple ne montre pas la section non plus', () => {
    const keys = EXAMPLE_SPECTACULAR.sections.map((one) => one.key);
    expect(keys).not.toContain('ensembles');
    expect(keys.length).toBeGreaterThan(0);
  });
});
