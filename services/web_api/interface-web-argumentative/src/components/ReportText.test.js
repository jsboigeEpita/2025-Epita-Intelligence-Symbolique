import React from 'react';
import { render, screen } from '@testing-library/react';
import ReportText from './ReportText';

test('renders folded report structures as text-safe React elements', () => {
  const text = '<details>\n<summary>Annexe</summary>\n| Dimension | Valeur |\n|---|---|\n| A | &quot;un&quot; |\n<pre>{&quot;vote&quot;: &quot;&lt;script&gt;bad&lt;/script&gt;&quot;}</pre>\n</details>';
  const { container } = render(<ReportText text={text} />);
  expect(container.querySelector('details')).not.toHaveAttribute('open');
  expect(screen.getByText('Annexe').tagName).toBe('SUMMARY');
  expect(screen.getByText('"un"').tagName).toBe('TD');
  expect(container.querySelector('pre').textContent).toBe('{"vote": "<script>bad</script>"}');
  expect(container.querySelector('script')).toBeNull();
  expect(container.textContent).not.toContain('&quot;');
});

test('retains all eighteen provenance rows', () => {
  const rows = Array.from({ length: 18 }, (_, i) => `| dimension ${i + 1} | valeur ${i + 1} |`);
  const { container } = render(<ReportText text={['| Dimension | Valeur |', '|---|---|', ...rows].join('\n')} />);
  expect(container.querySelectorAll('tbody tr')).toHaveLength(18);
  expect(screen.getByText('valeur 18')).toBeInTheDocument();
});

test('keeps every line of a long list reachable in a second fold', () => {
  const lines = Array.from({ length: 125 }, (_, i) => `contest ${i + 1}`);
  const { container } = render(<ReportText text={`<pre>${lines.join('\n')}</pre>`} />);
  expect(screen.getByText('125 lignes enregistrées :')).toBeInTheDocument();
  expect(screen.getByText('Voir les 120 lignes restantes')).toBeInTheDocument();
  expect(container.querySelector('details')).not.toHaveAttribute('open');
  expect(container.textContent).toContain('contest 125');
});

test('counts contests rather than headers in a long contest list', () => {
  const lines = ['ARBITRAGE', ...Array.from({ length: 126 }, (_, i) => `• pair ${i + 1} se contestent sur la même unité`)];
  const { container } = render(<ReportText text={`<pre>${lines.join('\n')}</pre>`} />);
  expect(screen.getByText('126 concours détaillés :')).toBeInTheDocument();
  expect(screen.getByText('Voir les 122 lignes restantes')).toBeInTheDocument();
  expect(container.textContent).toContain('pair 126 se contestent');
});

test('does not execute literal markup from a report', () => {
  const { container } = render(<ReportText text={'<img src=x onerror=alert(1)>\n&lt;script&gt;bad&lt;/script&gt;'} />);
  expect(container.querySelector('img, script')).toBeNull();
  expect(container.textContent).toContain('<script>bad</script>');
});
