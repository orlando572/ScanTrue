"""Registro de avisos y envío del push (issue #20).

El notificador lo usan el trabajador del LLM y la revisión del administrador. Nunca lanza: un fallo
al registrar el aviso o al enviar el push solo queda en el log y no rompe la verificación ni la revisión.
"""

import logging
from uuid import UUID

from backend.services.push import PushSender

logger = logging.getLogger(__name__)

TITLES = {
    "comprobada_llm": "Tu noticia fue verificada",
    "comprobada_admin": "El equipo revisó tu noticia",
}
# Resultado breve según las fuentes. Acepta los valores nuevos del verificador y los viejos.
LLM_PHRASES = {
    "verdadera": "Es verdadera según las fuentes",
    "respaldada": "Es verdadera según las fuentes",
    "falsa": "Es falsa según las fuentes",
    "contradicha": "Es falsa según las fuentes",
    "enganosa": "Es engañosa según las fuentes",
    "fuera_de_contexto": "Es engañosa según las fuentes",
    "no_comprobada": "No se pudo comprobar",
    "evidencia_insuficiente": "No se pudo comprobar",
}
ADMIN_LABELS = {"falsa": "falsa", "real": "verdadera", "verdadera": "verdadera"}
GENERIC_BODY = "Ya fue verificada. Abre ScanTrue para ver el resultado."


def notice_body(huella: str) -> str:
    """Frase corta del push a partir de la huella (`llm:contradicha`, `admin:corregido:real`)."""
    parts = huella.split(":")
    if parts[0] == "llm" and len(parts) > 1:
        return LLM_PHRASES.get(parts[1], GENERIC_BODY)
    if parts[0] == "admin" and len(parts) > 2 and parts[1] in ("aprobado", "corregido"):
        label = ADMIN_LABELS.get(parts[2])
        return f"Es {label} según el equipo" if label else GENERIC_BODY
    return GENERIC_BODY


class Notifier:
    def __init__(self, repository, sender: PushSender | None = None) -> None:
        self.repository = repository
        self.sender = sender

    def llm_verified(self, analysis_id: UUID, conclusion: str | None = None) -> UUID | None:
        """La verificación del LLM terminó. Sin `conclusion` (copia de otro análisis) se lee de la base."""
        try:
            if conclusion is None:
                conclusion = self.repository.verification_conclusion(analysis_id)
        except Exception:
            logger.warning("No se pudo leer la conclusión del análisis %s", analysis_id, exc_info=True)
        return self.notify(analysis_id, "comprobada_llm", f"llm:{conclusion or 'completada'}")

    def admin_reviewed(self, analysis_id: UUID, decision: str, label: str | None) -> UUID | None:
        """Un administrador aprobó o corrigió el caso. Otras decisiones no avisan."""
        if decision not in ("aprobado", "corregido"):
            return None
        return self.notify(analysis_id, "comprobada_admin", f"admin:{decision}:{label or 'sin_etiqueta'}")

    def notify(self, analysis_id: UUID, tipo: str, huella: str) -> UUID | None:
        """Registra el aviso y, si es nuevo, manda el push. Devuelve el id del aviso o None."""
        try:
            notice_id = self.repository.register_notice(analysis_id, tipo, huella)
        except Exception:
            logger.warning("No se pudo registrar el aviso del análisis %s", analysis_id, exc_info=True)
            return None
        if notice_id is None:
            return None
        try:
            self._push(UUID(str(notice_id)), analysis_id, tipo, huella)
        except Exception:
            logger.warning("No se pudo enviar el push del aviso %s", notice_id, exc_info=True)
        return UUID(str(notice_id))

    def _push(self, notice_id: UUID, analysis_id: UUID, tipo: str, huella: str) -> None:
        if self.sender is None:
            return
        user_id = self.repository.notice_owner(notice_id)
        if user_id is None:
            return
        subscriptions = self.repository.list_push_subscriptions(user_id)
        if not subscriptions:
            return
        payload = {
            "aviso_id": str(notice_id),
            "analisis_id": str(analysis_id),
            "tipo": tipo,
            "titulo": TITLES[tipo],
            "cuerpo": notice_body(huella),
            "no_leidos": self.repository.unread_notices(user_id),
        }
        for subscription in subscriptions:
            result = self.sender.send(subscription, payload)
            try:
                if result.estado == "caducada":
                    self.repository.delete_push_subscription_by_endpoint(subscription["endpoint"])
                elif result.estado == "enviado":
                    self.repository.touch_push_subscription(subscription["endpoint"])
            except Exception:
                logger.warning("No se pudo actualizar la suscripción de push", exc_info=True)
