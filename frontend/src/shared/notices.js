// Piezas puras compartidas entre el service worker y el panel para los avisos (issue #20).

// Aviso pendiente de abrir: lo guarda el service worker al tocar la notificación del sistema.
export const PENDING_NOTICE_KEY = 'pendingNotice';
// Lo escribe el service worker al recibir un push: el panel abierto se pone al día sin recargar.
export const NOTICE_PUSHED_KEY = 'noticePushed';

const titles = {
  comprobada_llm: 'Tu noticia fue verificada',
  comprobada_admin: 'El equipo revisó tu noticia',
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

// Resultado breve de la verificación en fuentes. Acepta los valores nuevos del verificador y los
// viejos (contrato del issue #20), porque los avisos ya guardados conservan los viejos.
const systemPhrases = {
  verdadera: 'Es verdadera según las fuentes',
  respaldada: 'Es verdadera según las fuentes',
  falsa: 'Es falsa según las fuentes',
  contradicha: 'Es falsa según las fuentes',
  enganosa: 'Es engañosa según las fuentes',
  fuera_de_contexto: 'Es engañosa según las fuentes',
  no_comprobada: 'No se pudo comprobar',
  evidencia_insuficiente: 'No se pudo comprobar',
};

// Texto cuando no se sabe el resultado (registro viejo o sin conclusión).
export const NOTICE_FALLBACK = 'Ya fue verificada';

export function llmPhrase(conclusion) {
  return systemPhrases[conclusion] ?? null;
}

// Lo que dejó el administrador según su etiqueta final.
export function adminPhrase(check) {
  const label = { falsa: 'falsa', real: 'verdadera', verdadera: 'verdadera' }[check?.etiqueta_admin];
  if (label) return `Es ${label} según el equipo`;
  if (check?.decision_admin === 'aprobado' || check?.decision_admin === 'corregido') return 'Revisada por el equipo';
  return null;
}

// Resultado breve de un aviso o de una comprobación a partir de la `huella` (`llm:contradicha`,
// `admin:corregido:real`) o, si no hay, de los campos de `comprobacion`.
export function resultPhrase({ tipo, huella, check } = {}) {
  const parts = typeof huella === 'string' ? huella.split(':') : [];
  const admin = tipo === 'comprobada_admin' || check?.estado === 'comprobada_admin' || parts[0] === 'admin';
  if (admin) {
    const fromCheck = adminPhrase(check);
    if (fromCheck) return fromCheck;
    return adminPhrase({ etiqueta_admin: parts[2], decision_admin: parts[1] }) ?? NOTICE_FALLBACK;
  }
  return llmPhrase(check?.conclusion_llm) ?? llmPhrase(parts[1]) ?? NOTICE_FALLBACK;
}
