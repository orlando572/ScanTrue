"""Cuenta cuántos textos del conjunto común cambian con los patrones nuevos de medios (issue #14).

Solo lee `datasets/comun_v1/`; no escribe en `datasets/`. Imprime cifras por patrón y ejemplos.
Uso: bilstm/.venv/bin/python datos_comunes/informes/contar_limpieza_medios.py [--ejemplos 3]
"""

import argparse
import csv
import sys
from collections import Counter
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ))
from datos_comunes.limpieza import PATRONES_MEDIOS, limpiar  # noqa: E402

NUEVOS = {nombre for nombre, _, _ in PATRONES_MEDIOS}
ARCHIVOS = ("fragmentos_desarrollo.csv", "fragmentos_prueba_congelada.csv")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--ejemplos", type=int, default=3, help="ejemplos antes/después por patrón")
    args = parser.parse_args()
    csv.field_size_limit(10**9)
    for archivo in ARCHIVOS:
        with open(RAIZ / "datasets" / "comun_v1" / archivo, encoding="utf-8", newline="") as f:
            filas = list(csv.DictReader(f))
        por_patron, cambiados, ejemplos = Counter(), 0, {}
        for fila in filas:
            _, aplicados = limpiar(fila["texto"], ejemplos)
            nuevos = [a for a in aplicados if a in NUEVOS]
            por_patron.update(set(nuevos))
            cambiados += bool(nuevos)
        print(f"\n## {archivo}: {len(filas)} textos, {cambiados} cambian con patrones nuevos")
        for nombre in sorted(NUEVOS):
            print(f"- {nombre}: {por_patron[nombre]}")
            for antes, despues in ejemplos.get(nombre, [])[: args.ejemplos]:
                print(f"    antes:   {antes}\n    después: {despues}")


if __name__ == "__main__":
    main()
