import { test } from 'node:test';
import assert from 'node:assert/strict';
import { applyPreset, describeChange, EMPTY_PROVIDER, isHttpUrl, latencyText, paramsToForm, validateParams, validateProvider } from '../src/lib/llm.js';

const ok = { ...EMPTY_PROVIDER, nombre: 'Groq', base_url: 'https://api.groq.com/openai/v1/', modelo: 'm1' };

test('la URL solo admite http y https', () => {
  assert.ok(isHttpUrl('http://localhost:8080/v1'));
  assert.ok(isHttpUrl(' https://api.groq.com '));
  for (const bad of ['', 'ftp://x.test', 'api.groq.com', 'javascript:alert(1)', 'http://']) assert.ok(!isHttpUrl(bad), bad);
});

test('el formulario del proveedor valida y limpia', () => {
  const { errors, payload } = validateProvider({ ...ok, clave: '  sk-1234567890 ' });
  assert.deepEqual(errors, {});
  assert.equal(payload.base_url, 'https://api.groq.com/openai/v1');
  assert.equal(payload.clave, 'sk-1234567890');
  assert.equal(validateProvider({ ...ok, base_url: 'ftp://x' }).errors.base_url.includes('http'), true);
  assert.ok(validateProvider({ ...ok, nombre: ' ' }).errors.nombre);
  assert.ok(validateProvider({ ...ok, clave: 'corta' }).errors.clave);
  assert.equal(validateProvider({ ...ok }).payload.clave, null);
});

test('sin llave de cifrado no se acepta una clave nueva, pero el resto sí', () => {
  assert.ok(validateProvider({ ...ok, clave: 'sk-1234567890' }, { keyAvailable: false }).errors.clave);
  assert.ok(validateProvider(ok, { keyAvailable: false }).payload);
  assert.ok(validateProvider({ ...ok, clave: 'sk-1234567890', borrar_clave: true }).errors.clave);
  assert.equal(validateProvider({ ...ok, borrar_clave: true }).payload.borrar_clave, true);
});

test('el cuerpo extra debe ser un objeto JSON sin claves reservadas', () => {
  assert.deepEqual(validateProvider({ ...ok, cuerpo_extra: '{"thinking": {"type": "disabled"}}' }).payload.cuerpo_extra, { thinking: { type: 'disabled' } });
  for (const bad of ['[1]', '"x"', '{no', '{"model": "x"}']) assert.ok(validateProvider({ ...ok, cuerpo_extra: bad }).errors.cuerpo_extra, bad);
});

test('un preset rellena URL, modelo y cuerpo extra', () => {
  const glm = { id: 'glm', base_url: 'https://api.z.ai/api/paas/v4', modelo: 'glm-4.7-flash', cuerpo_extra: { thinking: { type: 'disabled' } } };
  const form = applyPreset(EMPTY_PROVIDER, glm);
  assert.deepEqual([form.nombre, form.base_url, form.modelo], ['glm', glm.base_url, 'glm-4.7-flash']);
  assert.equal(JSON.parse(form.cuerpo_extra).thinking.type, 'disabled');
  // El preset local no trae URL: se conserva la escrita.
  assert.equal(applyPreset({ ...ok }, { id: 'local', base_url: '', modelo: 'qwen' }).base_url, ok.base_url);
});

test('los parámetros se validan por rango', () => {
  const good = { temperatura: '0.3', max_tokens: '800', timeout_segundos: '60', verificacion_activa: true };
  assert.deepEqual(validateParams(good).payload, { temperatura: 0.3, max_tokens: 800, timeout_segundos: 60, verificacion_activa: true });
  for (const [field, value] of [['temperatura', '2.5'], ['temperatura', '-1'], ['temperatura', ''], ['max_tokens', '10'], ['max_tokens', '800.5'], ['max_tokens', '9000'], ['timeout_segundos', '1'], ['timeout_segundos', '700'], ['timeout_segundos', 'abc']]) {
    assert.ok(validateParams({ ...good, [field]: value }).errors[field], `${field}=${value}`);
  }
});

test('el registro nunca muestra la clave, solo cambiada o borrada', () => {
  assert.equal(describeChange({ accion: 'crear_proveedor', detalle: { proveedor: 'A', clave: 'cambiada' } }), 'Creó el proveedor «A» (clave cambiada)');
  assert.equal(describeChange({ accion: 'editar_proveedor', detalle: { proveedor: 'A', campos: ['modelo'], clave: 'borrada' } }), 'Editó «A»: modelo, clave borrada');
  assert.equal(describeChange({ accion: 'activar_proveedor', detalle: { proveedor: 'A' } }), 'Activó el proveedor «A»');
  assert.equal(describeChange({ accion: 'borrar_proveedor', detalle: { proveedor: 'A', estaba_activo: true } }), 'Borró el proveedor «A» (estaba activo)');
  assert.equal(describeChange({ accion: 'cambiar_parametros', detalle: { campos: { temperatura: { de: 0, a: 1 }, verificacion_activa: { de: true, a: false } } } }), 'Cambió parámetros: temperatura 0 a 1, verificación apagada');
});

test('la latencia se muestra en ms o s', () => {
  assert.equal(latencyText(420), '420 ms');
  assert.equal(latencyText(1500), '1.5 s');
  assert.equal(latencyText(null), '');
});

test('sin parámetros guardados el formulario muestra lo efectivo, también el interruptor', () => {
  const form = paramsToForm({ temperatura: 0, max_tokens: 800, timeout_segundos: 30, verificacion_activa: null }, false);
  assert.deepEqual(form, { temperatura: '0', max_tokens: '800', timeout_segundos: '30', verificacion_activa: false });
  assert.equal(paramsToForm({ temperatura: 0, max_tokens: 800, timeout_segundos: 30, verificacion_activa: true }, false).verificacion_activa, true);
});
