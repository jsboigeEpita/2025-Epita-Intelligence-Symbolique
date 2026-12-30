/**
 * API client for the debate page (#4339).
 *
 * The debate is a *run*, as the readable report since #4319: the request
 * answers at once with the identifier of the run, and the page reads the
 * state of that run until it knows what the debate wrote — or why it wrote
 * nothing. The page holds no connection open, and the run keeps the text in
 * memory only.
 */

const API_BASE_URL = process.env.REACT_APP_BACKEND_URL || '';

const defaultHeaders = { 'Content-Type': 'application/json' };

// The rhythm at which the page reads the state of a run that goes on. It is
// the floor: the web relay does not relay WebSockets (#858), so the page does
// not count on the channel to learn the end — it only wakes it.
export const DEBATE_POLL_INTERVAL_MS = 3000;

const request = async (url, options = {}) => {
  const response = await fetch(url, { headers: defaultHeaders, ...options });
  const json = await response.json().catch(() => ({}));
  return { ok: response.ok, status: response.status, json };
};

const failure = (json, status) => {
  const error = new Error(json.detail || `Erreur ${status}`);
  error.status = status;
  return error;
};

/**
 * First step: the debate is asked for, the answer is the identifier of the
 * run (`{ run_id, status, websocket, retention_seconds }`). The workflow is
 * the page's own; the request carries the subject of the debate and nothing
 * else.
 */
export const startDebateRun = async (text) => {
  const { ok, status, json } = await request(`${API_BASE_URL}/api/debate/runs`, {
    method: 'POST',
    body: JSON.stringify({ text }),
  });
  if (!ok) throw failure(json, status);
  return json;
};

/**
 * Second step: the state of the run, at the address of its identifier. The
 * route answers `{ run_id, status, phases_done, phases_total, debate, error,
 * … }`: `debate.status` is `written` (with the exchanges) or `not_written`
 * (with the named cause). A run this service does not know any more answers
 * 404 — its reading time has passed after its end, or the service was
 * restarted: the page cannot tell the two apart, so it says what it knows.
 * The error then carries `status`, so the page stops reading it instead of
 * trying again.
 */
export const getDebateRun = async (runId) => {
  const { ok, status, json } = await request(
    `${API_BASE_URL}/api/debate/runs/${encodeURIComponent(runId)}`,
    { method: 'GET' }
  );
  if (status === 404) {
    const gone = new Error(
      "Ce débat n'est plus lisible : le temps de lecture qui suivait sa fin est passé, ou le service a été relancé."
    );
    gone.status = 404;
    throw gone;
  }
  if (!ok) throw failure(json, status);
  return json;
};

/**
 * The example debate. It leaves the automatic path: it is drawn only when its
 * own button is pressed, and every view that shows it says it is an example.
 * It invents its agents, its scores and its rounds — the run invents nothing.
 */
export const getDemoDebate = () => ({
  topic: "Faut-il rendre le vote obligatoire en France ?",
  agents: [
    {
      id: 'agent-1',
      name: 'Socrate',
      personality: 'Dialecticien rigoureux',
      strategy: 'Questionnement socratique',
      totalScore: 7.8,
    },
    {
      id: 'agent-2',
      name: 'Aristote',
      personality: 'Pragmatique empirique',
      strategy: 'Argumentation par contre-exemple',
      totalScore: 7.2,
    },
  ],
  rounds: [
    {
      round: 1,
      agent: 'agent-1',
      argument: {
        id: 'arg-1',
        text: "Le vote obligatoire renforce la legitimite democratique car il garantit une representation exhaustive de la volonte populaire.",
        type: 'claim',
        score: 8.1,
        metrics: { clarity: 8, coherence: 9, relevance: 8, persuasion: 7, evidence: 8 },
      },
      timestamp: new Date(Date.now() - 300000).toISOString(),
    },
    {
      round: 2,
      agent: 'agent-2',
      argument: {
        id: 'arg-2',
        text: "Forcer le vote viole la liberte individuelle. Un vote contraint n'exprime pas une veritable conviction democratique.",
        type: 'attack',
        target: 'arg-1',
        score: 7.5,
        metrics: { clarity: 8, coherence: 7, relevance: 9, persuasion: 7, evidence: 6 },
      },
      timestamp: new Date(Date.now() - 240000).toISOString(),
    },
    {
      round: 3,
      agent: 'agent-1',
      argument: {
        id: 'arg-3',
        text: "La liberte inclut la responsabilite civique. Les pays avec vote obligatoire (Belgique, Australie) ont des taux de satisfaction democratique plus eleves.",
        type: 'rebuttal',
        target: 'arg-2',
        score: 8.4,
        metrics: { clarity: 9, coherence: 8, relevance: 8, persuasion: 8, evidence: 9 },
      },
      timestamp: new Date(Date.now() - 180000).toISOString(),
    },
    {
      round: 4,
      agent: 'agent-2',
      argument: {
        id: 'arg-4',
        text: "Correlation n'est pas causation. Ces pays different par bien d'autres facteurs institutionnels. Le vote blanc massif en Belgique montre les limites du systeme.",
        type: 'attack',
        target: 'arg-3',
        score: 7.9,
        metrics: { clarity: 7, coherence: 8, relevance: 8, persuasion: 8, evidence: 7 },
      },
      timestamp: new Date(Date.now() - 120000).toISOString(),
    },
  ],
  attackGraph: [
    { from: 'arg-2', to: 'arg-1' },
    { from: 'arg-3', to: 'arg-2' },
    { from: 'arg-4', to: 'arg-3' },
  ],
});
