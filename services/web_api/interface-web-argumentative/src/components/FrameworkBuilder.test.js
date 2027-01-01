import React from 'react';
import { render, screen } from '@testing-library/react';
import FrameworkBuilder from './FrameworkBuilder';

// #4365 — the title of the « Framework » tab says what the tab does, in the
// words the visitor already reads on it.
//
// It used to be « Constructeur de Framework de Dung »: the name of a
// formalism as the only word of the title. The name has its own line under
// the title, said with what it looks at.
//
// #4374 — that line names the formalism by its kind (« Le formalisme »), not
// by the name of the person who wrote it down.

jest.mock('../context/AppContext', () => ({
  useAppContext: () => ({ isLoading: false, setIsLoading: jest.fn() }),
}));

jest.mock('../services/api', () => ({
  analyzeDungFramework: jest.fn(),
}));

const TITLE = '🏗️ Construire un framework d\'argumentation';

describe('FrameworkBuilder — le titre dit ce que fait l’onglet (#4365)', () => {
  test('le titre est dans les mots que le visiteur lit déjà sur l’onglet', () => {
    render(<FrameworkBuilder />);
    expect(screen.getByRole('heading', { level: 2 }).textContent).toBe(TITLE);
  });

  test('MUTATION — le nom du formalisme n’est plus le seul mot du titre', () => {
    render(<FrameworkBuilder />);
    const title = screen.getByRole('heading', { level: 2 }).textContent;
    expect(title).not.toBe('🏗️ Constructeur de Framework de Dung');
    // The name of the formalism is not in the title at all: it has its own line.
    expect(title).not.toMatch(/Dung/);
  });

  test('le formalisme est dit comme le nom d’une lentille, sous le titre', () => {
    render(<FrameworkBuilder />);
    const lens = document.querySelector('.framework-header .framework-lens');
    expect(lens).not.toBeNull();
    // #4374 — the lens is named by its kind, not by the name of the person
    // who wrote it down: a visitor reads our instrument's own vocabulary as
    // ours, and the sentence that follows is about the formalism.
    expect(lens.textContent).toMatch(/Le formalisme :/);
    expect(lens.textContent).not.toMatch(/Phan Minh Dung/);
    // Said with what it looks at, not as a bare label.
    expect(lens.textContent).toMatch(/un ensemble d'arguments/);
    expect(lens.textContent).toMatch(/les attaques qui les visent/);
    // And the line comes after the title.
    const header = document.querySelector('.framework-header');
    expect(header.firstElementChild.tagName).toBe('H2');
    expect(header.lastElementChild).toBe(lens);
  });
});
