// Dirección del servidor (API) de ScanTrue. Por defecto es la API local; se puede cambiar desde
// el panel (Cuenta > Servidor) para usar una demo pública, p. ej. https://xxxx.trycloudflare.com/api.
export const DEFAULT_API_BASE = 'http://127.0.0.1:8000';
export const SERVER_KEY = 'apiBase';

const LOOPBACK = new Set(['127.0.0.1', 'localhost', '[::1]']);

// Devuelve la dirección normalizada (sin «/» final) o null si no es válida.
// https en cualquier host; http solo en la propia máquina.
export function normalizeApiBase(value) {
  if (typeof value !== 'string') return null;
  let url;
  try { url = new URL(value.trim()); } catch { return null; }
  if (url.username || url.password || url.search || url.hash) return null;
  if (url.protocol !== 'https:' && !(url.protocol === 'http:' && LOOPBACK.has(url.hostname))) return null;
  return `${url.origin}${url.pathname}`.replace(/\/+$/, '');
}

// Lee el ajuste en cada llamada, así un cambio se aplica sin reiniciar la extensión.
// Si no hay almacenamiento o el valor no es válido, se usa la API local.
export async function getApiBase() {
  try {
    const stored = (await globalThis.chrome?.storage?.local?.get(SERVER_KEY))?.[SERVER_KEY];
    return normalizeApiBase(stored) ?? DEFAULT_API_BASE;
  } catch {
    return DEFAULT_API_BASE;
  }
}

// Guarda la dirección y devuelve la forma normalizada; lanza si no es válida.
export async function setApiBase(value) {
  const base = normalizeApiBase(value);
  if (!base) throw new Error('Escribe una dirección https:// válida (p. ej. https://xxxx.trycloudflare.com/api).');
  if (base === DEFAULT_API_BASE) await chrome.storage.local.remove(SERVER_KEY);
  else await chrome.storage.local.set({ [SERVER_KEY]: base });
  return base;
}

export async function resetApiBase() {
  await chrome.storage.local.remove(SERVER_KEY);
  return DEFAULT_API_BASE;
}
