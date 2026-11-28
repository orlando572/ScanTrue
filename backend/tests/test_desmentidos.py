"""Desmentidos recientes de la portada (issue #13): endpoint y lectura de los casos."""

from datetime import datetime, timezone
import unittest
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.api.dependencies import service_repository
from backend.api.public_routes import router as public_router
from backend.repositories.supabase import REFUTED_DAYS, SupabaseDataError, SupabaseRepository
from backend.schemas.public import PublicRefuted, PublicRefutedPage

NOW = datetime(2026, 11, 28, 12, 0, tzinfo=timezone.utc)


def row(analysis_id, text="Una noticia falsa.", **extra):
    return {
        "id": str(analysis_id),
        "fecha": NOW.isoformat(),
        "usuario_id": str(uuid4()),  # la columna existe en la tabla, pero la web nunca la pide
        "url": "https://usuario:clave@www.noticias.example.com/nota?token=secreto#parte",
        "texto": text,
        "texto_original": text,
        "fragmentos": [text],
        "texto_recortado": False,
        "hash_texto": "a" * 64,
        "resultado_unificado": {
            "probabilidad_falsa": 0.91, "modelos_utilizados": ["bilstm", "mbert"],
            "pesos_aplicados": {"bilstm": 0.3, "mbert": 0.7},
        },
        "comparacion": "coinciden",
        "estado_blockchain": "pendiente",
        "hash_transaccion": None,
        "oculto": False,
        "resultados_modelo": [
            {"modelo": "bilstm", "version": "B", "clase": "falsa", "probabilidad_falsa": 0.9,
             "tokens_leidos": 8},
            {"modelo": "mbert", "version": "M", "clase": "falsa", "probabilidad_falsa": 0.92,
             "tokens_leidos": 12},
        ],
        "verificaciones_web": None,
        **extra,
    }


class RepositoryTests(unittest.TestCase):
    def repo(self, handler):
        repository = SupabaseRepository.__new__(SupabaseRepository)
        repository.calls = []

        def request(method, path, **kwargs):
            repository.calls.append((method, path, kwargs))
            return handler(method, path, kwargs)

        repository._request = request
        return repository

    def test_conserva_el_orden_y_el_recuento_que_calcula_la_base(self):
        first, second, third = uuid4(), uuid4(), uuid4()
        ranking = [
            {"analisis_id": str(first), "consultas": 9},
            {"analisis_id": str(second), "consultas": 4},
            {"analisis_id": str(third), "consultas": 1},
        ]
        # PostgREST devuelve las filas en el orden que quiera: el de la lista lo da el ranking.
        rows = [row(third), row(first), row(second)]
        repository = self.repo(lambda method, path, _kw: ranking if method == "POST" else rows)

        page = repository.list_refuted(6)

        self.assertEqual([item.id for item in page.elementos], [first, second, third])
        self.assertEqual([item.consultas for item in page.elementos], [9, 4, 1])

    def test_pide_los_ultimos_30_dias_y_solo_casos_visibles(self):
        case = uuid4()
        repository = self.repo(
            lambda method, path, _kw: [{"analisis_id": str(case), "consultas": 2}]
            if method == "POST" else [row(case)])

        repository.list_refuted(5)

        # Tercera consulta (issue #20): el estado «Comprobada» de los casos de la página.
        (method, path, kwargs), (get_method, get_path, get_kwargs), (_, state_path, state_kwargs) = (
            repository.calls
        )
        self.assertEqual((state_path, state_kwargs["params"]["id"]), ("analisis", f"in.({case})"))
        self.assertEqual((method, path), ("POST", "rpc/desmentidos_recientes"))
        self.assertEqual(kwargs["body"], {"p_limite": 5, "p_dias": REFUTED_DAYS})
        self.assertEqual(REFUTED_DAYS, 30)
        self.assertTrue(kwargs["admin"])
        self.assertEqual((get_method, get_path), ("GET", "analisis"))
        params = dict(get_kwargs["params"])
        self.assertEqual(params["oculto"], "is.false")
        self.assertEqual(params["id"], f"in.({case})")
        self.assertNotIn("usuario_id", params["select"])

    def test_un_caso_que_se_oculto_entre_las_dos_lecturas_no_sale(self):
        visible, hidden = uuid4(), uuid4()
        ranking = [
            {"analisis_id": str(hidden), "consultas": 7},
            {"analisis_id": str(visible), "consultas": 3},
        ]
        repository = self.repo(
            lambda method, path, _kw: ranking if method == "POST" else [row(visible)])

        page = repository.list_refuted(6)

        self.assertEqual([item.id for item in page.elementos], [visible])

    def test_la_respuesta_no_lleva_datos_del_usuario(self):
        case = uuid4()
        source = row(case)
        repository = self.repo(
            lambda method, path, _kw: [{"analisis_id": str(case), "consultas": 2}]
            if method == "POST" else [source])

        text = repository.list_refuted(6).model_dump_json()

        self.assertNotIn("usuario_id", text)
        self.assertNotIn(source["usuario_id"], text)
        self.assertNotIn("secreto", text)  # la URL sale sin credenciales ni consulta

    def test_sin_desmentidos_no_lee_los_casos(self):
        repository = self.repo(lambda *_: [])
        self.assertEqual(repository.list_refuted(6), PublicRefutedPage(elementos=[]))
        self.assertEqual(len(repository.calls), 1)

    def test_sin_la_migracion_012_la_lista_queda_vacia(self):
        def handler(*_):
            raise SupabaseDataError(404)

        repository = self.repo(handler)
        self.assertEqual(repository.list_refuted(6), PublicRefutedPage(elementos=[]))

    def test_otro_error_de_supabase_no_se_oculta(self):
        def handler(*_):
            raise SupabaseDataError(500)

        with self.assertRaises(SupabaseDataError):
            self.repo(handler).list_refuted(6)


class FakeRepository:
    def __init__(self):
        self.limit = None

    def list_refuted(self, limit):
        self.limit = limit
        fields = SupabaseRepository._web_fields(row(uuid4()), detail=False)
        return PublicRefutedPage(elementos=[PublicRefuted(**fields, consultas=3)])


class RouteTests(unittest.TestCase):
    def setUp(self):
        self.repository = FakeRepository()
        app = FastAPI()
        app.include_router(public_router)
        app.dependency_overrides[service_repository] = lambda: self.repository
        self.client = TestClient(app)

    def test_es_publico_y_devuelve_las_consultas(self):
        response = self.client.get("/publico/desmentidos")  # sin sesión
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["elementos"][0]["consultas"], 3)
        self.assertNotIn("usuario_id", response.text)
        self.assertEqual(self.repository.limit, 6)

    def test_el_limite_se_valida(self):
        self.assertEqual(self.client.get("/publico/desmentidos?limite=3").status_code, 200)
        self.assertEqual(self.repository.limit, 3)
        for limite in (0, 21, "x"):
            self.assertEqual(
                self.client.get(f"/publico/desmentidos?limite={limite}").status_code, 422)

    def test_no_choca_con_el_detalle_de_un_analisis(self):
        # «desmentidos» no es un id: la ruta del detalle sigue pidiendo un UUID.
        self.assertEqual(self.client.get("/publico/analisis/desmentidos").status_code, 422)


if __name__ == "__main__":
    unittest.main()
