import { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import AgreementVote from './AgreementVote.jsx';
import { CriterionIcon, Dial, Spectrum, StatusTags } from './Analysis.jsx';
import { ModelPanel } from '../pages/ResultDetail.jsx';
import { Loader } from './ui.jsx';
import { analyzeText } from '../lib/api.js';
import { presentLlmStatus } from '../lib/services.js';
import { MAX_CHARS, analysisErrorMessage, checkText, toPresentable } from '../lib/analyze.js';
import { CRITERIA, presentAnalysis } from '../lib/presentation.js';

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

  async function submit(event) {
    event.preventDefault();
    if (working) return;
    setTouched(true);
    if (!check.canSubmit) return;
    controller.current?.abort();
    controller.current = new AbortController();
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
            <div className="chips" style={{ marginBottom: 14 }}>
              <StatusTags view={view} chain={false} />
              {view.truncated && <span className="tag" title="El texto superaba lo que leen los modelos; se analizó el comienzo.">Se leyó solo el comienzo</span>}
            </div>
            {/* Mismas tarjetas de los modelos que el detalle del análisis. */}
            <div className="analyze-models">
              {view.models.map((model) => (
                <ModelPanel key={model.key} model={model} output={state.outputs?.[model.key]} original={text} simple compact />
              ))}
            </div>
            <div className="analyze-web">
              <CriterionIcon name="web" />
              <div style={{ minWidth: 0 }}>
                <h4 className="h-panel" style={{ margin: 0, color: CRITERIA.web.color }}>{CRITERIA.web.name}</h4>
                <span className="label">Busca en otras fuentes</span>
              </div>
              <span className="tag">{view.verification.label}</span>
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
