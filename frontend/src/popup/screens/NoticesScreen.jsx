import { useCallback, useEffect, useRef, useState } from 'react';
import { sendExtensionMessage } from '../extension-message.js';
import { appendUniqueNotices, dropAnalysisNotices, markAllRead, noticesStatus, openNotice, presentNotice, revertRead } from '../notice-presentation.js';
import ScreenHeader, { ChevronIcon } from '../components/ScreenHeader.jsx';
import HudLoader, { LoaderSweep } from '../components/HudLoader.jsx';

function NoticeRow({ notice, index, onOpen }) {
  const shown = presentNotice(notice);
  return <li className="history-item notice-item" style={{ '--i': Math.min(index % 20, 10) }}>
    <button type="button" className={`notice-row${shown.unread ? ' notice-row--unread' : ''}`} onClick={() => onOpen(shown.id)}>
      <span className="min-w-0 flex-1 text-left">
        <span className="history-date">{shown.day}</span>
        <span className={`notice-result notice-result--${shown.tone} mt-1 block`}>{shown.conclusion}</span>
        <span className="history-preview mt-1 text-[12px] leading-4 text-muted">{shown.preview}</span>
      </span>
      {shown.unread && <span className="notice-dot" role="img" aria-label="Sin leer" />}
      <span className="size-4 shrink-0 text-accent"><ChevronIcon /></span>
    </button>
  </li>;
}

function Switch({ checked, busy, onChange }) {
  return <label className="notice-switch" title={checked ? 'Avisos activados' : 'Avisos desactivados'}>
    <input type="checkbox" role="switch" checked={checked} disabled={busy} aria-label="Recibir avisos" onChange={(event) => onChange(event.target.checked)} />
  </label>;
}

// `focus`: aviso que se debe abrir al entrar (el que se tocó en la notificación del sistema).
export default function NoticesScreen({ unread, focus, version = 0, deletedAnalysis, onUnread, onBack, onOpenResult, onAccount }) {
  const [items, setItems] = useState([]);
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
  // App crea `onOpenResult` en cada render: por una referencia, para que no recargue la lista cada vez.
  const openResultRef = useRef(onOpenResult);
  openResultRef.current = onOpenResult;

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

  // Un clic en el aviso lo marca como leído y abre su resultado.
  const openItem = useCallback((id, loaded = itemsRef.current) => {
    setActionError('');
    const next = openNotice(loaded, id);
    if (next.markedRead) {
      setItems(next.items);
      onUnread((count) => Math.max(0, count - 1));
      void markOnServer(next.markedRead);
    }
    const analysisId = loaded.find((item) => item.id === id)?.analisis_id;
    if (typeof analysisId === 'string' && analysisId) openResultRef.current(analysisId);
  }, [markOnServer, onUnread]);

  const applyFocus = useCallback((loaded) => {
    const wanted = focusRef.current;
    if (!wanted || handledFocus.current === wanted.nonce) return;
    handledFocus.current = wanted.nonce;
    focusRef.current = null;
    if (loaded.some((item) => item.id === wanted.avisoId)) {
      openItem(wanted.avisoId, loaded);
    } else {
      // No está en la primera página: se marca por su id y se abre el resultado directamente.
      if (wanted.avisoId) void markOnServer(wanted.avisoId);
      if (wanted.analysisId) openResultRef.current(wanted.analysisId);
    }
  }, [markOnServer, openItem]);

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
    <ScreenHeader title="Notificaciones" onBack={onBack} action={status === 'ready' && <Switch checked={active} busy={prefBusy} onChange={changePreference} />}>
      {status === 'ready' && unread > 0 && <button type="button" className="notice-mark-all text-link mt-1" onClick={markAll} disabled={allBusy}>{allBusy ? 'Marcando…' : 'Marcar todo como leído'}</button>}
    </ScreenHeader>
    {status === 'loading' && <HudLoader label="Cargando avisos" code="Recuperando avisos" shape="rows" count={4} />}
    {view === 'guest' && status !== 'loading' && <div className="hud-panel mt-6 empty-state">
      <p className="screen-title">Inicia sesión para recibir avisos</p>
      <button type="button" className="primary-button mt-6" onClick={onAccount}>Iniciar sesión</button>
    </div>}
    {view === 'error' && status !== 'loading' && <div className="mt-6" role="alert"><p className="text-sm leading-5 text-muted">{error}</p><button type="button" className="secondary-button mt-5" onClick={() => loadPage(0)}>Intentar de nuevo</button></div>}
    {status === 'ready' && <>
      {actionError && <p className="hud-alert mt-4 text-[12px] leading-[18px]" role="alert">{actionError}</p>}
      {view === 'empty' && <div className="hud-panel mt-5 empty-state">
        <span className="hud-code" aria-hidden="true">Sin avisos · 000 entradas</span>
        <p className="screen-title mt-2">Aún no tienes avisos</p>
        <p className="mt-2 text-sm leading-5 text-muted">{active ? 'Cuando se compruebe una de tus noticias, aparecerá aquí.' : 'Los avisos están desactivados. Actívalos para recibirlos.'}</p>
      </div>}
      {view === 'ready' && <>
        <div className="mt-5 mb-2 flex justify-between" aria-hidden="true"><span className="hud-code hud-code--accent">Avisos</span><span className="hud-code">{String(items.length).padStart(3, '0')} entradas</span></div>
        <ul className="history-log">{items.map((item, index) => <NoticeRow key={item.id} notice={item} index={index} onOpen={openItem} />)}</ul>
        {moreStatus === 'error' && <p className="hud-alert mt-4 text-sm leading-5" role="alert">{error}</p>}
        {hasMore && <button type="button" className="secondary-button mt-5" onClick={() => loadPage(nextOffset)} disabled={moreStatus === 'loading'}>{moreStatus === 'loading' ? <><LoaderSweep className="hud-loader-sweep--button" /><span className="sr-only">Cargando más avisos</span></> : moreStatus === 'error' ? 'Intentar de nuevo' : 'Cargar más'}</button>}
      </>}
    </>}
  </section>;
}
