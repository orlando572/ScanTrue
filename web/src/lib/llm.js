// Lógica de la página «Verificación con IA» del panel: validación del formulario, cuerpos de las
// peticiones y texto del registro de cambios. Sin React, para poder probarla.

export const LIMITS = {
  temperatura: { min: 0, max: 2 },
  max_tokens: { min: 64, max: 8192 },
  timeout_segundos: { min: 5, max: 600 },
};

export const EMPTY_PROVIDER = { nombre: '', base_url: '', modelo: '', clave: '', borrar_clave: false, cuerpo_extra: '' };

export function isHttpUrl(value) {
  try {
    const url = new URL(String(value).trim());
    return (url.protocol === 'http:' || url.protocol === 'https:') && Boolean(url.hostname);
  } catch { return false; }
}

// Un preset rellena la URL, el modelo y, si lo trae (GLM), el cuerpo extra.
export function applyPreset(form, preset) {
  if (!preset) return form;
  return {
    ...form,
    nombre: form.nombre.trim() ? form.nombre : preset.id,
    base_url: preset.base_url || form.base_url,
    modelo: preset.modelo,
    cuerpo_extra: preset.cuerpo_extra ? JSON.stringify(preset.cuerpo_extra) : '',
  };
}

export function formFromProvider(provider) {
  return {
    nombre: provider.nombre, base_url: provider.base_url, modelo: provider.modelo, clave: '',
    borrar_clave: false, cuerpo_extra: provider.cuerpo_extra ? JSON.stringify(provider.cuerpo_extra) : '',
  };
}

// Devuelve { errors, payload }; payload solo si no hay errores.
export function validateProvider(form, { keyAvailable = true } = {}) {
  const errors = {};
  const nombre = form.nombre.trim();
  const modelo = form.modelo.trim();
  const clave = form.clave.trim();
  if (!nombre || nombre.length > 60) errors.nombre = 'Escribe un nombre de hasta 60 caracteres.';
  if (!isHttpUrl(form.base_url)) errors.base_url = 'La URL debe empezar con http:// o https://.';
  if (!modelo || modelo.length > 120) errors.modelo = 'Escribe el modelo (hasta 120 caracteres).';
  if (clave && clave.length < 8) errors.clave = 'La clave es demasiado corta.';
  if (clave && !keyAvailable) errors.clave = 'El servidor no tiene LLM_CONFIG_SECRET: no se pueden guardar claves.';
  if (clave && form.borrar_clave) errors.clave = 'Elige entre cambiar la clave o borrarla.';
  let cuerpo = null;
  if (form.cuerpo_extra.trim()) {
    try {
      cuerpo = JSON.parse(form.cuerpo_extra);
      if (cuerpo === null || typeof cuerpo !== 'object' || Array.isArray(cuerpo)) throw new Error('no es un objeto');
      if (['model', 'messages', 'stream'].some((key) => key in cuerpo)) {
        errors.cuerpo_extra = 'El cuerpo extra no puede cambiar model, messages ni stream.';
      }
    } catch {
      errors.cuerpo_extra = 'Debe ser un objeto JSON, por ejemplo {"thinking": {"type": "disabled"}}.';
    }
  }
  if (Object.keys(errors).length) return { errors, payload: null };
  return {
    errors,
    payload: {
      nombre, base_url: form.base_url.trim().replace(/\/+$/, ''), modelo,
      clave: clave || null, borrar_clave: Boolean(form.borrar_clave), cuerpo_extra: cuerpo,
    },
  };
}

// `effective`: el interruptor que de verdad rige, para no cambiarlo sin querer al guardar.
export function paramsToForm(params, effective = true) {
  return {
    temperatura: String(params.temperatura), max_tokens: String(params.max_tokens),
    timeout_segundos: String(params.timeout_segundos), verificacion_activa: params.verificacion_activa ?? effective,
  };
}

const PARAM_LABELS = {
  temperatura: 'La temperatura', max_tokens: 'El máximo de tokens', timeout_segundos: 'El tiempo de espera',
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

const FIELD_NAMES = { nombre: 'nombre', base_url: 'URL', modelo: 'modelo', cuerpo_extra: 'cuerpo extra',
  temperatura: 'temperatura', max_tokens: 'máximo de tokens', timeout_segundos: 'tiempo de espera',
  verificacion_activa: 'interruptor' };

// Frase del registro de cambios; la clave nunca aparece, solo «clave cambiada/borrada».
export function describeChange(entry) {
  const d = entry.detalle ?? {};
  const name = d.proveedor ? `«${d.proveedor}»` : '';
  const key = d.clave === 'cambiada' ? 'clave cambiada' : d.clave === 'borrada' ? 'clave borrada' : null;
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
