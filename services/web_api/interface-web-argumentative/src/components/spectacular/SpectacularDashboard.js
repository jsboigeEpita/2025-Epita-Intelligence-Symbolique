import React, { useEffect, useState } from 'react';
import './SpectacularDashboard.css';
import {
  getSpectacularRun,
  SPECTACULAR_POLL_INTERVAL_MS,
} from '../../services/spectacularApi';
import { EXAMPLE_SPECTACULAR } from '../../services/spectacularExample';
import {
  forgetReportRunId,
  storedReportRunId,
} from '../../services/reportRun';
import ReportText from '../ReportText';
import DungGraph, { DUNG_FIELDS } from './DungGraph';
import FallacyTaxonomy, { TAXONOMY_FIELDS } from './FallacyTaxonomy';
import JtmsBeliefTree, { SET_ASIDE_FIELDS } from './JtmsBeliefTree';
import { Item, shown } from './specParts';

// #4347 — the tab draws the run the visitor asked for on the analysis page
// (#4319): the same identifier, kept by the browser, read at the run's own
// address. **No second run, no new paid call**: the tab reads, it does not
// start.
//
// The tab draws what the run wrote, section by section. What the run did not
// write is told absent, never filled: each section says which cause applies
// — the phase did not run, it failed, or it ran and found nothing. A zero
// never stands for an absence.
//
// The example leaves the automatic path: it is drawn only when its own button
// is pressed, and every view that shows it says it is an example. The button
// takes the tab's place, as on the debate page: the run leaves the tab, and
// the run the browser remembers is drawn again when the tab is opened again.
// Asking for a run removes the example.
//
// The page is in French, and it shows no identifier of the machinery: a
// passage is shown by its words.
//
// Two sections draw a view of their own (#4349), from the same fields: the
// attack graph — each argument once, with its state and whom it attacks —
// and the descent by family, which groups the fallacies the run found. Both
// used to be components no page drew, fed by invented data.
//
// A third draws one since queue row 411 of #4349: the arguments our analysis
// set aside — with their author named, since the text does not retract
// itself — why, what falls with them, and what rests on what. It used to be
// an explorer of the network's beliefs, fed by invented data.

// What each state of a section is said, in French.
// #4374 — « course » was our calque of the English *run*: in French a visitor
// reads a race. The visitor's word is « analyse ».
const SECTION_STATUS_LABELS = {
  written: 'Écrit par cette analyse',
  empty: "La phase a tourné et n'a rien trouvé",
  phase_not_run: "Cette étape n'a pas été faite dans cette analyse",
  failed: "Cette phase n'a pas abouti",
};

// #4374 — the sections that are off the page until their cause is repaired.
// « Arguments acceptés ensemble » says how many sets were tried, how many
// hold, and that these sets say nothing of the text: #4370 names the cause —
// the one set that was meant to say something is never formed. Until #4370 is
// repaired, the section is not drawn. Its reader and its trip-wire stay in the
// code and in the tests — #4370's fix puts the section back.
const SECTIONS_OFF_THE_PAGE = ['ensembles'];

// A field of the closed list, drawn the way its kind asks.
function Field({ field }) {
  const value = field.value;
  if (field.kind === 'items') {
    const items = Array.isArray(value) ? value : [value];
    return (
      <div className="spec-field">
        <div className="spec-field-label">{field.label}</div>
        <ul className="spec-items">
          {items.map((item, index) => (
            <li key={index} className="spec-item">
              <Item item={item} />
            </li>
          ))}
        </ul>
      </div>
    );
  }
  // The three acts are the report's own Markdown (#4347): the tab draws them
  // the way the report page draws them — the same reader, one rendering.
  const isAct = field.key.startsWith('acte_');
  return (
    <div className="spec-field">
      <div className="spec-field-label">{field.label}</div>
      {isAct ? (
        <div className="spec-field-value spec-act">
          <ReportText text={String(value)} />
        </div>
      ) : (
        <div className="spec-field-value">{shown(value)}</div>
      )}
    </div>
  );
}

// The sections that draw a view of their own instead of the list of their
// fields (#4349): the attack graph, the descent by family, and the arguments
// set aside. Each view says which fields it draws — the others are drawn the
// common way, so a field the view does not know is never lost.
const SECTION_VIEWS = {
  dung: { View: DungGraph, fields: DUNG_FIELDS },
  sophismes: { View: FallacyTaxonomy, fields: TAXONOMY_FIELDS },
  retraits: { View: JtmsBeliefTree, fields: SET_ASIDE_FIELDS },
};

// A section of the tab: its name, what it holds, and — when it holds nothing
// — which of the three causes applies.
function Section({ section }) {
  const label = SECTION_STATUS_LABELS[section.status] || section.status;
  const view = SECTION_VIEWS[section.key];
  const View = view ? view.View : null;
  const rest = view
    ? section.fields.filter((field) => !view.fields.includes(field.key))
    : section.fields;
  return (
    <div className="spec-section" data-testid={`section-${section.key}`}>
      <div className="spec-section-header">
        <span className="spec-section-title">{section.title}</span>
        <span className={`spec-section-status ${section.status}`} data-testid={`status-${section.key}`}>
          {label}
        </span>
      </div>
      {section.cause && (
        <div className="spec-section-cause" data-testid={`cause-${section.key}`}>
          {section.cause}
        </div>
      )}
      <div className="spec-section-body">
        {View && <View fields={section.fields} />}
        {rest.map((field) => (
          <Field key={field.key} field={field} />
        ))}
      </div>
    </div>
  );
}

export default function SpectacularDashboard() {
  // The run: its identifier (kept by the browser by the analysis page), its
  // state, and the fact that it is no longer readable.
  const [runId, setRunId] = useState(null);
  const [state, setState] = useState(null);
  const [gone, setGone] = useState(false);
  const [error, setError] = useState(null);

  // The example: drawn only behind its own button.
  const [exampleAsked, setExampleAsked] = useState(false);

  // The run the analysis page started. After a reload, the tab takes back the
  // run it had asked for: its result stays readable for the time the route
  // stated.
  useEffect(() => {
    const remembered = storedReportRunId();
    if (remembered) setRunId(remembered);
  }, []);

  // A run asked for elsewhere (the analysis page) takes the tab's place: the
  // example leaves, and the new run is drawn.
  useEffect(() => {
    const onStorage = (event) => {
      if (event.key !== 'epita:report-run') return;
      const remembered = storedReportRunId();
      setRunId(remembered);
      setState(null);
      setGone(false);
      setExampleAsked(false);
    };
    window.addEventListener('storage', onStorage);
    return () => window.removeEventListener('storage', onStorage);
  }, []);

  // The reading of the state: it repeats itself while the run goes on — the
  // web relay does not relay the WebSockets (#858), so the repetition is the
  // floor, not the channel.
  useEffect(() => {
    if (!runId) return undefined;

    let cancelled = false;
    let timer = null;

    const read = async () => {
      try {
        const answer = await getSpectacularRun(runId);
        if (cancelled) return;
        setState(answer);
        setError(null);
        if (answer.status === 'completed' || answer.status === 'failed') return;
        timer = setTimeout(read, SPECTACULAR_POLL_INTERVAL_MS);
      } catch (err) {
        if (cancelled) return;
        if (err.status === 404) {
          // The reading time has passed: the tab stops reading.
          setGone(true);
          forgetReportRunId();
          return;
        }
        // A failed read is passing: it is tried again, and it is said.
        setError("Erreur lors de la lecture de l'analyse : " + err.message);
        timer = setTimeout(read, SPECTACULAR_POLL_INTERVAL_MS);
      }
    };

    read();

    return () => {
      cancelled = true;
      if (timer) clearTimeout(timer);
    };
  }, [runId]);

  // The example takes the tab's place, as on the debate page (#4339): the run
  // leaves the tab, and the notices that belonged to it leave with it. The run
  // is **not** forgotten — its identifier is the analysis page's — so it is
  // drawn again when the tab is opened again, or when a run is asked for.
  const loadExample = () => {
    setExampleAsked(true);
    setRunId(null);
    setState(null);
    setGone(false);
    setError(null);
  };

  // What is drawn: the run when there is one, the example when its button was
  // pressed, nothing otherwise.
  const drawn = state || (exampleAsked && !runId ? EXAMPLE_SPECTACULAR : null);
  const isExample = drawn === EXAMPLE_SPECTACULAR;
  const finished = state && (state.status === 'completed' || state.status === 'failed');
  const phasesDone = state?.phases_done || 0;
  const phasesTotal = state?.phases_total || 0;

  return (
    <div className="spec-dashboard">
      <div className="spec-header">
        <div>
          <h2>Analyse détaillée</h2>
          {isExample && (
            <span className="spec-example-badge" data-testid="example-badge">
              Exemple inventé
            </span>
          )}
        </div>
        <div className="spec-actions">
          <button
            onClick={loadExample}
            className="spec-example-button"
            data-testid="load-example"
          >
            Charger l'exemple
          </button>
        </div>
      </div>

      {isExample && (
        <p className="spec-note" data-testid="example-note">
          Exemple inventé : aucune analyse n'a été faite. Ce que vous voyez
          n'a été écrit par aucune analyse.
        </p>
      )}

      {error && (
        <div className="spec-error" data-testid="spectacular-error">
          {error}
        </div>
      )}

      {!drawn && !runId && (
        <div className="spec-empty" data-testid="spectacular-no-run">
          <p>
            Aucune analyse n'a été demandée. Lancez une analyse depuis l'onglet
            « Analyseur » : cette page dessinera l'analyse qu'elle a demandée.
          </p>
        </div>
      )}

      {runId && !gone && (!state || !finished) && (
        <div className="spec-progress" data-testid="spectacular-progress">
          <p>
            {phasesTotal > 0
              ? `Analyse en cours : ${phasesDone} / ${phasesTotal} phases`
              : 'Analyse en cours…'}
          </p>
        </div>
      )}

      {gone && (
        <div className="spec-cause" data-testid="spectacular-gone">
          <h4>⏳ Cette analyse n'est plus lisible</h4>
          <p>
            Le temps de lecture qui suivait sa fin est passé, ou le service a
            été relancé. Demandez l'analyse de nouveau pour la refaire.
          </p>
        </div>
      )}

      {state && state.status === 'failed' && (
        <div className="spec-cause" data-testid="spectacular-failed">
          <h4>⚠️ L'analyse n'a pas abouti</h4>
          <p>{state.error || "L'analyse a échoué sans nommer sa cause."}</p>
        </div>
      )}

      {drawn && (
        <div className="spec-sections" data-testid="spectacular-sections">
          {drawn.sections
            .filter((section) => !SECTIONS_OFF_THE_PAGE.includes(section.key))
            .map((section) => (
              <Section key={section.key} section={section} />
            ))}
        </div>
      )}
    </div>
  );
}
