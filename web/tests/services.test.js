import { test } from 'node:test';
import assert from 'node:assert/strict';
import { presentLlmStatus, serviceLights } from '../src/lib/services.js';

const data = {
  estado: 'ok', modelos: { bilstm: true, mbert: true }, supabase_configurado: true,
  blockchain: { configurada: true, conectada: true }, llm: { configurado: true, disponible: true },
};
const lights = (overrides = {}, state = 'ok') => serviceLights({ health: state, data: { ...data, ...overrides }, latency: 12 });
const llmOf = (list) => list.find((light) => light.key === 'llm');

test('la tira de la web tiene cinco luces y la última es la verificación', () => {
  const shown = lights();
  assert.deepEqual(shown.map((light) => light.key), ['bilstm', 'mbert', 'cuentas', 'cadena', 'llm']);
  assert.ok(shown.every((light) => light.state === 'ok'));
});

test('cada luz funcionando usa el color de la web de su servicio', () => {
  const shown = lights();
  assert.equal(llmOf(shown).color, 'var(--color-blue)');
  assert.equal(shown[0].color, 'var(--color-acid)');
  assert.equal(new Set(shown.map((light) => light.color)).size, 5);
});

test('verificación disponible, caída y desactivada se distinguen por color y por texto', () => {
  const up = llmOf(lights());
  const down = llmOf(lights({ llm: { configurado: true, disponible: false } }));
  const off = llmOf(lights({ llm: { configurado: false, disponible: false } }));
  assert.deepEqual([up.label, down.label, off.label], [
    'Verificación por fuentes: disponible', 'Verificación por fuentes: no disponible', 'Verificación por fuentes: desactivada',
  ]);
  assert.deepEqual([up.state, down.state, off.state], ['ok', 'down', 'off']);
  assert.equal(down.color, 'var(--color-false)');
  assert.equal(off.color, 'var(--color-muted)');
  assert.notEqual(down.color, off.color);
});

test('al quitar la clave o apagar el LLM, la luz cambia y las demás no', () => {
  const others = (list) => list.filter((light) => light.key !== 'llm').map((light) => [light.state, light.color]);
  const base = others(lights());
  assert.deepEqual(others(lights({ llm: { configurado: true, disponible: false } })), base);
  assert.deepEqual(others(lights({ llm: { configurado: false, disponible: false } })), base);
});

test('sin conexión con la API, o comprobando, la luz sigue a las demás', () => {
  const offline = serviceLights({ health: 'unavailable', data: null, latency: null });
  assert.ok(offline.every((light) => light.state === 'down'));
  const checking = serviceLights({ health: 'checking', data: null, latency: null });
  assert.ok(checking.every((light) => light.state === 'checking' && light.color === null));
});

test('una API sin el campo llm se ve en ámbar, no como verificación funcionando', () => {
  const { llm, ...old } = data;
  const light = llmOf(serviceLights({ health: 'ok', data: old, latency: 12 }));
  assert.equal(light.state, 'unknown');
  assert.equal(light.color, '#ffb21e');
});

test('el aviso de la página Analizar: solo cuando la verificación está caída o desactivada', () => {
  const at = (llm, health = 'ok') => presentLlmStatus({ ...data, llm }, health).notice;
  assert.equal(at({ configurado: true, disponible: true }), null);
  assert.match(at({ configurado: true, disponible: false }), /resultado rápido funciona y la verificación se hará después/);
  assert.match(at({ configurado: false, disponible: false }), /desactivada. El resultado rápido funciona igual/);
  assert.equal(presentLlmStatus(null, 'unavailable').notice, null);
  assert.equal(presentLlmStatus(undefined, undefined).notice, null);
});

test('el estado se calcula solo con lo que ya trae /salud: no hay otra consulta', async () => {
  const original = globalThis.fetch;
  let calls = 0;
  globalThis.fetch = async () => { calls += 1; throw new Error('no debería consultar nada'); };
  try {
    serviceLights({ health: 'ok', data, latency: 1 });
    presentLlmStatus(data, 'ok');
    assert.equal(calls, 0);
  } finally {
    globalThis.fetch = original;
  }
});
