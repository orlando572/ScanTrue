# Limpieza de medios, firmas y URLs (issue #14)

Una sola función, `limpiar` de `datos_comunes/limpieza.py`, la usan el entrenamiento (`construir_comun.py`, `estandar.py`) y la API. La API la aplica en `backend/services/text_cleaning.py::clean_for_models` solo a lo que leen los modelos (después de `clean_news_text` y antes de los recortes de BiLSTM y BETO). `original_text` (el texto que se muestra), los fragmentos y la huella de la caché del texto no cambian. La columna `texto` guarda lo que leyeron los modelos, así que la verificación web y el registro en blockchain usan el texto ya limpio. Si la limpieza deja el texto vacío se usa el texto sin ella. `VERSION_LIMPIEZA` (`medios_v1`) entra en `models_fingerprint()` como `limpieza=medios_v1`, así que la caché no reutiliza resultados calculados con otra limpieza.

## Patrones nuevos

Todos sensibles a mayúsculas. Los nombres que son palabras comunes (Gestión, Correo, Expreso, Ojo, El Comercio, La República, Trome, Semana…) solo se quitan con atribución delante, entre paréntesis o como firma al inicio/fin. No se quita el nombre si va seguido de otra palabra con mayúscula (`El País Vasco`, `Sputnik V`, `RT-PCR`).

| Patrón | Qué quita |
|---|---|
| `medio_dominio` | Dominios de medios sin protocolo (`elcomercio.pe/...`, `rpp.pe`, `cnnespanol.cnn.com`…) |
| `firma_redaccion` | «Redacción Perú21», «Por Redacción …», «Equipo de Redacción …», «Escrito por Nombre Apellido» (solo al inicio o tras un punto) |
| `pie_credito` | «Fuente: <medio>», «Tomado de», «Publicado originalmente en», «Vía», «Copyright ©», «Todos los derechos reservados», «Fuente: Nombre» al final |
| `medio_nombre` | Nombres inequívocos en cualquier lugar: RPP (Noticias), Infobae, Perú21, Latina Noticias, Exitosa Noticias, América Noticias, Willax, Agencia Andina, BBC Mundo, CNN en Español, Radio Sputnik, HispanTV, teleSUR, «Diario Correo/Ojo/Expreso/Gestión/Trome/Uno» |
| `medio_atribucion` | Nombre de medio tras «según», «de acuerdo con», «informó», «publicó», «el diario/portal/canal…», «la revista/agencia/cadena…», «en una entrevista para»; y marcas fuertes (CNN, BBC, RT, Sputnik, Telemundo, El País, Clarín…) tras «a/en/para/vía» |
| `medio_marco` | `(El Comercio)`, `Gestión - …` al inicio, `… | Trome` o `… Correo` como cierre |

Ejemplos (antes → después, recortados):

- `según CNN. La intención` → `según . La intención`
- `publicó el diario El Comercio al apuntar` → `publicó el diario al apuntar`
- `a BBC Mundo que el fenómeno` → `a que el fenómeno`
- `Fuente: BBC, Gerald C. Brown` → `, Gerald C. Brown`
- `medalla (CNN Español) - Río podría` → `medalla ( ) - Río podría`

## Cuántos textos cambian (conjunto común `datasets/comun_v1/`, solo lectura)

Comando: `bilstm/.venv/bin/python datos_comunes/informes/contar_limpieza_medios.py` (no escribe en `datasets/`). El conjunto ya pasó por la limpieza anterior, por lo que las firmas y URLs más frecuentes ya no están; quedan sobre todo atribuciones a medios.

| Patrón | Desarrollo (2878) | Prueba congelada (555) |
|---|---|---|
| `medio_atribucion` | 32 | 5 |
| `medio_nombre` | 20 | 2 |
| `medio_marco` | 1 | 0 |
| `pie_credito` | 1 | 0 |
| `firma_redaccion` | 0 | 0 |
| `medio_dominio` | 0 | 0 |
| **Textos distintos que cambian** | **54 (1,9 %)** | **7 (1,3 %)** |

Los dominios no aparecen en el texto (están en la columna `dominio`). Los patrones de firma y dominio se probaron con ejemplos reales en `datos_comunes/tests/test_limpieza.py`; en el conjunto actual quedan en 0 porque la limpieza previa y la fuente ya los habían quitado. Habrá más cambios cuando entren noticias peruanas (panel, RPP, Gestión…).

## Revisión a mano (unos 45 ejemplos)

Falsos positivos encontrados y corregidos (3):

1. `Significado y Valoración (ABC)`: ABC es la sigla de un libro. Ya no se quitan `(ABC)` ni `(RT)` entre paréntesis.
2. `habló en Proceso de paz` y `la Reforma agraria`: tras «a/en/para/vía» ya no se quitan Proceso, Reforma ni ABC (palabras normales sin artículo); con «según», «el diario…» sí.
3. `guion escrito por Bin Zayed` y `co-escrito por Chomsky`: «escrito por» a mitad de frase no es firma. Ahora «Escrito por» solo cuenta con mayúscula al inicio o tras un punto.

Casos que se quitan y se dejan, a decisión del revisor: `BBC Mundo intentó obtener…` (el medio es sujeto, pero es nombre inequívoco) y `Señora Acero (Telemundo)` (canal de la serie). El resto eran atribuciones («según CNN», «dijo a Sputnik», «el diario Reforma», «Fuente: BBC») correctas. Quitar deja a veces frases como «según .»; es lo mismo que hacen los patrones anteriores.

Sin cambios, con prueba: «la gestión del gobierno», «el correo electrónico», «el comercio ambulatorio», «Expreso mi solidaridad», «Semana Santa», «La República Democrática del Congo», «Sputnik V», «RT-PCR», «El País Vasco», «Organización Panamericana de la Salud», «Gestión» en cargos de gobierno.

## Quitar o marcador `[MEDIO]`

Prueba con el BiLSTM desplegado (solo inferencia, `comun_v1.1_B6`), sobre los fragmentos de desarrollo y de la prueba congelada, con tres variantes: texto original, quitar (`" "`) y marcador (`[MEDIO]`, que el tokenizador `\w+` del BiLSTM convierte en la palabra real «medio»).

| Conjunto | Variante | F1 | Exactitud | Cambios de clase vs. original |
|---|---|---|---|---|
| Desarrollo (2878; el modelo entrenó con él) | original | 1,0000 | 1,0000 | – |
| | quitar | 0,9994 | 0,9997 | 1 |
| | marcador | 1,0000 | 1,0000 | 0 |
| Prueba congelada (555) | original | 0,5341 | 0,7045 | – |
| | quitar | 0,5284 | 0,7009 | 2 |
| | marcador | 0,5314 | 0,7045 | 2 |

La diferencia es ruido: el desarrollo es entrenamiento (F1 = 1), la prueba congelada cambia en 7 textos y el modelo actual se entrenó con el texto sin esta limpieza. La prueba solo mide qué pasa al quitar el nombre sobre un modelo viejo; una comparación válida exige reentrenar (issue #16).

**Decisión: quitar.** Empata en métricas, es coherente con los demás patrones (reemplazan por espacio), el marcador entraría al BiLSTM como la palabra común «medio» (y al vocabulario como un token más que el modelo no vio al entrenar), y no hay que cambiar el tokenizador ni BETO. Si al reentrenar conviene, se puede probar el marcador cambiando el reemplazo de `PATRONES_MEDIOS` y subiendo `VERSION_LIMPIEZA`.

## Alcance y límites

- No se reentrenó ni se regeneró ningún conjunto; los modelos desplegados se entrenaron con la limpieza anterior. La API ya les pasa el texto con la limpieza nueva (que además aplica `normalizar`, igual que el entrenamiento), así que el efecto completo llega al reentrenar (#16).
- La lista de medios es de peruanos y de habla hispana frecuentes; se amplía en `_SOLO_NOMBRE`, `_COMUNES`, `_MARCAS` y `_DOMINIOS` de `limpieza.py`.
