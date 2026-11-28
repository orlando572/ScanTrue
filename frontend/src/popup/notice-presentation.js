import { formatDate, formatDay } from './history-presentation.js';
import { adminPhrase, llmPhrase, noticeTitle } from '../shared/notices.js';

export { badgeTextFor as unreadBadgeText } from '../shared/notices.js';

// «3 avisos sin leer», para lectores de pantalla y el título del icono.
export function unreadLabel(count) {
  if (!Number.isInteger(count) || count <= 0) return 'Sin avisos sin leer';
  return count === 1 ? '1 aviso sin leer' : `${count} avisos sin leer`;
}

export function bellLabel(count) {
  return Number.isInteger(count) && count > 0 ? `Notificaciones, ${unreadLabel(count)}` : 'Notificaciones';
}

export function presentNotice(notice) {
  const admin = notice?.tipo === 'comprobada_admin';
  const check = notice?.comprobacion ?? null;
  const preview = typeof notice?.vista_previa === 'string' && notice.vista_previa.trim() ? notice.vista_previa.trim() : null;
  const summary = typeof check?.resumen_llm === 'string' && check.resumen_llm.trim() ? check.resumen_llm.trim() : null;
  return {
    id: notice?.id,
    analysisId: typeof notice?.analisis_id === 'string' ? notice.analisis_id : null,
    kind: admin ? 'admin' : 'llm',
    kindLabel: admin ? 'Administrador' : 'LLM',
    title: noticeTitle(admin ? 'comprobada_admin' : 'comprobada_llm'),
    preview: preview ?? 'Noticia analizada',
    day: formatDay(notice?.creado_en),
    dateTime: formatDate(notice?.creado_en),
    unread: notice?.leido !== true,
    // Aviso del LLM: la frase de la conclusión y el resumen. Aviso del administrador: su decisión.
    conclusion: admin ? adminPhrase(check) : (llmPhrase(check?.conclusion_llm) ?? 'El LLM terminó la comprobación'),
    summary: admin ? null : summary,
  };
}

export function appendUniqueNotices(previous, incoming) {
  const seen = new Set(previous.map((item) => item.id));
  return [...previous, ...incoming.filter((item) => {
    if (!item || typeof item.id !== 'string' || !item.id || seen.has(item.id)) return false;
    seen.add(item.id);
    return true;
  })];
}

// Fila desplegable: una abierta a la vez. Abrir un aviso sin leer lo marca como leído y lo
// avisa en `markedRead` para que el panel lo confirme con el servidor.
export function expandNotice(state, id, { toggle = true } = {}) {
  const target = state.items.find((item) => item.id === id);
  if (!target) return { ...state, markedRead: null };
  if (toggle && state.expandedId === id) return { ...state, expandedId: null, markedRead: null };
  const unread = target.leido !== true;
  return {
    items: unread ? state.items.map((item) => (item.id === id ? { ...item, leido: true } : item)) : state.items,
    expandedId: id,
    markedRead: unread ? id : null,
  };
}

export function revertRead(items, id) {
  return items.map((item) => (item.id === id ? { ...item, leido: false } : item));
}

export function markAllRead(items) {
  return items.map((item) => (item.leido === true ? item : { ...item, leido: true }));
}

export function dropAnalysisNotices(items, analysisId) {
  return items.filter((item) => item.analisis_id !== analysisId);
}

// Estado de la pantalla a partir de la carga: invitado, error o lista (vacía o no).
export function noticesStatus({ error, guest, items }) {
  if (guest) return 'guest';
  if (error) return 'error';
  return items.length === 0 ? 'empty' : 'ready';
}
