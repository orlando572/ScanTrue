"""Avisos de comprobación y suscripciones de push (issue #20). Solo cuentas, no invitados."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response

from backend.api.dependencies import bearer_token, identity_service, push_settings, service_repository
from backend.repositories.supabase import SupabaseRepository
from backend.schemas.avisos import (
    NoticePage,
    NoticePreferences,
    PushEndpointIn,
    PushKey,
    PushSubscriptionIn,
    UnreadCount,
)
from backend.services.identity import IdentityService

router = APIRouter(prefix="/avisos")


def account_user(
    token: str = Depends(bearer_token),
    identity: IdentityService = Depends(identity_service),
):
    """Sesión de una cuenta con correo; los invitados no reciben avisos."""
    user = identity.verify_user(token)
    if getattr(user, "is_anonymous", False):
        raise HTTPException(
            status_code=403,
            detail={
                "codigo": "avisos_requieren_cuenta",
                "mensaje": "Los avisos son para cuentas registradas, no para invitados.",
            },
        )
    return user


@router.get("", response_model=NoticePage)
def list_notices(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user=Depends(account_user),
    repository: SupabaseRepository = Depends(service_repository),
) -> NoticePage:
    user_id = UUID(str(user.id))
    items, more = repository.list_notices(user_id, limit, offset)
    return NoticePage(elementos=items, no_leidos=repository.unread_notices(user_id), hay_mas=more)


@router.get("/no-leidos", response_model=UnreadCount)
def unread(
    user=Depends(account_user),
    repository: SupabaseRepository = Depends(service_repository),
) -> UnreadCount:
    return UnreadCount(no_leidos=repository.unread_notices(UUID(str(user.id))))


@router.post("/leidos", response_model=UnreadCount)
def mark_all_read(
    user=Depends(account_user),
    repository: SupabaseRepository = Depends(service_repository),
) -> UnreadCount:
    repository.mark_all_notices_read(UUID(str(user.id)))
    return UnreadCount(no_leidos=0)


@router.get("/preferencias", response_model=NoticePreferences)
def get_preferences(
    user=Depends(account_user),
    repository: SupabaseRepository = Depends(service_repository),
) -> NoticePreferences:
    return NoticePreferences(activos=repository.notices_enabled(UUID(str(user.id))))


@router.put("/preferencias", response_model=NoticePreferences)
def put_preferences(
    payload: NoticePreferences,
    user=Depends(account_user),
    repository: SupabaseRepository = Depends(service_repository),
) -> NoticePreferences:
    repository.set_notices_enabled(UUID(str(user.id)), payload.activos)
    return NoticePreferences(activos=payload.activos)


@router.get("/push/clave", response_model=PushKey)
def push_key(user=Depends(account_user), settings=Depends(push_settings)) -> PushKey:
    """Clave pública VAPID; null si el servidor no tiene llaves (sin push)."""
    return PushKey(clave_publica=settings.public_key if settings else None)


@router.put("/push/suscripcion", status_code=204)
def save_subscription(
    payload: PushSubscriptionIn,
    user=Depends(account_user),
    repository: SupabaseRepository = Depends(service_repository),
) -> Response:
    repository.save_push_subscription(
        UUID(str(user.id)), payload.endpoint, payload.keys.p256dh, payload.keys.auth
    )
    return Response(status_code=204)


@router.delete("/push/suscripcion", status_code=204)
def delete_subscription(
    payload: PushEndpointIn,
    user=Depends(account_user),
    repository: SupabaseRepository = Depends(service_repository),
) -> Response:
    repository.delete_push_subscription(UUID(str(user.id)), payload.endpoint)
    return Response(status_code=204)


@router.post("/{notice_id}/leido", response_model=UnreadCount)
def mark_read(
    notice_id: UUID,
    user=Depends(account_user),
    repository: SupabaseRepository = Depends(service_repository),
) -> UnreadCount:
    """Idempotente: marcar un aviso ya leído (o ajeno) no cambia nada."""
    user_id = UUID(str(user.id))
    repository.mark_notice_read(user_id, notice_id)
    return UnreadCount(no_leidos=repository.unread_notices(user_id))
