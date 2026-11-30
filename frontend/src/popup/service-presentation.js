// Luces de la tira de estado: una por servicio real de /salud.
// Cada servicio tiene su color cuando funciona; rojo = caído, ámbar = falla en parte, gris = apagado a propósito.
const FAIL = '#FF4A3D';
const PARTIAL = '#FFB21E';
const OFF = '#6A6A78';

const services = [
  { key: 'bilstm', name: 'Modelo BiLSTM', short: 'BiLSTM', color: '#E6FF4D', read: (data) => data?.modelos?.bilstm },
  { key: 'mbert', name: 'Modelo BETO', short: 'BETO', color: '#9B7CFF', read: (data) => data?.modelos?.mbert },
  { key: 'cuentas', name: 'Cuentas e historial', short: 'Cuentas', color: '#3DFF9A', read: (data) => data?.supabase_configurado },
  {
    key: 'cadena', name: 'Registro blockchain', short: 'Cadena', color: '#F2F2F5',
    read: (data) => {
      const chain = data?.blockchain;
      if (!chain || typeof chain !== 'object') return undefined;
      if (chain.conectada === true) return true;
      return chain.configurada === true ? 'partial' : false;
    },
  },
  {
    // Verificación con LLM: sin LLM configurado (sin proveedor o sin clave) está «desactivada» a
    // propósito (gris); configurado pero sin responder está «no disponible» (rojo).
    // Un LLM caído no degrada el análisis rápido, así que esta luz no cambia el resumen del servicio.
    key: 'llm', name: 'Verificación', short: 'Verif.', color: '#4D8DFF',
    read: (data) => {
      const llm = data?.llm;
      if (!llm || typeof llm !== 'object') return undefined;
      if (llm.configurado !== true) return 'off';
      return llm.disponible === true;
    },
    labels: {
      ok: 'Verificación por fuentes: disponible',
      down: 'Verificación por fuentes: no disponible',
      off: 'Verificación por fuentes: desactivada',
      partial: 'Verificación por fuentes: con fallos',
      checking: 'Verificación por fuentes: comprobando',
      unknown: 'Verificación por fuentes: sin datos',
    },
  },
];

const labels = { ok: 'funcionando', partial: 'con fallos', down: 'no disponible', checking: 'comprobando', unknown: 'sin datos' };

function stateOf(value, health) {
  if (health === 'checking') return 'checking';
  if (health === 'unavailable') return 'down';
  if (value === true) return 'ok';
  if (value === false) return 'down';
  if (value === 'partial') return 'partial';
  if (value === 'off') return 'off';
  return health === 'degraded' ? 'partial' : 'unknown';
}

export function presentServices(healthData, health) {
  return services.map(({ key, name, short, color, read, labels: own }) => {
    const state = stateOf(read(healthData), health);
    const shown = state === 'ok' ? color : state === 'down' ? FAIL : state === 'partial' || state === 'unknown' ? PARTIAL : state === 'off' ? OFF : null;
    return { key, name, short, state, color: shown, label: own?.[state] ?? `${name}: ${labels[state]}` };
  });
}

// Aviso de que la verificación con LLM no está, dicho en palabras. Sin LLM la verificación no se
// hará más tarde, así que no se promete. Con la API caída no hay aviso: el aviso del servicio ya lo dice.
const LLM_NOTICES = {
  down: 'La verificación no está disponible por ahora. El resultado rápido funciona y la verificación se hará después.',
  off: 'La verificación está desactivada. El resultado rápido funciona igual.',
};

export function presentLlmStatus(healthData, health) {
  const light = presentServices(healthData, health).find((service) => service.key === 'llm');
  const notice = health === 'unavailable' ? null : LLM_NOTICES[light.state] ?? null;
  return { state: light.state, label: light.label, notice };
}
