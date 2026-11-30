import { apiFetch, getApiBase } from '../shared/server.js';

export async function getPublishedMetrics(model = 'bilstm') {
  const apiBase = await getApiBase();
  if (model !== 'bilstm' && model !== 'mbert') throw new Error('Modelo no reconocido');
  const url = model === 'bilstm' ? `${apiBase}/metricas` : `${apiBase}/metricas?modelo=mbert`;
  const response = await apiFetch(url, {
    headers: { Accept: 'application/json' },
    signal: AbortSignal.timeout(10_000),
  });
  if (!response.ok) throw new Error('No pudimos cargar las métricas.');
  const data = await response.json();
  if (!data || typeof data !== 'object' || data.modelo !== model || !Array.isArray(data.evaluaciones)
      || data.evaluaciones.some((evaluation) => !evaluation || typeof evaluation !== 'object' || Array.isArray(evaluation))) {
    throw new Error('Respuesta de métricas no reconocida');
  }
  return data;
}
