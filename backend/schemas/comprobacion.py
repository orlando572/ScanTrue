"""Estado de la comprobación de un análisis (issue #20): lo que ve la persona y la web."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel


class Comprobacion(BaseModel):
    estado: Literal["pendiente", "comprobada_llm", "comprobada_admin", "no_comprobada"] = "pendiente"
    fecha: datetime | None = None
    # Los cuatro valores del verificador y sus nombres viejos (registros ya guardados).
    conclusion_llm: Literal[
        "verdadera", "falsa", "enganosa", "no_comprobada",
        "respaldada", "contradicha", "fuera_de_contexto", "evidencia_insuficiente",
    ] | None = None
    resumen_llm: str | None = None
    decision_admin: Literal["aprobado", "corregido"] | None = None
    etiqueta_admin: Literal["falsa", "real"] | None = None
