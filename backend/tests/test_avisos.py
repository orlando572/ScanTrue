"""Estado «Comprobada» y avisos (issue #20), sin Supabase, sin red y sin servicios de push reales.

Uso: PYTHONPATH=backend/.deps:. bilstm/.venv/bin/python -m unittest backend.tests.test_avisos
"""

from datetime import datetime, timezone
import logging
import os
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest import mock
from uuid import UUID, uuid4

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from backend.api.admin_routes import router as admin_router
from backend.api.dependencies import (
    history_repository, identity_service, notice_notifier, push_settings, service_repository,
)
from backend.api.history_routes import router as history_router
from backend.api.notice_routes import router as notice_router
from backend.core.config import PushSettings, VerificationSettings
from backend.repositories.supabase import SupabaseDataError, SupabaseRepository
from backend.schemas.comprobacion import Comprobacion
from backend.schemas.history import HistoryListRecord, HistoryRecord
from backend.schemas.public import PublicAnalysis
from backend.services.avisos import Notifier, notice_body
from backend.services.comprobacion import build_comprobacion
from backend.services.identity import InvalidSessionError
from backend.services.push import (
    PUSH_TTL_SECONDS, PushResult, PushSender, validate_push_endpoint,
)
from backend.services.verification.worker import VerificationOutcome, VerificationWorker
from backend.tests.test_web_platform import ROW

ROOT = Path(__file__).resolve().parents[2]
T_LLM = "2026-11-20T10:00:00+00:00"
T_ADMIN = "2026-11-25T18:30:00+00:00"
FCM = "https://fcm.googleapis.com/fcm/send/abc123"
ME = uuid4()
GUEST = uuid4()


def done(conclusion="contradicha", summary="Resumen.", at=T_LLM):
    return {"estado": "completada", "conclusion": conclusion, "resumen": summary, "terminado_en": at}


def review(decision="aprobado", label="falsa", at=T_ADMIN):
    return {"decision": decision, "etiqueta_final": label, "fecha": at}


class ComprobacionTests(unittest.TestCase):
    def test_sin_fila_pendiente_o_en_proceso_es_pendiente(self):
        for verification in (None, {"estado": "pendiente"}, {"estado": "en_proceso"}):
            state = build_comprobacion(verification, None)
            self.assertEqual(state.estado, "pendiente")
            self.assertIsNone(state.fecha)
            self.assertIsNone(state.conclusion_llm)

    def test_completada_es_comprobada_por_el_llm_con_su_fecha(self):
        state = build_comprobacion(done("respaldada", "Todo bien."), None)
        self.assertEqual(state.estado, "comprobada_llm")
        self.assertEqual(state.fecha, datetime(2026, 11, 20, 10, 0, tzinfo=timezone.utc))
        self.assertEqual((state.conclusion_llm, state.resumen_llm), ("respaldada", "Todo bien."))
        self.assertIsNone(state.decision_admin)

    def test_una_copia_conserva_la_fecha_de_la_original(self):
        copy = {**done(), "copiada_de": str(uuid4())}
        self.assertEqual(build_comprobacion(copy, None).fecha.isoformat(), T_LLM)

    def test_acepta_las_conclusiones_nuevas_y_las_viejas(self):
        for value in ("verdadera", "falsa", "enganosa", "no_comprobada", "respaldada", "contradicha"):
            state = build_comprobacion(done(value), None)
            self.assertEqual(state.estado, "comprobada_llm")
            self.assertEqual(state.conclusion_llm, value)

    def test_conclusion_desconocida_cuenta_como_comprobada_sin_conclusion(self):
        state = build_comprobacion(done("v1_antigua"), None)
        self.assertEqual(state.estado, "comprobada_llm")
        self.assertIsNone(state.conclusion_llm)

    def test_fallida_es_no_comprobada(self):
        state = build_comprobacion({"estado": "fallida", "conclusion": None}, None)
        self.assertEqual(state.estado, "no_comprobada")
        self.assertIsNone(state.fecha)

    def test_el_administrador_manda_sobre_el_llm(self):
        state = build_comprobacion(done("contradicha"), review("corregido", "real"))
        self.assertEqual(state.estado, "comprobada_admin")
        self.assertEqual(state.fecha.isoformat(), T_ADMIN)
        self.assertEqual((state.decision_admin, state.etiqueta_admin), ("corregido", "real"))
        self.assertEqual(state.conclusion_llm, "contradicha")

    def test_el_administrador_manda_aunque_el_llm_no_exista_o_haya_fallado(self):
        for verification in (None, {"estado": "fallida"}, {"estado": "pendiente"}):
            state = build_comprobacion(verification, review("aprobado", "falsa"))
            self.assertEqual(state.estado, "comprobada_admin")
            self.assertIsNone(state.conclusion_llm)

    def test_descartado_no_cuenta(self):
        discarded = review("descartado", None)
        self.assertEqual(build_comprobacion(done(), discarded).estado, "comprobada_llm")
        self.assertEqual(build_comprobacion({"estado": "fallida"}, discarded).estado, "no_comprobada")
        self.assertEqual(build_comprobacion(None, discarded).estado, "pendiente")

    def test_admite_relaciones_como_lista(self):
        self.assertEqual(build_comprobacion([done()], [review()]).estado, "comprobada_admin")
        self.assertEqual(build_comprobacion([], []).estado, "pendiente")


class HistoryAndPublicTests(unittest.TestCase):
    def test_los_esquemas_traen_comprobacion_y_por_omision_es_pendiente(self):
        self.assertEqual(HistoryListRecord.model_fields["comprobacion"].annotation, Comprobacion)
        self.assertEqual(HistoryRecord.model_fields["comprobacion"].annotation, Comprobacion)
        fields = SupabaseRepository._web_fields({**ROW, "revisiones": None}, detail=False)
        self.assertEqual(PublicAnalysis(**fields).comprobacion.estado, "pendiente")

    def test_el_panel_calcula_el_estado_con_lo_que_incrusta(self):
        fields = SupabaseRepository._web_fields(dict(ROW), detail=False)  # trae la revisión
        self.assertEqual(fields["comprobacion"].estado, "comprobada_admin")

    def test_la_web_usa_el_estado_ya_calculado(self):
        state = build_comprobacion(done(), None)
        fields = SupabaseRepository._web_fields({**ROW, "revisiones": None, "_comprobacion": state}, detail=True)
        self.assertEqual(fields["comprobacion"].estado, "comprobada_llm")
        self.assertIn("comprobacion", PublicAnalysis(**{k: v for k, v in fields.items() if k in PublicAnalysis.model_fields}).model_dump())

    def repository(self):
        return SupabaseRepository(SimpleNamespace(
            url="https://x.supabase.co", publishable_key="p", secret_key="s"))

    def test_comprobaciones_usa_una_sola_consulta_con_los_ids(self):
        ids = [uuid4(), uuid4(), uuid4()]
        rows = [
            {"id": str(ids[0]), "verificaciones_web": done(), "revisiones": None},
            {"id": str(ids[1]), "verificaciones_web": None, "revisiones": review()},
        ]
        repository = self.repository()
        with mock.patch.object(repository, "_request", return_value=rows) as request:
            states = repository.comprobaciones(ids)
        self.assertEqual(request.call_count, 1)
        _, path = request.call_args.args[:2]
        self.assertEqual(path, "analisis")
        self.assertTrue(request.call_args.kwargs["admin"])
        params = request.call_args.kwargs["params"]
        self.assertEqual(params["id"], f"in.({','.join(map(str, ids))})")
        self.assertIn("verificaciones_web(", params["select"])
        self.assertIn("revisiones(", params["select"])
        self.assertEqual(states[str(ids[0])].estado, "comprobada_llm")
        self.assertEqual(states[str(ids[1])].estado, "comprobada_admin")
        self.assertNotIn(str(ids[2]), states)

    def test_comprobaciones_sin_ids_no_consulta(self):
        repository = self.repository()
        with mock.patch.object(repository, "_request") as request:
            self.assertEqual(repository.comprobaciones([]), {})
        request.assert_not_called()

    def test_la_lista_publica_agrega_una_consulta_por_pagina(self):
        from backend.repositories.filters import AnalysisFilters

        rows = [{**ROW, "id": str(uuid4()), "revisiones": None}, {**ROW, "id": str(uuid4()), "revisiones": None}]
        extra = [
            {"id": rows[0]["id"], "verificaciones_web": done(), "revisiones": None},
            {"id": rows[1]["id"], "verificaciones_web": None, "revisiones": None},
        ]
        repository = self.repository()
        with mock.patch.object(repository, "_request_page", return_value=(rows, 2)), \
                mock.patch.object(repository, "_request", return_value=extra) as request:
            page = repository.list_public_analysis(AnalysisFilters(), 20, 0)
        self.assertEqual(request.call_count, 1)
        self.assertEqual([item.comprobacion.estado for item in page.elementos],
                         ["comprobada_llm", "pendiente"])

    def test_el_detalle_publico_trae_comprobacion(self):
        row = {**ROW, "revisiones": None}
        extra = [{"id": row["id"], "verificaciones_web": done("respaldada"), "revisiones": review("corregido", "real")}]
        repository = self.repository()
        with mock.patch.object(repository, "_request", side_effect=[[row], extra]):
            detail = repository.get_public_analysis(UUID(row["id"]))
        self.assertEqual(detail.comprobacion.estado, "comprobada_admin")
        self.assertEqual(detail.comprobacion.etiqueta_admin, "real")


class FakeHistoryIdentity:
    def __init__(self, secret_key="s"):
        self.settings = SimpleNamespace(secret_key=secret_key)
        self.repository = None

    def verify_user(self, token):
        return SimpleNamespace(id=str(ME), is_anonymous=False)


class HistoryRouteTests(unittest.TestCase):
    def record(self, analysis_id):
        row = {**ROW, "id": str(analysis_id), "revisiones": None, "verificaciones_web": None}
        fields = SupabaseRepository._web_fields(row, detail=True)
        return HistoryRecord(
            id=analysis_id, fecha=row["fecha"], url=row["url"], hash_texto="a" * 64,
            comparacion="discrepan", estado_blockchain="confirmado", hash_transaccion=None,
            resultados={}, resultado_unificado=fields["resultado_unificado"], texto="Texto.",
        )

    def client(self, secret_key="s", fail=False):
        self.ids = [uuid4(), uuid4()]
        calls = []

        class Repo:
            def list_analysis(inner, token, user_id, limit, offset):
                return [
                    HistoryListRecord(**self.record(i).model_dump(exclude={"texto"}), vista_previa="Texto.")
                    for i in self.ids
                ]

            def get_analysis(inner, token, user_id, analysis_id):
                return self.record(analysis_id)

            def comprobaciones(inner, ids):
                calls.append(list(ids))
                if fail:
                    raise SupabaseDataError(500)
                return {str(self.ids[0]): build_comprobacion(done(), None)}

        identity = FakeHistoryIdentity(secret_key)
        identity.repository = Repo()
        app = FastAPI()
        app.include_router(history_router)
        app.dependency_overrides[identity_service] = lambda: identity
        app.dependency_overrides[history_repository] = lambda: identity.repository
        self.calls = calls
        return TestClient(app)

    def test_la_lista_incluye_la_comprobacion_con_una_consulta(self):
        response = self.client().get("/analisis", headers={"Authorization": "Bearer t"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual([item["comprobacion"]["estado"] for item in response.json()],
                         ["comprobada_llm", "pendiente"])
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.calls[0], self.ids)

    def test_el_detalle_incluye_la_comprobacion(self):
        client = self.client()
        response = client.get(f"/analisis/{self.ids[0]}", headers={"Authorization": "Bearer t"})
        self.assertEqual(response.json()["comprobacion"]["estado"], "comprobada_llm")

    def test_sin_poder_leerla_el_historial_sigue_funcionando(self):
        for client in (self.client(fail=True), self.client(secret_key=None)):
            response = client.get("/analisis", headers={"Authorization": "Bearer t"})
            self.assertEqual(response.status_code, 200)
            self.assertEqual({i["comprobacion"]["estado"] for i in response.json()}, {"pendiente"})


class FakeRepository:
    """Avisos en memoria con las reglas de `registrar_aviso`."""

    def __init__(self):
        self.guests = {GUEST}
        self.disabled: set = set()
        self.owner = ME
        self.notices: dict[UUID, dict] = {}
        self.preferences: dict[UUID, bool] = {}
        self.subscriptions: dict[str, dict] = {}
        self.conclusion = "respaldada"
        self.fail_register = False

    def register_notice(self, analysis_id, kind, fingerprint):
        if self.fail_register:
            raise SupabaseDataError(500)
        if self.owner in self.guests or not self.preferences.get(self.owner, True):
            return None
        if any(n["analisis_id"] == analysis_id and n["huella"] == fingerprint for n in self.notices.values()):
            return None
        notice_id = uuid4()
        self.notices[notice_id] = {
            "id": notice_id, "usuario_id": self.owner, "analisis_id": analysis_id, "tipo": kind,
            "huella": fingerprint, "leido": False,
        }
        return notice_id

    def verification_conclusion(self, analysis_id):
        return self.conclusion

    def notice_owner(self, notice_id):
        return self.notices[notice_id]["usuario_id"]

    def unread_notices(self, user_id):
        return sum(1 for n in self.notices.values() if n["usuario_id"] == user_id and not n["leido"])

    def list_notices(self, user_id, limit, offset):
        mine = [n for n in self.notices.values() if n["usuario_id"] == user_id]
        page = mine[offset:offset + limit]
        from backend.schemas.avisos import Notice

        return [
            Notice(id=n["id"], analisis_id=n["analisis_id"], tipo=n["tipo"],
                   creado_en=T_LLM, leido=n["leido"], vista_previa="Texto…",
                   comprobacion=build_comprobacion(done(), None))
            for n in page
        ], len(mine) > offset + limit

    def mark_notice_read(self, user_id, notice_id):
        notice = self.notices.get(notice_id)
        if notice and notice["usuario_id"] == user_id:
            notice["leido"] = True

    def mark_all_notices_read(self, user_id):
        for notice in self.notices.values():
            if notice["usuario_id"] == user_id:
                notice["leido"] = True

    def notices_enabled(self, user_id):
        return self.preferences.get(user_id, True)

    def set_notices_enabled(self, user_id, enabled):
        self.preferences[user_id] = enabled

    def save_push_subscription(self, user_id, endpoint, p256dh, auth):
        self.subscriptions[endpoint] = {
            "usuario_id": user_id, "endpoint": endpoint, "p256dh": p256dh, "auth": auth,
        }

    def delete_push_subscription(self, user_id, endpoint):
        if self.subscriptions.get(endpoint, {}).get("usuario_id") == user_id:
            del self.subscriptions[endpoint]

    def delete_push_subscription_by_endpoint(self, endpoint):
        self.subscriptions.pop(endpoint, None)

    def list_push_subscriptions(self, user_id):
        return [dict(s) for s in self.subscriptions.values() if s["usuario_id"] == user_id]

    def touch_push_subscription(self, endpoint):
        self.subscriptions[endpoint]["tocada"] = True


class NoticeRouteTests(unittest.TestCase):
    def setUp(self):
        self.repository = FakeRepository()
        self.keys = None
        sessions = {"yo": (ME, False), "invitado": (GUEST, True)}

        def verify(token):
            if token not in sessions:
                raise InvalidSessionError("La sesión no es válida o expiró.")
            user_id, anonymous = sessions[token]
            return SimpleNamespace(id=str(user_id), is_anonymous=anonymous)

        app = FastAPI()
        app.include_router(notice_router)
        app.dependency_overrides[service_repository] = lambda: self.repository
        app.dependency_overrides[identity_service] = lambda: SimpleNamespace(verify_user=verify)
        app.dependency_overrides[push_settings] = lambda: self.keys

        async def invalid(_request, error):
            return JSONResponse(status_code=401, content={"detail": {"codigo": "sesion_invalida"}})

        app.add_exception_handler(InvalidSessionError, invalid)
        self.client = TestClient(app)
        self.auth = {"Authorization": "Bearer yo"}

    def add(self, n=1):
        ids = []
        for _ in range(n):
            ids.append(self.repository.register_notice(uuid4(), "comprobada_llm", "llm:respaldada"))
        return ids

    def test_sin_sesion_es_401_y_un_invitado_es_403_en_todas_las_rutas(self):
        guest = {"Authorization": "Bearer invitado"}
        some = uuid4()
        routes = [
            ("GET", "/avisos", None), ("GET", "/avisos/no-leidos", None),
            ("POST", f"/avisos/{some}/leido", None), ("POST", "/avisos/leidos", None),
            ("GET", "/avisos/preferencias", None), ("PUT", "/avisos/preferencias", {"activos": False}),
            ("GET", "/avisos/push/clave", None),
            ("PUT", "/avisos/push/suscripcion", {"endpoint": FCM, "keys": {"p256dh": "a", "auth": "b"}}),
            ("DELETE", "/avisos/push/suscripcion", {"endpoint": FCM}),
        ]
        for method, url, body in routes:
            self.assertEqual(self.client.request(method, url, json=body).status_code, 401, url)
            response = self.client.request(method, url, json=body, headers=guest)
            self.assertEqual(response.status_code, 403, url)
            self.assertEqual(response.json()["detail"]["codigo"], "avisos_requieren_cuenta")

    def test_lista_con_paginacion_y_no_leidos(self):
        self.add(3)
        data = self.client.get("/avisos?limit=2&offset=0", headers=self.auth).json()
        self.assertEqual((len(data["elementos"]), data["no_leidos"], data["hay_mas"]), (2, 3, True))
        first = data["elementos"][0]
        self.assertEqual(set(first), {"id", "analisis_id", "tipo", "creado_en", "leido", "vista_previa", "comprobacion"})
        self.assertEqual(first["comprobacion"]["estado"], "comprobada_llm")
        last = self.client.get("/avisos?limit=2&offset=2", headers=self.auth).json()
        self.assertEqual((len(last["elementos"]), last["hay_mas"]), (1, False))
        self.assertEqual(self.client.get("/avisos?limit=0", headers=self.auth).status_code, 422)

    def test_marcar_leido_es_idempotente_y_devuelve_el_conteo(self):
        first, _second = self.add(2)
        url = f"/avisos/{first}/leido"
        self.assertEqual(self.client.post(url, headers=self.auth).json(), {"no_leidos": 1})
        self.assertEqual(self.client.post(url, headers=self.auth).json(), {"no_leidos": 1})
        self.assertEqual(self.client.get("/avisos/no-leidos", headers=self.auth).json(), {"no_leidos": 1})
        self.assertEqual(self.client.post("/avisos/leidos", headers=self.auth).json(), {"no_leidos": 0})
        self.assertEqual(self.client.get("/avisos/no-leidos", headers=self.auth).json(), {"no_leidos": 0})

    def test_no_se_marca_un_aviso_ajeno(self):
        (mine,) = self.add()
        self.repository.notices[mine]["usuario_id"] = uuid4()
        self.assertEqual(self.client.post(f"/avisos/{mine}/leido", headers=self.auth).json(), {"no_leidos": 0})
        self.assertFalse(self.repository.notices[mine]["leido"])

    def test_preferencias(self):
        self.assertEqual(self.client.get("/avisos/preferencias", headers=self.auth).json(), {"activos": True})
        response = self.client.put("/avisos/preferencias", json={"activos": False}, headers=self.auth)
        self.assertEqual(response.json(), {"activos": False})
        self.assertEqual(self.client.get("/avisos/preferencias", headers=self.auth).json(), {"activos": False})
        self.assertEqual(self.client.put("/avisos/preferencias", json={}, headers=self.auth).status_code, 422)

    def test_clave_publica_null_sin_llaves(self):
        self.assertEqual(self.client.get("/avisos/push/clave", headers=self.auth).json(), {"clave_publica": None})
        self.keys = PushSettings("PUBLICA", "PRIVADA", "mailto:a@example.com")
        self.assertEqual(self.client.get("/avisos/push/clave", headers=self.auth).json(), {"clave_publica": "PUBLICA"})

    def test_suscribir_y_borrar(self):
        body = {"endpoint": FCM, "keys": {"p256dh": "BPk-_abc=", "auth": "xyz_-1"}}
        self.assertEqual(self.client.put("/avisos/push/suscripcion", json=body, headers=self.auth).status_code, 204)
        self.assertEqual(self.repository.subscriptions[FCM]["usuario_id"], ME)
        response = self.client.request("DELETE", "/avisos/push/suscripcion", json={"endpoint": FCM}, headers=self.auth)
        self.assertEqual(response.status_code, 204)
        self.assertEqual(self.repository.subscriptions, {})

    def test_suscripcion_con_servicio_no_admitido_es_422(self):
        for endpoint in (
            "http://fcm.googleapis.com/fcm/send/x", "https://evil.example.com/x",
            "https://169.254.169.254/latest", "https://127.0.0.1/x",
        ):
            body = {"endpoint": endpoint, "keys": {"p256dh": "a", "auth": "b"}}
            response = self.client.put("/avisos/push/suscripcion", json=body, headers=self.auth)
            self.assertEqual(response.status_code, 422, endpoint)
        self.assertEqual(self.repository.subscriptions, {})
        bad_keys = {"endpoint": FCM, "keys": {"p256dh": "no valido!", "auth": "b"}}
        self.assertEqual(self.client.put("/avisos/push/suscripcion", json=bad_keys, headers=self.auth).status_code, 422)


class PushHostTests(unittest.TestCase):
    def test_hosts_admitidos(self):
        for endpoint in (
            FCM, "https://updates.push.services.mozilla.com/wpush/v2/abc",
            "https://web.push.apple.com/abc", "https://jmt17.google.com/fcm/send/abc", "https://db5.notify.windows.com/?token=x",
            "https://FCM.googleapis.com:443/x",
        ):
            self.assertEqual(validate_push_endpoint(endpoint), endpoint)

    def test_hosts_rechazados(self):
        for endpoint in (
            "", "fcm.googleapis.com/x", "http://fcm.googleapis.com/x", "ftp://fcm.googleapis.com/x",
            "https://fcm.googleapis.com.evil.com/x", "https://evilfcm.googleapis.com/x",
            "https://notify.windows.com/x", "https://x.notify.windows.com.evil.com/x",
            "https://evil.com/.notify.windows.com", "https://evil.com#@fcm.googleapis.com",
            "https://fcm.googleapis.com@evil.com/x", "https://user@fcm.googleapis.com/x",
            "https://fcm.googleapis.com:8443/x", "https://jmt17.google.com.evil.com/x", "https://xjmt17.google.com/x", "https://jmt.google.com/x", "https://127.0.0.1/x", "https://[::1]/x",
            "https://10.0.0.5/x", "https://localhost/x", "https://2130706433/x",
        ):
            with self.assertRaises(ValueError, msg=endpoint):
                validate_push_endpoint(endpoint)


class SenderTests(unittest.TestCase):
    SETTINGS = PushSettings("PUB", "PRIV", "mailto:a@example.com")
    SUB = {"endpoint": FCM, "p256dh": "k", "auth": "a"}

    def test_envia_con_vapid_ttl_de_7_dias_y_timeout_corto(self):
        send = mock.Mock()
        result = PushSender(self.SETTINGS, send=send).send(self.SUB, {"titulo": "Hola"})
        self.assertEqual(result, PushResult("enviado"))
        kwargs = send.call_args.kwargs
        self.assertEqual(kwargs["ttl"], 7 * 24 * 3600)
        self.assertEqual(PUSH_TTL_SECONDS, 604800)
        self.assertLessEqual(kwargs["timeout"], 10)
        self.assertEqual(kwargs["vapid_private_key"], "PRIV")
        self.assertEqual(kwargs["vapid_claims"], {"sub": "mailto:a@example.com"})
        self.assertEqual(kwargs["subscription_info"]["keys"], {"p256dh": "k", "auth": "a"})
        self.assertEqual(kwargs["requests_session"].max_redirects, 0)

    def test_404_y_410_marcan_la_suscripcion_como_caducada(self):
        for status in (404, 410):
            error = Exception("gone")
            error.response = SimpleNamespace(status_code=status)
            result = PushSender(self.SETTINGS, send=mock.Mock(side_effect=error)).send(self.SUB, {})
            self.assertEqual(result.estado, "caducada")

    def test_otros_errores_no_borran_ni_lanzan(self):
        result = PushSender(self.SETTINGS, send=mock.Mock(side_effect=OSError("red"))).send(self.SUB, {})
        self.assertEqual(result.estado, "error")

    def test_no_envia_a_un_host_no_admitido(self):
        send = mock.Mock()
        result = PushSender(self.SETTINGS, send=send).send({**self.SUB, "endpoint": "https://evil.example.com/x"}, {})
        self.assertEqual(result.estado, "error")
        send.assert_not_called()


class NotifierTests(unittest.TestCase):
    SETTINGS = PushSettings("PUB", "PRIV", "mailto:a@example.com")

    def setUp(self):
        self.repository = FakeRepository()
        self.send = mock.Mock()
        self.repository.save_push_subscription(ME, FCM, "k", "a")
        self.notifier = Notifier(self.repository, PushSender(self.SETTINGS, send=self.send))
        self.analysis = uuid4()

    def test_llm_crea_el_aviso_y_envia_el_push_con_el_contrato(self):
        notice_id = self.notifier.llm_verified(self.analysis, "contradicha")
        self.assertIsNotNone(notice_id)
        self.assertEqual(self.repository.notices[notice_id]["huella"], "llm:contradicha")
        payload = __import__("json").loads(self.send.call_args.kwargs["data"])
        self.assertEqual(payload, {
            "aviso_id": str(notice_id), "analisis_id": str(self.analysis), "tipo": "comprobada_llm",
            "titulo": "Tu noticia fue verificada", "cuerpo": "Es falsa según las fuentes",
            "no_leidos": 1,
        })
        self.assertTrue(self.repository.subscriptions[FCM].get("tocada"))

    def test_una_copia_lee_la_conclusion_de_la_base(self):
        self.repository.conclusion = "respaldada"
        notice_id = self.notifier.llm_verified(self.analysis)
        self.assertEqual(self.repository.notices[notice_id]["huella"], "llm:respaldada")

    def test_admin_aprobado_y_corregido(self):
        first = self.notifier.admin_reviewed(self.analysis, "aprobado", "falsa")
        second = self.notifier.admin_reviewed(self.analysis, "corregido", "real")
        self.assertEqual(self.repository.notices[first]["huella"], "admin:aprobado:falsa")
        self.assertEqual(self.repository.notices[second]["huella"], "admin:corregido:real")
        data = [__import__("json").loads(c.kwargs["data"]) for c in self.send.call_args_list]
        self.assertEqual([d["cuerpo"] for d in data], ["Es falsa según el equipo", "Es verdadera según el equipo"])
        self.assertEqual(data[0]["titulo"], "El equipo revisó tu noticia")

    def test_descartado_no_avisa(self):
        self.assertIsNone(self.notifier.admin_reviewed(self.analysis, "descartado", None))
        self.assertEqual(self.repository.notices, {})

    def test_duplicado_invitado_y_desactivado_no_crean_aviso_ni_push(self):
        self.assertIsNotNone(self.notifier.llm_verified(self.analysis, "respaldada"))
        self.send.reset_mock()
        self.assertIsNone(self.notifier.llm_verified(self.analysis, "respaldada"))  # duplicado
        self.assertIsNotNone(self.notifier.llm_verified(self.analysis, "contradicha"))  # cambió el resultado
        self.send.reset_mock()
        self.repository.preferences[ME] = False
        self.assertIsNone(self.notifier.llm_verified(uuid4(), "respaldada"))  # desactivado
        self.repository.preferences[ME] = True
        self.repository.guests.add(ME)
        self.assertIsNone(self.notifier.llm_verified(uuid4(), "respaldada"))  # invitado
        self.send.assert_not_called()
        self.assertEqual(len(self.repository.notices), 2)

    def test_sin_llaves_el_aviso_se_crea_sin_push(self):
        notifier = Notifier(self.repository, None)
        self.assertIsNotNone(notifier.llm_verified(self.analysis, "respaldada"))
        self.send.assert_not_called()

    def test_410_borra_la_suscripcion(self):
        error = Exception("gone")
        error.response = SimpleNamespace(status_code=410)
        self.send.side_effect = error
        self.assertIsNotNone(self.notifier.llm_verified(self.analysis, "respaldada"))
        self.assertEqual(self.repository.subscriptions, {})

    def test_un_error_de_red_conserva_la_suscripcion(self):
        self.send.side_effect = OSError("sin red")
        self.assertIsNotNone(self.notifier.llm_verified(self.analysis, "respaldada"))
        self.assertIn(FCM, self.repository.subscriptions)

    def test_un_fallo_al_registrar_o_al_enviar_nunca_lanza(self):
        self.repository.fail_register = True
        self.assertIsNone(self.notifier.llm_verified(self.analysis, "respaldada"))
        self.repository.fail_register = False
        with mock.patch.object(self.repository, "list_push_subscriptions", side_effect=RuntimeError("x")):
            self.assertIsNotNone(self.notifier.llm_verified(uuid4(), "respaldada"))

    def test_textos(self):
        self.assertEqual(notice_body("llm:fuera_de_contexto"), "Es engañosa según las fuentes")
        self.assertEqual(notice_body("llm:enganosa"), "Es engañosa según las fuentes")
        self.assertEqual(notice_body("llm:respaldada"), "Es verdadera según las fuentes")
        self.assertEqual(notice_body("llm:falsa"), "Es falsa según las fuentes")
        self.assertEqual(notice_body("llm:evidencia_insuficiente"), "No se pudo comprobar")
        self.assertEqual(notice_body("llm:no_comprobada"), "No se pudo comprobar")
        self.assertEqual(notice_body("admin:aprobado:falsa"), "Es falsa según el equipo")
        self.assertEqual(notice_body("admin:corregido:real"), "Es verdadera según el equipo")
        self.assertIn("verificada", notice_body("llm:completada"))


class QueueRepository:
    def __init__(self, copied=False):
        self.copied = copied
        self.calls = []

    def claim_verification(self, *_):
        return uuid4()

    def copy_verification(self, *_):
        return self.copied

    def complete_verification(self, analysis_id, **fields):
        self.calls.append("complete")
        return True

    def fail_verification(self, *args, **kwargs):
        self.calls.append("fail")
        return "pendiente"


def outcome(_id):
    return VerificationOutcome("respaldada", "Resumen.", [], [], "modelo", "ligera-v7")


class WorkerNoticeTests(unittest.TestCase):
    SETTINGS = VerificationSettings(enabled=True, max_attempts=3, since=None)

    def worker(self, repository, notifier):
        return VerificationWorker(
            repository, self.SETTINGS, process=outcome, reservation_seconds=900, notifier=notifier)

    def test_avisa_tras_completar_y_tras_copiar(self):
        notifier = mock.Mock()
        repository = QueueRepository()
        self.assertTrue(self.worker(repository, notifier).process_one())
        notifier.llm_verified.assert_called_once()
        self.assertEqual(notifier.llm_verified.call_args.args[1], "respaldada")
        copied = mock.Mock()
        self.assertTrue(self.worker(QueueRepository(copied=True), copied).process_one())
        self.assertIsNone(copied.llm_verified.call_args.args[1])  # la conclusión se lee de la base

    def test_si_el_aviso_falla_la_verificacion_no_se_marca_fallida(self):
        notifier = mock.Mock()
        notifier.llm_verified.side_effect = RuntimeError("push caído")
        repository = QueueRepository()
        with self.assertLogs("backend.services.verification.worker", level="WARNING"):
            self.assertTrue(self.worker(repository, notifier).process_one())
        self.assertEqual(repository.calls, ["complete"])

    def test_sin_notificador_todo_sigue_igual(self):
        repository = QueueRepository()
        self.assertTrue(self.worker(repository, None).process_one())
        self.assertEqual(repository.calls, ["complete"])

    def test_no_avisa_si_el_caso_no_se_guardo(self):
        notifier = mock.Mock()
        repository = QueueRepository()
        repository.complete_verification = lambda *a, **k: False
        self.worker(repository, notifier).process_one()
        notifier.llm_verified.assert_not_called()


class ReviewNoticeTests(unittest.TestCase):
    def setUp(self):
        from backend.tests.test_web_platform import FakeRepository as PanelRepository

        self.repository = PanelRepository()
        self.notifier = mock.Mock()
        app = FastAPI()
        app.include_router(admin_router)
        app.dependency_overrides[service_repository] = lambda: self.repository
        app.dependency_overrides[notice_notifier] = lambda: self.notifier
        app.dependency_overrides[identity_service] = lambda: SimpleNamespace(
            verify_user=lambda token: SimpleNamespace(
                id=str(uuid4()), email="a@example.com", app_metadata={"role": "admin"}))
        self.client = TestClient(app)
        self.auth = {"Authorization": "Bearer t"}
        self.url = f"/admin/casos/{uuid4()}/revision"

    def test_aprobar_y_corregir_avisan_con_la_etiqueta_final(self):
        self.client.put(self.url, headers=self.auth, json={"decision": "aprobado"})
        args = self.notifier.admin_reviewed.call_args.args
        self.assertEqual(args[1:], ("aprobado", "falsa"))
        self.client.put(self.url, headers=self.auth, json={"decision": "corregido", "etiqueta_final": "real"})
        self.assertEqual(self.notifier.admin_reviewed.call_args.args[1:], ("corregido", "real"))

    def test_descartar_no_avisa(self):
        self.client.put(self.url, headers=self.auth, json={"decision": "descartado"})
        self.notifier.admin_reviewed.assert_not_called()

    def test_la_revision_responde_aunque_el_aviso_falle(self):
        self.notifier.admin_reviewed.side_effect = RuntimeError("boom")
        client = TestClient(self.client.app, raise_server_exceptions=False)
        response = client.put(self.url, headers=self.auth, json={"decision": "aprobado"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["revision"]["decision"], "aprobado")

    def test_sin_notificador_la_revision_funciona(self):
        self.client.app.dependency_overrides[notice_notifier] = lambda: None
        response = self.client.put(self.url, headers=self.auth, json={"decision": "aprobado"})
        self.assertEqual(response.status_code, 200)


class RegisterNoticeRepositoryTests(unittest.TestCase):
    def repository(self):
        return SupabaseRepository(SimpleNamespace(
            url="https://x.supabase.co", publishable_key="p", secret_key="s"))

    def test_registrar_devuelve_el_id_o_none(self):
        repository = self.repository()
        notice = uuid4()
        with mock.patch.object(repository, "_request", return_value=str(notice)) as request:
            self.assertEqual(repository.register_notice(uuid4(), "comprobada_llm", "llm:respaldada"), notice)
        self.assertEqual(request.call_args.args[:2], ("POST", "rpc/registrar_aviso"))
        self.assertEqual(set(request.call_args.kwargs["body"]), {"p_analisis_id", "p_tipo", "p_huella"})
        with mock.patch.object(repository, "_request", return_value=None):
            self.assertIsNone(repository.register_notice(uuid4(), "comprobada_llm", "llm:respaldada"))


class MigrationTests(unittest.TestCase):
    def sql(self, name):
        return (ROOT / "backend/db" / name).read_text(encoding="utf-8")

    def test_017_tablas_rls_y_permisos(self):
        sql = self.sql("migrations/017_avisos.sql")
        for table in ("avisos", "preferencias_avisos", "suscripciones_push"):
            self.assertIn(f"create table if not exists public.{table}", sql)
            self.assertIn(f"alter table public.{table} enable row level security", sql)
            self.assertIn(f"revoke all on public.{table} from anon, authenticated", sql)
            self.assertIn(f"on public.{table} to service_role", sql)
        self.assertIn("unique (analisis_id, huella)", sql)
        self.assertIn("endpoint text not null unique", sql)
        self.assertIn("in ('comprobada_llm', 'comprobada_admin')", sql)

    def test_017_registrar_aviso(self):
        sql = self.sql("migrations/017_avisos.sql")
        self.assertIn("function public.registrar_aviso(p_analisis_id uuid, p_tipo text, p_huella text)", sql)
        self.assertIn("returns uuid", sql)
        self.assertIn("security definer", sql)
        self.assertIn("set search_path = ''", sql)
        for rule in ("is_anonymous", "preferencias_avisos", "on conflict (analisis_id, huella) do nothing"):
            self.assertIn(rule, sql)
        self.assertIn("revoke execute on function public.registrar_aviso(uuid, text, text) from public, anon, authenticated", sql)
        self.assertIn("grant execute on function public.registrar_aviso(uuid, text, text) to service_role", sql)

    def test_rollback_revierte_todo(self):
        sql = self.sql("rollback/017_revertir_avisos.sql")
        for item in ("function if exists public.registrar_aviso", "table if exists public.avisos",
                     "table if exists public.preferencias_avisos", "table if exists public.suscripciones_push"):
            self.assertIn(item, sql)


class PushSettingsTests(unittest.TestCase):
    KEYS = ("VAPID_PUBLIC_KEY", "VAPID_PRIVATE_KEY", "VAPID_SUBJECT")

    def env(self, **values):
        return mock.patch.dict(os.environ, {**{k: "" for k in self.KEYS}, **values})

    def test_sin_llaves_no_hay_push(self):
        with mock.patch("backend.core.config.load_dotenv"), self.env():
            self.assertIsNone(PushSettings.from_environment())

    def test_con_las_tres_hay_push(self):
        with mock.patch("backend.core.config.load_dotenv"), self.env(
            VAPID_PUBLIC_KEY="a", VAPID_PRIVATE_KEY="b", VAPID_SUBJECT="mailto:x@example.com"
        ):
            self.assertEqual(PushSettings.from_environment().public_key, "a")

    def test_incompletas_o_con_subject_invalido_no_hay_push(self):
        with mock.patch("backend.core.config.load_dotenv"):
            with self.env(VAPID_PUBLIC_KEY="a"), self.assertLogs("backend.core.config", level="WARNING"):
                self.assertIsNone(PushSettings.from_environment())
            with self.env(VAPID_PUBLIC_KEY="a", VAPID_PRIVATE_KEY="b", VAPID_SUBJECT="x@example.com"), \
                    self.assertLogs("backend.core.config", level="WARNING"):
                self.assertIsNone(PushSettings.from_environment())

    def test_las_llaves_van_vacias_en_el_ejemplo(self):
        text = (ROOT / "backend/.env.example").read_text(encoding="utf-8")
        for key in self.KEYS:
            self.assertIn(f"\n{key}=\n", text)


if __name__ == "__main__":
    unittest.main()


class VapidSubjectTest(unittest.TestCase):
    def test_https_con_ruta_queda_en_el_origen(self):
        from backend.services.push import vapid_subject

        self.assertEqual(vapid_subject("https://github.com/orlando572/ScanTrue"), "https://github.com")
        self.assertEqual(vapid_subject("https://github.com"), "https://github.com")
        self.assertEqual(vapid_subject(" mailto:equipo@example.com "), "mailto:equipo@example.com")

    def test_py_vapid_acepta_el_contacto_normalizado(self):
        from py_vapid import Vapid
        from backend.services.push import vapid_subject

        vapid = Vapid()
        vapid.generate_keys()
        headers = vapid.sign({"sub": vapid_subject("https://github.com/orlando572/ScanTrue"), "aud": "https://jmt17.google.com"})
        self.assertIn("Authorization", headers)
