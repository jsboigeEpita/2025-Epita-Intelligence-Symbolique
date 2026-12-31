import React from 'react';

/**
 * What the « Spectacular » tab shares between its sections (#4349): how a
 * value is written, how a field of the closed list is read, and how an item
 * is drawn. The tab draws most sections with these alone; the two sections
 * that draw a view of their own — the attack graph, the taxonomy — read the
 * same fields and draw their items the same way, so an item reads alike
 * wherever the tab shows it.
 */

// A value as the page writes it. A mark keeps its decimals, with the French
// decimal comma (#4350): a force of 0.445 reads « 0,445 », never « 0 ».
export function shown(value) {
  if (typeof value === 'number' && !Number.isInteger(value)) {
    return String(value).replace('.', ',');
  }
  return String(value);
}

/**
 * The value of a field of the closed list, or nothing. A field the run did
 * not write is left out — never drawn as « null » (#4347).
 */
export function fieldValue(fields, key) {
  if (!Array.isArray(fields)) return null;
  const field = fields.find((entry) => entry && entry.key === key);
  if (!field || field.value === null || field.value === undefined) return null;
  return field.value;
}

/**
 * The items of a field, as a list: one item is a list of one, none is an
 * empty list.
 */
export function fieldItems(fields, key) {
  const value = fieldValue(fields, key);
  if (value === null) return [];
  return Array.isArray(value) ? value : [value];
}

/**
 * The items of a field whose items are passages — the empty ones left out.
 */
export function fieldTexts(fields, key) {
  return fieldItems(fields, key).filter(
    (item) => typeof item === 'string' && item.trim() !== ''
  );
}

// A part of an item, drawn as a name and what it holds.
export function Part({ label, value }) {
  return (
    <div className="spec-part">
      <span className="spec-part-label">{label}</span>
      <span className="spec-part-value">{value}</span>
    </div>
  );
}

// What an item holds, whatever its shape: a passage, a number, a list, or a
// set of named parts.
//
// A part that has no value is not drawn (#4350): the reader leaves it out,
// and a part that would still arrive empty or null is skipped here — never
// written as « null ».
export function Item({ item }) {
  if (item === null || item === undefined) return null;
  if (typeof item === 'string' || typeof item === 'number') {
    return <span className="spec-item-text">{shown(item)}</span>;
  }
  if (Array.isArray(item)) {
    return (
      <span className="spec-item-list">
        {item.map((entry, index) => (
          <Item key={index} item={entry} />
        ))}
      </span>
    );
  }
  return (
    <span className="spec-item-parts">
      {Object.entries(item)
        .filter(([, value]) => value !== null && value !== undefined && value !== '')
        .map(([label, value]) => (
          <Part
            key={label}
            label={label}
            value={typeof value === 'object' ? <Item item={value} /> : shown(value)}
          />
        ))}
    </span>
  );
}
