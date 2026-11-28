import { useState } from 'react';
import { ErrorState, Loader } from '../../components/ui.jsx';
import { adminApi } from '../../lib/api.js';
import { useLoad } from '../../lib/hooks.js';
import {
  applyPreset, describeChange, EMPTY_PROVIDER, formFromProvider, latencyText, paramsToForm, validateParams, validateProvider,
} from '../../lib/llm.js';
import { formatDate } from '../../lib/presentation.js';

const call = (path, method, body) => adminApi(path, { method, body, timeout: 60_000 });

function FieldError({ children }) {
  return children ? <small role="alert" style={{ color: 'var(--color-false)' }}>{children}</small> : null;
}

function ProviderForm({ initial, editing, presets, keyAvailable, busy, onSave, onCancel }) {
  const [form, setForm] = useState(initial);
  const [errors, setErrors] = useState({});
  const set = (patch) => setForm((previous) => ({ ...previous, ...patch }));

  function submit(event) {
    event.preventDefault();
    const result = validateProvider(form, { keyAvailable });
    setErrors(result.errors);
    if (result.payload) onSave(result.payload);
  }

  return (
    <form className="panel panel--accent" onSubmit={submit} style={{ display: 'grid', gap: 14 }} noValidate>
      <h2 className="h-panel" style={{ margin: 0 }}>{editing ? 'Editar proveedor' : 'Agregar proveedor'}</h2>
      <label className="field">
        <span>Plantilla (opcional)</span>
        <select className="input" value="" onChange={(event) => setForm((previous) => applyPreset(previous, presets.find((p) => p.id === event.target.value)))}>
          <option value="">Rellenar desde un proveedor conocido…</option>
          {presets.map((preset) => <option key={preset.id} value={preset.id}>{preset.id}{preset.base_url ? '' : ' (servidor propio)'} · {preset.modelo}</option>)}
        </select>
      </label>
      <div className="filter-grid">
        <label className="field"><span>Nombre</span>
          <input className="input" value={form.nombre} maxLength={60} onChange={(event) => set({ nombre: event.target.value })} />
          <FieldError>{errors.nombre}</FieldError></label>
        <label className="field"><span>Modelo</span>
          <input className="input" value={form.modelo} maxLength={120} onChange={(event) => set({ modelo: event.target.value })} />
          <FieldError>{errors.modelo}</FieldError></label>
      </div>
      <label className="field"><span>URL base (compatible con OpenAI)</span>
        <input className="input" value={form.base_url} placeholder="https://api.ejemplo.com/v1" onChange={(event) => set({ base_url: event.target.value })} />
        <FieldError>{errors.base_url}</FieldError>
        {editing && initial.tiene_clave && form.base_url.trim().replace(/\/+$/, '') !== initial.base_url.replace(/\/+$/, '') && (
          <small className="muted">Si cambias la URL tienes que volver a escribir la clave.</small>
        )}</label>
      <label className="field"><span>Clave de API (opcional)</span>
        <input className="input" type="password" autoComplete="new-password" value={form.clave} disabled={!keyAvailable || form.borrar_clave}
          placeholder={editing ? 'Vacío: conserva la clave actual' : ''} onChange={(event) => set({ clave: event.target.value })} />
        <FieldError>{errors.clave}</FieldError>
        {!keyAvailable && <small className="muted">El servidor no tiene LLM_CONFIG_SECRET: no se pueden guardar claves (ver backend/.env.example).</small>}
      </label>
      {editing && initial.tiene_clave && (
        <label style={{ display: 'flex', gap: 8, alignItems: 'center', fontSize: 13 }}>
          <input type="checkbox" checked={form.borrar_clave} onChange={(event) => set({ borrar_clave: event.target.checked, clave: '' })} />
          Borrar la clave guardada
        </label>
      )}
      <label className="field"><span>Cuerpo extra (opcional, JSON)</span>
        <input className="input" value={form.cuerpo_extra} placeholder='{"thinking": {"type": "disabled"}}' onChange={(event) => set({ cuerpo_extra: event.target.value })} />
        <FieldError>{errors.cuerpo_extra}</FieldError></label>
      <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
        <button type="submit" className="btn btn--small" disabled={busy}>{editing ? 'Guardar cambios' : 'Agregar'}</button>
        <button type="button" className="btn btn--ghost btn--small" disabled={busy} onClick={onCancel}>Cancelar</button>
      </div>
    </form>
  );
}

function ProviderCard({ provider, busy, probe, onProbe, onActivate, onEdit, onDelete }) {
  const [confirming, setConfirming] = useState(false);
  return (
    <article className={`panel${provider.activo ? ' panel--accent' : ''}`} style={{ display: 'grid', gap: 10 }}>
      <div className="version-head">
        <div>
          <h3 className="h-panel" style={{ margin: 0 }}>{provider.nombre}</h3>
          <span className="label" style={{ overflowWrap: 'anywhere' }}>{provider.modelo} · {provider.base_url}</span>
        </div>
        <span style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
          {provider.activo && <span className="tag tag--acid"><i className="led" style={{ '--led': 'var(--color-acid)' }} />Activo</span>}
          <span className="tag">{provider.tiene_clave ? `Clave …${provider.clave_ultimos4}` : 'Sin clave'}</span>
        </span>
      </div>
      {probe && (
        <p className={`alert${probe.ok ? ' alert--info' : ''}`} style={{ margin: 0 }} role="status">
          {probe.ok ? 'Conexión correcta' : probe.mensaje}{probe.latencia_ms != null ? ` · ${latencyText(probe.latencia_ms)}` : ''}
        </p>
      )}
      <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
        <button type="button" className="btn btn--small" disabled={busy || provider.activo} onClick={onActivate}>Activar</button>
        <button type="button" className="btn btn--ghost btn--small" disabled={busy} onClick={onProbe}>Probar conexión</button>
        <button type="button" className="btn btn--ghost btn--small" disabled={busy} onClick={onEdit}>Editar</button>
        {confirming ? (
          <>
            <button type="button" className="btn btn--danger btn--small" disabled={busy} onClick={() => { setConfirming(false); onDelete(); }}>
              {provider.activo ? 'Borrar (volverá al .env)' : 'Confirmar borrado'}
            </button>
            <button type="button" className="btn btn--ghost btn--small" onClick={() => setConfirming(false)}>Cancelar</button>
          </>
        ) : <button type="button" className="btn btn--ghost btn--small" disabled={busy} onClick={() => setConfirming(true)}>Borrar</button>}
      </div>
    </article>
  );
}

function Params({ data, busy, onSave }) {
  const [form, setForm] = useState(() => paramsToForm(data.parametros, data.verificacion_efectiva));
  const [errors, setErrors] = useState({});
  const set = (patch) => setForm((previous) => ({ ...previous, ...patch }));
  const field = (key, label, step) => (
    <label className="field"><span>{label}</span>
      <input className="input" inputMode="decimal" step={step} value={form[key]} onChange={(event) => set({ [key]: event.target.value })} />
      <FieldError>{errors[key]}</FieldError></label>
  );

  function submit(event) {
    event.preventDefault();
    const result = validateParams(form);
    setErrors(result.errors);
    if (result.payload) onSave(result.payload);
  }

  return (
    <form className="panel" onSubmit={submit} style={{ display: 'grid', gap: 14 }} noValidate>
      <div className="version-head">
        <h2 className="h-panel" style={{ margin: 0 }}>Parámetros</h2>
        <span className={`tag ${data.verificacion_efectiva ? 'tag--ok' : 'tag--warn'}`}>{data.verificacion_efectiva ? 'Verificación encendida' : 'Verificación apagada'}</span>
      </div>
      <label style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
        <input type="checkbox" checked={form.verificacion_activa} onChange={(event) => set({ verificacion_activa: event.target.checked })} />
        Verificación con IA encendida
      </label>
      {data.parametros.verificacion_activa == null && (
        <p className="muted" style={{ margin: 0, fontSize: 13 }}>
          Aún no se guardó el interruptor: ahora manda VERIFICATION_ENABLED del servidor ({data.verificacion_env ? 'encendida' : 'apagada'}).
        </p>
      )}
      <div className="filter-grid">
        {field('temperatura', 'Temperatura (0 a 2)', '0.1')}
        {field('max_tokens', 'Máximo de tokens (64 a 8192)', '1')}
        {field('timeout_segundos', 'Tiempo de espera, s (5 a 600)', '1')}
      </div>
      <div><button type="submit" className="btn btn--small" disabled={busy}>Guardar parámetros</button></div>
    </form>
  );
}

function Changes({ changes }) {
  if (!changes.length) return <p className="muted" style={{ margin: 0 }}>Todavía no hay cambios registrados.</p>;
  return (
    <div className="table-wrap">
      <table className="data">
        <thead><tr><th>Cuándo</th><th>Quién</th><th>Qué</th></tr></thead>
        <tbody>
          {changes.map((entry) => (
            <tr key={entry.id}>
              <td style={{ whiteSpace: 'nowrap' }}>{formatDate(entry.fecha)}</td>
              <td>{entry.correo ?? entry.usuario_id ?? '—'}</td>
              <td>{describeChange(entry)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export default function Llm() {
  const { data, error, loading, reload, setData } = useLoad((signal) => adminApi('/admin/llm', { signal }), []);
  const [editor, setEditor] = useState(null); // null | { provider? }
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState(null);
  const [probes, setProbes] = useState({});

  async function run(action, success) {
    setBusy(true);
    setNotice(null);
    try {
      await action();
      if (success) setNotice({ ok: true, text: success });
      // Se pide la lista de nuevo y se pinta tal cual llega, sin depender del ciclo de carga.
      try { setData(await adminApi('/admin/llm')); } catch { reload(); }
      return true;
    } catch (failure) {
      setNotice({ ok: false, text: failure.message });
      return false;
    } finally { setBusy(false); }
  }

  async function probe(provider) {
    setBusy(true);
    setProbes((previous) => ({ ...previous, [provider.id]: null }));
    try {
      const result = await call(`/admin/llm/proveedores/${provider.id}/probar`, 'POST');
      setProbes((previous) => ({ ...previous, [provider.id]: result }));
    } catch (failure) {
      setProbes((previous) => ({ ...previous, [provider.id]: { ok: false, mensaje: failure.message } }));
    } finally { setBusy(false); }
  }

  if (loading && !data) return <div className="page-head"><Loader code="Leyendo configuración" label="Cargando" rows={2} /></div>;
  if (error && !data) return <div className="page-head"><ErrorState error={error} onRetry={reload} /></div>;

  const save = async (payload) => {
    const path = editor.provider ? `/admin/llm/proveedores/${editor.provider.id}` : '/admin/llm/proveedores';
    const done = await run(() => call(path, editor.provider ? 'PUT' : 'POST', payload), 'Proveedor guardado.');
    if (done) setEditor(null);
  };

  return (
    <div className="page-head stack" style={{ gap: 20 }}>
      <header>
        <h1 className="display h-page" style={{ margin: 0 }}>Verificación con IA</h1>
        <p className="muted" style={{ margin: '8px 0 0' }}>
          Elige qué modelo de lenguaje revisa las noticias. Los cambios se aplican en la siguiente verificación, sin reiniciar.
          {data.origen === 'entorno' && ' Ahora no hay un proveedor activo aquí: se usa el configurado en el servidor (.env).'}
        </p>
      </header>
      {notice && <p className={`alert${notice.ok ? ' alert--info' : ''}`} role="status" style={{ margin: 0 }}>{notice.text}</p>}
      {!data.clave_disponible && (
        <p className="alert" style={{ margin: 0 }}>
          No se pueden guardar claves: falta LLM_CONFIG_SECRET en el servidor (ver backend/.env.example). Lo demás funciona.
        </p>
      )}

      <Params key={JSON.stringify([data.parametros, data.verificacion_efectiva])} data={data} busy={busy}
        onSave={(payload) => run(() => call('/admin/llm/parametros', 'PUT', payload), 'Parámetros guardados.')} />

      <section className="stack">
        <div className="version-head">
          <h2 className="h-panel" style={{ margin: 0 }}>Proveedores</h2>
          {!editor && <button type="button" className="btn btn--small" disabled={busy} onClick={() => setEditor({ provider: null })}>Agregar proveedor</button>}
        </div>
        {editor && (
          <ProviderForm key={editor.provider?.id ?? 'nuevo'} initial={editor.provider ? { ...formFromProvider(editor.provider), tiene_clave: editor.provider.tiene_clave } : EMPTY_PROVIDER}
            editing={Boolean(editor.provider)} presets={data.presets} keyAvailable={data.clave_disponible} busy={busy}
            onSave={save} onCancel={() => setEditor(null)} />
        )}
        {data.proveedores.length === 0 && !editor && (
          <p className="muted" style={{ margin: 0 }}>Aún no hay proveedores guardados. Agrega uno para dejar de depender del .env.</p>
        )}
        {data.proveedores.map((provider) => (
          <ProviderCard key={provider.id} provider={provider} busy={busy} probe={probes[provider.id]}
            onProbe={() => probe(provider)}
            onActivate={() => run(() => call(`/admin/llm/proveedores/${provider.id}/activar`, 'POST'), `«${provider.nombre}» quedó activo.`)}
            onEdit={() => setEditor({ provider })}
            onDelete={() => run(() => call(`/admin/llm/proveedores/${provider.id}`, 'DELETE'), 'Proveedor borrado.')} />
        ))}
      </section>

      <section className="panel" style={{ display: 'grid', gap: 12 }}>
        <h2 className="h-panel" style={{ margin: 0 }}>Últimos cambios</h2>
        <Changes changes={data.cambios} />
      </section>
    </div>
  );
}
