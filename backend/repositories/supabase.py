"""Acceso a PostgREST usando el JWT de cada usuario para respetar RLS."""

from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import logging
import re
from uuid import UUID

import httpx

from backend.core.config import SupabaseSettings
from backend.repositories.filters import (
    REVIEW_DECISIONS,
    VERIFICATION_CONCLUSIONS,
    VERIFICATION_STATES,
    AnalysisFilters,
    Params,
    embed,
    filter_params,
    preview,
    public_url,
)
from backend.schemas.admin import (
    AdminCase,
    AdminCaseDetail,
    AdminCasePage,
    AdminSummary,
    DatasetDetail,
    DatasetItem,
    DatasetVersion,
    Review,
    VerificationTracking,
)
from backend.schemas.analysis import AnalysisResponse, CachedAnalysis, ModelResult, UnifiedResult
from backend.schemas.avisos import Notice
from backend.schemas.comprobacion import Comprobacion
from backend.schemas.history import HistoryListRecord, HistoryRecord
from backend.schemas.public import (
    PublicAnalysis,
    PublicAnalysisDetail,
    PublicAnalysisPage,
    PublicModelOutput,
    PublicRefuted,
    PublicRefutedPage,
    PublicSummary,
    WebVerification,
)
from backend.schemas.votes import VoteCounts
from backend.services.comprobacion import REVIEW_FIELDS, VERIFICATION_FIELDS, build_comprobacion


SELECT_HISTORY_BASE = (
    "id,fecha,url,hash_texto,resultado_unificado,comparacion,estado_blockchain,"
    "hash_transaccion,resultados_modelo(modelo,version,clase,"
    "probabilidad_falsa,tokens_leidos)"
)
SELECT_HISTORY_WITH_TEXT = "texto," + SELECT_HISTORY_BASE

# La web nunca pide usuario_id ni datos de la cuenta.
WEB_COLUMNS = (
    "id,fecha,url,texto,texto_original,fragmentos,texto_recortado,hash_texto,"
    "resultado_unificado,comparacion,estado_blockchain,hash_transaccion,oculto,"
    "resultados_modelo(modelo,version,clase,probabilidad_falsa,tokens_leidos,texto_modelo)"
)
VERIFICATION_COLUMNS = "estado,conclusion,resumen,afirmaciones,fuentes,modelo_llm,actualizado_en"
# Solo el panel ve intentos, causa de la falla y tiempos de la verificación.
TRACKING_COLUMNS = (
    "intentos", "ultimo_error", "proximo_intento", "copiada_de", "iniciado_en", "terminado_en",
    "version_prompts",
)
ADMIN_VERIFICATION_COLUMNS = f"{VERIFICATION_COLUMNS},{','.join(TRACKING_COLUMNS)}"
# Casos completados que entran en la duración media (los últimos, sin copias de otro análisis).
DURATION_SAMPLE = 200
REVIEW_COLUMNS = "decision,etiqueta_final,nota,evidencia,grupo_evento,fecha"
# Votos «¿Estás de acuerdo?»: contadores de `analisis` (migración 015); solo los lee el panel.
VOTE_COLUMNS = "votos_total,votos_en_contra"
# Configuración del LLM (migración 016): nunca se pide la clave cifrada salvo para usarla.
LLM_PROVIDER_COLUMNS = (
    "id,nombre,base_url,modelo,tiene_clave,clave_ultimos4,cuerpo_extra,activo,creado_en,actualizado_en"
)
LLM_PARAM_COLUMNS = "max_tokens,timeout_segundos,verificacion_activa,actualizado_en"
# Estado «Comprobada» (issue #20): verificación y revisión de un análisis, en una sola consulta.
COMPROBACION_SELECT = (
    f"verificaciones_web({VERIFICATION_FIELDS}),revisiones({REVIEW_FIELDS})"
)
NOTICE_PREVIEW_LENGTH = 160
# En las listas los fragmentos van abreviados; el detalle los devuelve completos.
LIST_FRAGMENT_LENGTH = 700
LIST_FRAGMENT_COUNT = 6
# Mismo patrón de palabra que el BiLSTM (TOKEN_PATTERN de bilstm/modelo.py).
WORD = re.compile(r"\b\w+\b")
# PostgREST devuelve como máximo 1000 filas por petición en Supabase.
PAGE_ROWS = 1000
# Ventana en la que se cuentan las consultas de un desmentido.
REFUTED_DAYS = 30


def web_select(filters: AnalysisFilters | None = None, *, admin: bool = False) -> str:
    """Columnas de la web; un filtro sobre una tabla hija exige que la fila exista."""
    verification = filters is not None and filters.verificacion in (
        *VERIFICATION_CONCLUSIONS, *VERIFICATION_STATES
    )
    columns = ADMIN_VERIFICATION_COLUMNS if admin else VERIFICATION_COLUMNS
    parts = [WEB_COLUMNS, embed("verificaciones_web", columns, required=verification)]
    if admin:
        review = filters is not None and filters.revision in (*REVIEW_DECISIONS, "revisado")
        parts.append(embed("revisiones", REVIEW_COLUMNS, required=review))
        parts.append(VOTE_COLUMNS)
    return ",".join(parts)


def _single(value):
    """PostgREST incrusta una relación 1:1 como objeto; por si acaso, admite lista."""
    if isinstance(value, list):
        return value[0] if value else None
    return value


logger = logging.getLogger(__name__)


class SupabaseDataError(RuntimeError):
    def __init__(self, status_code: int | None = None) -> None:
        super().__init__("No se pudo completar la operación en Supabase.")
        self.status_code = status_code


class SupabaseRepository:
    def __init__(self, settings: SupabaseSettings) -> None:
        self.settings = settings

    def _request(
        self,
        method: str,
        path: str,
        *,
        token: str | None = None,
        admin: bool = False,
        params: dict[str, str | int] | Params | None = None,
        body: dict | list | None = None,
        prefer: str | None = None,
    ):
        response = self._send(
            method, path, token=token, admin=admin, params=params, body=body, prefer=prefer
        )
        return response.json() if response.content else None

    def _request_page(self, path: str, params: Params) -> tuple[list[dict], int | None]:
        """GET con recuento exacto: devuelve las filas y el total del filtro."""
        response = self._send("GET", path, admin=True, params=params, prefer="count=exact")
        total = response.headers.get("content-range", "").rpartition("/")[2]
        return (response.json() if response.content else []), (
            int(total) if total.isdigit() else None
        )

    def _send(
        self,
        method: str,
        path: str,
        *,
        token: str | None = None,
        admin: bool = False,
        params: dict[str, str | int] | Params | None = None,
        body: dict | list | None = None,
        prefer: str | None = None,
    ) -> httpx.Response:
        key = self.settings.secret_key if admin else self.settings.publishable_key
        if not key:
            raise SupabaseDataError()
        headers = {"apikey": key}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        if prefer:
            headers["Prefer"] = prefer
        try:
            with httpx.Client(timeout=10.0) as client:
                response = client.request(
                    method,
                    f"{self.settings.url}/rest/v1/{path}",
                    headers=headers,
                    params=params,
                    json=body,
                )
            response.raise_for_status()
            return response
        except httpx.HTTPStatusError as error:
            raise SupabaseDataError(error.response.status_code) from error
        except httpx.RequestError as error:
            raise SupabaseDataError() from error

    def create_analysis(
        self,
        user_id: UUID,
        url: str | None,
        text: str,
        text_hash: str,
        response: AnalysisResponse,
        *,
        original_text: str | None = None,
        fragments: list[str] | None = None,
        truncated: bool = False,
        model_texts: dict[str, str] | None = None,
        cache_key: tuple[str, str] | None = None,
        cache_de: UUID | None = None,
    ) -> UUID:
        predictions = [
            {
                "modelo": result.modelo,
                "version": result.version,
                "clase": result.clase,
                "probabilidad_falsa": result.probabilidad_falsa,
                "tokens_leidos": result.tokens_leidos,
                "texto_modelo": (model_texts or {}).get(result.modelo),
            }
            for result in response.resultados.values()
            if result.estado == "ok"
        ]
        body = {
            "p_usuario_id": str(user_id),
            "p_url": url,
            "p_texto": text,
            "p_hash_texto": text_hash,
            "p_comparacion": response.comparacion,
            "p_resultados": predictions,
            "p_resultado_unificado": response.resultado_unificado.model_dump(),
        }
        body_fragments = {
            **body,
            "p_texto_original": original_text,
            "p_fragmentos": fragments,
            "p_texto_recortado": truncated,
        }
        try:
            if cache_key is not None or cache_de is not None:
                # Migración 011: guarda también la huella de la caché, en la misma transacción.
                try:
                    value = self._request(
                        "POST", "rpc/crear_analisis_con_huella", admin=True,
                        body={
                            **body_fragments,
                            "p_huella_entrada": cache_key[0] if cache_key else None,
                            "p_huella_modelos": cache_key[1] if cache_key else None,
                            "p_cache_de": str(cache_de) if cache_de else None,
                        },
                    )
                    return UUID(value)
                except SupabaseDataError as error:
                    # Sin la migración 011 se guarda como antes (sin caché).
                    if error.status_code != 404:
                        raise
            value = self._request(
                "POST", "rpc/crear_analisis_con_fragmentos", admin=True, body=body_fragments,
            )
        except SupabaseDataError as error:
            # Sin la migración 007 la función no existe: se guarda como antes.
            if error.status_code != 404:
                raise
            value = self._request(
                "POST", "rpc/crear_analisis_texto_unico", admin=True, body=body
            )
        return UUID(value)

    def find_cached_analysis(self, entry_hash: str, models_hash: str) -> CachedAnalysis | None:
        """Análisis más reciente con la misma huella de texto y de modelos activos (migración 011).

        Sin la migración (columnas inexistentes) no hay caché y devuelve None.
        """
        try:
            rows = self._request(
                "GET", "analisis", admin=True,
                params={
                    "select": "id,texto,texto_recortado,comparacion,resultado_unificado,"
                              "resultados_modelo(modelo,version,clase,probabilidad_falsa,"
                              "tokens_leidos,texto_modelo)",
                    "huella_entrada": f"eq.{entry_hash}",
                    "huella_modelos": f"eq.{models_hash}",
                    "order": "fecha.desc,id.desc",
                    "limit": 1,
                },
            )
        except SupabaseDataError as error:
            if error.status_code in (400, 404):
                return None
            raise
        if not rows:
            return None
        row = rows[0]
        results, model_texts = {}, {}
        for item in row.get("resultados_modelo") or []:
            texto_modelo = item.pop("texto_modelo", None)
            results[item["modelo"]] = ModelResult(**item, estado="ok")
            if texto_modelo:
                model_texts[item["modelo"]] = texto_modelo
        return CachedAnalysis(
            id=UUID(row["id"]), text=row["texto"], truncated=bool(row.get("texto_recortado")),
            comparacion=row["comparacion"], resultados=results,
            resultado_unificado=UnifiedResult(**row["resultado_unificado"]),
            model_texts=model_texts,
        )

    @staticmethod
    def _record(value: dict) -> HistoryRecord:
        results = {
            item["modelo"]: ModelResult(**item, estado="ok")
            for item in value.pop("resultados_modelo", [])
        }
        value.setdefault("texto", None)
        return HistoryRecord(**value, resultados=results)

    def list_analysis(
        self, token: str, user_id: UUID, limit: int, offset: int
    ) -> list[HistoryListRecord]:
        rows = self._request(
            "GET",
            "analisis",
            token=token,
            params={
                "select": SELECT_HISTORY_WITH_TEXT,
                "usuario_id": f"eq.{user_id}",
                "order": "fecha.desc,id.desc",
                "limit": limit,
                "offset": offset,
            },
        )
        records: list[HistoryListRecord] = []
        for row in rows:
            record = self._record(row)
            preview = " ".join(record.texto.split()) if record.texto else None
            if preview and len(preview) > 160:
                preview = preview[:159].rstrip() + "…"
            records.append(
                HistoryListRecord(
                    **record.model_dump(exclude={"texto"}), vista_previa=preview
                )
            )
        return records

    def get_analysis(
        self, token: str, user_id: UUID, analysis_id: UUID
    ) -> HistoryRecord | None:
        rows = self._request(
            "GET",
            "analisis",
            token=token,
            params={
                "select": SELECT_HISTORY_WITH_TEXT,
                "usuario_id": f"eq.{user_id}",
                "id": f"eq.{analysis_id}",
                "limit": 1,
            },
        )
        return self._record(rows[0]) if rows else None

    def delete_analysis(
        self, token: str, user_id: UUID, analysis_id: UUID
    ) -> bool:
        rows = self._request(
            "DELETE",
            "analisis",
            token=token,
            params={"usuario_id": f"eq.{user_id}", "id": f"eq.{analysis_id}"},
            prefer="return=representation",
        )
        return bool(rows)

    def transfer_guest_history(self, guest_id: UUID, account_id: UUID) -> int:
        rows = self._request(
            "PATCH",
            "analisis",
            admin=True,
            params={"usuario_id": f"eq.{guest_id}", "select": "id"},
            body={"usuario_id": str(account_id)},
            prefer="return=representation",
        )
        return len(rows)

    def claim_blockchain_analysis(self) -> UUID | None:
        value = self._request(
            "POST", "rpc/reclamar_registro_blockchain", admin=True, body={}
        )
        return UUID(value) if value else None

    def get_blockchain_analysis(self, analysis_id: UUID) -> HistoryRecord | None:
        rows = self._request(
            "GET",
            "analisis",
            admin=True,
            params={"select": SELECT_HISTORY_BASE, "id": f"eq.{analysis_id}", "limit": 1},
        )
        return self._record(rows[0]) if rows else None

    def set_blockchain_state(
        self,
        analysis_id: UUID,
        *,
        state: str,
        transaction_hash: str | None,
        next_attempt: datetime,
        error: str | None = None,
    ) -> None:
        self._request(
            "PATCH",
            "analisis",
            admin=True,
            params={"id": f"eq.{analysis_id}"},
            body={
                "estado_blockchain": state,
                "hash_transaccion": transaction_hash,
                "proximo_intento_blockchain": next_attempt.isoformat(),
                "ultimo_error_blockchain": error,
            },
        )

    # ── Cola de verificación web (incremento 2; migración 009) ─────

    def analysis_text(self, analysis_id: UUID) -> str | None:
        """El texto del análisis (solo el backend con la clave de servicio); None si ya no existe."""
        rows = self._request(
            "GET", "analisis", admin=True,
            params={"select": "texto", "id": f"eq.{analysis_id}", "limit": 1},
        )
        return rows[0].get("texto") if rows else None

    def analysis_for_verification(self, analysis_id: UUID) -> tuple[str, str | None] | None:
        """(texto, URL de origen) del análisis, para verificarlo; None si ya no existe."""
        rows = self._request(
            "GET", "analisis", admin=True,
            params={"select": "texto,url", "id": f"eq.{analysis_id}", "limit": 1},
        )
        return (rows[0].get("texto") or "", rows[0].get("url")) if rows else None

    def enqueue_verification(self, analysis_id: UUID) -> bool:
        """Crea la fila `pendiente`; no hace nada si ya existe. True si la creó."""
        value = self._request(
            "POST", "rpc/encolar_verificacion", admin=True,
            body={"p_analisis_id": str(analysis_id)},
        )
        return bool(value)

    def enqueue_pending_verifications(self, since: datetime, limit: int = 100) -> int:
        """Encola los análisis sin fila posteriores a `since`; devuelve cuántos."""
        value = self._request(
            "POST", "rpc/encolar_verificaciones_pendientes", admin=True,
            body={"p_desde": since.isoformat(), "p_limite": limit},
        )
        return int(value or 0)

    def claim_verification(self, max_attempts: int, reservation_seconds: int) -> UUID | None:
        """Reserva el siguiente caso (discrepancias, nivel alto, antiguos) o devuelve None."""
        value = self._request(
            "POST", "rpc/reclamar_verificacion_web", admin=True,
            body={"p_max_intentos": max_attempts, "p_reserva_segundos": reservation_seconds},
        )
        return UUID(value) if value else None

    def copy_verification(self, analysis_id: UUID, prompt_version: str) -> bool:
        """Copia la verificación vigente de otro análisis con el mismo texto y la misma versión del prompt.

        Sin la migración 014 (la función con versión no existe) no se copia y la verificación sigue.
        """
        try:
            value = self._request(
                "POST", "rpc/copiar_verificacion_web", admin=True,
                body={"p_analisis_id": str(analysis_id), "p_version": prompt_version},
            )
        except SupabaseDataError as error:
            if error.status_code != 404:
                raise
            logger.warning("copiar_verificacion_web(uuid, text) no existe: ¿falta la migración 014? No se copia")
            return False
        return bool(value)

    def complete_verification(
        self,
        analysis_id: UUID,
        *,
        conclusion: str,
        summary: str | None,
        claims: list,
        sources: list,
        model: str | None,
        prompt_version: str | None,
    ) -> bool:
        """Guarda el resultado. False si el caso ya no estaba en proceso."""
        value = self._request(
            "POST", "rpc/completar_verificacion_web", admin=True,
            body={
                "p_analisis_id": str(analysis_id),
                "p_conclusion": conclusion,
                "p_resumen": summary,
                "p_afirmaciones": claims,
                "p_fuentes": sources,
                "p_modelo_llm": model,
                "p_version_prompts": prompt_version,
            },
        )
        return bool(value)

    def fail_verification(
        self,
        analysis_id: UUID,
        error: str,
        *,
        max_attempts: int,
        waits: Sequence[int],
    ) -> str | None:
        """Vuelve a la cola con espera creciente o la deja `fallida`; devuelve el estado nuevo."""
        value = self._request(
            "POST", "rpc/fallar_verificacion_web", admin=True,
            body={
                "p_analisis_id": str(analysis_id),
                "p_error": error,
                "p_max_intentos": max_attempts,
                "p_esperas": list(waits),
            },
        )
        return value if isinstance(value, str) else None

    def verification_stats(self) -> dict:
        """Casos por estado de la cola y duración media (segundos) de los últimos completados.

        Son cinco consultas a PostgREST que no dependen unas de otras: se hacen a la vez para que el
        panel (que las pide cada 10 s) no espere la suma de todas.
        """
        states = ("pendiente", "en_proceso", "fallida", "completada")

        def count(state: str) -> int:
            _, total = self._request_page(
                "verificaciones_web",
                [("select", "analisis_id"), ("estado", f"eq.{state}"), ("limit", 1)],
            )
            return total or 0

        def durations() -> list[dict]:
            # Sin las copias de otro análisis: ellas no pasaron por el trabajo de verificar.
            return self._request(
                "GET", "verificaciones_web", admin=True,
                params=[
                    ("select", "iniciado_en,terminado_en"),
                    ("estado", "eq.completada"),
                    ("copiada_de", "is.null"),
                    ("iniciado_en", "not.is.null"),
                    ("terminado_en", "not.is.null"),
                    ("order", "terminado_en.desc"),
                    ("limit", DURATION_SAMPLE),
                ],
            ) or []

        with ThreadPoolExecutor(max_workers=len(states) + 1) as pool:
            counts = {state: pool.submit(count, state) for state in states}
            rows = pool.submit(durations)
            counts = {state: future.result() for state, future in counts.items()}
            rows = rows.result()
        seconds = [
            (datetime.fromisoformat(row["terminado_en"]) - datetime.fromisoformat(row["iniciado_en"])).total_seconds()
            for row in rows
        ]
        seconds = [value for value in seconds if value > 0]
        return {**counts, "duracion_media_segundos": round(sum(seconds) / len(seconds), 1) if seconds else None}

    def retry_verification(self, analysis_id: UUID) -> str:
        """Devuelve una verificación fallida (o en espera) a la cola para que se intente ya.

        Responde `sin_verificacion` si el caso no tiene fila, `reintentada` si la devolvió a la
        cola, o el estado actual si no se puede (`en_proceso` o `completada`).
        """
        rows = self._request(
            "GET", "verificaciones_web", admin=True,
            params={"select": "estado", "analisis_id": f"eq.{analysis_id}", "limit": 1},
        )
        if not rows:
            return "sin_verificacion"
        now = datetime.now(timezone.utc).isoformat()
        # El filtro por estado hace atómico el cambio: si el trabajador la reservó entretanto, no se toca.
        body = {"fallida": {"estado": "pendiente", "intentos": 0, "ultimo_error": None,
                            "iniciado_en": None, "terminado_en": None},
                "pendiente": {}}.get(rows[0]["estado"])
        if body is None:
            return rows[0]["estado"]
        changed = self._request(
            "PATCH", "verificaciones_web", admin=True,
            params={"analisis_id": f"eq.{analysis_id}", "estado": f"eq.{rows[0]['estado']}", "select": "analisis_id"},
            body={**body, "proximo_intento": now, "actualizado_en": now},
            prefer="return=representation",
        )
        return "reintentada" if changed else "en_proceso"

    # ── Base de afirmaciones ya verificadas (incremento 2; migración 010) ──

    def find_verified_claims(
        self, claim_hash: str, normalized: str, threshold: float | None, limit: int = 5
    ) -> list[dict]:
        """Exacta por hash o, si `threshold` no es None, hasta `limit` parecidas; solo vigentes.

        Sin umbral se envía 2,0: ninguna similitud lo alcanza (la máxima es 1), así que la base
        devuelve solo la coincidencia exacta. Un null no serviría: la función lo trataría como 0,3.
        """
        value = self._request(
            "POST", "rpc/buscar_afirmacion_verificada", admin=True,
            body={
                "p_hash_texto": claim_hash,
                "p_texto_normalizado": normalized,
                "p_umbral": 2.0 if threshold is None else threshold,
                "p_limite": limit,
            },
        )
        return value or []

    def save_verified_claim(
        self,
        *,
        text: str,
        normalized: str,
        claim_hash: str,
        verdict: str,
        sources: list,
        model: str | None,
        prompt_version: str | None,
        analysis_id: UUID | None,
    ) -> UUID:
        value = self._request(
            "POST", "rpc/guardar_afirmacion_verificada", admin=True,
            body={
                "p_texto": text,
                "p_texto_normalizado": normalized,
                "p_hash_texto": claim_hash,
                "p_veredicto": verdict,
                "p_fuentes": sources,
                "p_modelo_llm": model,
                "p_version_prompts": prompt_version,
                "p_analisis_origen": str(analysis_id) if analysis_id else None,
            },
        )
        return UUID(value)

    # ── Estado «Comprobada» y avisos (issue #20; migración 017) ──────

    def comprobaciones(self, analysis_ids: Sequence[UUID | str]) -> dict[str, Comprobacion]:
        """Estado de la comprobación de cada análisis, con UNA consulta (clave de servicio).

        `verificaciones_web` y `revisiones` solo las lee service_role; por eso se piden aquí, siempre
        filtrando por los ids que ya devolvió la consulta del usuario.
        """
        ids = [str(item) for item in analysis_ids]
        if not ids:
            return {}
        rows = self._request(
            "GET", "analisis", admin=True,
            params={
                "select": f"id,{COMPROBACION_SELECT}",
                "id": f"in.({','.join(ids)})",
                "limit": len(ids),
            },
        ) or []
        return {
            str(row["id"]): build_comprobacion(row.get("verificaciones_web"), row.get("revisiones"))
            for row in rows
        }

    def _attach_comprobacion(self, rows: list[dict]) -> None:
        """Deja en cada fila `_comprobacion` (la web no incrusta las revisiones)."""
        states = self.comprobaciones([row["id"] for row in rows])
        for row in rows:
            row["_comprobacion"] = states.get(str(row["id"]))

    def verification_conclusion(self, analysis_id: UUID) -> str | None:
        """Conclusión de una verificación completada (para el aviso de una copia)."""
        rows = self._request(
            "GET", "verificaciones_web", admin=True,
            params={
                "select": "conclusion", "analisis_id": f"eq.{analysis_id}",
                "estado": "eq.completada", "limit": 1,
            },
        )
        return rows[0].get("conclusion") if rows else None

    def register_notice(self, analysis_id: UUID, kind: str, fingerprint: str) -> UUID | None:
        """Crea el aviso; None si ya existía, si el dueño es invitado o si tiene los avisos apagados."""
        value = self._request(
            "POST", "rpc/registrar_aviso", admin=True,
            body={"p_analisis_id": str(analysis_id), "p_tipo": kind, "p_huella": fingerprint},
        )
        return UUID(value) if value else None

    def notice_owner(self, notice_id: UUID) -> UUID | None:
        rows = self._request(
            "GET", "avisos", admin=True,
            params={"select": "usuario_id", "id": f"eq.{notice_id}", "limit": 1},
        )
        return UUID(rows[0]["usuario_id"]) if rows else None

    def unread_notices(self, user_id: UUID) -> int:
        _rows, total = self._request_page(
            "avisos",
            [("select", "id"), ("usuario_id", f"eq.{user_id}"), ("leido_en", "is.null"), ("limit", 1)],
        )
        return total or 0

    def list_notices(self, user_id: UUID, limit: int, offset: int) -> tuple[list[Notice], bool]:
        """Avisos de la persona, los más recientes primero, y si hay más después de esta página."""
        rows = self._request(
            "GET", "avisos", admin=True,
            params={
                "select": f"id,analisis_id,tipo,creado_en,leido_en,analisis(texto,{COMPROBACION_SELECT})",
                "usuario_id": f"eq.{user_id}",
                "order": "creado_en.desc,id.desc",
                "limit": limit + 1,
                "offset": offset,
            },
        ) or []
        notices = []
        for row in rows[:limit]:
            analysis = _single(row.get("analisis")) or {}
            notices.append(Notice(
                id=row["id"], analisis_id=row["analisis_id"], tipo=row["tipo"],
                creado_en=row["creado_en"], leido=row.get("leido_en") is not None,
                vista_previa=preview(analysis.get("texto"), NOTICE_PREVIEW_LENGTH),
                comprobacion=build_comprobacion(
                    analysis.get("verificaciones_web"), analysis.get("revisiones")
                ),
            ))
        return notices, len(rows) > limit

    def mark_notice_read(self, user_id: UUID, notice_id: UUID) -> None:
        self._request(
            "PATCH", "avisos", admin=True,
            params={"id": f"eq.{notice_id}", "usuario_id": f"eq.{user_id}", "leido_en": "is.null"},
            body={"leido_en": datetime.now(timezone.utc).isoformat()},
            prefer="return=minimal",
        )

    def mark_all_notices_read(self, user_id: UUID) -> None:
        self._request(
            "PATCH", "avisos", admin=True,
            params={"usuario_id": f"eq.{user_id}", "leido_en": "is.null"},
            body={"leido_en": datetime.now(timezone.utc).isoformat()},
            prefer="return=minimal",
        )

    def notices_enabled(self, user_id: UUID) -> bool:
        """Sin fila, los avisos están activos."""
        rows = self._request(
            "GET", "preferencias_avisos", admin=True,
            params={"select": "activos", "usuario_id": f"eq.{user_id}", "limit": 1},
        )
        return bool(rows[0]["activos"]) if rows else True

    def set_notices_enabled(self, user_id: UUID, enabled: bool) -> None:
        self._request(
            "POST", "preferencias_avisos", admin=True,
            params={"on_conflict": "usuario_id"},
            body={
                "usuario_id": str(user_id), "activos": enabled,
                "actualizado_en": datetime.now(timezone.utc).isoformat(),
            },
            prefer="resolution=merge-duplicates,return=minimal",
        )

    def save_push_subscription(self, user_id: UUID, endpoint: str, p256dh: str, auth: str) -> None:
        """Una suscripción por endpoint; si otra cuenta la tenía en el mismo navegador, pasa a esta."""
        self._request(
            "POST", "suscripciones_push", admin=True,
            params={"on_conflict": "endpoint"},
            body={"usuario_id": str(user_id), "endpoint": endpoint, "p256dh": p256dh, "auth": auth},
            prefer="resolution=merge-duplicates,return=minimal",
        )

    def delete_push_subscription(self, user_id: UUID, endpoint: str) -> None:
        self._request(
            "DELETE", "suscripciones_push", admin=True,
            params={"usuario_id": f"eq.{user_id}", "endpoint": f"eq.{endpoint}"},
            prefer="return=minimal",
        )

    def delete_push_subscription_by_endpoint(self, endpoint: str) -> None:
        self._request(
            "DELETE", "suscripciones_push", admin=True,
            params={"endpoint": f"eq.{endpoint}"}, prefer="return=minimal",
        )

    def list_push_subscriptions(self, user_id: UUID) -> list[dict]:
        return self._request(
            "GET", "suscripciones_push", admin=True,
            params={"select": "endpoint,p256dh,auth", "usuario_id": f"eq.{user_id}"},
        ) or []

    def touch_push_subscription(self, endpoint: str) -> None:
        self._request(
            "PATCH", "suscripciones_push", admin=True,
            params={"endpoint": f"eq.{endpoint}"},
            body={"ultimo_envio": datetime.now(timezone.utc).isoformat()},
            prefer="return=minimal",
        )

    # ── Web pública ─────────────────────────────────────────────────

    @staticmethod
    def _web_fields(row: dict, *, detail: bool) -> dict:
        """Campos comunes de la web a partir de una fila; nunca incluye usuario_id."""
        domain, url = public_url(row.get("url"))
        text = row.get("texto")
        original = row.get("texto_original")
        stored = row.get("fragmentos")
        fragments = [
            item.strip() for item in stored or [] if isinstance(item, str) and item.strip()
        ] or [value for value in [original or text] if value]
        total = len(fragments)
        if not detail:
            fragments = [
                preview(item, LIST_FRAGMENT_LENGTH) for item in fragments[:LIST_FRAGMENT_COUNT]
            ]
        try:
            unified = UnifiedResult(**row["resultado_unificado"])
        except Exception:  # Registros antiguos sin resultado unificado completo.
            unified = None
        verification = _single(row.get("verificaciones_web"))
        # La web y el historial traen el estado ya calculado (`comprobaciones`); el panel lo
        # saca de lo que incrustó (verificación y revisión).
        comprobacion = row.get("_comprobacion") or build_comprobacion(
            verification, row.get("revisiones")
        )
        fields = {
            "id": row["id"],
            "fecha": row["fecha"],
            "dominio": domain,
            "url": url,
            "fragmentos": fragments,
            "fragmentos_total": total,
            # Siempre las palabras enviadas (texto original); `texto` ya viene limpio o recortado.
            "palabras": len(WORD.findall(original or text or "")),
            "texto_recortado": bool(row.get("texto_recortado")),
            "probabilidad_falsa": unified.probabilidad_falsa if unified else None,
            "comparacion": row["comparacion"],
            "estado_blockchain": row["estado_blockchain"],
            "hash_transaccion": row.get("hash_transaccion"),
            "resultados": {
                item["modelo"]: PublicModelOutput(
                    modelo=item["modelo"],
                    version=item.get("version"),
                    clase=item["clase"],
                    probabilidad_falsa=item["probabilidad_falsa"],
                    tokens_leidos=item.get("tokens_leidos"),
                    texto_modelo=item.get("texto_modelo") if detail else None,
                )
                for item in row.get("resultados_modelo") or []
            },
            "resultado_unificado": unified,
            "verificacion_web": WebVerification(**verification) if verification else None,
            "comprobacion": comprobacion,
        }
        if detail:
            fields.update(hash_texto=row["hash_texto"], texto=text, texto_original=original)
        return fields

    @staticmethod
    def _admin_fields(row: dict) -> dict:
        unified = row.get("resultado_unificado") or {}
        probability = unified.get("probabilidad_falsa")
        review = _single(row.get("revisiones"))
        verification = _single(row.get("verificaciones_web"))
        return {
            "seguimiento_verificacion": (
                VerificationTracking(
                    **{k: verification[k] for k in TRACKING_COLUMNS if verification.get(k) is not None}
                )
                if verification else None
            ),
            "oculto": bool(row.get("oculto")),
            "votos_total": int(row.get("votos_total") or 0),
            "votos_en_contra": int(row.get("votos_en_contra") or 0),
            "etiqueta_modelo": (
                None if probability is None else "falsa" if probability >= 0.5 else "real"
            ),
            "revision": Review(**review) if review else None,
        }

    def list_public_analysis(
        self, filters: AnalysisFilters, limit: int, offset: int
    ) -> PublicAnalysisPage:
        params: Params = [
            ("select", web_select(filters)),
            ("oculto", "is.false"),
            *filter_params(filters),
            ("limit", limit),
            ("offset", offset),
        ]
        rows, total = self._request_page("analisis", params)
        self._attach_comprobacion(rows)
        return PublicAnalysisPage(
            elementos=[PublicAnalysis(**self._web_fields(row, detail=False)) for row in rows],
            total=total,
        )

    def list_refuted(self, limit: int, days: int = REFUTED_DAYS) -> PublicRefutedPage:
        """Noticias que un administrador confirmó como falsas, las más consultadas primero.

        El orden y el recuento los calcula `desmentidos_recientes` (migración 012); aquí solo se
        leen los casos visibles. Sin la migración no hay desmentidos y la lista queda vacía.
        """
        try:
            ranking = self._request(
                "POST", "rpc/desmentidos_recientes", admin=True,
                body={"p_limite": limit, "p_dias": days},
            ) or []
        except SupabaseDataError as error:
            if error.status_code == 404:
                return PublicRefutedPage(elementos=[])
            raise
        if not ranking:
            return PublicRefutedPage(elementos=[])
        rows = self._request(
            "GET", "analisis", admin=True,
            params=[
                ("select", web_select()),
                ("id", f"in.({','.join(str(item['analisis_id']) for item in ranking)})"),
                ("oculto", "is.false"),
                ("limit", len(ranking)),
            ],
        ) or []
        self._attach_comprobacion(rows)
        by_id = {str(row["id"]): row for row in rows}
        return PublicRefutedPage(elementos=[
            PublicRefuted(
                **self._web_fields(by_id[str(item["analisis_id"])], detail=False),
                consultas=item["consultas"],
            )
            for item in ranking if str(item["analisis_id"]) in by_id
        ])

    def get_public_analysis(self, analysis_id: UUID) -> PublicAnalysisDetail | None:
        rows = self._request(
            "GET",
            "analisis",
            admin=True,
            params=[
                ("select", web_select()),
                ("id", f"eq.{analysis_id}"),
                ("oculto", "is.false"),
                ("limit", 1),
            ],
        )
        if not rows:
            return None
        self._attach_comprobacion(rows)
        return PublicAnalysisDetail(**self._web_fields(rows[0], detail=True))

    def _summary(self, visible_only: bool) -> dict:
        return self._request(
            "POST", "rpc/resumen_plataforma", admin=True,
            body={"p_solo_visibles": visible_only},
        ) or {}

    def public_summary(self) -> PublicSummary:
        data = self._summary(True)
        return PublicSummary(**{key: data[key] for key in PublicSummary.model_fields if key in data})

    # ── Panel de administración: casos y revisión ───────────────────

    def admin_summary(self) -> AdminSummary:
        data = self._summary(False)
        days = [{**day, "dia": str(day["dia"])} for day in data.get("por_dia") or []]
        return AdminSummary(**{**data, "por_dia": days})

    def list_admin_cases(
        self, filters: AnalysisFilters, limit: int, offset: int
    ) -> AdminCasePage:
        params: Params = [
            ("select", web_select(filters, admin=True)),
            *filter_params(filters),
            ("limit", limit),
            ("offset", offset),
        ]
        rows, total = self._request_page("analisis", params)
        return AdminCasePage(
            elementos=[
                AdminCase(**self._web_fields(row, detail=False), **self._admin_fields(row))
                for row in rows
            ],
            total=total,
        )

    def get_admin_case(self, analysis_id: UUID) -> AdminCaseDetail | None:
        rows = self._request(
            "GET",
            "analisis",
            admin=True,
            params=[
                ("select", web_select(admin=True)),
                ("id", f"eq.{analysis_id}"),
                ("limit", 1),
            ],
        )
        if not rows:
            return None
        return AdminCaseDetail(
            **self._web_fields(rows[0], detail=True), **self._admin_fields(rows[0])
        )

    def set_hidden(self, analysis_id: UUID, hidden: bool) -> bool:
        rows = self._request(
            "PATCH",
            "analisis",
            admin=True,
            params={"id": f"eq.{analysis_id}", "select": "id"},
            body={"oculto": hidden},
            prefer="return=representation",
        )
        return bool(rows)

    def save_review(self, analysis_id: UUID, reviewer_id: UUID, review: Review) -> None:
        self._request(
            "POST",
            "revisiones",
            admin=True,
            params={"on_conflict": "analisis_id"},
            body={
                "analisis_id": str(analysis_id),
                "decision": review.decision,
                "etiqueta_final": review.etiqueta_final,
                "nota": review.nota,
                "evidencia": review.evidencia,
                "grupo_evento": review.grupo_evento,
                "revisor_id": str(reviewer_id),
                "fecha": datetime.now().astimezone().isoformat(),
            },
            prefer="resolution=merge-duplicates,return=minimal",
        )

    def delete_review(self, analysis_id: UUID) -> bool:
        rows = self._request(
            "DELETE",
            "revisiones",
            admin=True,
            params={"analisis_id": f"eq.{analysis_id}", "select": "analisis_id"},
            prefer="return=representation",
        )
        return bool(rows)

    # ── «¿Estás de acuerdo?» (issue #17) ──────────────────────────────

    def is_votable(self, analysis_id: UUID) -> bool:
        """Se puede votar un análisis que existe y no está oculto (el mismo que ve la web)."""
        rows = self._request(
            "GET",
            "analisis",
            admin=True,
            params=[("select", "id"), ("id", f"eq.{analysis_id}"), ("oculto", "is.false"), ("limit", 1)],
        )
        return bool(rows)

    def get_vote(self, analysis_id: UUID, user_id: UUID) -> bool | None:
        """El voto de esa persona (True = de acuerdo) o None si todavía no votó."""
        rows = self._request(
            "GET",
            "votos_acuerdo",
            admin=True,
            params=[
                ("select", "de_acuerdo"),
                ("analisis_id", f"eq.{analysis_id}"),
                ("usuario_id", f"eq.{user_id}"),
                ("limit", 1),
            ],
        )
        return bool(rows[0]["de_acuerdo"]) if rows else None

    def save_vote(self, analysis_id: UUID, user_id: UUID, agree: bool) -> None:
        """Un voto por persona y análisis: votar otra vez cambia el anterior.

        Los contadores de `analisis` los recuenta un trigger de la base (migración 015).
        """
        self._request(
            "POST",
            "votos_acuerdo",
            admin=True,
            params={"on_conflict": "analisis_id,usuario_id"},
            body={
                "analisis_id": str(analysis_id),
                "usuario_id": str(user_id),
                "de_acuerdo": agree,
                "fecha": datetime.now().astimezone().isoformat(),
            },
            prefer="resolution=merge-duplicates,return=minimal",
        )

    def get_vote_counts(self, analysis_id: UUID) -> VoteCounts | None:
        rows = self._request(
            "GET",
            "analisis",
            admin=True,
            params=[("select", VOTE_COLUMNS), ("id", f"eq.{analysis_id}"), ("limit", 1)],
        )
        if not rows:
            return None
        total = int(rows[0].get("votos_total") or 0)
        against = int(rows[0].get("votos_en_contra") or 0)
        return VoteCounts(
            votos_total=total,
            votos_en_contra=against,
            votos_a_favor=total - against,
            desacuerdo=against / total if total else None,
        )

    # ── Versiones de dataset ────────────────────────────────────────

    def reviewed_cases(self) -> list[dict]:
        """Casos aprobados o corregidos, con lo necesario para armar un dataset."""
        select = (
            "decision,etiqueta_final,nota,evidencia,grupo_evento,fecha,"
            "analisis!inner(id,fecha,url,texto,texto_original,fragmentos,hash_texto,comparacion,"
            "resultado_unificado,resultados_modelo(modelo,version,probabilidad_falsa))"
        )
        cases: list[dict] = []
        while True:
            rows = self._request(
                "GET",
                "revisiones",
                admin=True,
                params=[
                    ("select", select),
                    ("decision", "in.(aprobado,corregido)"),
                    ("order", "fecha.asc,analisis_id.asc"),
                    ("limit", PAGE_ROWS),
                    ("offset", len(cases)),
                ],
            ) or []
            cases.extend(rows)
            if len(rows) < PAGE_ROWS:
                return cases

    def create_dataset_version(
        self, name: str, description: str | None, creator_id: UUID,
        summary: dict, manifest: dict, items: list[dict],
    ) -> UUID:
        value = self._request(
            "POST",
            "rpc/crear_version_dataset",
            admin=True,
            body={
                "p_nombre": name,
                "p_descripcion": description,
                "p_creado_por": str(creator_id),
                "p_resumen": summary,
                "p_manifiesto": manifest,
                "p_items": items,
            },
        )
        return UUID(value)

    def list_dataset_versions(self) -> list[DatasetVersion]:
        rows = self._request(
            "GET",
            "datasets_version",
            admin=True,
            params={"select": "id,nombre,descripcion,fecha,resumen,manifiesto", "order": "fecha.desc"},
        )
        return [DatasetVersion(**row) for row in rows or []]

    def get_dataset_version(self, version_id: UUID) -> DatasetVersion | None:
        rows = self._request(
            "GET",
            "datasets_version",
            admin=True,
            params={
                "select": "id,nombre,descripcion,fecha,resumen,manifiesto",
                "id": f"eq.{version_id}",
                "limit": 1,
            },
        )
        return DatasetVersion(**rows[0]) if rows else None

    def dataset_items(
        self, version_id: UUID, limit: int | None = None, offset: int = 0
    ) -> tuple[list[DatasetItem], int | None]:
        """Filas de una versión; sin `limit` las devuelve todas (para exportar)."""
        items: list[DatasetItem] = []
        total = None
        while True:
            size = PAGE_ROWS if limit is None else min(limit - len(items), PAGE_ROWS)
            rows, total = self._request_page(
                "dataset_items",
                [
                    ("select", "id,analisis_id,texto,hash_texto,etiqueta,particion,grupo,"
                               "url,dominio,decision,procedencia,evidencia,"
                               "id_fragmento,fuente,peso,tokens_bilstm"),
                    ("version_id", f"eq.{version_id}"),
                    ("order", "particion.asc,grupo.asc,id.asc"),
                    ("limit", size),
                    ("offset", offset + len(items)),
                ],
            )
            items.extend(DatasetItem(**row) for row in rows)
            if len(rows) < size or (limit is not None and len(items) >= limit):
                return items, total

    def delete_dataset_version(self, version_id: UUID) -> bool:
        rows = self._request(
            "DELETE",
            "datasets_version",
            admin=True,
            params={"id": f"eq.{version_id}", "select": "id"},
            prefer="return=representation",
        )
        return bool(rows)

    # ── Versiones de modelos ────────────────────────────────────────

    def model_version_usage(self) -> dict[tuple[str, str], int]:
        """Análisis guardados con cada versión de cada modelo."""
        rows = self._request("POST", "rpc/resumen_versiones_modelo", admin=True, body={})
        return {(row["modelo"], row["version"]): int(row["casos"]) for row in rows or []}

    # ── Configuración del LLM (migración 016) ───────────────────────

    def llm_list_providers(self) -> list[dict]:
        """Proveedores sin la clave cifrada (solo `tiene_clave` y los últimos 4 caracteres)."""
        return self._request(
            "GET", "config_llm_proveedores", admin=True,
            params={"select": LLM_PROVIDER_COLUMNS, "order": "creado_en.asc,id.asc"},
        ) or []

    def llm_get_provider(self, provider_id: UUID, *, with_key: bool = False) -> dict | None:
        rows = self._request(
            "GET", "config_llm_proveedores", admin=True,
            params={
                "select": f"{LLM_PROVIDER_COLUMNS},clave_cifrada" if with_key else LLM_PROVIDER_COLUMNS,
                "id": f"eq.{provider_id}", "limit": 1,
            },
        )
        return rows[0] if rows else None

    def llm_active_provider(self) -> dict | None:
        """El proveedor activo, con la clave cifrada: solo para armar el cliente del LLM."""
        rows = self._request(
            "GET", "config_llm_proveedores", admin=True,
            params={"select": f"{LLM_PROVIDER_COLUMNS},clave_cifrada", "activo": "eq.true", "limit": 1},
        )
        return rows[0] if rows else None

    def llm_create_provider(self, data: dict) -> dict:
        rows = self._request(
            "POST", "config_llm_proveedores", admin=True,
            params={"select": LLM_PROVIDER_COLUMNS}, body=data, prefer="return=representation",
        )
        return rows[0]

    def llm_update_provider(self, provider_id: UUID, data: dict) -> dict | None:
        rows = self._request(
            "PATCH", "config_llm_proveedores", admin=True,
            params={"id": f"eq.{provider_id}", "select": LLM_PROVIDER_COLUMNS},
            body={**data, "actualizado_en": datetime.now(timezone.utc).isoformat()},
            prefer="return=representation",
        )
        return rows[0] if rows else None

    def llm_delete_provider(self, provider_id: UUID) -> bool:
        rows = self._request(
            "DELETE", "config_llm_proveedores", admin=True,
            params={"id": f"eq.{provider_id}", "select": "id"}, prefer="return=representation",
        )
        return bool(rows)

    def llm_activate_provider(self, provider_id: UUID) -> bool:
        return bool(self._request(
            "POST", "rpc/activar_proveedor_llm", admin=True, body={"p_id": str(provider_id)}
        ))

    def llm_get_params(self) -> dict | None:
        rows = self._request(
            "GET", "config_llm_parametros", admin=True,
            params={"select": LLM_PARAM_COLUMNS, "id": "eq.1", "limit": 1},
        )
        return rows[0] if rows else None

    def llm_save_params(self, data: dict) -> dict:
        rows = self._request(
            "POST", "config_llm_parametros", admin=True,
            params={"select": LLM_PARAM_COLUMNS, "on_conflict": "id"},
            body={**data, "id": 1, "actualizado_en": datetime.now(timezone.utc).isoformat()},
            prefer="resolution=merge-duplicates,return=representation",
        )
        return rows[0]

    def llm_log_change(self, user_id: str | None, email: str | None, action: str, detail: dict) -> None:
        self._request(
            "POST", "config_llm_cambios", admin=True,
            body={"usuario_id": user_id, "correo": email, "accion": action, "detalle": detail},
        )

    def llm_changes(self, limit: int = 30) -> list[dict]:
        return self._request(
            "GET", "config_llm_cambios", admin=True,
            params={"select": "id,usuario_id,correo,accion,detalle,fecha",
                    "order": "fecha.desc,id.desc", "limit": limit},
        ) or []
