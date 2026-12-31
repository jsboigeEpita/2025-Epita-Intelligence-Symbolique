import React from 'react';
import { render, screen, within } from '@testing-library/react';
import DungGraph, { DUNG_FIELDS, buildGraph } from './DungGraph';

// #4349 — the attack graph draws the run's « Dung » section.
//
// The component used to draw an invented graph (eight arguments named a1…a8,
// three « extensions » to switch between) and no page drew it. It is now fed
// by the section the route answers: the attacks, the arguments that stand,
// the ones an attack sets aside, the ones the graph does not settle.
//
// The texts are invented (a village market) and name nobody.

const MARKET = 'Le marché du samedi devrait rester ouvert jusqu’à midi et demi.';
const ROAD = 'La rue du marché devrait devenir piétonne.';
const PARKING = 'La place doit garder ses places de stationnement.';
const BAKERY = 'La boulangerie ouvre déjà à six heures.';

const SENTENCE =
  '2 des 3 arguments du graphe restent debout ; 1 est écarté par une attaque.';

const field = (key, kind, value) => ({ key, label: key, kind, value });

// A section where everything the graph can say is said: one attack, two
// arguments standing, one set aside.
const FULL = [
  field('attaques', 'items', [{ Attaque: PARKING, Cible: MARKET }]),
  field('bilan', 'text', SENTENCE),
  field('debout', 'items', [ROAD, PARKING]),
  field('écartés', 'items', [MARKET]),
];

// The node that shows an argument, by its words.
const nodeShowing = (text) =>
  screen
    .getAllByTestId('dung-node')
    .find((node) => within(node).queryByText(text) !== null);

// The state the node gives its argument.
const stateOf = (text) =>
  within(nodeShowing(text)).getByTestId('dung-node-state').textContent;

// The words of every node, in the order the page draws them.
const wordsOfNodes = () =>
  screen
    .getAllByTestId('dung-node')
    .map((node) => node.querySelector('.dung-node-text').textContent);

describe('DungGraph — le graphe dessine ce que la course a écrit', () => {
  test('chaque argument est dessiné une fois, avec son état', () => {
    render(<DungGraph fields={FULL} />);
    expect(screen.getAllByTestId('dung-node')).toHaveLength(3);
    expect(stateOf(ROAD)).toBe('reste debout');
    expect(stateOf(PARKING)).toBe('reste debout');
    expect(stateOf(MARKET)).toBe('écarté par une attaque');
  });

  test('qui attaque qui est dit sur les deux arguments', () => {
    render(<DungGraph fields={FULL} />);
    expect(
      within(nodeShowing(PARKING)).getByTestId('dung-relation')
    ).toHaveTextContent(`attaque « ${MARKET} »`);
    expect(
      within(nodeShowing(MARKET)).getByTestId('dung-relation')
    ).toHaveTextContent(`est attaqué par « ${PARKING} »`);
    // An argument nobody attacks, and that attacks nobody, has no relation.
    expect(
      within(nodeShowing(ROAD)).queryByTestId('dung-relation')
    ).not.toBeInTheDocument();
  });

  test('une attaque réciproque est dite dans les deux sens', () => {
    render(
      <DungGraph
        fields={[
          field('attaques', 'items', [
            { Attaque: ROAD, Cible: BAKERY },
            { Attaque: BAKERY, Cible: ROAD },
          ]),
          field('en_suspens', 'items', [ROAD, BAKERY]),
        ]}
      />
    );
    const relations = (text) =>
      within(nodeShowing(text))
        .getAllByTestId('dung-relation')
        .map((relation) => relation.textContent);
    expect(relations(ROAD)).toEqual([
      `attaque « ${BAKERY} »`,
      `est attaqué par « ${BAKERY} »`,
    ]);
    expect(relations(BAKERY)).toEqual([
      `attaque « ${ROAD} »`,
      `est attaqué par « ${ROAD} »`,
    ]);
  });

  test('la phrase du graphe est dessinée', () => {
    render(<DungGraph fields={FULL} />);
    expect(screen.getByTestId('dung-bilan')).toHaveTextContent(SENTENCE);
  });

  test('ceux qui restent debout viennent en premier', () => {
    render(<DungGraph fields={FULL} />);
    expect(wordsOfNodes()).toEqual([ROAD, PARKING, MARKET]);
  });

  test('un argument que le graphe ne tranche pas le dit', () => {
    render(
      <DungGraph
        fields={[
          field('attaques', 'items', [
            { Attaque: ROAD, Cible: BAKERY },
            { Attaque: BAKERY, Cible: ROAD },
          ]),
          field('en_suspens', 'items', [ROAD, BAKERY]),
        ]}
      />
    );
    expect(stateOf(ROAD)).toBe(
      'en suspens — le graphe ne tranche pas le désaccord'
    );
    expect(stateOf(BAKERY)).toBe(
      'en suspens — le graphe ne tranche pas le désaccord'
    );
  });

  test('un argument vu dans une attaque seulement est dit sans verdict', () => {
    // The graph's sentence counts the arguments it labelled; an endpoint of
    // an attack it did not label is drawn, and is not given a verdict.
    render(
      <DungGraph
        fields={[
          field('attaques', 'items', [{ Attaque: BAKERY, Cible: PARKING }]),
          field('debout', 'items', [PARKING]),
        ]}
      />
    );
    expect(stateOf(BAKERY)).toBe('sans verdict du graphe');
    expect(stateOf(PARKING)).toBe('reste debout');
  });

  test('la même attaque écrite deux fois n’est dite qu’une fois', () => {
    const { nodes } = buildGraph([
      field('attaques', 'items', [
        { Attaque: PARKING, Cible: MARKET },
        { Attaque: PARKING, Cible: MARKET },
      ]),
    ]);
    expect(nodes).toHaveLength(2);
    expect(nodes[0].attacks).toEqual([MARKET]);
    expect(nodes[1].attackedBy).toEqual([PARKING]);
  });

  test('une attaque dont un bout manque n’invente pas d’argument', () => {
    const { nodes } = buildGraph([
      field('attaques', 'items', [
        { Attaque: PARKING },
        { Cible: MARKET },
        { Attaque: PARKING, Cible: '' },
        null,
        'un texte qui n’est pas une attaque',
      ]),
    ]);
    expect(nodes).toEqual([]);
  });

  test('la vue nomme les champs qu’elle dessine : les autres restent à la page', () => {
    // The page draws the common way every field the view does not name, so a
    // field the view does not know is never lost — and none is drawn twice.
    expect(DUNG_FIELDS).toEqual(['attaques', 'bilan', 'debout', 'écartés', 'en_suspens']);
  });

  test('MUTATION — rien n’est inventé : une section vide ne dessine pas de graphe', () => {
    const { container } = render(<DungGraph fields={[]} />);
    expect(container).toBeEmptyDOMElement();
    // Give the old component no data and it drew eight invented arguments.
    expect(screen.queryByTestId('dung-node')).not.toBeInTheDocument();
    expect(screen.queryByTestId('dung-graph')).not.toBeInTheDocument();
  });
});
