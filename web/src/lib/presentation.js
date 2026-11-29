// Presentación de un análisis en la web. Reutiliza la lógica de la extensión para que el
// mismo resultado se lea igual en los dos productos (niveles, redondeo y textos).
import { presentBreakdown, presentResultLevel } from '../../../frontend/src/popup/result-presentation.js';
import { formatDate } from '../../../frontend/src/popup/history-presentation.js';

export { formatDate, presentResultLevel };

// Un color por criterio: BiLSTM, BETO y la verificación web (incremento 2).
export const CRITERIA = {
  bilstm: { name: 'BiLSTM', color: 'var(--color-acid)', role: 'Red recurrente: lee el texto palabra por palabra.' },
  mbert: { name: 'BETO', color: 'var(--color-violet)', role: 'Transformer en español: lee el texto en contexto.' },
  web: { name: 'Verificación en fuentes', color: 'var(--color-blue)', role: 'Busca la noticia en sitios de confianza y contrasta lo que encuentra.' },
};

const AGREEMENT = {
  coinciden: { state: 'agree', label: 'Los modelos coinciden' },
  discrepan: { state: 'disagree', label: 'Los modelos no coinciden' },
  no_disponible: { state: 'single', label: 'Respondió un solo modelo' },
};

const CHAIN = {
  confirmado: { state: 'ok', label: 'Registro confirmado' },
  pendiente: { state: 'wait', label: 'Registro pendiente' },
  no_iniciado: { state: 'wait', label: 'Registro pendiente' },
  fallido: { state: 'fail', label: 'Registro fallido' },
};

// Lo que comprobó la verificación con fuentes. Los valores viejos del backend se traducen.
const VERDICTS = {
  verdadera: { label: 'Verdadera', icon: 'check', tone: 'very-low', phrase: 'Fuentes confiables confirman lo principal de esta noticia.' },
  falsa: { label: 'Falsa', icon: 'cross', tone: 'very-high', phrase: 'Fuentes confiables desmienten esta noticia.' },
  enganosa: { label: 'Engañosa', icon: 'alert', tone: 'middle', phrase: 'Tiene algo de cierto, pero está exagerada o fuera de contexto.' },
  no_comprobada: { label: 'No se pudo comprobar', icon: 'question', tone: 'none', phrase: 'Buscamos y no encontramos información suficiente. Esto no significa que sea falsa.' },
};
const LEGACY_VERDICTS = {
  respaldada: 'verdadera',
  contradicha: 'falsa',
  fuera_de_contexto: 'enganosa',
  evidencia_insuficiente: 'no_comprobada',
};
export const verdictKey = (value) => (VERDICTS[value] ? value : LEGACY_VERDICTS[value] ?? null);

const STANCES = {
  confirma: 'Confirma',
  desmiente: 'Desmiente',
  matiza: 'Matiza',
  no_relacionada: 'No relacionada',
};

const SOURCE_TYPES = {
  verificador: 'Verificador',
  agencia: 'Agencia',
  oficial: 'Oficial',
  medio: 'Medio',
};

// Estados del servicio: no son resultados.
const WORKING_LABEL = 'Comprobando con fuentes…';
const WORKING_NOTE = 'El resultado de los modelos ya se puede ver mientras tanto.';
const FAILED_LABEL = 'No pudimos comprobarlo ahora. Intentaremos después.';

// Causas guardadas en `ultimo_error` (solo las ve el administrador).
const FAILURE_REASONS = {
  llm_no_disponible: 'El servidor del verificador no respondió',
  tiempo_agotado: 'El verificador tardó demasiado',
  no_autorizado: 'El verificador rechazó la clave de API',
  salida_invalida: 'El verificador respondió algo que no se pudo usar',
  busqueda_fallida: 'La búsqueda web falló',
  busqueda_no_autorizada: 'La búsqueda web rechazó la clave de API',
  busqueda_cupo_agotado: 'Se agotó el cupo de la búsqueda web',
  analisis_no_encontrado: 'El análisis ya no existe',
  intentos_agotados: 'Se agotaron los intentos',
  error_interno: 'Error interno del servidor',
};

const text = (value) => (typeof value === 'string' && value.trim() ? value.trim() : null);
const httpUrl = (value) => (typeof value === 'string' && /^https?:\/\//.test(value) ? value : null);

function sourceDate(value) {
  if (typeof value !== 'string' || !value.trim()) return null;
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return null;
  return new Intl.DateTimeFormat('es-PE', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' }).format(date);
}

function presentSource(item, index) {
  if (typeof item === 'string') return text(item) ? { id: index + 1, text: item.trim(), url: httpUrl(item), domain: null, date: null, stance: null, quote: null, type: null, factcheck: false, original: false } : null;
  const url = httpUrl(item?.url);
  const label = text(item?.titulo) ?? text(item?.texto) ?? url;
  if (!label) return null;
  const stance = STANCES[item?.postura];
  return {
    id: Number.isInteger(item?.id) ? item.id : index + 1,
    text: label,
    url,
    domain: text(item?.dominio),
    date: sourceDate(item?.fecha),
    stance: stance ? { key: item.postura, label: stance } : null,
    quote: text(item?.extracto),
    type: SOURCE_TYPES[item?.tipo] ? { key: item.tipo, label: SOURCE_TYPES[item.tipo] } : null,
    factcheck: item?.origen === 'factcheck',
    original: item?.original === true,
  };
}

// Fuentes agrupadas: la nota original nunca cuenta; las no relacionadas se muestran aparte.
// Los registros viejos (sin tipo ni original) quedan todos en «decisive».
export function groupSources(sources) {
  const groups = { decisive: [], unrelated: [], original: [] };
  sources.forEach((source) => {
    if (source.original) groups.original.push(source);
    else if (source.stance?.key === 'no_relacionada') groups.unrelated.push(source);
    else groups.decisive.push(source);
  });
  return groups;
}

// Tercer criterio: la comprobación con fuentes externas.
export function presentVerification(verification) {
  if (!verification) {
    return { state: 'none', key: null, label: 'Sin verificar', icon: null, tone: null, phrase: null, explanation: null, note: null, summary: null, sources: [], groups: groupSources([]) };
  }
  const key = verification.estado === 'completada' ? verdictKey(verification.conclusion) : null;
  const verdict = key ? VERDICTS[key] : null;
  const failed = !verdict && verification.estado === 'fallida';
  const sources = (Array.isArray(verification.fuentes) ? verification.fuentes : []).map(presentSource).filter(Boolean);
  const summary = text(verification.resumen);
  return {
    state: verdict ? 'done' : failed ? 'failed' : 'working',
    key,
    label: verdict?.label ?? (failed ? FAILED_LABEL : WORKING_LABEL),
    icon: verdict?.icon ?? null,
    tone: verdict?.tone ?? null,
    phrase: verdict?.phrase ?? null,
    explanation: verdict ? summary : null,
    note: verdict ? null : failed ? null : WORKING_NOTE,
    summary: verdict ? summary : null,
    sources,
    groups: groupSources(sources),
  };
}

// Verificación recién pedida: la cola aún no la creó, pero se está esperando (Analizar).
export const WAITING_VERIFICATION = presentVerification({ estado: 'pendiente' });

// Si las fuentes contradicen el aspecto del texto, una línea para que el lector sepa a qué atenerse.
const DISCREPANCY_FALSE_STYLE = 'La forma de escribirlo se parece a la de noticias falsas, pero las fuentes la confirman. Para los hechos, guíate por la comprobación.';
const DISCREPANCY_TRUE_STYLE = 'Está escrita como una noticia real, pero las fuentes la desmienten. Para los hechos, guíate por la comprobación.';

// `view`: resultado de presentAnalysis (su `tone` sale del resultado unificado de los modelos).
export function presentDiscrepancy(view) {
  const verification = view?.verification;
  if (verification?.state !== 'done') return null;
  if ((view.tone === 'high' || view.tone === 'very-high') && verification.key === 'verdadera') return DISCREPANCY_FALSE_STYLE;
  if ((view.tone === 'low' || view.tone === 'very-low') && verification.key === 'falsa') return DISCREPANCY_TRUE_STYLE;
  return null;
}

// Seguimiento de un caso para el administrador: intentos, causa de la falla y si se puede reintentar.
export function presentTracking(verification, tracking) {
  if (!verification) return null;
  const started = Date.parse(tracking?.iniciado_en ?? '');
  const finished = Date.parse(tracking?.terminado_en ?? '');
  return {
    attempts: Number.isInteger(tracking?.intentos) ? tracking.intentos : 0,
    reason: tracking?.ultimo_error ? FAILURE_REASONS[tracking.ultimo_error] ?? tracking.ultimo_error : null,
    next: tracking?.proximo_intento && verification.estado === 'pendiente' ? formatDate(tracking.proximo_intento) : null,
    version: text(tracking?.version_prompts),
    copied: Boolean(tracking?.copiada_de),
    seconds: Number.isFinite(started) && Number.isFinite(finished) && finished > started ? Math.round((finished - started) / 1000) : null,
    canRetry: verification.estado === 'fallida' || verification.estado === 'pendiente',
  };
}

// Estado de la cola y del trabajador para el tablero del panel.
export function presentQueue(status) {
  const llm = status?.llm ?? {};
  return {
    worker: !status?.habilitada
      ? { state: 'off', label: 'Apagado' }
      : status.en_pausa ? { state: 'paused', label: 'En pausa' } : { state: 'running', label: 'Activo' },
    llm: !llm.configurado
      ? { state: 'off', label: 'Sin configurar' }
      : llm.disponible ? { state: 'ok', label: 'Responde' } : { state: 'down', label: 'No responde' },
    average: typeof status?.duracion_media_segundos === 'number' ? `${Math.round(status.duracion_media_segundos)} s` : '—',
    waiting: (status?.pendientes ?? 0) + (status?.en_proceso ?? 0),
  };
}

export function shortId(id) {
  return typeof id === 'string' ? id.replace(/-/g, '').slice(0, 6).toUpperCase() : '——';
}

// Votos «¿Estás de acuerdo?» de un caso (solo el panel los recibe). Sin votos no hay nada que mostrar.
export function presentVotes(item) {
  const total = Number.isInteger(item?.votos_total) ? item.votos_total : 0;
  if (total <= 0) return null;
  const against = Math.min(total, Math.max(0, Number.isInteger(item?.votos_en_contra) ? item.votos_en_contra : 0));
  const percent = share(against, total);
  return {
    total,
    against,
    inFavor: total - against,
    percentAgainst: percent,
    // La mayoría de los votos va en contra del resultado del modelo.
    disputed: against * 2 >= total,
    label: `${percent} % en contra · ${total.toLocaleString('es-PE')} ${total === 1 ? 'voto' : 'votos'}`,
  };
}

// Resultado de un modelo con una sola palabra: «Falsa» o «Verdadera». Lo usan la web pública y el
// panel; acepta `real` y `verdadera` como la clase verdadera. Sin clasificación devuelve null.
export function modelLabel(classification) {
  if (classification === 'falsa') return 'Falsa';
  if (classification === 'real' || classification === 'verdadera') return 'Verdadera';
  return null;
}

export function presentAnalysis(item) {
  const level = presentResultLevel(item?.probabilidad_falsa);
  const { models } = presentBreakdown(item);
  const fragments = (Array.isArray(item?.fragmentos) ? item.fragmentos : [])
    .filter((text) => typeof text === 'string' && text.trim())
    .map((text, index) => ({ number: String(index + 1).padStart(2, '0'), text: text.trim() }));
  const total = Number.isInteger(item?.fragmentos_total) ? item.fragmentos_total : fragments.length;
  const words = Number.isInteger(item?.palabras) ? item.palabras : 0;
  // Solo los desmentidos (/publico/desmentidos) traen `consultas`: análisis del mismo texto en 30 días.
  const queries = Number.isInteger(item?.consultas) ? item.consultas : null;
  return {
    id: item?.id,
    code: shortId(item?.id),
    date: formatDate(item?.fecha),
    domain: item?.dominio ?? null,
    url: item?.dominio ? item?.url ?? null : null,
    fragments,
    hiddenFragments: Math.max(0, total - fragments.length),
    words: words > 0 ? `${words.toLocaleString('es-PE')} ${words === 1 ? 'palabra' : 'palabras'}` : null,
    truncated: item?.texto_recortado === true,
    consultations: queries === null ? null : `${queries.toLocaleString('es-PE')} ${queries === 1 ? 'consulta' : 'consultas'}`,
    level,
    tone: level?.tone ?? 'none',
    models: models.map((model) => ({ ...model, ...CRITERIA[model.key] })),
    agreement: AGREEMENT[item?.comparacion] ?? AGREEMENT.no_disponible,
    chain: CHAIN[item?.estado_blockchain] ?? CHAIN.pendiente,
    verification: presentVerification(item?.verificacion_web),
    votes: presentVotes(item),
  };
}

// Qué parte del fragmento original leyó un modelo. Su texto suele ser un prefijo del original;
// si la limpieza quitó medios, firmas o enlaces ya no lo es y se busca dónde termina lo leído.
export function readSplit(original, modelText) {
  if (typeof original !== 'string' || !original) return null;
  if (typeof modelText !== 'string' || !modelText) return null;
  if (original.startsWith(modelText)) return { read: modelText, rest: original.slice(modelText.length) };
  const words = modelText.trim().split(/\s+/);
  for (const count of [4, 3]) {
    if (words.length < count) continue;
    const tail = words.slice(-count).map((w) => w.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('\\s+');
    const found = new RegExp(tail).exec(original);
    if (found) {
      const end = found.index + found[0].length;
      return { read: original.slice(0, end), rest: original.slice(end), cleaned: true };
    }
  }
  return { read: modelText, rest: '', cleaned: true };
}

// Lo que de verdad leyeron los modelos del texto original: el que más lee manda, así que lo que
// queda sin leer es lo que ningún modelo vio. Devuelve `{ read, rest }` o null si no hay texto de modelo.
export function readMost(original, outputs) {
  let best = null;
  Object.values(outputs ?? {}).forEach((output) => {
    const split = readSplit(original, output?.texto_modelo);
    if (split && (!best || split.read.length > best.read.length)) best = split;
  });
  return best;
}

export function percent(value) {
  return typeof value === 'number' && Number.isFinite(value) ? `${Math.round(value * 100)} %` : '—';
}

export function share(part, total) {
  return total > 0 ? Math.round((part / total) * 100) : 0;
}

// Estándar de los datasets (datos_comunes/estandar.py): por qué una noticia queda fuera y qué se recorta.
export const DATASET_EXCLUDED = {
  no_espanol: 'no está en español',
  sin_fin_de_oracion: 'no tiene ninguna oración terminada en punto',
  menos_de_100_tokens: 'tiene menos de 100 palabras en oraciones completas',
  oraciones_demasiado_largas: 'sus oraciones pasan de 200 palabras',
  cruce_prueba_congelada: 'ya está en la prueba congelada de comun_v1',
  conflicto_etiquetas: 'otra copia del mismo texto tiene la etiqueta contraria',
};

export const DATASET_CUTS = {
  tope_noticia: 'cortadas al tope de palabras por noticia',
  inicio_incompleto: 'sin la oración inicial cortada',
  final_incompleto: 'sin la oración final cortada',
  oraciones_sueltas: 'con alguna oración que no cabía en un fragmento',
};

// Lo mismo para un solo caso (vista previa al revisarlo).
export const CASE_CUTS = {
  tope_noticia: 'Se corta al tope de 400 palabras por noticia.',
  inicio_incompleto: 'Se quita la oración inicial, que empieza cortada.',
  final_incompleto: 'Se quita la oración final, que quedó cortada.',
  oraciones_sueltas: 'Alguna oración no cabe en un fragmento y se deja fuera.',
};

// Estado de la comprobación (issue #20): `comprobacion` lo calcula el backend. Devuelve null
// si el campo no viene (APIs viejas), para no mostrar nada.
const COMPROBACION = {
  pendiente: { label: 'Pendiente de verificar', tone: null, icon: 'question' },
  comprobada_llm: { label: 'Verificada', tone: 'ok', icon: 'check' },
  comprobada_admin: { label: 'Verificada por el equipo', tone: 'ok', icon: 'check' },
  no_comprobada: { label: 'No se pudo comprobar', tone: 'warn', icon: 'alert' },
};

export function presentComprobacion(comprobacion) {
  const base = COMPROBACION[comprobacion?.estado];
  if (!base) return null;
  const withDate = comprobacion.estado === 'comprobada_llm' || comprobacion.estado === 'comprobada_admin';
  const date = withDate && comprobacion.fecha ? formatDate(comprobacion.fecha) : null;
  return { ...base, date, text: date ? `${base.label} · ${date}` : base.label };
}
