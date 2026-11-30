import { test } from 'node:test';
import assert from 'node:assert/strict';
import { DEFAULT_API_BASE, getApiBase, normalizeApiBase, resetApiBase, setApiBase } from '../src/shared/server.js';

function storageArea(initial = {}) {
  const values = { ...initial };
  return {
    values,
    async get(key) { return { [key]: values[key] }; },
    async set(items) { Object.assign(values, items); },
    async remove(key) { delete values[key]; },
  };
}

async function withChrome(local, body) {
  const original = globalThis.chrome;
  globalThis.chrome = { storage: { local } };
  try { return await body(); } finally { globalThis.chrome = original; }
}

test('normalizeApiBase acepta https y http local, y quita la barra final', () => {
  assert.equal(normalizeApiBase(' https://abc.trycloudflare.com/api/ '), 'https://abc.trycloudflare.com/api');
  assert.equal(normalizeApiBase('http://127.0.0.1:8000/'), 'http://127.0.0.1:8000');
  assert.equal(normalizeApiBase('http://localhost:8000'), 'http://localhost:8000');
});

test('normalizeApiBase rechaza direcciones no válidas o inseguras', () => {
  for (const value of ['', 'abc', 'http://ejemplo.com', 'ftp://127.0.0.1', 'https://u:p@ejemplo.com', 'https://ejemplo.com/?a=1', 'https://ejemplo.com/#x', null]) {
    assert.equal(normalizeApiBase(value), null, String(value));
  }
});

test('getApiBase usa la API local sin ajuste, sin chrome o con un valor corrupto', async () => {
  assert.equal(await getApiBase(), DEFAULT_API_BASE);
  await withChrome(storageArea(), async () => assert.equal(await getApiBase(), DEFAULT_API_BASE));
  await withChrome(storageArea({ apiBase: 'http://malo.com' }), async () => assert.equal(await getApiBase(), DEFAULT_API_BASE));
});

test('setApiBase guarda, getApiBase lo lee y resetApiBase restablece', async () => {
  const local = storageArea();
  await withChrome(local, async () => {
    assert.equal(await setApiBase('https://abc.trycloudflare.com/api/'), 'https://abc.trycloudflare.com/api');
    assert.equal(await getApiBase(), 'https://abc.trycloudflare.com/api');
    await assert.rejects(() => setApiBase('http://ejemplo.com'));
    assert.equal(await resetApiBase(), DEFAULT_API_BASE);
    assert.equal(local.values.apiBase, undefined);
    assert.equal(await getApiBase(), DEFAULT_API_BASE);
  });
});
