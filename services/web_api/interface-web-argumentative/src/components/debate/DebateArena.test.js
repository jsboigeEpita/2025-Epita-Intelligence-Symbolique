import React from 'react';
import { render, screen, fireEvent, waitFor, act } from '@testing-library/react';
import DebateArena from './DebateArena';

// The debate page reads what the run writes (#4339). The debate is a run, as
// the readable report since #4319: the page asks for it, gets its identifier
// at once, then reads the state of the run until the debate is written — or
// until the run names why it is not. The example leaves the automatic path,
// and a field the run does not have is told absent, never filled.

const SUBJECT = 'Les bibliothèques de quartier devraient rester ouvertes le soir.';

const POINT = "L'ouverture du soir offre aux étudiants le seul lieu calme où réviser.";
const REBUTTAL = "Ce calme n'est pas garanti le soir : les salles se remplissent.";

const WRITTEN = {
  status: 'written',
  cause: null,
  transcripts: 1,
  exchanges: [
    {
      point: POINT,
      rebuttal: REBUTTAL,
      scheme: null,
    },
  ],
  winner: 'Agent B',
  quality: 4,
  quality_source: 'llm',
  speakers: null,
  scores: null,
};

const RUNNING = {
  run_id: 'd1',
  status: 'running',
  phases_done: 1,
  phases_total: 3,
  debate: null,
  error: null,
};

const COMPLETED = {
  run_id: 'd1',
  status: 'completed',
  phases_done: 3,
  phases_total: 3,
  debate: WRITTEN,
  error: null,
};

const FAILED = {
  run_id: 'd1',
  status: 'failed',
  phases_done: 1,
  phases_total: 3,
  debate: { status: 'not_written', cause: 'the run failed (RuntimeError)' },
  error: 'the run failed (RuntimeError)',
};

const answer = (body, status = 200) =>
  Promise.resolve({
    ok: status >= 200 && status < 300,
    status,
    json: () => Promise.resolve(body),
  });

// The fetch double: the POST answers at once with the identifier of the run,
// the GETs answer with the states the run goes through.
const makeFetch = (states) => {
  let reads = 0;
  return jest.fn((url) => {
    if (url === '/api/debate/runs') {
      return answer({
        run_id: 'd1',
        status: 'queued',
        websocket: '/ws/analysis/d1',
        retention_seconds: 3600,
      }, 202);
    }
    const state = states[Math.min(reads, states.length - 1)];
    reads += 1;
    return answer(state);
  });
};

// The channel the run's progress is emitted on: a wake-up for the reading.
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

const renderArena = () => render(<DebateArena />);

const askFor = (value) => {
  fireEvent.change(screen.getByLabelText('Sujet du débat'), { target: { value } });
  fireEvent.click(screen.getByRole('button', { name: /Lancer le debat/ }));
};

// The example is on the screen, then the run is asked for: the example leaves
// the path. A run that writes nothing says so — it does not fall back on the
// example.
const loadExampleThenAskFor = (value) => {
  fireEvent.click(screen.getByRole('button', { name: /Charger l'exemple/ }));
  expect(screen.getByTestId('example-note')).toBeInTheDocument();
  askFor(value);
};

describe('DebateArena — the debate is a run (#4339)', () => {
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

  test('the example is not drawn until its own button is pressed', () => {
    global.fetch = jest.fn();
    renderArena();

    // Nothing was asked for: no debate is drawn — neither an example nor an
    // empty arena.
    expect(screen.queryByText('Socrate')).not.toBeInTheDocument();
    expect(screen.queryByTestId('example-note')).not.toBeInTheDocument();
    expect(global.fetch).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole('button', { name: /Charger l'exemple/ }));

    expect(screen.getAllByText('Socrate').length).toBeGreaterThan(0);
    expect(screen.getByTestId('example-note')).toHaveTextContent(/Exemple inventé/);

    // Every view that shows the example says it is one.
    for (const label of ['Arbre', 'Scores', 'Chronologie']) {
      fireEvent.click(screen.getByRole('button', { name: label }));
      expect(screen.getByTestId('example-note-view')).toHaveTextContent(/Exemple inventé/);
    }
    expect(global.fetch).not.toHaveBeenCalled();
  });

  test('the request asks for a run, and the state is read at its address', async () => {
    global.fetch = makeFetch([RUNNING, COMPLETED]);
    renderArena();
    askFor(SUBJECT);

    // The request answers at once: the identifier, and nothing else. The
    // body carries the subject and nothing else — the workflow is the page's.
    await waitFor(() => expect(global.fetch).toHaveBeenCalled());
    const [url, init] = global.fetch.mock.calls[0];
    expect(url).toBe('/api/debate/runs');
    expect(init.method).toBe('POST');
    expect(JSON.parse(init.body)).toEqual({ text: SUBJECT });

    // The state is read at the run's own address, and it moves.
    await waitFor(() =>
      expect(screen.getByTestId('debate-progress')).toHaveTextContent('1 / 3 phases')
    );
    expect(global.fetch.mock.calls[1][0]).toBe('/api/debate/runs/d1');

    // The channel wakes the reading: the debate arrives.
    await waitFor(() => expect(FakeSocket.instances.length).toBeGreaterThan(0));
    const socket = FakeSocket.instances[FakeSocket.instances.length - 1];
    expect(socket.url).toContain('/ws/analysis/d1');
    act(() => socket.emit({ type: 'status', status: 'running' }));

    expect(await screen.findByTestId('debate-verdict')).toBeInTheDocument();
    expect(screen.queryByTestId('debate-progress')).not.toBeInTheDocument();
  });

  test('a completed run draws its own exchanges and says what it does not have', async () => {
    global.fetch = makeFetch([COMPLETED]);
    renderArena();
    loadExampleThenAskFor(SUBJECT);

    // The subject the page asked with — kept by the page, read from the run
    // are the exchanges alone.
    expect(await screen.findByTestId('debate-verdict')).toBeInTheDocument();
    expect(screen.getByTestId('debate-subject')).toHaveTextContent(
      'Les bibliothèques de quartier'
    );
    expect(screen.getByText('Point défendu')).toBeInTheDocument();
    expect(screen.getByText('Réplique')).toBeInTheDocument();
    expect(screen.getByText(POINT)).toBeInTheDocument();
    expect(screen.getByText(REBUTTAL)).toBeInTheDocument();

    // The engine's own words: the winner and the quality, with its source.
    expect(screen.getByTestId('debate-verdict')).toHaveTextContent('Agent B');
    expect(screen.getByTestId('debate-verdict')).toHaveTextContent('4/5');
    expect(screen.getByTestId('debate-verdict')).toHaveTextContent('source : llm');
    // The run's own count (its exchanges) and the page's (its turns).
    expect(screen.getByTestId('debate-verdict')).toHaveTextContent(
      'Échanges écrits : 1 (2 tours)'
    );

    // A field the run does not have is told absent, never filled: no
    // speaker, no score per argument.
    expect(screen.getByTestId('debate-absences')).toHaveTextContent('Locuteurs : absents');
    expect(screen.queryByText('Socrate')).not.toBeInTheDocument();
    expect(screen.queryByText(/\/10/)).not.toBeInTheDocument();
    expect(screen.getAllByText(/score : absent/)).toHaveLength(2);
    expect(screen.queryByTestId('example-note')).not.toBeInTheDocument();

    // The same absence in the other two views.
    fireEvent.click(screen.getByRole('button', { name: 'Scores' }));
    expect(screen.getByTestId('score-absent')).toHaveTextContent('Scores par argument : absents');

    fireEvent.click(screen.getByRole('button', { name: 'Arbre' }));
    const nodes = document.querySelectorAll('.tree-node');
    expect(nodes).toHaveLength(2);
    nodes.forEach((node) => expect(node.getAttribute('title')).toBe('Score : absent'));
  });

  test('a failed run shows its named reason, and no example', async () => {
    global.fetch = makeFetch([FAILED]);
    renderArena();
    loadExampleThenAskFor(SUBJECT);

    const cause = await screen.findByTestId('debate-cause');
    expect(cause).toHaveTextContent(/pas été écrit/);
    expect(cause).toHaveTextContent('the run failed (RuntimeError)');

    // No example stands in for the debate that was not written — not even
    // the one that was on the screen when the run was asked for.
    expect(screen.queryByText('Socrate')).not.toBeInTheDocument();
    expect(screen.queryByTestId('example-note')).not.toBeInTheDocument();
    expect(screen.queryByTestId('debate-progress')).not.toBeInTheDocument();
  });

  test('a run that wrote no exchange says so, in the engine\'s words', async () => {
    global.fetch = makeFetch([
      {
        ...COMPLETED,
        debate: {
          status: 'not_written',
          cause: 'the debate phase completed but wrote no exchange',
          exchanges: [],
        },
      },
    ]);
    renderArena();
    loadExampleThenAskFor(SUBJECT);

    const cause = await screen.findByTestId('debate-cause');
    expect(cause).toHaveTextContent('the debate phase completed but wrote no exchange');
    expect(screen.queryByText('Socrate')).not.toBeInTheDocument();
  });

  test('a half the run left empty is told absent, never filled', async () => {
    global.fetch = makeFetch([
      {
        ...COMPLETED,
        debate: { ...WRITTEN, exchanges: [{ point: '', rebuttal: REBUTTAL }] },
      },
    ]);
    renderArena();
    askFor(SUBJECT);

    // The reply is drawn as it was written; the point it answers was not.
    expect(await screen.findByText(REBUTTAL)).toBeInTheDocument();
    expect(screen.getByText('texte : absent')).toBeInTheDocument();
    expect(screen.queryByText('undefined')).not.toBeInTheDocument();
    expect(screen.queryByText(/None/)).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Arbre' }));
    expect(screen.getByText('texte : absent')).toBeInTheDocument();
    expect(screen.getByText(REBUTTAL)).toBeInTheDocument();
  });

  test('a run that is no longer readable says so', async () => {
    global.fetch = jest.fn((url) => {
      if (url === '/api/debate/runs') {
        return answer({
          run_id: 'd1',
          status: 'queued',
          websocket: '/ws/analysis/d1',
          retention_seconds: 3600,
        }, 202);
      }
      return answer({ detail: 'Debate run not found' }, 404);
    });
    renderArena();
    askFor(SUBJECT);

    const gone = await screen.findByTestId('debate-gone');
    expect(gone).toHaveTextContent(/plus lisible/);
    expect(screen.queryByTestId('debate-progress')).not.toBeInTheDocument();
    expect(screen.queryByText('Socrate')).not.toBeInTheDocument();
  });

  test('a reload finds the debate again, and says the subject is no longer known', async () => {
    global.fetch = makeFetch([COMPLETED]);
    const first = renderArena();
    askFor(SUBJECT);
    await screen.findByTestId('debate-verdict');

    // The page is loaded again: the identifier is remembered, the debate is
    // found at the same address — and the subject is not, since the page
    // never keeps the text it asked with.
    first.unmount();
    renderArena();

    expect(await screen.findByText(POINT)).toBeInTheDocument();
    expect(screen.getByTestId('debate-subject')).toHaveTextContent('Sujet : absent');
    expect(screen.getByText(/n'est plus connu/)).toBeInTheDocument();
    expect(global.fetch.mock.calls.filter(call => call[0] === '/api/debate/runs')).toHaveLength(1);
  });
});
