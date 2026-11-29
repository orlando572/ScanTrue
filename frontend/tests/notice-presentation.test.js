import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  appendUniqueNotices, bellLabel, dropAnalysisNotices, expandNotice, markAllRead, noticesStatus,
  presentNotice, revertRead, unreadBadgeText, unreadLabel,
} from '../src/popup/notice-presentation.js';
import {
  badgeTextFor, parsePendingNotice, parsePushPayload, resultPhrase, urlBase64ToUint8Array,
} from '../src/shared/notices.js';

const llmNotice = {
  id: 'n1', analisis_id: 'a1', tipo: 'comprobada_llm', creado_en: '2026-11-28T15:04:05Z', leido: false,
  vista_previa: 'El ministro anunció una medida',
  comprobacion: { estado: 'comprobada_llm', conclusion_llm: 'contradicha', resumen_llm: 'Dos fuentes lo desmienten.' },
};
const adminNotice = {
  id: 'n2', analisis_id: 'a2', tipo: 'comprobada_admin', creado_en: '2026-11-28T16:00:00Z', leido: true,
  vista_previa: '',
  comprobacion: { estado: 'comprobada_admin', decision_admin: 'corregido', etiqueta_admin: 'real', conclusion_llm: 'contradicha' },
};

test('un aviso del sistema muestra título, resultado breve y resumen', () => {
  const shown = presentNotice(llmNotice);
  assert.equal(shown.title, 'Tu noticia fue verificada');
  assert.equal(shown.kind, 'llm');
  assert.equal(shown.conclusion, 'Es falsa según las fuentes');
  assert.equal(shown.summary, 'Dos fuentes lo desmienten.');
  assert.equal(shown.preview, 'El ministro anunció una medida');
  assert.equal(shown.unread, true);
  assert.equal(shown.analysisId, 'a1');
});

test('cada conclusión del LLM usa la frase del contrato', () => {
  const phrase = (conclusion) => presentNotice({ ...llmNotice, comprobacion: { conclusion_llm: conclusion } }).conclusion;
  assert.equal(phrase('respaldada'), 'Es verdadera según las fuentes');
  assert.equal(phrase('fuera_de_contexto'), 'Es engañosa según las fuentes');
  assert.equal(phrase('evidencia_insuficiente'), 'No se pudo comprobar');
  // Los valores nuevos del verificador dicen lo mismo que los viejos.
  assert.equal(phrase('verdadera'), 'Es verdadera según las fuentes');
  assert.equal(phrase('falsa'), 'Es falsa según las fuentes');
  assert.equal(phrase('enganosa'), 'Es engañosa según las fuentes');
  assert.equal(phrase('no_comprobada'), 'No se pudo comprobar');
  assert.equal(phrase(null), 'Ya fue verificada');
});

test('un aviso del administrador muestra su decisión y no el resumen del LLM', () => {
  const shown = presentNotice(adminNotice);
  assert.equal(shown.title, 'El equipo revisó tu noticia');
  assert.equal(shown.kind, 'admin');
  assert.equal(shown.conclusion, 'Es verdadera según el equipo');
  assert.equal(shown.summary, null);
  assert.equal(shown.preview, 'Noticia analizada');
  assert.equal(shown.unread, false);
  const approved = presentNotice({ ...adminNotice, comprobacion: { decision_admin: 'aprobado', etiqueta_admin: 'falsa' } });
  assert.equal(approved.conclusion, 'Es falsa según el equipo');
  assert.equal(presentNotice({ ...adminNotice, comprobacion: { decision_admin: 'aprobado' } }).conclusion, 'Revisada por el equipo');
});

test('el número del icono y su etiqueta accesible', () => {
  assert.equal(unreadBadgeText(0), '');
  assert.equal(unreadBadgeText(3), '3');
  assert.equal(unreadBadgeText(250), '99+');
  assert.equal(badgeTextFor(Number.NaN), '');
  assert.equal(unreadLabel(1), '1 aviso sin leer');
  assert.equal(unreadLabel(3), '3 avisos sin leer');
  assert.equal(bellLabel(3), 'Notificaciones, 3 avisos sin leer');
  assert.equal(bellLabel(0), 'Notificaciones');
});

test('desplegar un aviso sin leer lo marca como leído y baja a uno solo a la vez', () => {
  const state = { items: [llmNotice, { ...llmNotice, id: 'n3' }], expandedId: null };
  const opened = expandNotice(state, 'n1');
  assert.equal(opened.expandedId, 'n1');
  assert.equal(opened.markedRead, 'n1');
  assert.equal(opened.items[0].leido, true);
  assert.equal(opened.items[1].leido, false);
  // Abrir otro cierra el anterior; uno ya leído no vuelve a marcarse.
  const other = expandNotice(opened, 'n3');
  assert.equal(other.expandedId, 'n3');
  const again = expandNotice(other, 'n1');
  assert.equal(again.markedRead, null);
  // Tocar el mismo lo pliega.
  assert.equal(expandNotice(opened, 'n1').expandedId, null);
  // Un id desconocido no cambia nada.
  assert.equal(expandNotice(opened, 'x').markedRead, null);
});

test('abrir por foco no pliega un aviso ya abierto', () => {
  const state = { items: [llmNotice], expandedId: 'n1' };
  assert.equal(expandNotice(state, 'n1', { toggle: false }).expandedId, 'n1');
});

test('revertir, marcar todo y quitar los avisos de un análisis borrado', () => {
  const items = [llmNotice, adminNotice];
  assert.deepEqual(markAllRead(items).map((item) => item.leido), [true, true]);
  assert.equal(revertRead(markAllRead(items), 'n1')[0].leido, false);
  assert.deepEqual(dropAnalysisNotices(items, 'a1').map((item) => item.id), ['n2']);
});

test('la paginación no repite avisos', () => {
  const merged = appendUniqueNotices([llmNotice], [llmNotice, adminNotice, null, { id: '' }]);
  assert.deepEqual(merged.map((item) => item.id), ['n1', 'n2']);
});

test('estados de la pantalla: invitado, error, vacío y lista', () => {
  assert.equal(noticesStatus({ guest: true, error: '', items: [] }), 'guest');
  assert.equal(noticesStatus({ guest: false, error: 'falló', items: [] }), 'error');
  assert.equal(noticesStatus({ guest: false, error: '', items: [] }), 'empty');
  assert.equal(noticesStatus({ guest: false, error: '', items: [llmNotice] }), 'ready');
});

test('el aviso pendiente y el contenido del push se validan', () => {
  assert.deepEqual(parsePendingNotice({ avisoId: 'n1', analysisId: 'a1' }), { avisoId: 'n1', analysisId: 'a1' });
  assert.deepEqual(parsePendingNotice({}), { avisoId: null, analysisId: null });
  assert.equal(parsePendingNotice(null), null);
  const push = parsePushPayload({ aviso_id: 'n1', analisis_id: 'a1', tipo: 'comprobada_admin', titulo: 'T', cuerpo: 'C', no_leidos: 4 });
  assert.deepEqual(push, { avisoId: 'n1', analysisId: 'a1', title: 'T', body: 'C', unread: 4 });
  const empty = parsePushPayload(null);
  assert.equal(empty.title, 'Tu noticia fue comprobada');
  assert.equal(empty.unread, null);
});

test('la clave pública base64url se decodifica a bytes', () => {
  // Bytes 251, 255, 190: en base64 estándar «+/++»; en base64url «-_--» (sin relleno si no hace falta).
  assert.deepEqual([...urlBase64ToUint8Array('-_--')], [251, 255, 190]);
  // Con relleno omitido: «QQ» son los bytes de «A».
  assert.deepEqual([...urlBase64ToUint8Array('QQ')], [65]);
  assert.throws(() => urlBase64ToUint8Array(''), /Clave pública inválida/);
  assert.throws(() => urlBase64ToUint8Array(null), /Clave pública inválida/);
});

test('resultPhrase saca el resultado de la huella cuando faltan los campos de la comprobación', () => {
  assert.equal(resultPhrase({ tipo: 'comprobada_llm', huella: 'llm:contradicha' }), 'Es falsa según las fuentes');
  assert.equal(resultPhrase({ tipo: 'comprobada_llm', huella: 'llm:falsa' }), 'Es falsa según las fuentes');
  assert.equal(resultPhrase({ huella: 'admin:corregido:real' }), 'Es verdadera según el equipo');
  assert.equal(resultPhrase({ huella: 'admin:aprobado:falsa' }), 'Es falsa según el equipo');
  assert.equal(resultPhrase({ huella: 'llm:completada' }), 'Ya fue verificada');
  assert.equal(resultPhrase(), 'Ya fue verificada');
});
