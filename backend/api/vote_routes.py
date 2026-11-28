"""«¿Estás de acuerdo?»: la persona (también un invitado) vota un análisis público."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException

from backend.api.dependencies import bearer_token, identity_service, service_repository
from backend.repositories.supabase import SupabaseRepository
from backend.schemas.votes import VoteRequest, VoteResponse
from backend.services.identity import IdentityService


router = APIRouter()

NOT_FOUND = "Análisis no encontrado."


def _visible(repository: SupabaseRepository, analysis_id: UUID) -> None:
    # Se vota lo que la web pública muestra; un caso oculto o inexistente es un 404.
    if not repository.is_votable(analysis_id):
        raise HTTPException(status_code=404, detail=NOT_FOUND)


@router.get("/analisis/{analysis_id}/voto", response_model=VoteResponse)
def get_my_vote(
    analysis_id: UUID,
    token: str = Depends(bearer_token),
    identity: IdentityService = Depends(identity_service),
    repository: SupabaseRepository = Depends(service_repository),
) -> VoteResponse:
    """Lo que votó quien pregunta (nunca el voto de otra persona)."""
    user = identity.verify_user(token)
    _visible(repository, analysis_id)
    return VoteResponse(de_acuerdo=repository.get_vote(analysis_id, UUID(user.id)))


@router.put("/analisis/{analysis_id}/voto", response_model=VoteResponse)
def put_my_vote(
    analysis_id: UUID,
    payload: VoteRequest,
    token: str = Depends(bearer_token),
    identity: IdentityService = Depends(identity_service),
    repository: SupabaseRepository = Depends(service_repository),
) -> VoteResponse:
    """Vota o cambia el voto: una sola respuesta por persona y análisis."""
    user = identity.verify_user(token)
    _visible(repository, analysis_id)
    repository.save_vote(analysis_id, UUID(user.id), payload.de_acuerdo)
    return VoteResponse(de_acuerdo=payload.de_acuerdo)
