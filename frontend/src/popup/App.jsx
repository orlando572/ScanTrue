import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { getServiceHealth } from '../shared/api.js';
import { sendExtensionMessage } from './extension-message.js';
import ResultScreen from './screens/ResultScreen.jsx';
import BreakdownScreen from './screens/BreakdownScreen.jsx';
import HistoryScreen from './screens/HistoryScreen.jsx';
import HistoryDetailScreen from './screens/HistoryDetailScreen.jsx';
import NoticesScreen from './screens/NoticesScreen.jsx';
import MetricsScreen from './screens/MetricsScreen.jsx';
import AccountScreen from './screens/AccountScreen.jsx';
import RegisterScreen from './screens/RegisterScreen.jsx';
import LoginScreen from './screens/LoginScreen.jsx';
import ScreenHeader, { ChevronIcon } from './components/ScreenHeader.jsx';
import { LedStrip, ScanEye, SegmentTrack } from './components/HudDecor.jsx';
import { LoaderSweep } from './components/HudLoader.jsx';
// El mismo fondo interactivo que la web.
import VectorField from '../../../web/src/components/VectorField.jsx';
import { countWords, hasSelectionText, meterState, presentFragments, resultForSelection } from './selection-presentation.js';
import { keepsSource, sourceOf } from '../shared/selection.js';
import { presentLlmStatus, presentServices } from './service-presentation.js';
import { backScreen, openScreen, sectionFor } from './navigation.js';
import { bellLabel, unreadBadgeText } from './notice-presentation.js';
import { NOTICE_PUSHED_KEY, PENDING_NOTICE_KEY, parsePendingNotice } from '../shared/notices.js';
import scanTrueMark from './assets/scantrue-mark.svg';

// Misma App en el panel lateral (sidepanel.html) y en el popup (popup.html).
const inPanel = typeof document !== 'undefined' && document.body.classList.contains('in-panel');

// Tiempo que se muestran los avisos que se cierran solos (la barra de cuenta atrás usa el mismo valor).
const NOTICE_MS = 6000;
// Tiempo que se muestra en el panel el aviso de un fragmento rechazado.
const REJECTED_MS = 6000;

const titles = { P01: 'Inicio', P02: 'Texto para analizar', P04: 'Analizando texto', P05: 'Resultado del análisis', P06: 'Desglose por modelo', P07: 'Historial de análisis', P08: 'Análisis anterior', P09: 'Pruebas del modelo', P10: 'Notificaciones', P11: 'Cuenta', P12: 'Crear cuenta', P13: 'Iniciar sesión' };

function Icon({ name }) {
  const paths = {
    history: <><path d="M4 12a8 8 0 1 0 2.4-5.7M4 4v4h4" /><path d="M12 7v5l3 2" /></>,
    bell: <><path d="M6 17v-6a6 6 0 0 1 12 0v6l2 2H4z" /><path d="M10 21h4" /></>,
    metrics: <><path d="M3 20h18" /><path d="M5 17v-5h3v5M10.5 17V5h3v12M16 17V9h3v8" /></>,
    account: <><path d="M12 3l4 4-4 4-4-4z" /><path d="M4 21v-3l4-4h8l4 4v3" /></>,
    back: <path d="m14 5-7 7 7 7" />,
  };
  return <svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="square" strokeLinejoin="miter">{paths[name]}</svg>;
}

function Brand({ onHome, disabled }) {
  return <button type="button" className="brand-button" aria-label="ScanTrue, ir al inicio" title="Ir al inicio" onClick={onHome} disabled={disabled}>
    <img src={scanTrueMark} alt="" className="brand-mark" />
    <span aria-hidden="true">
      <span className="brand-word">SCAN<i>//</i>TRUE</span>
      <span className="brand-sub">Análisis de noticias</span>
    </span>
  </button>;
}

const serviceLabels = {
  checking: 'Comprobando servicio…',
  available: 'Servicio disponible',
  degraded: 'Servicio parcialmente disponible',
  unavailable: 'La API local no responde. Enciéndela en este equipo y vuelve a intentarlo.',
  unknown: 'No se pudo confirmar el estado del servicio.',
};
const serviceCodes = { checking: 'Conectando…', available: 'En línea', degraded: 'Servicio limitado', unavailable: 'Sin conexión', unknown: 'Estado desconocido' };
// Rótulo sobre el ojo del inicio: dice en palabras si se puede analizar ahora.
const homeStatus = { checking: 'Conectando…', available: 'Listo para analizar', degraded: 'Funciona en parte', unavailable: 'Sin conexión', unknown: 'Estado sin confirmar' };

// Aviso junto a la acción principal, solo cuando el servicio no está disponible.
function ServiceAlert({ health, onRetry }) {
  if (health !== 'unavailable' && health !== 'unknown') return null;
  return <div className={`hud-panel ${health === 'unavailable' ? 'hud-panel--false' : 'hud-panel--amber'} mt-4`} role="alert">
    <p className="hud-code" aria-hidden="true">{serviceCodes[health]}</p>
    <p className="mt-1 text-sm leading-5 text-ink">{serviceLabels[health]}</p>
    <button type="button" className="secondary-button mt-3" onClick={onRetry}>Reintentar</button>
  </div>;
}

// Hay fragmentos de otra página: no se mezclan. Se elige entre empezar de nuevo aquí o conservarlos.
// Alerta del panel con el tono según la gravedad: coral para errores, ámbar para decisiones
// (banda de advertencia, borde grueso y destello) e `info` para avisos sin peligro (violeta, sin
// banda ni destello). Al mostrarse, el panel se desplaza hasta ella. `timedMs` la cierra sola.
function Alarm({ title, tone = 'coral', timedMs, children }) {
  const element = useRef(null);
  const info = tone === 'info';
  useEffect(() => { element.current?.scrollIntoView?.({ block: 'nearest' }); }, []);
  return <div ref={element} className={`hud-panel hud-panel--alarm${tone === 'amber' ? ' hud-panel--alarm-amber' : info ? ' hud-panel--alarm-info' : ''}${timedMs ? ' notice-timed' : ''} mt-4`} style={timedMs ? { '--notice-ms': `${timedMs}ms` } : undefined} role={info ? 'status' : 'alert'}>
    {!info && <div className="hazard-band" aria-hidden="true" />}
    <p className="alarm-title">{!info && <span aria-hidden="true">▲ </span>}{title}</p>
    {children}
    {timedMs ? <span className="notice-timer" aria-hidden="true" /> : null}
  </div>;
}

function ConflictAlert({ conflict, busy, onRestart, onKeep }) {
  if (!conflict) return null;
  const one = conflict.count === 1;
  const from = conflict.domain ? ` de ${conflict.domain}` : ' de otra página';
  return <Alarm title="Ya tienes texto de otra noticia" tone="amber">
    <p className="mt-2 text-sm leading-5 text-ink">Tienes {conflict.count} {one ? 'fragmento' : 'fragmentos'}{from}. Solo se analiza una noticia a la vez.</p>
    <button type="button" className="primary-button mt-3" onClick={onRestart} disabled={busy}>{one ? 'Borrarlo y empezar aquí' : 'Borrarlos y empezar aquí'}</button>
    <button type="button" className="secondary-button mt-2" onClick={onKeep} disabled={busy}>{conflict.domain ? `Seguir con ${conflict.domain}` : 'Seguir con la anterior'}</button>
  </Alarm>;
}

const rejectionTexts = {
  other_page: 'Ese texto es de otra noticia. Solo se analiza una a la vez.',
  duplicate: 'Ese texto ya está en la lista.',
};

// Avisos de la selección que llegan del servicio: la pestaña cambió de página, se rechazó un
// fragmento (se cierra solo) o se está mirando otra pestaña con el modo activo.
function SelectionNotice({ notice, selectionMode, onDismiss, onStop }) {
  if (notice?.kind === 'navigated') return <Alarm title="Saliste de la noticia" tone="info">
    <p className="mt-2 text-sm leading-5 text-ink">La selección terminó. {notice.count === 1 ? 'Tu fragmento' : `Tus ${notice.count} fragmentos`}{notice.domain ? ` de ${notice.domain}` : ''} {notice.count === 1 ? 'sigue' : 'siguen'} aquí.</p>
    <button type="button" className="secondary-button mt-3" onClick={onDismiss}>Entendido</button>
  </Alarm>;
  if (notice?.kind === 'rejected') return <Alarm key={notice.at} title="No se añadió" timedMs={REJECTED_MS}>
    <p className="mt-2 text-sm leading-5 text-ink">{rejectionTexts[notice.reason] ?? 'Ese texto no se pudo añadir.'}</p>
  </Alarm>;
  if (notice?.kind === 'other_tab' && selectionMode) return <Alarm title="Estás en otra pestaña" tone="amber">
    <p className="mt-2 text-sm leading-5 text-ink">Solo se marca texto en la pestaña{notice.domain ? ` de ${notice.domain}` : ' anterior'}. Vuelve a ella para seguir.</p>
    <button type="button" className="secondary-button mt-3" onClick={onStop}>Terminar selección</button>
  </Alarm>;
  return null;
}

function selectionDomain(url) {
  try {
    const parsed = new URL(url);
    return /^https?:$/.test(parsed.protocol) ? parsed.hostname : null;
  } catch { return null; }
}

function validationMessage(operation) {
  if (/(?:al menos|mínim[oa]).{0,40}token/i.test(`${operation?.message ?? ''} ${operation?.correction ?? ''}`)) {
    return 'El texto es muy corto. Añade más contenido.';
  }
  return [operation?.message, operation?.correction].filter(Boolean).join(' ');
}

function RemoveIcon() {
  return <svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="square"><path d="M6 6l12 12M18 6 6 18" /></svg>;
}

function SelectionScreen({ selection, error, selecting, selectionMode, submitting, notice, llmNotice, conflict, hasResult, onViewResult, onAnalyze, onAddText, onRestart, onKeep, onDismissNotice, onStop, onEdit, onBack, onRemoveFragment, onClear }) {
  const domain = selectionDomain(selection.url);
  const fragments = presentFragments(selection);
  const meter = meterState(countWords(selection.text));
  return <>
    <ScreenHeader title="Texto para analizar" onBack={onBack} action={hasResult && <button type="button" className="hud-back hud-forward" aria-label="Ver resultado" title="Ver resultado" onClick={onViewResult}><ChevronIcon /></button>}>
      {selectionMode && <span className="live-chip mt-2" role="status"><span aria-hidden="true">Seleccionando</span><span className="sr-only">Modo selección activo en la página</span></span>}
    </ScreenHeader>
    {domain
      ? <p className="hud-readout mt-4">Origen: <b>{domain}</b></p>
      : hasSelectionText(selection) && <p className="hud-readout mt-4">Texto escrito o pegado a mano.</p>}
    {/* Las alertas van arriba, bajo el título: es lo primero que se ve. */}
    <ConflictAlert conflict={conflict} busy={selecting || submitting} onRestart={onRestart} onKeep={onKeep} />
    <SelectionNotice notice={notice} selectionMode={selectionMode} onDismiss={onDismissNotice} onStop={onStop} />
    {selection.mixedArticles && <p className="alarm-note mt-4" role="status"><span aria-hidden="true">▲ </span>Parece que hay texto de dos noticias distintas. Quita lo que no sea de la misma.</p>}

    <div className={`word-meter word-meter--${meter.level} mt-4`}>
      <div className="flex items-baseline justify-between gap-2">
        <span className="hud-code hud-code--accent" aria-hidden="true">Longitud</span>
        <span className="hud-readout"><b>{meter.words}</b> palabras</span>
      </div>
      <SegmentTrack value={meter.value} segments={24} marker={meter.marker} />
      <p id="word-meter-message" className="mt-1.5 text-[12px] leading-[18px] text-muted">{meter.message}</p>
    </div>

    {/* La acción principal va junto al medidor: no hay que bajar hasta el final de la lista. */}
    {error && <p className="hud-alert mt-3 text-[12px] leading-[18px]" role="alert">{error}</p>}
    {/* Ya analizado y sin cambios: se vuelve al resultado en lugar de analizar otra vez (evita duplicados). */}
    {hasResult
      ? <>
        <button type="button" className="primary-button mt-4" onClick={onViewResult}>Ver resultado<span className="size-5" aria-hidden="true"><ChevronIcon /></span></button>
        <p className="mt-2 text-[11px] leading-4 text-muted">Ya analizaste este texto. Si lo cambias, podrás analizarlo de nuevo.</p>
      </>
      : <>
        <button type="button" className="primary-button mt-4" onClick={onAnalyze} disabled={submitting || selecting || !meter.ready} aria-describedby="word-meter-message">{submitting ? 'Iniciando análisis…' : 'Analizar'}</button>
        <p className="mt-2 text-[11px] leading-4 text-muted">Se publicará en la web de ScanTrue, sin tu nombre.</p>
      </>}
    {/* Verificación con LLM caída o desactivada: el resultado rápido funciona igual. */}
    {llmNotice && <p className="llm-notice mt-3" role="status">{llmNotice}</p>}

    <div className="input-buffer-meta mt-5 items-center">
      <span className="hud-code hud-code--accent" aria-hidden="true">Fragmentos · {String(fragments.length).padStart(2, '0')} marcados</span>
      <button type="button" className="clear-link" aria-label="Vaciar la selección" title="Empezar de cero" onClick={onClear} disabled={submitting || !selection.text.trim()}>Vaciar</button>
    </div>
    {fragments.length === 0
      ? <p className="fragment-empty">{selectionMode ? 'Selecciona texto en la página para añadirlo aquí.' : 'Aún no hay texto. Pulsa «Seleccionar texto» o escríbelo en «Escribir o pegar texto».'}</p>
      : <ul className="fragment-list">{fragments.map((fragment) => <li key={fragment.id} className="fragment-item">
        <span className="fragment-number" aria-hidden="true">#{fragment.number}</span>
        <p className="fragment-text">{fragment.text}</p>
        <button type="button" className="fragment-remove" aria-label={`Quitar fragmento ${fragment.number}`} title="Quitar fragmento" onClick={() => onRemoveFragment(fragment.id)} disabled={submitting}><RemoveIcon /></button>
      </li>)}</ul>}

    <details className="metrics-details mt-4">
      <summary>Escribir o pegar texto<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="square"><path d="m6 9 6 6 6-6" /></svg></summary>
      <div className="border-t border-line p-3">
        <textarea className="selection-preview text-editor w-full resize-none overflow-y-auto text-sm leading-5" aria-label="Texto para analizar" placeholder="Escribe o pega texto aquí" value={selection.text} onChange={(event) => onEdit(event.target.value)} disabled={submitting || selecting} />
      </div>
    </details>

    {!selectionMode && !conflict && <button type="button" className="secondary-button mt-5" onClick={onAddText} disabled={submitting || selecting}>{selecting ? 'Preparando selección…' : fragments.length ? 'Seleccionar más texto' : 'Seleccionar texto'}</button>}
  </>;
}

function AnalysisScreen({ operation, onHistory, onBack, onRetry }) {
  const [slow, setSlow] = useState(false);
  useEffect(() => {
    if (operation?.status && operation.status !== 'working') return;
    const remaining = Math.max(0, 12_000 - (Date.now() - (operation?.startedAt ?? Date.now())));
    setSlow(remaining === 0);
    const timer = setTimeout(() => setSlow(true), remaining);
    return () => clearTimeout(timer);
  }, [operation?.id, operation?.status, operation?.startedAt]);

  if (operation?.status === 'uncertain') return <section className="analysis-message" role="alert">
    <div className="hud-panel hud-panel--amber">
      <h1 className="screen-title">No pudimos confirmar el resultado</h1>
      <p className="mt-3 text-sm leading-5 text-muted">Revisa tu historial antes de intentarlo de nuevo.</p>
    </div>
    <button type="button" className="secondary-button mt-6" onClick={onHistory}>Revisar historial</button>
  </section>;

  if (['session_error', 'service_error', 'storage_error', 'error'].includes(operation?.status)) {
    const session = operation.status === 'session_error';
    const storage = operation.status === 'storage_error';
    const title = session ? 'No pudimos iniciar tu sesión' : storage ? 'No pudimos guardar el análisis' : 'No pudimos iniciar el análisis';
    return <section className="analysis-message" role="alert">
      <div className="hud-panel hud-panel--false">
        <h1 className="screen-title">{title}</h1>
        <p className="mt-3 text-sm leading-5 text-muted">{session ? 'Comprueba que el servicio esté disponible e inténtalo de nuevo.' : storage ? 'El resultado no se pudo guardar o completar.' : operation.message}</p>
      </div>
      {operation.retryable && <button type="button" className="primary-button mt-6" onClick={onRetry}>Reintentar</button>}
      <button type="button" className="secondary-button mt-3" onClick={onBack}>Volver al texto</button>
    </section>;
  }

  return <section className="analysis-wait" role="status" aria-live="polite">
    <ScanEye active />
    <h1 className="screen-title mt-6">Analizando texto</h1>
    <p className={`mt-2 text-[12px] leading-[18px] ${slow ? 'text-amber' : 'text-muted'}`}>{slow ? 'Está tardando más de lo habitual.' : 'Esto puede tardar un momento.'}</p>
    <LoaderSweep />
  </section>;
}

export default function App() {
  const [stack, setStack] = useState(['P01']);
  const [selection, setSelection] = useState(null);
  const [operation, setOperation] = useState(null);
  const [health, setHealth] = useState('checking');
  const [healthData, setHealthData] = useState(null);
  const [latency, setLatency] = useState(null);
  const [selectionError, setSelectionError] = useState('');
  const [analysisError, setAnalysisError] = useState('');
  const [selecting, setSelecting] = useState(false);
  const [selectionMode, setSelectionMode] = useState(false);
  // Fragmentos de otra página al intentar seleccionar, y aviso de que la pestaña cambió de página.
  const [conflict, setConflict] = useState(null);
  const [selectionNotice, setSelectionNotice] = useState(null);
  const [submitting, setSubmitting] = useState(false);
  const [clearing, setClearing] = useState(false);
  const [resultError, setResultError] = useState('');
  const [selectedAnalysisId, setSelectedAnalysisId] = useState(null);
  const [historyDetail, setHistoryDetail] = useState(null);
  const [deletedAnalysis, setDeletedAnalysis] = useState(null);
  const [detailDeleting, setDetailDeleting] = useState(false);
  const [accountSigningOut, setAccountSigningOut] = useState(false);
  const [accountNotice, setAccountNotice] = useState(null);
  // Avisos sin leer (el número de la campana) y el aviso que se debe abrir al entrar a Notificaciones.
  const [unread, setUnread] = useState(0);
  const [noticeFocus, setNoticeFocus] = useState(null);
  // Cambia con cada push recibido: la pantalla de avisos abierta se recarga sola.
  const [noticesVersion, setNoticesVersion] = useState(0);
  const analysisLock = useRef(false);
  const draftWrite = useRef(Promise.resolve());
  const draftVersion = useRef(0);
  const selectionRef = useRef(null);
  const popupScroll = useRef(null);
  const historyScroll = useRef(null);
  const current = stack.at(-1);
  // Desde el resultado, «Volver» regresa al texto analizado para poder editarlo.
  const resultStack = () => (hasSelectionText(selectionRef.current) ? ['P01', 'P02', 'P05'] : ['P01', 'P05']);
  selectionRef.current = selection;

  useLayoutEffect(() => {
    if (current === 'P07' && historyScroll.current !== null && popupScroll.current) {
      popupScroll.current.scrollTop = historyScroll.current;
    }
  }, [current]);

  const refreshHealth = useCallback(async () => {
    setHealth('checking');
    const started = performance.now();
    try {
      const data = await getServiceHealth();
      setLatency(Math.round(performance.now() - started));
      setHealthData(data ?? null);
      if (data?.estado === 'ok' || data?.estado === 'saludable') setHealth('available');
      else if (data?.estado === 'degradado') setHealth('degraded');
      else setHealth('unknown');
    } catch { setLatency(null); setHealthData(null); setHealth('unavailable'); }
  }, []);

  useEffect(() => { refreshHealth(); }, [refreshHealth]);
  const refreshUnread = () => {
    sendExtensionMessage({ type: 'GET_UNREAD_COUNT' })
      .then((response) => setUnread(response?.ok && Number.isInteger(response.unread) ? response.unread : 0))
      .catch(() => {});
  };
  // El service worker guarda el aviso que se tocó en la notificación del sistema; aquí se abre.
  const consumePendingNotice = async () => {
    try {
      const stored = (await chrome.storage.session.get(PENDING_NOTICE_KEY))[PENDING_NOTICE_KEY];
      const pending = parsePendingNotice(stored);
      if (!pending) return;
      await chrome.storage.session.remove(PENDING_NOTICE_KEY);
      setNoticeFocus({ ...pending, nonce: Date.now() });
      setStack(['P01', 'P10']);
    } catch { /* Sin almacenamiento: no hay aviso pendiente. */ }
  };
  useEffect(() => {
    Promise.allSettled([
      sendExtensionMessage({ type: 'GET_PENDING_SELECTION' }),
      sendExtensionMessage({ type: 'GET_ANALYSIS_OPERATION' }),
    ]).then(([pendingResult, activeResult]) => {
      const pending = pendingResult.status === 'fulfilled' ? pendingResult.value : null;
      const active = activeResult.status === 'fulfilled' ? activeResult.value : null;
      const foundSelection = pending?.ok && typeof pending.selection?.text === 'string' ? pending.selection : null;
      const foundOperation = active?.ok ? active.operation : null;
      if (foundSelection) setSelection(foundSelection);
      if (pending?.ok) { setSelectionMode(pending.selecting === true); setSelectionNotice(pending.notice ?? null); }
      if (foundOperation) setOperation(foundOperation);
      if (foundOperation?.status === 'completed') setStack(hasSelectionText(foundSelection) ? ['P01', 'P02', 'P05'] : ['P01', 'P05']);
      else if (['working', 'error', 'uncertain', 'session_error', 'service_error', 'storage_error'].includes(foundOperation?.status)) setStack(['P01', 'P02', 'P04']);
      // Una selección vacía (se vació el texto) no lleva a «Escoger texto»: se abre el inicio.
      else if (hasSelectionText(foundSelection)) {
        setStack(['P01', 'P02']);
        if (foundOperation?.status === 'validation') setAnalysisError(validationMessage(foundOperation));
      }
    }).catch(() => {}).then(() => consumePendingNotice());

    // Al abrir el panel se deja al día el número de avisos; no hay consultas periódicas.
    refreshUnread();

    if (typeof chrome === 'undefined' || !chrome.storage?.onChanged) return;
    const handleChange = (changes, area) => {
      if (area !== 'session') return;
      if (changes[PENDING_NOTICE_KEY]?.newValue) void consumePendingNotice();
      const pushed = changes[NOTICE_PUSHED_KEY]?.newValue;
      if (pushed) {
        if (Number.isInteger(pushed.unread) && pushed.unread >= 0) setUnread(pushed.unread);
        else refreshUnread();
        setNoticesVersion((version) => version + 1);
      }
      if ('selectionTargetTabId' in changes) setSelectionMode(changes.selectionTargetTabId.newValue !== undefined);
      if ('selectionNotice' in changes) setSelectionNotice(changes.selectionNotice.newValue ?? null);
      const pendingChange = changes.pendingSelection?.newValue;
      // Si se borra del almacenamiento, la App no conserva una copia vieja.
      if ('pendingSelection' in changes && !pendingChange) setSelection((previous) => previous && { text: '', fragments: [], url: null });
      if (pendingChange && pendingChange.updatedBy !== 'popup') {
        setSelection(pendingChange);
        if (pendingChange.updatedBy === 'page') setStack(['P01', 'P02']);
      }
      const next = changes.analysisOperation?.newValue;
      // Si se borra (el texto cambió o se empezó de nuevo), no se guarda en memoria un resultado viejo.
      if ('analysisOperation' in changes && !next) setOperation((previous) => previous?.status === 'working' ? previous : null);
      if (!next) return;
      setOperation(next);
      if (next.status === 'completed') setStack(resultStack());
      if (next.status === 'validation') {
        setAnalysisError(validationMessage(next));
        setStack(['P01', 'P02']);
      }
    };
    chrome.storage.onChanged.addListener(handleChange);
    return () => chrome.storage.onChanged.removeListener(handleChange);
  }, []);

  useEffect(() => {
    if (current !== 'P04' || operation?.status !== 'working') return;
    const timer = setInterval(() => {
      sendExtensionMessage({ type: 'GET_ANALYSIS_OPERATION' })
        .then((response) => {
          if (!response?.ok || !response.operation) return;
          setOperation(response.operation);
          if (response.operation.status === 'completed') setStack(resultStack());
          if (response.operation.status === 'validation') {
            setAnalysisError(validationMessage(response.operation));
            setStack(['P01', 'P02']);
          }
        })
        .catch(() => {});
    }, 5000);
    return () => clearInterval(timer);
  }, [current, operation?.status]);

  const open = (screen) => {
    if (!(screen in titles) || screen === current) return;
    if (screen === 'P07' && !stack.includes('P07')) {
      historyScroll.current = null;
      setDeletedAnalysis(null);
    }
    setStack((items) => openScreen(items, screen));
  };
  const back = () => setStack((items) => backScreen(items));
  const editSelection = (text) => {
    // Recortar el texto marcado conserva la página de origen; añadir texto que no estaba en
    // ella la quita (vuelve si se deshace el cambio). Vaciarlo borra también la página marcada.
    const filled = text.trim() !== '';
    const source = filled ? sourceOf(selectionRef.current) : null;
    const url = source?.url && keepsSource(source.text, text) ? source.url : null;
    const draft = { ...selectionRef.current, text, fragments: filled ? [{ id: 'manual', text }] : [], url, source, mixedArticles: false, capturedAt: Date.now(), updatedBy: 'popup' };
    selectionRef.current = draft;
    setSelection(draft);
    setSelectionError('');
    setAnalysisError('');
    const version = ++draftVersion.current;
    const write = draftWrite.current.catch(() => {}).then(async () => {
      await chrome.storage.session.set({ pendingSelection: draft });
      const { analysisOperation } = await chrome.storage.session.get('analysisOperation');
      if (analysisOperation?.status !== 'working') await chrome.storage.session.remove('analysisOperation');
    });
    draftWrite.current = write;
    void write.catch(() => {
      if (draftVersion.current === version) setSelectionError('No pudimos guardar los cambios del texto.');
    });
  };
  const persistSelection = async () => {
    try { await draftWrite.current; }
    catch { throw new Error('No pudimos guardar los cambios del texto.'); }
  };
  const dismissNotice = () => {
    setSelectionNotice(null);
    void chrome.storage?.session?.remove('selectionNotice')?.catch?.(() => {});
  };
  // El aviso de fragmento rechazado se retira solo.
  useEffect(() => {
    if (selectionNotice?.kind !== 'rejected') return;
    const timer = setTimeout(dismissNotice, REJECTED_MS);
    return () => clearTimeout(timer);
  }, [selectionNotice?.kind, selectionNotice?.at]);
  const startSelection = async (restart = false) => {
    setSelectionError('');
    setAnalysisError('');
    setSelecting(true);
    try {
      // Primero, dentro del gesto del clic: Chrome solo muestra el permiso la primera vez.
      const granted = await chrome.permissions?.request?.({ origins: ['http://*/*', 'https://*/*'] }) ?? true;
      if (!granted) { setSelectionError('ScanTrue necesita permiso para leer la página y marcar el texto. Pulsa «Escoger texto» y acepta el permiso.'); return; }
      if (current === 'P02' && selection) await persistSelection();
      const response = await sendExtensionMessage({ type: 'START_SELECTION', restart });
      if (response?.conflict) { setConflict(response.conflict); return; }
      setConflict(null);
      if (!response?.ok) { setSelectionError(response?.error ?? 'No se puede seleccionar texto en esta pestaña.'); return; }
      // Al empezar de nuevo, el servicio ya vació los fragmentos de la otra página.
      if (restart) { selectionRef.current = null; setSelection(null); }
      if (!inPanel) { window.close(); return; }
      // En el panel lateral la App sigue visible: se muestra la lista en vivo.
      setSelectionMode(true);
      setSelection((previous) => previous ?? { text: '', fragments: [], url: null });
      setStack(['P01', 'P02']);
    } catch (error) { setSelectionError(error?.message ?? 'No se puede seleccionar texto en esta pestaña. Prueba en una página web.'); }
    finally { setSelecting(false); }
  };

  const removeFragment = async (id) => {
    try {
      const response = await sendExtensionMessage({ type: 'REMOVE_FRAGMENT', id });
      if (response?.ok && response.selection) setSelection(response.selection);
      else setSelectionError('No pudimos quitar ese fragmento.');
    } catch { setSelectionError('No pudimos quitar ese fragmento.'); }
  };
  const clearSelection = async () => {
    setSelectionError('');
    setAnalysisError('');
    try {
      const response = await sendExtensionMessage({ type: 'CLEAR_FRAGMENTS' });
      if (!response?.ok) throw new Error();
      setSelection({ text: '', fragments: [], url: null });
      setConflict(null);
    } catch { setSelectionError('No pudimos vaciar la selección. Inténtalo de nuevo.'); }
  };
  const stopSelectionMode = async () => {
    try {
      const response = await sendExtensionMessage({ type: 'STOP_SELECTION' });
      if (response?.ok) setSelectionMode(false);
    } catch { /* El aviso de la página se puede cerrar desde su propia barra. */ }
  };

  const analyze = async () => {
    // Bajo el mínimo de palabras el servidor lo rechazaría: el botón ya está bloqueado.
    if (analysisLock.current || !meterState(countWords(selection?.text ?? '')).ready) return;
    // El mismo texto ya tiene resultado: se muestra en lugar de crear un análisis duplicado.
    if (resultForSelection(operation, selectionRef.current)) { open('P05'); return; }
    analysisLock.current = true;
    setSubmitting(true);
    setAnalysisError('');
    setConflict(null);
    dismissNotice();
    try {
      await persistSelection();
      if (selectionMode) await stopSelectionMode();
      setStack(['P01', 'P02', 'P04']);
      const response = await sendExtensionMessage({ type: 'START_ANALYSIS' });
      if (!response?.ok) {
        setAnalysisError(response?.error ?? 'No pudimos iniciar el análisis.');
        setStack(['P01', 'P02']);
      } else if (response.operation) {
        setOperation((previous) => previous?.id === response.operation.id && previous.status !== 'working' ? previous : response.operation);
      }
    } catch (error) {
      setAnalysisError(error?.message ?? 'No pudimos iniciar el análisis. Inténtalo de nuevo.');
      setStack(['P01', 'P02']);
    } finally {
      analysisLock.current = false;
      setSubmitting(false);
    }
  };

  const startOver = async () => {
    if (clearing) return;
    setClearing(true);
    setResultError('');
    try {
      const response = await sendExtensionMessage({ type: 'CLEAR_COMPLETED_ANALYSIS' });
      if (!response?.ok) throw new Error('No se pudo limpiar el resultado.');
      // Empezar de cero: vacía los fragmentos y quita los resaltados de la página.
      await sendExtensionMessage({ type: 'CLEAR_FRAGMENTS' }).catch(() => {});
      setOperation(null);
      setSelection(null);
      setStack(['P01']);
    } catch { setResultError('No pudimos preparar una nueva selección. Inténtalo de nuevo.'); }
    finally { setClearing(false); }
  };

  // Los avisos de sesión iniciada se cierran solos; el de confirmación pendiente se queda.
  useEffect(() => {
    if (!accountNotice?.autoHide) return;
    const timer = setTimeout(() => setAccountNotice(null), NOTICE_MS);
    return () => clearTimeout(timer);
  }, [accountNotice]);

  const accountCompleted = (account) => {
    if (account.kind === 'pending_confirmation') {
      // Persistente: pide un paso al usuario y no debe perderse.
      setAccountNotice({ text: 'Te enviamos un correo de confirmación. Confirma tu cuenta y después inicia sesión aquí. Tu sesión invitada y su historial siguen disponibles.', autoHide: false });
    } else {
      const count = Number.isInteger(account.transferred) ? account.transferred : 0;
      setAccountNotice({
        text: account.guestHistorySkipped
          ? 'Sesión iniciada sin incorporar el historial invitado.'
          : count > 0
            ? `Sesión iniciada. Se sumaron ${count} análisis a tu historial.`
            : 'Sesión iniciada.',
        autoHide: true,
      });
      setOperation(null);
      setSelection(null);
      setHistoryDetail(null);
      setSelectedAnalysisId(null);
    }
    setStack(['P01', 'P11']);
    refreshUnread();
  };

  const section = sectionFor(current, stack);
  const fromNotices = stack.includes('P10') && !stack.includes('P07');
  const bellCount = unreadBadgeText(unread);

  return <>
  {/* Fondo: campo vectorial a plena luz en el inicio y atenuado en las vistas de lectura. */}
  <VectorField dim={current !== 'P01'} />
  <div className="scanlines" aria-hidden="true" />
  <div ref={popupScroll} className={`popup-shell flex flex-col text-ink ${current === 'P01' ? '' : 'min-h-[500px]'}`}>
    <header className="console-header">
      <div className="flex items-center justify-between px-5 py-3">
      <Brand onHome={() => setStack(['P01'])} disabled={detailDeleting || accountSigningOut} />
      <nav aria-label="Navegación principal" className="flex items-center gap-1.5">
        <button type="button" className="icon-button" aria-label="Historial" title="Historial" aria-current={section === 'history' ? 'page' : undefined} onClick={() => open('P07')} disabled={detailDeleting || accountSigningOut}><Icon name="history" /></button>
        <button type="button" className="icon-button" aria-label={bellLabel(unread)} title="Notificaciones" aria-current={section === 'notices' ? 'page' : undefined} onClick={() => open('P10')} disabled={detailDeleting || accountSigningOut}><Icon name="bell" />{bellCount && <span className="bell-count" aria-hidden="true">{bellCount}</span>}</button>
        <button type="button" className="icon-button" aria-label="Pruebas del modelo" title="Pruebas del modelo" aria-current={section === 'metrics' ? 'page' : undefined} onClick={() => open('P09')} disabled={detailDeleting || accountSigningOut}><Icon name="metrics" /></button>
        <button type="button" className="icon-button" aria-label="Cuenta" title="Cuenta" aria-current={section === 'account' ? 'page' : undefined} onClick={() => open('P11')} disabled={detailDeleting || accountSigningOut}><Icon name="account" /></button>
      </nav>
      </div>
      <LedStrip health={health} code={serviceCodes[health]} label={serviceLabels[health]} services={presentServices(healthData, health)} latency={latency} />
    </header>
    {/* Inicio y selección encienden sus bloques en cascada; las demás vistas lo hacen en su raíz.
        El análisis (P04) y el resultado (P05) tienen animaciones propias. */}
    <main className={`flex flex-1 flex-col px-5 ${current === 'P01' ? 'pb-5 pt-2' : 'pb-6 pt-6'}${current === 'P01' || current === 'P02' ? ' screen-boot' : ''}`}>
      {current === 'P01' ? <>
        <div className="home-core">
          <span className={`hud-code home-status home-status--${health}`} aria-hidden="true">{homeStatus[health]}</span>
          <ScanEye />
        </div>
        <div className="hud-panel hud-panel--accent hud-panel--mark">
          <h1 className="screen-title">¿Dudas de una noticia?</h1>
          <p className="mt-2 text-sm leading-5 text-muted">Selecciona el titular y algunos párrafos de la noticia, y te decimos si podría ser una noticia falsa o real.</p>
          <p className="mt-2 text-[12px] leading-[18px] text-muted opacity-80">Es una orientación: no comprueba si los hechos son ciertos.</p>
          <ServiceAlert health={health} onRetry={refreshHealth} />
          <button type="button" className="primary-button mt-5" onClick={() => startSelection()} disabled={selecting}>{selecting ? 'Preparando selección…' : 'Escoger texto'}</button>
          <ConflictAlert conflict={conflict} busy={selecting} onRestart={() => startSelection(true)} onKeep={() => { setConflict(null); open('P02'); }} />
          {selectionError && <p className="hud-alert mt-3 text-[12px] leading-[18px]" role="alert">{selectionError}</p>}
          {hasSelectionText(selection) && <button type="button" className="text-link mt-4 w-fit" onClick={() => open('P02')}>Ver texto para analizar</button>}
        </div>
      </> : <>
        {current !== 'P02' && current !== 'P04' && current !== 'P05' && current !== 'P06' && current !== 'P07' && current !== 'P08' && current !== 'P09' && current !== 'P10' && current !== 'P11' && current !== 'P12' && current !== 'P13' && <button type="button" className="text-link mb-5 flex w-fit items-center gap-1.5" onClick={back}><span className="size-5"><Icon name="back" /></span>Volver</button>}
        {stack.includes('P07') && <div hidden={current !== 'P07'}><HistoryScreen deletedAnalysis={deletedAnalysis} onBack={back} onOpen={(id) => { historyScroll.current = popupScroll.current?.scrollTop ?? 0; setHistoryDetail(null); setSelectedAnalysisId(id); open('P08'); }} onChooseText={() => setStack(['P01'])} /></div>}
        {stack.includes('P10') && <div hidden={current !== 'P10'}><NoticesScreen unread={unread} focus={noticeFocus} version={noticesVersion} deletedAnalysis={deletedAnalysis} onUnread={setUnread} onBack={back} onAccount={() => open('P11')} onOpenResult={(id) => { setHistoryDetail(null); setSelectedAnalysisId(id); open('P08'); }} /></div>}
        {stack.includes('P08') && selectedAnalysisId && <div hidden={current !== 'P08'}><HistoryDetailScreen key={selectedAnalysisId} id={selectedAnalysisId} backLabel={fromNotices ? 'Volver a notificaciones' : 'Volver al historial'} onBack={back} onLoaded={setHistoryDetail} onDeletingChange={setDetailDeleting} onBreakdown={(item) => { setHistoryDetail(item); open('P06'); }} onDeleted={(id) => { setDeletedAnalysis({ id }); setHistoryDetail(null); setSelectedAnalysisId(null); back(); }} /></div>}
        {current === 'P02' && selection ? <SelectionScreen selection={selection} llmNotice={presentLlmStatus(healthData, health).notice} error={analysisError || selectionError} selecting={selecting} selectionMode={selectionMode} submitting={submitting} notice={selectionNotice} conflict={conflict} hasResult={resultForSelection(operation, selection)} onViewResult={() => open('P05')} onAnalyze={analyze} onAddText={() => startSelection()} onRestart={() => startSelection(true)} onKeep={() => setConflict(null)} onDismissNotice={dismissNotice} onStop={stopSelectionMode} onEdit={editSelection} onBack={back} onRemoveFragment={removeFragment} onClear={clearSelection} />
          : current === 'P04' ? <AnalysisScreen operation={operation} onHistory={() => open('P07')} onBack={() => setStack(['P01', 'P02'])} onRetry={analyze} />
          : current === 'P05' ? <ResultScreen result={operation?.result} url={selection?.url} text={selection?.text} onBack={back} onBreakdown={() => open('P06')} onStartOver={startOver} clearing={clearing} error={resultError} />
          : current === 'P06' ? <BreakdownScreen result={stack.at(-2) === 'P08' ? historyDetail : operation?.result} onBack={back} />
          : current === 'P07' ? null
          : current === 'P08' ? null
          : current === 'P10' ? null
          : current === 'P09' ? <MetricsScreen onBack={back} />
          : current === 'P11' ? <AccountScreen notice={accountNotice} noticeMs={NOTICE_MS} onBack={back} onLogin={() => { setAccountNotice(null); open('P13'); }} onRegister={() => { setAccountNotice(null); open('P12'); }} onSigningOutChange={setAccountSigningOut} onSignedOut={() => { setAccountNotice(null); setOperation(null); setSelection(null); setHistoryDetail(null); setSelectedAnalysisId(null); setUnread(0); setNoticeFocus(null); setStack(['P01', 'P11']); }} />
          : current === 'P12' ? <RegisterScreen onBack={back} onLogin={() => open('P13')} onComplete={accountCompleted} />
          : current === 'P13' ? <LoginScreen onBack={back} onRegister={() => open('P12')} onComplete={accountCompleted} />
          : <><h1 className="screen-title">{titles[current]}</h1><p className="mt-4 text-sm text-muted">Sección en preparación.</p></>}
      </>}
    </main>
  </div>
  </>;
}
