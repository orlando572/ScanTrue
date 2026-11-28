// Palabras resaltadas (issue #21): de la respuesta de `GET /analisis/{id}/resaltado` a trozos de texto
// que la extensión y la web pintan igual. Cada palabra con peso se gradúa respecto al mayor peso
// del texto: así un texto con pesos pequeños también muestra qué palabras pesan más.

export const HIGHLIGHT_QUESTION = 'Palabras que más pesan';

// Por debajo del primer umbral la palabra no se marca; los otros dos separan la intensidad.
const LEVEL_LIMITS = [0.15, 0.4, 0.7];

export const HIGHLIGHT_LEGEND = [
  { key: 'false', label: 'Empuja hacia «falso»', hint: 'rojo, subrayado continuo' },
  { key: 'true', label: 'Empuja hacia «verdadero»', hint: 'verde, subrayado punteado' },
];
export const HIGHLIGHT_LEGEND_NOTE = 'Más intenso = pesa más. Sin color: pesa poco. Pasa el cursor para ver el valor.';

// 1 (leve), 2 o 3 (fuerte); 0 si no llega a marcarse.
export function highlightLevel(ratio) {
  if (!Number.isFinite(ratio) || ratio < LEVEL_LIMITS[0]) return 0;
  if (ratio < LEVEL_LIMITS[1]) return 1;
  if (ratio < LEVEL_LIMITS[2]) return 2;
  return 3;
}

function signed(value) {
  const text = Math.abs(value).toFixed(2).replace('.', ',');
  return `${value < 0 ? '−' : '+'}${text}`;
}

export function weightTitle(weight) {
  if (!Number.isFinite(weight) || weight === 0) return 'No cambia el resultado';
  return `${weight > 0 ? 'Empuja hacia «falso»' : 'Empuja hacia «verdadero»'}: ${signed(weight)}`;
}

function validWords(text, words) {
  let end = 0;
  for (const word of words) {
    if (!Number.isInteger(word?.inicio) || !Number.isInteger(word?.fin)
      || word.inicio < end || word.fin <= word.inicio || word.fin > text.length
      || !Number.isFinite(word.peso)) return false;
    end = word.fin;
  }
  return true;
}

// Trozos en orden que juntos son exactamente el texto:
//   { kind: 'plain' | 'word' | 'unread', text, tone?: 'false' | 'true', level?, title? }
// Devuelve null si la respuesta no es coherente con el texto: no se pinta nada a medias.
export function presentHighlight(highlight) {
  const text = highlight?.texto;
  const words = highlight?.palabras;
  if (typeof text !== 'string' || !text || !Array.isArray(words) || !validWords(text, words)) return null;
  const scale = Number.isFinite(highlight.escala) && highlight.escala > 0
    ? highlight.escala
    : Math.max(0, ...words.map((word) => Math.abs(word.peso)));
  const readUntil = Number.isInteger(highlight.leido_hasta) ? Math.min(highlight.leido_hasta, text.length) : text.length;

  const segments = [];
  const push = (segment) => {
    const last = segments[segments.length - 1];
    if (segment.kind === 'plain' && last?.kind === 'plain') last.text += segment.text;
    else if (segment.text) segments.push(segment);
  };
  let cursor = 0;
  for (const word of words) {
    push({ kind: 'plain', text: text.slice(cursor, word.inicio) });
    const slice = text.slice(word.inicio, word.fin);
    const level = scale > 0 ? highlightLevel(Math.abs(word.peso) / scale) : 0;
    if (level === 0) push({ kind: 'plain', text: slice });
    else push({ kind: 'word', text: slice, tone: word.peso > 0 ? 'false' : 'true', level, title: weightTitle(word.peso) });
    cursor = word.fin;
  }
  const rest = text.slice(cursor);
  const readTail = Math.max(0, readUntil - cursor);
  push({ kind: 'plain', text: rest.slice(0, readTail) });
  push({ kind: 'unread', text: rest.slice(readTail), title: 'Los modelos no leyeron esta parte del texto.' });
  return segments;
}

export function highlightClass(segment) {
  if (segment.kind === 'word') return `hl hl--${segment.tone}-${segment.level}`;
  if (segment.kind === 'unread') return 'hl-unread';
  return undefined;
}

// Mensaje para quien pidió el resaltado; `error` trae `status` (web) o el texto ya en español (extensión).
export function highlightError(error) {
  if (error?.status === 404) return 'Este análisis ya no está disponible.';
  if (error?.status === 422) return 'El texto es demasiado corto para resaltar palabras.';
  if (error?.status === 503) return 'Los modelos no están disponibles ahora. Inténtalo en un momento.';
  if (error?.status === 401) return 'No pudimos iniciar tu sesión. Inténtalo de nuevo.';
  if (typeof error?.message === 'string' && error.message && error.status === 0) return error.message;
  return typeof error?.error === 'string' && error.error
    ? error.error
    : 'No pudimos resaltar las palabras. Inténtalo de nuevo.';
}
