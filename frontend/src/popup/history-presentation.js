import { adminPhrase, llmPhrase } from '../shared/notices.js';
import { domainFromUrl, formatProbability, presentResult, presentResultLevel } from './result-presentation.js';

export { domainFromUrl };

export function formatDate(value) {
  if (typeof value !== 'string' || !value.trim()) return 'Fecha no disponible';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return 'Fecha no disponible';
  return new Intl.DateTimeFormat('es-PE', {
    day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit',
  }).format(date);
}

export function formatDay(value) {
  if (typeof value !== 'string' || !value.trim()) return 'Fecha no disponible';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return 'Fecha no disponible';
  return new Intl.DateTimeFormat('es-PE', { day: 'numeric', month: 'short', year: 'numeric' }).format(date);
}

const checkLabels = {
  pendiente: 'Pendiente de comprobar',
  comprobada_llm: 'Comprobada por el LLM',
  comprobada_admin: 'Comprobada por un administrador',
  no_comprobada: 'No se pudo comprobar',
};
const checkAuthors = {
  pendiente: 'Aún sin comprobar',
  comprobada_llm: 'El LLM',
  comprobada_admin: 'Un administrador',
  no_comprobada: 'Nadie: no se pudo comprobar',
};
// Etiqueta de estado de la comprobación. Sin el campo (API anterior) no se muestra nada.
export function presentCheckStatus(check) {
  const state = check?.estado;
  if (!(state in checkLabels)) return null;
  const dated = (state === 'comprobada_llm' || state === 'comprobada_admin') && typeof check.fecha === 'string' && check.fecha;
  const day = dated ? formatDay(check.fecha) : null;
  return { state, label: day && day !== 'Fecha no disponible' ? `${checkLabels[state]} · ${day}` : checkLabels[state] };
}

// Bloque «Comprobación» del detalle: quién, cuándo, conclusión y resumen.
export function presentCheckDetail(check) {
  const status = presentCheckStatus(check);
  if (!status) return null;
  const admin = check.estado === 'comprobada_admin';
  const text = (value) => (typeof value === 'string' && value.trim() ? value.trim() : null);
  const llmConclusion = llmPhrase(check.conclusion_llm);
  return {
    state: status.state,
    label: checkLabels[check.estado],
    author: checkAuthors[check.estado],
    date: check.fecha ? formatDate(check.fecha) : null,
    conclusion: admin ? adminPhrase(check) : llmConclusion,
    // Con revisión de un administrador, la opinión del LLM se conserva como dato aparte.
    llmConclusion: admin ? llmConclusion : null,
    summary: text(check.resumen_llm),
  };
}

export function presentHistoryItem(item) {
  const preview = typeof item?.vista_previa === 'string' && item.vista_previa.trim() ? item.vista_previa.trim() : null;
  const domain = domainFromUrl(item?.url);
  const level = presentResultLevel(item?.resultado_unificado?.probabilidad_falsa);
  return {
    id: item?.id,
    date: formatDate(item?.fecha),
    title: preview ?? domain ?? 'Análisis anterior',
    domain: preview ? domain : null,
    percentage: level === null ? null : `${level.value} %`,
    level: level?.label ?? null,
    tone: level?.tone ?? null,
    status: presentCheckStatus(item?.comprobacion),
  };
}

export function presentHistoryDetail(item) {
  const result = presentResult(item);
  return {
    date: formatDate(item?.fecha),
    domain: domainFromUrl(item?.url),
    text: typeof item?.texto === 'string' && item.texto.trim() ? item.texto : null,
    percentage: result.percentage,
    level: result.level,
    source: result.source,
    hasBreakdown: result.hasBreakdown,
    check: presentCheckDetail(item?.comprobacion),
  };
}

export function appendUniqueHistory(previous, incoming) {
  const seen = new Set(previous.map((item) => item.id));
  return [...previous, ...incoming.filter((item) => {
    if (!item || typeof item.id !== 'string' || !item.id || seen.has(item.id)) return false;
    seen.add(item.id);
    return true;
  })];
}
