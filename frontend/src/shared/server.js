// Dirección del servidor (API) de ScanTrue. Se fija al compilar la extensión: por defecto la API
// local; `SCANTRUE_API_BASE=https://xxxx.trycloudflare.com/api npm run build` la apunta a una demo
// pública (lo hace `./levantar.sh --publico`). Vite y esbuild sustituyen __SCANTRUE_API_BASE__.
/* global __SCANTRUE_API_BASE__ */
export const DEFAULT_API_BASE = 'http://127.0.0.1:8000';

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

// Valor para `define` de Vite y esbuild a partir de SCANTRUE_API_BASE; falla si no es válido.
export function buildApiBaseDefine(env = process.env) {
  const raw = env.SCANTRUE_API_BASE?.trim();
  if (!raw) return JSON.stringify('');
  const base = normalizeApiBase(raw);
  if (!base) throw new Error(`SCANTRUE_API_BASE no es válida (https:// o http local): ${raw}`);
  return JSON.stringify(base);
}

const BUILD_API_BASE = typeof __SCANTRUE_API_BASE__ === 'string' ? __SCANTRUE_API_BASE__ : '';
export const API_BASE = normalizeApiBase(BUILD_API_BASE) ?? DEFAULT_API_BASE;

// Asíncrona para no cambiar a quienes la llaman.
export async function getApiBase() {
  return API_BASE;
}

// ngrok muestra una página de aviso a las peticiones de un navegador salvo que lleven esta cabecera
// (vale cualquier valor). Es inocua contra la API local o un túnel de Cloudflare.
export const API_HEADERS = { 'ngrok-skip-browser-warning': '1' };

// `fetch` hacia la API de ScanTrue con las cabeceras comunes; las de `options.headers` mandan.
export function apiFetch(url, options = {}) {
  return fetch(url, { ...options, headers: { ...API_HEADERS, ...options.headers } });
}
