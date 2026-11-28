"""Contratos del módulo «Verificación con IA» del panel. Ninguna respuesta lleva la clave."""

import json
from datetime import datetime
from urllib.parse import urlparse
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

# Claves del cuerpo que el panel no deja pisar: las pone el cliente del LLM.
RESERVED_BODY_KEYS = frozenset({"model", "messages", "stream"})
EXTRA_BODY_MAX_BYTES = 4000


class ProviderIn(BaseModel):
    nombre: str = Field(min_length=1, max_length=60)
    base_url: str = Field(max_length=500)
    modelo: str = Field(min_length=1, max_length=120)
    # Vacía o ausente: conserva la clave actual (al editar). Para quitarla, `borrar_clave`.
    clave: str | None = Field(default=None, max_length=500)
    borrar_clave: bool = False
    cuerpo_extra: dict | None = None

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

    @field_validator("cuerpo_extra")
    @classmethod
    def _body(cls, value: dict | None) -> dict | None:
        if not value:
            return None
        if RESERVED_BODY_KEYS & value.keys():
            raise ValueError("El cuerpo extra no puede cambiar " + ", ".join(sorted(RESERVED_BODY_KEYS)) + ".")
        if len(json.dumps(value)) > EXTRA_BODY_MAX_BYTES:
            raise ValueError("El cuerpo extra es demasiado grande.")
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
    temperatura: float = Field(ge=0, le=2)
    max_tokens: int = Field(ge=64, le=8192)
    timeout_segundos: float = Field(ge=5, le=600)
    verificacion_activa: bool


class ParamsOut(BaseModel):
    temperatura: float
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
