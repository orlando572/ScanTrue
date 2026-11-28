// Luces de la tira de estado de la web: una por servicio real de /salud, con los colores de la web.
// La lógica de los estados es la misma de la extensión (frontend/src/popup/service-presentation.js).
import { presentServices } from '../../../frontend/src/popup/service-presentation.js';

export { presentLlmStatus } from '../../../frontend/src/popup/service-presentation.js';

const COLORS = {
  bilstm: 'var(--color-acid)',
  mbert: 'var(--color-violet)',
  cuentas: 'var(--color-real)',
  cadena: 'var(--color-ink)',
  llm: 'var(--color-blue)',
};
// `off`: apagado a propósito (p. ej. la verificación sin clave del LLM): gris, no rojo.
const STATE_COLORS = {
  down: 'var(--color-false)', partial: '#ffb21e', unknown: '#ffb21e', off: 'var(--color-muted)',
};

export function serviceLights(health) {
  return presentServices(health.data, health.health).map((service) => ({
    ...service,
    color: service.state === 'ok' ? COLORS[service.key] : STATE_COLORS[service.state] ?? null,
  }));
}
