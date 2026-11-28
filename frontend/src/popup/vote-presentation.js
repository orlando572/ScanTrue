// «¿Estás de acuerdo?» en el resultado de la extensión: textos según lo que votó la persona.

export const VOTE_QUESTION = '¿Estás de acuerdo con el resultado?';

// vote: true = de acuerdo, false = no, null = todavía no votó.
export function voteNote(vote) {
  if (vote === true) return 'Gracias. Votaste que estás de acuerdo; puedes cambiarlo.';
  if (vote === false) return 'Gracias. Votaste que no estás de acuerdo; puedes cambiarlo.';
  return 'Tu opinión ayuda a revisar los casos donde la gente no está de acuerdo.';
}

// Mensaje de error del service worker (ya viene en español) o uno genérico.
export function voteError(response) {
  return typeof response?.error === 'string' && response.error ? response.error : 'No pudimos guardar tu voto. Inténtalo de nuevo.';
}
