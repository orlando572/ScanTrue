import { useEffect, useState } from 'react';
import { sendExtensionMessage } from '../extension-message.js';
import {
  HIGHLIGHT_LEGEND, HIGHLIGHT_LEGEND_NOTE, HIGHLIGHT_QUESTION, highlightClass, highlightError, presentHighlight,
} from '../highlight-presentation.js';

const SAMPLE = { false: 'hl hl--false-2', true: 'hl hl--true-2' };

// Texto del análisis con las palabras coloreadas según cuánto empujan el resultado. Es opcional: los
// modelos solo recalculan cuando la persona lo pide, así el análisis normal no se vuelve más lento.
export default function HighlightedText({ analysisId }) {
  const [state, setState] = useState({ status: 'idle', segments: null, error: null });

  useEffect(() => { setState({ status: 'idle', segments: null, error: null }); }, [analysisId]);

  useEffect(() => {
    if (state.status !== 'loading') return undefined;
    let current = true;
    sendExtensionMessage({ type: 'GET_HIGHLIGHT', id: analysisId })
      .then((response) => {
        if (!current) return;
        if (!response?.ok) throw response;
        const segments = presentHighlight(response.highlight);
        if (!segments) throw null;
        setState({ status: 'ready', segments, error: null });
      })
      .catch((failure) => { if (current) setState({ status: 'error', segments: null, error: highlightError(failure) }); });
    return () => { current = false; };
  }, [analysisId, state.status]);

  if (typeof analysisId !== 'string' || !analysisId) return null;

  if (state.status === 'ready') {
    return <section className="highlight-block hud-panel" aria-label={HIGHLIGHT_QUESTION}>
      <span className="hud-code hud-code--accent">{HIGHLIGHT_QUESTION}</span>
      <div className="hl-legend" role="note">
        {HIGHLIGHT_LEGEND.map(({ key, label, hint }) => <span key={key} className="hl-legend-item">
          <span className={SAMPLE[key]} aria-hidden="true">palabra</span>
          <span>{label} <span className="hl-muted">({hint})</span></span>
        </span>)}
        <span className="hl-muted hl-legend-note">{HIGHLIGHT_LEGEND_NOTE}</span>
      </div>
      <p className="hl-text" tabIndex="0" aria-label="Texto con las palabras resaltadas">
        {state.segments.map((segment, index) => {
          const className = highlightClass(segment);
          return className ? <span key={index} className={className} title={segment.title}>{segment.text}</span> : segment.text;
        })}
      </p>
      <button type="button" className="result-reading-toggle" onClick={() => setState({ status: 'idle', segments: null, error: null })}>
        Ocultar palabras resaltadas
      </button>
    </section>;
  }

  return <section className="highlight-block hud-panel" aria-label={HIGHLIGHT_QUESTION} aria-busy={state.status === 'loading'}>
    <span className="hud-code hud-code--accent">{HIGHLIGHT_QUESTION}</span>
    {state.status === 'idle' && <p className="hl-muted">Marca en rojo o en verde las palabras que más empujan el resultado hacia «falso» o «verdadero».</p>}
    <button type="button" className="result-reading-toggle" disabled={state.status === 'loading'}
      onClick={() => setState({ status: 'loading', segments: null, error: null })}>
      {state.status === 'loading' ? 'Calculando…' : 'Ver las palabras que más pesan'}
    </button>
    {state.error && <p className="hud-alert text-[12px] leading-[18px]" role="alert">{state.error}</p>}
  </section>;
}
