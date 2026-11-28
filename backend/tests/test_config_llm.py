"""Módulo de LLM del panel (issue #18): cifrado, resolución de la configuración, rutas y pruebas. Sin red."""

import json
import unittest
from types import SimpleNamespace
from uuid import UUID, uuid4

import httpx
from cryptography.fernet import Fernet
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError

from backend.api.admin_routes import router as admin_router
from backend.api.dependencies import identity_service, service_repository
from backend.core.config import LlmSettings, VerificationSettings
from backend.repositories.supabase import SupabaseDataError
from backend.schemas.llm import ParamsIn, ProviderIn
from backend.services.llm_config import ConfiguredLlm, KeyCipher, LlmConfigService, make_cipher
from backend.services.llm_status import LlmProbe
from backend.services.verification.worker import VerificationWorker, enqueue_new_analysis

SECRET = Fernet.generate_key().decode()
CLAVE = "sk-clave-secreta-123456"
ENV = LlmSettings("http://env.test/v1", "env-model", "clave-del-entorno", 60.0, "groq")


class FakeRepository:
    """Las tablas de la migración 016 en memoria."""

    def __init__(self):
        self.providers: dict[UUID, dict] = {}
        self.params = None
        self.changes_log: list[dict] = []
        self.reads = 0
        self.fail = False

    def _public(self, row):
        out = {k: v for k, v in row.items() if k != "clave_cifrada"}
        out["tiene_clave"] = row.get("clave_cifrada") is not None
        return out

    def llm_list_providers(self):
        return [self._public(r) for r in self.providers.values()]

    def llm_get_provider(self, provider_id, *, with_key=False):
        row = self.providers.get(provider_id)
        if row is None:
            return None
        return dict(row) if with_key else self._public(row)

    def llm_active_provider(self):
        self.reads += 1
        if self.fail:
            raise SupabaseDataError(500)
        return next((dict(r) for r in self.providers.values() if r["activo"]), None)

    def llm_create_provider(self, data):
        if any(r["nombre"].lower() == data["nombre"].lower() for r in self.providers.values()):
            raise SupabaseDataError(409)
        row = {"id": uuid4(), "activo": False, "clave_cifrada": None, "clave_ultimos4": None, **data}
        self.providers[row["id"]] = row
        return self._public(row)

    def llm_update_provider(self, provider_id, data):
        row = self.providers.get(provider_id)
        if row is None:
            return None
        row.update(data)
        return self._public(row)

    def llm_delete_provider(self, provider_id):
        return self.providers.pop(provider_id, None) is not None

    def llm_activate_provider(self, provider_id):
        if provider_id not in self.providers:
            return False
        for pid, row in self.providers.items():
            row["activo"] = pid == provider_id
        return True

    def llm_get_params(self):
        if self.fail:
            raise SupabaseDataError(500)
        return dict(self.params) if self.params else None

    def llm_save_params(self, data):
        self.params = dict(data)
        return self.params

    def llm_log_change(self, user_id, email, action, detail):
        self.changes_log.append({"id": len(self.changes_log) + 1, "usuario_id": user_id, "correo": email,
                                 "accion": action, "detalle": detail, "fecha": "2026-11-28T10:00:00+00:00"})

    def llm_changes(self, limit=30):
        return list(reversed(self.changes_log))[:limit]


def provider(**kw):
    return ProviderIn(**{"nombre": "Groq", "base_url": "https://api.groq.com/openai/v1/", "modelo": "m1",
                         "clave": CLAVE, **kw})


ADMIN = SimpleNamespace(id="11111111-1111-1111-1111-111111111111", email="admin@x.test", app_metadata={"role": "admin"})


def service(repo=None, secret=SECRET, env=ENV, **kw):
    repo = repo or FakeRepository()
    return LlmConfigService(repo, secret, env_settings=lambda: env, **kw), repo


class CipherTests(unittest.TestCase):
    def test_cifra_y_descifra(self):
        cipher = KeyCipher(SECRET)
        token = cipher.encrypt(CLAVE)
        self.assertNotIn(CLAVE, token)
        self.assertEqual(cipher.decrypt(token), CLAVE)

    def test_otra_llave_no_descifra(self):
        token = KeyCipher(SECRET).encrypt(CLAVE)
        self.assertIsNone(KeyCipher(Fernet.generate_key().decode()).decrypt(token))

    def test_llave_ausente_o_invalida(self):
        self.assertIsNone(make_cipher(None))
        with self.assertLogs("backend.services.llm_config", "ERROR"):
            self.assertIsNone(make_cipher("no-es-una-llave"))


class ValidationTests(unittest.TestCase):
    def test_url_solo_http(self):
        for bad in ("ftp://x.test", "api.groq.com", "javascript:alert(1)", "http://", "https://a b.test"):
            with self.assertRaises(ValidationError, msg=bad):
                provider(base_url=bad)
        self.assertEqual(provider(base_url="http://localhost:8080/v1/").base_url, "http://localhost:8080/v1")

    def test_parametros_en_rango(self):
        ok = dict(max_tokens=800, timeout_segundos=60, verificacion_activa=True)
        ParamsIn(**ok)
        for field, value in (("max_tokens", 10),
                             ("max_tokens", 99999), ("timeout_segundos", 1), ("timeout_segundos", 601)):
            with self.assertRaises(ValidationError, msg=field):
                ParamsIn(**{**ok, field: value})

    def test_el_cuerpo_extra_ya_no_es_json_libre(self):
        # Un campo `cuerpo_extra` enviado a mano se ignora: solo existe el interruptor.
        self.assertFalse(hasattr(provider(cuerpo_extra={"model": "otro"}), "cuerpo_extra"))
        self.assertIsNone(provider().sin_razonamiento)

    def test_clave_vacia_equivale_a_ninguna(self):
        self.assertIsNone(provider(clave="   ").clave)
        with self.assertRaises(ValidationError):
            provider(clave="corta")


class ResolveTests(unittest.TestCase):
    def test_sin_proveedor_activo_se_usa_el_env(self):
        svc, repo = service()
        resolved = svc.resolve()
        self.assertEqual(resolved.origin, "entorno")
        self.assertEqual(resolved.settings, ENV)
        self.assertIsNone(resolved.enabled)
        self.assertTrue(svc.verification_enabled(True))
        self.assertFalse(svc.verification_enabled(False))

    def test_sin_fila_los_parametros_son_los_efectivos(self):
        env = LlmSettings("http://env.test/v1", "m", "k", 30.0, "groq")
        svc, repo = service(env=env)
        params = svc.get_params()
        self.assertEqual((params["timeout_segundos"], params["max_tokens"], params["guardados"]),
                         (30.0, 800, False))
        self.assertEqual(svc.overview(True)["parametros"]["timeout_segundos"], 30.0)
        self.assertTrue(svc.overview(True)["verificacion_efectiva"])
        # Con un proveedor activo del panel y sin fila valen los de siempre (120 s).
        row = svc.create_provider(provider(), ADMIN)
        svc.activate_provider(row["id"], ADMIN)
        self.assertEqual(svc.overview(True)["parametros"]["timeout_segundos"], 120.0)

    def test_sin_env_ni_proveedor_no_hay_llm(self):
        svc, _ = service(env=None)
        self.assertIsNone(svc.resolve().settings)

    def test_el_proveedor_activo_manda_sobre_el_env_con_su_clave(self):
        svc, repo = service()
        row = svc.create_provider(provider(clave=CLAVE), ADMIN)
        svc.activate_provider(row["id"], ADMIN)
        settings = svc.resolve().settings
        self.assertEqual((settings.provider, settings.model, settings.api_key), ("Groq", "m1", CLAVE))
        self.assertEqual(settings.base_url, "https://api.groq.com/openai/v1")
        self.assertEqual((settings.temperature, settings.max_tokens, settings.timeout), (0.0, 800, 120.0))

    def test_los_parametros_y_el_interruptor_de_la_base_mandan(self):
        svc, repo = service()
        svc.save_params(ParamsIn(max_tokens=500, timeout_segundos=30, verificacion_activa=False), ADMIN)
        resolved = svc.resolve()
        # Sin proveedor activo sigue el env, pero con los parámetros del panel.
        self.assertEqual((resolved.settings.base_url, resolved.settings.temperature, resolved.settings.max_tokens,
                          resolved.settings.timeout), (ENV.base_url, 0.0, 500, 30.0))
        self.assertFalse(svc.verification_enabled(True))
        svc.save_params(ParamsIn(max_tokens=500, timeout_segundos=30, verificacion_activa=True), ADMIN)
        self.assertTrue(svc.verification_enabled(False))

    def test_un_cambio_se_aplica_en_la_siguiente_verificacion_sin_reiniciar(self):
        # TTL enorme: solo la invalidación al guardar puede explicar que se vea el cambio.
        svc, repo = service(ttl=10_000)
        first = svc.create_provider(provider(nombre="Uno", modelo="a", clave=CLAVE), ADMIN)
        second = svc.create_provider(provider(nombre="Dos", modelo="b"), ADMIN)
        svc.activate_provider(first["id"], ADMIN)
        llm = ConfiguredLlm(svc, transport=httpx.MockTransport(lambda r: httpx.Response(
            200, json={"choices": [{"message": {"content": json.dumps({"modelo": json.loads(r.content)["model"]})}}]})))
        self.assertEqual(llm.complete_json("s", "u"), {"modelo": "a"})
        reads = repo.reads
        svc.resolve()
        self.assertEqual(repo.reads, reads)  # cacheado
        svc.activate_provider(second["id"], ADMIN)
        self.assertEqual(llm.complete_json("s", "u"), {"modelo": "b"})
        self.assertEqual(llm.settings.provider, "Dos")

    def test_la_cache_vence_sola(self):
        now = [0.0]
        svc, repo = service(ttl=15, clock=lambda: now[0])
        svc.resolve(); svc.resolve()
        self.assertEqual(repo.reads, 1)
        now[0] = 16
        svc.resolve()
        self.assertEqual(repo.reads, 2)

    def test_la_temperatura_es_siempre_0_y_los_tokens_llegan_al_cuerpo(self):
        svc, repo = service()
        svc.save_params(ParamsIn(max_tokens=300, timeout_segundos=30, verificacion_activa=True), ADMIN)
        bodies = []

        def handler(request):
            bodies.append(json.loads(request.content))
            return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]})

        ConfiguredLlm(svc, transport=httpx.MockTransport(handler)).complete_json("s", "u")
        self.assertEqual((bodies[0]["temperature"], bodies[0]["max_tokens"]), (0.0, 300))

    def test_si_la_base_falla_se_conserva_lo_ultimo_o_el_env(self):
        svc, repo = service(ttl=0)
        row = svc.create_provider(provider(), ADMIN)
        svc.activate_provider(row["id"], ADMIN)
        self.assertEqual(svc.resolve().origin, "panel")
        repo.fail = True
        with self.assertLogs("backend.services.llm_config", "WARNING"):
            self.assertEqual(svc.resolve().origin, "panel")
        fresh, repo2 = service(ttl=0)
        repo2.fail = True
        with self.assertLogs("backend.services.llm_config", "WARNING"):
            self.assertEqual(fresh.resolve().settings, ENV)

    def test_clave_que_no_se_puede_descifrar_no_se_manda(self):
        svc, repo = service()
        row = svc.create_provider(provider(clave=CLAVE), ADMIN)
        svc.activate_provider(row["id"], ADMIN)
        other = LlmConfigService(repo, Fernet.generate_key().decode(), env_settings=lambda: None)
        with self.assertLogs("backend.services.llm_config", "WARNING"):
            resolved = other.resolve()
        self.assertIsNone(resolved.settings.api_key)
        self.assertTrue(resolved.key_unreadable)

    def test_sin_llm_la_verificacion_falla_con_codigo_legible(self):
        from backend.services.llm_client import LlmUnavailable

        svc, _ = service(env=None)
        with self.assertRaises(LlmUnavailable):
            ConfiguredLlm(svc).complete_json("s", "u")


class SwitchTests(unittest.TestCase):
    def test_el_interruptor_de_la_base_gobierna_el_trabajador_y_el_encolado(self):
        svc, repo = service()
        settings = VerificationSettings(True, 3, None)
        calls = []
        queue = SimpleNamespace(enqueue_verification=lambda i: calls.append(i) or True,
                                claim_verification=lambda *a: calls.append("claim"))
        self.assertTrue(enqueue_new_analysis(queue, settings, uuid4(), svc))  # sin fila: vale el env
        svc.save_params(ParamsIn(max_tokens=800, timeout_segundos=60, verificacion_activa=False), ADMIN)
        calls.clear()
        self.assertFalse(enqueue_new_analysis(queue, settings, uuid4(), svc))
        worker = VerificationWorker(queue, settings, process=None,
                                    enabled=lambda: svc.verification_enabled(settings.enabled))
        self.assertFalse(worker.enabled)
        self.assertFalse(worker.process_one())
        self.assertEqual(calls, [])  # ni encola ni reclama
        svc.save_params(ParamsIn(max_tokens=800, timeout_segundos=60, verificacion_activa=True), ADMIN)
        self.assertTrue(worker.enabled)

    def test_la_base_puede_encender_lo_que_el_env_apago(self):
        svc, _ = service()
        svc.save_params(ParamsIn(max_tokens=800, timeout_segundos=60, verificacion_activa=True), ADMIN)
        self.assertTrue(svc.verification_enabled(False))


class ProbeTests(unittest.TestCase):
    def test_el_estado_sigue_al_proveedor_activo(self):
        svc, repo = service(env=None, ttl=10_000)
        seen = []

        def handler(request):
            seen.append(str(request.url))
            return httpx.Response(200)

        probe = LlmProbe(lambda: svc.resolve().settings, transport=httpx.MockTransport(handler))
        self.assertFalse(probe.status().configurado)
        row = svc.create_provider(provider(base_url="http://a.test/v1"), ADMIN)
        svc.activate_provider(row["id"], ADMIN)
        self.assertEqual((probe.status().configurado, probe.status().disponible), (True, True))
        other = svc.create_provider(provider(nombre="B", base_url="http://b.test/v1"), ADMIN)
        svc.activate_provider(other["id"], ADMIN)
        probe.status()
        self.assertEqual(seen, ["http://a.test/v1/models", "http://b.test/v1/models"])


class MutationTests(unittest.TestCase):
    def test_la_clave_se_guarda_cifrada_y_solo_se_conserva_el_final(self):
        svc, repo = service()
        row = svc.create_provider(provider(clave=CLAVE), ADMIN)
        stored = next(iter(repo.providers.values()))
        self.assertNotIn(CLAVE, json.dumps(stored, default=str))
        self.assertEqual(stored["clave_ultimos4"], CLAVE[-4:])
        self.assertTrue(row["tiene_clave"])
        self.assertNotIn("clave_cifrada", row)

    def test_sin_llave_no_deja_guardar_claves_pero_lo_demas_funciona(self):
        svc, repo = service(secret=None)
        self.assertFalse(svc.key_available)
        with self.assertRaises(Exception) as caught:
            svc.create_provider(provider(clave=CLAVE), ADMIN)
        self.assertEqual(caught.exception.code, "sin_llave_cifrado")
        self.assertEqual(repo.providers, {})

    def test_crear_exige_la_clave(self):
        svc, repo = service()
        for key in (None, "", "   "):
            with self.assertRaises(Exception) as caught:
                svc.create_provider(provider(clave=key), ADMIN)
            self.assertEqual((caught.exception.code, caught.exception.status), ("clave_obligatoria", 422))
        self.assertEqual(repo.providers, {})

    def test_el_interruptor_de_razonamiento_escribe_el_cuerpo_conocido(self):
        svc, repo = service()
        row = svc.create_provider(provider(sin_razonamiento=True), ADMIN)
        self.assertEqual(row["cuerpo_extra"], {"thinking": {"type": "disabled"}})
        self.assertIsNone(svc.create_provider(provider(nombre="B"), ADMIN)["cuerpo_extra"])
        # Sin tocar (None) se conserva, incluso un JSON distinto de una fila antigua.
        repo.providers[row["id"]]["cuerpo_extra"] = {"otro": 1}
        out = svc.update_provider(row["id"], provider(clave=""), ADMIN)
        self.assertEqual(out["cuerpo_extra"], {"otro": 1})
        self.assertEqual(svc.update_provider(row["id"], provider(clave="", sin_razonamiento=False), ADMIN)["cuerpo_extra"], None)
        self.assertEqual(repo.changes_log[-1]["detalle"]["campos"], ["cuerpo_extra"])

    def test_editar_con_clave_vacia_conserva_la_clave(self):
        svc, repo = service()
        row = svc.create_provider(provider(clave=CLAVE), ADMIN)
        cifrada = repo.providers[row["id"]]["clave_cifrada"]
        svc.update_provider(row["id"], provider(modelo="m2", clave=""), ADMIN)
        self.assertEqual(repo.providers[row["id"]]["clave_cifrada"], cifrada)

    def test_cambiar_la_url_sin_clave_nueva_borra_la_clave(self):
        svc, repo = service()
        row = svc.create_provider(provider(clave=CLAVE), ADMIN)
        out = svc.update_provider(row["id"], provider(base_url="https://otro.test/v1", clave=""), ADMIN)
        self.assertFalse(out["tiene_clave"])
        self.assertIsNone(repo.providers[row["id"]]["clave_cifrada"])
        self.assertEqual(repo.changes_log[-1]["detalle"]["clave"], "borrada por cambio de URL")

    def test_cambiar_la_url_con_clave_nueva_la_guarda(self):
        svc, repo = service()
        row = svc.create_provider(provider(clave=CLAVE), ADMIN)
        svc.update_provider(row["id"], provider(base_url="https://otro.test/v1", clave=CLAVE + "x"), ADMIN)
        self.assertEqual(svc.cipher.decrypt(repo.providers[row["id"]]["clave_cifrada"]), CLAVE + "x")

    def test_cambiar_solo_el_modelo_o_la_barra_final_conserva_la_clave(self):
        svc, repo = service()
        row = svc.create_provider(provider(clave=CLAVE), ADMIN)
        svc.update_provider(row["id"], provider(modelo="m2", base_url="https://api.groq.com/openai/v1"), ADMIN)
        self.assertEqual(svc.cipher.decrypt(repo.providers[row["id"]]["clave_cifrada"]), CLAVE)

    def test_solo_uno_activo(self):
        svc, repo = service()
        a = svc.create_provider(provider(nombre="A"), ADMIN)
        b = svc.create_provider(provider(nombre="B"), ADMIN)
        svc.activate_provider(a["id"], ADMIN)
        svc.activate_provider(b["id"], ADMIN)
        self.assertEqual([r["nombre"] for r in repo.providers.values() if r["activo"]], ["B"])

    def test_borrar_el_activo_vuelve_al_env(self):
        svc, repo = service()
        a = svc.create_provider(provider(), ADMIN)
        svc.activate_provider(a["id"], ADMIN)
        svc.delete_provider(a["id"], ADMIN)
        self.assertEqual(svc.resolve().origin, "entorno")

    def test_nombre_repetido(self):
        svc, _ = service()
        svc.create_provider(provider(), ADMIN)
        with self.assertRaises(Exception) as caught:
            svc.create_provider(provider(nombre="groq"), ADMIN)
        self.assertEqual(caught.exception.code, "nombre_repetido")

    def test_el_historial_dice_quien_y_que_pero_nunca_la_clave(self):
        svc, repo = service()
        row = svc.create_provider(provider(clave=CLAVE), ADMIN)
        svc.update_provider(row["id"], provider(modelo="m2", clave=CLAVE + "x"), ADMIN)
        svc.update_provider(row["id"], provider(modelo="m2", clave="", base_url="https://otro.test/v1"), ADMIN)
        svc.activate_provider(row["id"], ADMIN)
        svc.save_params(ParamsIn(max_tokens=500, timeout_segundos=60, verificacion_activa=True), ADMIN)
        svc.delete_provider(row["id"], ADMIN)
        log = repo.changes_log
        self.assertEqual([c["accion"] for c in log], ["crear_proveedor", "editar_proveedor", "editar_proveedor",
                                                      "activar_proveedor", "cambiar_parametros", "borrar_proveedor"])
        self.assertTrue(all(c["correo"] == "admin@x.test" and c["usuario_id"] == ADMIN.id for c in log))
        self.assertEqual((log[0]["detalle"]["clave"], log[1]["detalle"]["clave"], log[2]["detalle"]["clave"]),
                         ("cambiada", "cambiada", "borrada por cambio de URL"))
        self.assertEqual(log[1]["detalle"]["campos"], ["modelo"])
        self.assertIn("max_tokens", log[4]["detalle"]["campos"])
        dumped = json.dumps(log)
        self.assertNotIn(CLAVE, dumped)
        self.assertNotIn(CLAVE[-4:], dumped)


class TestConnectionTests(unittest.TestCase):
    def setUp(self):
        self.requests = []

    def svc(self, handler, **kw):
        def wrapped(request):
            self.requests.append(request)
            return handler(request)

        return service(transport=httpx.MockTransport(wrapped), **kw)

    def probar(self, svc, repo, **kw):
        row = svc.create_provider(provider(clave=CLAVE, **kw), ADMIN)
        return svc.test_provider(row["id"])

    def test_ok_con_latencia_y_llamada_minima(self):
        svc, repo = self.svc(lambda r: httpx.Response(200, json={"choices": [{"message": {"content": '{"ok": true}'}}]}))
        result = self.probar(svc, repo)
        self.assertTrue(result.ok)
        self.assertIsNotNone(result.latencia_ms)
        body = json.loads(self.requests[0].content)
        self.assertLessEqual(body["max_tokens"], 64)
        self.assertEqual(self.requests[0].headers["Authorization"], f"Bearer {CLAVE}")  # sí se usa, nunca se devuelve
        self.assertNotIn(CLAVE, result.model_dump_json())

    def test_errores_legibles_sin_clave(self):
        for status, expected in ((401, "clave falta o no es válida"), (400, "modelo no existe"), (500, "HTTP 500"), (404, "URL o el modelo no existen"), (429, "Límite de uso")):
            svc, repo = self.svc(lambda r, s=status: httpx.Response(s, text=f"error con {CLAVE}"))
            result = self.probar(svc, repo)
            self.assertFalse(result.ok)
            self.assertIn(expected, result.mensaje)
            self.assertNotIn(CLAVE, result.model_dump_json())

    def test_tiempo_agotado_y_sin_conexion(self):
        def timeout(request):
            raise httpx.ReadTimeout("lento")

        def down(request):
            raise httpx.ConnectError(f"no conecta {CLAVE}")

        for handler, expected in ((timeout, "No respondió a tiempo"), (down, "No se pudo conectar")):
            svc, repo = self.svc(handler)
            result = self.probar(svc, repo)
            self.assertFalse(result.ok)
            self.assertIn(expected, result.mensaje)
            self.assertNotIn(CLAVE, result.model_dump_json())
        self.assertEqual(len(self.requests), 2)  # sin reintentos: una llamada por prueba

    def test_sin_clave_avisa_antes_de_llamar_salvo_servidor_propio(self):
        svc, repo = self.svc(lambda r: httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]}))
        # Una fila antigua sin clave (la API ya no deja crearlas).
        row = svc.create_provider(provider(nombre="Gemini"), ADMIN)
        repo.providers[row["id"]].update(clave_cifrada=None, clave_ultimos4=None)
        result = svc.test_provider(row["id"])
        self.assertEqual((result.ok, result.mensaje), (False, "Este proveedor no tiene clave."))
        self.assertEqual(self.requests, [])
        own = svc.create_provider(provider(nombre="Local", base_url="http://127.0.0.1:8080/v1"), ADMIN)
        repo.providers[own["id"]].update(clave_cifrada=None, clave_ultimos4=None)
        self.assertTrue(svc.test_provider(own["id"]).ok)

    def test_respuesta_que_no_es_json(self):
        svc, repo = self.svc(lambda r: httpx.Response(200, json={"choices": [{"message": {"content": "hola"}}]}))
        result = self.probar(svc, repo)
        self.assertFalse(result.ok)
        self.assertIn("JSON", result.mensaje)

    def test_no_queda_en_el_historial(self):
        svc, repo = self.svc(lambda r: httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]}))
        self.probar(svc, repo)
        self.assertEqual([c["accion"] for c in repo.changes_log], ["crear_proveedor"])


class RouteTests(unittest.TestCase):
    def setUp(self):
        self.svc, self.repo = service(env=None)
        self.app = FastAPI()
        self.app.include_router(admin_router)
        self.app.state.llm_config = self.svc
        self.role = "admin"
        self.app.dependency_overrides[service_repository] = lambda: self.repo
        self.app.dependency_overrides[identity_service] = lambda: SimpleNamespace(
            verify_user=lambda token: SimpleNamespace(id=ADMIN.id, email=ADMIN.email, app_metadata={"role": self.role}))
        self.client = TestClient(self.app)
        self.auth = {"Authorization": "Bearer t"}
        self.body = {"nombre": "Groq", "base_url": "https://api.groq.com/openai/v1", "modelo": "m1", "clave": CLAVE}

    def routes(self):
        pid = uuid4()
        return [("get", "/admin/llm", None), ("get", "/admin/llm/proveedores", None),
                ("post", "/admin/llm/proveedores", self.body), ("put", f"/admin/llm/proveedores/{pid}", self.body),
                ("delete", f"/admin/llm/proveedores/{pid}", None), ("post", f"/admin/llm/proveedores/{pid}/activar", None),
                ("post", f"/admin/llm/proveedores/{pid}/probar", None), ("get", "/admin/llm/parametros", None),
                ("put", "/admin/llm/parametros", {"max_tokens": 800, "timeout_segundos": 60, "verificacion_activa": True}),
                ("get", "/admin/llm/cambios", None)]

    def test_rechaza_sin_sesion_y_a_quien_no_es_administrador(self):
        for method, path, body in self.routes():
            self.assertEqual(getattr(self.client, method)(path, json=body).status_code if body else getattr(self.client, method)(path).status_code, 401, path)
        self.role = "user"
        for method, path, body in self.routes():
            response = getattr(self.client, method)(path, headers=self.auth, **({"json": body} if body else {}))
            self.assertEqual(response.status_code, 403, path)
            self.assertEqual(response.json()["detail"]["codigo"], "no_es_admin")
        self.assertEqual(self.repo.providers, {})
        self.assertEqual(self.repo.changes_log, [])

    def test_ninguna_respuesta_ni_el_historial_lleva_la_clave(self):
        texts = []
        created = self.client.post("/admin/llm/proveedores", json=self.body, headers=self.auth)
        self.assertEqual(created.status_code, 201)
        texts.append(created.text)
        pid = created.json()["id"]
        self.assertTrue(created.json()["tiene_clave"])
        self.assertEqual(created.json()["clave_ultimos4"], CLAVE[-4:])
        texts.append(self.client.put(f"/admin/llm/proveedores/{pid}", json={**self.body, "modelo": "m2"}, headers=self.auth).text)
        texts.append(self.client.post(f"/admin/llm/proveedores/{pid}/activar", headers=self.auth).text)
        texts.append(self.client.get("/admin/llm", headers=self.auth).text)
        texts.append(self.client.get("/admin/llm/proveedores", headers=self.auth).text)
        texts.append(self.client.get("/admin/llm/cambios", headers=self.auth).text)
        for text in texts:
            self.assertNotIn(CLAVE, text)
            self.assertNotIn("clave_cifrada", text)
        overview = self.client.get("/admin/llm", headers=self.auth).json()
        self.assertEqual(overview["origen"], "panel")
        self.assertTrue(overview["clave_disponible"])
        self.assertEqual({p["id"] for p in overview["presets"]}, {"glm", "gemini", "groq", "mistral", "openrouter", "deepseek"})
        self.assertEqual(len(overview["cambios"]), 3)

    def test_validaciones_y_errores(self):
        for patch in ({"base_url": "ftp://x"}, {"nombre": ""}, {"modelo": " "}, {"clave": "corta"}):
            self.assertEqual(self.client.post("/admin/llm/proveedores", json={**self.body, **patch}, headers=self.auth).status_code, 422, patch)
        self.assertEqual(self.client.put("/admin/llm/parametros", headers=self.auth, json={
            "max_tokens": 10, "timeout_segundos": 60, "verificacion_activa": True}).status_code, 422)
        self.client.post("/admin/llm/proveedores", json=self.body, headers=self.auth)
        self.assertEqual(self.client.post("/admin/llm/proveedores", json=self.body, headers=self.auth).status_code, 409)
        self.assertEqual(self.client.post(f"/admin/llm/proveedores/{uuid4()}/activar", headers=self.auth).status_code, 404)
        self.assertEqual(self.client.delete(f"/admin/llm/proveedores/{uuid4()}", headers=self.auth).status_code, 404)

    def test_sin_llave_el_panel_avisa_y_rechaza_claves(self):
        svc, _ = service(self.repo, secret=None, env=None)
        self.app.state.llm_config = svc
        self.assertFalse(self.client.get("/admin/llm", headers=self.auth).json()["clave_disponible"])
        response = self.client.post("/admin/llm/proveedores", json=self.body, headers=self.auth)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["detail"]["codigo"], "sin_llave_cifrado")
        sin = self.client.post("/admin/llm/proveedores", json={**self.body, "clave": None}, headers=self.auth)
        self.assertEqual((sin.status_code, sin.json()["detail"]["codigo"]), (422, "clave_obligatoria"))

    def test_probar_y_borrar_por_http(self):
        self.svc._transport = httpx.MockTransport(lambda r: httpx.Response(200, json={"choices": [{"message": {"content": '{"ok": true}'}}]}))
        pid = self.client.post("/admin/llm/proveedores", json=self.body, headers=self.auth).json()["id"]
        result = self.client.post(f"/admin/llm/proveedores/{pid}/probar", headers=self.auth)
        self.assertEqual(result.json()["ok"], True)
        self.assertNotIn(CLAVE, result.text)
        self.assertEqual(self.client.delete(f"/admin/llm/proveedores/{pid}", headers=self.auth).status_code, 204)

    def test_parametros_por_http(self):
        body = {"max_tokens": 400, "timeout_segundos": 45, "verificacion_activa": False}
        self.assertEqual(self.client.get("/admin/llm/parametros", headers=self.auth).json()["guardados"], False)
        saved = self.client.put("/admin/llm/parametros", json=body, headers=self.auth).json()
        self.assertEqual((saved["max_tokens"], saved["verificacion_activa"], saved["guardados"]), (400, False, True))
        self.assertEqual(self.client.get("/admin/llm", headers=self.auth).json()["verificacion_efectiva"], False)


if __name__ == "__main__":
    unittest.main()
