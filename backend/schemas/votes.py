"""Contratos del voto «¿Estás de acuerdo?» (issue #17)."""

from pydantic import BaseModel, ConfigDict


class VoteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    de_acuerdo: bool


class VoteResponse(BaseModel):
    """El voto de quien pregunta; `None` si todavía no votó este análisis."""

    de_acuerdo: bool | None = None


class VoteCounts(BaseModel):
    """Votos de un análisis. Solo lo ve el panel de administración."""

    votos_total: int = 0
    votos_en_contra: int = 0
    votos_a_favor: int = 0
    # Parte de los votos que está en contra (0 a 1); `None` mientras no haya votos.
    desacuerdo: float | None = None
