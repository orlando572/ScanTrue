"""Caché por huella del texto (issue #10): el mismo texto con los mismos modelos no se reanaliza.

Sin Supabase, red ni pesos. Uso:
    PYTHONPATH=. bilstm/.venv/bin/python -m unittest backend.tests.test_cache_huella
"""

from hashlib import sha256
from types import SimpleNamespace
import unittest
from uuid import UUID, uuid4

from backend.api.routes import analyze as analyze_route
from backend.core.config import VerificationSettings
from backend.repositories.supabase import SupabaseDataError, SupabaseRepository
from backend.schemas.analysis import AnalysisRequest, CachedAnalysis, ModelResult, UnifiedResult
from backend.services.analysis import AnalysisService
from backend.services.verification.worker import VerificationWorker
from backend.tests.test_analysis_combination import (
    FakeBilstm, FakeMbert, FakeMbertPolicy, combination,
)

TEXT = " ".join(["palabra"] * 120)
SETTINGS = VerificationSettings(enabled=True, max_attempts=3, since=None)


class Bilstm(FakeBilstm):
    version = "B"


class Mbert(FakeMbert):
    version = "M"


def service(bilstm=None, mbert=None, **changes) -> AnalysisService:
    return AnalysisService(
        bilstm or Bilstm(0.7), mbert_predictor=mbert or Mbert(0.9),
        mbert_text_policy=FakeMbertPolicy(150), combination=combination(**changes),
    )


class MemoryRepository:
    """Guarda los análisis en memoria con la misma lógica de búsqueda que la base."""

    def __init__(self) -> None:
        self.rows: list[dict] = []
        self.enqueued: list[UUID] = []

    def create_analysis(self, **values):
        analysis_id = uuid4()
        self.rows.append({"id": analysis_id, **values})
        return analysis_id

    def find_cached_analysis(self, entry_hash, models_hash):
        for row in reversed(self.rows):
            if row["cache_key"] == (entry_hash, models_hash):
                response = row["response"]
                return CachedAnalysis(
                    id=row["id"], text=row["text"], truncated=row["truncated"],
                    comparacion=response.comparacion,
                    resultados={n: r for n, r in response.resultados.items() if r.estado == "ok"},
                    resultado_unificado=response.resultado_unificado,
                    model_texts=row["model_texts"],
                )
        return None

    def enqueue_verification(self, analysis_id):
        self.enqueued.append(analysis_id)
        return True


class RouteTests(unittest.TestCase):
    def setUp(self):
        self.repository = MemoryRepository()
        self.user = uuid4()
        self.identity = SimpleNamespace(verify_user=lambda _t: SimpleNamespace(id=str(self.user)))

    def post(self, svc, texto=TEXT):
        request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(
            analysis_service=svc, verification_settings=SETTINGS)))
        return analyze_route(AnalysisRequest(texto=texto), request, "t", self.identity, self.repository)

    def test_el_segundo_analisis_sale_de_la_cache_sin_llamar_a_los_modelos(self):
        bilstm, mbert = Bilstm(0.7), Mbert(0.9)
        svc = service(bilstm, mbert)
        first = self.post(svc)
        calls = len(bilstm.seen), len(mbert.seen)
        second = self.post(svc)
        self.assertFalse(first.desde_cache)
        self.assertTrue(second.desde_cache)
        self.assertEqual((len(bilstm.seen), len(mbert.seen)), calls)
        self.assertNotEqual(first.id, second.id)
        self.assertEqual(second.resultado_unificado, first.resultado_unificado)
        self.assertEqual(second.resultados["bilstm"].version, "B")
        self.assertEqual(second.comparacion, first.comparacion)

    def test_la_entrada_de_historial_apunta_al_resultado_guardado(self):
        svc = service()
        first = self.post(svc)
        self.post(svc)
        original, copy = self.repository.rows
        self.assertIsNone(original["cache_de"])
        self.assertEqual(copy["cache_de"], first.id)
        self.assertEqual(copy["text_hash"], original["text_hash"])
        self.assertEqual(copy["text"], original["text"])
        self.assertEqual(copy["model_texts"], original["model_texts"])
        self.assertEqual(copy["cache_key"], original["cache_key"])

    def test_espacios_distintos_cuentan_como_el_mismo_texto(self):
        svc = service()
        self.post(svc)
        self.assertTrue(self.post(svc, texto="  " + TEXT.replace(" ", "  ", 3) + "\n").desde_cache)

    def test_otro_texto_se_analiza(self):
        svc = service()
        self.post(svc)
        self.assertFalse(self.post(svc, texto=TEXT + " distinto").desde_cache)

    def test_al_activar_otra_version_de_un_modelo_se_vuelve_a_analizar(self):
        self.post(service())
        nuevo = Mbert(0.2)
        nuevo.version = "M2"
        resultado = self.post(service(mbert=nuevo))
        self.assertFalse(resultado.desde_cache)
        self.assertEqual(len(nuevo.seen), 1)
        # Con la versión nueva ya guardada, el siguiente análisis sí sale de la caché.
        self.assertTrue(self.post(service(mbert=nuevo)).desde_cache)

    def test_otra_combinacion_o_otro_modelo_retirado_invalidan_la_cache(self):
        self.post(service())
        self.assertFalse(self.post(service(version="otra")).desde_cache)
        solo_bilstm = AnalysisService(Bilstm(0.7), combination=combination())
        self.assertFalse(self.post(solo_bilstm).desde_cache)

    def test_un_resultado_parcial_no_se_reutiliza(self):
        class Roto(Mbert):
            def predict(self, text):
                raise RuntimeError("sin memoria")

        with self.assertLogs("backend.services.analysis", level="ERROR"):
            self.post(service(mbert=Roto(0.9)))
        self.assertIsNone(self.repository.rows[0]["cache_key"])
        self.assertFalse(self.post(service()).desde_cache)

    def test_sin_version_declarada_no_hay_cache(self):
        class SinVersion(FakeBilstm):
            pass

        svc = AnalysisService(SinVersion(0.7), combination=combination())
        self.assertIsNone(svc.cache_key(AnalysisRequest(texto=TEXT)))
        self.post(svc)
        self.assertFalse(self.post(svc).desde_cache)

    def test_si_la_cache_falla_se_analiza_con_los_modelos(self):
        bilstm = Bilstm(0.7)
        svc = service(bilstm)

        def boom(*_args):
            raise SupabaseDataError(500)

        self.repository.find_cached_analysis = boom
        with self.assertLogs("backend.api.routes", level="WARNING"):
            response = self.post(svc)
        self.assertFalse(response.desde_cache)
        self.assertEqual(len(bilstm.seen), 1)

    def test_la_verificacion_se_encola_y_se_copia_sin_llamar_al_llm(self):
        svc = service()
        self.post(svc)
        second = self.post(svc)
        self.assertEqual(self.repository.enqueued[-1], second.id)

        class Queue:
            def claim_verification(self, *_args):
                return second.id

            def copy_verification(self, analysis_id, prompt_version=None):
                return True  # el mismo hash_texto ya tiene una verificación vigente

        llamadas = []
        worker = VerificationWorker(
            Queue(), SETTINGS, process=lambda analysis_id: llamadas.append(analysis_id))
        self.assertTrue(worker.process_one())
        self.assertEqual(llamadas, [])


class RepositoryTests(unittest.TestCase):
    def repo(self, handler):
        repository = SupabaseRepository.__new__(SupabaseRepository)
        repository.calls = []

        def request(method, path, **kwargs):
            repository.calls.append((method, path, kwargs))
            return handler(method, path, kwargs)

        repository._request = request
        return repository

    def create(self, repository, **extra):
        svc = service()
        outcome = svc.analyze(AnalysisRequest(texto=TEXT))
        return repository.create_analysis(
            user_id=uuid4(), url=None, text=outcome.text,
            text_hash=sha256(outcome.text.encode()).hexdigest(), response=outcome.response,
            cache_key=outcome.cache_key, **extra,
        ), outcome

    def test_guarda_la_huella_con_la_funcion_nueva(self):
        repository = self.repo(lambda *_: str(uuid4()))
        origin = uuid4()
        _, outcome = self.create(repository, cache_de=origin)
        _, path, kwargs = repository.calls[0]
        self.assertEqual(path, "rpc/crear_analisis_con_huella")
        body = kwargs["body"]
        self.assertEqual((body["p_huella_entrada"], body["p_huella_modelos"]), outcome.cache_key)
        self.assertEqual(body["p_cache_de"], str(origin))
        self.assertEqual(outcome.cache_key[0], sha256(TEXT.encode()).hexdigest())
        self.assertIn("bilstm=B;mbert=M;combinacion=prueba", outcome.cache_key[1])

    def test_sin_la_migracion_011_se_guarda_como_antes(self):
        def handler(method, path, kwargs):
            if path.endswith("con_huella"):
                raise SupabaseDataError(404)
            return str(uuid4())

        repository = self.repo(handler)
        self.create(repository)
        self.assertEqual([c[1] for c in repository.calls],
                         ["rpc/crear_analisis_con_huella", "rpc/crear_analisis_con_fragmentos"])
        self.assertNotIn("p_huella_entrada", repository.calls[1][2]["body"])

    def test_busca_por_huella_de_texto_y_de_modelos(self):
        row = {
            "id": str(uuid4()), "texto": "t", "texto_recortado": True, "comparacion": "coinciden",
            "resultado_unificado": UnifiedResult(
                probabilidad_falsa=0.8, modelos_utilizados=["bilstm"],
                pesos_aplicados={"bilstm": 1, "mbert": 0}).model_dump(),
            "resultados_modelo": [{"modelo": "bilstm", "version": "B", "clase": "falsa",
                                   "probabilidad_falsa": 0.8, "tokens_leidos": 120,
                                   "texto_modelo": "t"}],
        }
        repository = self.repo(lambda *_: [row])
        cached = repository.find_cached_analysis("h", "m")
        params = repository.calls[0][2]["params"]
        self.assertEqual((params["huella_entrada"], params["huella_modelos"]), ("eq.h", "eq.m"))
        self.assertTrue(repository.calls[0][2]["admin"])
        self.assertIsInstance(cached.resultados["bilstm"], ModelResult)
        self.assertEqual(cached.model_texts, {"bilstm": "t"})
        self.assertTrue(cached.truncated)
        self.assertIsNone(self.repo(lambda *_: []).find_cached_analysis("h", "m"))

    def test_sin_las_columnas_de_la_migracion_no_hay_cache(self):
        def handler(*_):
            raise SupabaseDataError(400)

        self.assertIsNone(self.repo(handler).find_cached_analysis("h", "m"))


if __name__ == "__main__":
    unittest.main()
