import { deletePushSubscription, getPushPublicKey, savePushSubscription } from './notices.js';
import { NOTICE_PUSHED_KEY, PENDING_NOTICE_KEY, badgeTextFor, parsePendingNotice, parsePushPayload, urlBase64ToUint8Array } from '../shared/notices.js';

const SESSION_KEY = 'authSession';
const BADGE_COLOR = '#ff4a3d';

// Todo aquí es mejor esfuerzo: un fallo de push nunca debe romper el resto del service worker.

async function hasAccountSession() {
  const session = (await chrome.storage.local.get(SESSION_KEY))[SESSION_KEY];
  return session?.anonimo === false && Boolean(session.access_token || session.refresh_token);
}

function sameKey(current, expected) {
  if (!current) return false;
  const bytes = new Uint8Array(current);
  return bytes.length === expected.length && bytes.every((value, index) => value === expected[index]);
}

export async function setUnreadBadge(count) {
  try {
    const text = badgeTextFor(count);
    await chrome.action.setBadgeText({ text });
    if (text) await chrome.action.setBadgeBackgroundColor({ color: BADGE_COLOR });
  } catch { /* El número del icono es solo informativo. */ }
}

// Suscribe al push si hay sesión de cuenta (no invitado) y el servidor tiene clave pública.
export async function syncPushSubscription() {
  try {
    const registration = globalThis.registration;
    if (!registration?.pushManager) return false;
    if (!(await hasAccountSession())) return false;
    const publicKey = await getPushPublicKey();
    if (!publicKey) return false;
    const key = urlBase64ToUint8Array(publicKey);
    let subscription = await registration.pushManager.getSubscription();
    if (subscription && !sameKey(subscription.options?.applicationServerKey, key)) {
      await subscription.unsubscribe();
      subscription = null;
    }
    subscription ??= await registration.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: key });
    await savePushSubscription(subscription.toJSON());
    return true;
  } catch { return false; }
}

// Al cerrar sesión: borra la suscripción en el servidor y en el navegador, y limpia el número.
export async function removePushSubscription() {
  try {
    const subscription = await globalThis.registration?.pushManager?.getSubscription();
    if (subscription) {
      try { await deletePushSubscription(subscription.endpoint); } catch { /* Se vence sola en el servidor. */ }
      await subscription.unsubscribe();
    }
  } catch { /* Sin suscripción que borrar. */ }
  await setUnreadBadge(0);
}

async function showPush(event) {
  let raw = null;
  try { raw = event.data ? event.data.json() : null; } catch { /* Se muestra el aviso genérico. */ }
  const notice = parsePushPayload(raw);
  try {
    await globalThis.registration.showNotification(notice.title, {
      body: notice.body,
      icon: chrome.runtime.getURL('icons/icon-128.png'),
      tag: notice.avisoId ?? 'scantrue-aviso',
      data: { avisoId: notice.avisoId, analysisId: notice.analysisId },
    });
  } catch { /* Sin permiso de notificaciones del sistema. */ }
  if (notice.unread !== null) await setUnreadBadge(notice.unread);
  // Avisa al panel si está abierto; `at` hace que cada push cuente como un cambio.
  try { await chrome.storage.session.set({ [NOTICE_PUSHED_KEY]: { unread: notice.unread, at: Date.now() } }); } catch { /* Se verá al abrir el panel. */ }
}

export function handlePush(event) {
  try { event.waitUntil(showPush(event)); } catch { /* Un push roto no afecta al resto. */ }
}

async function openNotice(data) {
  const pending = parsePendingNotice(data) ?? { avisoId: null, analysisId: null };
  try { await chrome.storage.session.set({ [PENDING_NOTICE_KEY]: pending }); } catch { /* Se abrirá sin foco. */ }
  // Chrome puede no permitir abrir la interfaz desde aquí: entonces el aviso se abre la próxima
  // vez que se abra el panel.
  try { await chrome.action.openPopup(); return; } catch { /* Con panel lateral no hay popup. */ }
  try {
    const window = await chrome.windows.getLastFocused();
    await chrome.sidePanel.open({ windowId: window.id });
  } catch { /* No permitido sin un gesto del usuario. */ }
}

export function handleNotificationClick(event) {
  try {
    event.notification.close();
    event.waitUntil(openNotice(event.notification.data));
  } catch { /* Un clic roto no afecta al resto. */ }
}
