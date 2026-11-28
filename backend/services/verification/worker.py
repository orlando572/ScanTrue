"""Trabajador de la cola de verificación (incremento 2).

Sigue el diseño del trabajador de blockchain: reclama un caso con `for update skip locked`,
lo procesa y guarda el resultado; si falla, lo devuelve a la cola con espera creciente o lo deja
`fallida` con su causa (D11). `process` es la verificación real (`verificador.Verificador`); el resultado
fijo `placeholder_process` de la Fase 2 solo sirve para probar la cola.

Se puede **pausar** sin perder la cola (docs/llm/PLAN_INCREMENTO_2.md, 4.7): en pausa no reclama
casos nuevos; el que esté en proceso termina. La pausa vive en memoria: al reiniciar la API el
trabajador vuelve a correr si VERIFICATION_ENABLED sigue encendido.
"""

import asyncio
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from backend.core.config import VerificationSettings

logger = logging.getLogger(__name__)

# La reserva debe durar más que un caso: si el proceso se cae, vence y otro retoma el caso.
RESERVATION_SECONDS = 600
# Lo que puede pasarse un caso del tiempo fijado: la afirmación en curso, el resumen y el guardado.
RESERVATION_MARGIN_SECONDS = 150
# Espera tras el 1.º, 2.º y 3.º intento fallido (D11); se ajustan en la Fase 5.
RETRY_WAITS = (60, 300, 900)
SWEEP_EVERY_SECONDS = 60

# Versión del prompt de la verificación: solo se copian resultados hechos con esta versión.
PROMPT_VERSION = "ligera-v7"
PLACEHOLDER_MODEL = "prueba-fase-2"


@dataclass(frozen=True)
class VerificationOutcome:
    conclusion: str
    summary: str | None
    claims: list
    sources: list
    model: str | None
    prompt_version: str | None


class QueueRepository(Protocol):
    def enqueue_verification(self, analysis_id: UUID) -> bool: ...
    def enqueue_pending_verifications(self, since, limit: int = 100) -> int: ...
    def claim_verification(self, max_attempts: int, reservation_seconds: int) -> UUID | None: ...
    def copy_verification(self, analysis_id: UUID, prompt_version: str) -> bool: ...
    def complete_verification(
        self, analysis_id: UUID, *, conclusion: str, summary: str | None, claims: list,
        sources: list, model: str | None, prompt_version: str | None,
    ) -> bool: ...
    def fail_verification(
        self, analysis_id: UUID, error: str, *, max_attempts: int, waits: tuple[int, ...],
    ) -> str | None: ...


def placeholder_process(analysis_id: UUID) -> VerificationOutcome:
    """Resultado fijo de la Fase 2: deja claro que no es una verificación real."""
    return VerificationOutcome(
        conclusion="no_comprobada",
        summary="Resultado de prueba de la cola (Fase 2): no es una verificación real.",
        claims=[],
        sources=[],
        model=PLACEHOLDER_MODEL,
        prompt_version=PLACEHOLDER_MODEL,
    )


def enqueue_new_analysis(
    repository: QueueRepository,
    settings: VerificationSettings | None,
    analysis_id: UUID,
    llm_config=None,
) -> bool:
    """Encola el análisis recién guardado. Nunca lanza: si falla, el análisis sigue válido.

    Lo que no se encole aquí lo recoge el barrido del trabajador (VERIFICATION_DESDE).
    """
    if settings is None:
        return False
    # El interruptor del panel, si existe, manda sobre VERIFICATION_ENABLED.
    enabled = llm_config.verification_enabled(settings.enabled) if llm_config else settings.enabled
    if not enabled:
        return False
    try:
        return repository.enqueue_verification(analysis_id)
    except Exception:
        logger.warning("No se pudo encolar la verificación del análisis %s", analysis_id, exc_info=True)
        return False


class VerificationWorker:
    def __init__(
        self,
        repository: QueueRepository,
        settings: VerificationSettings,
        *,
        process: Callable[[UUID], VerificationOutcome],
        reservation_seconds: int = RESERVATION_SECONDS,
        waits: tuple[int, ...] = RETRY_WAITS,
        enabled: Callable[[], bool] | None = None,
        notifier=None,
    ) -> None:
        self.repository = repository
        self.settings = settings
        self.process = process
        self.reservation_seconds = reservation_seconds
        self.waits = waits
        self.paused = False
        # Avisa a quien subió el análisis (issue #20); None = sin avisos.
        self.notifier = notifier
        # Interruptor vigente (panel o .env); sin él, el valor del .env al arrancar.
        self._enabled = enabled or (lambda: settings.enabled)
        # Si la reserva vence antes que el caso, otro intento lo tomaría mientras este sigue trabajando.
        if reservation_seconds < settings.case_seconds + RESERVATION_MARGIN_SECONDS:
            logger.warning(
                "La reserva (%d s) es corta para un caso de hasta %d s: se recomienda al menos %d s",
                reservation_seconds, settings.case_seconds, settings.case_seconds + RESERVATION_MARGIN_SECONDS,
            )

    @property
    def enabled(self) -> bool:
        return self._enabled()

    def pause(self) -> None:
        self.paused = True
        logger.warning("Verificación en pausa: no se reclamarán casos nuevos")

    def resume(self) -> None:
        self.paused = False
        logger.warning("Verificación reanudada")

    def process_one(self) -> bool:
        """Atiende un caso. False si no había ninguno listo (o si está en pausa)."""
        if self.paused or not self.enabled:
            return False
        analysis_id = self.repository.claim_verification(
            self.settings.max_attempts, self.reservation_seconds
        )
        if analysis_id is None:
            return False
        try:
            # Paso 0: si el mismo texto ya tiene una verificación vigente, se reutiliza.
            if self.repository.copy_verification(analysis_id, PROMPT_VERSION):
                self._notify(analysis_id, None)
                return True
            outcome = self.process(analysis_id)
            saved = self.repository.complete_verification(
                analysis_id,
                conclusion=outcome.conclusion,
                summary=outcome.summary,
                claims=outcome.claims,
                sources=outcome.sources,
                model=outcome.model,
                prompt_version=outcome.prompt_version,
            )
            if not saved:  # el propietario pudo borrar el análisis mientras se procesaba
                logger.warning("La verificación %s ya no estaba en proceso", analysis_id)
            else:
                self._notify(analysis_id, outcome.conclusion)
        except Exception as error:
            code = getattr(error, "code", None)
            code = code if isinstance(code, str) else "error_interno"
            logger.exception("Falló la verificación %s (%s)", analysis_id, code)
            self._fail(analysis_id, code)
        return True

    def _notify(self, analysis_id: UUID, conclusion: str | None) -> None:
        """Un fallo del aviso nunca cuenta como fallo de la verificación: solo queda en el log."""
        if self.notifier is None:
            return
        try:
            self.notifier.llm_verified(analysis_id, conclusion)
        except Exception:
            logger.warning("No se pudo avisar de la verificación %s", analysis_id, exc_info=True)

    def _fail(self, analysis_id: UUID, code: str) -> None:
        try:
            state = self.repository.fail_verification(
                analysis_id, code, max_attempts=self.settings.max_attempts, waits=self.waits
            )
            logger.warning("Verificación %s: %s -> %s", analysis_id, code, state)
        except Exception:
            # Sin este registro la reserva vence sola y otro intento retoma el caso.
            logger.exception("No se pudo registrar la falla de la verificación %s", analysis_id)

    def sweep(self) -> int:
        """Encola los análisis sin fila posteriores a VERIFICATION_DESDE (D9)."""
        if self.settings.since is None or not self.enabled:
            return 0
        count = self.repository.enqueue_pending_verifications(self.settings.since)
        if count:
            logger.info("El barrido encoló %d verificaciones", count)
        return count

    async def run(self) -> None:
        if self.settings.since is None:
            logger.warning("VERIFICATION_DESDE sin definir: no habrá barrido de análisis sin fila")
        last_sweep = float("-inf")
        while True:
            try:
                if time.monotonic() - last_sweep >= SWEEP_EVERY_SECONDS:
                    last_sweep = time.monotonic()
                    await asyncio.to_thread(self.sweep)
                processed = await asyncio.to_thread(self.process_one)
            except Exception:
                logger.exception("Falló la cola de verificación")
                processed = False
            await asyncio.sleep(1 if processed else 5)
