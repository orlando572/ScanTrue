// Pila de pantallas del panel. P10 es Notificaciones; desde ella, tocar un aviso abre P08
// (el resultado) y «Volver» regresa a P10.
const SINGLE = ['P07', 'P10'];

export function openScreen(items, screen) {
  const last = items.at(-1);
  if (screen === last) return items;
  // Historial y Notificaciones aparecen una sola vez en la pila: volver a abrirlas recorta hasta ellas.
  if (SINGLE.includes(screen) && items.includes(screen)) return items.slice(0, items.indexOf(screen) + 1);
  if (['P12', 'P13'].includes(last) && ['P12', 'P13'].includes(screen)) return [...items.slice(0, -1), screen];
  return [...items, screen];
}

export function backScreen(items) {
  return items.length > 1 ? items.slice(0, -1) : items;
}

// Sección resaltada en la cabecera: un análisis abierto desde Notificaciones sigue en ella.
export function sectionFor(screen, items) {
  if (screen === 'P10') return 'notices';
  if (['P08', 'P06'].includes(screen) && items.includes('P10') && !items.includes('P07')) return 'notices';
  if (['P07', 'P08'].includes(screen)) return 'history';
  if (screen === 'P09') return 'metrics';
  if (['P11', 'P12', 'P13'].includes(screen)) return 'account';
  return null;
}
