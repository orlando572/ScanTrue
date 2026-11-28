import { useEffect, useState } from 'react';
import { sendExtensionMessage } from '../extension-message.js';
import { VOTE_QUESTION, voteError, voteNote } from '../vote-presentation.js';

// «¿Estás de acuerdo con el resultado?»: un voto por persona y análisis, que se puede cambiar.
// Sin el id del análisis (una respuesta antigua) no hay nada que votar y no se muestra.
export default function AgreementVote({ analysisId }) {
  const [state, setState] = useState({ vote: null, busy: false, error: null });

  useEffect(() => {
    if (typeof analysisId !== 'string' || !analysisId) return undefined;
    let current = true;
    setState({ vote: null, busy: false, error: null });
    sendExtensionMessage({ type: 'GET_MY_VOTE', id: analysisId })
      .then((response) => { if (current && response?.ok) setState((previous) => ({ ...previous, vote: response.vote })); })
      .catch(() => { /* Sin voto previo a la vista: se puede votar igual. */ });
    return () => { current = false; };
  }, [analysisId]);

  if (typeof analysisId !== 'string' || !analysisId) return null;

  async function cast(agree) {
    if (state.busy || state.vote === agree) return;
    setState((previous) => ({ ...previous, busy: true, error: null }));
    try {
      const response = await sendExtensionMessage({ type: 'SEND_VOTE', id: analysisId, agree });
      if (!response?.ok) throw response;
      setState({ vote: typeof response.vote === 'boolean' ? response.vote : agree, busy: false, error: null });
    } catch (failure) {
      setState((previous) => ({ ...previous, busy: false, error: voteError(failure) }));
    }
  }

  return <section className="agreement-vote hud-panel" aria-label={VOTE_QUESTION}>
    <span className="hud-code hud-code--accent">{VOTE_QUESTION}</span>
    <div className="agreement-vote-choices" role="group" aria-label={VOTE_QUESTION}>
      <button type="button" className="vote-choice vote-choice--yes" aria-pressed={state.vote === true} disabled={state.busy} onClick={() => cast(true)}>Sí</button>
      <button type="button" className="vote-choice vote-choice--no" aria-pressed={state.vote === false} disabled={state.busy} onClick={() => cast(false)}>No</button>
    </div>
    {state.error
      ? <p className="hud-alert text-[12px] leading-[18px]" role="alert">{state.error}</p>
      : <p className="agreement-vote-note" role="status">{voteNote(state.vote)}</p>}
  </section>;
}
