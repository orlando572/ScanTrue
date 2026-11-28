"""Comparación final de un BiLSTM candidato con el activo, sobre la prueba congelada y la prueba de sátira.

Uso (una sola vez, con el candidato ya elegido por la validación por fuente):
  bilstm/.venv/bin/python datos_comunes/comparar_candidato.py --abrir-congelada \
      --candidato datasets/entrenamientos/bilstm/<version> [--conjunto datasets/comun_v2]

Es de solo lectura: no entrena, no registra ni activa nada. Abre `fragmentos_prueba_congelada.csv`
con el parámetro explícito `abrir_congelada=True` de `comun.leer` (por eso exige `--abrir-congelada`):
se abre solo para COMPARAR al candidato con el activo, nunca para elegir variantes. Predice con el
`modelo.pt` guardado de cada uno (lo que se desplegaría), umbral 0,5 por artículo (media de sus
fragmentos); la temperatura no cambia ese umbral. `prueba_satira.csv` (sitios retenidos, todo falsa)
mide el recall de «falsa» con sátira que ningún modelo vio.

Escribe en `<conjunto>_corridas/comparacion_candidato/` (se niega a sobrescribir): `metricas.json`,
`predicciones_*.csv` y `RESUMEN.md`.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import torch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "datos_comunes"))
sys.path.insert(0, str(ROOT / "bilstm"))
from comun import leer, manifiesto  # noqa: E402
from evaluar_comun import bootstrap_f1, bootstrap_pareado, metricas, por_articulo  # noqa: E402

ACTIVO = ROOT / "datasets/bilstm_produccion/modelo"


def pesos_de(carpeta: Path) -> Path:
    """`modelo.pt` según el contrato de la carpeta (rutas desde la raíz o relativas a la carpeta)."""
    contrato = json.loads((carpeta / "contrato.json").read_text("utf-8"))
    ruta = Path(next(iter(contrato["checkpoints"].values()))["ruta"])
    return ROOT / ruta if (ROOT / ruta).is_file() else carpeta / ruta


def predecir(pesos: Path, frame: pd.DataFrame, dispositivo: torch.device) -> np.ndarray:
    from entrenar import predecir_guardado

    z = predecir_guardado(pesos, frame, dispositivo)
    return np.asarray(z[:, 1] - z[:, 0], dtype=float)  # logit_falsa − logit_real


def bloque(frame: pd.DataFrame, z: np.ndarray) -> dict:
    marco = frame.assign(p=1 / (1 + np.exp(-z)))
    arts = por_articulo(marco)
    salida = {"articulo": metricas(arts.y, arts.p), "fragmento": metricas(marco.etiqueta_falsa, marco.p),
              "bootstrap": bootstrap_f1(marco), "por_fuente": {}}
    for fuente, sub in marco.groupby("fuente"):
        a = por_articulo(sub)
        salida["por_fuente"][fuente] = {"articulos": int(len(a)), "articulo": metricas(a.y, a.p)}
    return salida


def recall_satira(prueba: pd.DataFrame, z: np.ndarray) -> dict:
    marco = prueba.assign(p=1 / (1 + np.exp(-z)))
    arts = marco.groupby("id_articulo").agg(p=("p", "mean"), dominio=("dominio", "first")).reset_index()
    salida = {"articulos": int(len(arts)), "recall_articulo": float((arts.p >= 0.5).mean()),
              "recall_fragmento": float((marco.p >= 0.5).mean()), "por_dominio": {}}
    for dominio, sub in arts.groupby("dominio"):
        salida["por_dominio"][dominio] = {"articulos": int(len(sub)), "recall_articulo": float((sub.p >= 0.5).mean())}
    return salida


def resumen_md(r: dict) -> str:
    nombres = list(r["modelos"])
    filas = ["| Modelo | F1 macro art. | IC 95 % | Falsas alarmas art. | Recall falsa art. | AUC frag. |",
             "| --- | ---: | --- | ---: | ---: | ---: |"]
    for n in nombres:
        b = r["modelos"][n]["congelada"]
        ic = b["bootstrap"]["articulo_ic95"]
        filas.append(f"| {n} | {b['articulo']['f1_macro']:.3f} | [{ic[0]:.3f}; {ic[1]:.3f}] | "
                     f"{100 * b['articulo']['tasa_falsas_alarmas']:.1f} % | {b['articulo']['recall_falsa']:.3f} | "
                     f"{b['fragmento']['auc_roc']:.3f} |")
    fuentes = sorted({f for n in nombres for f in r["modelos"][n]["congelada"]["por_fuente"]})
    por_fuente = ["| Modelo | " + " | ".join(fuentes) + " |", "| --- |" + " ---: |" * len(fuentes)]
    for n in nombres:
        f = r["modelos"][n]["congelada"]["por_fuente"]
        por_fuente.append(f"| {n} | " + " | ".join(f"{f[x]['articulo']['f1_macro']:.3f} (n={f[x]['articulos']})"
                                                   for x in fuentes) + " |")
    satira = ["| Modelo | Artículos | Recall falsa art. | Recall falsa frag. | " +
              " | ".join(r["dominios_satira"]) + " |", "| --- | ---: | ---: | ---: |" + " ---: |" * len(r["dominios_satira"])]
    for n in nombres:
        s = r["modelos"][n]["prueba_satira"]
        satira.append(f"| {n} | {s['articulos']} | {s['recall_articulo']:.3f} | {s['recall_fragmento']:.3f} | " +
                      " | ".join(f"{s['por_dominio'][d]['recall_articulo']:.3f}" for d in r["dominios_satira"]) + " |")
    p = r["diferencia_candidato_menos_activo"]
    return "\n".join([
        f"# Comparación del candidato con el activo ({r['fecha']})", "",
        f"Conjunto `{r['conjunto']}` ({r['version_conjunto']}); congelada: {r['fragmentos_congelada']} fragmentos de "
        f"{r['articulos_congelada']} artículos. Evaluada para comparar, no para elegir.", "",
        "## Prueba congelada (por artículo, umbral 0,5)", "", *filas, "",
        f"Diferencia de F1 macro (candidato − activo), bootstrap pareado: {p['diferencia']:+.3f} "
        f"[{p['ic95'][0]:+.3f}; {p['ic95'][1]:+.3f}], P(candidato mejor) = {p['prob_a_mejor']:.2f}.", "",
        "## Por fuente (F1 macro por artículo)", "", *por_fuente, "",
        "## Prueba de sátira (sitios retenidos, todo «falsa»)", "", *satira, ""]) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--abrir-congelada", action="store_true",
                        help="confirma que se abre la prueba congelada solo para comparar")
    parser.add_argument("--candidato", type=Path, required=True)
    parser.add_argument("--referencia", type=Path, default=ACTIVO, help="BiLSTM activo (solo lectura)")
    parser.add_argument("--conjunto", type=Path, default=ROOT / "datasets/comun_v2")
    parser.add_argument("--salida", type=Path)
    parser.add_argument("--dispositivo", choices=("cuda", "cpu"), default="cuda")
    args = parser.parse_args()
    if not args.abrir_congelada:
        raise SystemExit("La prueba congelada se abre solo para comparar: añade --abrir-congelada.")
    salida = args.salida or args.conjunto.parent / f"{args.conjunto.name}_corridas" / "comparacion_candidato"
    if salida.exists():
        raise SystemExit(f"Ya existe {salida}: la comparación no se repite.")
    dispositivo = torch.device(args.dispositivo)

    congelada = leer("fragmentos_prueba_congelada.csv", args.conjunto, abrir_congelada=True)
    prueba = leer("prueba_satira.csv", args.conjunto)
    modelos = {"candidato": args.candidato, "activo_B6": args.referencia}
    resultados, logits = {}, {}
    salida.mkdir(parents=True, exist_ok=False)
    for nombre, carpeta in modelos.items():
        pesos = pesos_de(carpeta)
        z_c, z_s = predecir(pesos, congelada, dispositivo), predecir(pesos, prueba, dispositivo)
        logits[nombre] = z_c
        resultados[nombre] = {"carpeta": str(carpeta), "congelada": bloque(congelada, z_c),
                              "prueba_satira": recall_satira(prueba, z_s)}
        pd.DataFrame({"id_fragmento": congelada.id_fragmento, "logit_falsa_menos_real": z_c}).to_csv(
            salida / f"predicciones_congelada_{nombre}.csv", index=False)
        pd.DataFrame({"id_fragmento": prueba.id_fragmento, "logit_falsa_menos_real": z_s}).to_csv(
            salida / f"predicciones_prueba_satira_{nombre}.csv", index=False)
    pareado = bootstrap_pareado(congelada.assign(p=1 / (1 + np.exp(-logits["candidato"]))),
                                congelada.assign(p=1 / (1 + np.exp(-logits["activo_B6"]))))
    resultado = {"fecha": f"{dt.datetime.now():%Y-%m-%d %H:%M}", "conjunto": args.conjunto.name,
                 "version_conjunto": manifiesto(args.conjunto)["version"],
                 "fragmentos_congelada": int(len(congelada)), "articulos_congelada": int(congelada.id_articulo.nunique()),
                 "dominios_satira": sorted(set(prueba.dominio)), "modelos": resultados,
                 "diferencia_candidato_menos_activo": pareado}
    (salida / "metricas.json").write_text(json.dumps(resultado, ensure_ascii=False, indent=2), "utf-8")
    (salida / "RESUMEN.md").write_text(resumen_md(resultado), "utf-8")
    print((salida / "RESUMEN.md").read_text("utf-8"))


if __name__ == "__main__":
    main()
