"""Respuestas de creación y consulta del historial."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from backend.schemas.analysis import AnalysisResponse, ModelResult, UnifiedResult
from backend.schemas.comprobacion import Comprobacion


class CreatedAnalysis(AnalysisResponse):
    id: UUID
    estado_blockchain: Literal["pendiente"] = "pendiente"
    texto_recortado: bool = False
    # True si el resultado salió de un análisis previo del mismo texto (sin correr los modelos).
    desde_cache: bool = False


class HistoryBase(BaseModel):
    id: UUID
    fecha: datetime
    url: str | None
    hash_texto: str
    comparacion: Literal["coinciden", "discrepan", "no_disponible"]
    estado_blockchain: Literal["no_iniciado", "pendiente", "confirmado", "fallido"]
    hash_transaccion: str | None
    resultados: dict[str, ModelResult]
    resultado_unificado: UnifiedResult | None
    # Estado «Comprobada» (issue #20); la ruta lo calcula con la clave de servicio.
    comprobacion: Comprobacion = Field(default_factory=Comprobacion)


class HistoryListRecord(HistoryBase):
    vista_previa: str | None


class HistoryRecord(HistoryBase):
    texto: str | None
