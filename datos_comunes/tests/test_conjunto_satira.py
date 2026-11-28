"""Pruebas del conjunto con sátira (comun_v2): sitios retenidos, congelada estable y sin duplicados.

Las que leen `datasets/comun_v2/` se saltan si la carpeta no existe (un clon sin datasets/).
Uso: bilstm/.venv/bin/python -m unittest discover -s datos_comunes/tests
"""

import sys
import unittest
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from comun import BRAZOS, leer, particiones  # noqa: E402
from construir_comun import MUESTRA_USMSC, SATIRA_RETENIDA, muestrear  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
V1 = ROOT / "datasets/comun_v1"
V2 = ROOT / "datasets/comun_v2"
BRAZOS_SATIRA = ("ablacion_satira_v1.csv", "ablacion_satira_usmsc.csv")


class MuestraTests(unittest.TestCase):
    def test_muestra_reproducible_y_del_tamano_pedido(self):
        elegibles = [(f"a{i}", [f"t{i}"]) for i in range(500)]
        a, b = muestrear(elegibles, 100), muestrear(elegibles, 100)
        self.assertEqual(a, b)
        self.assertEqual(len(a), 100)
        self.assertEqual(len({x[0] for x in a}), 100)
        self.assertNotEqual(a, muestrear(elegibles[::-1], 100))

    def test_muestra_mas_grande_que_la_lista(self):
        self.assertEqual(len(muestrear([(1, 1)] * 3, MUESTRA_USMSC)), 3)

    def test_brazos_registrados(self):
        self.assertEqual(BRAZOS["satira_v1"], BRAZOS_SATIRA[0])
        self.assertEqual(BRAZOS["satira_usmsc"], BRAZOS_SATIRA[1])


@unittest.skipUnless((V2 / "manifest.json").is_file(), "falta datasets/comun_v2")
class ConjuntoSatiraTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dev = leer("fragmentos_desarrollo.csv", V2)
        cls.congelada = leer("fragmentos_prueba_congelada.csv", V2, abrir_congelada=True)
        cls.v1 = leer(BRAZOS_SATIRA[0], V2)
        cls.usmsc = leer(BRAZOS_SATIRA[1], V2)
        cls.prueba = leer("prueba_satira.csv", V2)

    def test_sitios_retenidos_solo_en_la_prueba_de_satira(self):
        self.assertEqual(set(self.prueba.dominio), SATIRA_RETENIDA)
        for nombre, frame in (("desarrollo", self.dev), ("congelada", self.congelada),
                              ("satira_v1", self.v1), ("satira_usmsc", self.usmsc)):
            with self.subTest(nombre):
                self.assertFalse(set(frame.dominio) & SATIRA_RETENIDA)

    def test_satira_toda_falsa_y_con_minimo_de_tokens(self):
        for frame in (self.v1, self.usmsc, self.prueba):
            self.assertTrue((frame.etiqueta_falsa == 1).all())
            self.assertTrue((frame.tokens_bilstm >= 100).all())

    def test_sin_grupos_compartidos(self):
        grupos = {"desarrollo": set(self.dev.grupo), "congelada": set(self.congelada.grupo),
                  "satira_v1": set(self.v1.grupo), "satira_usmsc": set(self.usmsc.grupo),
                  "prueba_satira": set(self.prueba.grupo)}
        nombres = list(grupos)
        for i, a in enumerate(nombres):
            for b in nombres[i + 1:]:
                with self.subTest(a=a, b=b):
                    self.assertFalse(grupos[a] & grupos[b])
        self.assertFalse(set(self.v1.id_articulo) & set(self.usmsc.id_articulo))

    def test_la_partición_con_ambos_brazos_no_tiene_fugas(self):
        for pliegue in ("F1", "F2", "F3", "todo"):
            with self.subTest(pliegue):
                datos = particiones(pliegue, ["satira_v1", "satira_usmsc"], V2, self.dev)
                self.assertFalse(set(datos["entrenamiento"].dominio) & SATIRA_RETENIDA)
                self.assertFalse(set(datos["entrenamiento"].grupo) & set(self.congelada.grupo))

    def test_sin_el_archivo_viejo_de_satira(self):
        self.assertFalse((V2 / "ablacion_satira.csv").exists())


@unittest.skipUnless((V1 / "manifest.json").is_file() and (V2 / "manifest.json").is_file(),
                     "faltan comun_v1 y comun_v2")
class CongeladaEstableTests(unittest.TestCase):
    def test_misma_congelada_que_comun_v1(self):
        antes = leer("fragmentos_prueba_congelada.csv", V1, abrir_congelada=True)
        despues = leer("fragmentos_prueba_congelada.csv", V2, abrir_congelada=True)
        self.assertEqual(set(antes.id_fragmento), set(despues.id_fragmento))
        a = antes.set_index("id_fragmento").sort_index()
        b = despues.set_index("id_fragmento").sort_index()
        pd.testing.assert_series_equal(a.grupo, b.grupo)
        pd.testing.assert_series_equal(a.etiqueta_falsa, b.etiqueta_falsa)
        pd.testing.assert_series_equal(a.fuente, b.fuente)

    def test_el_desarrollo_conserva_pliegues_y_grupos(self):
        antes = leer("fragmentos_desarrollo.csv", V1).set_index("id_fragmento")
        despues = leer("fragmentos_desarrollo.csv", V2).set_index("id_fragmento")
        comunes = antes.index.intersection(despues.index)
        self.assertGreaterEqual(len(comunes), len(antes) - 1)
        pd.testing.assert_series_equal(antes.loc[comunes].grupo, despues.loc[comunes].grupo)
        pd.testing.assert_series_equal(antes.loc[comunes].pliegue, despues.loc[comunes].pliegue)


if __name__ == "__main__":
    unittest.main()
