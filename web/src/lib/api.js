// Cliente de la API de ScanTrue. Las rutas /publico no llevan sesión; las de /admin usan
// la sesión del administrador (solo en sessionStorage: se pierde al cerrar la pestaña).
export const API_BASE = (import.meta.env?.VITE_API_BASE ?? 'http://127.0.0.1:8000').replace(/\/$/, '');

// ngrok muestra una página de aviso a las peticiones de un navegador salvo que lleven esta cabecera.
export const API_HEADERS = { 'ngrok-skip-browser-warning': '1' };

const SESSION_KEY = 'scantrue.admin';
const listeners = new Set();

export class ApiError extends Error {
  constructor(status, code, message) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

function messageFrom(data, fallback) {
  const detail = data?.detail;
  if (typeof detail?.mensaje === 'string' && detail.mensaje.trim()) return detail.mensaje;
  if (typeof detail === 'string' && detail.trim()) return detail;
  return fallback;
}

async function send(path, { method = 'GET', body, token, signal, timeout = 20_000 } = {}) {
  const limit = AbortSignal.timeout(timeout);
  let response;
  try {
    response = await fetch(`${API_BASE}${path}`, {
      method,
      headers: {
        ...API_HEADERS,
        Accept: 'application/json',
        ...(body === undefined ? {} : { 'Content-Type': 'application/json' }),
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      },
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: signal ? AbortSignal.any([signal, limit]) : limit,
    });
  } catch (error) {
    if (error?.name === 'AbortError') throw error;
    throw new ApiError(0, 'sin_conexion', 'No pudimos comunicarnos con la API de ScanTrue. Comprueba que esté encendida.');
  }
  return response;
}

async function parse(response) {
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    throw new ApiError(
      response.status,
      data?.detail?.codigo ?? null,
      messageFrom(data, response.status === 404 ? 'No encontramos lo que buscabas.' : 'No pudimos completar la solicitud.'),
    );
  }
  return data;
}

export function query(params) {
  const search = new URLSearchParams();
  Object.entries(params ?? {}).forEach(([key, value]) => {
    if (value !== null && value !== undefined && value !== '') search.set(key, String(value));
  });
  const text = search.toString();
  return text ? `?${text}` : '';
}

export async function publicApi(path, options) {
  return parse(await send(path, options));
}

// ── Análisis desde la web ─────────────────────────────────────────
// Quien pega un texto en la portada no necesita cuenta: la API da una sesión de invitado
// (la misma que usa la extensión), que se guarda solo en esta pestaña.

const GUEST_KEY = 'scantrue.invitado';

function readGuest() {
  try {
    const session = JSON.parse(sessionStorage.getItem(GUEST_KEY) ?? 'null');
    return session?.access_token ? session : null;
  } catch { return null; }
}

function storeGuest(data) {
  const session = {
    access_token: data.access_token,
    refresh_token: data.refresh_token,
    expiresAt: Date.now() + Number(data.expires_in ?? 0) * 1000,
  };
  try { sessionStorage.setItem(GUEST_KEY, JSON.stringify(session)); } catch { /* Sin almacenamiento dura lo que la página. */ }
  return session;
}

function forgetGuest() {
  try { sessionStorage.removeItem(GUEST_KEY); } catch { /* Nada que borrar. */ }
}

async function guestSession(signal) {
  const saved = readGuest();
  if (saved && saved.expiresAt > Date.now() + 60_000) return saved;
  if (saved?.refresh_token) {
    try {
      return storeGuest(await parse(await send('/sesiones/renovar', { method: 'POST', body: { refresh_token: saved.refresh_token }, signal })));
    } catch (error) {
      if (!(error instanceof ApiError) || error.status === 0) throw error;
      forgetGuest();
    }
  }
  return storeGuest(await parse(await send('/invitados', { method: 'POST', signal })));
}

// Llama a la API con la sesión de invitado; si caducó, pide otra y repite la llamada una vez.
// Los modelos pueden tardar: quien analiza pasa un tiempo de espera mayor que el de las lecturas.
async function guestRequest(path, { signal, ...options } = {}) {
  const attempt = async () => {
    const session = await guestSession(signal);
    return send(path, { ...options, token: session.access_token, signal });
  };
  let response = await attempt();
  if (response.status === 401) {
    forgetGuest();
    response = await attempt();
  }
  return parse(response);
}

// Analiza un texto con el mismo endpoint que la extensión y devuelve la respuesta de la API.
export function analyzeText(text, { signal } = {}) {
  return guestRequest('/analisis', { method: 'POST', body: { texto: text }, timeout: 45_000, signal });
}

// «¿Estás de acuerdo?»: lo que esta pestaña votó en un análisis (true, false o null si no votó).
// Sin sesión de invitado guardada no hay voto que buscar: no se crea una cuenta solo por mirar.
export async function getMyVote(analysisId, { signal } = {}) {
  if (!readGuest()) return null;
  try {
    const data = await guestRequest(`/analisis/${analysisId}/voto`, { signal });
    return typeof data?.de_acuerdo === 'boolean' ? data.de_acuerdo : null;
  } catch (error) {
    if (error instanceof ApiError && error.status !== 0) return null;
    throw error;
  }
}

// Vota (o cambia el voto) y devuelve lo que quedó guardado. Aquí sí se crea el invitado si hace falta.
export async function sendVote(analysisId, agree, { signal } = {}) {
  const data = await guestRequest(`/analisis/${analysisId}/voto`, { method: 'PUT', body: { de_acuerdo: agree }, signal });
  return data?.de_acuerdo;
}

// Palabras resaltadas: cuánto empuja cada palabra el resultado hacia «falso» o «verdadero».
// Se piden al pulsar el botón (los modelos recalculan unos 200 textos, ~1 s con GPU), con sesión de invitado.
export function getHighlight(analysisId, { signal } = {}) {
  return guestRequest(`/analisis/${analysisId}/resaltado`, { timeout: 60_000, signal });
}

// ── Sesión del administrador ──────────────────────────────────────

export function getSession() {
  try {
    const session = JSON.parse(sessionStorage.getItem(SESSION_KEY) ?? 'null');
    return session?.access_token ? session : null;
  } catch { return null; }
}

function storeSession(session) {
  try {
    if (session) sessionStorage.setItem(SESSION_KEY, JSON.stringify(session));
    else sessionStorage.removeItem(SESSION_KEY);
  } catch { /* Sin almacenamiento la sesión dura lo que la página. */ }
  listeners.forEach((listener) => listener(session));
}

export function onSessionChange(listener) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

function sessionFrom(data, email) {
  return {
    access_token: data.access_token,
    refresh_token: data.refresh_token,
    expiresAt: Date.now() + Number(data.expires_in ?? 0) * 1000,
    correo: email,
  };
}

let renewing = null;

async function renew(session) {
  renewing ??= (async () => {
    try {
      const data = await parse(await send('/sesiones/renovar', {
        method: 'POST', body: { refresh_token: session.refresh_token },
      }));
      const renewed = sessionFrom(data, session.correo);
      storeSession(renewed);
      return renewed;
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) storeSession(null);
      throw error;
    } finally { renewing = null; }
  })();
  return renewing;
}

async function adminSend(path, options) {
  let session = getSession();
  if (!session) throw new ApiError(401, 'sesion_requerida', 'Inicia sesión como administrador.');
  if (session.expiresAt < Date.now() + 30_000 && session.refresh_token) session = await renew(session);
  let response = await send(path, { ...options, token: session.access_token });
  if (response.status === 401 && session.refresh_token) {
    session = await renew(session);
    response = await send(path, { ...options, token: session.access_token });
  }
  if (response.status === 401) storeSession(null);
  return response;
}

export async function adminApi(path, options) {
  return parse(await adminSend(path, options));
}

// Sube un archivo grande (un ZIP de modelo) como cuerpo crudo, con progreso de 0 a 1.
// Usa XMLHttpRequest porque fetch no informa del progreso de subida.
function upload(path, file, token, onProgress) {
  return new Promise((resolve, reject) => {
    const request = new XMLHttpRequest();
    request.open('POST', `${API_BASE}${path}`);
    Object.entries(API_HEADERS).forEach(([name, value]) => request.setRequestHeader(name, value));
    request.setRequestHeader('Accept', 'application/json');
    request.setRequestHeader('Content-Type', 'application/zip');
    request.setRequestHeader('Authorization', `Bearer ${token}`);
    request.upload.onprogress = (event) => { if (event.lengthComputable) onProgress?.(event.loaded / event.total); };
    request.onload = () => resolve(new Response(request.responseText, { status: request.status }));
    request.onerror = () => reject(new ApiError(0, 'sin_conexion', 'No pudimos comunicarnos con la API de ScanTrue. Comprueba que esté encendida.'));
    request.send(file);
  });
}

export async function adminUpload(path, file, onProgress) {
  let session = getSession();
  if (!session) throw new ApiError(401, 'sesion_requerida', 'Inicia sesión como administrador.');
  if (session.expiresAt < Date.now() + 30_000 && session.refresh_token) session = await renew(session);
  let response = await upload(path, file, session.access_token, onProgress);
  if (response.status === 401 && session.refresh_token) {
    session = await renew(session);
    response = await upload(path, file, session.access_token, onProgress);
  }
  if (response.status === 401) storeSession(null);
  return parse(response);
}

// Descarga con sesión (el CSV de un dataset): devuelve el archivo y su nombre.
export async function adminDownload(path) {
  const response = await adminSend(path, { timeout: 60_000 });
  if (!response.ok) await parse(response);
  const name = /filename="([^"]+)"/.exec(response.headers.get('Content-Disposition') ?? '')?.[1];
  return { blob: await response.blob(), name: name ?? 'scantrue_dataset.csv' };
}

export async function login(email, password) {
  const data = await parse(await send('/sesiones', {
    method: 'POST', body: { correo: email, contrasena: password },
  }));
  const session = sessionFrom(data.sesion, email);
  // Solo las cuentas con rol de administrador pueden quedarse con la sesión.
  const check = await send('/admin/yo', { token: session.access_token });
  if (!check.ok) {
    await send('/sesiones/cerrar', { method: 'POST', token: session.access_token }).catch(() => {});
    if (check.status === 403) throw new ApiError(403, 'no_es_admin', 'Esta cuenta no tiene acceso de administrador.');
    await parse(check);
  }
  storeSession(session);
  return session;
}

export async function logout() {
  const session = getSession();
  storeSession(null);
  if (session) await send('/sesiones/cerrar', { method: 'POST', token: session.access_token }).catch(() => {});
}
