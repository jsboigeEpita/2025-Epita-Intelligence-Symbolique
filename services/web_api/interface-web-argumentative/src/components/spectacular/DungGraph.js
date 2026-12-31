import React from 'react';
import { fieldItems, fieldTexts, fieldValue } from './specParts';
import './DungGraph.css';

// #4349 — the attack graph of the run, drawn by what the run holds.
//
// The component used to draw an invented graph: eight arguments named a1…a8,
// four attacks, three « extensions » one could switch between. None of it came
// from a run, its names were the machinery's, and no page drew it.
//
// It now reads the « Dung » section of the run (#4350) — the sentence that
// counts, the arguments that stand, the ones an attack sets aside, the ones
// the graph does not settle, and the attacks themselves — and draws each
// argument **once**, by its words: its state, whom it attacks, by whom it is
// attacked. Nothing is invented: an argument the section does not name by its
// words is not drawn, and a verdict the graph did not give is said missing.

// What the page calls the state of an argument, in the words of the sentence
// the section already writes (``_dung_bilan``).
export const STATE_LABELS = {
  debout: 'reste debout',
  écarté: 'écarté par une attaque',
  en_suspens: 'en suspens — le graphe ne tranche pas le désaccord',
  sans_verdict: 'sans verdict du graphe',
};

// The fields of the section this view draws: the others are drawn the
// common way, so a field the view does not know is never lost.
export const DUNG_FIELDS = [
  'attaques',
  'bilan',
  'debout',
  'écartés',
  'en_suspens',
];

// The fields of the section that name an argument's state, in the order the
// page draws them: the standing ones first.
const STATE_FIELDS = [
  ['debout', 'debout'],
  ['écartés', 'écarté'],
  ['en_suspens', 'en_suspens'],
];

// An argument's words — never an empty string, never another type.
const words = (value) =>
  typeof value === 'string' && value.trim() !== '' ? value : null;

/**
 * What the section holds, as a graph: one node per argument, by its words.
 *
 * The section names an argument by its text, never by an identifier, so the
 * text is what makes two mentions the same argument. An argument that
 * appears in an attack only — the sentence's count does not include it — is
 * drawn with no verdict, and says so.
 */
export function buildGraph(fields) {
  const nodes = [];
  const byText = new Map();
  const nodeOf = (text, state) => {
    if (!byText.has(text)) {
      const node = { text, state, attacks: [], attackedBy: [] };
      byText.set(text, node);
      nodes.push(node);
    }
    return byText.get(text);
  };
  STATE_FIELDS.forEach(([key, state]) => {
    fieldTexts(fields, key).forEach((text) => nodeOf(text, state));
  });
  fieldItems(fields, 'attaques').forEach((edge) => {
    if (!edge || typeof edge !== 'object') return;
    const source = words(edge.Attaque);
    const target = words(edge.Cible);
    // An attack needs both of its ends: one that lacks an end names no
    // attack, and gives no argument a place in the graph.
    if (!source || !target) return;
    const from = nodeOf(source, 'sans_verdict');
    const to = nodeOf(target, 'sans_verdict');
    if (!from.attacks.includes(to.text)) from.attacks.push(to.text);
    if (!to.attackedBy.includes(from.text)) to.attackedBy.push(from.text);
  });
  const bilan = fieldValue(fields, 'bilan');
  return {
    bilan: typeof bilan === 'string' && bilan.trim() !== '' ? bilan : null,
    nodes,
  };
}

const quoted = (text) => `« ${text} »`;

/**
 * DungGraph — who attacks whom, and who is left standing, argument by
 * argument. Fed by the fields of the « Dung » section of the run.
 */
export default function DungGraph({ fields }) {
  const { bilan, nodes } = buildGraph(fields);
  // A section that holds nothing draws nothing here: the section itself says
  // which cause applies (the phase did not run, failed, or found nothing).
  if (!bilan && nodes.length === 0) return null;

  return (
    <div className="dung-graph" data-testid="dung-graph">
      {bilan && (
        <p className="dung-bilan" data-testid="dung-bilan">
          {bilan}
        </p>
      )}
      <ul className="dung-nodes">
        {nodes.map((node) => {
          const relations = [
            ...node.attacks.map((text) => ({
              key: `attack:${text}`,
              text: `attaque ${quoted(text)}`,
            })),
            ...node.attackedBy.map((text) => ({
              key: `attacked-by:${text}`,
              text: `est attaqué par ${quoted(text)}`,
            })),
          ];
          return (
            <li
              key={node.text}
              className={`dung-node dung-node-${node.state}`}
              data-testid="dung-node"
            >
              <div className="dung-node-line">
                <span
                  className={`dung-node-state dung-state-${node.state}`}
                  data-testid="dung-node-state"
                >
                  {STATE_LABELS[node.state]}
                </span>
                <span className="dung-node-text">{node.text}</span>
              </div>
              {relations.length > 0 && (
                <ul className="dung-relations">
                  {relations.map((relation) => (
                    <li
                      key={relation.key}
                      className="dung-relation"
                      data-testid="dung-relation"
                    >
                      {relation.text}
                    </li>
                  ))}
                </ul>
              )}
            </li>
          );
        })}
      </ul>
    </div>
  );
}
