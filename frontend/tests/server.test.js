import { test } from 'node:test';
import assert from 'node:assert/strict';
import { API_HEADERS, DEFAULT_API_BASE, apiFetch, buildApiBaseDefine, getApiBase, normalizeApiBase } from '../src/shared/server.js';

test('apiFetch añade la cabecera de ngrok y respeta las del llamador', async () => {
  const original = globalThis.fetch;
  let received;
  globalThis.fetch = async (url, options) => { received = { url, options }; return {}; };
  try {
    await apiFetch('https://x/salud', { method: 'POST', headers: { Accept: 'application/json' } });
  } finally { globalThis.fetch = original; }
  assert.equal(received.options.method, 'POST');
  assert.deepEqual(received.options.headers, { ...API_HEADERS, Accept: 'application/json' });
});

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

test('sin compilar con SCANTRUE_API_BASE se usa la API local', async () => {
  assert.equal(await getApiBase(), DEFAULT_API_BASE);
});

test('buildApiBaseDefine normaliza la variable y falla si no es válida', () => {
  assert.equal(buildApiBaseDefine({}), '""');
  assert.equal(buildApiBaseDefine({ SCANTRUE_API_BASE: 'https://abc.trycloudflare.com/api/' }), '"https://abc.trycloudflare.com/api"');
  assert.throws(() => buildApiBaseDefine({ SCANTRUE_API_BASE: 'http://ejemplo.com' }));
});
