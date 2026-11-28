// Piezas puras compartidas entre el service worker y el panel para los avisos (issue #20).

// Aviso pendiente de abrir: lo guarda el service worker al tocar la notificación del sistema.
export const PENDING_NOTICE_KEY = 'pendingNotice';
// Lo escribe el service worker al recibir un push: el panel abierto se pone al día sin recargar.
export const NOTICE_PUSHED_KEY = 'noticePushed';

const titles = {
  comprobada_llm: 'Tu noticia fue comprobada por el LLM',
  comprobada_admin: 'Un administrador revisó tu noticia',
};
const defaultBody = 'Abre ScanTrue para ver el resultado.';

export function noticeTitle(tipo) {
  return titles[tipo] ?? 'Tu noticia fue comprobada';
}

// La clave pública VAPID llega en base64url; `subscribe` la pide como bytes.
export function urlBase64ToUint8Array(value) {
  if (typeof value !== 'string' || !value.trim()) throw new Error('Clave pública inválida');
  const normalized = value.trim().replace(/-/g, '+').replace(/_/g, '/');
  const padded = normalized + '='.repeat((4 - (normalized.length % 4)) % 4);
  const raw = atob(padded);
  const bytes = new Uint8Array(raw.length);
  for (let index = 0; index < raw.length; index += 1) bytes[index] = raw.charCodeAt(index);
  return bytes;
}

// Texto del número sobre el icono de la extensión: vacío si no hay avisos sin leer.
export function badgeTextFor(count) {
  if (!Number.isFinite(count) || count <= 0) return '';
  const whole = Math.floor(count);
  return whole > 99 ? '99+' : String(whole);
}

function text(value) {
  return typeof value === 'string' && value.trim() ? value.trim() : null;
}

// Contenido del push: {aviso_id, analisis_id, tipo, titulo, cuerpo, no_leidos}. Siempre devuelve
// algo mostrable, porque una suscripción visible obliga a mostrar una notificación en cada push.
export function parsePushPayload(raw) {
  const data = raw && typeof raw === 'object' ? raw : {};
  return {
    avisoId: text(data.aviso_id),
    analysisId: text(data.analisis_id),
    title: text(data.titulo) ?? noticeTitle(data.tipo),
    body: text(data.cuerpo) ?? defaultBody,
    unread: Number.isInteger(data.no_leidos) && data.no_leidos >= 0 ? data.no_leidos : null,
  };
}

// Valor guardado en `chrome.storage` al tocar la notificación. Con o sin ids, abre Notificaciones.
export function parsePendingNotice(value) {
  if (!value || typeof value !== 'object') return null;
  return { avisoId: text(value.avisoId), analysisId: text(value.analysisId) };
}

const llmPhrases = {
  respaldada: 'Las fuentes la respaldan',
  contradicha: 'Las fuentes la contradicen',
  fuera_de_contexto: 'Está fuera de contexto',
  evidencia_insuficiente: 'No hay suficientes fuentes',
};

export function llmPhrase(conclusion) {
  return llmPhrases[conclusion] ?? null;
}

// Lo que decidió el administrador, con las palabras del contrato.
export function adminPhrase(check) {
  const label = { falsa: 'falsa', real: 'real' }[check?.etiqueta_admin];
  if (check?.decision_admin === 'aprobado') return label ? `Confirmó que es ${label}` : 'Confirmó la etiqueta';
  if (check?.decision_admin === 'corregido') return label ? `Corrigió la etiqueta a ${label}` : 'Corrigió la etiqueta';
  return null;
}
