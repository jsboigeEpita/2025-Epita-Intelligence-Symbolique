import React from 'react';
import { Item, fieldItems, fieldValue } from './specParts';
import './JtmsBeliefTree.css';

// #4349 (queue row 411) — the arguments our analysis set aside, and what
// rests on what, drawn by what the run holds.
//
// The component used to be an explorer of the network's beliefs: a tree of
// « root », « retracted » and « source » badges over invented names, fed by
// no run, drawn by no page. On the panel's recorded states the network holds
// 26 to 43 beliefs a document, and none of them is something to read.
//
// It now reads the « Arguments mis de côté » section (#4349) and draws what a
// visitor can read there: the argument that was set aside — **by our own
// fallacy search**, which the sentence and the badge both say, because the
// text never retracts itself — why (the family the detector retained, its
// justification, the counter-argument that answers it), and what falls with
// it (the truth: on the recorded states, nothing else does). Then what
// rests on what: withdraw this argument, and those lose their only support.
//
// Nothing is invented: an argument is shown by its words, a part the run did
// not write is not drawn, and a part this view does not know is drawn the
// common way — never lost.

// The fields of the section this view draws: the others are drawn the
// common way, so a field the view does not know is never lost.
export const SET_ASIDE_FIELDS = ['bilan', 'retraits', 'appuis'];

// What the page calls the author of a withdrawal. It is the sentence's own
// wording (the route's ``_set_aside_bilan``): one word for one author.
export const SET_ASIDE_BY = 'mis de côté par la recherche de sophismes';

// The parts of a set-aside argument this view places itself, with the order
// it places them in: why first, then our answer, then what falls.
const SET_ASIDE_PARTS = ['Type', 'Famille', 'Justification', 'Contre-argument', 'Tombe avec lui'];

// The parts of a support this view reads to write its sentence.
const SUPPORT_ARGUMENT = 'Argument';
const SUPPORT_LOSES = 'Perdrait son appui';
const SUPPORT_REST = 'Le reste';

// A passage — never an empty string, never another type.
const words = (value) =>
  typeof value === 'string' && value.trim() !== '' ? value : null;

const present = (value) =>
  value !== null && value !== undefined && value !== '' &&
  !(Array.isArray(value) && value.length === 0);

/**
 * The section's holdings, as the view draws them.
 *
 * An item is kept only when it names its argument by its words: the section
 * names nothing by an identifier, so an item without words is not an
 * argument, and it is not drawn. The parts the view does not place are kept
 * apart (`rest`), to be drawn the common way.
 */
export function buildSetAside(fields) {
  const item = (entry) => {
    if (!entry || typeof entry !== 'object') return null;
    const text = words(entry[SUPPORT_ARGUMENT]);
    if (!text) return null;
    return { text, entry };
  };
  return {
    bilan: words(fieldValue(fields, 'bilan')),
    setAside: fieldItems(fields, 'retraits').map(item).filter(Boolean),
    supports: fieldItems(fields, 'appuis').map(item).filter(Boolean),
  };
}

const unknownParts = (entry, known) =>
  Object.entries(entry).filter(
    ([label, value]) => !known.includes(label) && present(value)
  );

const list = (value) => (Array.isArray(value) ? value : [value]);

// The part that names arguments: the page sets their words between guillemets.
const SET_ASIDE_FALLS = 'Tombe avec lui';

// What a part of a set-aside argument holds. A list is drawn one passage a
// line — two answers, two arguments that fall: never glued in one line.
function PartValue({ label, value }) {
  if (!Array.isArray(value)) return <Item item={value} />;
  const quoted = label === SET_ASIDE_FALLS;
  return (
    <span className="set-aside-part-values">
      {value.map((entry, index) => (
        <span key={index} className="set-aside-part-value">
          {quoted ? `« ${entry} »` : entry}
        </span>
      ))}
    </span>
  );
}

// An argument set aside: who did it, its words, why, and what falls with it.
function SetAside({ text, entry }) {
  const parts = SET_ASIDE_PARTS.filter((label) => present(entry[label])).map(
    (label) => [label, entry[label]]
  );
  const rest = unknownParts(entry, [SUPPORT_ARGUMENT, ...SET_ASIDE_PARTS]);
  return (
    <li className="set-aside-item" data-testid="set-aside-item">
      <div className="set-aside-line">
        <span className="set-aside-state" data-testid="set-aside-state">
          {SET_ASIDE_BY}
        </span>
        <span className="set-aside-text">{text}</span>
      </div>
      {(parts.length > 0 || rest.length > 0) && (
        <ul className="set-aside-parts">
          {parts.map(([label, value]) => (
            <li key={label} className="set-aside-part" data-testid="set-aside-part">
              <span className="set-aside-part-label">{label} :</span>{' '}
              <PartValue label={label} value={value} />
            </li>
          ))}
          {rest.length > 0 && (
            <li className="set-aside-part" data-testid="set-aside-rest">
              <Item item={Object.fromEntries(rest)} />
            </li>
          )}
        </ul>
      )}
    </li>
  );
}

// What rests on what, as one sentence: « Si l'on retirait « X », « Y »
// perdrait aussi son appui ; le reste tient ». The arguments' words are set
// between guillemets: they end with a period of their own, and two passages
// are never glued in one line.
//
// #4374 — the sentence said « il perdrait son appui : » before the argument
// it speaks of: the pronoun stood where the argument was not yet named, so it
// had no one to name. The pronoun is gone; the argument that names the
// subject comes first. The verb agrees with the number of arguments that
// fall (#4386: the falling argument is named before the verb, so the visitor
// never waits for the subject).
function Support({ entry }) {
  const falls = list(entry[SUPPORT_LOSES]).filter((value) => words(value));
  const rest = words(entry[SUPPORT_REST]);
  const others = unknownParts(entry, [SUPPORT_ARGUMENT, SUPPORT_LOSES, SUPPORT_REST]);
  return (
    <li className="set-aside-support" data-testid="set-aside-support">
      <span className="set-aside-support-lead">Si l&apos;on retirait</span>{' '}
      <span className="set-aside-support-premise">
        « {entry[SUPPORT_ARGUMENT]} »
      </span>
      {falls.length > 0 && (
        <>
          {', '}
          <span className="set-aside-support-values">
            {falls.map((fall, index) => (
              <span key={index} className="set-aside-support-value">
                {index > 0 ? ', ' : ''}« {fall} »
              </span>
            ))}
          </span>{' '}
          <span className="set-aside-support-lead">
            {falls.length > 1
              ? 'perdraient aussi leur appui'
              : 'perdrait aussi son appui'}
          </span>
        </>
      )}
      {rest && (
        <>
          {' ; '}
          <span className="set-aside-support-lead">le reste</span> {rest}
        </>
      )}
      {others.length > 0 && <Item item={Object.fromEntries(others)} />}
    </li>
  );
}

/**
 * JtmsBeliefTree — the arguments our analysis set aside, why, what falls with
 * them, and what rests on what. Fed by the fields of the « Arguments mis de
 * côté » section of the run. The name is the file's history: what it draws is
 * no longer a tree of beliefs.
 */
export default function JtmsBeliefTree({ fields }) {
  const { bilan, setAside, supports } = buildSetAside(fields);
  // A section that holds nothing draws nothing here: the section itself says
  // which cause applies (the phase did not run, failed, or found nothing).
  if (!bilan && setAside.length === 0 && supports.length === 0) return null;

  return (
    <div className="set-aside" data-testid="set-aside">
      {bilan && (
        <p className="set-aside-bilan" data-testid="set-aside-bilan">
          {bilan}
        </p>
      )}
      {setAside.length > 0 && (
        <ul className="set-aside-list">
          {setAside.map((entry, index) => (
            <SetAside
              key={`${index}:${entry.text}`}
              text={entry.text}
              entry={entry.entry}
            />
          ))}
        </ul>
      )}
      {supports.length > 0 && (
        <div className="set-aside-supports">
          <div className="set-aside-supports-title">Ce qui repose sur quoi</div>
          <ul className="set-aside-support-list">
            {supports.map((entry, index) => (
              <Support key={`${index}:${entry.text}`} entry={entry.entry} />
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
