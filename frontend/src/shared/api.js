import { apiFetch, getApiBase } from './server.js';

export async function getServiceHealth() {
  const response = await apiFetch(`${await getApiBase()}/salud`, {
    headers: { Accept: 'application/json' },
    signal: AbortSignal.timeout(5000),
  });
  if (!response.ok) throw new Error('Health request failed');
  return response.json();
}
