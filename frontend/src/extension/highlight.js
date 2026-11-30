import { ensureSession, renewSession } from './analysis.js';
import { apiFetch, getApiBase } from '../shared/server.js';

// Palabras resaltadas: cuánto empuja cada palabra el resultado hacia «falso» o «verdadero».
// Va con la sesión de la extensión; si el token fue rechazado se renueva una vez, como los votos.
// Los modelos recalculan unos 200 textos (~1 s con GPU): el plazo es holgado.
export async function getHighlight(id) {
  if (typeof id !== 'string' || !id) throw new Error('Análisis inválido');
  let session = await ensureSession();
  const apiBase = await getApiBase();
  const send = (token) => apiFetch(`${apiBase}/analisis/${encodeURIComponent(id)}/resaltado`, {
    headers: { Accept: 'application/json', Authorization: `Bearer ${token}` },
    signal: AbortSignal.timeout(60_000),
  });
  let response = await send(session.access_token);
  if (response.status === 401 && session.refresh_token) {
    session = await renewSession(session);
    response = await send(session.access_token);
  }
  if (response.status === 404) throw Object.assign(new Error('Este análisis ya no está disponible.'), { status: 404 });
  if (response.status === 422) throw Object.assign(new Error('El texto es demasiado corto para resaltar palabras.'), { status: 422 });
  if (response.status === 503) throw Object.assign(new Error('Los modelos no están disponibles ahora. Inténtalo en un momento.'), { status: 503 });
  if (!response.ok) throw new Error(response.status === 401 ? 'Tu sesión ya no está disponible.' : 'No pudimos resaltar las palabras.');
  const data = await response.json();
  if (typeof data?.texto !== 'string' || !Array.isArray(data?.palabras)) throw new Error('Respuesta de resaltado no reconocida');
  return data;
}
