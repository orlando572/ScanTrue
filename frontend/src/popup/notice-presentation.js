import { formatDate, formatDay } from './history-presentation.js';
import { resultPhrase } from '../shared/notices.js';

export { badgeTextFor as unreadBadgeText } from '../shared/notices.js';

// «3 avisos sin leer», para lectores de pantalla y el título del icono.
export function unreadLabel(count) {
  if (!Number.isInteger(count) || count <= 0) return 'Sin avisos sin leer';
  return count === 1 ? '1 aviso sin leer' : `${count} avisos sin leer`;
}

export function bellLabel(count) {
  return Number.isInteger(count) && count > 0 ? `Notificaciones, ${unreadLabel(count)}` : 'Notificaciones';
}

// Color del resultado según lo que dice: verde si es verdadera (fuentes o equipo), rojo si es falsa,
// naranja si es engañosa y gris si no se pudo comprobar. Otro texto conserva el color de siempre.
export function noticeTone(conclusion) {
  if (typeof conclusion !== 'string') return 'neutral';
  if (conclusion.startsWith('Es verdadera')) return 'real';
  if (conclusion.startsWith('Es falsa')) return 'false';
  if (conclusion.startsWith('Es engañosa')) return 'misleading';
  if (conclusion === 'No se pudo comprobar') return 'unverified';
  return 'neutral';
}

export function presentNotice(notice) {
  const admin = notice?.tipo === 'comprobada_admin';
  // Resultado breve («Es falsa según las fuentes» / «según el equipo»): es lo que dice el aviso.
  const conclusion = resultPhrase({ tipo: notice?.tipo, check: notice?.comprobacion ?? null });
  const preview = typeof notice?.vista_previa === 'string' && notice.vista_previa.trim() ? notice.vista_previa.trim() : null;
  return {
    id: notice?.id,
    analysisId: typeof notice?.analisis_id === 'string' ? notice.analisis_id : null,
    kind: admin ? 'admin' : 'llm',
    preview: preview ?? 'Noticia analizada',
    day: formatDay(notice?.creado_en),
    unread: notice?.leido !== true,
    conclusion,
    tone: noticeTone(conclusion),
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

// Abrir un aviso lo marca como leído: `markedRead` lleva su id (solo si estaba sin leer) para que
// el panel lo confirme con el servidor. Un id desconocido no cambia nada.
export function openNotice(items, id) {
  const target = items.find((item) => item.id === id);
  if (!target || target.leido === true) return { items, markedRead: null };
  return { items: items.map((item) => (item.id === id ? { ...item, leido: true } : item)), markedRead: id };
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
