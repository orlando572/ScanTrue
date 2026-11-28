import { Fragment, useState } from 'react';
import { useLocation, useNavigate, useParams } from 'react-router-dom';
import AgreementVote from '../components/AgreementVote.jsx';
import {
  CriterionIcon, Dial, Fragments, Source, Spectrum, StatusTags,
} from '../components/Analysis.jsx';
import { ErrorState, Icon, Loader, SegmentBar } from '../components/ui.jsx';
import HighlightedText from '../components/HighlightedText.jsx';
import { publicApi } from '../lib/api.js';
import { useLoad } from '../lib/hooks.js';
import { CRITERIA, percent, presentAnalysis, presentComprobacion, presentDiscrepancy, readSplit } from '../lib/presentation.js';

const CHECKS = {
  registro_coincide: { tag: 'tag--ok', short: 'Coincide', text: 'El análisis no ha cambiado desde que se guardó.' },
  registro_no_coincide: { tag: 'tag--fail', short: 'No coincide', text: 'Lo guardado es distinto de lo que se muestra aquí.' },
  registro_pendiente: { tag: '', short: 'Pendiente', text: 'Todavía se está guardando. Prueba de nuevo en unos minutos.' },
  registro_no_enviado: { tag: '', short: 'Sin guardar', text: 'Este análisis no se guardó en blockchain.' },
  sin_confirmar: { tag: '', short: 'Pendiente', text: 'Ya se envió, pero falta que la red lo confirme. Prueba en unos minutos.' },
  blockchain_no_configurada: { tag: 'tag--warn', short: 'No disponible', text: 'Este servidor no tiene blockchain configurada, así que no se puede comprobar.' },
};
const CHECK_ERROR = { tag: 'tag--warn', short: 'Sin respuesta', text: 'No pudimos comprobarlo en este momento.' };

// Qué hace cada revisión, dicho sin tecnicismos (igual que en la portada).
const ROLES = {
  bilstm: 'Lee palabra por palabra',
  mbert: 'Lee cada palabra en su contexto',
  web: 'Busca en otras fuentes',
};

// Estado del guardado en blockchain, en una frase.
const CHAIN_TEXT = {
  ok: 'Este análisis quedó guardado en blockchain, así que nadie puede cambiarlo después.',
  wait: 'Se está guardando en blockchain. Cuando termine, nadie podrá cambiarlo.',
  fail: 'No se pudo guardar en blockchain.',
};

// La dirección de la noticia, legible (sin %C3%B3…); el enlace usa la original.
function readableUrl(url) {
  try { return decodeURI(url); } catch { return url; }
}

// Lo que respondió y lo que leyó un modelo: su texto es un prefijo del fragmento original.
// `simple`: versión del detalle público, sin versiones ni términos técnicos (Casos usa la completa).
// `compact`: sin la frase de lo que hace el modelo ni el rótulo «Probabilidad de ser falsa» (la página Analizar).
export function ModelPanel({ model, output, original, simple = false, compact = false }) {
  const split = readSplit(original, output?.texto_modelo);
  const reading = split ? (split.rest ? 'Leyó solo el comienzo: llegó a su límite' : 'Leyó el texto completo') : null;
  return (
    <article className="panel" style={{ '--edge': `color-mix(in srgb, ${model.color} 45%, var(--color-line))`, '--c': model.color }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
        <CriterionIcon name={model.key} />
        <div style={{ minWidth: 0 }}>
          <h3 className="h-panel" style={{ margin: 0, color: model.color }}>{model.name}</h3>
          {!compact && <span className="label">{simple ? ROLES[model.key] : output?.version ?? 'Sin versión registrada'}</span>}
        </div>
      </div>
      {model.percentage ? (
        <>
          <div style={{ display: 'flex', alignItems: 'baseline', justifyContent: 'space-between', gap: 12, margin: '16px 0 8px' }}>
            <span className="mono" style={{ fontSize: 30 }}>{model.percentage}</span>
            {model.classification && (
              <span className={`tag ${model.classification === 'falsa' ? 'tag--fail' : 'tag--ok'}`}>
                {simple ? `Dice: ${model.classification === 'falsa' ? 'falsa' : 'verdadera'}` : `Clase ${model.classification}`}
              </span>
            )}
          </div>
          {simple && !compact && <p className="label" style={{ margin: '0 0 10px' }}>Probabilidad de ser falsa</p>}
          <SegmentBar value={model.value} color={model.color} />
          <p className="label" style={{ margin: '12px 0 0' }}>
            {simple
              ? [model.level, reading].filter(Boolean).join(' · ')
              : `${model.level}${output?.tokens_leidos ? ` · ${output.tokens_leidos} ${model.key === 'mbert' ? 'subpalabras' : 'palabras'} leídas` : ''}`}
          </p>
          {split && (
            <details style={{ marginTop: 12 }}>
              <summary className="text-link">Ver el texto que leyó</summary>
              <p className="read-text">{split.read}<span className="rest">{split.rest}</span></p>
              {split.rest && <p className="label" style={{ margin: '8px 0 0' }}>En gris: lo que quedó fuera del límite de este modelo.</p>}
              {split.cleaned && <p className="label" style={{ margin: '8px 0 0' }}>No tuvo en cuenta nombres de medios, firmas ni enlaces.</p>}
            </details>
          )}
        </>
      ) : <p className="muted" style={{ margin: '16px 0 0' }}>No disponible: este modelo no respondió en este análisis.</p>}
    </article>
  );
}

// Un grupo de fuentes dentro de «Ver fuentes»; no se dibuja si está vacío.
function SourceGroup({ title, sources, note = null, compact = false }) {
  if (sources.length === 0) return null;
  return (
    <div className={`source-group${compact ? ' source-group--compact' : ''}`}>
      <span className="label">{title}</span>
      {note && <p className="muted" style={{ margin: '4px 0 0', fontSize: 13 }}>{note}</p>}
      <ul className="sources">
        {sources.map((source) => (
          <li key={source.id}>
            <span>
              {source.url ? <a href={source.url} target="_blank" rel="noopener noreferrer nofollow">{source.text}</a> : source.text}
              <span className="label" style={{ display: 'block' }}>{[source.domain, source.date].filter(Boolean).join(' · ')}</span>
            </span>
            {!compact && (source.type || source.factcheck || source.stance) && (
              <span className="chips">
                {source.type && <span className={`tag stype stype--${source.type.key}`}>{source.type.label}</span>}
                {source.factcheck && <span className="tag stype">Google Fact Check</span>}
                {source.stance && !source.original && <span className={`tag stance stance--${source.stance.key}`}>{source.stance.label}</span>}
              </span>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}

// Comprobación con fuentes de internet. `footer` es para lo que solo ve el administrador
// (intentos, causa de la falla y el botón de reintento). En el detalle público (`simple`) se ve
// apagada mientras no haya verificación.
export function WebPanel({ verification, footer = null, simple = false }) {
  const color = CRITERIA.web.color;
  const { sources, groups } = verification;
  const off = simple && verification.state === 'none';
  const done = verification.state === 'done';
  return (
    <article className={`panel verify${off ? ' panel--off' : ''}`} style={{ '--edge': `color-mix(in srgb, ${color} ${off ? 20 : 45}%, var(--color-line))`, '--c': color }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
        <CriterionIcon name="web" />
        <div style={{ minWidth: 0, flex: 1 }}>
          <h3 className="h-panel" style={{ margin: 0, color }}>{CRITERIA.web.name}</h3>
          <span className="label">{simple ? ROLES.web : 'Tercer criterio'}</span>
        </div>
      </div>
      {verification.state === 'none' ? (
        <>
          <span className="tag" style={{ marginTop: 16 }}>Sin verificar</span>
          <p className="muted" style={{ margin: '10px 0 0' }}>
            {simple
              ? 'Esta noticia no se comprobó con fuentes de internet.'
              : 'Este análisis no tiene comprobación con fuentes: el resultado depende solo de los dos modelos.'}
          </p>
        </>
      ) : done ? (
        <>
          <p className={`verify-state tone-${verification.tone}`}>
            <Icon name={verification.icon} /><span>{verification.label}</span>
          </p>
          <p className="verify-phrase">{verification.phrase}</p>
          {verification.explanation && <p className="muted" style={{ margin: '8px 0 0' }}>{verification.explanation}</p>}
        </>
      ) : (
        <>
          <p className="verify-wait">{verification.label}</p>
          {verification.note && <p className="muted" style={{ margin: '6px 0 0' }}>{verification.note}</p>}
        </>
      )}
      {done && sources.length > 0 && (
        <details style={{ marginTop: 12 }}>
          <summary className="text-link">Ver fuentes</summary>
          <SourceGroup title="Usadas para decidir" sources={groups.decisive} />
          <SourceGroup title="Revisadas, pero no hablan de esto" sources={groups.unrelated} compact />
          <SourceGroup
            title="Nota original" sources={groups.original}
            note="Es la misma noticia que analizaste; no cuenta como confirmación."
          />
        </details>
      )}
      {done && (
        <p className="label" style={{ margin: '12px 0 0' }}>
          Comprobado automáticamente por una IA con fuentes de internet. Puede equivocarse: revisa las fuentes antes de compartir.
        </p>
      )}
      {footer}
    </article>
  );
}

function ChainCheck({ id }) {
  const [state, setState] = useState({ loading: false, data: null, error: null });
  async function check() {
    setState({ loading: true, data: null, error: null });
    try { setState({ loading: false, data: await publicApi(`/publico/analisis/${id}/verificacion`), error: null }); }
    catch (error) { setState({ loading: false, data: null, error }); }
  }
  const result = state.data ? CHECKS[state.data.detalle] ?? CHECK_ERROR : null;
  return (
    <div style={{ marginTop: 14 }}>
      <button type="button" className="btn btn--ghost btn--small" onClick={check} disabled={state.loading}>
        {state.loading ? 'Comprobando…' : 'Comprobar que no ha cambiado'}
      </button>
      {result && <p style={{ margin: '10px 0 0' }} role="status"><span className={`tag ${result.tag}`} style={{ marginRight: 8 }}>{result.short}</span>{result.text}</p>}
      {state.error && <p className="alert" style={{ marginTop: 10 }} role="alert">{state.error.message}</p>}
    </div>
  );
}

// Flecha de volver: si se llegó desde la web, regresa a la página anterior (la lista con sus
// filtros); si se abrió el enlace directo, va a Resultados.
function BackButton() {
  const navigate = useNavigate();
  const location = useLocation();
  return (
    <button
      type="button" className="btn btn--ghost back-btn" aria-label="Volver" title="Volver"
      onClick={() => (location.key !== 'default' ? navigate(-1) : navigate('/resultados'))}
    >
      <Icon name="back" />
    </button>
  );
}

function PageTitle() {
  return (
    <div className="title-row">
      <BackButton />
      <h1 className="display h-page" style={{ margin: 0 }}>Detalle del análisis</h1>
    </div>
  );
}

export default function ResultDetail() {
  const { id } = useParams();
  const { data, error, loading, reload } = useLoad((signal) => publicApi(`/publico/analisis/${id}`, { signal }), [id]);

  if (loading) return <div className="shell page-head"><Loader code="Abriendo archivo" label="Cargando el análisis" rows={2} /></div>;
  if (error) {
    return (
      <div className="shell page-head">
        <PageTitle />
        <div style={{ marginTop: 18 }}>
          {error.status === 404
            ? <div className="alert alert--info">Este análisis no existe o ya no está publicado.</div>
            : <ErrorState error={error} onRetry={reload} />}
        </div>
      </div>
    );
  }

  const view = presentAnalysis(data);
  const original = data.texto_original ?? data.texto;
  const unified = data.resultado_unificado;
  const discrepancy = presentDiscrepancy(view);
  const comprobacion = presentComprobacion(data.comprobacion);

  return (
    <div className="shell">
      <header className="page-head">
        <PageTitle />
        <div className="card-meta" style={{ margin: '14px 0 0' }}>
          <span>{view.date}</span>
          <Source view={view} />
          {view.words && <span>{view.words}</span>}
          {view.truncated && <span className="tag" title="El texto superaba lo que leen los modelos; se analizó el comienzo.">Se leyó solo el comienzo</span>}
          <StatusTags view={view} chain={false} />
          {comprobacion && (
            <span className={comprobacion.tone ? `tag tag--${comprobacion.tone}` : 'tag'}>
              <span style={{ display: 'inline-flex', width: 12, height: 12 }}><Icon name={comprobacion.icon} /></span>
              {comprobacion.text}
            </span>
          )}
        </div>
      </header>

      <div className="detail boot">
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

        <section className="panel panel--accent detail-text">
          <h2 className="h-panel" style={{ margin: '0 0 16px' }}>
            Texto de la noticia
          </h2>
          {/* En el detalle se ve la dirección completa de la noticia, no solo el sitio. */}
          {view.url && (
            <p className="source-url">
              <span className="label">Página de origen</span>
              <a href={view.url} target="_blank" rel="noopener noreferrer nofollow">
                <i className="led" style={{ '--led': 'var(--color-acid)' }} />
                <span>{readableUrl(view.url)}</span>
                <Icon name="external" />
              </a>
            </p>
          )}
          <Fragments fragments={view.fragments} />
          <HighlightedText analysisId={id} />
          {/* La pregunta va al fondo de la tarjeta del texto, aunque el texto sea corto. */}
          <div className="detail-vote">
            <AgreementVote analysisId={id} />
          </div>
        </section>
      </div>

      <section className="detail-block">
        <h2 className="display h-section">Cómo está escrito</h2>
        <div className="detail-criteria detail-criteria--models boot">
          {view.models.map((model) => (
            <ModelPanel key={model.key} model={model} output={data.resultados?.[model.key]} original={original} simple />
          ))}
        </div>
      </section>

      <section className="detail-block">
        <h2 className="display h-section">Comprobación con fuentes</h2>
        {discrepancy && <p className="alert alert--info" role="note" style={{ margin: '0 0 16px' }}>{discrepancy}</p>}
        <div className="boot">
          <WebPanel verification={view.verification} simple />
        </div>
      </section>

      <section className="panel detail-block">
        <div style={{ display: 'flex', alignItems: 'center', gap: 14 }}>
          <span className="criterion-icon" style={{ '--c': 'var(--color-muted)', flex: 'none' }}><Icon name="chain" /></span>
          <div style={{ minWidth: 0 }}>
            <h2 className="h-panel" style={{ margin: '0 0 4px' }}>Constancia del análisis</h2>
            <p className="muted" style={{ margin: 0 }}>{CHAIN_TEXT[view.chain.state]}</p>
          </div>
        </div>
        <ChainCheck id={id} />
        <details className="tech">
          <summary className="text-link">Datos técnicos</summary>
          <dl className="kv">
            <dt>Código</dt>
            <dd>{view.code}</dd>
            <dt>Combinación</dt>
            <dd>{unified?.version_combinacion ?? unified?.version_regla ?? '—'}</dd>
            <dt>Pesos</dt>
            <dd>{unified ? `BETO ${percent(unified.pesos_aplicados?.mbert)} · BiLSTM ${percent(unified.pesos_aplicados?.bilstm)}` : '—'}</dd>
            {view.models.map((model) => (
              <Fragment key={model.key}>
                <dt>Versión {model.name}</dt>
                <dd>{data.resultados?.[model.key]?.version ?? '—'}</dd>
              </Fragment>
            ))}
            <dt>Huella del texto</dt>
            <dd title="SHA-256 del texto analizado">{data.hash_texto.slice(0, 16)}…</dd>
            <dt>Blockchain</dt>
            <dd>{view.chain.label}</dd>
            {data.hash_transaccion && <><dt>Transacción</dt><dd>{data.hash_transaccion.slice(0, 18)}…</dd></>}
          </dl>
        </details>
      </section>
    </div>
  );
}
