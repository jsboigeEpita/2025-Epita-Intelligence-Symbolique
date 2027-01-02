/**
 * The identifier of the report run, shared by the pages that read it (#4347).
 *
 * The analysis page starts the run and keeps its identifier in the browser;
 * the « Spectacular » tab reads the same identifier, so that both draw the
 * same run — one run, one paid call, one address. The text the run was given
 * is never kept: it stays in the run, in memory, for the time the run lasts.
 */

export const REPORT_RUN_KEY = 'epita:report-run';

export const storedReportRunId = () => {
  try {
    return window.localStorage.getItem(REPORT_RUN_KEY);
  } catch {
    return null;
  }
};

export const rememberReportRunId = (runId) => {
  try {
    window.localStorage.setItem(REPORT_RUN_KEY, runId);
  } catch {
    // A refused storage costs the reprise after a reload, nothing more.
  }
};

export const forgetReportRunId = () => {
  try {
    window.localStorage.removeItem(REPORT_RUN_KEY);
  } catch {
    // Idem.
  }
};

/**
 * The date of the run itself (#4395).
 *
 * The page used to write the clock of the moment it was drawn under the
 * report's title: the same run, read twice from two browsers, showed two
 * dates. A date under a title says when the thing under it was made.
 *
 * The run's own dates are `completed_at` — the moment the report was
 * finished — and, while it goes on, `started_at`. The API's clock is UTC and
 * it writes those stamps without a timezone; a string without one is read as
 * local time, which would move the date by the reader's offset. The zone is
 * therefore added when it is missing.
 *
 * @param {object|null} state the run's state, as the route reads it
 * @returns {Date|null} the date of the run, or null when it carries none
 */
export const runDate = (state) => {
  if (!state) return null;
  const raw = state.completed_at || state.started_at || null;
  if (!raw) return null;
  const value = String(raw);
  const hasZone = /(Z|[+-]\d{2}:?\d{2})$/.test(value);
  const date = new Date(hasZone ? value : `${value}Z`);
  return Number.isNaN(date.getTime()) ? null : date;
};

/**
 * The date of the run, written in the reader's locale.
 *
 * @param {object|null} state the run's state
 * @returns {string|null} the date, or null when the run carries none
 */
export const formatRunDate = (state) => {
  const date = runDate(state);
  return date ? date.toLocaleString() : null;
};
