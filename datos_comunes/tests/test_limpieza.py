"""Pruebas de los patrones de medios y firmas de la limpieza (issue #14).

Uso: bilstm/.venv/bin/python -m unittest discover -s datos_comunes/tests
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from datos_comunes.limpieza import VERSION_LIMPIEZA, limpiar  # noqa: E402


class MediosYFirmasTests(unittest.TestCase):
    def assertQuita(self, texto, patron, ausente, presente=()):
        resultado, aplicados = limpiar(texto)
        self.assertIn(patron, aplicados, resultado)
        for trozo in ausente:
            self.assertNotIn(trozo, resultado)
        for trozo in presente:
            self.assertIn(trozo, resultado)

    def assertIgual(self, texto):
        resultado, aplicados = limpiar(texto)
        self.assertEqual(resultado, texto)
        self.assertEqual(aplicados, [])

    def test_version_de_limpieza(self):
        self.assertTrue(VERSION_LIMPIEZA)

    def test_medio_dominio(self):
        self.assertQuita("Más detalles en elcomercio.pe/politica y en rpp.pe, dijo.", "medio_dominio",
                         ["elcomercio", "rpp.pe"], ["Más detalles en", "dijo."])
        self.assertQuita("Lo publicó cnnespanol.cnn.com ayer.", "medio_dominio", ["cnnespanol"])

    def test_dominio_ajeno_no_cambia(self):
        self.assertIgual("Escribe a contacto@miempresa.com para más información.")
        self.assertIgual("El portal parques.pe organiza la feria.")

    def test_medio_nombre_inequivoco(self):
        self.assertQuita("Lo informó RPP Noticias este lunes.", "medio_nombre", ["RPP"], ["este lunes"])
        self.assertQuita("El papa, en entrevista con Infobae, habló.", "medio_nombre", ["Infobae"])
        self.assertQuita("Dijo a Radio Sputnik el analista.", "medio_nombre", ["Sputnik"])
        self.assertQuita("Lo explica a BBC Mundo el doctor.", "medio_nombre", ["BBC"])
        self.assertQuita("Una nota de Perú21 y de Latina Noticias.", "medio_nombre", ["Perú21", "Latina"])

    def test_medio_atribucion_con_nombre_comun(self):
        self.assertQuita("El diario Correo informó del caso.", "medio_atribucion", ["Correo"], ["El diario", "informó"])
        self.assertQuita("Según Gestión, el dólar subió.", "medio_atribucion", ["Gestión"], ["el dólar subió"])
        self.assertQuita("Publicó el diario El Comercio al apuntar el hecho.", "medio_atribucion", ["Comercio"])
        self.assertQuita("De acuerdo con La República, hubo dos heridos.", "medio_atribucion", ["República"])

    def test_medio_atribucion_con_marca_y_preposicion(self):
        self.assertQuita("Se lo dijo a CNN en una entrevista.", "medio_atribucion", ["CNN"], ["en una entrevista"])
        self.assertQuita("Es columnista para RT desde 2015.", "medio_atribucion", ["RT"])

    def test_medio_marco(self):
        self.assertQuita("La alcaldesa renunció (El Comercio) ayer.", "medio_marco", ["Comercio"], ["renunció", "ayer"])
        self.assertQuita("Gestión - El dólar cerró al alza.", "medio_marco", ["Gestión"], ["El dólar cerró al alza."])
        self.assertQuita("El dólar cerró al alza. Correo", "medio_marco", ["Correo"], ["al alza."])
        self.assertQuita("El dólar cerró al alza | Trome", "medio_marco", ["Trome"])

    def test_firma_redaccion(self):
        self.assertQuita("El gobierno anunció medidas. Redacción Perú21", "firma_redaccion", ["Redacción", "Perú21"])
        self.assertQuita("Por Redacción Gestión, el gobierno anunció medidas.", "firma_redaccion",
                         ["Redacción", "Gestión"], ["el gobierno anunció medidas."])
        self.assertQuita("Escrito por Juan Pérez Gómez. El gobierno anunció medidas.", "firma_redaccion",
                         ["Juan", "Escrito"], ["El gobierno anunció medidas."])

    def test_escrito_por_en_medio_de_la_frase_no_cambia(self):
        self.assertIgual("El guion, escrito por Bin Zayed y Bin Salman, no cambió.")

    def test_pie_credito(self):
        self.assertQuita("El plan sigue en pie. Fuente: Infobae", "pie_credito", ["Infobae", "Fuente"])
        self.assertQuita("El plan sigue en pie. Fuente: BBC, Gerald Brown", "pie_credito", ["BBC", "Fuente"], ["Gerald"])
        self.assertQuita("Texto de la nota. Publicado originalmente en El Comercio.", "pie_credito", ["Comercio"])
        self.assertQuita("Texto de la nota. Todos los derechos reservados.", "pie_credito", ["derechos"])
        self.assertQuita("Texto de la nota. Fuente: Infobae.", "pie_credito", ["Infobae", "Fuente"])
        self.assertQuita("Texto de la nota. (Fuente: Exitosa)", "pie_credito", ["Exitosa", "Fuente"])

    def test_palabras_comunes_no_cambian(self):
        for texto in (
            "La tasa subió un 3 por ciento. Fuente: INEI.",
            "La tasa subió un 3 por ciento. Fuente: Ministerio de Salud.",
            "La gestión del gobierno fue criticada por el congreso.",
            "Envíe el correo electrónico a la oficina.",
            "El comercio ambulatorio crece en la ciudad.",
            "Ojo con los precios del mercado.",
            "El expreso de las seis llegó tarde.",
            "Expreso mi solidaridad con las víctimas.",
            "La Semana Santa fue tranquila.",
            "El subsecretario de Gestión del Departamento de Estado habló.",
            "La República Democrática del Congo declaró un brote.",
            "La vacuna Sputnik V fue aprobada.",
            "La prueba RT-PCR salió negativa.",
            "Viajó a El País Vasco con su familia.",
            "La Organización Panamericana de la Salud alertó del brote.",
            "El ministro habló en Proceso de paz con el ELN.",
            "Se lo contó al Reforma de la ley y a la Reforma agraria.",
            "Presentó el plan en Reforma y en ABC de la ciudad.",
            "El libro La Teología Feminista (ABC) salió en 2010.",
        ):
            with self.subTest(texto):
                self.assertIgual(texto)

    def test_el_medio_como_sujeto_sin_atribucion_no_cambia(self):
        self.assertIgual("Correo recibió una multa del regulador.")
        self.assertIgual("El Comercio abrió una nueva sede en Lima.")


if __name__ == "__main__":
    unittest.main()
