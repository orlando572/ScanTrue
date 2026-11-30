import { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import AgreementVote from './AgreementVote.jsx';
import { Agreement, Dial, Spectrum } from './Analysis.jsx';
import { ModelPanel, WebPanel } from '../pages/ResultDetail.jsx';
import { Loader } from './ui.jsx';
import { analyzeText, publicApi } from '../lib/api.js';
import { presentLlmStatus } from '../lib/services.js';
import {
  MAX_CHARS, VERIFICATION_POLL_MS, analysisErrorMessage, checkText, shouldPollVerification, toPresentable,
} from '../lib/analyze.js';
import { CRITERIA, WAITING_VERIFICATION, presentAnalysis } from '../lib/presentation.js';

const METER_CELLS = 24;

// Cuadro de texto de la página «Analizar»: pega una noticia y la analiza con el mismo endpoint que usa la
// extensión (pensado para el celular, donde no hay extensión).
export default function AnalyzeBox({ health, onDone }) {
  const [text, setText] = useState('');
  const [touched, setTouched] = useState(false);
  const [state, setState] = useState({ status: 'idle', view: null, id: null, error: null });
  const controller = useRef(null);
  const check = checkText(text);
  // Verificación con LLM caída o desactivada: el resultado rápido funciona igual.
  const llm = presentLlmStatus(health?.data, health?.health);
  const working = state.status === 'working';
  // El aviso de «falta texto» aparece al escribir o al intentar analizar, no antes.
  const showProblem = !check.canSubmit && (touched || check.state === 'long') && check.state !== 'empty';

  useEffect(() => () => controller.current?.abort(), []);

  // La verificación en fuentes no está lista al responder: se vuelve a pedir el análisis cada pocos
  // segundos mientras esté pendiente o en proceso, y se para al terminar o al salir de la página.
  const [polls, setPolls] = useState(0);
  const polling = !llm.notice && state.status === 'done' && shouldPollVerification(state.view?.verification, polls);
  useEffect(() => {
    if (!polling) return undefined;
    const poll = new AbortController();
    const timer = setTimeout(async () => {
      try {
        const data = await publicApi(`/publico/analisis/${state.id}`, { signal: poll.signal });
        const verification = presentAnalysis(data).verification;
        setState((previous) => (previous.id === state.id ? { ...previous, view: { ...previous.view, verification } } : previous));
      } catch {
        // Sin respuesta: se vuelve a intentar en el siguiente turno.
      }
      if (!poll.signal.aborted) setPolls((value) => value + 1);
    }, VERIFICATION_POLL_MS);
    return () => { clearTimeout(timer); poll.abort(); };
  }, [polling, polls, state.id]);

  async function submit(event) {
    event.preventDefault();
    if (working) return;
    setTouched(true);
    if (!check.canSubmit) return;
    controller.current?.abort();
    controller.current = new AbortController();
    setPolls(0);
    setState({ status: 'working', view: null, id: null, error: null });
    try {
      const created = await analyzeText(text, { signal: controller.current.signal });
      setState({ status: 'done', view: presentAnalysis(toPresentable(created, text)), id: created.id, outputs: created.resultados, error: null });
      onDone?.(created);
    } catch (error) {
      if (error?.name === 'AbortError') return;
      setState({ status: 'error', view: null, id: null, error: analysisErrorMessage(error) });
    }
  }

  function again() {
    setText('');
    setTouched(false);
    setState({ status: 'idle', view: null, id: null, outputs: null, error: null });
  }

  const { view } = state;
  // Hasta que la cola registre la verificación se ve «comprobando», no «sin verificar».
  const verification = view && polling && view.verification.state === 'none' ? WAITING_VERIFICATION : view?.verification;
  return (
    <>
      {state.status !== 'done' && (
        <form className="panel panel--accent analyze" onSubmit={submit} noValidate>
          <label className="field">
            <span>Texto de la noticia</span>
            <textarea
              className="input analyze-text"
              rows={8}
              maxLength={MAX_CHARS + 1}
              placeholder="Pega aquí el titular y el cuerpo de la noticia"
              value={text}
              disabled={working}
              aria-describedby="analyze-hint"
              aria-invalid={showProblem}
              onChange={(event) => { setText(event.target.value); setState((previous) => (previous.status === 'error' ? { ...previous, status: 'idle', error: null } : previous)); }}
              onBlur={() => setTouched(text.trim() !== '')}
            />
          </label>
          {/* Medidor de longitud, igual al de la extensión: la marca blanca es el mínimo (100 palabras). */}
          <div className={`analyze-meter analyze-meter--${check.level}`}>
            <div className="analyze-meter-head">
              <span className="label" aria-hidden="true">Longitud</span>
              <span className="mono"><b>{check.words.toLocaleString('es-PE')}</b> {check.words === 1 ? 'palabra' : 'palabras'}</span>
            </div>
            <div className="analyze-track" aria-hidden="true">
              {Array.from({ length: METER_CELLS }, (_, index) => (
                <i key={index} className={index < Math.round((check.value / 100) * METER_CELLS) ? 'on' : undefined} />
              ))}
              <b style={{ left: `${check.marker}%` }} />
            </div>
            <p id="analyze-hint" className={`analyze-hint${showProblem ? ' is-problem' : ''}`} role={showProblem ? 'alert' : undefined}>
              {check.message}
            </p>
          </div>
          {state.status === 'error' && <p className="alert" role="alert" style={{ margin: 0 }}>{state.error}</p>}
          <div className="analyze-actions">
            <button type="submit" className="btn" disabled={working || !check.canSubmit}>
              {working ? 'Analizando…' : 'Analizar'}
            </button>
          </div>
          {llm.notice && <p className="llm-notice" role="status">{llm.notice}</p>}
          {working && <Loader code="Analizando texto" label="Analizando el texto" rows={0} />}
        </form>
      )}

      {state.status === 'done' && view && (
        <div className="detail boot" aria-live="polite">
          <section className={`panel panel--tone detail-verdict tone-${view.tone}`}>
            <Dial view={view} />
            <p className="display" style={{ margin: '4px 0 16px', textAlign: 'center', fontSize: 15, color: 'var(--tone)' }}>
              {view.level?.label ?? 'Sin resultado unificado'}
            </p>
            <p className="agreement-row"><Agreement view={view} quiet /></p>
            <Spectrum view={view} ends />
            <div className="legend" style={{ justifyContent: 'center' }}>
              <span style={{ '--tone': CRITERIA.mbert.color }}><i className="led" />BETO ▼</span>
              <span style={{ '--tone': CRITERIA.bilstm.color }}><i className="led" />BiLSTM ▲</span>
              <span className={`tone-${view.tone}`}><i className="led" />Resultado final ◆</span>
            </div>
            <p className="muted" style={{ margin: '16px 0 0', fontSize: 13 }}>
              Es una estimación a partir de la forma en que está escrito el texto. No comprueba si los hechos son ciertos.
            </p>
          </section>

          <section className="panel panel--accent">
            <h3 className="h-panel" style={{ margin: '0 0 16px' }}>Las revisiones</h3>
            {/* El verificador va primero y más grande: es el que comprueba la noticia. */}
            <div className="analyze-verify">
              <WebPanel verification={verification} simple prominent />
            </div>
            <div className="analyze-models">
              {view.models.map((model) => (
                <ModelPanel key={model.key} model={model} output={state.outputs?.[model.key]} simple compact />
              ))}
            </div>
            <div className="analyze-actions" style={{ marginTop: 20 }}>
              <Link className="btn" to={`/resultados/${state.id}`}>Ver detalle</Link>
              <button type="button" className="btn btn--ghost" onClick={again}>Analizar otro texto</button>
            </div>
            <AgreementVote analysisId={state.id} />
          </section>
        </div>
      )}
    </>
  );
}
