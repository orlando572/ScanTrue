"""Configuración del LLM de la verificación editable desde el panel (issue #18).

Prioridad al resolver lo que usa cada verificación:

1. El proveedor activo en Supabase (`config_llm_proveedores`) con los parámetros de
   `config_llm_parametros` (máximo de tokens y tiempo de espera; la temperatura es siempre 0).
2. Si no hay proveedor activo (o la base no responde y nunca se leyó), el `.env` como siempre
   (`LLM_PROVIDER`, `LLM_API_KEY`...), con los parámetros de la base si existen.

El interruptor `verificacion_activa` de la base, si hay fila, manda sobre `VERIFICATION_ENABLED`.
La lectura se guarda unos segundos (`ttl`) y cualquier cambio desde el panel la invalida, así que un
cambio se aplica en la siguiente verificación sin reiniciar.

La clave de API se guarda cifrada con Fernet (llave `LLM_CONFIG_SECRET`). Nunca sale de este módulo
hacia la web, el historial ni los mensajes de error.
"""

import ipaddress
import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from uuid import UUID

import httpx
from cryptography.fernet import Fernet, InvalidToken

from backend.core.config import LlmSettings
from backend.repositories.supabase import SupabaseDataError
from backend.schemas.llm import NO_THINKING_BODY, ParamsIn, ProbeResult, ProviderIn
from backend.services.llm_client import LlmClient, LlmError, LlmUnavailable

logger = logging.getLogger(__name__)

DEFAULT_TTL = 15.0
PROBE_MAX_TIMEOUT = 30.0
PROBE_MAX_TOKENS = 32
DEFAULT_PARAMS = {"max_tokens": 800, "timeout_segundos": 120.0}
FIELDS = ("nombre", "base_url", "modelo")


class LlmConfigError(Exception):
    def __init__(self, code: str, message: str, status: int = 409) -> None:
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


class KeyCipher:
    """Cifra y descifra las claves de API con la llave del entorno."""

    def __init__(self, secret: str) -> None:
        self._fernet = Fernet(secret.encode())

    def encrypt(self, plain: str) -> str:
        return self._fernet.encrypt(plain.encode()).decode()

    def decrypt(self, token: str) -> str | None:
        try:
            return self._fernet.decrypt(token.encode()).decode()
        except InvalidToken:
            return None


def make_cipher(secret: str | None) -> KeyCipher | None:
    """None si falta la llave o no es una llave Fernet válida (el panel no deja guardar claves)."""
    if not secret:
        return None
    try:
        return KeyCipher(secret)
    except (ValueError, TypeError):
        logger.error("LLM_CONFIG_SECRET no es una llave Fernet válida; no se pueden guardar claves")
        return None


@dataclass(frozen=True)
class Resolved:
    settings: LlmSettings | None
    enabled: bool | None  # None: sin fila de parámetros, vale el .env
    origin: str  # "panel" o "entorno"
    key_unreadable: bool = False


def public_provider(row: dict) -> dict:
    """La fila del proveedor sin nada que se parezca a la clave."""
    return {k: v for k, v in row.items() if k != "clave_cifrada"}


class LlmConfigService:
    def __init__(
        self,
        repository,
        secret: str | None,
        *,
        ttl: float = DEFAULT_TTL,
        clock: Callable[[], float] = time.monotonic,
        env_settings: Callable[[], LlmSettings | None] = LlmSettings.from_environment,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.repository = repository
        self.cipher = make_cipher(secret)
        self._ttl = ttl
        self._clock = clock
        self._env_settings = env_settings
        self._transport = transport
        self._lock = threading.Lock()
        self._cached: Resolved | None = None
        self._cached_at = 0.0
        self._last_good: Resolved | None = None
        self._failing = False

    @property
    def key_available(self) -> bool:
        return self.cipher is not None

    # ── Lectura (la usan el verificador, el estado y el panel) ──────

    def invalidate(self) -> None:
        with self._lock:
            self._cached = None

    def resolve(self) -> Resolved:
        with self._lock:
            now = self._clock()
            if self._cached is None or now - self._cached_at >= self._ttl:
                self._cached = self._load()
                self._cached_at = now
            return self._cached

    def verification_enabled(self, env_enabled: bool) -> bool:
        enabled = self.resolve().enabled
        return env_enabled if enabled is None else enabled

    def _load(self) -> Resolved:
        try:
            provider = self.repository.llm_active_provider()
            params = self.repository.llm_get_params()
        except Exception:
            # Sin la migración o con Supabase caído: se sigue con lo último que se leyó, o con el .env.
            if not self._failing:
                logger.warning("No se pudo leer la configuración del LLM; se usa la última o el .env", exc_info=True)
            self._failing = True
            return self._last_good or self._from_env(None)
        self._failing = False
        resolved = self._from_row(provider, params) if provider else self._from_env(params)
        self._last_good = resolved
        return resolved

    def _from_env(self, params: dict | None) -> Resolved:
        try:
            settings = self._env_settings()
        except ValueError:
            logger.error("La configuración del LLM en el .env no es válida")
            settings = None
        if settings is not None and params:
            settings = replace(
                settings, max_tokens=params["max_tokens"],
                timeout=params["timeout_segundos"],
            )
        return Resolved(settings, params["verificacion_activa"] if params else None, "entorno")

    def _from_row(self, row: dict, params: dict | None) -> Resolved:
        api_key, unreadable = self._decrypt(row.get("clave_cifrada"))
        params = params or DEFAULT_PARAMS
        settings = LlmSettings(
            base_url=row["base_url"].rstrip("/"), model=row["modelo"], api_key=api_key,
            timeout=float(params["timeout_segundos"]), provider=row["nombre"],
            extra_body=row.get("cuerpo_extra") or None,
            max_tokens=int(params["max_tokens"]),
        )
        enabled = params.get("verificacion_activa") if params is not DEFAULT_PARAMS else None
        return Resolved(settings, enabled, "panel", unreadable)

    def _decrypt(self, token: str | None) -> tuple[str | None, bool]:
        if not token:
            return None, False
        key = self.cipher.decrypt(token) if self.cipher else None
        if key is None:
            logger.warning("No se pudo descifrar la clave del proveedor activo (¿cambió LLM_CONFIG_SECRET?)")
        return key, key is None

    # ── Proveedores ─────────────────────────────────────────────────

    def list_providers(self) -> list[dict]:
        return [public_provider(row) for row in self.repository.llm_list_providers()]

    def create_provider(self, data: ProviderIn, user) -> dict:
        if not data.clave:
            raise LlmConfigError("clave_obligatoria", "Escribe la clave de API del proveedor.", 422)
        body = {f: getattr(data, f) for f in FIELDS}
        body["cuerpo_extra"] = NO_THINKING_BODY if data.sin_razonamiento else None
        body.update(self._encrypted(data.clave))
        row = self._write(lambda: self.repository.llm_create_provider(body))
        self.invalidate()
        self._log(user, "crear_proveedor", {"proveedor": data.nombre, "clave": "cambiada"})
        return public_provider(row)

    def update_provider(self, provider_id: UUID, data: ProviderIn, user) -> dict:
        current = self._existing(provider_id)
        body = {f: getattr(data, f) for f in FIELDS}
        changed = [f for f in FIELDS if body[f] != current.get(f)]
        if data.sin_razonamiento is not None:
            body["cuerpo_extra"] = NO_THINKING_BODY if data.sin_razonamiento else None
            if body["cuerpo_extra"] != (current.get("cuerpo_extra") or None):
                changed.append("cuerpo_extra")
        detail: dict = {"proveedor": data.nombre, "campos": changed}
        if data.clave:
            body.update(self._encrypted(data.clave))
            detail["clave"] = "cambiada"
        elif current.get("tiene_clave") and data.base_url.rstrip("/") != current["base_url"].rstrip("/"):
            # Con otra URL la clave guardada no puede reutilizarse: iría a un servidor que no es el suyo.
            body.update(clave_cifrada=None, clave_ultimos4=None)
            detail["clave"] = "borrada por cambio de URL"
        row = self._write(lambda: self.repository.llm_update_provider(provider_id, body))
        if row is None:
            raise self._missing()
        self.invalidate()
        if changed or "clave" in detail:
            self._log(user, "editar_proveedor", detail)
        return public_provider(row)

    def delete_provider(self, provider_id: UUID, user) -> None:
        current = self._existing(provider_id)
        self.repository.llm_delete_provider(provider_id)
        self.invalidate()
        self._log(user, "borrar_proveedor", {"proveedor": current["nombre"], "estaba_activo": bool(current["activo"])})

    def activate_provider(self, provider_id: UUID, user) -> list[dict]:
        current = self._existing(provider_id)
        if not self.repository.llm_activate_provider(provider_id):
            raise self._missing()
        self.invalidate()
        self._log(user, "activar_proveedor", {"proveedor": current["nombre"]})
        return self.list_providers()

    def _encrypted(self, key: str) -> dict:
        if self.cipher is None:
            raise LlmConfigError(
                "sin_llave_cifrado",
                "No se pueden guardar claves: falta LLM_CONFIG_SECRET en el .env del servidor "
                "(ver backend/.env.example).",
            )
        return {"clave_cifrada": self.cipher.encrypt(key), "clave_ultimos4": key[-4:]}

    def _existing(self, provider_id: UUID) -> dict:
        row = self.repository.llm_get_provider(provider_id)
        if row is None:
            raise self._missing()
        return row

    @staticmethod
    def _missing() -> LlmConfigError:
        return LlmConfigError("proveedor_no_encontrado", "Ese proveedor ya no existe.", 404)

    @staticmethod
    def _write(action: Callable[[], dict | None]):
        try:
            return action()
        except SupabaseDataError as error:
            if error.status_code == 409:
                raise LlmConfigError("nombre_repetido", "Ya hay un proveedor con ese nombre.") from None
            raise

    # ── Parámetros ──────────────────────────────────────────────────

    def get_params(self, panel: bool | None = None) -> dict:
        """Parámetros guardados; sin fila, los valores que de verdad se están usando (.env o por defecto)."""
        row = self.repository.llm_get_params()
        if row is not None:
            return self._stored(row)
        return self._without_row(self.resolve().origin == "panel" if panel is None else panel)

    @staticmethod
    def _stored(row: dict) -> dict:
        return {**{k: row[k] for k in (*DEFAULT_PARAMS, "verificacion_activa")}, "guardados": True}

    def overview(self, env_enabled: bool) -> dict:
        """Lo que pinta la página, con las lecturas a Supabase en paralelo (cada una tarda)."""
        with ThreadPoolExecutor(max_workers=3) as pool:
            providers = pool.submit(self.list_providers)
            params = pool.submit(self.repository.llm_get_params)
            changes = pool.submit(self.changes)
            listed, row, log = providers.result(), params.result(), changes.result()
        panel = any(p["activo"] for p in listed)
        parametros = self._stored(row) if row else self._without_row(panel)
        enabled = parametros["verificacion_activa"]
        return {
            "proveedores": listed, "parametros": parametros, "origen": "panel" if panel else "entorno",
            "verificacion_efectiva": env_enabled if enabled is None else enabled, "cambios": log,
        }

    def _without_row(self, panel: bool) -> dict:
        values = dict(DEFAULT_PARAMS)
        env = None
        if not panel:
            try:
                env = self._env_settings()
            except ValueError:
                env = None
        if env is not None:
            values = {"max_tokens": env.max_tokens, "timeout_segundos": env.timeout}
        return {**values, "verificacion_activa": None, "guardados": False}

    def save_params(self, data: ParamsIn, user) -> dict:
        before = self.get_params()
        new = data.model_dump()
        self.repository.llm_save_params(new)
        self.invalidate()
        changed = {k: {"de": before[k], "a": v} for k, v in new.items() if before[k] != v}
        if changed:
            self._log(user, "cambiar_parametros", {"campos": changed})
        return self.get_params()

    # ── Registro de cambios ─────────────────────────────────────────

    def changes(self, limit: int = 30) -> list[dict]:
        return self.repository.llm_changes(limit)

    def _log(self, user, action: str, detail: dict) -> None:
        # Nunca lleva la clave: solo qué campos cambiaron y, para la clave, «cambiada» o «borrada».
        try:
            self.repository.llm_log_change(
                str(getattr(user, "id", "") or "") or None, getattr(user, "email", None), action, detail
            )
        except Exception:
            logger.exception("No se pudo registrar el cambio del LLM (%s)", action)

    # ── Probar conexión ─────────────────────────────────────────────

    def test_provider(self, provider_id: UUID) -> ProbeResult:
        row = self.repository.llm_get_provider(provider_id, with_key=True)
        if row is None:
            raise self._missing()
        params = self.get_params()
        key, unreadable = self._decrypt(row.get("clave_cifrada"))
        if unreadable:
            return ProbeResult(
                ok=False,
                mensaje="No se pudo descifrar la clave guardada (¿cambió LLM_CONFIG_SECRET?). Vuelve a guardarla.",
            )
        if key is None and not _is_own_server(row["base_url"]):
            return ProbeResult(ok=False, mensaje="Este proveedor no tiene clave.")
        settings = LlmSettings(
            base_url=row["base_url"].rstrip("/"), model=row["modelo"], api_key=key,
            timeout=min(float(params["timeout_segundos"]), PROBE_MAX_TIMEOUT), provider=row["nombre"],
            extra_body=row.get("cuerpo_extra") or None, temperature=0.0, max_tokens=PROBE_MAX_TOKENS,
        )
        client = LlmClient(settings, retries=0, transport=self._transport)
        started = time.monotonic()
        try:
            client.complete_json("Responde solo con JSON.", 'Responde exactamente {"ok": true}')
        except LlmError as error:
            return ProbeResult(
                ok=False, mensaje=_scrub(_readable(error), key), latencia_ms=_ms(started)
            )
        except Exception as error:  # nunca debe romper la página ni exponer detalles
            logger.warning("Falló la prueba del proveedor LLM (%s)", type(error).__name__)
            return ProbeResult(ok=False, mensaje="Error inesperado al probar la conexión.")
        finally:
            client.close()
        return ProbeResult(ok=True, mensaje="Conexión correcta.", latencia_ms=_ms(started))


def _ms(started: float) -> int:
    return round((time.monotonic() - started) * 1000)


def _is_own_server(url: str) -> bool:
    """Servidor propio (localhost, red privada o nombre sin punto): no exige clave."""
    host = urlparse(url).hostname or ""
    if host == "localhost" or "." not in host and ":" not in host:
        return True
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return host.endswith(".local")
    return address.is_private or address.is_loopback


def _readable(error: LlmError) -> str:
    status = error.status
    if error.code == "tiempo_agotado":
        return "No respondió a tiempo."
    if error.code == "no_autorizado" or status in (400, 401, 403):
        return f"La clave falta o no es válida, o el modelo no existe (HTTP {status})."
    if status == 404:
        return "La URL o el modelo no existen (HTTP 404)."
    if status == 429:
        return "Límite de uso del proveedor alcanzado (HTTP 429)."
    if isinstance(error, LlmUnavailable):
        return str(error)
    return "El proveedor respondió, pero no con el formato esperado (JSON)."


def _scrub(message: str, key: str | None) -> str:
    return message.replace(key, "***") if key else message


class ConfiguredLlm:
    """Cliente del LLM que en cada llamada usa la configuración vigente (`LlmConfigService.resolve`).

    Hace de `LlmClient` para el verificador: `settings` y `complete_json`. Reutiliza el cliente HTTP
    mientras la configuración no cambie.
    """

    def __init__(self, config: LlmConfigService, *, transport: httpx.BaseTransport | None = None) -> None:
        self.config = config
        self._transport = transport
        self._client: LlmClient | None = None
        self._lock = threading.Lock()

    @property
    def settings(self) -> LlmSettings:
        settings = self.config.resolve().settings
        if settings is None:
            raise LlmUnavailable("No hay un proveedor de LLM configurado.")
        return settings

    def complete_json(self, system: str, user: str, **kwargs) -> dict:
        settings = self.settings
        with self._lock:
            if self._client is None or self._client.settings != settings:
                if self._client is not None:
                    self._client.close()
                self._client = LlmClient(settings, transport=self._transport)
            client = self._client
        return client.complete_json(system, user, **kwargs)
