import { useEffect, useState } from 'react';
import { getMyVote, sendVote } from '../lib/api.js';
import { VOTE_QUESTION, voteErrorMessage, voteNote } from '../lib/votes.js';

// «¿Estás de acuerdo con el resultado?»: un voto por persona (también un invitado) que se puede cambiar.
// Cada persona solo ve su propio voto; el total lo ve el panel de administración.
export default function AgreementVote({ analysisId }) {
  const [state, setState] = useState({ vote: null, busy: false, error: null });

  useEffect(() => {
    const controller = new AbortController();
    setState({ vote: null, busy: false, error: null });
    getMyVote(analysisId, { signal: controller.signal })
      .then((vote) => { if (!controller.signal.aborted) setState((previous) => ({ ...previous, vote })); })
      .catch(() => { /* Sin voto previo a la vista: se puede votar igual. */ });
    return () => controller.abort();
  }, [analysisId]);

  async function cast(agree) {
    if (state.busy || state.vote === agree) return;
    setState((previous) => ({ ...previous, busy: true, error: null }));
    try {
      const vote = await sendVote(analysisId, agree);
      setState({ vote: typeof vote === 'boolean' ? vote : agree, busy: false, error: null });
    } catch (error) {
      setState((previous) => ({ ...previous, busy: false, error: voteErrorMessage(error) }));
    }
  }

  return (
    <div className="vote" role="group" aria-label={VOTE_QUESTION}>
      <span className="label">{VOTE_QUESTION}</span>
      <div className="chips">
        <button type="button" className="chip" aria-pressed={state.vote === true} disabled={state.busy} onClick={() => cast(true)}>Sí</button>
        <button type="button" className="chip" aria-pressed={state.vote === false} disabled={state.busy} onClick={() => cast(false)}>No</button>
      </div>
      {state.error
        ? <p className="alert" role="alert" style={{ margin: 0 }}>{state.error}</p>
        : state.vote !== null && <p className="muted vote-note" role="status">{voteNote(state.vote)}</p>}
    </div>
  );
}
