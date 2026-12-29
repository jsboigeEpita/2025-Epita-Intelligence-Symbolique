import React from 'react';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import ArgumentAnalyzer from './ArgumentAnalyzer';
import { AppProvider } from '../context/AppContext';

// The readable report on the analysis page (#4265, item 360): an option, off by
// default, that asks the REST route for the three acts and the argument map, and
// shows the named cause when the report is missing.

const DOCUMENT = 'Alpha grows slowly. Beta needs sunlight.';

const REPORT_TEXT = [
  '## Acte I — Mise en situation',
  '',
  'Le document parle de deux plantes.',
  '',
  '- Alpha pousse lentement',
  '## Acte II — Récit dialectique',
  '',
  'Le mouvement principal est une constatation.',
  '',
  '## Acte III — Conclusion actionnable',
  '',
  '> ⚠️ **Acte dégradé** — rien de plus.',
  '## Le document, mouvement par mouvement',
  '',
  '### Alpha',
  '',
  '**Fait** : une plante pousse.'
].join('\n');

const renderAnalyzer = () =>
  render(
    <AppProvider>
      <ArgumentAnalyzer />
    </AppProvider>
  );

const typeAndSubmit = (value) => {
  fireEvent.change(screen.getByLabelText('Texte à analyser'), {
    target: { value },
  });
  fireEvent.click(screen.getByRole('button', { name: /Analyser l'argument/ }));
};

const answer = (body) =>
  Promise.resolve({
    ok: true,
    json: () => Promise.resolve(body),
  });

describe('ArgumentAnalyzer — readable report (#4265)', () => {
  const originalFetch = global.fetch;

  afterEach(() => {
    global.fetch = originalFetch;
    jest.restoreAllMocks();
  });

  test('the report option is off by default', () => {
    renderAnalyzer();
    const option = screen.getByTestId('render-report-option');
    expect(option).not.toBeChecked();
  });

  test('asks the workflow route with render_report and shows the three acts and the map', async () => {
    global.fetch = jest.fn(() =>
      answer({
        workflow: 'spectacular',
        status: 'completed',
        results: {},
        report: {
          status: 'written',
          text: REPORT_TEXT,
          argument_map_status: 'completed',
          argument_map_cause: null,
        },
      })
    );
    renderAnalyzer();
    fireEvent.click(screen.getByTestId('render-report-option'));
    typeAndSubmit(DOCUMENT);

    const body = await screen.findByTestId('report-text');
    expect(global.fetch).toHaveBeenCalledTimes(1);
    const [url, init] = global.fetch.mock.calls[0];
    expect(url).toBe('/api/workflow/custom');
    expect(init.method).toBe('POST');
    expect(JSON.parse(init.body)).toEqual({
      text: DOCUMENT,
      workflow: 'spectacular',
      render_report: true,
    });

    expect(body).toHaveTextContent('Acte I — Mise en situation');
    expect(body).toHaveTextContent('Acte II — Récit dialectique');
    expect(body).toHaveTextContent('Acte III — Conclusion actionnable');
    expect(body).toHaveTextContent('Le document, mouvement par mouvement');
    expect(screen.getByTestId('report-map-status')).toHaveTextContent(
      'Carte des arguments : lue'
    );
  });

  test('shows the named cause when the report was not written', async () => {
    global.fetch = jest.fn(() =>
      answer({
        workflow: 'spectacular',
        status: 'failed',
        error: 'boom',
        report: {
          status: 'not_written',
          cause: 'the run failed (RuntimeError)',
        },
      })
    );
    renderAnalyzer();
    fireEvent.click(screen.getByTestId('render-report-option'));
    typeAndSubmit(DOCUMENT);

    const cause = await screen.findByTestId('report-cause');
    expect(cause).toHaveTextContent("Le rapport n'a pas été écrit");
    expect(cause).toHaveTextContent('the run failed (RuntimeError)');
    expect(screen.queryByTestId('report-text')).not.toBeInTheDocument();
  });

  test('names a failed argument map while the report survives', async () => {
    global.fetch = jest.fn(() =>
      answer({
        workflow: 'spectacular',
        status: 'completed',
        results: {},
        report: {
          status: 'written',
          text: REPORT_TEXT,
          argument_map_status: 'failed',
          argument_map_cause: 'ValueError',
        },
      })
    );
    renderAnalyzer();
    fireEvent.click(screen.getByTestId('render-report-option'));
    typeAndSubmit(DOCUMENT);

    const status = await screen.findByTestId('report-map-status');
    expect(status).toHaveTextContent('Carte des arguments : non lue (ValueError)');
    expect(screen.getByTestId('report-text')).toBeInTheDocument();
  });

  test('unchecked, it keeps the ordinary analysis route', async () => {
    global.fetch = jest.fn(() =>
      answer({
        analysis_id: 'a1',
        status: 'ok',
        results: {
          argument_structure: { premises: ['p'], conclusion: 'c' },
          metadata: { duration: 0.2 },
        },
      })
    );
    renderAnalyzer();
    typeAndSubmit(DOCUMENT);

    await waitFor(() => expect(global.fetch).toHaveBeenCalledTimes(1));
    const [url] = global.fetch.mock.calls[0];
    expect(url).toBe('/api/analyze');
    expect(await screen.findByTestId('analyzer-results')).toBeInTheDocument();
    expect(screen.queryByTestId('analyzer-report')).not.toBeInTheDocument();
  });
});
