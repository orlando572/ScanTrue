import { test } from 'node:test';
import assert from 'node:assert/strict';
import { presentLlmStatus, presentServices } from '../src/popup/service-presentation.js';

const healthy = {
  estado: 'ok', modelos: { bilstm: true, mbert: true }, supabase_configurado: true,
  blockchain: { configurada: true, conectada: true }, llm: { configurado: true, disponible: true },
};
const states = (list) => list.map((service) => service.state);
const llmOf = (list) => list.find((service) => service.key === 'llm');

test('todo funcionando: cada servicio con su propio color', () => {
  const shown = presentServices(healthy, 'available');
  assert.deepEqual(states(shown), ['ok', 'ok', 'ok', 'ok', 'ok']);
  assert.equal(new Set(shown.map((service) => service.color)).size, 5);
  assert.ok(shown.every((service) => !['#FF4A3D', '#FFB21E', '#6A6A78'].includes(service.color)));
  assert.equal(shown[1].label, 'Modelo BETO: funcionando');
});

test('BETO (clave mbert) caído se pinta en rojo y el resto sigue con su color', () => {
  const shown = presentServices({ ...healthy, estado: 'degradado', modelos: { bilstm: true, mbert: false } }, 'degraded');
  assert.deepEqual(states(shown), ['ok', 'down', 'ok', 'ok', 'ok']);
  assert.equal(shown[1].color, '#FF4A3D');
});

test('blockchain configurada sin conexión falla en parte (ámbar)', () => {
  const shown = presentServices({ ...healthy, blockchain: { configurada: true, conectada: false } }, 'available');
  assert.equal(shown[3].state, 'partial');
  assert.equal(shown[3].color, '#FFB21E');
  assert.equal(presentServices({ ...healthy, blockchain: { configurada: false, conectada: false } }, 'available')[3].state, 'down');
});

test('API caída: todas en rojo; comprobando: apagadas', () => {
  assert.deepEqual(states(presentServices(null, 'unavailable')), ['down', 'down', 'down', 'down', 'down']);
  const checking = presentServices(null, 'checking');
  assert.deepEqual(states(checking), ['checking', 'checking', 'checking', 'checking', 'checking']);
  assert.ok(checking.every((service) => service.color === null));
});

test('sin datos de un servicio se marca en ámbar, no como funcionando', () => {
  assert.deepEqual(states(presentServices({ estado: 'ok' }, 'available')), ['unknown', 'unknown', 'unknown', 'unknown', 'unknown']);
});

// ── Verificación con LLM (issue #15) ───────────────────────────────────────

test('el LLM tiene su propia luz, al final de la tira', () => {
  const shown = presentServices(healthy, 'available');
  assert.deepEqual(shown.map((service) => service.key), ['bilstm', 'mbert', 'cuentas', 'cadena', 'llm']);
  assert.equal(llmOf(shown).short, 'Verif.');
});

test('LLM disponible: luz de su color y texto «Verificación por fuentes: disponible»', () => {
  const light = llmOf(presentServices(healthy, 'available'));
  assert.equal(light.state, 'ok');
  assert.equal(light.color, '#4D8DFF');
  assert.equal(light.label, 'Verificación por fuentes: disponible');
});

test('LLM configurado que no responde: «no disponible» en rojo', () => {
  const light = llmOf(presentServices({ ...healthy, llm: { configurado: true, disponible: false } }, 'available'));
  assert.equal(light.state, 'down');
  assert.equal(light.color, '#FF4A3D');
  assert.equal(light.label, 'Verificación por fuentes: no disponible');
});

test('sin LLM configurado (se quitó la clave): «desactivada» en gris, no en rojo', () => {
  const light = llmOf(presentServices({ ...healthy, llm: { configurado: false, disponible: false } }, 'available'));
  assert.equal(light.state, 'off');
  assert.equal(light.color, '#6A6A78');
  assert.equal(light.label, 'Verificación por fuentes: desactivada');
});

test('el indicador cambia cuando el LLM se apaga o se quita la clave y vuelve al encenderse', () => {
  const at = (llm) => presentLlmStatus({ ...healthy, llm }, 'available').state;
  assert.equal(at({ configurado: true, disponible: true }), 'ok');
  assert.equal(at({ configurado: true, disponible: false }), 'down');
  assert.equal(at({ configurado: false, disponible: false }), 'off');
  assert.equal(at({ configurado: true, disponible: true }), 'ok');
});

test('una API sin el campo llm no se hace pasar por una verificación funcionando', () => {
  const { llm, ...old } = healthy;
  const light = llmOf(presentServices(old, 'available'));
  assert.equal(light.state, 'unknown');
  assert.equal(light.color, '#FFB21E');
  assert.equal(presentLlmStatus(old, 'available').notice, null);
  assert.equal(llmOf(presentServices({ ...healthy, llm: 'si' }, 'available')).state, 'unknown');
});

test('LLM caído: el aviso dice que el resultado rápido funciona y que la verificación se hará después', () => {
  const status = presentLlmStatus({ ...healthy, llm: { configurado: true, disponible: false } }, 'available');
  assert.equal(status.state, 'down');
  assert.match(status.notice, /no está disponible por ahora/);
  assert.match(status.notice, /resultado rápido funciona/);
  assert.match(status.notice, /se hará después/);
});

test('LLM desactivado: el aviso no promete una verificación posterior', () => {
  const status = presentLlmStatus({ ...healthy, llm: { configurado: false, disponible: false } }, 'available');
  assert.match(status.notice, /desactivada/);
  assert.match(status.notice, /resultado rápido funciona/);
  assert.doesNotMatch(status.notice, /después/);
});

test('con el LLM disponible, o sin saber todavía, no hay aviso', () => {
  assert.equal(presentLlmStatus(healthy, 'available').notice, null);
  assert.equal(presentLlmStatus(null, 'checking').notice, null);
  assert.equal(presentLlmStatus(null, 'checking').state, 'checking');
});

test('con la API caída no hay aviso del LLM: ya se avisa que el servicio no responde', () => {
  const status = presentLlmStatus(null, 'unavailable');
  assert.equal(status.state, 'down');
  assert.equal(status.notice, null);
});

test('un LLM caído no se mezcla con el estado de los demás servicios', () => {
  const shown = presentServices({ ...healthy, llm: { configurado: true, disponible: false } }, 'available');
  assert.deepEqual(states(shown), ['ok', 'ok', 'ok', 'ok', 'down']);
});
