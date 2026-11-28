import { test } from 'node:test';
import assert from 'node:assert/strict';
import { applyPreset, describeChange, formFromProvider, EMPTY_PROVIDER, isHttpUrl, latencyText, paramsToForm, validateParams, validateProvider } from '../src/lib/llm.js';

const ok = { ...EMPTY_PROVIDER, nombre: 'Groq', base_url: 'https://api.groq.com/openai/v1/', modelo: 'm1' };

test('la URL solo admite http y https', () => {
  assert.ok(isHttpUrl('http://localhost:8080/v1'));
  assert.ok(isHttpUrl(' https://api.groq.com '));
  for (const bad of ['', 'ftp://x.test', 'api.groq.com', 'javascript:alert(1)', 'http://']) assert.ok(!isHttpUrl(bad), bad);
});

const withKey = { ...ok, clave: 'sk-1234567890' };
const saved = { base_url: 'https://api.groq.com/openai/v1', tiene_clave: true, cuerpo_extra: null };

test('el formulario del proveedor valida y limpia', () => {
  const { errors, payload } = validateProvider({ ...withKey, clave: '  sk-1234567890 ' });
  assert.deepEqual(errors, {});
  assert.equal(payload.base_url, 'https://api.groq.com/openai/v1');
  assert.equal(payload.clave, 'sk-1234567890');
  assert.equal(validateProvider({ ...withKey, base_url: 'ftp://x' }).errors.base_url.includes('http'), true);
  assert.ok(validateProvider({ ...withKey, nombre: ' ' }).errors.nombre);
  assert.ok(validateProvider({ ...withKey, clave: 'corta' }).errors.clave);
});

test('al crear la clave es obligatoria; al editar, vacía conserva la actual', () => {
  assert.ok(validateProvider(ok).errors.clave);
  assert.equal(validateProvider(ok, { original: saved }).payload.clave, null);
  assert.ok(validateProvider(withKey, { keyAvailable: false }).errors.clave);
});

test('si cambia la URL de un proveedor con clave hay que escribir la clave de nuevo', () => {
  const moved = { ...ok, base_url: 'https://otro.test/v1' };
  assert.ok(validateProvider(moved, { original: saved }).errors.clave.includes('URL'));
  assert.ok(validateProvider({ ...moved, clave: 'sk-1234567890' }, { original: saved }).payload);
  // Solo la barra final no cuenta como cambio.
  assert.ok(validateProvider({ ...ok, base_url: 'https://api.groq.com/openai/v1/' }, { original: saved }).payload);
});

test('el interruptor de razonamiento y el cuerpo antiguo', () => {
  assert.equal(validateProvider({ ...withKey, sin_razonamiento: true }).payload.sin_razonamiento, true);
  assert.equal(validateProvider(withKey).payload.sin_razonamiento, false);
  const odd = { ...saved, cuerpo_extra: { otro: 1 } };
  assert.equal(validateProvider(ok, { original: odd }).payload.sin_razonamiento, null);
  assert.equal(validateProvider({ ...ok, sin_razonamiento: true }, { original: odd }).payload.sin_razonamiento, true);
  assert.equal(formFromProvider({ ...saved, nombre: 'g', modelo: 'm', cuerpo_extra: { thinking: { type: 'disabled' } } }).sin_razonamiento, true);
  assert.equal(formFromProvider({ ...saved, nombre: 'g', modelo: 'm' }).sin_razonamiento, false);
});

test('un preset rellena URL, modelo y el interruptor (GLM lo enciende)', () => {
  const glm = { id: 'glm', base_url: 'https://api.z.ai/api/paas/v4', modelo: 'glm-4.7-flash', cuerpo_extra: { thinking: { type: 'disabled' } } };
  const form = applyPreset(EMPTY_PROVIDER, glm);
  assert.deepEqual([form.nombre, form.base_url, form.modelo, form.sin_razonamiento], ['glm', glm.base_url, 'glm-4.7-flash', true]);
  const groq = applyPreset(form, { id: 'groq', base_url: 'https://api.groq.com/openai/v1', modelo: 'm', cuerpo_extra: null });
  assert.equal(groq.sin_razonamiento, false);
});

test('los parámetros se validan por rango', () => {
  const good = { max_tokens: '800', timeout_segundos: '60', verificacion_activa: true };
  assert.deepEqual(validateParams(good).payload, { max_tokens: 800, timeout_segundos: 60, verificacion_activa: true });
  for (const [field, value] of [['max_tokens', '10'], ['max_tokens', '800.5'], ['max_tokens', '9000'], ['timeout_segundos', '1'], ['timeout_segundos', '700'], ['timeout_segundos', 'abc']]) {
    assert.ok(validateParams({ ...good, [field]: value }).errors[field], `${field}=${value}`);
  }
});

test('el registro nunca muestra la clave, solo cambiada o borrada', () => {
  assert.equal(describeChange({ accion: 'crear_proveedor', detalle: { proveedor: 'A', clave: 'cambiada' } }), 'Creó el proveedor «A» (clave cambiada)');
  assert.equal(describeChange({ accion: 'editar_proveedor', detalle: { proveedor: 'A', campos: ['modelo'], clave: 'borrada por cambio de URL' } }), 'Editó «A»: modelo, clave borrada por cambio de URL');
  assert.equal(describeChange({ accion: 'activar_proveedor', detalle: { proveedor: 'A' } }), 'Activó el proveedor «A»');
  assert.equal(describeChange({ accion: 'borrar_proveedor', detalle: { proveedor: 'A', estaba_activo: true } }), 'Borró el proveedor «A» (estaba activo)');
  assert.equal(describeChange({ accion: 'cambiar_parametros', detalle: { campos: { max_tokens: { de: 800, a: 500 }, verificacion_activa: { de: true, a: false } } } }), 'Cambió parámetros: máximo de tokens 800 a 500, verificación apagada');
});

test('la latencia se muestra en ms o s', () => {
  assert.equal(latencyText(420), '420 ms');
  assert.equal(latencyText(1500), '1.5 s');
  assert.equal(latencyText(null), '');
});

test('sin parámetros guardados el formulario muestra lo efectivo, también el interruptor', () => {
  const form = paramsToForm({ max_tokens: 800, timeout_segundos: 30, verificacion_activa: null }, false);
  assert.deepEqual(form, { max_tokens: '800', timeout_segundos: '30', verificacion_activa: false });
  assert.equal(paramsToForm({ max_tokens: 800, timeout_segundos: 30, verificacion_activa: true }, false).verificacion_activa, true);
});
