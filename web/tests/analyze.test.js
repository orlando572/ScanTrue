import { afterEach, beforeEach, test } from 'node:test';
import assert from 'node:assert/strict';
import {
  MAX_CHARS, analysisErrorMessage, checkText, shouldPollVerification, toPresentable,
} from '../src/lib/analyze.js';
import { ApiError, analyzeText } from '../src/lib/api.js';
import { presentAnalysis } from '../src/lib/presentation.js';

const words = (count) => Array.from({ length: count }, (_, index) => `palabra${index}`).join(' ');

test('un cuadro vacío o con solo espacios no deja analizar', () => {
  for (const value of ['', '   \n  ', undefined, null]) {
    const check = checkText(value);
    assert.equal(check.state, 'empty');
    assert.equal(check.canSubmit, false);
  }
});

test('con menos de 100 palabras dice cuántas faltan', () => {
  const check = checkText(words(40));
  assert.equal(check.state, 'short');
  assert.equal(check.words, 40);
  assert.equal(check.missing, 60);
  assert.equal(check.canSubmit, false);
  assert.equal(check.message, 'Añade 60 palabras más para poder analizar');
  assert.equal(checkText(words(99)).message, 'Añade 1 palabra más para poder analizar');
});

test('el medidor sigue los mismos niveles que el de la extensión', () => {
  assert.deepEqual([40, 100, 170, 230].map((count) => checkText(words(count)).level), ['short', 'ready', 'good', 'full']);
  const check = checkText(words(100));
  assert.equal(check.marker, 50);
  assert.equal(check.value, 50);
});

test('100 palabras es el mínimo que deja analizar', () => {
  assert.equal(checkText(words(99)).canSubmit, false);
  const check = checkText(words(100));
  assert.equal(check.state, 'ready');
  assert.equal(check.canSubmit, true);
});

test('pasadas las 200 palabras se puede analizar pero avisa que no se leen', () => {
  const check = checkText(words(260));
  assert.equal(check.state, 'full');
  assert.equal(check.canSubmit, true);
  assert.match(check.message, /texto de sobra/);
});

test('un texto de más del tope de caracteres no se envía', () => {
  const check = checkText('palabra '.repeat(MAX_CHARS / 8 + 10));
  assert.equal(check.state, 'long');
  assert.equal(check.canSubmit, false);
});

test('cuenta palabras con tildes, eñes y números como la extensión', () => {
  assert.equal(checkText('Perú cumplió 200 años; ¡mañana habrá más!').words, 7);
});

const created = {
  id: '3f9a2c10-0000-4000-8000-000000000000',
  texto_recortado: false,
  comparacion: 'coinciden',
  nota: 'x',
  resultado_unificado: { probabilidad_falsa: 0.82, modelos_utilizados: ['bilstm', 'mbert'], pesos_aplicados: { bilstm: 0.3, mbert: 0.7 } },
  resultados: {
    bilstm: { modelo: 'bilstm', estado: 'ok', clase: 'falsa', probabilidad_falsa: 0.7 },
    mbert: { modelo: 'mbert', estado: 'ok', clase: 'falsa', probabilidad_falsa: 0.9 },
  },
};

test('la respuesta de la API se presenta igual que un análisis publicado', () => {
  const view = presentAnalysis(toPresentable(created, `  ${words(120)}  `, new Date('2026-11-27T10:00:00Z')));
  assert.equal(view.id, created.id);
  assert.equal(view.level.value, 82);
  assert.equal(view.tone, 'very-high');
  assert.equal(view.agreement.state, 'agree');
  assert.deepEqual(view.models.map((model) => [model.name, model.percentage]), [['BiLSTM', '70 %'], ['BETO', '90 %']]);
  assert.equal(view.fragments.length, 1);
  assert.equal(view.verification.state, 'none');
  assert.equal(view.chain.state, 'wait');
});

test('un análisis recortado por la API se marca como tal', () => {
  assert.equal(presentAnalysis(toPresentable({ ...created, texto_recortado: true }, words(300))).truncated, true);
});

test('los mensajes de error', () => {
  assert.equal(analysisErrorMessage(new ApiError(422, 'texto_insuficiente', 'Faltan palabras.')), 'Faltan palabras.');
  assert.equal(analysisErrorMessage(new ApiError(503, 'modelo_no_disponible', 'No hay modelos.')), 'No hay modelos.');
  assert.equal(analysisErrorMessage(new ApiError(0, 'sin_conexion', 'Sin conexión.')), 'Sin conexión.');
  assert.match(analysisErrorMessage(new ApiError(500, null, 'raro')), /revísalo en Resultados/);
  assert.match(analysisErrorMessage(new Error('')), /Inténtalo de nuevo/);
});

// ── analyzeText: sesión de invitado y llamada a /analisis ──────────────────

const realFetch = globalThis.fetch;
const realStorage = globalThis.sessionStorage;
let calls;
let replies;

function reply(status, body) {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
}

beforeEach(() => {
  calls = [];
  const store = new Map();
  globalThis.sessionStorage = {
    getItem: (key) => store.get(key) ?? null,
    setItem: (key, value) => store.set(key, String(value)),
    removeItem: (key) => store.delete(key),
  };
  globalThis.fetch = async (url, init) => {
    calls.push({ path: new URL(url).pathname, init });
    return replies.shift()();
  };
});

afterEach(() => {
  globalThis.fetch = realFetch;
  globalThis.sessionStorage = realStorage;
});

const guest = (token = 'T1') => () => reply(200, { access_token: token, refresh_token: `R-${token}`, expires_in: 3600 });

test('crea una sesión de invitado y la usa para analizar', async () => {
  replies = [guest(), () => reply(200, created)];
  const result = await analyzeText('texto de prueba');
  assert.equal(result.id, created.id);
  assert.deepEqual(calls.map((call) => call.path), ['/invitados', '/analisis']);
  assert.equal(calls[1].init.method, 'POST');
  assert.equal(calls[1].init.headers.Authorization, 'Bearer T1');
  assert.deepEqual(JSON.parse(calls[1].init.body), { texto: 'texto de prueba' });
});

test('reutiliza la sesión de invitado en el segundo análisis', async () => {
  replies = [guest(), () => reply(200, created), () => reply(200, created)];
  await analyzeText('uno');
  await analyzeText('dos');
  assert.deepEqual(calls.map((call) => call.path), ['/invitados', '/analisis', '/analisis']);
});

test('si la sesión caducó pide otra y repite el análisis una vez', async () => {
  replies = [guest('T1'), () => reply(401, { detail: 'caducada' }), guest('T2'), () => reply(200, created)];
  const result = await analyzeText('texto');
  assert.equal(result.id, created.id);
  assert.deepEqual(calls.map((call) => call.path), ['/invitados', '/analisis', '/invitados', '/analisis']);
  assert.equal(calls[3].init.headers.Authorization, 'Bearer T2');
});

test('un 422 de la API llega con su mensaje y sin repetir', async () => {
  replies = [guest(), () => reply(422, { detail: { codigo: 'texto_insuficiente', mensaje: 'Pocas palabras.' } })];
  await assert.rejects(analyzeText('corto'), (error) => error instanceof ApiError && error.status === 422 && error.message === 'Pocas palabras.');
  assert.equal(calls.length, 2);
});

test('sin conexión con la API devuelve el error de conexión', async () => {
  globalThis.fetch = async () => { throw new TypeError('fetch failed'); };
  await assert.rejects(analyzeText('texto'), (error) => error instanceof ApiError && error.status === 0);
});

test('la verificación se vuelve a consultar solo mientras no termine y con tope', () => {
  const state = (value) => ({ state: value });
  assert.equal(shouldPollVerification(state('working'), 0), true);
  assert.equal(shouldPollVerification(state('none'), 3), true);
  assert.equal(shouldPollVerification(state('none'), 15), false);
  assert.equal(shouldPollVerification(state('working'), 90), false);
  assert.equal(shouldPollVerification(state('done'), 0), false);
  assert.equal(shouldPollVerification(state('failed'), 0), false);
  assert.equal(shouldPollVerification(undefined, 0), false);
});
