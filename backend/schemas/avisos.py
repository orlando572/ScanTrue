"""Avisos de comprobación y suscripciones de push (issue #20)."""

from datetime import datetime
import re
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

from backend.schemas.comprobacion import Comprobacion
from backend.services.push import validate_push_endpoint

BASE64URL = re.compile(r"^[A-Za-z0-9_\-+/=]+$")


class Notice(BaseModel):
    id: UUID
    analisis_id: UUID
    tipo: Literal["comprobada_llm", "comprobada_admin"]
    creado_en: datetime
    leido: bool
    vista_previa: str | None = Field(description="Primeros 160 caracteres del texto.")
    comprobacion: Comprobacion


class NoticePage(BaseModel):
    elementos: list[Notice]
    no_leidos: int = Field(ge=0)
    hay_mas: bool


class UnreadCount(BaseModel):
    no_leidos: int = Field(ge=0)


class NoticePreferences(BaseModel):
    activos: bool


class PushKey(BaseModel):
    clave_publica: str | None = None


class PushKeys(BaseModel):
    p256dh: str = Field(min_length=1, max_length=256)
    auth: str = Field(min_length=1, max_length=256)

    @field_validator("p256dh", "auth")
    @classmethod
    def _base64url(cls, value: str) -> str:
        if not BASE64URL.match(value):
            raise ValueError("La clave de la suscripción no es válida.")
        return value


class PushSubscriptionIn(BaseModel):
    endpoint: str = Field(max_length=2048)
    keys: PushKeys

    @field_validator("endpoint")
    @classmethod
    def _known_service(cls, value: str) -> str:
        return validate_push_endpoint(value)


class PushEndpointIn(BaseModel):
    endpoint: str = Field(min_length=1, max_length=2048)
