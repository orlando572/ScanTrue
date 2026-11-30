"""Cliente del LLM (API tipo OpenAI chat completions) que devuelve un diccionario JSON.

Dos tipos de falla, porque el trabajador de verificación las trata distinto:

- `LlmUnavailable`: no hubo respuesta (no conecta, tiempo agotado, clave rechazada, error HTTP).
- `LlmInvalidResponse`: respondió, pero no con un objeto JSON utilizable.

Cada excepción trae `code`, el que guarda `verificaciones_web.ultimo_error`: `llm_no_disponible`,
`tiempo_agotado`, `no_autorizado` o `salida_invalida`. Nunca se registra el texto ni la clave.
"""

import json
import logging
import re
import time
from collections.abc import Callable

import httpx

from backend.core.config import LlmSettings

logger = logging.getLogger(__name__)

# 429 y 5xx suelen ser pasajeros (saturación, límite de uso).
RETRYABLE_STATUS = frozenset({408, 425, 429, 500, 502, 503, 504})
DEFAULT_RETRIES = 2
CONNECT_TIMEOUT = 5.0
MAX_WAIT = 30.0
FENCE = re.compile(r"^```[a-zA-Z]*\s*|\s*```$")


class LlmError(RuntimeError):
    code = "llm_no_disponible"
    status: int | None = None  # estado HTTP del proveedor, si lo hubo

    def __init__(self, message: str, code: str | None = None) -> None:
        super().__init__(message)
        if code is not None:
            self.code = code


class LlmUnavailable(LlmError):
    """El servidor no entregó una respuesta."""


class LlmInvalidResponse(LlmError):
    """El servidor respondió, pero no con un JSON válido."""

    code = "salida_invalida"


def parse_json_object(content) -> dict:
    """El primer objeto `{...}` del texto (quita ```json ... ``` y texto alrededor)."""
    if not isinstance(content, str) or not content.strip():
        raise LlmInvalidResponse("La respuesta del LLM llegó vacía.")
    text = FENCE.sub("", content.strip())
    start = text.find("{")
    if start >= 0:
        try:
            value, _ = json.JSONDecoder().raw_decode(text[start:])
        except ValueError:
            value = None
        if isinstance(value, dict):
            return value
    raise LlmInvalidResponse("La respuesta del LLM no contiene un objeto JSON.")


class LlmClient:
    """Cliente síncrono: lo usa el trabajador de verificación desde un hilo."""

    def __init__(
        self,
        settings: LlmSettings,
        *,
        retries: int = DEFAULT_RETRIES,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.settings = settings
        self.retries = max(0, retries)
        self._sleep = sleep
        self._json_mode = True  # se apaga si el proveedor rechaza response_format
        headers = {"Content-Type": "application/json; charset=utf-8"}
        if settings.api_key:
            headers["Authorization"] = f"Bearer {settings.api_key}"
        self._client = httpx.Client(
            base_url=settings.base_url.rstrip("/") + "/",
            headers=headers,
            timeout=httpx.Timeout(settings.timeout, connect=min(CONNECT_TIMEOUT, settings.timeout)),
            transport=transport,
            trust_env=False,
        )

    def close(self) -> None:
        self._client.close()

    def complete_json(
        self, system: str, user: str, *, max_tokens: int | None = None, temperature: float | None = None
    ) -> dict:
        payload = {
            "model": self.settings.model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "max_tokens": self.settings.max_tokens if max_tokens is None else max_tokens,
            "temperature": self.settings.temperature if temperature is None else temperature,
            "stream": False,
            **(self.settings.extra_body or {}),
        }
        if self._json_mode:
            response = self._post({**payload, "response_format": {"type": "json_object"}}, tolerate_400=True)
            if response is None:
                logger.info("El proveedor no admite response_format; se reintenta sin él")
                self._json_mode = False
        if not self._json_mode:
            response = self._post(payload)
        try:
            choice = response.json()["choices"][0]
            content = choice["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError):
            raise LlmInvalidResponse("La respuesta del servidor no tiene el formato esperado.") from None
        return parse_json_object(content)

    def _post(self, payload: dict, *, tolerate_400: bool = False) -> httpx.Response | None:
        # Cuerpo en UTF-8 explícito: con otra codificación algunos servidores responden 400.
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        error: LlmUnavailable | None = None
        timeouts = 0
        for attempt in range(self.retries + 1):
            wait = min(0.5 * 2**attempt, 5.0)
            try:
                response = self._client.post("chat/completions", content=body)
            except httpx.TimeoutException:
                # Se reintenta una sola vez: más reintentos solo retrasarían el siguiente caso
                # (tope total: 2 esperas completas).
                timeouts += 1
                error = LlmUnavailable(f"El LLM no respondió en {self.settings.timeout:g} s.", "tiempo_agotado")
                if timeouts > 1:
                    raise error from None
            except httpx.TransportError as exc:
                error = LlmUnavailable(f"No se pudo conectar con el LLM ({type(exc).__name__}).")
            else:
                if response.is_success:
                    return response
                status = response.status_code
                if status in (401, 403):
                    denied = LlmUnavailable("El proveedor LLM rechazó la clave de API.", "no_autorizado")
                    denied.status = status
                    raise denied
                if status == 400 and tolerate_400:
                    return None
                error = LlmUnavailable(f"El LLM respondió HTTP {status}.")
                error.status = status
                if status not in RETRYABLE_STATUS:
                    raise error
                try:
                    wait = min(float(response.headers["Retry-After"]), MAX_WAIT)
                except (KeyError, ValueError):
                    pass
            if attempt < self.retries:
                logger.warning("LLM no disponible (%s); reintento %d", error.code, attempt + 1)
                self._sleep(wait)
        assert error is not None
        raise error
