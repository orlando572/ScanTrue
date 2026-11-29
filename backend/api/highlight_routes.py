"""Palabras resaltadas de un análisis: se piden aparte para no frenar el análisis normal."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request

from backend.api.dependencies import bearer_token, identity_service, service_repository
from backend.repositories.supabase import SupabaseRepository
from backend.schemas.highlight import HighlightResponse, HighlightedWord
from backend.services.analysis import InvalidAnalysisInput, ModelUnavailableError
from backend.services.highlight import Highlighter
from backend.services.identity import IdentityService

router = APIRouter()

NOT_FOUND = "Análisis no encontrado."


def _highlighter(request: Request) -> Highlighter:
    highlighter = getattr(request.app.state, "highlighter", None)
    if highlighter is None:
        highlighter = request.app.state.highlighter = Highlighter()
    return highlighter


@router.get("/analisis/{analysis_id}/resaltado", response_model=HighlightResponse)
def get_highlight(
    analysis_id: UUID,
    request: Request,
    token: str = Depends(bearer_token),
    identity: IdentityService = Depends(identity_service),
    repository: SupabaseRepository = Depends(service_repository),
) -> HighlightResponse:
    """Cuánto empuja cada palabra del texto hacia «falso» o «verdadero» (oclusión, con GPU ~1 s)."""
    service = getattr(request.app.state, "analysis_service", None)
    if service is None:
        raise HTTPException(
            status_code=503,
            detail={
                "codigo": "modelo_no_disponible",
                "mensaje": "No hay modelos disponibles para resaltar el texto.",
                "reintentar": True,
            },
        )
    identity.verify_user(token)
    # Solo lo que la web pública muestra: un caso oculto o inexistente es un 404.
    analysis = repository.get_public_analysis(analysis_id)
    text = (analysis.texto_original or analysis.texto) if analysis else None
    if not text:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    try:
        result = _highlighter(request).compute(service, text)
    except InvalidAnalysisInput as error:
        raise HTTPException(
            status_code=422,
            detail={"codigo": error.code, "mensaje": str(error), "como_corregir": error.suggestion},
        ) from error
    except ModelUnavailableError as error:
        raise HTTPException(
            status_code=503,
            detail={"codigo": "fallo_inferencia", "mensaje": str(error), "reintentar": True},
        ) from error
    return HighlightResponse(
        texto=result.texto,
        palabras=[HighlightedWord(inicio=w.inicio, fin=w.fin, peso=w.peso) for w in result.palabras],
        leido_hasta=result.leido_hasta,
        modelos=result.modelos,
        version_combinacion=result.version_combinacion,
        escala=result.escala,
        segundos=result.segundos,
    )
