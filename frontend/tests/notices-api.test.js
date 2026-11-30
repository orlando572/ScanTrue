import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  deletePushSubscription, getNoticePreferences, getPushPublicKey, getUnreadCount, listNotices,
  markAllNoticesRead, markNoticeRead, savePushSubscription, setNoticePreferences,
} from '../src/extension/notices.js';

function storageArea(initial = {}) {
  const values = { ...initial };
  return {
    values,
    async get(key) { return { [key]: values[key] }; },
    async set(items) { Object.assign(values, items); },
    async setAccessLevel() {},
  };
}
const response = (status, data) => ({ ok: status >= 200 && status < 300, status, async json() { if (data === undefined) throw new Error('sin cuerpo'); return data; } });

async function withApi(handler, run, session = { access_token: 'actual', refresh_token: 'refresh', expiresAt: Date.now() + 3_600_000 }) {
  const originalChrome = globalThis.chrome;
  const originalFetch = globalThis.fetch;
  const local = storageArea({ authSession: session });
  const calls = [];
  globalThis.chrome = { storage: { local } };
  globalThis.fetch = async (url, options) => {
    calls.push({ url, options });
    return handler(url, options);
  };
  try { return await run(calls, local); }
  finally { globalThis.chrome = originalChrome; globalThis.fetch = originalFetch; }
}

test('lista los avisos con limit/offset y el token de la sesión', async () => {
  await withApi(() => response(200, { elementos: [{ id: 'n1' }, { id: 'n2' }], no_leidos: 2, hay_mas: true }), async (calls) => {
    const page = await listNotices(20);
    assert.equal(calls[0].url, 'http://127.0.0.1:8000/avisos?limit=20&offset=20');
    assert.equal(calls[0].options.headers.Authorization, 'Bearer actual');
    assert.deepEqual(page, { items: [{ id: 'n1' }, { id: 'n2' }], hasMore: true, nextOffset: 22, unread: 2 });
  });
});

test('una página vacía no ofrece cargar más', async () => {
  await withApi(() => response(200, { elementos: [], no_leidos: 0, hay_mas: true }), async () => {
    assert.equal((await listNotices()).hasMore, false);
  });
});

test('rechaza una respuesta sin el formato del contrato', async () => {
  await withApi(() => response(200, { items: [] }), async () => {
    await assert.rejects(listNotices(), /no reconocida/);
  });
  await assert.rejects(listNotices(-1), /inválida/);
});

test('el número de no leídos, marcar uno y marcar todos', async () => {
  await withApi((url) => response(200, { no_leidos: url.endsWith('/leidos') ? 0 : url.includes('/leido') ? 4 : 5 }), async (calls) => {
    assert.equal(await getUnreadCount(), 5);
    assert.equal(calls[0].url, 'http://127.0.0.1:8000/avisos/no-leidos');
    assert.equal(await markNoticeRead('a b'), 4);
    assert.equal(calls[1].url, 'http://127.0.0.1:8000/avisos/a%20b/leido');
    assert.equal(calls[1].options.method, 'POST');
    assert.equal(await markAllNoticesRead(), 0);
    assert.equal(calls[2].url, 'http://127.0.0.1:8000/avisos/leidos');
  });
});

test('preferencias: lectura y cambio con el cuerpo del contrato', async () => {
  await withApi((url, options) => response(200, { activos: options.method === 'PUT' ? JSON.parse(options.body).activos : true }), async (calls) => {
    assert.equal(await getNoticePreferences(), true);
    assert.equal(await setNoticePreferences(false), false);
    assert.equal(calls[1].options.method, 'PUT');
    assert.equal(calls[1].options.body, '{"activos":false}');
    assert.equal(calls[1].options.headers['Content-Type'], 'application/json');
    await assert.rejects(setNoticePreferences('no'), /inválida/);
  });
});

test('la clave pública puede ser nula cuando el servidor no tiene push', async () => {
  await withApi(() => response(200, { clave_publica: null }), async () => {
    assert.equal(await getPushPublicKey(), null);
  });
  await withApi(() => response(200, { clave_publica: ' BKey ' }), async () => {
    assert.equal(await getPushPublicKey(), 'BKey');
  });
});

test('guarda y borra la suscripción con el cuerpo del contrato', async () => {
  await withApi(() => response(204), async (calls) => {
    await savePushSubscription({ endpoint: 'https://fcm.googleapis.com/x', keys: { p256dh: 'p', auth: 'a' }, expirationTime: null });
    assert.equal(calls[0].options.method, 'PUT');
    assert.deepEqual(JSON.parse(calls[0].options.body), { endpoint: 'https://fcm.googleapis.com/x', keys: { p256dh: 'p', auth: 'a' } });
    await deletePushSubscription('https://fcm.googleapis.com/x');
    assert.equal(calls[1].options.method, 'DELETE');
    assert.deepEqual(JSON.parse(calls[1].options.body), { endpoint: 'https://fcm.googleapis.com/x' });
    await assert.rejects(savePushSubscription({ endpoint: 'https://x' }), /inválida/);
  });
});

test('un invitado recibe el código guest y un mensaje en español', async () => {
  await withApi(() => response(403, { detail: 'no' }), async () => {
    await assert.rejects(getUnreadCount(), (error) => error.code === 'guest' && /cuentas registradas/.test(error.message));
  });
});

test('renueva el token rechazado una sola vez', async () => {
  await withApi((url, options) => {
    if (url.endsWith('/sesiones/renovar')) return response(200, { access_token: 'nuevo', refresh_token: 'r2', expires_in: 3600 });
    return options.headers.Authorization === 'Bearer actual' ? response(401, {}) : response(200, { no_leidos: 1 });
  }, async (calls, local) => {
    assert.equal(await getUnreadCount(), 1);
    assert.equal(local.values.authSession.access_token, 'nuevo');
    assert.equal(calls.length, 3);
  });
});

test('errores del servidor y de red salen en español', async () => {
  await withApi(() => response(500, {}), async () => {
    await assert.rejects(listNotices(), /No pudimos cargar tus avisos/);
    await assert.rejects(markNoticeRead('n1'), /No pudimos marcar el aviso como leído/);
  });
  await withApi(() => response(401, {}), async () => {
    await assert.rejects(getUnreadCount(), /Tu sesión ya no está disponible/);
  }, { access_token: 'actual', expiresAt: Date.now() + 3_600_000 });
  await withApi(() => { throw new TypeError('Failed to fetch'); }, async () => {
    await assert.rejects(getUnreadCount(), /No pudimos comunicarnos con la API local/);
  });
  await withApi(() => response(404, {}), async () => {
    await assert.rejects(markNoticeRead('n1'), (error) => error.code === 'not_found');
  });
});
