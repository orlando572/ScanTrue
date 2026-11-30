// «¿Estás de acuerdo?»: textos y mensajes de error del voto en la web.

export const VOTE_QUESTION = '¿Estás de acuerdo con el resultado?';

// Lo que se dice después de votar (true = de acuerdo, false = no). Antes de votar no se dice nada.
export function voteNote(vote) {
  if (vote === true) return 'Gracias. Votaste que estás de acuerdo; puedes cambiarlo.';
  if (vote === false) return 'Gracias. Votaste que no estás de acuerdo; puedes cambiarlo.';
  return null;
}

export function voteErrorMessage(error) {
  if (error?.status === 0) return error.message;
  if (error?.status === 404) return 'Este análisis ya no está disponible para votar.';
  if (error?.status === 401) return 'No pudimos iniciar tu sesión. Inténtalo de nuevo.';
  return 'No pudimos guardar tu voto. Inténtalo de nuevo.';
}
