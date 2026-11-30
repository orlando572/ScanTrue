// Analizar un texto pegado en la portada: validación del largo y paso del resultado de la API
// a la presentación de la web. Los límites son los mismos que usa la extensión.
import { MAX_WORDS, MIN_WORDS, countWords } from '../../../frontend/src/shared/selection.js';
import { meterState } from '../../../frontend/src/popup/selection-presentation.js';

export { MAX_WORDS, MIN_WORDS, countWords };

// Tope de la caja de texto. Es lo que la API guarda del texto original (MAX_ORIGINAL_CHARS en
// backend/services/analysis.py): una noticia más larga no aporta, porque los modelos leen ~200 palabras.
export const MAX_CHARS = 20_000;

// Estado del texto escrito, con el mismo medidor y los mismos mensajes que la extensión
// (meterState). `canSubmit` es falso por debajo del mínimo y por encima del tope de caracteres;
// pasadas las ~200 palabras sí se puede analizar, pero lo que sobra no lo leen los modelos.
export function checkText(text) {
  const value = typeof text === 'string' ? text : '';
  const meter = meterState(countWords(value));
  const base = {
    state: meter.level, words: meter.words, missing: meter.missing, level: meter.level,
    value: meter.value, marker: meter.marker, canSubmit: meter.ready, message: meter.message,
  };
  if (value.trim() === '') return { ...base, state: 'empty', canSubmit: false };
  if (value.length > MAX_CHARS) {
    return { ...base, state: 'long', canSubmit: false, message: `El texto es demasiado largo (máximo ${MAX_CHARS.toLocaleString('es-PE')} caracteres). Pega solo la noticia.` };
  }
  return base;
}

// La respuesta de POST /analisis no trae todo lo que presentAnalysis espera de un análisis
// publicado (probabilidad en la raíz, fecha, fragmentos): se completa con lo que ya se sabe.
export function toPresentable(created, text, now = new Date()) {
  return {
    ...created,
    probabilidad_falsa: created?.resultado_unificado?.probabilidad_falsa ?? null,
    fecha: now.toISOString(),
    fragmentos: [text.trim()],
    fragmentos_total: 1,
    palabras: countWords(text),
    texto_recortado: created?.texto_recortado === true,
    estado_blockchain: 'pendiente',
    verificacion_web: null,
  };
}

// Mensaje para el usuario cuando el análisis falla. La API ya explica los 422 y los 503.
export function analysisErrorMessage(error) {
  if (error?.status === 0) return error.message;
  if (error?.status === 422 || error?.status === 503) return error.message;
  if (error?.status >= 500) return 'No pudimos confirmar el resultado. Si no aparece, revísalo en Resultados antes de intentarlo de nuevo.';
  return error?.message || 'No pudimos analizar el texto. Inténtalo de nuevo.';
}

// Verificación en fuentes de un análisis recién hecho: se vuelve a consultar cada pocos segundos mientras
// esté pendiente o en proceso (`working`). Si aún no hay registro (`none`) se espera poco: la cola lo crea
// enseguida, y si no aparece es que la verificación está apagada.
export const VERIFICATION_POLL_MS = 4000;
const POLL_LIMITS = { none: 15, working: 90 };

export function shouldPollVerification(verification, attempts) {
  const limit = POLL_LIMITS[verification?.state];
  return limit !== undefined && attempts < limit;
}
