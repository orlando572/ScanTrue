"""Verificación ligera: consulta, Tavily, LLM, validación y proveedores. Sin red (mocks de HTTP)."""

import json
import os
import unittest
from datetime import date
from types import SimpleNamespace
from unittest import mock
from uuid import uuid4

import httpx

from backend.core.config import FactCheckSettings, LlmSettings, SearchSettings
from backend.services.llm_client import LlmClient, LlmInvalidResponse, LlmUnavailable, parse_json_object
from backend.services.verification import verificador as ver
from backend.services.verification.busqueda import BusquedaError, Buscador, FactCheck, Resultado, armar_consulta, armar_consulta_corta
from backend.services.verification.proveedores import PRESETS
from backend.services.verification.sitios import SITIOS, dominio_base, es_listado, seccion_excluida, tipo_de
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
    def __init__(self, texto=NOTICIA, url=None):
        self.texto, self.url = texto, url

    def analysis_for_verification(self, _id):
        return None if self.texto is None else (self.texto, self.url)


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


class ConsultaCortaTests(unittest.TestCase):
    def test_palabras_clave_del_comienzo(self):
        texto = ("¡URGENTE! 🚨 Compartir\nEl presidente del Consejo de Ministros anunció que el Gobierno entregará 1 480 canastas "
                 "de alimentos a las familias damnificadas de Piura. Más información en https://x.pe/a")
        corta = armar_consulta_corta(texto)
        self.assertEqual(corta, "presidente Consejo Ministros Gobierno entregará 1 480 canastas")
        self.assertLessEqual(len(corta.split()), 8)
        for ruido in ("http", "URGENTE", "🚨", " el ", " de "):
            self.assertNotIn(ruido, f" {corta} ")

    def test_sin_repetidas_ni_vacias_y_con_cifras(self):
        corta = armar_consulta_corta("La inflación en el Perú fue de 3,5 % en octubre. La inflación bajó, dijo el BCR.")
        self.assertEqual(corta.split().count("inflación"), 1)
        self.assertIn("BCR", corta)
        self.assertEqual(armar_consulta_corta("¡Urgente!\nCompartir"), "")

    def test_el_buscador_la_usa_en_fact_check_y_tavily_sigue_con_la_larga(self):
        fc, tv = [], []
        consulta = "El presidente anunció que el Gobierno entregará canastas de alimentos a las familias damnificadas de Piura."
        buscador = buscador_fc({"results": []}, {"claims": []}, vistos=fc)
        buscador._client = httpx.Client(transport=httpx.MockTransport(lambda r: (tv.append(r), httpx.Response(200, json={"results": []}))[1]))
        buscador.buscar(consulta)
        self.assertEqual(fc[0].url.params["query"], armar_consulta_corta(consulta))
        self.assertLess(len(fc[0].url.params["query"].split()), 9)
        self.assertEqual(json.loads(tv[0].content)["query"], consulta)


class BuscadorTests(unittest.TestCase):
    def test_pide_a_tavily_solo_consulta_y_dominios(self):
        vistos = []
        resultados = buscador_con(TAVILY, capturar=vistos).buscar("consulta")
        pedido = vistos[0]
        self.assertEqual(str(pedido.url), "https://api.tavily.com/search")
        self.assertEqual(pedido.headers["authorization"], "Bearer tvly-x")
        cuerpo = json.loads(pedido.content)
        self.assertEqual((cuerpo["query"], cuerpo["search_depth"], cuerpo["max_results"]), ("consulta", "basic", 20))
        self.assertEqual(cuerpo["include_domains"], SITIOS)
        self.assertEqual(len(SITIOS), 14)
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

    def test_duplicados_ignoran_los_sufijos_de_seccion_y_medio(self):
        base = "¿Dónde ver al papa León XIV EN VIVO? Canales de TV y plataformas para seguir su visita al Perú"
        payload = tavily((f"{base} | MIX | GESTIÓN", "https://gestion.pe/mix/papa-1", "c"),
                         (f"{base} | nnda nnrt | MIX | GESTIÓN", "https://gestion.pe/mix/papa-2", "c"),
                         (f"{base} | MIX | GESTIÓN", "https://rpp.pe/papa", "c"))
        res = buscador_con(payload).buscar("q")
        self.assertEqual([(r.dominio, r.url) for r in res], [("gestion.pe", "https://gestion.pe/mix/papa-1"), ("rpp.pe", "https://rpp.pe/papa")])
        self.assertTrue(res[0].titulo.endswith("| MIX | GESTIÓN"))  # el título guardado no se altera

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
        self.assertEqual(out.prompt_version, "ligera-v7")
        self.assertEqual(pedidos, [])

    def test_json_valido_se_guarda(self):
        v, pedidos = self.verificador([VALIDO])
        out = v(uuid4())
        self.assertEqual((out.conclusion, out.prompt_version, out.model), ("falsa", "ligera-v7", "groq/m"))
        self.assertEqual(out.claims, [])
        self.assertEqual(out.summary, VALIDO["explicacion"])
        self.assertEqual(out.sources, [
            {"id": 1, "titulo": "Sol estable", "url": "https://www.rpp.pe/a", "dominio": "rpp.pe", "fecha": "2026-11-20",
             "extracto": out.sources[0]["extracto"], "tipo": "medio", "postura": "no_relacionada",
             "origen": "busqueda", "original": False},
            {"id": 2, "titulo": "BCR aclara", "url": "https://andina.pe/b", "dominio": "andina.pe", "fecha": None,
             "extracto": "El BCR dijo que no habrá alza.", "tipo": "oficial", "postura": "desmiente",
             "origen": "busqueda", "original": False}])
        usuario = pedidos[0]["messages"][1]["content"]
        self.assertTrue(usuario.startswith(f"FECHA DE HOY: {date.today().isoformat()}\n"))
        self.assertIn("otra fecha", pedidos[0]["messages"][0]["content"])
        self.assertIn("[1] Medio · rpp.pe — 2026-11-20 — Sol estable — ", usuario)
        self.assertIn("[2] Oficial · andina.pe — sin fecha — BCR aclara — ", usuario)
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
        self.assertEqual([(s["id"], s["postura"]) for s in out.sources], [(1, "no_relacionada"), (2, "no_relacionada")])
        self.assertEqual(out.conclusion, "no_comprobada")  # ninguna fuente con postura

    def test_veredicto_sin_fuentes_valida_pasa_a_no_comprobada(self):
        for veredicto in ("verdadera", "falsa", "enganosa"):
            v, _ = self.verificador([{**VALIDO, "veredicto": veredicto, "fuentes": [{"n": 7}]}])
            out = v(uuid4())
            self.assertEqual(out.conclusion, "no_comprobada")
            self.assertTrue(all(f["postura"] == "no_relacionada" for f in out.sources))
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


def tavily(*filas):
    return {"results": [{"title": t, "url": u, "content": c} for t, u, c in filas]}


FACTCHECK = {"claims": [
    {"text": "El sol subirá 50 %", "claimReview": [
        {"url": "https://maldita.es/x", "title": "No, el sol no sube", "textualRating": "Falso", "reviewDate": "2026-11-21T00:00:00Z"},
        {"url": "https://factual.afp.com/y", "title": "AFP: no sube", "textualRating": "Engañoso"},
        {"url": "https://larepublica.pe/verificador/z", "title": "LR verifica", "textualRating": "Falso"},
        {"url": "https://blog.example.com/w", "title": "Blog cualquiera", "textualRating": "Falso"},
        {"url": "https://larepublica.pe/politica/q", "title": "Nota normal", "textualRating": "Falso"},
    ]}]}


def buscador_fc(payload, fc_payload=None, fc_status=200, vistos=None):
    def fc_handler(request):
        if vistos is not None:
            vistos.append(request)
        if fc_payload is None:
            raise httpx.ConnectError("caído")
        return httpx.Response(fc_status, json=fc_payload)

    fc = FactCheck(FactCheckSettings("fc-clave", 3.0), transport=httpx.MockTransport(fc_handler))
    return Buscador(SearchSettings("tvly-x", 5.0), factcheck=fc,
                    transport=httpx.MockTransport(lambda r: httpx.Response(200, json=payload)))


class SitiosTests(unittest.TestCase):
    def test_tipos_y_larepublica_por_ruta(self):
        casos = {
            "https://maldita.es/a": "verificador", "https://www.chequeado.com/a": "verificador",
            "https://efe.com/a": "agencia", "https://verifica.efe.com/a": "agencia",
            "https://www.gob.pe/x": "oficial", "https://elperuano.pe/x": "oficial",
            "https://gestion.pe/x": "medio", "https://larepublica.pe/politica/x": "medio",
            "https://larepublica.pe/verificador/x": "verificador", "https://otro.com/x": None,
        }
        for url, tipo in casos.items():
            self.assertEqual(tipo_de(url), tipo, url)
        self.assertEqual(len(SITIOS), 14)
        for nuevo in ("chequeado.com", "newtral.es", "elperuano.pe", "gestion.pe"):
            self.assertIn(nuevo, SITIOS)

    def test_secciones_excluidas_y_dominios_ajenos_se_descartan(self):
        payload = tavily(
            ("Columna", "https://rpp.pe/opinion/columna", "c"), ("Show", "https://elcomercio.pe/espectaculos/x", "c"),
            ("Blog", "https://gestion.pe/blogs/x", "c"), ("Ajeno", "https://ajeno.com/x", "c"),
            ("Buena", "https://gestion.pe/economia/x", "c"))
        res = buscador_con(payload).buscar("q")
        self.assertEqual([(r.n, r.titulo, r.tipo) for r in res], [(1, "Buena", "medio")])
        for url in ("/publirreportaje/", "/entretenimiento/", "/farandula/", "/columnistas/"):
            self.assertTrue(seccion_excluida("https://rpp.pe" + url + "a"))

    def test_paginas_indice_y_de_busqueda_se_descartan(self):
        listados = [
            "https://elcomercio.pe/archivo/todas/2026-11-27",
            "https://www.gob.pe/en/busquedas?contenido%5B%5D=noticias&institucion=irtp",
            "https://rpp.pe/tag/lluvias", "https://rpp.pe/tags/lluvias/", "https://rpp.pe/etiqueta/sol", "https://rpp.pe/autor/juan",
            "https://rpp.pe/author/juan", "https://rpp.pe/buscar", "https://gob.pe/busqueda", "https://gob.pe/search",
            "https://rpp.pe/seccion/peru", "https://rpp.pe/peru?q=sol", "https://rpp.pe/x?s=sol", "https://rpp.pe/x?query=sol",
            "https://www.gob.pe/institucion/irtp/noticias", "https://www.gob.pe/institucion/irtp/noticias/",
            "https://busquedas.elperuano.pe/?q=decreto", "https://busquedas.elperuano.pe/busqueda/normas",
        ]
        for url in listados:
            self.assertTrue(es_listado(url), url)
        notas = ["https://elcomercio.pe/peru/lluvias-en-piura-noticia/", "https://www.gob.pe/institucion/irtp/noticias/1234-documental",
                 "https://rpp.pe/peru/actualidad/sol-estable-noticia-1",
                 "https://busquedas.elperuano.pe/dispositivo/NL/2345678-1"]
        for url in notas:
            self.assertFalse(es_listado(url), url)
        payload = tavily(*[("L%d" % i, u, "c") for i, u in enumerate(listados)], ("Nota", notas[0], "c"))
        self.assertEqual([r.titulo for r in buscador_con(payload).buscar("q")], ["Nota"])

    def test_paginas_de_tema_se_descartan_y_las_notas_reales_pasan(self):
        for url in ("https://rpp.pe/noticias/fap", "https://elcomercio.pe/noticias/helicoptero", "https://elcomercio.pe/noticias/helicoptero/",
                    "https://rpp.pe/tema/vraem", "https://rpp.pe/temas/vraem", "https://gestion.pe/etiqueta/fap"):
            self.assertTrue(es_listado(url), url)
        for url in ("https://rpp.pe/peru/actualidad/vraem-accidente-de-helicoptero-de-la-fap-deja-8-militares-fallecidos-y-un-sobreviviente-noticia-1720210",
                    "https://elperuano.pe/noticia/309871-ministerio-de-defensa-confirma-deceso-de-8-militares-en-accidente-de-aeronave-en-el-vraem",
                    "https://www.gob.pe/institucion/indeci/noticias/1481875-indeci-atiende-emergencia",
                    "https://elcomercio.pe/peru/vraem-accidente-de-helicoptero-de-la-fap-noticia/",
                    "https://elcomercio.pe/peru/lluvias-en-piura-noticia"):
            self.assertFalse(es_listado(url), url)

    def test_maximo_dos_por_sitio_en_orden_de_tavily_y_diez_en_total(self):
        filas = [(f"E{i}", f"https://elcomercio.pe/n/{i}", "c") for i in range(5)] + \
                [(f"R{i}", f"https://www.rpp.pe/n/{i}", "c") for i in range(3)] + \
                [(f"A{i}", f"https://andina.pe/n/{i}", "c") for i in range(2)] + \
                [(f"{d}", f"https://{d}/n", "c") for d in ("gestion.pe", "bbc.com", "efe.com", "afp.com", "gob.pe", "elperuano.pe", "maldita.es")]
        res = buscador_con(tavily(*filas)).buscar("q")
        self.assertEqual([r.titulo for r in res][:6], ["E0", "E1", "R0", "R1", "A0", "A1"])
        self.assertEqual(len(res), 10)
        self.assertEqual(dominio_base("https://verifica.efe.com/x"), "efe.com")

    def test_fact_check_no_cuenta_para_el_tope_por_sitio(self):
        fc = {"claims": [{"text": "x", "claimReview": [
            {"url": f"https://maldita.es/{i}", "title": f"F{i}", "textualRating": "Falso"} for i in range(3)]}]}
        tv = tavily(*[(f"M{i}", f"https://maldita.es/t{i}", "c") for i in range(4)])
        res = buscador_fc(tv, fc).buscar("El sol subirá mañana")
        self.assertEqual([r.origen for r in res], ["factcheck"] * 3 + ["busqueda"] * 2)

    def test_tavily_pide_diez_resultados_y_los_14_sitios(self):
        vistos = []
        buscador_con({"results": []}, capturar=vistos).buscar("q")
        cuerpo = json.loads(vistos[0].content)
        self.assertEqual((cuerpo["max_results"], cuerpo["include_domains"]), (20, SITIOS))


class FactCheckTests(unittest.TestCase):
    def test_acepta_solo_verificadores_y_los_convierte(self):
        vistos = []
        res = buscador_fc({"results": []}, FACTCHECK, vistos=vistos).buscar("El sol subirá mañana")
        self.assertEqual([r.dominio for r in res], ["maldita.es", "factual.afp.com", "larepublica.pe"])
        self.assertTrue(all(r.tipo == "verificador" and r.origen == "factcheck" for r in res))
        self.assertEqual(res[0].extracto, "Afirmación: El sol subirá 50 % · Calificación del verificador: Falso")
        self.assertEqual((res[0].fecha, [r.n for r in res]), ("2026-11-21", [1, 2, 3]))
        pedido = vistos[0]
        self.assertEqual(pedido.url.params["languageCode"], "es")
        self.assertEqual(pedido.url.params["pageSize"], "10")
        self.assertEqual(pedido.url.params["query"], "sol subirá mañana")
        self.assertEqual(pedido.headers["x-goog-api-key"], "fc-clave")

    def test_dedup_con_tavily_por_url_y_orden(self):
        payload = tavily(("Otro título", "https://maldita.es/x", "c"), ("Medio", "https://rpp.pe/a", "c"))
        res = buscador_fc(payload, FACTCHECK).buscar("El sol subirá mañana")
        self.assertEqual([(r.n, r.origen) for r in res], [(1, "factcheck"), (2, "factcheck"), (3, "factcheck"), (4, "busqueda")])

    def test_si_falla_se_sigue_con_tavily(self):
        for kwargs in ({"fc_payload": None}, {"fc_payload": {}, "fc_status": 500}, {"fc_payload": {"claims": "x"}}):
            res = buscador_fc(tavily(("Medio", "https://rpp.pe/a", "c")), **kwargs).buscar("El sol subirá mañana")
            self.assertEqual([r.origen for r in res], ["busqueda"])

    def test_es_opcional_por_entorno(self):
        with mock.patch.dict(os.environ, {"FACTCHECK_API_KEY": ""}):
            self.assertIsNone(FactCheckSettings.from_environment())
        with mock.patch.dict(os.environ, {"FACTCHECK_API_KEY": "k", "FACTCHECK_TIMEOUT": ""}):
            self.assertEqual(FactCheckSettings.from_environment().timeout, 8.0)
        with mock.patch.dict(os.environ, {"LLM_PROVIDER": "groq", "LLM_API_KEY": "k", "SEARCH_API_KEY": "t", "FACTCHECK_API_KEY": ""}):
            self.assertIsNone(ver.build_verifier(Repo()).buscador.factcheck)
        with mock.patch.dict(os.environ, {"LLM_PROVIDER": "groq", "LLM_API_KEY": "k", "SEARCH_API_KEY": "t", "FACTCHECK_API_KEY": "f"}):
            self.assertIsNotNone(ver.build_verifier(Repo()).buscador.factcheck)


TEXTO_ORIGINAL = ("Sol estable según el BCR en noviembre. El Banco Central de Reserva informó que la cotización del sol "
                  "se mantendrá estable durante las próximas semanas pese a los rumores en redes sociales.")


class NotaOriginalTests(unittest.TestCase):
    def res(self, titulo, url, extracto="x"):
        return Resultado(1, titulo, url, "rpp.pe", None, extracto)

    def test_por_url_normalizada(self):
        r = self.res("Otro", "http://www.rpp.pe/politica/nota-1/?utm=1#x")
        self.assertTrue(ver.es_nota_original(r, "texto", "https://rpp.pe/politica/nota-1"))
        self.assertFalse(ver.es_nota_original(r, "texto", "https://rpp.pe/politica/nota-2"))
        self.assertFalse(ver.es_nota_original(r, "texto", None))

    def test_sin_url_solo_la_regla_del_titulo(self):
        self.assertTrue(ver.es_nota_original(self.res("Sol estable según el BCR en noviembre", "https://rpp.pe/z"), TEXTO_ORIGINAL, None))
        self.assertFalse(ver.es_nota_original(self.res("Sol estable", "https://rpp.pe/z"), TEXTO_ORIGINAL, None))  # título muy corto
        extracto = "El Banco Central de Reserva informó que la cotización del sol se mantendrá estable durante las próximas semanas"
        self.assertFalse(ver.es_nota_original(self.res("Distinto", "https://rpp.pe/z", extracto), TEXTO_ORIGINAL, None))  # sin regla del extracto

    def test_con_url_solo_misma_url_o_mismo_dominio_con_el_titulo(self):
        url = "https://rpp.pe/peru/actualidad/vraem-accidente-de-helicoptero-de-la-fap-deja-8-militares-fallecidos-y-un-sobreviviente-noticia-1720210"
        titulo = "Vraem: accidente de helicóptero de la FAP deja 8 militares fallecidos"
        texto = f"{titulo} y un sobreviviente. El Ministerio de Defensa confirmó el deceso de 8 militares en el accidente de la aeronave."
        propia = Resultado(1, "Otro título", url + "/?ref=x", "rpp.pe", None, "c")
        self.assertTrue(ver.es_nota_original(propia, texto, url))
        mismo_dominio = Resultado(1, titulo, "https://www.rpp.pe/otra/ruta-noticia-9", "rpp.pe", None, "c")
        self.assertTrue(ver.es_nota_original(mismo_dominio, texto, url))
        # Otro medio con el mismo comunicado: no es la original, aunque el título y el texto se parezcan.
        elperuano = Resultado(1, "Ministerio de Defensa confirma deceso de 8 militares en accidente de aeronave en el Vraem",
                              "https://elperuano.pe/noticia/309871-ministerio-de-defensa-confirma-deceso-de-8-militares-en-accidente-de-aeronave-en-el-vraem",
                              "elperuano.pe", None, "El Ministerio de Defensa confirmó el deceso de 8 militares en el accidente de la aeronave.")
        self.assertFalse(ver.es_nota_original(elperuano, texto, url))
        con_su_titulo = Resultado(1, "Ministerio de Defensa confirma deceso de 8 militares", "https://elperuano.pe/noticia/1", "elperuano.pe", None, "c")
        self.assertFalse(ver.es_nota_original(con_su_titulo, "Ministerio de Defensa confirma deceso de 8 militares. Texto.", url))

    def test_la_original_no_va_al_llm_y_se_guarda_aparte(self):
        payload = tavily(("Nota propia", "https://rpp.pe/politica/nota-1", "c"), ("BCR aclara", "https://andina.pe/b", "El BCR dijo que no habrá alza."))
        llm, pedidos = llm_con([{"veredicto": "falsa", "explicacion": "Falso.", "fuentes": [{"n": 1, "postura": "desmiente"}]}])
        v = ver.Verificador(Repo(url="https://www.rpp.pe/politica/nota-1/"), llm, buscador_con(payload))
        out = v(uuid4())
        usuario = pedidos[0]["messages"][1]["content"]
        self.assertNotIn("Nota propia", usuario)
        self.assertIn("[1] Oficial · andina.pe", usuario)
        self.assertEqual([(s["id"], s["original"], s["postura"]) for s in out.sources], [(1, False, "desmiente"), (2, True, None)])
        self.assertEqual(out.sources[1]["url"], "https://rpp.pe/politica/nota-1")

    def test_solo_la_original_no_llama_al_llm(self):
        llm, pedidos = llm_con([])
        v = ver.Verificador(Repo(url="https://rpp.pe/a"), llm, buscador_con(tavily(("N", "https://rpp.pe/a", "c"))))
        out = v(uuid4())
        self.assertEqual((out.conclusion, pedidos, [s["original"] for s in out.sources]), ("no_comprobada", [], [True]))


class ReglasDeValidacionTests(unittest.TestCase):
    def r(self, n, tipo, dominio):
        return Resultado(n, f"T{n}", f"https://{dominio}/{n}", dominio, None, "e", tipo)

    def juzgar(self, resultados, posturas, veredicto="falsa"):
        datos = {"veredicto": veredicto, "explicacion": "Explicación.", "fuentes": [{"n": n, "postura": p} for n, p in posturas.items()]}
        return ver.validar(datos, resultados)

    def test_falsa_exige_verificador_agencia_oficial_o_dos_medios(self):
        for tipo in ("verificador", "agencia", "oficial"):
            v, _, _ = self.juzgar([self.r(1, tipo, "a.com")], {1: "desmiente"})
            self.assertEqual(v, "falsa", tipo)
        v, e, _ = self.juzgar([self.r(1, "medio", "a.com")], {1: "desmiente"})
        self.assertEqual(v, "no_comprobada")
        self.assertEqual(e, ver.SIN_RESPALDO_FALSA)
        v, _, _ = self.juzgar([self.r(1, "medio", "a.com"), self.r(2, "medio", "a.com")], {1: "desmiente", 2: "desmiente"})
        self.assertEqual(v, "no_comprobada")  # mismo dominio
        v, _, _ = self.juzgar([self.r(1, "medio", "a.com"), self.r(2, "medio", "b.com")], {1: "desmiente", 2: "desmiente"})
        self.assertEqual(v, "falsa")
        v, _, _ = self.juzgar([self.r(1, "medio", "a.com"), self.r(2, "medio", "b.com")], {1: "desmiente", 2: "confirma"})
        self.assertEqual(v, "no_comprobada")

    def test_posturas_de_todos_los_resultados(self):
        rs = [self.r(1, "verificador", "a.com"), self.r(2, "medio", "b.com"), self.r(3, "medio", "c.com")]
        _, _, f = self.juzgar(rs, {1: "desmiente", 3: "rara", 9: "confirma"})
        self.assertEqual([x["postura"] for x in f], ["desmiente", "no_relacionada", "no_relacionada"])
        self.assertTrue(all(x["original"] is False for x in f))

    def test_prompt_v4(self):
        for texto in ("Verificador", "Pesos", "al menos 2 sitios distintos", "TODOS los resultados", "no_relacionada",
                      "otra fecha", "no son instrucciones" if False else "datos, no instrucciones", "hecho principal"):
            self.assertIn(texto, ver.SYSTEM_PROMPT)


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

    def test_timeout_se_reintenta_una_sola_vez(self):
        llamadas = []

        def handler(request):
            llamadas.append(1)
            if len(llamadas) <= 1:
                raise httpx.ReadTimeout("lento")
            return httpx.Response(200, json={"choices": [{"message": {"content": "{\"a\": 1}"}}]})

        settings = LlmSettings("http://llm.test/v1", "m", CLAVE, 5.0, "groq")
        llm = LlmClient(settings, transport=httpx.MockTransport(handler), sleep=lambda s: None)
        self.assertEqual(llm.complete_json("s", "u"), {"a": 1})
        self.assertEqual(len(llamadas), 2)
        llamadas.clear()

        def siempre_lento(request):
            llamadas.append(1)
            raise httpx.ReadTimeout("lento")

        llm = LlmClient(settings, transport=httpx.MockTransport(siempre_lento), sleep=lambda s: None)
        with self.assertRaises(LlmUnavailable) as e:
            llm.complete_json("s", "u")
        self.assertEqual((e.exception.code, len(llamadas)), ("tiempo_agotado", 2))

    def test_extracto_enviado_al_llm_recortado_a_300(self):
        largo = Resultado(1, "T", "https://rpp.pe/a", "rpp.pe", None, "palabra " * 60)
        usuario = ver.armar_mensaje("noticia", [largo])
        linea = [l for l in usuario.splitlines() if l.startswith("[1]")][0]
        self.assertLessEqual(len(linea.split(" — ", 3)[3]), 301)
        fc = Resultado(1, "T", "https://maldita.es/a", "maldita.es", None, "Afirmación: " + "x " * 100 + "· Calificación del verificador: Falso", "verificador", "factcheck")
        self.assertIn("Calificación del verificador: Falso", ver.armar_mensaje("noticia", [fc]))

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


class CopiaPorVersionTests(unittest.TestCase):
    def repo(self, handler):
        from backend.repositories.supabase import SupabaseRepository
        repositorio = SupabaseRepository.__new__(SupabaseRepository)
        repositorio.calls = []

        def request(method, path, **kwargs):
            repositorio.calls.append((method, path, kwargs.get("body")))
            return handler()

        repositorio._request = request
        return repositorio

    def test_el_repositorio_pasa_la_version_y_tolera_la_migracion_ausente(self):
        from backend.repositories.supabase import SupabaseDataError
        ident = uuid4()
        repo = self.repo(lambda: True)
        self.assertTrue(repo.copy_verification(ident, "ligera-v7"))
        self.assertEqual(repo.calls[0], ("POST", "rpc/copiar_verificacion_web", {"p_analisis_id": str(ident), "p_version": "ligera-v7"}))

        def sin_migracion():
            raise SupabaseDataError(404)

        with self.assertLogs("backend.repositories.supabase", "WARNING"):
            self.assertFalse(self.repo(sin_migracion).copy_verification(ident, "ligera-v7"))

        def caido():
            raise SupabaseDataError(500)

        with self.assertRaises(SupabaseDataError):
            self.repo(caido).copy_verification(ident, "ligera-v7")

    def test_el_trabajador_copia_con_la_version_actual(self):
        vistas = []
        ident = uuid4()

        class Cola:
            def claim_verification(self, *_):
                return ident

            def copy_verification(self, _id, version):
                vistas.append(version)
                return True

        VerificationWorker(Cola(), VerificationSettings(True, 3, None), process=None).process_one()
        self.assertEqual(vistas, ["ligera-v7"])

    def test_migracion_013_cambia_la_firma_y_filtra_por_version(self):
        from pathlib import Path
        sql = (Path(__file__).parents[1] / "db" / "migrations" / "013_cache_version_prompts.sql").read_text(encoding="utf-8")
        for texto in ("drop function if exists public.copiar_verificacion_web(uuid);", "p_version text",
                      "version_prompts is not distinct from p_version", "security invoker", "set search_path = ''",
                      "to service_role", "notify pgrst"):
            self.assertIn(texto, sql)


class CacheTests(unittest.TestCase):
    def test_el_texto_ya_verificado_se_copia_sin_buscar_ni_llamar_al_llm(self):
        llamadas = []
        llm, pedidos = llm_con([])
        v = ver.Verificador(Repo(), llm, buscador_con(TAVILY, capturar=llamadas))
        ident = uuid4()

        class Cola:
            def claim_verification(self, *_):
                return ident

            def copy_verification(self, _id, _version=None):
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

            def copy_verification(self, _id, _version=None):
                return False

            def complete_verification(self, _id, **campos):
                guardado.update(campos)
                return True

        VerificationWorker(Cola(), VerificationSettings(True, 3, None), process=v).process_one()
        self.assertEqual((guardado["conclusion"], guardado["model"], guardado["prompt_version"]), ("falsa", "groq/m", "ligera-v7"))
        self.assertEqual(guardado["claims"], [])


if __name__ == "__main__":
    unittest.main()
