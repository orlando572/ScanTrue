"""Caso de uso de análisis de texto con los modelos disponibles."""

import logging
from hashlib import sha256
from dataclasses import dataclass, field
from itertools import islice
from typing import Protocol
from uuid import UUID

from bilstm.modelo import TOKEN_PATTERN, tokenize as word_tokenize
from backend.models.bilstm import BilstmPredictor
from backend.models.contrato import Combination
from backend.models.mbert import MbertTokenizer
from backend.services.text_cleaning import VERSION_LIMPIEZA, clean_for_models, clean_news_text
from backend.schemas.analysis import (
    AnalysisRequest,
    AnalysisResponse,
    AppliedWeights,
    CachedAnalysis,
    ModelResult,
    UnifiedResult,
)

MIN_INPUT_TOKENS = 100
MAX_ORIGINAL_CHARS = 20_000
logger = logging.getLogger(__name__)
MODEL_NAMES = {"bilstm": "BiLSTM", "mbert": "BETO"}
ANALYSIS_NOTE = "Las probabilidades son salidas experimentales de clasificadores; no verifican hechos."


class InvalidAnalysisInput(ValueError):
    def __init__(self, code: str, message: str, suggestion: str) -> None:
        super().__init__(message)
        self.code = code
        self.suggestion = suggestion


class ModelUnavailableError(RuntimeError):
    """Ningún modelo produjo una predicción; se puede volver a intentar."""


class Predictor(Protocol):
    def predict(self, text: str) -> dict[str, str | float | int]: ...


@dataclass(frozen=True)
class AnalysisOutcome:
    response: AnalysisResponse
    text: str
    truncated: bool
    # Fragmento original completo (limpio) y fragmentos tal como se marcaron.
    original_text: str | None = None
    fragments: list[str] | None = None
    # Prefijo del texto que leyó cada modelo: cada uno recorta por su cuenta.
    model_texts: dict[str, str] = field(default_factory=dict)
    # (huella de la entrada, huella de los modelos) con que se puede reutilizar este resultado;
    # None si algún modelo desplegado no respondió (un resultado parcial no se reutiliza).
    cache_key: tuple[str, str] | None = None
    desde_cache: bool = False
    # Análisis guardado del que salió el resultado (solo si vino de la caché).
    cache_de: UUID | None = None


def clean_fragments(fragments: list[str] | None, text: str) -> list[str] | None:
    """Fragmentos limpios, solo si juntos son el texto enviado (pudo editarse después)."""
    if not fragments:
        return None
    cleaned = [value for value in (clean_news_text(item) for item in fragments) if value]
    return cleaned if cleaned and " ".join(cleaned) == text else None


class AnalysisService:
    """Analiza con los modelos desplegados. Cualquiera de los dos puede faltar, pero no ambos."""

    def __init__(
        self,
        predictor: BilstmPredictor | None,
        mbert_predictor: Predictor | None = None,
        mbert_text_policy: MbertTokenizer | None = None,
        combination: Combination | None = None,
    ) -> None:
        if mbert_predictor is not None and mbert_text_policy is None:
            raise ValueError("mBERT requiere su tokenizador para validar la entrada")
        if predictor is None and mbert_predictor is None:
            raise ValueError("No hay ningún modelo desplegado")
        self.predictor = predictor
        self.mbert_predictor = mbert_predictor
        self.mbert_text_policy = mbert_text_policy
        # Por defecto, la combinación versionada en datasets/combinacion_produccion/.
        self.combination = combination or Combination.load()

    def models_fingerprint(self) -> str | None:
        """Versiones activas de los modelos y de la combinación; cambia al activar otra.

        None si algún modelo desplegado no declara su versión: sin ella no se puede invalidar.
        """
        parts = []
        for name, predictor in (("bilstm", self.predictor), ("mbert", self.mbert_predictor)):
            version = None if predictor is None else getattr(predictor, "version", None)
            if predictor is not None and not version:
                return None
            parts.append(f"{name}={version or '-'}")
        parts.append(f"combinacion={self.combination.version}")
        parts.append(f"limpieza={VERSION_LIMPIEZA}")
        return ";".join(parts)

    def cache_key(self, payload: AnalysisRequest) -> tuple[str, str] | None:
        """Clave de la caché: huella del texto limpio + huella de los modelos activos."""
        text = clean_news_text(payload.texto)
        models = self.models_fingerprint()
        if not text or models is None:
            return None
        return sha256(text.encode("utf-8")).hexdigest(), models

    def outcome_from_cache(self, payload: AnalysisRequest, cached: CachedAnalysis) -> AnalysisOutcome:
        """El resultado guardado como si se acabara de analizar; no corre ningún modelo."""
        text = clean_news_text(payload.texto)
        used = cached.resultado_unificado.modelos_utilizados
        response = AnalysisResponse(
            resultados={
                name: cached.resultados.get(name) or ModelResult(
                    modelo=name, estado="no_disponible",
                    error=f"{MODEL_NAMES[name]} no está desplegado en este momento.",
                )
                for name in ("bilstm", "mbert")
            },
            resultado_unificado=cached.resultado_unificado,
            comparacion=cached.comparacion,
            nota=ANALYSIS_NOTE,
        )
        return AnalysisOutcome(
            response=response, text=cached.text, truncated=cached.truncated,
            original_text=text[:MAX_ORIGINAL_CHARS],
            fragments=clean_fragments(payload.fragmentos, text),
            model_texts={k: v for k, v in cached.model_texts.items() if k in used},
            cache_key=self.cache_key(payload), desde_cache=True, cache_de=cached.id,
        )

    def _bilstm_prefix(self, text: str) -> tuple[str, bool]:
        matches = list(islice(TOKEN_PATTERN.finditer(text), self.predictor.max_len + 1))
        truncated = len(matches) > self.predictor.max_len
        if truncated:
            text = text[: matches[self.predictor.max_len - 1].end()].rstrip()
        return text, truncated

    def analyze(self, payload: AnalysisRequest) -> AnalysisOutcome:
        text = clean_news_text(payload.texto)
        if not text:
            raise InvalidAnalysisInput(
                "texto_vacio",
                "El texto de la noticia está vacío.",
                "Envía el cuerpo de la noticia en el campo 'texto'.",
            )

        # Cada modelo lee hasta su propio límite (BiLSTM 192 palabras, mBERT 256 subpalabras).
        # Los dos recortes son prefijos del mismo texto: se guarda y se envía el más largo y
        # cada predictor recorta dentro de él lo que le corresponde. Sin BiLSTM desplegado,
        # el texto es el recorte de BETO.
        # Los modelos leen el texto con la limpieza compartida con el entrenamiento; el texto
        # original, los fragmentos y la caché siguen usando `text`.
        model_source = clean_for_models(text)
        model_texts: dict[str, str] = {}
        if self.predictor is not None:
            model_input, truncated = self._bilstm_prefix(model_source)
            model_texts["bilstm"] = model_input
        else:
            model_input, truncated = model_source, None
        mbert_predictor = self.mbert_predictor
        mbert_prepare_failed = False
        mbert_token_count = None
        if self.mbert_text_policy is not None:
            try:
                mbert_input, mbert_truncated, mbert_token_count = self.mbert_text_policy.prepare(
                    model_source
                )
                model_texts["mbert"] = mbert_input
                if self.predictor is None:
                    model_input, truncated = mbert_input, mbert_truncated
                else:
                    if len(mbert_input) > len(model_input):
                        model_input = mbert_input
                    truncated = truncated and mbert_truncated
            except Exception:
                logger.exception("Falló la tokenización mBERT")
                mbert_token_count = None
                mbert_predictor = None
                mbert_prepare_failed = True
        truncated = bool(truncated)
        # El mínimo de palabras se cuenta siempre con el tokenizador del BiLSTM (una función
        # pura, sin pesos): la regla es la misma aunque el BiLSTM esté retirado.
        tokenize = self.predictor.tokenize if self.predictor is not None else word_tokenize
        token_count = len(tokenize(model_input))
        if token_count == 0:
            raise InvalidAnalysisInput(
                "texto_ilegible",
                "El texto no contiene palabras que el modelo pueda leer.",
                "Envía texto con palabras; no solo símbolos o espacios.",
            )
        if token_count < MIN_INPUT_TOKENS:
            raise InvalidAnalysisInput(
                "texto_insuficiente",
                f"El texto debe tener al menos {MIN_INPUT_TOKENS} tokens; recibí {token_count}.",
                f"Añade contexto hasta llegar a {MIN_INPUT_TOKENS} palabras tokenizables.",
            )
        if mbert_predictor is not None and mbert_token_count is not None and mbert_token_count < MIN_INPUT_TOKENS:
            raise InvalidAnalysisInput(
                "texto_insuficiente_mbert",
                f"mBERT debe recibir al menos {MIN_INPUT_TOKENS} tokens; recibió {mbert_token_count}.",
                "Añade contexto al texto para ambos modelos.",
            )
        results: dict[str, ModelResult] = {}
        for name, predictor in (
            ("bilstm", self.predictor),
            ("mbert", mbert_predictor),
        ):
            if name == "mbert" and mbert_prepare_failed:
                results[name] = ModelResult(
                    modelo=name,
                    estado="fallo",
                    error="Falló la preparación de mBERT; puedes volver a intentarlo.",
                )
                continue
            if predictor is None:
                results[name] = ModelResult(
                    modelo=name,
                    estado="no_disponible",
                    error=(
                        "mBERT no está disponible en este inicio del backend."
                        if name == "mbert"
                        else f"{MODEL_NAMES[name]} no está desplegado en este momento."
                    ),
                )
                continue
            try:
                prediction = predictor.predict(model_input)
                model_result = ModelResult(
                    **{**prediction, "modelo": name, "estado": "ok"}
                )
                if (
                    not model_result.version
                    or model_result.clase is None
                    or model_result.probabilidad_falsa is None
                    or model_result.tokens_leidos is None
                    or model_result.tokens_leidos <= 0
                ):
                    raise ValueError("Predicción incompleta")
                results[name] = model_result
            except Exception:
                logger.exception("Falló la inferencia del modelo %s", name)
                results[name] = ModelResult(
                    modelo=name,
                    estado="fallo",
                    error=f"Falló la inferencia {name}; puedes volver a intentarlo.",
                )

        successful = [
            result for result in results.values()
            if result.estado == "ok" and result.probabilidad_falsa is not None
        ]
        if not successful:
            raise ModelUnavailableError(
                "Ningún modelo produjo una predicción; puedes volver a intentar el análisis."
            )
        comparison = "no_disponible"
        if len(successful) == 2:
            comparison = (
                "coinciden"
                if successful[0].clase == successful[1].clase
                else "discrepan"
            )
        # Cada modelo ya devuelve su probabilidad calibrada; se combinan sus logits
        # (docs/mejora_modelos/04_CALIBRACION_CONJUNTA.md).
        probability, used_weights = self.combination.combine(
            {result.modelo: result.probabilidad_falsa for result in successful}
        )
        weights = AppliedWeights(
            bilstm=used_weights.get("bilstm", 0.0),
            mbert=used_weights.get("mbert", 0.0),
        )
        probability = min(1.0, max(0.0, probability))
        response = AnalysisResponse(
            resultados=results,
            resultado_unificado=UnifiedResult(
                probabilidad_falsa=probability,
                modelos_utilizados=[result.modelo for result in successful],
                pesos_aplicados=weights,
                version_combinacion=self.combination.version,
            ),
            comparacion=comparison,
            nota=ANALYSIS_NOTE,
        )
        # Solo se reutiliza un resultado completo: todos los modelos desplegados respondieron.
        deployed = [
            name for name, predictor in (("bilstm", self.predictor), ("mbert", self.mbert_predictor))
            if predictor is not None
        ]
        complete = all(results[name].estado == "ok" for name in deployed)
        cache_key = self.cache_key(payload) if complete else None
        return AnalysisOutcome(
            response=response, text=model_input, truncated=truncated,
            original_text=text[:MAX_ORIGINAL_CHARS],
            fragments=clean_fragments(payload.fragmentos, text),
            model_texts={
                name: value for name, value in model_texts.items()
                if results[name].estado == "ok"
            },
            cache_key=cache_key,
        )
