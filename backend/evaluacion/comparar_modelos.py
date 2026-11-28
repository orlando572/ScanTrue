"""Compara modelos LLM sobre los casos de `casos_ligera.json` con la verificación web ligera.

Uso (desde la raíz del repo):  PYTHONPATH=backend/.deps:. python -m backend.evaluacion.comparar_modelos

- Una sola búsqueda en Tavily por caso (SEARCH_API_KEY), guardada en resultados/busquedas.json.
- Cada modelo se configura explícitamente con su preset y su clave `<PROV>_API_KEY` de backend/.env
  (no se usan LLM_BASE_URL ni LLM_MODEL del entorno). Mismo prompt y mensaje que `verificador.py`.
- Con `--solo <proveedor>` solo corre ese modelo (el resto del progreso queda intacto).
- Reanuda: lo ya registrado en resultados/comparacion.json no se vuelve a pedir.
- Escribe resultados/comparacion.json y resultados/comparacion.md (la carpeta no se sube a git).
"""

import json
import sys
import time
from pathlib import Path

from dotenv import dotenv_values

from backend.core.config import FactCheckSettings, LlmSettings, SearchSettings
from backend.services.llm_client import LlmClient, LlmError, LlmInvalidResponse
from backend.services.verification.busqueda import Buscador, FactCheck, Resultado, armar_consulta
from backend.services.verification.proveedores import PRESETS
from backend.services.verification.verificador import SYSTEM_PROMPT, armar_mensaje, separar_original, validar

AQUI = Path(__file__).parent
RAIZ = AQUI.parent.parent
CASOS = AQUI / "casos_ligera.json"
SALIDA = AQUI / "resultados"
BUSQUEDAS = SALIDA / "busquedas.json"
COMPARACION = SALIDA / "comparacion.json"
# Mistral queda fuera: su API no tiene plan gratuito (siempre responde 402).
MODELOS = ["glm", "gemini", "groq", "openrouter"]
PAUSA = 4.0
TIMEOUT = 60.0
NO_DISPONIBLE = ("HTTP 402", "HTTP 404", "no_autorizado")
TIPOS = {"verdadera": "verdaderas", "falsa": "falsas", "enganosa": "engañosas", "no_comprobada": "no comprobadas"}


def cargar(ruta: Path, defecto):
    return json.loads(ruta.read_text(encoding="utf-8")) if ruta.exists() else defecto


def guardar(ruta: Path, datos) -> None:
    ruta.write_text(json.dumps(datos, ensure_ascii=False, indent=2), encoding="utf-8")


def buscar_todo(casos: list[dict], env: dict) -> dict:
    cache = cargar(BUSQUEDAS, {})
    pendientes = [c for c in casos if c["id"] not in cache]
    if not pendientes:
        return cache
    clave_fc = (env.get("FACTCHECK_API_KEY") or "").strip()
    factcheck = FactCheck(FactCheckSettings(clave_fc, 15.0)) if clave_fc else None
    buscador = Buscador(SearchSettings(api_key=env["SEARCH_API_KEY"].strip(), timeout=30.0), factcheck=factcheck)
    for c in pendientes:
        consulta = armar_consulta(c["texto"])
        filas = [r.__dict__ for r in buscador.buscar(consulta)] if consulta else []
        cache[c["id"]] = {"consulta": consulta, "resultados": filas}
        guardar(BUSQUEDAS, cache)  # progreso incremental
        print(f"búsqueda {c['id']}: {len(filas)} resultados", flush=True)
    return cache


def correr_caso(llm: LlmClient, texto: str, resultados: list[Resultado]) -> dict:
    mensaje = armar_mensaje(texto, resultados)
    inicio = time.monotonic()
    primer_intento_ok = True
    for intento in (1, 2):
        try:
            veredicto, explicacion, fuentes = validar(llm.complete_json(SYSTEM_PROMPT, mensaje), resultados)
            return {"veredicto": veredicto, "explicacion": explicacion, "fuentes_citadas": len(fuentes),
                    "json_valido_primer_intento": primer_intento_ok,
                    "segundos": round(time.monotonic() - inicio, 2), "error": None}
        except LlmInvalidResponse:
            primer_intento_ok = False
            if intento == 2:
                return {"veredicto": None, "explicacion": "", "fuentes_citadas": 0,
                        "json_valido_primer_intento": False,
                        "segundos": round(time.monotonic() - inicio, 2), "error": "salida_invalida"}
            time.sleep(PAUSA)
    raise AssertionError("inalcanzable")


def resumen(casos: list[dict], corridas: dict) -> dict:
    out = {}
    for prov, datos in corridas.items():
        if datos.get("no_disponible"):
            out[prov] = {"no_disponible": datos["no_disponible"]}
            continue
        filas = [datos["casos"].get(c["id"]) for c in casos]
        hechos = [(c, f) for c, f in zip(casos, filas) if f]
        por_tipo = {}
        for tipo in TIPOS:
            sub = [(c, f) for c, f in hechos if c["esperado"] == tipo]
            por_tipo[tipo] = f"{sum(f['acierto'] for _, f in sub)}/{sum(1 for c in casos if c['esperado'] == tipo)}"
        tiempos = [f["segundos"] for _, f in hechos if f["llamo_llm"]]
        llamadas = [f for _, f in hechos if f["llamo_llm"]]
        out[prov] = {
            "modelo": datos["modelo"],
            "aciertos": f"{sum(f['acierto'] for _, f in hechos)}/{len(casos)}",
            "por_tipo": por_tipo,
            "falsos_verdadera_sobre_falsas": sum(1 for c, f in hechos if c["esperado"] == "falsa" and f["veredicto"] == "verdadera"),
            "falsos_falsa_sobre_verdaderas": sum(1 for c, f in hechos if c["esperado"] == "verdadera" and f["veredicto"] == "falsa"),
            "segundos_medio": round(sum(tiempos) / len(tiempos), 2) if tiempos else None,
            "pct_json_valido": round(100 * sum(f["json_valido_primer_intento"] for f in llamadas) / len(llamadas)) if llamadas else None,
            "llamadas_llm": len(llamadas),
            "errores": sum(1 for _, f in hechos if f["error"]),
        }
    return out


def informe_md(casos: list[dict], corridas: dict, busquedas: dict) -> str:
    res = resumen(casos, corridas)
    L = ["# Comparación de modelos (verificación ligera)", "",
         f"{len(casos)} casos, una búsqueda Tavily por caso. Acierto = veredicto igual al esperado.", "",
         "Mistral se excluyó de la comparación por no tener API gratuita (responde 402).", "",
         "## Resumen por modelo", "",
         "| Proveedor | Modelo | Aciertos | Verdaderas | Falsas | Engañosas | No comp. | Falso «verdadera» (sobre falsas) | Falso «falsa» (sobre verdaderas) | Tiempo medio (s) | JSON válido 1.er intento | Errores |",
         "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for prov, r in res.items():
        if "no_disponible" in r:
            L.append(f"| {prov} | {PRESETS[prov].model} | no disponible: {r['no_disponible']} | | | | | | | | | |")
            continue
        t = r["por_tipo"]
        L.append(f"| {prov} | {r['modelo']} | {r['aciertos']} | {t['verdadera']} | {t['falsa']} | {t['enganosa']} | {t['no_comprobada']} | "
                 f"{r['falsos_verdadera_sobre_falsas']} | {r['falsos_falsa_sobre_verdaderas']} | {r['segundos_medio']} | {r['pct_json_valido']}% | {r['errores']} |")
    activos = [p for p, d in corridas.items() if not d.get("no_disponible")]
    L += ["", "## Por caso (veredicto de cada modelo; ✔ acierto, ✘ error)", "",
          "| Caso | Esperado | Resultados búsqueda | " + " | ".join(activos) + " |",
          "|---|---|---|" + "---|" * len(activos)]
    for c in casos:
        celdas = []
        for p in activos:
            f = corridas[p]["casos"].get(c["id"])
            if not f:
                celdas.append("—")
            else:
                celdas.append(f"{'✔' if f['acierto'] else '✘'} {f['veredicto'] or f['error']} ({f['fuentes_citadas']} fuentes, {f['segundos']} s)")
        L.append(f"| {c['id']} | {c['esperado']} | {len(busquedas[c['id']]['resultados'])} | " + " | ".join(celdas) + " |")
    L += ["", "## Explicaciones", ""]
    for c in casos:
        L.append(f"### {c['id']} (esperado: {c['esperado']})")
        for p in activos:
            f = corridas[p]["casos"].get(c["id"])
            if f:
                L.append(f"- **{p}** → {f['veredicto'] or f['error']}: {f['explicacion']}")
        L.append("")
    return "\n".join(L)


def main() -> int:
    modelos = MODELOS
    if "--solo" in sys.argv:
        modelos = [sys.argv[sys.argv.index("--solo") + 1]]
        assert modelos[0] in MODELOS, f"--solo debe ser uno de {MODELOS}"
    SALIDA.mkdir(exist_ok=True)
    env = dotenv_values(RAIZ / "backend" / ".env")
    casos = json.loads(CASOS.read_text(encoding="utf-8"))
    assert len(casos) <= 10
    busquedas = buscar_todo(casos, env)
    comp = cargar(COMPARACION, {"corridas": {}})
    corridas = comp["corridas"]
    for prov in modelos:
        preset = PRESETS[prov]
        datos = corridas.setdefault(prov, {"modelo": preset.model, "casos": {}})
        if datos.get("no_disponible"):
            continue
        clave = (env.get(f"{prov.upper()}_API_KEY") or "").strip()
        if not clave:
            datos["no_disponible"] = f"falta {prov.upper()}_API_KEY"
            guardar(COMPARACION, comp)
            continue
        llm = LlmClient(LlmSettings(preset.base_url, preset.model, clave, TIMEOUT, prov, preset.extra_body))
        for c in casos:
            if c["id"] in datos["casos"]:
                continue
            encontrados = [Resultado(**r) for r in busquedas[c["id"]]["resultados"]]
            resultados, originales = separar_original(encontrados, c["texto"], None)
            if not resultados:
                fila = {"veredicto": "no_comprobada", "explicacion": "(sin resultados: sin llamar al LLM)", "fuentes_citadas": 0,
                        "json_valido_primer_intento": True, "segundos": 0.0, "error": None, "llamo_llm": False}
            else:
                try:
                    fila = {**correr_caso(llm, c["texto"], resultados), "llamo_llm": True}
                except LlmError as exc:
                    msg = f"{exc.code}: {exc}"
                    if not datos["casos"] and any(m in msg for m in NO_DISPONIBLE):
                        datos["no_disponible"] = msg
                        print(f"{prov}: no disponible ({msg})", flush=True)
                        break
                    fila = {"veredicto": None, "explicacion": "", "fuentes_citadas": 0, "json_valido_primer_intento": False,
                            "segundos": 0.0, "error": msg, "llamo_llm": True}
                time.sleep(PAUSA)
            fila["acierto"] = fila["veredicto"] == c["esperado"]
            fila["factcheck"] = sum(r.origen == "factcheck" for r in encontrados)
            fila["originales"] = len(originales)
            datos["casos"][c["id"]] = fila
            guardar(COMPARACION, comp)  # progreso incremental
            print(f"{prov} {c['id']}: {fila['veredicto'] or fila['error']} (esperado {c['esperado']})", flush=True)
        llm.close()
        guardar(COMPARACION, comp)
    comp["resumen"] = resumen(casos, corridas)
    guardar(COMPARACION, comp)
    (SALIDA / "comparacion.md").write_text(informe_md(casos, corridas, busquedas), encoding="utf-8")
    print("listo")
    return 0


if __name__ == "__main__":
    sys.exit(main())
