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
