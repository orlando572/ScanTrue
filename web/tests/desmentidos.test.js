import { test } from 'node:test';
import assert from 'node:assert/strict';
import { presentAnalysis } from '../src/lib/presentation.js';

const refuted = {
  id: '3f9a2c10-0000-4000-8000-000000000000',
  fecha: '2026-11-28T15:00:00Z',
  dominio: 'diario.pe',
  url: 'https://diario.pe/nota',
  fragmentos: ['Una noticia falsa.'],
  fragmentos_total: 1,
  palabras: 120,
  texto_recortado: false,
  probabilidad_falsa: 0.91,
  comparacion: 'coinciden',
  estado_blockchain: 'confirmado',
  resultados: {
    bilstm: { modelo: 'bilstm', estado: 'ok', clase: 'falsa', probabilidad_falsa: 0.9 },
    mbert: { modelo: 'mbert', estado: 'ok', clase: 'falsa', probabilidad_falsa: 0.92 },
  },
  verificacion_web: null,
  consultas: 12,
};

test('un desmentido muestra cuántas veces se consultó', () => {
  const view = presentAnalysis(refuted);
  assert.equal(view.consultations, '12 consultas');
  assert.equal(view.level.value, 91);
  assert.equal(view.tone, 'very-high');
  assert.equal(view.id, refuted.id);
});

test('una sola consulta va en singular y los miles con separador', () => {
  assert.equal(presentAnalysis({ ...refuted, consultas: 1 }).consultations, '1 consulta');
  assert.equal(presentAnalysis({ ...refuted, consultas: 1234 }).consultations, '1,234 consultas');
});

test('un análisis normal no muestra consultas', () => {
  const { consultas, ...regular } = refuted;
  assert.equal(presentAnalysis(regular).consultations, null);
  assert.equal(presentAnalysis({ ...refuted, consultas: 'muchas' }).consultations, null);
});

test('la vista de un desmentido no lleva datos de quien lo consultó', () => {
  const view = presentAnalysis({ ...refuted, usuario_id: 'u-1', correo: 'a@b.c' });
  assert.equal(JSON.stringify(view).includes('u-1'), false);
  assert.equal(JSON.stringify(view).includes('a@b.c'), false);
});
