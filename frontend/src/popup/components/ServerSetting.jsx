import { useEffect, useState } from 'react';
import { DEFAULT_API_BASE, getApiBase, resetApiBase, setApiBase } from '../../shared/server.js';

// Ajuste «Servidor»: a qué API habla la extensión. Por defecto la local; para una demo pública
// se pega la dirección que imprime `./levantar.sh --publico` (https://xxxx.trycloudflare.com/api).
export default function ServerSetting() {
  const [value, setValue] = useState('');
  const [saved, setSaved] = useState(DEFAULT_API_BASE);
  const [message, setMessage] = useState('');
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let active = true;
    getApiBase().then((base) => { if (active) { setSaved(base); setValue(base); } });
    return () => { active = false; };
  }, []);

  const run = async (action, success) => {
    try {
      const base = await action();
      setSaved(base);
      setValue(base);
      setFailed(false);
      setMessage(success);
    } catch (error) {
      setFailed(true);
      setMessage(error?.message ?? 'No pudimos guardar el servidor.');
    }
  };

  return <form className="pt-6" onSubmit={(event) => { event.preventDefault(); void run(() => setApiBase(value), 'Servidor guardado.'); }}>
    <label className="hud-label" htmlFor="server-url">Servidor</label>
    <input id="server-url" className="auth-input mt-2" type="url" inputMode="url" autoComplete="off" spellCheck="false"
      value={value} onChange={(event) => { setValue(event.target.value); setMessage(''); }} placeholder={DEFAULT_API_BASE} />
    {message && <p className={`${failed ? 'hud-alert' : 'text-muted'} mt-2 text-sm leading-5`} role={failed ? 'alert' : 'status'}>{message}</p>}
    <button type="submit" className="secondary-button mt-3" disabled={value.trim() === saved}>Guardar servidor</button>
    <button type="button" className="secondary-button mt-3" disabled={saved === DEFAULT_API_BASE}
      onClick={() => void run(resetApiBase, 'Servidor restablecido.')}>Restablecer</button>
  </form>;
}
