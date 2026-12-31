import React from 'react';
import { render, screen, within } from '@testing-library/react';
import FallacyTaxonomy, { NO_FAMILY, NO_TYPE, TAXONOMY_FIELDS, byFamily } from './FallacyTaxonomy';

// #4349 — the descent by family draws the run's « Sophismes » section.
//
// The component used to draw an invented taxonomy (eight families in
// English, seventeen types, six of them flagged « detected ») and no page
// drew it. It is now fed by the section the route answers: the fallacies the
// descent found, each with its family, its type, and why.
//
// The texts are invented (a village school) and name nobody.

const CANTEEN = 'La cantine devrait servir un repas chaud tous les jours.';
const YARD = 'La cour devrait rester ouverte le mercredi.';
const PASSAGE = 'tous les jours';
const WHY = "L'exemple ne pèse ni le coût, ni les jours de fête.";

const detection = (overrides = {}) => ({
  Type: 'Simplification abusive',
  Famille: 'Insuffisance',
  Passage: PASSAGE,
  Cible: CANTEEN,
  Justification: WHY,
  Confiance: 0.6,
  ...overrides,
});

const field = (value) => ({ key: 'sophismes', label: 'Sophismes repérés', kind: 'items', value });

// A run that found two fallacies, in two types of the same family.
const SAME_FAMILY = [
  detection(),
  detection({
    Type: 'Pente glissante',
    Passage: 'le mercredi',
    Cible: YARD,
    Justification: "L'exemple ne dit pas ce qui suivrait.",
  }),
];

// The detection that shows a passage.
const detectionShowing = (passage) =>
  screen
    .getAllByTestId('taxonomy-detection')
    .find((entry) => within(entry).queryByText(passage) !== null);

// What a detection says about a part, under its label.
const partValue = (entry, label) => {
  const row = Array.from(entry.querySelectorAll('.spec-part')).find(
    (candidate) => candidate.querySelector('.spec-part-label').textContent === label
  );
  return row ? row.querySelector('.spec-part-value').textContent : null;
};

const hasLabel = (entry, label) =>
  Array.from(entry.querySelectorAll('.spec-part-label')).some(
    (candidate) => candidate.textContent === label
  );

describe('FallacyTaxonomy — la descente dessine ce que la course a trouvé', () => {
  test('les sophismes sont rangés par famille, puis par type', () => {
    render(<FallacyTaxonomy fields={[field(SAME_FAMILY)]} />);
    const families = screen.getAllByTestId('taxonomy-family');
    expect(families).toHaveLength(1);
    expect(families[0]).toHaveTextContent('Insuffisance');
    const types = within(families[0]).getAllByTestId('taxonomy-type');
    expect(types.map((type) => type.querySelector('h5').textContent)).toEqual([
      'Simplification abusive',
      'Pente glissante',
    ]);
  });

  test('sous chaque type, le passage, la cible, la justification et la confiance', () => {
    render(<FallacyTaxonomy fields={[field(SAME_FAMILY)]} />);
    const first = detectionShowing(PASSAGE);
    expect(partValue(first, 'Passage')).toBe(PASSAGE);
    expect(partValue(first, 'Cible')).toBe(CANTEEN);
    expect(partValue(first, 'Justification')).toBe(WHY);
    // A mark keeps its decimals, with the French decimal comma (#4350).
    expect(partValue(first, 'Confiance')).toBe('0,6');
  });

  test('la famille et le type sont des titres : ils ne se répètent pas dans la détection', () => {
    render(<FallacyTaxonomy fields={[field(SAME_FAMILY)]} />);
    const first = detectionShowing(PASSAGE);
    expect(hasLabel(first, 'Famille')).toBe(false);
    expect(hasLabel(first, 'Type')).toBe(false);
  });

  test('deux familles sont dessinées dans l’ordre de la course', () => {
    render(
      <FallacyTaxonomy
        fields={[
          field([
            detection({ Famille: 'Évasion' }),
            detection(),
            detection({ Famille: 'Évasion', Type: 'Homme de paille', Passage: 'repas chaud' }),
          ]),
        ]}
      />
    );
    const families = screen.getAllByTestId('taxonomy-family');
    expect(families.map((family) => family.querySelector('h4').textContent)).toEqual([
      'Évasion 2 sophismes',
      'Insuffisance 1 sophisme',
    ]);
  });

  test('la phrase du haut compte les sophismes et les familles', () => {
    render(<FallacyTaxonomy fields={[field(SAME_FAMILY)]} />);
    expect(screen.getByTestId('taxonomy-summary')).toHaveTextContent(
      '2 sophismes repérés, dans 1 famille'
    );
  });

  test('un seul sophisme s’accorde au singulier', () => {
    render(<FallacyTaxonomy fields={[field([detection()])]} />);
    expect(screen.getByTestId('taxonomy-summary')).toHaveTextContent(
      '1 sophisme repéré, dans 1 famille'
    );
  });

  test('un type vu deux fois dit combien de fois', () => {
    render(
      <FallacyTaxonomy
        fields={[field([detection(), detection({ Passage: 'un repas chaud' })])]}
      />
    );
    const type = screen.getByTestId('taxonomy-type');
    expect(type).toHaveTextContent('2 fois');
    expect(within(type).getAllByTestId('taxonomy-detection')).toHaveLength(2);
  });

  test('un type vu une seule fois ne dit pas « 1 fois »', () => {
    render(<FallacyTaxonomy fields={[field([detection()])]} />);
    expect(screen.getByTestId('taxonomy-type')).not.toHaveTextContent('fois');
  });

  test('un sophisme sans famille, ou sans type, le dit au lieu de se ranger', () => {
    render(
      <FallacyTaxonomy
        fields={[
          field([
            detection({ Famille: '' }),
            detection({ Famille: '', Type: null, Passage: 'le mercredi' }),
          ]),
        ]}
      />
    );
    const families = screen.getAllByTestId('taxonomy-family');
    expect(families.map((family) => family.querySelector('h4').textContent)).toEqual([
      `${NO_FAMILY} 2 sophismes`,
    ]);
    const types = within(families[0]).getAllByTestId('taxonomy-type');
    expect(types.map((type) => type.querySelector('h5').textContent)).toEqual([
      'Simplification abusive',
      NO_TYPE,
    ]);
  });

  test('une partie sans valeur n’est pas dessinée', () => {
    render(<FallacyTaxonomy fields={[field([detection({ Justification: null, Confiance: null })])]} />);
    const only = screen.getByTestId('taxonomy-detection');
    expect(within(only).queryByText('null')).not.toBeInTheDocument();
    expect(hasLabel(only, 'Justification')).toBe(false);
    expect(hasLabel(only, 'Confiance')).toBe(false);
    expect(partValue(only, 'Passage')).toBe(PASSAGE);
  });

  test('une partie que la vue ne connaît pas est dessinée quand même', () => {
    // The route names the parts; a part it would add is shown, not dropped.
    render(<FallacyTaxonomy fields={[field([detection({ Gravité: 'sévère' })])]} />);
    expect(partValue(screen.getByTestId('taxonomy-detection'), 'Gravité')).toBe('sévère');
  });

  test('le rangement ne garde que des détections', () => {
    expect(byFamily([null, 'un texte', detection()])).toHaveLength(1);
  });

  test('une section vide ne dessine rien : c’est la section qui dit pourquoi', () => {
    const { container } = render(<FallacyTaxonomy fields={[]} />);
    expect(container).toBeEmptyDOMElement();
    const bare = render(<FallacyTaxonomy fields={[field([])]} />);
    expect(bare.container).toBeEmptyDOMElement();
  });

  test('la vue dessine le champ des sophismes, et lui seul', () => {
    expect(TAXONOMY_FIELDS).toEqual(['sophismes']);
  });

  test('MUTATION — rien n’est inventé : sans section, aucune famille n’apparaît', () => {
    const { container } = render(<FallacyTaxonomy fields={[]} />);
    expect(container).toBeEmptyDOMElement();
    // Give the old component no data and it drew eight invented families.
    expect(screen.queryByText('Ad Hominem')).not.toBeInTheDocument();
    expect(screen.queryByText('Straw Man')).not.toBeInTheDocument();
    expect(screen.queryByTestId('fallacy-taxonomy')).not.toBeInTheDocument();
  });
});
