import { useEffect, useState } from 'react';
import { getHighlight } from '../lib/api.js';
import {
  HIGHLIGHT_LEGEND, HIGHLIGHT_LEGEND_NOTE, HIGHLIGHT_QUESTION, highlightClass, highlightError, presentHighlight,
} from '../../../frontend/src/popup/highlight-presentation.js';

const SAMPLE = { false: 'hl hl--false-2', true: 'hl hl--true-2' };

function Legend() {
  return (
    <div className="hl-legend" role="note">
      {HIGHLIGHT_LEGEND.map(({ key, label, hint }) => (
        <span key={key} className="hl-legend__item">
          <span className={SAMPLE[key]} aria-hidden="true">palabra</span>
          <span>{label} <span className="muted">({hint})</span></span>
        </span>
      ))}
      <span className="muted hl-legend__note">{HIGHLIGHT_LEGEND_NOTE}</span>
    </div>
  );
}

// Texto del análisis con las palabras coloreadas según cuánto empujan el resultado. Es opcional: los
// modelos solo recalculan cuando la persona lo pide, así el análisis normal no se vuelve más lento.
export default function HighlightedText({ analysisId }) {
  const [state, setState] = useState({ status: 'idle', segments: null, error: null });

  useEffect(() => { setState({ status: 'idle', segments: null, error: null }); }, [analysisId]);

  useEffect(() => {
    if (state.status !== 'loading') return undefined;
    const controller = new AbortController();
    getHighlight(analysisId, { signal: controller.signal })
      .then((data) => {
        if (controller.signal.aborted) return;
        const segments = presentHighlight(data);
        setState(segments
          ? { status: 'ready', segments, error: null }
          : { status: 'error', segments: null, error: highlightError(null) });
      })
      .catch((error) => {
        if (!controller.signal.aborted) setState({ status: 'error', segments: null, error: highlightError(error) });
      });
    return () => controller.abort();
  }, [analysisId, state.status]);

  if (typeof analysisId !== 'string' || !analysisId) return null;

  return (
    <div className="hl-block" aria-busy={state.status === 'loading'}>
      {state.status === 'ready' ? (
        <>
          <span className="label">{HIGHLIGHT_QUESTION}</span>
          <Legend />
          <p className="hl-text" tabIndex={0} aria-label="Texto con las palabras resaltadas">
            {state.segments.map((segment, index) => {
              const className = highlightClass(segment);
              return className
                ? <span key={index} className={className} title={segment.title}>{segment.text}</span>
                : segment.text;
            })}
          </p>
          <button type="button" className="chip" onClick={() => setState({ status: 'idle', segments: null, error: null })}>
            Ocultar palabras resaltadas
          </button>
        </>
      ) : (
        <>
          <button type="button" className="chip" disabled={state.status === 'loading'}
            onClick={() => setState({ status: 'loading', segments: null, error: null })}>
            {state.status === 'loading' ? 'Calculando…' : 'Ver las palabras que más pesan'}
          </button>
          {state.status === 'idle' && (
            <p className="muted hl-help">Marca en rojo o en verde las palabras que más empujan el resultado hacia «falso» o «verdadero».</p>
          )}
          {state.error && <p className="alert" role="alert" style={{ margin: 0 }}>{state.error}</p>}
        </>
      )}
    </div>
  );
}
