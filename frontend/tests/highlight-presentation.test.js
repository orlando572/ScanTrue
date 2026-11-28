import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  highlightClass, highlightError, highlightLevel, presentHighlight, weightTitle,
} from '../src/popup/highlight-presentation.js';

const TEXT = 'Él dijo: «¡Ñandú!» y se fue hoy. Resto sin leer.';

function word(text, peso, from = 0) {
  const inicio = TEXT.indexOf(text, from);
  return { inicio, fin: inicio + text.length, peso };
}

function highlight(words, extra = {}) {
  const last = words[words.length - 1];
  return { texto: TEXT, palabras: words, leido_hasta: last.fin, escala: 1, ...extra };
}

test('los trozos juntos son exactamente el texto, con tildes y signos', () => {
  const result = presentHighlight(highlight([word('Él', 0.1), word('«¡Ñandú!»', 0.9), word('fue', -0.8)]));
  assert.equal(result.map((s) => s.text).join(''), TEXT);
  assert.deepEqual(result.filter((s) => s.kind === 'word').map((s) => s.text), ['«¡Ñandú!»', 'fue']);
});

test('el tono y la intensidad salen del signo y del peso relativo al mayor', () => {
  const result = presentHighlight(highlight([word('dijo:', 0.2), word('Ñandú', 0.5), word('fue', -1)], { escala: 1 }));
  const words = result.filter((s) => s.kind === 'word');
  assert.deepEqual(words.map((s) => [s.text, s.tone, s.level]), [['dijo:', 'false', 1], ['Ñandú', 'false', 2], ['fue', 'true', 3]]);
  assert.deepEqual(words.map(highlightClass), ['hl hl--false-1', 'hl hl--false-2', 'hl hl--true-3']);
});

test('una palabra que pesa poco no se marca', () => {
  const result = presentHighlight(highlight([word('dijo:', 0.05), word('fue', 1)]));
  assert.equal(result.filter((s) => s.kind === 'word').length, 1);
});

test('el color no es lo único: cada palabra marcada trae el valor en el tooltip', () => {
  const [marked] = presentHighlight(highlight([word('fue', -0.125)], { escala: 0.2 })).filter((s) => s.kind === 'word');
  assert.equal(marked.title, 'Empuja hacia «verdadero»: −0,13');
  assert.equal(weightTitle(0.4), 'Empuja hacia «falso»: +0,40');
  assert.equal(weightTitle(0), 'No cambia el resultado');
});

test('lo que ningún modelo leyó se marca aparte', () => {
  const result = presentHighlight(highlight([word('fue', 1)]));
  const unread = result.at(-1);
  assert.equal(unread.kind, 'unread');
  assert.equal(unread.text, ' hoy. Resto sin leer.');
  assert.equal(highlightClass(unread), 'hl-unread');
});

test('sin escala en la respuesta se calcula con el mayor peso', () => {
  const result = presentHighlight(highlight([word('dijo:', 2), word('fue', -4)], { escala: 0 }));
  assert.deepEqual(result.filter((s) => s.kind === 'word').map((s) => s.level), [2, 3]);
});

test('una respuesta incoherente con el texto no se pinta', () => {
  assert.equal(presentHighlight(null), null);
  assert.equal(presentHighlight(highlight([{ inicio: 5, fin: 999, peso: 1 }])), null);
  assert.equal(presentHighlight(highlight([word('fue', 1), word('Él', 1)])), null);
  assert.equal(presentHighlight(highlight([{ inicio: 0, fin: 2, peso: Number.NaN }])), null);
  assert.equal(presentHighlight({ texto: TEXT, palabras: 'x' }), null);
});

test('los umbrales separan cuatro estados', () => {
  assert.deepEqual([0, 0.14, 0.15, 0.39, 0.4, 0.69, 0.7, 1].map(highlightLevel), [0, 0, 1, 1, 2, 2, 3, 3]);
  assert.equal(highlightLevel(Number.NaN), 0);
});

test('mensajes de error en español', () => {
  assert.match(highlightError({ status: 404 }), /ya no está disponible/);
  assert.match(highlightError({ status: 422 }), /demasiado corto/);
  assert.match(highlightError({ status: 503 }), /no están disponibles/);
  assert.equal(highlightError({ error: 'Sin conexión con el servicio.' }), 'Sin conexión con el servicio.');
  assert.match(highlightError(undefined), /No pudimos resaltar/);
});
