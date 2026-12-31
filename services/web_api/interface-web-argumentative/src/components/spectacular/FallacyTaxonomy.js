import React from 'react';
import { Item, fieldItems } from './specParts';
import './FallacyTaxonomy.css';

// #4349 — the descent by family, drawn from what the run found.
//
// The component used to draw an invented taxonomy: eight families in English
// (Ad Hominem, Straw Man…), seventeen types, six of them flagged « detected »
// with a severity. None of it came from a run, and no page drew it.
//
// It now reads the « Sophismes » section of the run (#4350): the fallacies
// the descent found, each with the family and the type it gave it. It groups
// them family by family, type by type — the descent the analysis made — and
// shows, under each type, the passage, the argument it was placed on, the
// justification and the confidence. Nothing is invented: a family the run
// did not name is not drawn, and a detection whose family or type is missing
// says so instead of taking a place in a tree that was never walked.

// What the page calls a detection whose family, or type, the run left empty.
export const NO_FAMILY = 'Famille non précisée';
export const NO_TYPE = 'Type non précisé';

// The fields of the section this view draws: the others are drawn the
// common way, so a field the view does not know is never lost.
export const TAXONOMY_FIELDS = ['sophismes'];

// The plural of the nouns the page counts.
const PLURAL = { sophisme: 'sophismes', famille: 'familles', fois: 'fois' };

const counted = (n, noun) => (n === 1 ? `1 ${noun}` : `${n} ${PLURAL[noun]}`);

// A detection's own words — never an empty string for a name.
const named = (value, fallback) =>
  typeof value === 'string' && value.trim() !== '' ? value : fallback;

/**
 * The detections of the section, grouped the way the descent went: family,
 * then type.
 *
 * The order is the run's own — the first time a family, or a type, appears.
 */
export function byFamily(items) {
  const families = [];
  items.forEach((item) => {
    if (!item || typeof item !== 'object') return;
    const familyName = named(item.Famille, NO_FAMILY);
    const typeName = named(item.Type, NO_TYPE);
    let family = families.find((entry) => entry.name === familyName);
    if (!family) {
      family = { name: familyName, count: 0, types: [] };
      families.push(family);
    }
    let type = family.types.find((entry) => entry.name === typeName);
    if (!type) {
      type = { name: typeName, detections: [] };
      family.types.push(type);
    }
    type.detections.push(item);
    family.count += 1;
  });
  return families;
}

// The parts of a detection that are not its headings: the family and the
// type are drawn above it, as the place it took in the descent.
function withoutHeadings(item) {
  const rest = {};
  Object.entries(item).forEach(([label, value]) => {
    if (label !== 'Famille' && label !== 'Type') rest[label] = value;
  });
  return rest;
}

/**
 * FallacyTaxonomy — the fallacies the run found, family by family and type
 * by type. Fed by the fields of the « Sophismes » section of the run.
 */
export default function FallacyTaxonomy({ fields }) {
  const families = byFamily(fieldItems(fields, 'sophismes'));
  // A section that holds nothing draws nothing here: the section itself says
  // which cause applies (the phase did not run, failed, or found nothing).
  if (families.length === 0) return null;

  const total = families.reduce((sum, family) => sum + family.count, 0);
  const summary = `${counted(total, 'sophisme')} repéré${total === 1 ? '' : 's'}, dans ${counted(
    families.length,
    'famille'
  )}`;

  return (
    <div className="taxonomy" data-testid="fallacy-taxonomy">
      <p className="taxonomy-summary" data-testid="taxonomy-summary">
        {summary}
      </p>
      {families.map((family) => (
        <section
          key={family.name}
          className="taxonomy-family"
          data-testid="taxonomy-family"
        >
          <h4 className="taxonomy-family-name">
            {family.name}
            {family.count > 0 && ' '}
            <span className="taxonomy-count">{counted(family.count, 'sophisme')}</span>
          </h4>
          {family.types.map((type) => (
            <div key={type.name} className="taxonomy-type" data-testid="taxonomy-type">
              <h5 className="taxonomy-type-name">
                {type.name}
                {type.detections.length > 1 && ' '}
                {type.detections.length > 1 && (
                  <span className="taxonomy-count">
                    {counted(type.detections.length, 'fois')}
                  </span>
                )}
              </h5>
              <ul className="taxonomy-detections">
                {type.detections.map((item, index) => (
                  <li key={index} className="spec-item" data-testid="taxonomy-detection">
                    <Item item={withoutHeadings(item)} />
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </section>
      ))}
    </div>
  );
}
