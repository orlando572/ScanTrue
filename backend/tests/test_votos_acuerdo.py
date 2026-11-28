"""«¿Estás de acuerdo?» (issue #17): voto por persona, orden del panel y privacidad. Sin Supabase.

Uso:
    PYTHONPATH=. backend/.venv/Scripts/python.exe -m unittest backend.tests.test_votos_acuerdo
"""

import unittest
from types import SimpleNamespace
from uuid import UUID, uuid4

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from backend.api.admin_routes import router as admin_router
from backend.api.dependencies import identity_service, service_repository
from backend.api.public_routes import router as public_router
from backend.api.vote_routes import router as vote_router
from backend.repositories.filters import AnalysisFilters, filter_params
from backend.repositories.supabase import SupabaseRepository, web_select
from backend.schemas.admin import AdminCase
from backend.schemas.public import PublicAnalysis
from backend.services.identity import InvalidSessionError
from backend.tests.test_web_platform import ROW

ANALYSIS = uuid4()
ME = uuid4()
OTHER = uuid4()


class FakeRepository:
    """Guarda los votos en memoria con las mismas reglas que la base: uno por persona y análisis."""

    def __init__(self, votable=True):
        self.votable = votable
        self.votes: dict[tuple[UUID, UUID], bool] = {}

    def is_votable(self, analysis_id):
        return self.votable and analysis_id == ANALYSIS

    def get_vote(self, analysis_id, user_id):
        return self.votes.get((analysis_id, user_id))

    def save_vote(self, analysis_id, user_id, agree):
        self.votes[(analysis_id, user_id)] = agree


def users(token):
    """Una sesión por cada token de prueba; cualquier otra no es válida."""
    sessions = {"yo": ME, "otro": OTHER}
    if token not in sessions:
        raise InvalidSessionError("La sesión no es válida o expiró.")
    return SimpleNamespace(id=str(sessions[token]), is_anonymous=True)


class VoteRouteTests(unittest.TestCase):
    def setUp(self):
        self.repository = FakeRepository()
        app = FastAPI()
        app.include_router(vote_router)
        app.dependency_overrides[service_repository] = lambda: self.repository
        app.dependency_overrides[identity_service] = lambda: SimpleNamespace(verify_user=users)

        async def invalid_session(_request, error):  # igual que la API: una sesión inválida es 401
            return JSONResponse(status_code=401, content={"detail": {"codigo": "sesion_invalida", "mensaje": str(error)}})

        app.add_exception_handler(InvalidSessionError, invalid_session)
        self.client = TestClient(app)
        self.url = f"/analisis/{ANALYSIS}/voto"

    def vote(self, agree, token="yo"):
        return self.client.put(self.url, json={"de_acuerdo": agree}, headers={"Authorization": f"Bearer {token}"})

    def test_un_invitado_puede_votar_y_ver_su_voto(self):
        response = self.vote(False)
        self.assertEqual((response.status_code, response.json()), (200, {"de_acuerdo": False}))
        mine = self.client.get(self.url, headers={"Authorization": "Bearer yo"})
        self.assertEqual(mine.json(), {"de_acuerdo": False})

    def test_sin_votar_todavia_no_hay_voto(self):
        self.assertEqual(self.client.get(self.url, headers={"Authorization": "Bearer yo"}).json(), {"de_acuerdo": None})

    def test_un_voto_por_persona_y_se_puede_cambiar(self):
        self.vote(True)
        self.vote(False)
        self.assertEqual(self.repository.votes, {(ANALYSIS, ME): False})

    def test_cada_persona_tiene_su_propio_voto(self):
        self.vote(True, "yo")
        self.vote(False, "otro")
        self.assertEqual(self.repository.votes, {(ANALYSIS, ME): True, (ANALYSIS, OTHER): False})
        self.assertEqual(self.client.get(self.url, headers={"Authorization": "Bearer yo"}).json(), {"de_acuerdo": True})

    def test_sin_sesion_no_se_puede_votar(self):
        for headers in ({}, {"Authorization": "Bearer ajeno"}, {"Authorization": "Basic yo"}):
            response = self.client.put(self.url, json={"de_acuerdo": True}, headers=headers)
            self.assertEqual(response.status_code, 401, headers)
        self.assertEqual(self.repository.votes, {})
        self.assertEqual(self.client.get(self.url).status_code, 401)

    def test_un_analisis_oculto_o_inexistente_no_se_vota(self):
        self.repository.votable = False
        self.assertEqual(self.vote(True).status_code, 404)
        other = self.client.put(f"/analisis/{uuid4()}/voto", json={"de_acuerdo": True}, headers={"Authorization": "Bearer yo"})
        self.assertEqual(other.status_code, 404)
        self.assertEqual(self.repository.votes, {})

    def test_el_cuerpo_se_valida(self):
        headers = {"Authorization": "Bearer yo"}
        for body in ({}, {"de_acuerdo": "tal vez"}, {"de_acuerdo": True, "usuario_id": str(OTHER)}):
            self.assertEqual(self.client.put(self.url, json=body, headers=headers).status_code, 422, body)
        self.assertEqual(self.repository.votes, {})

    def test_el_voto_siempre_es_de_la_sesion_no_de_lo_que_diga_el_cuerpo(self):
        self.client.put(self.url, json={"de_acuerdo": True, "usuario_id": str(OTHER)}, headers={"Authorization": "Bearer yo"})
        self.assertNotIn((ANALYSIS, OTHER), self.repository.votes)


class RepositoryTests(unittest.TestCase):
    def repo(self, handler):
        repository = SupabaseRepository.__new__(SupabaseRepository)
        repository.calls = []

        def request(method, path, **kwargs):
            repository.calls.append((method, path, kwargs))
            return handler(method, path, kwargs)

        repository._request = request
        return repository

    def test_guardar_un_voto_reemplaza_el_anterior(self):
        repository = self.repo(lambda *_: None)
        repository.save_vote(ANALYSIS, ME, True)
        method, path, kwargs = repository.calls[0]
        self.assertEqual((method, path, kwargs["admin"]), ("POST", "votos_acuerdo", True))
        self.assertEqual(kwargs["params"], {"on_conflict": "analisis_id,usuario_id"})
        self.assertIn("merge-duplicates", kwargs["prefer"])
        self.assertEqual({k: kwargs["body"][k] for k in ("analisis_id", "usuario_id", "de_acuerdo")},
                         {"analisis_id": str(ANALYSIS), "usuario_id": str(ME), "de_acuerdo": True})

    def test_leer_el_voto_de_una_persona(self):
        for rows, expected in (([], None), ([{"de_acuerdo": True}], True), ([{"de_acuerdo": False}], False)):
            repository = self.repo(lambda *_, rows=rows: rows)
            self.assertIs(repository.get_vote(ANALYSIS, ME), expected)
            params = dict(repository.calls[0][2]["params"])
            self.assertEqual((params["analisis_id"], params["usuario_id"]), (f"eq.{ANALYSIS}", f"eq.{ME}"))

    def test_solo_se_vota_lo_que_la_web_publica_muestra(self):
        repository = self.repo(lambda *_: [{"id": str(ANALYSIS)}])
        self.assertTrue(repository.is_votable(ANALYSIS))
        self.assertIn(("oculto", "is.false"), repository.calls[0][2]["params"])
        self.assertFalse(self.repo(lambda *_: []).is_votable(ANALYSIS))

    def test_el_conteo_calcula_a_favor_y_desacuerdo(self):
        counts = self.repo(lambda *_: [{"votos_total": 4, "votos_en_contra": 3}]).get_vote_counts(ANALYSIS)
        self.assertEqual((counts.votos_total, counts.votos_en_contra, counts.votos_a_favor, counts.desacuerdo), (4, 3, 1, 0.75))
        empty = self.repo(lambda *_: [{"votos_total": 0, "votos_en_contra": 0}]).get_vote_counts(ANALYSIS)
        self.assertIsNone(empty.desacuerdo)
        self.assertIsNone(self.repo(lambda *_: []).get_vote_counts(ANALYSIS))


class AdminOrderTests(unittest.TestCase):
    def test_orden_por_desacuerdo_y_luego_por_numero_de_votos(self):
        params = filter_params(AnalysisFilters(orden="desacuerdo"))
        self.assertIn(("order", "desacuerdo.desc.nullslast,votos_total.desc,fecha.desc,id.desc"), params)

    def test_el_panel_pide_los_votos_y_la_web_publica_no(self):
        self.assertIn("votos_total", web_select(admin=True))
        self.assertIn("votos_en_contra", web_select(admin=True))
        self.assertNotIn("votos", web_select())

    def test_el_panel_recibe_los_votos_de_cada_caso(self):
        row = {**ROW, "votos_total": 5, "votos_en_contra": 2}
        case = AdminCase(**SupabaseRepository._web_fields(dict(row), detail=False), **SupabaseRepository._admin_fields(row))
        self.assertEqual((case.votos_total, case.votos_en_contra), (5, 2))
        self.assertEqual(AdminCase(**SupabaseRepository._web_fields(dict(ROW), detail=False),
                                   **SupabaseRepository._admin_fields(dict(ROW))).votos_total, 0)

    def test_la_web_publica_nunca_recibe_los_votos(self):
        row = {**ROW, "votos_total": 5, "votos_en_contra": 2}
        dumped = PublicAnalysis(**SupabaseRepository._web_fields(dict(row), detail=False)).model_dump_json()
        self.assertNotIn("votos", dumped)

    def test_la_web_publica_no_acepta_ordenar_por_desacuerdo(self):
        app = FastAPI()
        app.include_router(public_router)
        app.dependency_overrides[service_repository] = lambda: SimpleNamespace(
            list_public_analysis=lambda *_: SimpleNamespace(elementos=[], total=0)
        )
        self.assertEqual(TestClient(app).get("/publico/analisis?orden=desacuerdo").status_code, 422)


class AdminCountsRouteTests(unittest.TestCase):
    def client(self, counts, admin=True):
        app = FastAPI()
        app.include_router(admin_router)
        app.dependency_overrides[service_repository] = lambda: SimpleNamespace(get_vote_counts=lambda _id: counts)
        role = {"role": "admin"} if admin else {}
        app.dependency_overrides[identity_service] = lambda: SimpleNamespace(
            verify_user=lambda token: SimpleNamespace(id=str(uuid4()), email="a@x.test", app_metadata=role))
        return TestClient(app)

    def test_el_panel_lee_el_conteo(self):
        from backend.schemas.votes import VoteCounts

        counts = VoteCounts(votos_total=4, votos_en_contra=3, votos_a_favor=1, desacuerdo=0.75)
        response = self.client(counts).get(f"/admin/casos/{ANALYSIS}/votos", headers={"Authorization": "Bearer t"})
        self.assertEqual(response.json(), {"votos_total": 4, "votos_en_contra": 3, "votos_a_favor": 1, "desacuerdo": 0.75})

    def test_un_caso_inexistente_es_404(self):
        self.assertEqual(self.client(None).get(f"/admin/casos/{ANALYSIS}/votos", headers={"Authorization": "Bearer t"}).status_code, 404)

    def test_quien_no_es_administrador_no_ve_el_conteo(self):
        from backend.schemas.votes import VoteCounts

        response = self.client(VoteCounts(), admin=False).get(f"/admin/casos/{ANALYSIS}/votos", headers={"Authorization": "Bearer t"})
        self.assertEqual(response.status_code, 403)


if __name__ == "__main__":
    unittest.main()
