import { test } from 'node:test';
import assert from 'node:assert/strict';
import { getMyVote, sendVote } from '../src/extension/votes.js';
import { VOTE_QUESTION, voteError, voteNote } from '../src/popup/vote-presentation.js';

const ID = '3f9a2c10-0000-4000-8000-000000000000';

function storageArea(initial = {}) {
  const values = { ...initial };
  return {
    values,
    async get(key) { return { [key]: values[key] }; },
    async set(items) { Object.assign(values, items); },
    async setAccessLevel() {},
  };
}

function response(status, data) {
  return { ok: status >= 200 && status < 300, status, async json() { return data; } };
}

// Ejecuta `body` con una sesión guardada y una API simulada; siempre restaura chrome y fetch.
async function withApi(session, handler, body) {
  const originalChrome = globalThis.chrome;
  const originalFetch = globalThis.fetch;
  const local = storageArea({ authSession: session });
  const calls = [];
  globalThis.chrome = { storage: { local } };
  globalThis.fetch = async (url, options = {}) => {
    calls.push({ url, method: options.method, headers: options.headers, body: options.body });
    return handler(url, options);
  };
  try {
    return await body({ local, calls });
  } finally {
    globalThis.chrome = originalChrome;
    globalThis.fetch = originalFetch;
  }
}

const SESSION = { access_token: 'actual', refresh_token: 'refresh', expiresAt: Date.now() + 3_600_000 };

test('votar envía el voto con la sesión de la extensión y devuelve lo guardado', async () => {
  await withApi(SESSION, () => response(200, { de_acuerdo: false }), async ({ calls }) => {
    assert.equal(await sendVote(ID, false), false);
    assert.equal(calls[0].url, `http://127.0.0.1:8000/analisis/${ID}/voto`);
    assert.equal(calls[0].method, 'PUT');
    assert.equal(calls[0].headers.Authorization, 'Bearer actual');
    assert.deepEqual(JSON.parse(calls[0].body), { de_acuerdo: false });
  });
});

test('un invitado sin sesión guardada recibe una antes de votar', async () => {
  await withApi(undefined, (url) => (url.endsWith('/invitados')
    ? response(200, { access_token: 'invitado', refresh_token: 'r', usuario_id: 'u', anonimo: true, expires_in: 3600 })
    : response(200, { de_acuerdo: true })), async ({ calls, local }) => {
    assert.equal(await sendVote(ID, true), true);
    assert.deepEqual(calls.map((call) => call.url.replace('http://127.0.0.1:8000', '')), ['/invitados', `/analisis/${ID}/voto`]);
    assert.equal(calls[1].headers.Authorization, 'Bearer invitado');
    assert.equal(local.values.authSession.anonimo, true);
  });
});

test('un token rechazado se renueva una vez y el voto se repite', async () => {
  const handler = (url, options) => {
    if (url.endsWith('/sesiones/renovar')) return response(200, { access_token: 'nuevo', refresh_token: 'nuevo-refresh', expires_in: 3600 });
    return options.headers.Authorization === 'Bearer actual' ? response(401, {}) : response(200, { de_acuerdo: true });
  };
  await withApi(SESSION, handler, async ({ calls, local }) => {
    assert.equal(await sendVote(ID, true), true);
    assert.equal(calls.filter((call) => call.url.endsWith('/voto')).length, 2);
    assert.equal(local.values.authSession.access_token, 'nuevo');
  });
});

test('leer el voto propio devuelve true, false o null', async () => {
  for (const stored of [true, false, null]) {
    await withApi(SESSION, () => response(200, { de_acuerdo: stored }), async ({ calls }) => {
      assert.equal(await getMyVote(ID), stored);
      assert.equal(calls[0].method, 'GET');
      assert.equal(calls[0].body, undefined);
    });
  }
});

test('un análisis que ya no está disponible no tiene voto que mostrar, pero tampoco se puede votar', async () => {
  await withApi(SESSION, () => response(404, { detail: 'Análisis no encontrado.' }), async () => {
    assert.equal(await getMyVote(ID), null);
    await assert.rejects(sendVote(ID, true), /ya no está disponible/);
  });
});

test('los errores del servidor no se hacen pasar por un voto guardado', async () => {
  await withApi(SESSION, () => response(500, {}), async () => {
    await assert.rejects(sendVote(ID, true), /No pudimos guardar tu voto/);
    await assert.rejects(getMyVote(ID), /No pudimos consultar tu voto/);
  });
  await withApi(SESSION, () => response(200, { otra: 'cosa' }), async () => {
    await assert.rejects(sendVote(ID, true), /no reconocida/);
  });
});

test('rechaza datos inválidos antes de llamar a la API', async () => {
  await withApi(SESSION, () => response(200, { de_acuerdo: true }), async ({ calls }) => {
    await assert.rejects(sendVote('', true), /Análisis inválido/);
    await assert.rejects(sendVote(ID, 'sí'), /Voto inválido/);
    await assert.rejects(getMyVote(undefined), /Análisis inválido/);
    assert.equal(calls.length, 0);
  });
});

test('los textos del voto según lo que votó la persona', () => {
  assert.equal(VOTE_QUESTION, '¿Estás de acuerdo con el resultado?');
  assert.match(voteNote(true), /estás de acuerdo/);
  assert.match(voteNote(false), /no estás de acuerdo/);
  assert.match(voteNote(null), /ayuda a revisar/);
});

test('el error del voto usa el mensaje del servicio o uno genérico', () => {
  assert.equal(voteError({ ok: false, error: 'Este análisis ya no está disponible para votar.' }), 'Este análisis ya no está disponible para votar.');
  for (const failure of [undefined, null, {}, { error: '' }, new Error('x')]) {
    assert.match(voteError(failure), /No pudimos guardar tu voto/);
  }
});
