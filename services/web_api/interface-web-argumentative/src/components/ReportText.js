import React from 'react';

// Rendu du rapport lisible (#4265, item 360). Le rapport est du Markdown écrit
// par le modèle : il est tourné en éléments React, jamais en HTML — pas de
// `dangerouslySetInnerHTML`. On rend ce que le rapport porte réellement :
// titres d'acte, paragraphes, puces, citations et le gras `**…**`.

const inline = (line, keyPrefix) =>
  line.split(/(\*\*[^*]+\*\*)/g).map((part, index) => {
    if (part.length > 4 && part.startsWith('**') && part.endsWith('**')) {
      return <strong key={`${keyPrefix}-${index}`}>{part.slice(2, -2)}</strong>;
    }
    return part;
  });

const ReportText = ({ text }) => {
  const lines = (text || '').split('\n');
  return (
    <div className="report-text" data-testid="report-text">
      {lines.map((raw, index) => {
        const line = raw.trimEnd();
        const key = `report-line-${index}`;
        if (!line.trim()) {
          return <div key={key} className="report-gap" />;
        }
        const heading = line.match(/^(#{1,6})\s+(.*)$/);
        if (heading) {
          const Tag = heading[1].length <= 2 ? 'h3' : heading[1].length === 3 ? 'h4' : 'h5';
          return <Tag key={key}>{inline(heading[2], key)}</Tag>;
        }
        const quote = line.match(/^>\s?(.*)$/);
        if (quote) {
          return (
            <blockquote key={key} className="report-quote">
              {inline(quote[1], key)}
            </blockquote>
          );
        }
        const bullet = line.match(/^\s*[-*]\s+(.*)$/);
        if (bullet) {
          return (
            <div key={key} className="report-bullet">
              • {inline(bullet[1], key)}
            </div>
          );
        }
        return <p key={key}>{inline(line, key)}</p>;
      })}
    </div>
  );
};

export default ReportText;
