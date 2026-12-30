/**
 * API client for the « Spectacular » tab (#4347).
 *
 * The tab draws a *run*: the report run the analysis page started (#4319).
 * The request is a plain read — `GET /api/spectacular/runs/{id}` — so the tab
 * never starts a run of its own and never spends a paid call: it reads the
 * state the run is building, at the address of the run's identifier.
 *
 * The route answers the **closed list** of the fields each section may send:
 * nothing else leaves. What the run was given does not come back.
 */

const API_BASE_URL = process.env.REACT_APP_BACKEND_URL || '';

const defaultHeaders = { 'Content-Type': 'application/json' };

// The rhythm at which the tab reads the state of a run that goes on. It is the
// floor: the web relay does not relay WebSockets (#858), so the tab does not
// count on the channel to learn the end — it only wakes it.
export const SPECTACULAR_POLL_INTERVAL_MS = 3000;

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
 * The state of the run, at the address of its identifier. The route answers
 * `{ run_id, status, phases_done, phases_total, sections, error, … }`, where
 * each section says what it holds (`written`, `empty`, `phase_not_run` or
 * `failed`) and carries the fields of the closed list.
 *
 * A run this service does not know any more answers 404 — its reading time
 * has passed after its end, or the service was restarted: the tab cannot tell
 * the two apart, so it says what it knows. The error then carries `status`, so
 * the tab stops reading it instead of trying again.
 */
export const getSpectacularRun = async (runId) => {
  const { ok, status, json } = await request(
    `${API_BASE_URL}/api/spectacular/runs/${encodeURIComponent(runId)}`,
    { method: 'GET' }
  );
  if (status === 404) {
    const gone = new Error(
      "Cette analyse n'est plus lisible : le temps de lecture qui suivait sa fin est passé, ou le service a été relancé."
    );
    gone.status = 404;
    throw gone;
  }
  if (!ok) throw failure(json, status);
  return json;
};
