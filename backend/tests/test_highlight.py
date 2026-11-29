"""Palabras resaltadas (issue #21): oclusión, ponderación de los dos modelos y ruta. Sin cargar pesos.

Uso:
    PYTHONPATH=. backend/.venv/Scripts/python.exe -m unittest backend.tests.test_highlight
"""

from types import SimpleNamespace
import unittest
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.api.dependencies import identity_service, service_repository
from backend.api.highlight_routes import router as highlight_router
from backend.services.analysis import AnalysisService, InvalidAnalysisInput
from backend.services.highlight import Highlighter, word_spans
from backend.tests.test_analysis_combination import FakeBilstm, FakeMbertPolicy, combination

ANALYSIS = uuid4()
# Más de 100 palabras: es el mínimo que acepta el análisis.
FILLER = " ".join(f"palabra{i}" for i in range(110))


def news(*extra: str) -> str:
    return " ".join([*extra, FILLER])


class Weighted:
    """Margen fijo por palabra «clave»: cada una suma su valor al margen del texto."""

    def __init__(self, scores: dict[str, float], limit: int | None = None) -> None:
        self.scores = scores
        self.calls = 0
        self.limit = limit
        self.max_len = limit or 192

    def margins(self, texts):
        self.calls += 1
        return [sum(self.scores.get(word, 0.0) for word in text.split()) for text in texts]


class FakeBilstmModel(FakeBilstm, Weighted):
    def __init__(self, scores, limit=192):
        FakeBilstm.__init__(self)
        Weighted.__init__(self, scores, limit)


class FakeMbertModel(FakeBilstm, Weighted):
    def __init__(self, scores):
        FakeBilstm.__init__(self)
        Weighted.__init__(self, scores)
        self.version = "M"


def service(bilstm=None, mbert=None, limit=None, weights=None) -> AnalysisService:
    policy = FakeMbertPolicy(limit if limit is not None else 10_000) if mbert is not None else None
    changes = {"weights": weights} if weights else {}
    return AnalysisService(bilstm, mbert, policy, combination(**changes))


class WordSpanTests(unittest.TestCase):
    def test_las_posiciones_son_las_del_texto_original(self):
        text = "Él dijo: «¡Ñandú!», y se fue… ¿Cómo? 3,5 %  (sí)"
        spans = word_spans(text)
        self.assertEqual([text[a:b] for a, b in spans],
                         ["Él", "dijo:", "«¡Ñandú!»,", "y", "se", "fue…", "¿Cómo?", "3,5", "%", "(sí)"])

    def test_texto_vacio_o_solo_espacios_no_tiene_palabras(self):
        self.assertEqual(word_spans("  \n "), [])


class OcclusionTests(unittest.TestCase):
    def test_la_palabra_que_empuja_hacia_falso_pesa_positivo(self):
        text = news("mentira")
        model = FakeMbertModel({"mentira": 4.0})
        result = Highlighter().compute(service(mbert=model), text)
        weights = {text[w.inicio:w.fin]: w.peso for w in result.palabras}
        # Quitarla baja el margen 4,0; con un solo modelo pesa 1 y la temperatura es 2.
        self.assertAlmostEqual(weights["mentira"], 4.0 / 2.0, places=5)
        self.assertTrue(all(peso == 0 for palabra, peso in weights.items() if palabra != "mentira"))

    def test_la_palabra_que_empuja_hacia_verdadero_pesa_negativo(self):
        text = news("verificado")
        result = Highlighter().compute(service(mbert=FakeMbertModel({"verificado": -3.0})), text)
        weights = {text[w.inicio:w.fin]: w.peso for w in result.palabras}
        self.assertAlmostEqual(weights["verificado"], -3.0 / 2.0, places=5)

    def test_los_dos_modelos_se_combinan_como_el_resultado_unificado(self):
        text = news("mentira")
        bilstm, mbert = FakeBilstmModel({"mentira": 5.0}), FakeMbertModel({"mentira": 3.0})
        result = Highlighter().compute(service(bilstm, mbert), text)
        weight = next(w.peso for w in result.palabras if text[w.inicio:w.fin] == "mentira")
        # Σ peso · Δmargen / T con los pesos 0,2 / 0,8 y las temperaturas 8 / 2 de la prueba.
        self.assertAlmostEqual(weight, 0.2 * 5.0 / 8.0 + 0.8 * 3.0 / 2.0, places=5)
        self.assertEqual(result.modelos, ["bilstm", "mbert"])

    def test_las_posiciones_apuntan_a_las_palabras_del_original(self):
        text = news("Él", "dijo:", "«¡Ñandú!»")
        result = Highlighter().compute(service(mbert=FakeMbertModel({"dijo:": 1.0})), text)
        for word in result.palabras:
            self.assertEqual(text[word.inicio:word.fin], text.split()[result.palabras.index(word)])
        self.assertEqual(text[result.palabras[2].inicio:result.palabras[2].fin], "«¡Ñandú!»")

    def test_el_recorte_deja_sin_peso_lo_que_el_modelo_no_leyo(self):
        text = news("mentira")
        model = FakeMbertModel({"mentira": 4.0})
        result = Highlighter().compute(service(mbert=model, limit=50), text)
        self.assertEqual(len(result.palabras), 50)
        self.assertEqual(result.leido_hasta, word_spans(text)[49][1])
        # Quitar una palabra no mete en la ventana otra de más allá del recorte.
        self.assertTrue(all(peso == 0 for peso in (w.peso for w in result.palabras[1:])))

    def test_cada_modelo_recorta_por_su_cuenta(self):
        text = news("mentira")
        # BETO lee 40 palabras y el BiLSTM 192: se pesan las 110 + 1 que lee el más largo.
        result = Highlighter().compute(
            service(FakeBilstmModel({"mentira": 2.0}), FakeMbertModel({"mentira": 2.0}), limit=40), text)
        self.assertEqual(len(result.palabras), 111)

    def test_la_escala_es_el_mayor_peso_en_valor_absoluto(self):
        text = news("mentira", "verdad")
        result = Highlighter().compute(
            service(mbert=FakeMbertModel({"mentira": 4.0, "verdad": -6.0})), text)
        self.assertAlmostEqual(result.escala, 3.0, places=5)

    def test_un_texto_corto_no_se_resalta(self):
        with self.assertRaises(InvalidAnalysisInput):
            Highlighter().compute(service(mbert=FakeMbertModel({})), "pocas palabras")

    def test_el_segundo_pedido_sale_de_la_cache(self):
        text = news("mentira")
        model = FakeMbertModel({"mentira": 4.0})
        highlighter, svc = Highlighter(), service(mbert=model)
        first = highlighter.compute(svc, text)
        calls = model.calls
        self.assertIs(highlighter.compute(svc, text), first)
        self.assertEqual(model.calls, calls)


class FakeRepository:
    def __init__(self, text: str | None, hidden: bool = False) -> None:
        self.text, self.hidden = text, hidden

    def get_public_analysis(self, analysis_id):
        if self.hidden or analysis_id != ANALYSIS:
            return None
        return SimpleNamespace(texto_original=self.text, texto=self.text)


class RouteTests(unittest.TestCase):
    def client(self, repository, analysis_service):
        app = FastAPI()
        app.include_router(highlight_router)
        app.state.analysis_service = analysis_service
        app.dependency_overrides[service_repository] = lambda: repository
        app.dependency_overrides[identity_service] = lambda: SimpleNamespace(
            verify_user=lambda token: SimpleNamespace(id=str(uuid4())))
        return TestClient(app)

    def get(self, client, analysis_id=ANALYSIS, token="yo"):
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        return client.get(f"/analisis/{analysis_id}/resaltado", headers=headers)

    def test_devuelve_las_palabras_con_sus_posiciones(self):
        text = news("mentira")
        client = self.client(FakeRepository(text), service(mbert=FakeMbertModel({"mentira": 4.0})))
        response = self.get(client)
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["texto"], text)
        first = body["palabras"][0]
        self.assertEqual(text[first["inicio"]:first["fin"]], "mentira")
        self.assertGreater(first["peso"], 0)
        self.assertEqual(body["modelos"], ["mbert"])

    def test_sin_sesion_es_401(self):
        client = self.client(FakeRepository(news()), service(mbert=FakeMbertModel({})))
        self.assertEqual(self.get(client, token=None).status_code, 401)

    def test_un_analisis_oculto_o_inexistente_es_404(self):
        svc = service(mbert=FakeMbertModel({}))
        self.assertEqual(self.get(self.client(FakeRepository(news(), hidden=True), svc)).status_code, 404)
        self.assertEqual(self.get(self.client(FakeRepository(news()), svc), analysis_id=uuid4()).status_code, 404)

    def test_sin_modelos_cargados_es_503(self):
        self.assertEqual(self.get(self.client(FakeRepository(news()), None)).status_code, 503)

    def test_un_texto_corto_es_422(self):
        client = self.client(FakeRepository("pocas palabras"), service(mbert=FakeMbertModel({})))
        response = self.get(client)
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json()["detail"]["codigo"], "texto_insuficiente")


if __name__ == "__main__":
    unittest.main()
