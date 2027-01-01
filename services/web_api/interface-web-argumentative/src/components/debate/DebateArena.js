import React, { useEffect, useMemo, useState } from 'react';
import AgentPanel from './AgentPanel';
import ArgumentTree from './ArgumentTree';
import ScoreBoard from './ScoreBoard';
import DebateTimeline from './DebateTimeline';
import StrategyIndicator from './StrategyIndicator';
import {
  DEBATE_POLL_INTERVAL_MS,
  getDebateRun,
  getDemoDebate,
  startDebateRun,
} from '../../services/debateApi';
import useWebSocket from '../../services/useWebSocket';
import './DebateArena.css';

// #4339 — the debate is a run, as the readable report since #4319: the page
// asks for it, gets an identifier at once, then reads its state until the
// debate is written — or until the run names why it is not.
//
// The page draws what the run wrote. What the run did not write is told
// absent, never filled: the state names no speaker and no score per
// argument, so the page says so instead of drawing a number it does not have.
//
// The example leaves the automatic path: it is drawn only when its own button
// is pressed, and every view that shows it says it is an example.

// The identifier of the run, kept so that a page reloaded finds its debate
// again at the same address. The subject is never kept: the run holds the
// text in memory, and the page holds it only while it is on screen.
const DEBATE_RUN_KEY = 'epita:debate-run';

// The two roles the stored exchanges name: what one side defends, what the
// other answers. The engine's own words, in the page's language.
const ROLE_LABELS = {
  point: 'Point défendu',
  rebuttal: 'Réplique',
};

const storedRunId = () => {
  try {
    return window.localStorage.getItem(DEBATE_RUN_KEY);
  } catch {
    return null;
  }
};

const rememberRunId = (runId) => {
  try {
    window.localStorage.setItem(DEBATE_RUN_KEY, runId);
  } catch {
    // A refused storage costs the reprise after a reload, nothing more.
  }
};

const forgetRunId = () => {
  try {
    window.localStorage.removeItem(DEBATE_RUN_KEY);
  } catch {
    // Idem.
  }
};

// What the run wrote, mapped to the rounds, the links and the scores the
// page draws. Each exchange becomes two turns — the point, then the reply —
// and the reply answers the point it belongs to. A half the run left empty
// stays absent: the views say so, none of them writes a text for it.
const mapRunToArena = (payload, subject) => {
  const rounds = [];
  const attackGraph = [];
  const exchanges = payload.exchanges || [];

  exchanges.forEach((exchange, index) => {
    const pointId = `e${index}-point`;
    const rebuttalId = `e${index}-rebuttal`;
    rounds.push({
      round: rounds.length + 1,
      role: ROLE_LABELS.point,
      argument: {
        id: pointId,
        text: exchange.point || null,
        type: null,
        target: null,
        score: null,
        scheme: exchange.scheme || null,
        criticalQuestion: exchange.critical_question || null,
      },
    });
    rounds.push({
      round: rounds.length + 1,
      role: ROLE_LABELS.rebuttal,
      argument: {
        id: rebuttalId,
        text: exchange.rebuttal || null,
        type: null,
        target: null,
        score: null,
      },
    });
    attackGraph.push({ from: rebuttalId, to: pointId });
  });

  return {
    source: 'run',
    subject: subject || null,
    agents: [],
    rounds,
    attackGraph,
    // The count the run gives (its exchanges) and the count the page draws
    // (its turns): one exchange is two turns — a point and its reply.
    exchanges: exchanges.length,
    winner: payload.winner || null,
    quality: payload.quality,
    qualitySource: payload.quality_source || null,
    transcripts: payload.transcripts || 0,
  };
};

export default function DebateArena() {
  const [customText, setCustomText] = useState('');
  const [view, setView] = useState('timeline'); // timeline | tree | scores
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);

  // The example: drawn only behind its own button, and said to be an example.
  const [example, setExample] = useState(null);

  // The run: its identifier, its state, and the subject the page asked with.
  const [runId, setRunId] = useState(null);
  const [runState, setRunState] = useState(null);
  const [runGone, setRunGone] = useState(false);
  const [subject, setSubject] = useState(null);
  // Every event of the channel wakes the reading of the state.
  const [wake, setWake] = useState(0);

  const handleLoadDemo = () => {
    setExample(getDemoDebate());
    setError(null);
    setRunId(null);
    setRunState(null);
    setRunGone(false);
    setSubject(null);
    forgetRunId();
  };

  const handleAnalyze = async () => {
    const asked = customText.trim();
    if (!asked) return;
    setLoading(true);
    setError(null);
    // The example leaves the automatic path.
    setExample(null);
    setRunState(null);
    setRunGone(false);
    setSubject(asked);
    try {
      const accepted = await startDebateRun(asked);
      rememberRunId(accepted.run_id);
      setRunId(accepted.run_id);
      setRunState({
        run_id: accepted.run_id,
        status: accepted.status,
        phases_done: 0,
        phases_total: 0,
        debate: null,
        error: null,
      });
    } catch (e) {
      setError(e.message);
      setRunId(null);
    } finally {
      setLoading(false);
    }
  };

  // The run the page follows. After a reload, the page takes back the run it
  // had asked for: its result stays readable for the time the route stated.
  useEffect(() => {
    const remembered = storedRunId();
    if (remembered) {
      setRunId(remembered);
    }
  }, []);

  // The reading of the state: it starts again on each wake of the channel,
  // and repeats itself while the run goes on — the web relay does not relay
  // the WebSockets (#858), so the repetition is the floor, not the channel.
  useEffect(() => {
    if (!runId) return undefined;

    let cancelled = false;
    let timer = null;

    const read = async () => {
      try {
        const state = await getDebateRun(runId);
        if (cancelled) return;
        setRunState(state);
        if (state.status === 'completed' || state.status === 'failed') return;
        timer = setTimeout(read, DEBATE_POLL_INTERVAL_MS);
      } catch (err) {
        if (cancelled) return;
        if (err.status === 404) {
          // The reading time has passed: the page stops reading.
          setRunGone(true);
          forgetRunId();
          return;
        }
        // A failed read is passing: it is tried again, and it is said.
        setError("Erreur lors de la lecture de l'état du débat : " + err.message);
        timer = setTimeout(read, DEBATE_POLL_INTERVAL_MS);
      }
    };

    read();

    return () => {
      cancelled = true;
      if (timer) clearTimeout(timer);
    };
  }, [runId, wake]);

  // The channel: it carries names and states only, and serves to wake the
  // reading — the page does not trust it to learn the end.
  const { messages } = useWebSocket('analysis', runId, { autoReconnect: false });

  useEffect(() => {
    if (messages.length > 0) {
      setWake((w) => w + 1);
    }
  }, [messages]);

  // What is drawn: the example when its button was pressed, the run's own
  // exchanges otherwise.
  const debate = useMemo(() => {
    if (example) {
      return { ...example, source: 'example' };
    }
    const payload = runState && runState.debate;
    if (!payload || payload.status !== 'written') return null;
    return mapRunToArena(payload, subject);
  }, [example, runState, subject]);

  const runFinished = runState?.status === 'completed' || runState?.status === 'failed';
  const phasesDone = runState?.phases_done || 0;
  const phasesTotal = runState?.phases_total || 0;
  const debateWritten = Boolean(debate);
  const debateCause =
    (runState && runState.debate && runState.debate.cause) ||
    (runState && runState.error) ||
    'cause inconnue';

  return (
    <div className="debate-arena">
      <div className="arena-header">
        <h2>Arene de Debat</h2>
        <div className="arena-actions">
          <button onClick={handleLoadDemo} className="demo-btn" data-testid="load-example">
            Charger l'exemple
          </button>
        </div>
      </div>

      {/* Custom analysis input */}
      <div className="arena-input">
        <textarea
          aria-label="Sujet du débat"
          placeholder="Entrez un sujet de debat ou un texte argumentatif a analyser..."
          value={customText}
          onChange={e => setCustomText(e.target.value)}
        />
        <button onClick={handleAnalyze} disabled={loading || !customText.trim()}>
          {loading ? 'Demande...' : 'Lancer le debat'}
        </button>
      </div>

      {error && (
        <div className="arena-error" data-testid="debate-error">
          {error}
        </div>
      )}

      {/* The run: its progress, then its exchanges or the reason it wrote none */}
      {runId && (
        <div className="arena-run" data-testid="debate-run">
          {!runFinished && !runGone && (
            <div className="debate-progress" data-testid="debate-progress">
              <p>
                {phasesTotal > 0
                  ? `${phasesDone} / ${phasesTotal} phases`
                  : 'Débat commencé…'}
              </p>
              <p className="debate-run-id" data-testid="debate-run-id">
                Analyse {runId}
              </p>
            </div>
          )}

          {runGone && (
            <div className="arena-cause" data-testid="debate-gone">
              <h4>⏳ Ce débat n'est plus lisible</h4>
              <p>
                Le temps de lecture qui suivait sa fin est passé, ou le service
                a été relancé. Demandez-le de nouveau pour le refaire.
              </p>
            </div>
          )}

          {runFinished && !debateWritten && !runGone && (
            <div className="arena-cause" data-testid="debate-cause">
              <h4>⚠️ Le débat n'a pas été écrit</h4>
              <p>{debateCause}</p>
            </div>
          )}
        </div>
      )}

      {debate && (
        <>
          <div className="arena-topic">
            <h3 data-testid="debate-subject">
              {debate.source === 'example'
                ? debate.topic
                : debate.subject || 'Sujet : absent'}
            </h3>
            {debate.source === 'example' && (
              <p className="arena-note" data-testid="example-note">
                Exemple inventé : aucun débat n'a été fait. Ses agents, ses
                scores et ses tours ne viennent d'aucune analyse.
              </p>
            )}
            {debate.source === 'run' && !debate.subject && (
              <p className="arena-note">
                Le texte soumis n'est pas conservé par la page : après un
                rechargement, le sujet n'est plus connu.
              </p>
            )}
          </div>

          {debate.source === 'run' && (
            <>
              <div className="arena-absences" data-testid="debate-absences">
                <p>
                  Locuteurs : absents — le débat écrit des échanges (un point,
                  une réplique) sans nommer qui parle.
                </p>
                <p>Scores par argument : absents — le débat n'en a écrit aucun.</p>
              </div>
              <div className="arena-verdict" data-testid="debate-verdict">
                <p>
                  Vainqueur (mot du moteur) :{' '}
                  <strong>{debate.winner || 'non déclaré'}</strong>
                </p>
                <p>
                  Qualité du débat :{' '}
                  <strong>
                    {debate.quality != null ? `${debate.quality}/5` : 'non mesurée'}
                  </strong>
                  {debate.qualitySource ? ` (source : ${debate.qualitySource})` : ''}
                </p>
                <p>
                  Échanges écrits : {debate.exchanges} ({debate.rounds.length} tours)
                </p>
              </div>
            </>
          )}

          <AgentPanel agents={debate.agents} />
          <StrategyIndicator agents={debate.agents} rounds={debate.rounds} />

          {/* View Switcher */}
          <div className="view-tabs">
            {[
              { id: 'timeline', label: 'Chronologie' },
              { id: 'tree', label: 'Arbre' },
              { id: 'scores', label: 'Scores' },
            ].map(tab => (
              <button
                key={tab.id}
                className={`view-tab ${view === tab.id ? 'active' : ''}`}
                onClick={() => setView(tab.id)}
              >
                {tab.label}
              </button>
            ))}
          </div>

          <div className="arena-view">
            {debate.source === 'example' && (
              <p className="arena-note" data-testid="example-note-view">
                Exemple inventé : aucun débat n'a été fait.
              </p>
            )}
            {view === 'timeline' && (
              <DebateTimeline rounds={debate.rounds} agents={debate.agents} />
            )}
            {view === 'tree' && (
              <ArgumentTree rounds={debate.rounds} attackGraph={debate.attackGraph} />
            )}
            {view === 'scores' && (
              <ScoreBoard rounds={debate.rounds} agents={debate.agents} />
            )}
          </div>
        </>
      )}

      {!debate && !runId && !error && (
        <div className="arena-empty">
          <p>Chargez l'exemple ou lancez une analyse pour visualiser un debat.</p>
        </div>
      )}
    </div>
  );
}
