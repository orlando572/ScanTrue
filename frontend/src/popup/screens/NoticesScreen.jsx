import { useCallback, useEffect, useRef, useState } from 'react';
import { sendExtensionMessage } from '../extension-message.js';
import { appendUniqueNotices, dropAnalysisNotices, expandNotice, markAllRead, noticesStatus, presentNotice, revertRead, unreadLabel } from '../notice-presentation.js';
import ScreenHeader, { ChevronIcon } from '../components/ScreenHeader.jsx';
import HudLoader, { LoaderSweep } from '../components/HudLoader.jsx';

function NoticeRow({ notice, index, expanded, onToggle, onOpenResult }) {
  const shown = presentNotice(notice);
  const panelId = `notice-panel-${shown.id}`;
  return <li className="history-item notice-item" style={{ '--i': Math.min(index % 20, 10) }}>
    <button type="button" className={`notice-row${shown.unread ? ' notice-row--unread' : ''}`} aria-expanded={expanded} aria-controls={panelId} onClick={() => onToggle(shown.id)}>
      <span className={`notice-icon notice-icon--${shown.kind}`} aria-hidden="true">{shown.kind === 'admin' ? 'ADM' : 'LLM'}</span>
      <span className="min-w-0 flex-1 text-left">
        <span className="history-date">{shown.day}{shown.unread && <span className="notice-unread-text"> · Sin leer</span>}</span>
        <span className="notice-title mt-1 block text-sm leading-5 text-ink">{shown.title}</span>
        <span className="history-preview mt-1 text-[12px] leading-4 text-muted">{shown.preview}</span>
      </span>
      {shown.unread && <span className="notice-dot" aria-hidden="true" />}
      <span className={`notice-chevron size-4 shrink-0 text-accent${expanded ? ' notice-chevron--open' : ''}`}><ChevronIcon /></span>
    </button>
    {expanded && <div id={panelId} className="notice-detail">
      <p className="notice-conclusion">{shown.conclusion}</p>
      {shown.summary && <p className="mt-1 text-[12px] leading-[18px] text-muted">{shown.summary}</p>}
      <p className="hud-readout mt-2">{shown.dateTime}</p>
      <button type="button" className="secondary-button mt-3" onClick={() => onOpenResult(shown.analysisId)} disabled={!shown.analysisId}>Ver resultado completo</button>
    </div>}
  </li>;
}

function Switch({ checked, busy, onChange }) {
  return <label className="notice-switch">
    <input type="checkbox" role="switch" checked={checked} disabled={busy} onChange={(event) => onChange(event.target.checked)} />
    <span>Recibir avisos</span>
    <span className="hud-code" aria-hidden="true">{checked ? 'Activados' : 'Desactivados'}</span>
  </label>;
}

// `focus`: aviso que se debe abrir al entrar (el que se tocó en la notificación del sistema).
export default function NoticesScreen({ unread, focus, version = 0, deletedAnalysis, onUnread, onBack, onOpenResult, onAccount }) {
  const [items, setItems] = useState([]);
  const [expandedId, setExpandedId] = useState(null);
  const [nextOffset, setNextOffset] = useState(0);
  const [hasMore, setHasMore] = useState(false);
  const [status, setStatus] = useState('loading');
  const [moreStatus, setMoreStatus] = useState('idle');
  const [error, setError] = useState('');
  const [actionError, setActionError] = useState('');
  const [guest, setGuest] = useState(false);
  const [active, setActive] = useState(true);
  const [prefBusy, setPrefBusy] = useState(false);
  const [allBusy, setAllBusy] = useState(false);
  const busy = useRef(false);
  const mounted = useRef(false);
  const itemsRef = useRef([]);
  const focusRef = useRef(null);
  const handledFocus = useRef(null);
  itemsRef.current = items;

  const markOnServer = useCallback(async (id) => {
    try {
      const response = await sendExtensionMessage({ type: 'MARK_NOTICE_READ', id });
      if (!response?.ok) throw new Error(response?.error);
      if (mounted.current) onUnread(response.unread);
    } catch {
      if (!mounted.current) return;
      setItems((previous) => revertRead(previous, id));
      setActionError('No pudimos marcar el aviso como leído.');
      onUnread((count) => count + 1);
    }
  }, [onUnread]);

  const toggle = (id) => {
    setActionError('');
    const next = expandNotice({ items, expandedId }, id);
    setItems(next.items);
    setExpandedId(next.expandedId);
    if (next.markedRead) {
      onUnread((count) => Math.max(0, count - 1));
      void markOnServer(next.markedRead);
    }
  };

  const applyFocus = useCallback((loaded) => {
    const wanted = focusRef.current;
    if (!wanted || handledFocus.current === wanted.nonce) return;
    handledFocus.current = wanted.nonce;
    focusRef.current = null;
    const found = loaded.find((item) => item.id === wanted.avisoId);
    if (found) {
      const next = expandNotice({ items: loaded, expandedId: null }, found.id, { toggle: false });
      setItems(next.items);
      setExpandedId(next.expandedId);
      if (next.markedRead) {
        onUnread((count) => Math.max(0, count - 1));
        void markOnServer(next.markedRead);
      }
    } else {
      // No está en la primera página: se marca por su id y se abre el resultado directamente.
      if (wanted.avisoId) void markOnServer(wanted.avisoId);
      if (wanted.analysisId) onOpenResult(wanted.analysisId);
    }
  }, [markOnServer, onOpenResult, onUnread]);

  // `quiet`: recarga sin mostrar el cargador (llegó un aviso con la pantalla abierta).
  const loadPage = useCallback(async (offset, quiet = false) => {
    if (busy.current) return;
    busy.current = true;
    setError('');
    if (offset === 0) { if (!quiet) setStatus('loading'); }
    else setMoreStatus('loading');
    try {
      const response = await sendExtensionMessage({ type: 'LIST_NOTICES', offset });
      if (!response?.ok || !Array.isArray(response.page?.items)) {
        const failure = new Error(response?.error ?? 'No pudimos cargar tus avisos.');
        failure.guest = response?.guest === true;
        throw failure;
      }
      if (!mounted.current) return;
      const merged = appendUniqueNotices(offset === 0 ? [] : itemsRef.current, response.page.items);
      setGuest(false);
      setItems(merged);
      setNextOffset(response.page.nextOffset);
      setHasMore(response.page.hasMore && response.page.items.length > 0);
      if (offset === 0 && Number.isInteger(response.page.unread)) onUnread(response.page.unread);
      setStatus('ready');
      setMoreStatus('idle');
      if (offset === 0) applyFocus(merged);
    } catch (cause) {
      if (!mounted.current) return;
      if (cause?.guest) setGuest(true);
      else setError(cause?.message || 'No pudimos cargar tus avisos. Inténtalo de nuevo.');
      if (offset === 0) setStatus('error');
      else setMoreStatus('error');
    } finally { busy.current = false; }
  }, [applyFocus, onUnread]);

  useEffect(() => {
    mounted.current = true;
    void loadPage(0);
    sendExtensionMessage({ type: 'GET_NOTICE_PREFERENCES' })
      .then((response) => { if (mounted.current && response?.ok) setActive(response.active); })
      .catch(() => {});
    return () => { mounted.current = false; };
  }, [loadPage]);

  // Llegó un aviso nuevo con la pantalla abierta: se recarga la lista sin parpadeo.
  useEffect(() => {
    if (version > 0 && mounted.current) void loadPage(0, true);
  }, [version]);

  // Un aviso tocado en la notificación del sistema con el panel ya abierto: se recarga y se abre.
  useEffect(() => {
    if (!focus?.nonce || handledFocus.current === focus.nonce) return;
    focusRef.current = focus;
    void loadPage(0);
  }, [focus?.nonce]);

  useEffect(() => {
    if (!deletedAnalysis?.id) return;
    if (!itemsRef.current.some((item) => item.analisis_id === deletedAnalysis.id)) return;
    setItems((previous) => dropAnalysisNotices(previous, deletedAnalysis.id));
    setNextOffset((offset) => Math.max(0, offset - 1));
    sendExtensionMessage({ type: 'GET_UNREAD_COUNT' })
      .then((response) => { if (response?.ok) onUnread(response.unread); })
      .catch(() => {});
  }, [deletedAnalysis]);

  const markAll = async () => {
    setAllBusy(true);
    setActionError('');
    try {
      const response = await sendExtensionMessage({ type: 'MARK_ALL_NOTICES_READ' });
      if (!response?.ok) throw new Error();
      if (!mounted.current) return;
      setItems((previous) => markAllRead(previous));
      onUnread(response.unread);
    } catch { if (mounted.current) setActionError('No pudimos marcar los avisos como leídos.'); }
    finally { if (mounted.current) setAllBusy(false); }
  };

  const changePreference = async (next) => {
    setPrefBusy(true);
    setActionError('');
    setActive(next);
    try {
      const response = await sendExtensionMessage({ type: 'SET_NOTICE_PREFERENCES', active: next });
      if (!response?.ok) throw new Error();
      if (mounted.current) setActive(response.active);
    } catch {
      if (mounted.current) { setActive(!next); setActionError('No pudimos guardar tu preferencia de avisos.'); }
    } finally { if (mounted.current) setPrefBusy(false); }
  };

  const view = noticesStatus({ error: status === 'error' && !guest ? error : '', guest, items });

  return <section className="screen-boot">
    <ScreenHeader title="Notificaciones" onBack={onBack}>
      {unread > 0 && <p className="hud-readout mt-2" role="status">{unreadLabel(unread)}</p>}
    </ScreenHeader>
    {status === 'loading' && <HudLoader label="Cargando avisos" code="Recuperando avisos" shape="rows" count={4} />}
    {view === 'guest' && status !== 'loading' && <div className="hud-panel mt-6 empty-state">
      <p className="screen-title">Inicia sesión para recibir avisos</p>
      <button type="button" className="primary-button mt-6" onClick={onAccount}>Iniciar sesión</button>
    </div>}
    {view === 'error' && status !== 'loading' && <div className="mt-6" role="alert"><p className="text-sm leading-5 text-muted">{error}</p><button type="button" className="secondary-button mt-5" onClick={() => loadPage(0)}>Intentar de nuevo</button></div>}
    {status === 'ready' && <>
      <div className="notice-controls mt-5">
        <Switch checked={active} busy={prefBusy} onChange={changePreference} />
        <button type="button" className="secondary-button mt-3" onClick={markAll} disabled={allBusy || unread === 0}>{allBusy ? 'Marcando…' : 'Marcar todo como leído'}</button>
        {actionError && <p className="hud-alert mt-3 text-[12px] leading-[18px]" role="alert">{actionError}</p>}
      </div>
      {view === 'empty' && <div className="hud-panel mt-5 empty-state">
        <span className="hud-code" aria-hidden="true">Sin avisos · 000 entradas</span>
        <p className="screen-title mt-2">Aún no tienes avisos</p>
        <p className="mt-2 text-sm leading-5 text-muted">{active ? 'Cuando se compruebe una de tus noticias, aparecerá aquí.' : 'Los avisos están desactivados. Actívalos para recibirlos.'}</p>
      </div>}
      {view === 'ready' && <>
        <div className="mt-5 mb-2 flex justify-between" aria-hidden="true"><span className="hud-code hud-code--accent">Avisos</span><span className="hud-code">{String(items.length).padStart(3, '0')} entradas</span></div>
        <ul className="history-log">{items.map((item, index) => <NoticeRow key={item.id} notice={item} index={index} expanded={expandedId === item.id} onToggle={toggle} onOpenResult={onOpenResult} />)}</ul>
        {moreStatus === 'error' && <p className="hud-alert mt-4 text-sm leading-5" role="alert">{error}</p>}
        {hasMore && <button type="button" className="secondary-button mt-5" onClick={() => loadPage(nextOffset)} disabled={moreStatus === 'loading'}>{moreStatus === 'loading' ? <><LoaderSweep className="hud-loader-sweep--button" /><span className="sr-only">Cargando más avisos</span></> : moreStatus === 'error' ? 'Intentar de nuevo' : 'Cargar más'}</button>}
      </>}
    </>}
  </section>;
}
