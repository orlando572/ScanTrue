"""Análisis autenticado y estado de los servicios."""

from hashlib import sha256
import logging
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request

from backend.api.dependencies import bearer_token, history_repository, identity_service
from backend.repositories.supabase import SupabaseRepository
from backend.schemas.analysis import AnalysisRequest
from backend.schemas.history import CreatedAnalysis
from backend.services.analysis import (
    AnalysisService,
    InvalidAnalysisInput,
    ModelUnavailableError,
)
from backend.services.identity import IdentityService
from backend.services.verification.worker import enqueue_new_analysis

router = APIRouter()
logger = logging.getLogger(__name__)


def _deployed(request: Request) -> dict[str, str | None]:
    manager = getattr(request.app.state, "model_versions", None)
    if manager is None:
        return {"bilstm": None, "mbert": None}
    return {tipo: manager.state.deployed.get(tipo) if tipo in manager.loaded else None
            for tipo in ("bilstm", "mbert")}


@router.get("/salud")
def health(request: Request) -> dict:
    service = getattr(request.app.state, "analysis_service", None)
    identity = getattr(request.app.state, "identity_service", None)
    blockchain = getattr(request.app.state, "blockchain_client", None)
    available = service is not None
    probe = getattr(request.app.state, "llm_probe", None)
    llm = probe.status() if probe is not None else None
    chain_available = False
    if blockchain is not None:
        try:
            blockchain.check_ready()
            chain_available = True
        except Exception:
            pass
    return {
        "estado": (
            "ok"
            if available and identity is not None and identity.settings.secret_key
            and chain_available
            else "degradado"
        ),
        "modelos": {
            "bilstm": available and service.predictor is not None,
            "mbert": available and service.mbert_predictor is not None,
        },
        "supabase_configurado": identity is not None,
        "transferencia_configurada": bool(
            identity and identity.settings.secret_key
        ),
        "blockchain": {"configurada": blockchain is not None, "conectada": chain_available},
        # LLM de la verificación web (incremento 2): un LLM caído no degrada el análisis rápido.
        "llm": {
            "configurado": llm.configurado if llm else False,
            "disponible": llm.disponible if llm else False,
        },
        # Modelo desplegado de cada tipo (panel /admin/modelos); la extensión no lo usa.
        "desplegados": _deployed(request),
    }


def _cached_outcome(service, repository, payload: AnalysisRequest):
    """Resultado de un análisis previo del mismo texto con los mismos modelos activos, o None.

    Un fallo de la caché nunca impide analizar: se sigue con los modelos.
    """
    cache_key = getattr(service, "cache_key", None)
    find = getattr(repository, "find_cached_analysis", None)
    if cache_key is None or find is None:
        return None
    try:
        key = cache_key(payload)
        cached = find(*key) if key else None
        return service.outcome_from_cache(payload, cached) if cached else None
    except Exception:
        logger.warning("No se pudo consultar la caché de análisis", exc_info=True)
        return None


@router.post("/analisis", response_model=CreatedAnalysis)
def analyze(
    payload: AnalysisRequest,
    request: Request,
    token: str = Depends(bearer_token),
    identity: IdentityService = Depends(identity_service),
    repository: SupabaseRepository = Depends(history_repository),
    *,
    background_tasks: BackgroundTasks = None,
) -> CreatedAnalysis:
    service: AnalysisService | None = getattr(
        request.app.state, "analysis_service", None
    )
    if service is None:
        raise HTTPException(
            status_code=503,
            detail={
                "codigo": "modelo_no_disponible",
                "mensaje": "No hay modelos disponibles para analizar el texto.",
                "reintentar": True,
            },
        )
    user = identity.verify_user(token)
    try:
        outcome = _cached_outcome(service, repository, payload) or service.analyze(payload)
    except InvalidAnalysisInput as error:
        raise HTTPException(
            status_code=422,
            detail={
                "codigo": error.code,
                "mensaje": str(error),
                "como_corregir": error.suggestion,
            },
        ) from error
    except ModelUnavailableError as error:
        raise HTTPException(
            status_code=503,
            detail={
                "codigo": "fallo_inferencia",
                "mensaje": str(error),
                "reintentar": True,
            },
        ) from error
    analysis_id = repository.create_analysis(
        user_id=UUID(user.id),
        url=(payload.url or "").strip() or None,
        text=outcome.text,
        text_hash=sha256(outcome.text.encode("utf-8")).hexdigest(),
        response=outcome.response,
        original_text=outcome.original_text,
        fragments=outcome.fragments,
        truncated=outcome.truncated,
        model_texts=outcome.model_texts,
        cache_key=outcome.cache_key,
        cache_de=outcome.cache_de,
    )
    # La verificación web va aparte: se encola después de responder, así nunca retrasa ni
    # hace fallar la respuesta rápida. Lo que no se encole lo recoge el barrido del trabajador.
    enqueue = (
        enqueue_new_analysis,
        repository,
        getattr(request.app.state, "verification_settings", None),
        analysis_id,
        getattr(request.app.state, "llm_config", None),
    )
    if background_tasks is not None:
        background_tasks.add_task(*enqueue)
    else:  # llamada directa, sin servidor (pruebas)
        enqueue[0](*enqueue[1:])
    return CreatedAnalysis(
        **outcome.response.model_dump(), id=analysis_id,
        texto_recortado=outcome.truncated, desde_cache=outcome.desde_cache,
    )
