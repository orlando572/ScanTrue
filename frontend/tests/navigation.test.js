import { test } from 'node:test';
import assert from 'node:assert/strict';
import { backScreen, openScreen, sectionFor } from '../src/popup/navigation.js';

test('de Notificaciones al resultado completo y de vuelta a Notificaciones', () => {
  let stack = openScreen(['P01'], 'P10');
  assert.deepEqual(stack, ['P01', 'P10']);
  stack = openScreen(stack, 'P08');
  assert.deepEqual(stack, ['P01', 'P10', 'P08']);
  assert.equal(sectionFor('P08', stack), 'notices');
  stack = backScreen(stack);
  assert.deepEqual(stack, ['P01', 'P10']);
  assert.equal(sectionFor('P10', stack), 'notices');
});

test('el desglose abierto desde un aviso vuelve al detalle y luego a Notificaciones', () => {
  let stack = ['P01', 'P10', 'P08'];
  stack = openScreen(stack, 'P06');
  assert.equal(sectionFor('P06', stack), 'notices');
  assert.deepEqual(backScreen(backScreen(stack)), ['P01', 'P10']);
});

test('abrir de nuevo Notificaciones recorta la pila hasta ella', () => {
  assert.deepEqual(openScreen(['P01', 'P10', 'P08'], 'P10'), ['P01', 'P10']);
  assert.deepEqual(openScreen(['P01', 'P10'], 'P10'), ['P01', 'P10']);
});

test('el historial sigue funcionando como antes', () => {
  const stack = openScreen(openScreen(['P01'], 'P07'), 'P08');
  assert.deepEqual(stack, ['P01', 'P07', 'P08']);
  assert.equal(sectionFor('P08', stack), 'history');
  assert.deepEqual(openScreen(stack, 'P07'), ['P01', 'P07']);
  assert.deepEqual(openScreen(['P01', 'P11', 'P12'], 'P13'), ['P01', 'P11', 'P13']);
  assert.deepEqual(backScreen(['P01']), ['P01']);
  assert.equal(sectionFor('P09', ['P01', 'P09']), 'metrics');
});
