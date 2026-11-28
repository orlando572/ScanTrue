import { afterEach, beforeEach, test } from 'node:test';
import assert from 'node:assert/strict';
import { ApiError, getMyVote, sendVote } from '../src/lib/api.js';
import { ADMIN_ORDERS, PUBLIC_ORDERS, readFilters, toApiQuery, writeFilters } from '../src/lib/filters.js';
import { presentAnalysis, presentVotes } from '../src/lib/presentation.js';
import { VOTE_QUESTION, voteErrorMessage, voteNote } from '../src/lib/votes.js';

// ── Panel: «Más desacuerdo primero» ────────────────────────────────────────

test('el panel ofrece ordenar por desacuerdo y la web pública no', () => {
  assert.ok(ADMIN_ORDERS.some((order) => order.value === 'desacuerdo' && order.label === 'Más desacuerdo primero'));
  assert.ok(!PUBLIC_ORDERS.some((order) => order.value === 'desacuerdo'));
  // «Discrepan primero» sigue siendo el orden por defecto del panel.
  assert.equal(ADMIN_ORDERS[0].value, 'prioridad');
});

test('el orden por desacuerdo viaja en la URL y a la API del panel', () => {
  const filters = readFilters(new URLSearchParams('orden=desacuerdo'), 'admin');
  assert.equal(filters.orden, 'desacuerdo');
  assert.equal(writeFilters(filters, 'admin').get('orden'), 'desacuerdo');
  assert.equal(toApiQuery(filters, 'admin').orden, 'desacuerdo');
});

test('en la web pública el orden por desacuerdo se ignora', () => {
  assert.equal(readFilters(new URLSearchParams('orden=desacuerdo')).orden, 'recientes');
});

// ── Presentación de los votos ──────────────────────────────────────────────

test('sin votos no se muestra nada', () => {
  for (const item of [{}, { votos_total: 0, votos_en_contra: 0 }, null, undefined]) assert.equal(presentVotes(item), null);
});

test('los votos muestran el porcentaje en contra y cuántos votos hay', () => {
  const votes = presentVotes({ votos_total: 4, votos_en_contra: 3 });
  assert.equal(votes.percentAgainst, 75);
  assert.equal(votes.inFavor, 1);
  assert.equal(votes.disputed, true);
  assert.equal(votes.label, '75 % en contra · 4 votos');
});

test('un voto va en singular y la mitad en contra ya cuenta como discutido', () => {
  assert.equal(presentVotes({ votos_total: 1, votos_en_contra: 0 }).label, '0 % en contra · 1 voto');
  assert.equal(presentVotes({ votos_total: 1, votos_en_contra: 0 }).disputed, false);
  assert.equal(presentVotes({ votos_total: 2, votos_en_contra: 1 }).disputed, true);
});

test('los números raros no rompen la presentación', () => {
  assert.equal(presentVotes({ votos_total: 3, votos_en_contra: 9 }).percentAgainst, 100);
  assert.equal(presentVotes({ votos_total: 3, votos_en_contra: -2 }).percentAgainst, 0);
  assert.equal(presentVotes({ votos_total: '3', votos_en_contra: 1 }), null);
});

test('un análisis de la web pública no trae votos', () => {
  assert.equal(presentAnalysis({ id: 'x', probabilidad_falsa: 0.4 }).votes, null);
  assert.equal(presentAnalysis({ id: 'x', votos_total: 2, votos_en_contra: 2 }).votes.percentAgainst, 100);
});

// ── Textos ─────────────────────────────────────────────────────────────────

test('los textos del voto según lo que votó la persona', () => {
  assert.equal(VOTE_QUESTION, '¿Estás de acuerdo con el resultado?');
  assert.match(voteNote(true), /estás de acuerdo/);
  assert.match(voteNote(false), /no estás de acuerdo/);
  assert.equal(voteNote(null), null);
});

test('los mensajes de error del voto', () => {
  assert.equal(voteErrorMessage(new ApiError(0, 'sin_conexion', 'Sin conexión.')), 'Sin conexión.');
  assert.match(voteErrorMessage(new ApiError(404, null, 'x')), /ya no está disponible/);
  assert.match(voteErrorMessage(new ApiError(401, null, 'x')), /iniciar tu sesión/);
  assert.match(voteErrorMessage(new ApiError(500, null, 'x')), /No pudimos guardar tu voto/);
});

// ── Cliente: sesión de invitado y llamadas ─────────────────────────────────

const realFetch = globalThis.fetch;
const realStorage = globalThis.sessionStorage;
const ID = '3f9a2c10-0000-4000-8000-000000000000';
let calls;
let replies;
let store;

const reply = (status, body) => () => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const guest = (token = 'T1') => reply(200, { access_token: token, refresh_token: `R-${token}`, expires_in: 3600 });

beforeEach(() => {
  calls = [];
  store = new Map();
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

test('votar crea un invitado, envía el voto con su sesión y devuelve lo guardado', async () => {
  replies = [guest(), reply(200, { de_acuerdo: false })];
  assert.equal(await sendVote(ID, false), false);
  assert.deepEqual(calls.map((call) => call.path), ['/invitados', `/analisis/${ID}/voto`]);
  assert.equal(calls[1].init.method, 'PUT');
  assert.equal(calls[1].init.headers.Authorization, 'Bearer T1');
  assert.deepEqual(JSON.parse(calls[1].init.body), { de_acuerdo: false });
});

test('cambiar el voto reutiliza la sesión de invitado', async () => {
  replies = [guest(), reply(200, { de_acuerdo: true }), reply(200, { de_acuerdo: false })];
  await sendVote(ID, true);
  await sendVote(ID, false);
  assert.deepEqual(calls.map((call) => call.path), ['/invitados', `/analisis/${ID}/voto`, `/analisis/${ID}/voto`]);
});

test('si la sesión caducó se pide otra y se repite el voto una vez', async () => {
  replies = [guest('T1'), reply(401, { detail: 'caducada' }), guest('T2'), reply(200, { de_acuerdo: true })];
  assert.equal(await sendVote(ID, true), true);
  assert.equal(calls.at(-1).init.headers.Authorization, 'Bearer T2');
});

test('un análisis que ya no se puede votar devuelve el 404 de la API', async () => {
  replies = [guest(), reply(404, { detail: 'Análisis no encontrado.' })];
  await assert.rejects(sendVote(ID, true), (error) => error instanceof ApiError && error.status === 404);
});

test('mirar un resultado sin haber votado no crea ninguna sesión', async () => {
  replies = [];
  assert.equal(await getMyVote(ID), null);
  assert.equal(calls.length, 0);
});

test('con sesión guardada se consulta el voto propio', async () => {
  replies = [guest(), reply(200, { de_acuerdo: true }), reply(200, { de_acuerdo: true }), reply(200, { de_acuerdo: null })];
  await sendVote(ID, true);
  assert.equal(await getMyVote(ID), true);
  assert.equal(calls.at(-1).init.method, 'GET');
  assert.equal(await getMyVote(ID), null);
});

test('si el voto propio no se puede leer, se puede votar igual', async () => {
  replies = [guest(), reply(200, { de_acuerdo: true }), reply(404, { detail: 'x' })];
  await sendVote(ID, true);
  assert.equal(await getMyVote(ID), null);
});

test('sin conexión, leer el voto falla con el error de conexión', async () => {
  replies = [guest(), reply(200, { de_acuerdo: true })];
  await sendVote(ID, true);
  globalThis.fetch = async () => { throw new TypeError('fetch failed'); };
  await assert.rejects(getMyVote(ID), (error) => error instanceof ApiError && error.status === 0);
});
