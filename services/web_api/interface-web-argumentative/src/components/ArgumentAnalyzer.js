import React, { useEffect, useRef, useState } from 'react';
import { analyzeText, getReportRun, startReportRun, REPORT_POLL_INTERVAL_MS } from '../services/api';
import useWebSocket from '../services/useWebSocket';
import { useAppContext } from '../context/AppContext';
import ReportText from './ReportText';
// #4319 — l'identifiant de la course, gardé pour que la page rechargée
// retrouve son rapport à la même adresse. Le texte soumis, lui, n'est jamais
// écrit : il ne reste que dans la course, le temps qu'elle dure.
// #4347 — la garde est partagée : l'onglet « Spectacular » lit la même course.
import {
  forgetReportRunId as forgetRunId,
  formatRunDate,
  rememberReportRunId as rememberRunId,
  storedReportRunId as storedRunId,
} from '../services/reportRun';
import './ArgumentAnalyzer.css';

// Où en est la carte des arguments du rapport (#4265, item 360) : l'API la
// nomme `completed`, `degraded` ou `failed`, le rapport est écrit dans les trois
// cas — une lecture ratée coûte la carte, jamais le rapport.
const ARGUMENT_MAP_LABELS = {
  completed: 'lue',
  degraded: 'lue partiellement',
  failed: 'non lue'
};

const ArgumentAnalyzer = () => {
  const {
    analysisResult,
    setAnalysisResult,
    textInputs,
    updateTextInput,
    isLoading,
    setIsLoading,
  } = useAppContext();

  const [error, setError] = useState(null);
  // #4395 — la date de l'analyse classique est prise quand le résultat
  // arrive, et gardée avec lui : l'heure de la page bouge, celle du
  // résultat non.
  const [analysisDate, setAnalysisDate] = useState(null);
  // #4319 — le rapport lisible est une *course* : la page la demande, reçoit
  // son identifiant, puis relit son état jusqu'à ce qu'elle sache si le
  // rapport a été écrit, et pourquoi il ne l'a pas été s'il ne l'a pas été.
  const [runId, setRunId] = useState(null);
  const [runState, setRunState] = useState(null);
  // Le rapport n'est plus lisible : son temps de lecture est passé.
  const [runGone, setRunGone] = useState(false);
  // Chaque événement du canal réveille la lecture de l'état.
  const [wake, setWake] = useState(0);
  // #2526 : la route calcule la structure à chaque appel, et les sophismes sur
  // demande. Qualité globale, type d'argument, force et cohérence ne sont
  // calculés par rien : la vue ne les affiche plus.
  // #4265 (item 360) : le rapport lisible est une option, décochée par défaut
  // — les actes et la carte coûtent des appels modèle.
  const [options, setOptions] = useState({
    detect_fallacies: true,
    render_report: false
  });

  const textareaRef = useRef(null);
  const text = textInputs.analyzer;

  // Exemples d'arguments prédéfinis
  const examples = [
    {
      title: "Argument déductif valide",
      text: "Tous les chats sont des animaux. Félix est un chat. Donc Félix est un animal."
    },
    {
      title: "Argument avec sophisme (Ad Hominem)",
      text: "Cette théorie sur le climat est fausse parce que son auteur a été condamné pour fraude fiscale."
    },
    {
      title: "Argument inductif",
      text: "J'ai observé 100 corbeaux et ils étaient tous noirs. Donc tous les corbeaux sont probablement noirs."
    },
    {
      title: "Raisonnement circulaire",
      text: "Dieu existe parce que la Bible le dit, et la Bible est vraie parce qu'elle est la parole de Dieu."
    }
  ];

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (!text.trim()) return;

    setIsLoading(true);
    setError(null);

    try {
      if (options.render_report) {
        // Le rapport lisible : les trois actes et la carte, par la course des
        // rapports (#4319). La page ne tient pas la requête ouverte : elle
        // demande, reçoit l'identifiant, et relit l'état.
        setAnalysisResult(null);
        setRunState(null);
        setRunGone(false);
        const accepted = await startReportRun(text);
        rememberRunId(accepted.run_id);
        setRunId(accepted.run_id);
        setRunState({
          run_id: accepted.run_id,
          status: accepted.status,
          phases_done: 0,
          phases_total: 0,
          report: null,
          error: null,
        });
      } else {
        setRunId(null);
        setRunState(null);
        setRunGone(false);
        forgetRunId();
        const result = await analyzeText(text, options);
        // La date est prise ici, une fois pour toutes (#4395).
        setAnalysisDate(new Date());
        setAnalysisResult(result);
      }
    } catch (err) {
      setError('Erreur lors de l\'analyse : ' + err.message);
      setAnalysisResult(null);
      setRunState(null);
    } finally {
      setIsLoading(false);
    }
  };

  const loadExample = (example) => {
    updateTextInput('analyzer', example.text);
    setAnalysisResult(null);
    setAnalysisDate(null);
    setRunId(null);
    setRunState(null);
    setRunGone(false);
    forgetRunId();
    setError(null);
  };

  const clearAll = () => {
    updateTextInput('analyzer', '');
    setAnalysisResult(null);
    setAnalysisDate(null);
    setRunId(null);
    setRunState(null);
    setRunGone(false);
    forgetRunId();
    setError(null);
  };

  // #4319 — la course que la page suit. Au rechargement, la page reprend la
  // course qu'elle avait demandée : le résultat reste lisible après la fin,
  // pendant le temps annoncé par la route.
  useEffect(() => {
    const remembered = storedRunId();
    if (remembered) {
      setRunId(remembered);
    }
  }, []);

  // La lecture de l'état : elle recommence sur chaque réveil du canal, et
  // se répète seule tant que la course va — le relais web ne relaie pas les
  // WebSockets (#858), donc la répétition est le plancher, pas le canal.
  useEffect(() => {
    if (!runId) return undefined;

    let cancelled = false;
    let timer = null;

    const read = async () => {
      try {
        const state = await getReportRun(runId);
        if (cancelled) return;
        setRunState(state);
        if (state.status === 'completed' || state.status === 'failed') return;
        timer = setTimeout(read, REPORT_POLL_INTERVAL_MS);
      } catch (err) {
        if (cancelled) return;
        if (err.status === 404) {
          // Le temps de lecture est passé : la page cesse de relire.
          setRunGone(true);
          forgetRunId();
          return;
        }
        // Une lecture ratée est passagère : on réessaie, et on le dit.
        setError("Erreur lors de la lecture de l'état du rapport : " + err.message);
        timer = setTimeout(read, REPORT_POLL_INTERVAL_MS);
      }
    };

    read();

    return () => {
      cancelled = true;
      if (timer) clearTimeout(timer);
    };
  }, [runId, wake]);

  // Le canal : il ne porte que des noms et des états, et ne sert qu'à
  // réveiller la lecture — la page ne s'y fie pas pour apprendre la fin.
  const { messages } = useWebSocket('analysis', runId, { autoReconnect: false });

  useEffect(() => {
    if (messages.length > 0) {
      setWake((w) => w + 1);
    }
  }, [messages]);

  // L'état lu sur la course : le rapport écrit, ou la cause nommée de son
  // absence.
  const report = runState?.report || null;
  const reportWritten = report?.status === 'written' && Boolean(report.text);
  const reportCause = report?.cause || runState?.error || 'cause inconnue';
  const runFinished = runState?.status === 'completed' || runState?.status === 'failed';
  const phasesDone = runState?.phases_done || 0;
  const phasesTotal = runState?.phases_total || 0;

  // La confiance du détecteur, sur les classes de couleur `severity-*` du CSS.
  const getConfidenceColor = (confidence) => {
    if (confidence >= 0.8) return 'high';
    if (confidence >= 0.5) return 'medium';
    return 'low';
  };

  return (
    <div className="argument-analyzer">
      <div className="analyzer-header">
        <h2>🔍 Analyseur d'Arguments</h2>
        <p>
          Entrez votre texte argumentatif : l'analyse en extrait la structure
          (prémisses et conclusion) et, si l'option est cochée, en détecte les sophismes.
          Le « Rapport lisible » écrit en plus les trois actes et la carte des arguments.
        </p>
      </div>

      {/* Exemples prédéfinis */}
      <div className="examples-section">
        <h3>📝 Exemples prédéfinis</h3>
        <div className="examples-grid">
          {examples.map((example, index) => (
            <button
              key={index}
              className="example-button"
              onClick={() => loadExample(example)}
              disabled={isLoading}
            >
              <strong>{example.title}</strong>
              <span>{example.text.substring(0, 80)}...</span>
            </button>
          ))}
        </div>
      </div>

      {/* Formulaire d'analyse */}
      <form onSubmit={handleSubmit} className="analyzer-form">
        <div className="form-group">
          <label htmlFor="argument-text" className="form-label">
            Texte à analyser
          </label>
          <textarea
            ref={textareaRef}
            id="argument-text"
            className="form-textarea"
            value={text}
            onChange={(e) => updateTextInput('analyzer', e.target.value)}
            placeholder="Entrez votre argument ici..."
            rows={6}
            required
          />
          <div className="textarea-stats">
            <span>Caractères: {text.length}</span>
            <span>Mots: {text.trim() ? text.trim().split(/\s+/).length : 0}</span>
          </div>
        </div>

        {/* Options d'analyse */}
        <div className="options-section">
          <h4>Options d'analyse</h4>
          <div className="options-grid">
            <label className="option-item">
              <input
                type="checkbox"
                checked={options.detect_fallacies}
                onChange={(e) => setOptions({
                  ...options,
                  detect_fallacies: e.target.checked
                })}
              />
              <span>Détecter les sophismes</span>
            </label>
            <label className="option-item">
              <input
                type="checkbox"
                data-testid="render-report-option"
                checked={options.render_report}
                onChange={(e) => setOptions({
                  ...options,
                  render_report: e.target.checked
                })}
              />
              <span>Rapport lisible : les trois actes et la carte des arguments</span>
            </label>
          </div>
        </div>

        {/* Boutons d'action */}
        <div className="form-actions">
          <button
            type="submit"
            className="btn btn-primary btn-lg"
            disabled={isLoading || !text.trim()}
          >
            {isLoading ? (
              <>
                <span className="loading-spinner"></span>
                Analyse en cours...
              </>
            ) : (
              <>
                🔍 Analyser l'argument
              </>
            )}
          </button>
          <button
            type="button"
            className="btn btn-secondary"
            onClick={clearAll}
            disabled={isLoading}
          >
            🗑️ Effacer tout
          </button>
        </div>
      </form>

      {/* Erreur */}
      {error && (
        <div className="error-message">
          <div className="error-icon">⚠️</div>
          <div className="error-content">
            <h4>Erreur d'analyse</h4>
            <p>{error}</p>
          </div>
        </div>
      )}

      {/* Rapport lisible (#4265, item 360 ; en deux temps depuis #4319) :
          la course, son progrès, puis les trois actes et la carte. */}
      {runId && (
        <div className="analysis-results report-results" data-testid="analyzer-report">
          <div className="results-header">
            <h3>📖 Rapport lisible</h3>
            <div className="analysis-metadata">
              {/* #4395 — la date est celle de la course, pas celle de la page. */}
              {formatRunDate(runState) && (
                <span data-testid="report-date">📅 {formatRunDate(runState)}</span>
              )}
            </div>
          </div>

          {!runFinished && !runGone && (
            <div className="report-progress" data-testid="report-progress">
              <p>
                {phasesTotal > 0
                  ? `${phasesDone} / ${phasesTotal} phases`
                  : 'Analyse commencée…'}
              </p>
              <p className="report-run-id" data-testid="report-run-id">
                Analyse {runId}
              </p>
            </div>
          )}

          {runGone && (
            <div className="report-cause" data-testid="report-gone">
              <h4>⏳ Ce rapport n'est plus lisible</h4>
              <p>
                Le temps de lecture qui suivait sa fin est passé, ou le service
                a été relancé. Demandez-le de nouveau pour le refaire.
              </p>
            </div>
          )}

          {runFinished && (reportWritten ? (
            <>
              <ReportText text={report.text} />
              {report.argument_map_status && (
                <p className="report-map-status" data-testid="report-map-status">
                  Carte des arguments :{' '}
                  {ARGUMENT_MAP_LABELS[report.argument_map_status] || report.argument_map_status}
                  {report.argument_map_cause ? ` (${report.argument_map_cause})` : ''}
                </p>
              )}
            </>
          ) : (
            <div className="report-cause" data-testid="report-cause">
              <h4>⚠️ Le rapport n'a pas été écrit</h4>
              <p>{reportCause}</p>
            </div>
          ))}
        </div>
      )}

      {/* Résultats d'analyse */}
      {analysisResult && (
        <div className="analysis-results" data-testid="analyzer-results">
          <div className="results-header">
            <h3>📊 Résultats de l'analyse</h3>
            <div className="analysis-metadata">
              <span>⏱️ {analysisResult.processing_time?.toFixed(3)}s</span>
              {/* #4395 — la date est prise quand le résultat arrive ; un
                  re-rendu ne la bouge pas. */}
              {analysisDate && (
                <span data-testid="analysis-date">📅 {analysisDate.toLocaleString()}</span>
              )}
            </div>
          </div>

          {/* Métriques principales */}
          <div className="metrics-grid">
            <div className="metric-card">
              <div className="metric-icon">⚠️</div>
              <div className="metric-content">
                <h4>Sophismes détectés</h4>
                <div className="metric-value">
                  {analysisResult.fallacies ? analysisResult.fallacy_count : 'non recherchés'}
                </div>
              </div>
            </div>

            <div className="metric-card">
              <div className="metric-icon">🏗️</div>
              <div className="metric-content">
                <h4>Prémisses</h4>
                <div className="metric-value">
                  {analysisResult.argument_structure?.premises?.length ?? 'N/A'}
                </div>
              </div>
            </div>
          </div>

          {/* Sophismes détectés */}
          {analysisResult.fallacies && analysisResult.fallacies.length > 0 && (
            <div className="fallacies-section">
              <h4>⚠️ Sophismes détectés</h4>
              <div className="fallacies-list">
                {analysisResult.fallacies.map((fallacy, index) => (
                  <div key={index} className={`fallacy-item severity-${getConfidenceColor(fallacy.confidence)}`}>
                    <div className="fallacy-header">
                      <h5>{fallacy.name}</h5>
                      <span className="severity-badge">
                        Confiance : {(fallacy.confidence * 100).toFixed(0)}%
                      </span>
                    </div>
                    {fallacy.family && <p className="fallacy-family">{fallacy.family}</p>}
                    {fallacy.description && <p className="fallacy-description">{fallacy.description}</p>}
                    {fallacy.explanation && (
                      <div className="fallacy-explanation">
                        <strong>Explication:</strong> {fallacy.explanation}
                      </div>
                    )}
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Structure argumentative */}
          {analysisResult.argument_structure && (
            <div className="structure-section">
              <h4>🏗️ Structure argumentative</h4>

              {analysisResult.argument_structure.premises && analysisResult.argument_structure.premises.length > 0 && (
                <div className="premises-section">
                  <h5>📝 Prémisses identifiées</h5>
                  <ol className="premises-list">
                    {analysisResult.argument_structure.premises.map((premise, index) => (
                      <li key={index} className="premise-item">
                        {premise}
                      </li>
                    ))}
                  </ol>
                </div>
              )}
              
              {analysisResult.argument_structure.conclusion && (
                <div className="conclusion-section">
                  <h5>🎯 Conclusion</h5>
                  <div className="conclusion-text">
                    {analysisResult.argument_structure.conclusion}
                  </div>
                </div>
              )}
            </div>
          )}

          {/* Recommandations */}
          {analysisResult.suggestions && analysisResult.suggestions.length > 0 && (
            <div className="suggestions-section">
              <h4>💡 Recommandations</h4>
              <ul className="suggestions-list">
                {analysisResult.suggestions.map((suggestion, index) => (
                  <li key={index} className="suggestion-item">
                    {suggestion}
                  </li>
                ))}
              </ul>
            </div>
          )}

          {/* Actions sur les résultats */}
          <div className="results-actions">
            <button 
              className="btn btn-secondary"
              onClick={() => {
                const resultsText = JSON.stringify(analysisResult, null, 2);
                navigator.clipboard.writeText(resultsText);
              }}
            >
              📋 Copier les résultats
            </button>
            <button 
              className="btn btn-secondary"
              onClick={() => {
                const blob = new Blob([JSON.stringify(analysisResult, null, 2)],
                  { type: 'application/json' });
                const url = URL.createObjectURL(blob);
                const a = document.createElement('a');
                a.href = url;
                a.download = `analyse-argument-${Date.now()}.json`;
                a.click();
                URL.revokeObjectURL(url);
              }}
            >
              💾 Télécharger
            </button>
          </div>
        </div>
      )}
    </div>
  );
};

export default ArgumentAnalyzer; 