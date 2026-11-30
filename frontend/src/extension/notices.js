import { ensureSession, renewSession } from './analysis.js';
import { apiFetch, getApiBase } from '../shared/server.js';

const PAGE_SIZE = 20;

export class NoticeError extends Error {
  constructor(message, code = null) {
    super(message);
    this.name = 'NoticeError';
    this.code = code;
  }
}

const GUEST_MESSAGE = 'Los avisos son solo para cuentas registradas. Inicia sesión para recibirlos.';

function checkId(id) {
  if (typeof id !== 'string' || !id) throw new NoticeError('Aviso inválido');
}

async function noticeRequest(path, { method = 'GET', body } = {}) {
  let session = await ensureSession();
  const apiBase = await getApiBase();
  const send = (token) => apiFetch(`${apiBase}${path}`, {
    method,
    headers: {
      Accept: 'application/json',
      Authorization: `Bearer ${token}`,
      ...(body === undefined ? {} : { 'Content-Type': 'application/json' }),
    },
    ...(body === undefined ? {} : { body: JSON.stringify(body) }),
    signal: AbortSignal.timeout(25_000),
  });
  const attempt = async (token) => {
    try { return await send(token); }
    catch { throw new NoticeError('No pudimos comunicarnos con la API local. Comprueba que esté encendida.'); }
  };
  let response = await attempt(session.access_token);
  if (response.status === 401 && session.refresh_token) {
    session = await renewSession(session);
    response = await attempt(session.access_token);
  }
  return response;
}

// Convierte un estado de error en el mensaje en español; los invitados reciben el código `guest`.
function failure(response, fallback) {
  if (response.status === 401) return new NoticeError('Tu sesión ya no está disponible.', 'session');
  if (response.status === 403) return new NoticeError(GUEST_MESSAGE, 'guest');
  return new NoticeError(fallback);
}

async function readJson(response, fallback) {
  if (!response.ok) throw failure(response, fallback);
  return response.json().catch(() => null);
}

function unreadFrom(data) {
  if (!Number.isInteger(data?.no_leidos) || data.no_leidos < 0) throw new NoticeError('Respuesta de avisos no reconocida');
  return data.no_leidos;
}

export async function listNotices(offset = 0) {
  if (!Number.isInteger(offset) || offset < 0) throw new NoticeError('Página de avisos inválida');
  const response = await noticeRequest(`/avisos?limit=${PAGE_SIZE}&offset=${offset}`);
  const data = await readJson(response, 'No pudimos cargar tus avisos.');
  if (!Array.isArray(data?.elementos)) throw new NoticeError('Respuesta de avisos no reconocida');
  const items = data.elementos.filter((item) => item && typeof item.id === 'string' && item.id);
  return {
    items,
    hasMore: items.length > 0 && data.hay_mas === true,
    nextOffset: offset + data.elementos.length,
    unread: Number.isInteger(data.no_leidos) && data.no_leidos >= 0 ? data.no_leidos : null,
  };
}

export async function getUnreadCount() {
  const response = await noticeRequest('/avisos/no-leidos');
  return unreadFrom(await readJson(response, 'No pudimos consultar tus avisos.'));
}

export async function markNoticeRead(id) {
  checkId(id);
  const response = await noticeRequest(`/avisos/${encodeURIComponent(id)}/leido`, { method: 'POST' });
  if (response.status === 404) throw new NoticeError('Este aviso ya no está disponible.', 'not_found');
  return unreadFrom(await readJson(response, 'No pudimos marcar el aviso como leído.'));
}

export async function markAllNoticesRead() {
  const response = await noticeRequest('/avisos/leidos', { method: 'POST' });
  return unreadFrom(await readJson(response, 'No pudimos marcar los avisos como leídos.'));
}

export async function getNoticePreferences() {
  const response = await noticeRequest('/avisos/preferencias');
  const data = await readJson(response, 'No pudimos consultar tus preferencias de avisos.');
  if (typeof data?.activos !== 'boolean') throw new NoticeError('Respuesta de preferencias no reconocida');
  return data.activos;
}

export async function setNoticePreferences(active) {
  if (typeof active !== 'boolean') throw new NoticeError('Preferencia inválida');
  const response = await noticeRequest('/avisos/preferencias', { method: 'PUT', body: { activos: active } });
  const data = await readJson(response, 'No pudimos guardar tu preferencia de avisos.');
  if (typeof data?.activos !== 'boolean') throw new NoticeError('Respuesta de preferencias no reconocida');
  return data.activos;
}

// Devuelve `null` si el servidor no tiene llaves VAPID (sin push: los avisos se ven al abrir el panel).
export async function getPushPublicKey() {
  const response = await noticeRequest('/avisos/push/clave');
  const data = await readJson(response, 'No pudimos consultar el servicio de notificaciones.');
  return typeof data?.clave_publica === 'string' && data.clave_publica.trim() ? data.clave_publica.trim() : null;
}

// `subscription` es el resultado de `PushSubscription.toJSON()`.
export async function savePushSubscription(subscription) {
  const endpoint = subscription?.endpoint;
  const p256dh = subscription?.keys?.p256dh;
  const auth = subscription?.keys?.auth;
  if (typeof endpoint !== 'string' || !endpoint || typeof p256dh !== 'string' || typeof auth !== 'string') {
    throw new NoticeError('Suscripción de notificaciones inválida');
  }
  const response = await noticeRequest('/avisos/push/suscripcion', {
    method: 'PUT', body: { endpoint, keys: { p256dh, auth } },
  });
  if (!response.ok) throw failure(response, 'No pudimos activar las notificaciones del sistema.');
  return true;
}

export async function deletePushSubscription(endpoint) {
  if (typeof endpoint !== 'string' || !endpoint) throw new NoticeError('Suscripción de notificaciones inválida');
  const response = await noticeRequest('/avisos/push/suscripcion', { method: 'DELETE', body: { endpoint } });
  if (!response.ok) throw failure(response, 'No pudimos desactivar las notificaciones del sistema.');
  return true;
}
