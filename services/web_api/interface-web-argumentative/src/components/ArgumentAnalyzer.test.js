import React from 'react';
import { render, screen, fireEvent, waitFor, act } from '@testing-library/react';
import ArgumentAnalyzer from './ArgumentAnalyzer';
import { AppProvider } from '../context/AppContext';

// The readable report on the analysis page (#4265, item 360; in two steps since
// #4319): the page asks for the run, gets its identifier at once, then reads
// the run's state until the report is written — or until the run names why it
// is not. The page finds its report again after a reload, and it shows the
// progress while the run goes on.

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

const RUNNING = {
  run_id: 'r1',
  status: 'running',
  phases_done: 1,
  phases_total: 3,
  report: null,
  error: null,
};

const COMPLETED = {
  run_id: 'r1',
  status: 'completed',
  phases_done: 3,
  phases_total: 3,
  report: {
    status: 'written',
    text: REPORT_TEXT,
    argument_map_status: 'completed',
    argument_map_cause: null,
  },
  error: null,
};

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

const answer = (body, status = 200) =>
  Promise.resolve({
    ok: status >= 200 && status < 300,
    status,
    json: () => Promise.resolve(body),
  });

// The fetch double: the POST answers at once with the run's identifier, the
// GETs answer with the states the run goes through.
const makeFetch = (states) => {
  let reads = 0;
  return jest.fn((url) => {
    if (url === '/api/report/runs') {
      return answer({
        run_id: 'r1',
        status: 'queued',
        websocket: '/ws/analysis/r1',
        retention_seconds: 3600,
      });
    }
    const state = states[Math.min(reads, states.length - 1)];
    reads += 1;
    return answer(state);
  });
};

// The channel the run's progress is emitted on. The page only uses it as a
// wake-up — the relay does not relay WebSockets (#858), so the state is read
// again on a schedule too.
class FakeSocket {
  constructor(url) {
    this.url = url;
    this.readyState = 0;
    FakeSocket.instances.push(this);
  }

  close() {
    this.readyState = 3;
  }

  send() {}

  emit(payload) {
    if (this.onmessage) this.onmessage({ data: JSON.stringify(payload) });
  }
}
FakeSocket.instances = [];

describe('ArgumentAnalyzer — the readable report, in two steps (#4319)', () => {
  const originalFetch = global.fetch;
  const originalWebSocket = global.WebSocket;

  beforeEach(() => {
    FakeSocket.instances = [];
    global.WebSocket = FakeSocket;
    window.localStorage.clear();
  });

  afterEach(() => {
    global.fetch = originalFetch;
    global.WebSocket = originalWebSocket;
    jest.restoreAllMocks();
  });

  test('the report option is off by default', () => {
    renderAnalyzer();
    const option = screen.getByTestId('render-report-option');
    expect(option).not.toBeChecked();
  });

  test('the request answers at once with the identifier, the state moves, and the report arrives', async () => {
    global.fetch = makeFetch([RUNNING, COMPLETED]);
    renderAnalyzer();
    fireEvent.click(screen.getByTestId('render-report-option'));
    typeAndSubmit(DOCUMENT);

    // The request answers at once: the identifier, and nothing else.
    await waitFor(() => expect(global.fetch).toHaveBeenCalledTimes(1));
    const [url, init] = global.fetch.mock.calls[0];
    expect(url).toBe('/api/report/runs');
    expect(init.method).toBe('POST');
    expect(JSON.parse(init.body)).toEqual({
      text: DOCUMENT,
      workflow: 'spectacular',
      render_report: true,
    });

    // The state is read at the run's own address, and it moves.
    await waitFor(() =>
      expect(screen.getByTestId('report-progress')).toHaveTextContent('1 / 3 phases')
    );
    expect(global.fetch.mock.calls[1][0]).toBe('/api/report/runs/r1');

    // The channel wakes the reader: the report is there.
    await waitFor(() => expect(FakeSocket.instances.length).toBeGreaterThan(0));
    const socket = FakeSocket.instances[FakeSocket.instances.length - 1];
    expect(socket.url).toContain('/ws/analysis/r1');
    act(() => socket.emit({ type: 'status', status: 'running' }));

    const body = await screen.findByTestId('report-text');
    expect(body).toHaveTextContent('Acte I — Mise en situation');
    expect(body).toHaveTextContent('Acte II — Récit dialectique');
    expect(body).toHaveTextContent('Acte III — Conclusion actionnable');
    expect(body).toHaveTextContent('Le document, mouvement par mouvement');
    expect(screen.getByTestId('report-map-status')).toHaveTextContent(
      'Carte des arguments : lue'
    );
  });

  test('a second read after a disconnection finds the report again', async () => {
    global.fetch = makeFetch([RUNNING, COMPLETED]);
    const first = renderAnalyzer();
    fireEvent.click(screen.getByTestId('render-report-option'));
    typeAndSubmit(DOCUMENT);

    await waitFor(() => expect(FakeSocket.instances.length).toBeGreaterThan(0));
    const socket = FakeSocket.instances[FakeSocket.instances.length - 1];
    act(() => socket.emit({ type: 'status', status: 'running' }));
    await screen.findByTestId('report-text');

    // The connection drops and the page is loaded again: the identifier is
    // remembered, and the report is found at the same address.
    first.unmount();
    renderAnalyzer();

    expect(await screen.findByTestId('report-text')).toHaveTextContent(
      'Acte I — Mise en situation'
    );
    expect(screen.queryByTestId('report-progress')).not.toBeInTheDocument();
  });

  test('a failed run leaves its named reason at the same address', async () => {
    global.fetch = makeFetch([
      {
        run_id: 'r1',
        status: 'failed',
        phases_done: 0,
        phases_total: 3,
        report: {
          status: 'not_written',
          cause: 'the run failed (RuntimeError)',
        },
        error: 'the run failed (RuntimeError)',
      },
    ]);
    renderAnalyzer();
    fireEvent.click(screen.getByTestId('render-report-option'));
    typeAndSubmit(DOCUMENT);

    const cause = await screen.findByTestId('report-cause');
    expect(cause).toHaveTextContent("Le rapport n'a pas été écrit");
    expect(cause).toHaveTextContent('the run failed (RuntimeError)');
    expect(screen.queryByTestId('report-text')).not.toBeInTheDocument();
    expect(global.fetch.mock.calls[1][0]).toBe('/api/report/runs/r1');
  });

  test('a run that is no longer readable says so', async () => {
    global.fetch = jest.fn((url) => {
      if (url === '/api/report/runs') {
        return answer({
          run_id: 'r1',
          status: 'queued',
          websocket: '/ws/analysis/r1',
          retention_seconds: 3600,
        });
      }
      return answer({ detail: 'Report run not found' }, 404);
    });
    renderAnalyzer();
    fireEvent.click(screen.getByTestId('render-report-option'));
    typeAndSubmit(DOCUMENT);

    const gone = await screen.findByTestId('report-gone');
    expect(gone).toHaveTextContent("Ce rapport n'est plus lisible");
    expect(screen.queryByTestId('report-progress')).not.toBeInTheDocument();
  });

  test('names a failed argument map while the report survives', async () => {
    global.fetch = makeFetch([
      {
        ...COMPLETED,
        report: {
          status: 'written',
          text: REPORT_TEXT,
          argument_map_status: 'failed',
          argument_map_cause: 'ValueError',
        },
      },
    ]);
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

// The dates of the report and of the analysis (#4399).
//
// Measured on 01/01: one run, read twice from two browsers, showed two dates
// under the report's title — the clock of the page at the moment the block
// was drawn, not the date of the run. A date under a title says when the
// thing under it was made.
//
// The run's own dates are `completed_at` — the moment the report was finished
// — and, while it goes on, `started_at`. The API writes them in UTC without
// a timezone, so the page adds the zone: a string without one is read as
// local time, which would move the date by the reader's offset.
describe('ArgumentAnalyzer — the dates of the run and of the analysis (#4399)', () => {
  const originalFetch = global.fetch;
  const originalWebSocket = global.WebSocket;
  const RealDate = Date;

  // A clock the test moves: the page's clock is what the defect was about.
  const installClock = (start) => {
    let now = new RealDate(start);
    class MockDate extends RealDate {
      constructor(...args) {
        if (args.length === 0) return new RealDate(now.getTime());
        return new RealDate(...args);
      }
      static now() {
        return now.getTime();
      }
    }
    global.Date = MockDate;
    return {
      set: (value) => {
        now = new RealDate(value);
      },
      restore: () => {
        global.Date = RealDate;
      },
    };
  };

  // The run's dates, as the route writes them: UTC, without a zone.
  const RUNNING_WITH_DATES = {
    ...RUNNING,
    started_at: '2027-01-01T03:29:52',
    completed_at: null,
  };
  const COMPLETED_WITH_DATES = {
    ...COMPLETED,
    started_at: '2027-01-01T03:29:52',
    completed_at: '2027-01-01T03:30:38',
  };

  beforeEach(() => {
    FakeSocket.instances = [];
    global.WebSocket = FakeSocket;
    window.localStorage.clear();
  });

  afterEach(() => {
    global.fetch = originalFetch;
    global.WebSocket = originalWebSocket;
    global.Date = RealDate;
    jest.restoreAllMocks();
  });

  test('the date under the report title is the date of the run', async () => {
    global.fetch = makeFetch([RUNNING_WITH_DATES, COMPLETED_WITH_DATES]);
    renderAnalyzer();
    fireEvent.click(screen.getByTestId('render-report-option'));
    typeAndSubmit(DOCUMENT);

    // The channel wakes the reader: the run is over, and its date is the one
    // it was finished at.
    await waitFor(() =>
      expect(FakeSocket.instances.length).toBeGreaterThan(0)
    );
    const socket = FakeSocket.instances[FakeSocket.instances.length - 1];
    act(() => socket.emit({ type: 'status', status: 'running' }));

    await screen.findByTestId('report-text');
    const date = screen.getByTestId('report-date');
    expect(date).toHaveTextContent(
      new RealDate('2027-01-01T03:30:38Z').toLocaleString()
    );
  });

  test('the report block drawn again later keeps the date of the run', async () => {
    const clock = installClock('2027-01-02T10:00:00Z');
    global.fetch = makeFetch([RUNNING_WITH_DATES, COMPLETED_WITH_DATES]);
    renderAnalyzer();
    fireEvent.click(screen.getByTestId('render-report-option'));
    typeAndSubmit(DOCUMENT);

    await waitFor(() =>
      expect(FakeSocket.instances.length).toBeGreaterThan(0)
    );
    const socket = FakeSocket.instances[FakeSocket.instances.length - 1];
    act(() => socket.emit({ type: 'status', status: 'running' }));
    await screen.findByTestId('report-text');
    const first = screen.getByTestId('report-date').textContent;

    // Two hours pass, and the page is drawn again.
    clock.set('2027-01-02T12:00:00Z');
    act(() => socket.emit({ type: 'status', status: 'running' }));

    expect(screen.getByTestId('report-date').textContent).toBe(first);
    expect(first).toContain(new RealDate('2027-01-01T03:30:38Z').toLocaleString());
    clock.restore();
  });

  test('a run that goes on is dated by the moment it started', async () => {
    global.fetch = makeFetch([RUNNING_WITH_DATES]);
    renderAnalyzer();
    fireEvent.click(screen.getByTestId('render-report-option'));
    typeAndSubmit(DOCUMENT);

    const date = await screen.findByTestId('report-date');
    expect(date).toHaveTextContent(
      new RealDate('2027-01-01T03:29:52Z').toLocaleString()
    );
  });

  test('the classic block date does not move when the page is drawn again', async () => {
    const clock = installClock('2027-01-02T10:00:00Z');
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

    await screen.findByTestId('analyzer-results');
    const first = screen.getByTestId('analysis-date').textContent;
    expect(first).toContain(new RealDate('2027-01-02T10:00:00Z').toLocaleString());

    // Two hours pass, and the page is drawn again.
    clock.set('2027-01-02T12:00:00Z');
    fireEvent.change(screen.getByLabelText('Texte à analyser'), {
      target: { value: 'Un autre texte.' },
    });

    expect(screen.getByTestId('analysis-date').textContent).toBe(first);
    clock.restore();
  });
});
