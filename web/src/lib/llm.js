// Lógica de la página «Verificación con IA» del panel: validación del formulario, cuerpos de las
// peticiones y texto del registro de cambios. Sin React, para poder probarla.

export const LIMITS = {
  max_tokens: { min: 64, max: 8192 },
  timeout_segundos: { min: 5, max: 600 },
};

export const NO_THINKING = { thinking: { type: 'disabled' } };
export const EMPTY_PROVIDER = { nombre: '', base_url: '', modelo: '', clave: '', sin_razonamiento: false };

const sameBody = (body) => JSON.stringify(body) === JSON.stringify(NO_THINKING);
const trimUrl = (value) => String(value).trim().replace(/\/+$/, '');

export function isHttpUrl(value) {
  try {
    const url = new URL(String(value).trim());
    return (url.protocol === 'http:' || url.protocol === 'https:') && Boolean(url.hostname);
  } catch { return false; }
}

// Un preset rellena la URL, el modelo y el interruptor de razonamiento (lo enciende GLM).
export function applyPreset(form, preset) {
  if (!preset) return form;
  return {
    ...form,
    nombre: form.nombre.trim() ? form.nombre : preset.id,
    base_url: preset.base_url || form.base_url,
    modelo: preset.modelo,
    sin_razonamiento: sameBody(preset.cuerpo_extra),
  };
}

export function formFromProvider(provider) {
  return {
    nombre: provider.nombre, base_url: provider.base_url, modelo: provider.modelo, clave: '',
    sin_razonamiento: sameBody(provider.cuerpo_extra),
  };
}

// Devuelve { errors, payload }; payload solo si no hay errores. `original` es el proveedor que se edita.
// Un cuerpo extra distinto del conocido (fila antigua) se conserva mientras no se toque el interruptor.
export function validateProvider(form, { keyAvailable = true, original = null } = {}) {
  const errors = {};
  const nombre = form.nombre.trim();
  const modelo = form.modelo.trim();
  const clave = form.clave.trim();
  if (!nombre || nombre.length > 60) errors.nombre = 'Escribe un nombre de hasta 60 caracteres.';
  if (!isHttpUrl(form.base_url)) errors.base_url = 'La URL debe empezar con http:// o https://.';
  if (!modelo || modelo.length > 120) errors.modelo = 'Escribe el modelo (hasta 120 caracteres).';
  if (clave && clave.length < 8) errors.clave = 'La clave es demasiado corta.';
  else if (clave && !keyAvailable) errors.clave = 'El servidor no tiene LLM_CONFIG_SECRET: no se pueden guardar claves.';
  else if (!clave && !original) errors.clave = 'Escribe la clave de API del proveedor.';
  else if (!clave && original && trimUrl(form.base_url) !== trimUrl(original.base_url)) {
    errors.clave = 'Si cambias la URL tienes que volver a escribir la clave.';
  }
  if (Object.keys(errors).length) return { errors, payload: null };
  const odd = original?.cuerpo_extra && !sameBody(original.cuerpo_extra);
  const untouched = odd && !form.sin_razonamiento;
  return {
    errors,
    payload: {
      nombre, base_url: trimUrl(form.base_url), modelo, clave: clave || null,
      sin_razonamiento: untouched ? null : Boolean(form.sin_razonamiento),
    },
  };
}

// `effective`: el interruptor que de verdad rige, para no cambiarlo sin querer al guardar.
export function paramsToForm(params, effective = true) {
  return {
    max_tokens: String(params.max_tokens),
    timeout_segundos: String(params.timeout_segundos), verificacion_activa: params.verificacion_activa ?? effective,
  };
}

const PARAM_LABELS = {
  max_tokens: 'El máximo de tokens', timeout_segundos: 'El tiempo de espera',
};

export function validateParams(form) {
  const errors = {};
  const payload = { verificacion_activa: Boolean(form.verificacion_activa) };
  for (const [key, { min, max }] of Object.entries(LIMITS)) {
    const raw = String(form[key]).trim();
    const value = raw === '' ? NaN : Number(raw);
    const whole = key === 'max_tokens';
    if (!Number.isFinite(value) || value < min || value > max || (whole && !Number.isInteger(value))) {
      errors[key] = `${PARAM_LABELS[key]} debe ${whole ? 'ser un entero ' : 'estar '}entre ${min} y ${max}.`;
    } else payload[key] = value;
  }
  return Object.keys(errors).length ? { errors, payload: null } : { errors, payload };
}

const FIELD_NAMES = { nombre: 'nombre', base_url: 'URL', modelo: 'modelo', cuerpo_extra: 'modo de razonamiento',
  max_tokens: 'máximo de tokens', timeout_segundos: 'tiempo de espera',
  verificacion_activa: 'interruptor' };

// Frase del registro de cambios; la clave nunca aparece, solo «clave cambiada/borrada».
export function describeChange(entry) {
  const d = entry.detalle ?? {};
  const name = d.proveedor ? `«${d.proveedor}»` : '';
  const key = d.clave === 'cambiada' ? 'clave cambiada' : d.clave ? `clave ${d.clave}` : null;
  switch (entry.accion) {
    case 'crear_proveedor': return `Creó el proveedor ${name}${key ? ` (${key})` : ''}`;
    case 'editar_proveedor': {
      const fields = [...(d.campos ?? []).map((field) => FIELD_NAMES[field] ?? field), ...(key ? [key] : [])];
      return `Editó ${name}${fields.length ? `: ${fields.join(', ')}` : ''}`;
    }
    case 'borrar_proveedor': return `Borró el proveedor ${name}${d.estaba_activo ? ' (estaba activo)' : ''}`;
    case 'activar_proveedor': return `Activó el proveedor ${name}`;
    case 'cambiar_parametros': {
      const parts = Object.entries(d.campos ?? {}).map(([field, change]) => {
        if (field === 'verificacion_activa') return `verificación ${change.a ? 'encendida' : 'apagada'}`;
        return `${FIELD_NAMES[field] ?? field} ${change.de} a ${change.a}`;
      });
      return `Cambió parámetros${parts.length ? `: ${parts.join(', ')}` : ''}`;
    }
    default: return entry.accion;
  }
}

export function latencyText(ms) {
  if (ms == null) return '';
  return ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} s`;
}
