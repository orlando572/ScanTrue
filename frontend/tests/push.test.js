import { test } from 'node:test';
import assert from 'node:assert/strict';
import { handleNotificationClick, handlePush, removePushSubscription, syncPushSubscription } from '../src/extension/push.js';

const response = (status, data) => ({ ok: status >= 200 && status < 300, status, async json() { if (data === undefined) throw new Error('x'); return data; } });
// «QQ» = un byte (65), como clave de prueba.
const KEY = 'QQ';

function setup({ session, key = KEY, existing = null } = {}) {
  const originals = { chrome: globalThis.chrome, fetch: globalThis.fetch, registration: globalThis.registration };
  const log = { fetches: [], badge: [], shown: [], subscribed: [], session: {}, opened: 0, unsubscribed: 0 };
  const subscription = (endpoint) => ({
    endpoint,
    options: { applicationServerKey: new Uint8Array([65]).buffer },
    toJSON() { return { endpoint, keys: { p256dh: 'p', auth: 'a' } }; },
    async unsubscribe() { log.unsubscribed += 1; },
  });
  let current = existing ? subscription(existing) : null;
  globalThis.registration = {
    pushManager: {
      async getSubscription() { return current; },
      async subscribe(options) { log.subscribed.push(options); current = subscription('https://fcm.googleapis.com/nuevo'); return current; },
    },
    async showNotification(title, options) { log.shown.push({ title, options }); },
  };
  globalThis.chrome = {
    storage: {
      local: { async get() { return { authSession: session }; }, async setAccessLevel() {} },
      session: { async set(items) { Object.assign(log.session, items); } },
    },
    action: {
      async setBadgeText(value) { log.badge.push(value.text); },
      async setBadgeBackgroundColor() {},
      async openPopup() { log.opened += 1; throw new Error('no permitido'); },
    },
    runtime: { getURL: (path) => `chrome-extension://id/${path}` },
  };
  globalThis.fetch = async (url, options) => {
    log.fetches.push({ url, method: options.method, body: options.body });
    if (url.endsWith('/avisos/push/clave')) return response(200, { clave_publica: key });
    return response(204);
  };
  const restore = () => Object.assign(globalThis, { chrome: originals.chrome, fetch: originals.fetch, registration: originals.registration });
  return { log, restore };
}

const account = { access_token: 't', refresh_token: 'r', anonimo: false, expiresAt: Date.now() + 3_600_000 };

test('con sesión de cuenta y clave pública se suscribe y registra la suscripción', async () => {
  const { log, restore } = setup({ session: account });
  try {
    assert.equal(await syncPushSubscription(), true);
    assert.equal(log.subscribed.length, 1);
    assert.equal(log.subscribed[0].userVisibleOnly, true);
    assert.deepEqual([...log.subscribed[0].applicationServerKey], [65]);
    const put = log.fetches.find((call) => call.method === 'PUT');
    assert.match(put.url, /\/avisos\/push\/suscripcion$/);
    assert.deepEqual(JSON.parse(put.body), { endpoint: 'https://fcm.googleapis.com/nuevo', keys: { p256dh: 'p', auth: 'a' } });
  } finally { restore(); }
});

test('un invitado o sin sesión no se suscribe ni consulta nada', async () => {
  for (const session of [{ ...account, anonimo: true }, undefined]) {
    const { log, restore } = setup({ session });
    try {
      assert.equal(await syncPushSubscription(), false);
      assert.equal(log.fetches.length, 0);
      assert.equal(log.subscribed.length, 0);
    } finally { restore(); }
  }
});

test('sin clave pública (servidor sin VAPID) no hay push y no falla', async () => {
  const { log, restore } = setup({ session: account, key: null });
  try {
    assert.equal(await syncPushSubscription(), false);
    assert.equal(log.subscribed.length, 0);
  } finally { restore(); }
});

test('una suscripción existente con la misma clave se reutiliza', async () => {
  const { log, restore } = setup({ session: account, existing: 'https://fcm.googleapis.com/previo' });
  try {
    assert.equal(await syncPushSubscription(), true);
    assert.equal(log.subscribed.length, 0);
    assert.equal(JSON.parse(log.fetches.find((call) => call.method === 'PUT').body).endpoint, 'https://fcm.googleapis.com/previo');
  } finally { restore(); }
});

test('un fallo de la API no rompe: devuelve false', async () => {
  const { restore } = setup({ session: account });
  globalThis.fetch = async () => { throw new TypeError('sin red'); };
  try { assert.equal(await syncPushSubscription(), false); } finally { restore(); }
});

test('al cerrar sesión se borra la suscripción y el número del icono', async () => {
  const { log, restore } = setup({ session: account, existing: 'https://fcm.googleapis.com/previo' });
  try {
    await removePushSubscription();
    const del = log.fetches.find((call) => call.method === 'DELETE');
    assert.deepEqual(JSON.parse(del.body), { endpoint: 'https://fcm.googleapis.com/previo' });
    assert.equal(log.unsubscribed, 1);
    assert.deepEqual(log.badge, ['']);
  } finally { restore(); }
});

test('un push muestra la notificación con el icono de la extensión y pone el número', async () => {
  const { log, restore } = setup({ session: account });
  let pending;
  const payload = { aviso_id: 'n1', analisis_id: 'a1', tipo: 'comprobada_llm', titulo: 'Título', cuerpo: 'Cuerpo', no_leidos: 3 };
  try {
    handlePush({ data: { json: () => payload }, waitUntil(promise) { pending = promise; } });
    await pending;
    assert.equal(log.shown[0].title, 'Título');
    assert.equal(log.shown[0].options.body, 'Cuerpo');
    assert.equal(log.shown[0].options.icon, 'chrome-extension://id/icons/icon-128.png');
    assert.deepEqual(log.badge, ['3']);
    // El panel abierto se entera por storage y se pone al día sin recargar.
    assert.equal(log.session.noticePushed.unread, 3);
    assert.ok(Number.isInteger(log.session.noticePushed.at));
  } finally { restore(); }
});

test('un push sin contenido legible igual muestra un aviso genérico', async () => {
  const { log, restore } = setup({ session: account });
  let pending;
  try {
    handlePush({ data: { json() { throw new Error('no es JSON'); } }, waitUntil(promise) { pending = promise; } });
    await pending;
    assert.equal(log.shown.length, 1);
    assert.deepEqual(log.badge, []);
  } finally { restore(); }
});

test('tocar la notificación guarda el aviso pendiente y tolera que abrir el panel falle', async () => {
  const { log, restore } = setup({ session: account });
  let pending;
  let closed = false;
  try {
    handleNotificationClick({
      notification: { close() { closed = true; }, data: { avisoId: 'n1', analysisId: 'a1' } },
      waitUntil(promise) { pending = promise; },
    });
    await pending;
    assert.equal(closed, true);
    assert.deepEqual(log.session.pendingNotice, { avisoId: 'n1', analysisId: 'a1' });
    assert.equal(log.opened, 1);
  } finally { restore(); }
});
