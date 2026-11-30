import { ensureSession, renewSession } from './analysis.js';
import { apiFetch, getApiBase } from '../shared/server.js';


// «¿Estás de acuerdo?»: el voto va con la sesión de la extensión (invitado o cuenta). Si el token
// fue rechazado se renueva una vez, igual que en el historial.
async function voteRequest(id, method, body) {
  if (typeof id !== 'string' || !id) throw new Error('Análisis inválido');
  let session = await ensureSession();
  const apiBase = await getApiBase();
  const send = (token) => apiFetch(`${apiBase}/analisis/${encodeURIComponent(id)}/voto`, {
    method,
    headers: {
      Accept: 'application/json',
      Authorization: `Bearer ${token}`,
      ...(body === undefined ? {} : { 'Content-Type': 'application/json' }),
    },
    body: body === undefined ? undefined : JSON.stringify(body),
    signal: AbortSignal.timeout(25_000),
  });
  let response = await send(session.access_token);
  if (response.status === 401 && session.refresh_token) {
    session = await renewSession(session);
    response = await send(session.access_token);
  }
  return response;
}

function readVote(data) {
  if (data?.de_acuerdo === null || typeof data?.de_acuerdo === 'boolean') return data.de_acuerdo;
  throw new Error('Respuesta de voto no reconocida');
}

// Lo que votó esta persona: true (de acuerdo), false (no) o null (todavía no votó).
// Si el análisis ya no se puede votar, tampoco hay voto que mostrar.
export async function getMyVote(id) {
  const response = await voteRequest(id, 'GET');
  if (response.status === 404) return null;
  if (!response.ok) throw new Error(response.status === 401 ? 'Tu sesión ya no está disponible.' : 'No pudimos consultar tu voto.');
  return readVote(await response.json());
}

export async function sendVote(id, agree) {
  if (typeof agree !== 'boolean') throw new Error('Voto inválido');
  const response = await voteRequest(id, 'PUT', { de_acuerdo: agree });
  if (response.status === 404) throw new Error('Este análisis ya no está disponible para votar.');
  if (!response.ok) throw new Error(response.status === 401 ? 'Tu sesión ya no está disponible.' : 'No pudimos guardar tu voto.');
  return readVote(await response.json());
}
