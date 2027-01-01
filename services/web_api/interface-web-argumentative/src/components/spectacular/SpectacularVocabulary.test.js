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
// It also holds the section « Arguments acceptés ensemble » **on** the page:
// #4370 forms the set that leaves out the arguments the fallacy search
// flagged — the one set that says something of the text — and the page
// draws the section again, after #4374 had taken it off.

const RUN_ID = 'analyse-1';

// The word of ours that a visitor reads as a race.
const THE_WORD = /\bcourse\b/i;

// An argument of the run that holds with another once the flagged one is
// left out.
const HELD_TOGETHER =
  'Les bibliothèques de quartier devraient rester ouvertes le dimanche aussi.';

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
  // #4370 — the set that leaves out the argument our fallacy search
  // flagged: what it holds is worth, and the argument it keeps.
  section('ensembles', 'Arguments acceptés ensemble', 'written', [
    {
      key: 'constat',
      label: "Ce que l'analyse a enregistré",
      kind: 'text',
      value:
        "L'analyse a essayé 2 ensembles d'arguments acceptés ensemble, bâtis sur 2 arguments : 1 tient, 1 se contredit.",
    },
    {
      key: 'ensemble',
      label: 'Les arguments qui restent quand on écarte ceux que notre recherche signale',
      kind: 'items',
      value: [{ Argument: HELD_TOGETHER }],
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

  test('la section « Arguments acceptés ensemble » est sur la page', async () => {
    window.localStorage.setItem('epita:report-run', RUN_ID);
    render(<SpectacularDashboard />);
    await screen.findByTestId('spectacular-sections');
    // #4370 — the set that leaves out the flagged argument is formed: the
    // page draws the section again, after #4374 had taken it off.
    const section = screen.getByTestId('section-ensembles');
    expect(section.textContent).toContain('Arguments acceptés ensemble');
    expect(section.textContent).toContain(
      "L'analyse a essayé 2 ensembles",
    );
    expect(section.textContent).toContain(
      'Les arguments qui restent quand on écarte ceux que notre recherche signale',
    );
    // And the argument the set keeps, by its words.
    expect(section.textContent).toContain(HELD_TOGETHER);
    expect(screen.getByTestId('section-extraction')).toBeInTheDocument();
  });

  test('l’exemple montre la section, à la place de l’analyse', async () => {
    const keys = EXAMPLE_SPECTACULAR.sections.map((one) => one.key);
    expect(keys).toContain('ensembles');
    // After the arguments set aside, before the debate: the route's order.
    expect(keys.indexOf('ensembles')).toBeGreaterThan(keys.indexOf('retraits'));
    expect(keys.indexOf('ensembles')).toBeLessThan(keys.indexOf('debat'));
    const together = EXAMPLE_SPECTACULAR.sections.find(
      (one) => one.key === 'ensembles',
    );
    expect(together.fields.map((one) => one.key)).toEqual([
      'constat',
      'ensemble',
    ]);

    // And the page draws it when the example is asked for: what it holds,
    // and the argument the set keeps.
    render(<SpectacularDashboard />);
    fireEvent.click(screen.getByTestId('load-example'));
    const section = await screen.findByTestId('section-ensembles');
    expect(section.textContent).toContain('1 tient, 2 se contredisent');
    expect(section.textContent).toContain(
      'la gratuité coûterait moins que la construction',
    );
    // The whole sentence, as the reader writes it: the render showed a
    // wording the tests had not caught (the example said « que si il garde »).
    expect(section.textContent).toContain(
      "un ensemble ne se contredit que s'il garde un argument signalé.",
    );
    expect(section.textContent).not.toContain('que si il garde');
  });
});
