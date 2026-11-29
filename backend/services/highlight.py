"""Palabras resaltadas: cuánto empuja cada palabra el resultado hacia «falso» o «verdadero».

Oclusión: se quita una palabra del texto, se vuelve a analizar y se mide cuánto cambia el margen
`logit_falsa − logit_real` de cada modelo. Un peso positivo quiere decir que la palabra empuja hacia
«falso»; uno negativo, hacia «verdadero».

Las palabras son las del texto original (las posiciones salen de él), así que el resaltado coincide
con lo que ve la persona, con tildes y signos. Cada variante pasa por la misma limpieza y el mismo
recorte que el análisis normal. Los pesos de los dos modelos se combinan con la misma fórmula del
resultado unificado: Σ peso_modelo · Δmargen / T_modelo (T es la temperatura de su contrato).
"""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
from hashlib import sha256
import re
from threading import Lock
import time

from backend.services.analysis import (
    MIN_INPUT_TOKENS, AnalysisService, InvalidAnalysisInput, ModelUnavailableError,
)
from backend.services.text_cleaning import clean_for_models, clean_news_text

WORD = re.compile(r"\S+")
# Un recorte puede cortar el texto a media palabra de la cuenta; se baja hasta que el texto cabe.
MAX_SHRINK = 64
CACHE_SIZE = 64


@dataclass(frozen=True)
class WordWeight:
    inicio: int
    fin: int
    peso: float


@dataclass(frozen=True)
class Highlight:
    texto: str
    palabras: list[WordWeight]
    leido_hasta: int
    modelos: list[str]
    version_combinacion: str
    escala: float
    segundos: float


def word_spans(text: str) -> list[tuple[int, int]]:
    """Posición de cada palabra (separada por espacios) en el texto original."""
    return [(match.start(), match.end()) for match in WORD.finditer(text)]


class Highlighter:
    """Calcula el resaltado con los modelos del servicio; recuerda los últimos resultados.

    Un solo cálculo a la vez: cada uno son unas 200 inferencias seguidas y no conviene que
    varios compitan por la GPU. El resultado depende del texto y de los modelos activos.
    """

    def __init__(self) -> None:
        self._cache: OrderedDict[tuple[str, str], Highlight] = OrderedDict()
        self._cache_lock = Lock()
        self._compute_lock = Lock()

    def compute(self, service: AnalysisService, text: str) -> Highlight:
        original = text
        source = clean_news_text(original)
        fingerprint = service.models_fingerprint()
        key = (sha256(original.encode("utf-8")).hexdigest(), fingerprint or "")
        if fingerprint is not None:
            with self._cache_lock:
                cached = self._cache.get(key)
                if cached is not None:
                    self._cache.move_to_end(key)
                    return cached
        if not source:
            raise InvalidAnalysisInput(
                "texto_vacio", "El texto de la noticia está vacío.",
                "Envía el cuerpo de la noticia en el campo 'texto'.",
            )
        with self._compute_lock:
            result = self._compute(service, original)
        if fingerprint is not None:
            with self._cache_lock:
                self._cache[key] = result
                while len(self._cache) > CACHE_SIZE:
                    self._cache.popitem(last=False)
        return result

    # -- cálculo -----------------------------------------------------------------------------

    def _compute(self, service: AnalysisService, original: str) -> Highlight:
        started = time.perf_counter()
        spans = word_spans(original)
        words = [original[start:end] for start, end in spans]
        if len(words) < MIN_INPUT_TOKENS:
            raise InvalidAnalysisInput(
                "texto_insuficiente", f"El texto debe tener al menos {MIN_INPUT_TOKENS} palabras.",
                f"Añade contexto hasta llegar a {MIN_INPUT_TOKENS} palabras.",
            )
        readers = self._readers(service)
        if not readers:
            raise ModelUnavailableError("No hay ningún modelo disponible para resaltar el texto.")

        # Cuántas palabras lee cada modelo (los dos recortan distinto).
        reads = {name: self._words_read(prefix, words) for name, (_, prefix) in readers.items()}
        weights = self._weights(service, list(readers))
        totals = [0.0] * len(words)
        for name, (predictor, prefix) in readers.items():
            count = reads[name]
            if count == 0:
                continue
            base_text = " ".join(words[:count])
            variants = [" ".join(words[:i] + words[i + 1 :count]) for i in range(count)]
            inputs = [self._model_input(prefix, value) for value in [base_text, *variants]]
            margins = predictor.margins(inputs)
            if len(margins) != len(inputs):
                raise ModelUnavailableError("El modelo no devolvió todos los resultados.")
            temperature = service.combination.temperatures[name]
            base = margins[0]
            for i in range(count):
                totals[i] += weights[name] * (base - margins[i + 1]) / temperature

        read = max(reads.values())
        weighted = [
            WordWeight(inicio=spans[i][0], fin=spans[i][1], peso=round(totals[i], 6))
            for i in range(read)
        ]
        if read == 0:
            raise InvalidAnalysisInput(
                "texto_insuficiente", f"El texto debe tener al menos {MIN_INPUT_TOKENS} tokens.",
                f"Añade contexto hasta llegar a {MIN_INPUT_TOKENS} palabras tokenizables.",
            )
        return Highlight(
            texto=original,
            palabras=weighted,
            leido_hasta=spans[read - 1][1],
            modelos=list(readers),
            version_combinacion=service.combination.version,
            escala=max((abs(item.peso) for item in weighted), default=0.0),
            segundos=round(time.perf_counter() - started, 3),
        )

    @staticmethod
    def _readers(service: AnalysisService) -> dict:
        """Modelos disponibles con la función que da lo que lee cada uno de un texto."""
        readers = {}
        if service.predictor is not None:
            readers["bilstm"] = (service.predictor, lambda value: service._bilstm_prefix(value))
        if service.mbert_predictor is not None and service.mbert_text_policy is not None:
            policy = service.mbert_text_policy
            readers["mbert"] = (service.mbert_predictor, lambda value: policy.prepare(value)[:2])
        return readers

    @staticmethod
    def _weights(service: AnalysisService, names: list[str]) -> dict[str, float]:
        if len(names) == 1:
            return {names[0]: 1.0}
        return {name: service.combination.weights[name] for name in names}

    @staticmethod
    def _model_input(prefix, text: str) -> str:
        """Lo que lee el modelo de ese texto: misma limpieza y mismo recorte que el análisis."""
        cleaned = clean_for_models(clean_news_text(text))
        return prefix(cleaned)[0]

    def _words_read(self, prefix, words: list[str]) -> int:
        """Palabras del comienzo que el modelo lee enteras (sin que el recorte corte nada)."""
        if not words:
            return 0
        full = prefix(clean_for_models(clean_news_text(" ".join(words))))[0]
        count = min(len(words), len(full.split()))
        for _ in range(MAX_SHRINK):
            if count == 0:
                return 0
            candidate = clean_for_models(clean_news_text(" ".join(words[:count])))
            if not prefix(candidate)[1]:
                return count
            count -= 1
        return 0
