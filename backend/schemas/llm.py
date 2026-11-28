"""Contratos del módulo «Verificación con IA» del panel. Ninguna respuesta lleva la clave."""

from datetime import datetime
from urllib.parse import urlparse
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

# Lo único que el panel escribe en el cuerpo extra: apagar el razonamiento (GLM).
NO_THINKING_BODY = {"thinking": {"type": "disabled"}}


class ProviderIn(BaseModel):
    nombre: str = Field(min_length=1, max_length=60)
    base_url: str = Field(max_length=500)
    modelo: str = Field(min_length=1, max_length=120)
    # Obligatoria al crear; al editar, vacía o ausente conserva la clave actual.
    clave: str | None = Field(default=None, max_length=500)
    # True: cuerpo extra {"thinking": {"type": "disabled"}}; False: ninguno; None: no tocarlo
    # (al editar conserva lo que haya; al crear equivale a False).
    sin_razonamiento: bool | None = None

    @field_validator("nombre", "modelo")
    @classmethod
    def _trimmed(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("No puede estar vacío.")
        return value

    @field_validator("base_url")
    @classmethod
    def _url(cls, value: str) -> str:
        value = value.strip().rstrip("/")
        parts = urlparse(value)
        if parts.scheme not in ("http", "https") or not parts.hostname or any(c.isspace() for c in value):
            raise ValueError("La URL debe empezar con http:// o https://.")
        return value

    @field_validator("clave")
    @classmethod
    def _key(cls, value: str | None) -> str | None:
        value = (value or "").strip()
        if not value:
            return None
        if len(value) < 8:
            raise ValueError("La clave es demasiado corta.")
        return value


class ProviderOut(BaseModel):
    id: UUID
    nombre: str
    base_url: str
    modelo: str
    tiene_clave: bool
    clave_ultimos4: str | None = None
    cuerpo_extra: dict | None = None
    activo: bool
    creado_en: datetime | None = None
    actualizado_en: datetime | None = None


class ParamsIn(BaseModel):
    max_tokens: int = Field(ge=64, le=8192)
    timeout_segundos: float = Field(ge=5, le=600)
    verificacion_activa: bool


class ParamsOut(BaseModel):
    max_tokens: int
    timeout_segundos: float
    # None: sin fila en la base, así que vale VERIFICATION_ENABLED del .env.
    verificacion_activa: bool | None = None
    guardados: bool = False


class PresetOut(BaseModel):
    id: str
    base_url: str
    modelo: str
    requiere_clave: bool
    cuerpo_extra: dict | None = None


class ChangeOut(BaseModel):
    id: int
    usuario_id: str | None = None
    correo: str | None = None
    accion: str
    detalle: dict
    fecha: datetime


class ProbeResult(BaseModel):
    ok: bool
    mensaje: str
    latencia_ms: int | None = None


class LlmOverview(BaseModel):
    proveedores: list[ProviderOut]
    parametros: ParamsOut
    presets: list[PresetOut]
    # False: falta LLM_CONFIG_SECRET y no se pueden guardar claves.
    clave_disponible: bool
    verificacion_env: bool = Field(description="Valor de VERIFICATION_ENABLED en el .env.")
    verificacion_efectiva: bool
    origen: str = Field(description="`panel` si hay un proveedor activo en la base; `entorno` si usa el .env.")
    cambios: list[ChangeOut]
