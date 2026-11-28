"""Contrato de las palabras resaltadas (issue #21)."""

from pydantic import BaseModel, Field


class HighlightedWord(BaseModel):
    inicio: int = Field(ge=0, description="Posición donde empieza la palabra en `texto`.")
    fin: int = Field(ge=0, description="Posición donde termina (exclusiva).")
    peso: float = Field(description="Positivo empuja hacia «falso»; negativo, hacia «verdadero».")


class HighlightResponse(BaseModel):
    texto: str = Field(description="Texto sobre el que se calcularon las posiciones.")
    palabras: list[HighlightedWord] = Field(description="Solo las palabras que leyeron los modelos.")
    leido_hasta: int = Field(ge=0, description="El resto del texto no lo leyó ningún modelo.")
    modelos: list[str]
    version_combinacion: str
    escala: float = Field(ge=0, description="Mayor valor absoluto de `peso`, para graduar el color.")
    segundos: float = Field(ge=0)
