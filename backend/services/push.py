"""Web Push con VAPID (issue #20): validación de suscripciones y envío.

Sin llaves VAPID no hay push. El envío usa `pywebpush`, con un tiempo de espera corto y sin seguir
redirecciones; solo se aceptan servicios de push conocidos, para que nadie use la API para llamar a
otros servidores (SSRF).
"""

from dataclasses import dataclass
import ipaddress
import json
import logging
import re
from urllib.parse import urlsplit

from backend.core.config import PushSettings

logger = logging.getLogger(__name__)

# Hosts de los servicios de push (comparación exacta) y el sufijo de Windows.
PUSH_HOSTS = frozenset({
    "fcm.googleapis.com",
    "updates.push.services.mozilla.com",
    "web.push.apple.com",
})
PUSH_HOST_SUFFIXES = (".notify.windows.com",)
# Chrome entrega hoy sus suscripciones en jmtNN.google.com (por ejemplo jmt17.google.com).
PUSH_HOST_PATTERNS = (re.compile(r"jmt\d{1,3}\.google\.com"),)
# Un aviso que no llegó en 7 días ya no importa.
PUSH_TTL_SECONDS = 7 * 24 * 3600
PUSH_TIMEOUT_SECONDS = 10


def validate_push_endpoint(endpoint: str) -> str:
    """Devuelve el endpoint si es https y de un servicio de push conocido; si no, ValueError."""
    value = (endpoint or "").strip()
    try:
        parts = urlsplit(value)
        host = (parts.hostname or "").lower()
        port = parts.port
    except ValueError:
        raise ValueError("La dirección del servicio de push no es válida.") from None
    invalid = ValueError("El servicio de push no es uno de los admitidos.")
    if parts.scheme != "https" or not host or parts.username or parts.password or port not in (None, 443):
        raise invalid
    try:
        ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        pass
    else:
        raise invalid
    if host in PUSH_HOSTS:
        return value
    if any(host.endswith(suffix) and len(host) > len(suffix) for suffix in PUSH_HOST_SUFFIXES):
        return value
    if any(pattern.fullmatch(host) for pattern in PUSH_HOST_PATTERNS):
        return value
    # Solo el host: la ruta del endpoint identifica al navegador y no va al log.
    logger.warning("Suscripción de push rechazada: servicio %s no admitido", host)
    raise invalid


def vapid_subject(value: str) -> str:
    """Contacto VAPID tal como lo acepta py_vapid: `mailto:` o solo el origen `https://host`.

    py_vapid rechaza una dirección https con ruta (`https://github.com/usuario/repo`), así que se
    queda solo con el origen.
    """
    value = (value or "").strip()
    if value.lower().startswith("https://"):
        parts = urlsplit(value)
        return f"https://{parts.netloc}"
    return value


@dataclass(frozen=True)
class PushResult:
    # "enviado" | "caducada" (el servicio respondió 404 o 410) | "error"
    estado: str


class PushSender:
    """Envía una notificación a una suscripción. `send` se inyecta en las pruebas."""

    def __init__(self, settings: PushSettings, send=None) -> None:
        self.settings = settings
        self._send = send

    def _webpush(self):
        if self._send is not None:
            return self._send
        from pywebpush import webpush  # se importa aquí: sin llaves no hace falta cargarlo

        return webpush

    def send(self, subscription: dict, payload: dict) -> PushResult:
        try:
            validate_push_endpoint(subscription.get("endpoint", ""))
        except ValueError:
            logger.warning("Suscripción de push con un servicio no admitido: no se envía")
            return PushResult("error")
        try:
            self._webpush()(
                subscription_info={
                    "endpoint": subscription["endpoint"],
                    "keys": {"p256dh": subscription["p256dh"], "auth": subscription["auth"]},
                },
                data=json.dumps(payload, ensure_ascii=False),
                vapid_private_key=self.settings.private_key,
                vapid_claims={"sub": vapid_subject(self.settings.subject)},
                ttl=PUSH_TTL_SECONDS,
                timeout=PUSH_TIMEOUT_SECONDS,
                requests_session=self._session(),
            )
            return PushResult("enviado")
        except Exception as error:
            status = getattr(error, "status_code", None)
            if status is None:
                status = getattr(getattr(error, "response", None), "status_code", None)
            if status in (404, 410):
                return PushResult("caducada")
            logger.warning("No se pudo enviar el push (%s)", status or type(error).__name__)
            return PushResult("error")

    @staticmethod
    def _session():
        import requests

        session = requests.Session()
        session.max_redirects = 0  # el servicio de push no debe redirigir a otro host
        return session
