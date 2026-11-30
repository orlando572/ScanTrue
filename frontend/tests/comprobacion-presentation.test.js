import { test } from 'node:test';
import assert from 'node:assert/strict';
import { presentCheckDetail, presentCheckStatus, presentHistoryDetail, presentHistoryItem } from '../src/popup/history-presentation.js';

const day = (iso) => new Intl.DateTimeFormat('es-PE', { day: 'numeric', month: 'short', year: 'numeric' }).format(new Date(iso));

test('la etiqueta de estado sigue la tabla de textos del contrato', () => {
  assert.equal(presentCheckStatus({ estado: 'pendiente', fecha: null }).label, 'Pendiente de verificar');
  assert.equal(presentCheckStatus({ estado: 'no_comprobada' }).label, 'No se pudo comprobar');
  const llm = presentCheckStatus({ estado: 'comprobada_llm', fecha: '2026-11-28T15:04:05Z' });
  assert.equal(llm.label, `Verificada · ${day('2026-11-28T15:04:05Z')}`);
  const admin = presentCheckStatus({ estado: 'comprobada_admin', fecha: '2026-11-28T15:04:05Z' });
  assert.equal(admin.label, `Verificada por el equipo · ${day('2026-11-28T15:04:05Z')}`);
  assert.equal(admin.state, 'comprobada_admin');
});

test('sin el campo o con un estado desconocido no se muestra nada', () => {
  assert.equal(presentCheckStatus(undefined), null);
  assert.equal(presentCheckStatus({ estado: 'otro' }), null);
  assert.equal(presentHistoryItem({ id: 'a', fecha: '2026-11-28T15:00:00Z' }).status, null);
  assert.equal(presentHistoryDetail({ id: 'a' }).check, null);
});

test('una comprobada sin fecha no inventa una', () => {
  assert.equal(presentCheckStatus({ estado: 'comprobada_llm', fecha: null }).label, 'Verificada');
});

test('el historial lleva el estado de cada análisis', () => {
  const item = presentHistoryItem({ id: 'a', comprobacion: { estado: 'comprobada_llm', fecha: '2026-11-28T15:04:05Z' } });
  assert.equal(item.status.label, 'Verificada');
  assert.equal(item.status.state, 'comprobada_llm');
  const admin = presentHistoryItem({ id: 'b', comprobacion: { estado: 'comprobada_admin', fecha: '2026-11-28T15:04:05Z' } });
  assert.equal(admin.status.label, 'Verificada por el equipo');
});

test('el bloque Comprobación del detalle: etiqueta, fecha, conclusión y resumen', () => {
  const llm = presentCheckDetail({ estado: 'comprobada_llm', fecha: '2026-11-28T15:04:05Z', conclusion_llm: 'respaldada', resumen_llm: ' Hay dos fuentes. ' });
  assert.equal(llm.label, 'Verificada');
  assert.equal('author' in llm, false);
  assert.equal(llm.conclusion, 'Es verdadera según las fuentes');
  assert.equal(llm.summary, 'Hay dos fuentes.');
  assert.ok(llm.date);
  const admin = presentCheckDetail({ estado: 'comprobada_admin', fecha: '2026-11-28T15:04:05Z', decision_admin: 'aprobado', etiqueta_admin: 'falsa', conclusion_llm: 'contradicha' });
  assert.equal(admin.label, 'Verificada por el equipo');
  assert.equal(admin.conclusion, 'Es falsa según el equipo');
  assert.equal(admin.llmConclusion, 'Es falsa según las fuentes');
  const pending = presentCheckDetail({ estado: 'pendiente', fecha: null });
  assert.equal(pending.date, null);
  assert.equal(pending.conclusion, null);
  // Conclusiones antiguas (v1): comprobada, pero sin conclusión de las fuentes.
  assert.equal(presentCheckDetail({ estado: 'comprobada_llm', conclusion_llm: null }).conclusion, null);
});
