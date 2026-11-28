"""Verificación ligera: consulta, Tavily, LLM, validación y proveedores. Sin red (mocks de HTTP)."""

import json
import os
import unittest
from datetime import date
from types import SimpleNamespace
from unittest import mock
from uuid import uuid4

import httpx

from backend.core.config import LlmSettings, SearchSettings
from backend.services.llm_client import LlmClient, LlmInvalidResponse, LlmUnavailable, parse_json_object
from backend.services.verification import verificador as ver
from backend.services.verification.busqueda import BusquedaError, Buscador, armar_consulta
from backend.services.verification.proveedores import PRESETS
from backend.services.verification.sitios import SITIOS
from backend.services.verification.worker import VerificationSettings, VerificationWorker

NOTICIA = "El gobierno anunció que el sol subirá el 50 % mañana. Los economistas lo desmienten."
TAVILY = {"results": [
    {"title": "Sol estable", "url": "https://www.rpp.pe/a", "content": "x " * 400, "published_date": "2026-11-20"},
    {"title": "BCR aclara", "url": "https://andina.pe/b", "content": "El BCR dijo que no habrá alza."},
]}
CLAVE = "clave-secreta-de-prueba"


def llm_con(respuestas, **kw):
    """LlmClient cuyo HTTP devuelve `respuestas` en orden (httpx.Response, dict o texto)."""
    pedidos = []
    cola = list(respuestas)

    def handler(request):
        pedidos.append(json.loads(request.content))
        item = cola.pop(0)
        if isinstance(item, httpx.Response):
            return item
        content = item if isinstance(item, str) else json.dumps(item)
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

    settings = LlmSettings("http://llm.test/v1", "m", CLAVE, 5.0, "groq")
    client = LlmClient(settings, transport=httpx.MockTransport(handler), sleep=lambda s: pedidos.append(("sleep", s)), **kw)
    return client, pedidos


def buscador_con(payload, status=200, capturar=None):
    def handler(request):
        if capturar is not None:
            capturar.append(request)
        return httpx.Response(status, json=payload)
    return Buscador(SearchSettings("tvly-x", 5.0), transport=httpx.MockTransport(handler))


class Repo:
    def __init__(self, texto=NOTICIA):
        self.texto = texto

    def analysis_text(self, _id):
        return self.texto


VALIDO = {"veredicto": "falsa", "explicacion": "Es falso: el BCR dice que no habrá alza.",
          "fuentes": [{"n": 2, "postura": "desmiente"}]}


class ConsultaTests(unittest.TestCase):
    def test_limpia_ruido_y_salta_ganchos(self):
        texto = ("¡ATENCIÓN! 🚨 Urgente\nCompartir\nPor Redacción\nLee también: otra nota\n28 de noviembre de 2026\n"
                 "Comparte antes de que lo borren. ¡Urgente! El Minsa confirmó 20 casos de dengue en Piura. "
                 "Más info en https://minsa.gob.pe/x y www.foo.com. Las clases seguirán normales.")
        consulta = armar_consulta(texto)
        self.assertTrue(consulta.startswith("El Minsa confirmó 20 casos de dengue en Piura."))
        for ruido in ("http", "www", "🚨", "Compartir", "Redacción", "Lee también", "noviembre", "lo borren", "Urgente"):
            self.assertNotIn(ruido, consulta)

    def test_largo_maximo_y_corte_por_frases(self):
        frase = "Una frase corta de prueba número uno aquí."
        consulta = armar_consulta(" ".join([frase] * 20))
        self.assertLessEqual(len(consulta), 250)
        self.assertTrue(consulta.endswith("aquí."))
        self.assertLessEqual(len(armar_consulta("palabra " * 200)), 250)

    def test_sin_contenido(self):
        self.assertEqual(armar_consulta("¡Urgente!\nCompartir"), "")


class BuscadorTests(unittest.TestCase):
    def test_pide_a_tavily_solo_consulta_y_dominios(self):
        vistos = []
        resultados = buscador_con(TAVILY, capturar=vistos).buscar("consulta")
        pedido = vistos[0]
        self.assertEqual(str(pedido.url), "https://api.tavily.com/search")
        self.assertEqual(pedido.headers["authorization"], "Bearer tvly-x")
        cuerpo = json.loads(pedido.content)
        self.assertEqual((cuerpo["query"], cuerpo["search_depth"], cuerpo["max_results"]), ("consulta", "basic", 5))
        self.assertEqual(cuerpo["include_domains"], SITIOS)
        self.assertEqual(len(SITIOS), 10)
        self.assertEqual([r.dominio for r in resultados], ["rpp.pe", "andina.pe"])
        self.assertLessEqual(len(resultados[0].extracto), 400)
        self.assertEqual(resultados[0].fecha, "2026-11-20")
        self.assertIsNone(resultados[1].fecha)

    def test_fechas_a_iso(self):
        from backend.services.verification.busqueda import normalizar_fecha
        for valor, esperado in (("Fri, 09 Jun 2023 00:27:41 GMT", "2023-06-09"), ("2026-11-20", "2026-11-20"),
                                ("2026-11-20T10:00:00Z", "2026-11-20"), ("ayer", None), (None, None), ("", None)):
            self.assertEqual(normalizar_fecha(valor), esperado, valor)
        payload = {"results": [{"title": "T", "url": "https://rpp.pe/a", "content": "c",
                                "published_date": "Fri, 09 Jun 2023 00:27:41 GMT"}]}
        self.assertEqual(buscador_con(payload).buscar("q")[0].fecha, "2023-06-09")

    def test_descarta_duplicados_por_dominio_y_titulo(self):
        fila = lambda url, titulo: {"title": titulo, "url": url, "content": "c"}
        payload = {"results": [fila("https://rpp.pe/a", "Alza del sol"), fila("https://www.rpp.pe/b", " ALZA  del sol "),
                               fila("https://rpp.pe/a", "Otro"), fila("https://andina.pe/c", "Alza del sol")]}
        res = buscador_con(payload).buscar("q")
        self.assertEqual([(r.n, r.url) for r in res], [(1, "https://rpp.pe/a"), (2, "https://andina.pe/c")])

    def test_errores(self):
        with self.assertRaises(BusquedaError) as e:
            buscador_con({}, status=401).buscar("x")
        self.assertEqual(e.exception.code, "no_autorizado")
        with self.assertRaises(BusquedaError):
            buscador_con({}, status=500).buscar("x")


class VerificadorTests(unittest.TestCase):
    def verificador(self, respuestas, tavily=TAVILY):
        llm, pedidos = llm_con(respuestas)
        return ver.Verificador(Repo(), llm, buscador_con(tavily)), pedidos

    def test_cero_resultados_no_llama_al_llm(self):
        v, pedidos = self.verificador([], tavily={"results": []})
        out = v(uuid4())
        self.assertEqual((out.conclusion, out.claims, out.sources, out.model), ("no_comprobada", [], [], None))
        self.assertEqual(pedidos, [])

    def test_json_valido_se_guarda(self):
        v, pedidos = self.verificador([VALIDO])
        out = v(uuid4())
        self.assertEqual((out.conclusion, out.prompt_version, out.model), ("falsa", "ligera-v3", "groq/m"))
        self.assertEqual(out.claims, [])
        self.assertEqual(out.summary, VALIDO["explicacion"])
        self.assertEqual(out.sources, [{
            "id": 2, "titulo": "BCR aclara", "url": "https://andina.pe/b", "dominio": "andina.pe",
            "fecha": None, "extracto": "El BCR dijo que no habrá alza.", "postura": "desmiente"}])
        usuario = pedidos[0]["messages"][1]["content"]
        self.assertTrue(usuario.startswith(f"FECHA DE HOY: {date.today().isoformat()}\n"))
        self.assertIn("otra fecha", pedidos[0]["messages"][0]["content"])
        self.assertIn("[1] Sol estable — rpp.pe — 2026-11-20 — ", usuario)
        self.assertIn("[2] BCR aclara — andina.pe — sin fecha — ", usuario)
        self.assertIn("solo", pedidos[0]["messages"][0]["content"].lower())

    def test_json_invalido_reintenta_una_vez_y_luego_falla(self):
        v, pedidos = self.verificador(["no es json", VALIDO])
        self.assertEqual(v(uuid4()).conclusion, "falsa")
        self.assertEqual(len(pedidos), 2)
        v, pedidos = self.verificador(["no es json", {"veredicto": "quizás", "explicacion": "x"}])
        with self.assertRaises(LlmInvalidResponse) as e:
            v(uuid4())
        self.assertEqual((e.exception.code, len(pedidos)), ("salida_invalida", 2))

    def test_fuente_inexistente_se_descarta(self):
        v, _ = self.verificador([{**VALIDO, "fuentes": [{"n": 9, "postura": "confirma"}, {"n": 1, "postura": "raro"}, {"n": True}]}])
        out = v(uuid4())
        self.assertEqual([(s["id"], s["postura"]) for s in out.sources], [(1, None)])

    def test_veredicto_sin_fuentes_valida_pasa_a_no_comprobada(self):
        for veredicto in ("verdadera", "falsa", "enganosa"):
            v, _ = self.verificador([{**VALIDO, "veredicto": veredicto, "fuentes": [{"n": 7}]}])
            out = v(uuid4())
            self.assertEqual((out.conclusion, out.sources), ("no_comprobada", []))
        v, _ = self.verificador([{"veredicto": "no_comprobada", "explicacion": "No alcanza.", "fuentes": []}])
        self.assertEqual(v(uuid4()).summary, "No alcanza.")

    def test_explicacion_se_recorta(self):
        v, _ = self.verificador([{**VALIDO, "explicacion": "palabra " * 100}])
        self.assertLessEqual(len(v(uuid4()).summary), 301)

    def test_analisis_borrado(self):
        v = ver.Verificador(Repo(None), None, None)
        with self.assertRaises(ver.AnalysisNotFound):
            v(uuid4())

    def test_una_falla_de_tavily_se_propaga_con_codigo(self):
        v = ver.Verificador(Repo(), None, buscador_con({}, status=503))
        with self.assertRaises(BusquedaError):
            v(uuid4())


class ClienteLlmTests(unittest.TestCase):
    def test_json_object_y_clave_en_cabecera(self):
        llm, pedidos = llm_con([{"a": 1}])
        self.assertEqual(llm.complete_json("s", "u"), {"a": 1})
        self.assertEqual(pedidos[0]["response_format"], {"type": "json_object"})
        self.assertEqual([m["role"] for m in pedidos[0]["messages"]], ["system", "user"])

    def test_sin_response_format_ante_400(self):
        llm, pedidos = llm_con([httpx.Response(400, json={"error": "no"}), {"a": 1}, {"b": 2}])
        self.assertEqual(llm.complete_json("s", "u"), {"a": 1})
        self.assertNotIn("response_format", pedidos[1])
        llm.complete_json("s", "u")  # recuerda que no lo admite
        self.assertNotIn("response_format", pedidos[2])

    def test_reintenta_429_respetando_retry_after(self):
        llm, pedidos = llm_con([httpx.Response(429, headers={"Retry-After": "3"}), {"a": 1}])
        self.assertEqual(llm.complete_json("s", "u"), {"a": 1})
        self.assertIn(("sleep", 3.0), pedidos)

    def test_5xx_agota_reintentos_y_401_no(self):
        llm, pedidos = llm_con([httpx.Response(503)] * 3)
        with self.assertRaises(LlmUnavailable) as e:
            llm.complete_json("s", "u")
        self.assertEqual((e.exception.code, len([p for p in pedidos if isinstance(p, dict)])), ("llm_no_disponible", 3))
        llm, _ = llm_con([httpx.Response(401)])
        with self.assertRaises(LlmUnavailable) as e:
            llm.complete_json("s", "u")
        self.assertEqual(e.exception.code, "no_autorizado")
        self.assertNotIn(CLAVE, str(e.exception))

    def test_parseo_robusto(self):
        self.assertEqual(parse_json_object('```json\n{"a": 1}\n```'), {"a": 1})
        self.assertEqual(parse_json_object('Claro: {"a": {"b": 2}} fin'), {"a": {"b": 2}})
        for malo in ("", "sin llaves", "[1]", "{roto"):
            with self.assertRaises(LlmInvalidResponse):
                parse_json_object(malo)


class ProveedoresTests(unittest.TestCase):
    def env(self, **valores):
        base = {k: "" for k in ("LLM_PROVIDER", "LLM_API_KEY", "LLM_MODEL", "LLM_BASE_URL", "LLM_TIMEOUT", "SEARCH_API_KEY", "SEARCH_PROVIDER")}
        return mock.patch.dict(os.environ, {**base, **valores})

    def test_presets(self):
        for nombre, preset in PRESETS.items():
            if nombre == "local":
                continue
            with self.env(LLM_PROVIDER=nombre, LLM_API_KEY="k"):
                s = LlmSettings.from_environment()
            self.assertEqual((s.base_url, s.model, s.provider), (preset.base_url.rstrip("/"), preset.model, nombre))
            self.assertTrue(s.base_url.startswith("https://"))

    def test_override_de_modelo_y_url(self):
        with self.env(LLM_PROVIDER="groq", LLM_API_KEY="k", LLM_MODEL="otro", LLM_BASE_URL="http://proxy/v1/"):
            s = LlmSettings.from_environment()
        self.assertEqual((s.model, s.base_url), ("otro", "http://proxy/v1"))

    def test_sin_clave_no_hay_llm_pero_local_no_la_necesita(self):
        with self.env(LLM_PROVIDER="gemini"):
            self.assertIsNone(LlmSettings.from_environment())
        with self.env(LLM_PROVIDER="local", LLM_BASE_URL="http://127.0.0.1:8080/v1"):
            s = LlmSettings.from_environment()
        self.assertEqual((s.provider, s.api_key, s.model), ("local", None, "qwen"))
        with self.env(LLM_PROVIDER="local"):
            with self.assertRaises(ValueError):
                LlmSettings.from_environment()

    def test_extra_body_solo_en_glm_aunque_se_cambie_la_url(self):
        with self.env(LLM_PROVIDER="glm", LLM_API_KEY="k", LLM_BASE_URL="http://proxy/v1"):
            s = LlmSettings.from_environment()
        self.assertEqual(s.extra_body, {"thinking": {"type": "disabled"}})
        for nombre in ("gemini", "groq", "openrouter"):
            with self.env(LLM_PROVIDER=nombre, LLM_API_KEY="k"):
                self.assertIsNone(LlmSettings.from_environment().extra_body)

    def test_cuerpo_enviado_incluye_thinking_solo_con_glm(self):
        ok = {"veredicto": "x"}
        for extra, esperado in (({"thinking": {"type": "disabled"}}, True), (None, False)):
            pedidos = []

            def handler(request, pedidos=pedidos):
                pedidos.append(json.loads(request.content))
                return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(ok)}}]})

            settings = LlmSettings("http://llm.test/v1", "m", CLAVE, 5.0, "glm", extra)
            client = LlmClient(settings, transport=httpx.MockTransport(handler))
            client.complete_json("s", "u")
            self.assertEqual("thinking" in pedidos[0], esperado)
            if esperado:
                self.assertEqual(pedidos[0]["thinking"], {"type": "disabled"})

    def test_compatibilidad_base_url_sin_proveedor(self):
        with self.env(LLM_BASE_URL="http://127.0.0.1:8080/v1", LLM_MODEL="qwen3"):
            s = LlmSettings.from_environment()
        self.assertEqual((s.provider, s.model, s.base_url), ("local", "qwen3", "http://127.0.0.1:8080/v1"))
        with self.env():
            self.assertIsNone(LlmSettings.from_environment())
        with self.env(LLM_PROVIDER="inventado", LLM_API_KEY="k"):
            with self.assertRaises(ValueError):
                LlmSettings.from_environment()

    def test_busqueda_solo_tavily(self):
        with self.env():
            self.assertIsNone(SearchSettings.from_environment())
        with self.env(SEARCH_API_KEY="tvly", SEARCH_PROVIDER="tavily"):
            self.assertEqual(SearchSettings.from_environment().api_key, "tvly")
        with self.env(SEARCH_API_KEY="k", SEARCH_PROVIDER="brave"):
            with self.assertRaises(ValueError):
                SearchSettings.from_environment()

    def test_verificacion_desactivada_sin_claves(self):
        with self.env(LLM_PROVIDER="groq", LLM_API_KEY="k"):  # falta Tavily
            with self.assertLogs(ver.logger, "ERROR"):
                self.assertIsNone(ver.build_verifier(Repo()))
        with self.env(SEARCH_API_KEY="tvly"):  # falta LLM
            with self.assertLogs(ver.logger, "ERROR"):
                self.assertIsNone(ver.build_verifier(Repo()))
        with self.env(LLM_PROVIDER="groq", LLM_API_KEY="k", SEARCH_API_KEY="tvly"):
            self.assertIsInstance(ver.build_verifier(Repo()), ver.Verificador)


class CacheTests(unittest.TestCase):
    def test_el_texto_ya_verificado_se_copia_sin_buscar_ni_llamar_al_llm(self):
        llamadas = []
        llm, pedidos = llm_con([])
        v = ver.Verificador(Repo(), llm, buscador_con(TAVILY, capturar=llamadas))
        ident = uuid4()

        class Cola:
            def claim_verification(self, *_):
                return ident

            def copy_verification(self, _id):
                return True

        worker = VerificationWorker(Cola(), VerificationSettings(True, 3, None), process=v)
        self.assertTrue(worker.process_one())
        self.assertEqual((llamadas, pedidos), ([], []))

    def test_el_trabajador_guarda_el_resultado(self):
        v, guardado = ver.Verificador(Repo(), llm_con([VALIDO])[0], buscador_con(TAVILY)), {}
        ident = uuid4()

        class Cola:
            def claim_verification(self, *_):
                return ident

            def copy_verification(self, _id):
                return False

            def complete_verification(self, _id, **campos):
                guardado.update(campos)
                return True

        VerificationWorker(Cola(), VerificationSettings(True, 3, None), process=v).process_one()
        self.assertEqual((guardado["conclusion"], guardado["model"], guardado["prompt_version"]), ("falsa", "groq/m", "ligera-v3"))
        self.assertEqual(guardado["claims"], [])


if __name__ == "__main__":
    unittest.main()
