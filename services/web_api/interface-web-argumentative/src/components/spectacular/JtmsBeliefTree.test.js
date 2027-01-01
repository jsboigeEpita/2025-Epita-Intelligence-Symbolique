import React from 'react';
import { render, screen, within } from '@testing-library/react';
import JtmsBeliefTree, { SET_ASIDE_BY, SET_ASIDE_FIELDS, buildSetAside } from './JtmsBeliefTree';

// #4349 (queue row 411) — the view draws the run's « Arguments mis de côté »
// section.
//
// The component used to be an explorer of the network's beliefs: a tree of
// « root », « retracted » and « source » badges over invented names, fed by
// no run. It is now fed by the section the route answers: the argument our
// fallacy search set aside, why, what falls with it, and what rests on what.
//
// What it must never do is let the text look like the author of a
// withdrawal: the recorded states say the author is our own search, 9 of 9.
//
// The texts are invented (a village market) and name nobody.

const MARKET = 'Le marché du samedi devrait rester ouvert jusqu’à midi et demi.';
const ROAD = 'La rue du marché devrait devenir piétonne.';
const PARKING = 'La place doit garder ses places de stationnement.';
const BAKERY = 'La boulangerie ouvre déjà à six heures.';

const SENTENCE =
  '1 argument a été mis de côté par la recherche de sophismes. L’analyse n’a enregistré aucun autre argument qui tombe avec lui.';

const ANSWER = 'La boulangerie ferme à midi : l’heure d’ouverture ne prouve rien.';

const field = (key, kind, value) => ({ key, label: key, kind, value });

// A section where everything the view can say is said: one argument set
// aside, with its family, our justification and our answer; one support.
const FULL = [
  field('bilan', 'text', SENTENCE),
  field('retraits', 'items', [
    {
      Argument: MARKET,
      Type: 'Appel à la tradition',
      Famille: 'Insuffisance',
      Justification: 'L’heure de midi et demi n’est justifiée par rien.',
      'Contre-argument': ANSWER,
    },
  ]),
  field('appuis', 'items', [
    {
      Argument: ROAD,
      'Perdrait son appui': [PARKING, BAKERY],
      'Le reste': 'tient',
    },
  ]),
];

// The item that shows an argument, by its words.
const itemShowing = (text) =>
  screen
    .getAllByTestId('set-aside-item')
    .find((item) => within(item).queryByText(text) !== null);

// What the parts of a set-aside argument say, by their name.
const partsOf = (item) =>
  Object.fromEntries(
    within(item)
      .getAllByTestId('set-aside-part')
      .map((part) => [
        part.querySelector('.set-aside-part-label').textContent,
        part.textContent,
      ])
  );

describe('JtmsBeliefTree — ce que l’analyse a mis de côté, dit par ses mots', () => {
  test('la phrase du compte est dessinée, et elle dit qui a mis de côté', () => {
    render(<JtmsBeliefTree fields={FULL} />);
    expect(screen.getByTestId('set-aside-bilan')).toHaveTextContent(SENTENCE);
    expect(screen.getByTestId('set-aside-bilan')).toHaveTextContent(
      'mis de côté par la recherche de sophismes'
    );
  });

  test('l’argument est dessiné une fois, par ses mots, avec son auteur', () => {
    render(<JtmsBeliefTree fields={FULL} />);
    const items = screen.getAllByTestId('set-aside-item');
    expect(items).toHaveLength(1);
    expect(items[0].querySelector('.set-aside-text').textContent).toBe(MARKET);
    expect(within(items[0]).getByTestId('set-aside-state').textContent).toBe(
      SET_ASIDE_BY
    );
    expect(SET_ASIDE_BY).toBe('mis de côté par la recherche de sophismes');
  });

  test('le pourquoi est notre famille, notre justification et notre réponse', () => {
    render(<JtmsBeliefTree fields={FULL} />);
    expect(partsOf(itemShowing(MARKET))).toEqual({
      'Type :': `Type : Appel à la tradition`,
      'Famille :': `Famille : Insuffisance`,
      'Justification :': `Justification : L’heure de midi et demi n’est justifiée par rien.`,
      'Contre-argument :': `Contre-argument : ${ANSWER}`,
    });
  });

  test('rien ne tombe : la partie n’est pas dessinée, la phrase le dit', () => {
    render(<JtmsBeliefTree fields={FULL} />);
    expect(partsOf(itemShowing(MARKET))).not.toHaveProperty('Tombe avec lui :');
    expect(screen.getByTestId('set-aside-bilan')).toHaveTextContent(
      'aucun autre argument qui tombe avec lui'
    );
  });

  test('un argument qui tombe avec lui est nommé, par ses mots', () => {
    render(
      <JtmsBeliefTree
        fields={[
          field('retraits', 'items', [
            { Argument: MARKET, 'Tombe avec lui': [PARKING] },
          ]),
        ]}
      />
    );
    expect(partsOf(itemShowing(MARKET))['Tombe avec lui :']).toBe(
      `Tombe avec lui : « ${PARKING} »`
    );
  });

  test('deux arguments qui tombent sont dits chacun, jamais collés', () => {
    render(
      <JtmsBeliefTree
        fields={[
          field('retraits', 'items', [
            { Argument: MARKET, 'Tombe avec lui': [PARKING, BAKERY] },
          ]),
        ]}
      />
    );
    const lines = within(itemShowing(MARKET))
      .getAllByTestId('set-aside-part')
      .find((part) => part.textContent.startsWith('Tombe avec lui'));
    const passages = Array.from(lines.querySelectorAll('.set-aside-part-value')).map(
      (passage) => passage.textContent
    );
    expect(passages).toEqual([`« ${PARKING} »`, `« ${BAKERY} »`]);
  });

  test('plusieurs réponses à un argument sont toutes dessinées', () => {
    render(
      <JtmsBeliefTree
        fields={[
          field('retraits', 'items', [
            { Argument: MARKET, 'Contre-argument': [ANSWER, 'Une seconde réponse.'] },
          ]),
        ]}
      />
    );
    const answers = within(itemShowing(MARKET)).getAllByText(
      /réponse|boulangerie/i
    );
    expect(answers).toHaveLength(2);
  });

  test('ce qui repose sur quoi est dit en une phrase, les mots entre guillemets', () => {
    render(<JtmsBeliefTree fields={FULL} />);
    const support = screen.getByTestId('set-aside-support');
    expect(support.textContent).toBe(
      `Si l'on retirait « ${ROAD} », « ${PARKING} », « ${BAKERY} » perdraient aussi leur appui ; le reste tient`
    );
  });

  test('MUTATION — deux passages ne sont jamais collés : une virgule les sépare', () => {
    render(<JtmsBeliefTree fields={FULL} />);
    expect(screen.getByTestId('set-aside-support').textContent).not.toContain(
      `${PARKING}${BAKERY}`
    );
  });

  test('un appui qui ne tient pas le dit', () => {
    render(
      <JtmsBeliefTree
        fields={[
          field('appuis', 'items', [
            { Argument: ROAD, 'Perdrait son appui': [BAKERY], 'Le reste': 'ne tient pas' },
          ]),
        ]}
      />
    );
    expect(screen.getByTestId('set-aside-support').textContent).toBe(
      `Si l'on retirait « ${ROAD} », « ${BAKERY} » perdrait aussi son appui ; le reste ne tient pas`
    );
  });

  test('MUTATION — l’argument qui tombe est nommé avant le verbe', () => {
    render(<JtmsBeliefTree fields={FULL} />);
    const text = screen.getByTestId('set-aside-support').textContent;
    expect(text.indexOf(`« ${PARKING} »`)).toBeLessThan(text.indexOf('perdraient aussi'));
    expect(text).not.toMatch(/appui :/);
  });

  test('un appui sans chute ne dit pas de chute', () => {
    render(
      <JtmsBeliefTree
        fields={[field('appuis', 'items', [{ Argument: ROAD, 'Le reste': 'tient' }])]}
      />
    );
    expect(screen.getByTestId('set-aside-support').textContent).toBe(
      `Si l'on retirait « ${ROAD} » ; le reste tient`
    );
  });

  test('une partie que la vue ne connaît pas est dessinée quand même', () => {
    render(
      <JtmsBeliefTree
        fields={[
          field('retraits', 'items', [{ Argument: MARKET, 'Confiance': 0.6 }]),
        ]}
      />
    );
    const rest = within(itemShowing(MARKET)).getByTestId('set-aside-rest');
    expect(rest.textContent).toBe('Confiance0,6');
  });

  test('MUTATION — rien n’est inventé : une section vide ne dessine rien', () => {
    const { container } = render(<JtmsBeliefTree fields={[]} />);
    expect(container).toBeEmptyDOMElement();
    // Give the old component no data and it drew eight invented beliefs.
    expect(screen.queryByTestId('jtms-belief-tree')).not.toBeInTheDocument();
    expect(screen.queryByTestId('set-aside-state')).not.toBeInTheDocument();
  });

  test('MUTATION — un élément sans mots n’est pas un argument', () => {
    const { setAside, supports } = buildSetAside([
      field('retraits', 'items', [
        { Type: 'Appel à la tradition' },
        null,
        'un texte qui n’est pas un argument',
        { Argument: '' },
      ]),
      field('appuis', 'items', [{ 'Perdrait son appui': [PARKING] }, null]),
    ]);
    expect(setAside).toEqual([]);
    expect(supports).toEqual([]);
  });

  test('MUTATION — la vue nomme les champs qu’elle dessine : les autres restent à la page', () => {
    // The page draws the common way every field the view does not name, so a
    // field the view does not know is never lost — and none is drawn twice.
    expect(SET_ASIDE_FIELDS).toEqual(['bilan', 'retraits', 'appuis']);
  });

  test('la phrase du compte n’est pas répétée par le dessin des arguments', () => {
    render(<JtmsBeliefTree fields={FULL} />);
    // The sentence is drawn once, by its own field.
    expect(screen.getAllByText(SENTENCE)).toHaveLength(1);
  });
});
