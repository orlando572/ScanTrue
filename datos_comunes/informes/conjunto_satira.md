# Conjunto con sátira (`comun_v2.0`) y BiLSTM reentrenado (issue #16)

Fecha: 28 de noviembre de 2026. Todo local: nada se registró, activó ni entregó; `datasets/comun_v1/` y `datasets/bilstm_produccion/` no se tocaron.

## 1. Decisión de la etiqueta

- La sátira se etiqueta **«falsa»** (2 clases). No cambia el contrato de la API, la web ni la extensión. Pasar a 3 clases tocaría más de 40 archivos y obligaría a reentrenar y recalibrar los dos modelos; queda para un incremento futuro.
- El 7 de nov de 2026 el plan común dejó la sátira fuera del conjunto principal («no es desinformación y hoy infla la validación»). Orlando pidió revertirlo el 28 de nov de 2026 para probar de nuevo, esta vez con una salvaguarda que entonces no existía: **sitios de sátira retenidos enteros** para medir con sátira nunca vista. La decisión previa se conserva en `docs/mejora_modelos/01_PLAN_COMUN.md`, con una nota nueva debajo.
- La sátira **no entra al desarrollo ni a la prueba congelada**: va en brazos de entrenamiento (como `usmsc`), así que la validación por fuente F1–F3 sigue siendo de noticias reales y falsas.

## 2. Conjunto `datasets/comun_v2/` (`VERSION = "comun_v2.0"`)

Generado con `bilstm/.venv/bin/python datos_comunes/construir_comun.py --sobrescribir` (≈45 s, determinista: dos corridas dan los mismos hashes). Semilla 42, entrada `datasets/unificado/todos_los_textos_unicos.csv`, limpieza `medios_v1` (`sha256_limpieza 6bda4e82…`, script `6e1f5136…`).

| Archivo | Filas (fragmentos) | Artículos real / falsa | Uso |
|---|---:|---|---|
| `fragmentos_desarrollo.csv` | 2.877 | 1.011 / 557 | F1–F3 (igual que v1.1) |
| `fragmentos_prueba_congelada.csv` | 555 | 201 / 109 | congelada (310 artículos) |
| `ablacion_satira_v1.csv` | 295 | 0 / 253 | brazo A: eldizque 135, elruinaversal 94, lavozpopular 24 |
| `ablacion_satira_usmsc.csv` | 122 | 0 / 100 | brazo B (se suma a A): muestra de USMSC SATIRE, semilla 42, `fuente = usmsc_satira`, sin sitio |
| `prueba_satira.csv` | 44 | 0 / 42 | `haynoticia.es` 32 + `elmundotoday.com` 10; nunca entra a entrenamiento ni validación |
| `ablacion_usmsc.csv`, `ablacion_politica.csv` | 1.684, 2.000 | sin cambios | brazos existentes |

`ablacion_satira.csv` (v1) ya no existe en `comun_v2`: traía los dos sitios retenidos.

**Proporción de sátira.** Orlando pidió que B llegara a ~30 % de las falsas de desarrollo, pero el brazo A solo (253 artículos) ya pesa 33 % de las falsas de entrenamiento (253 de 505 + 253), así que el objetivo no se podía cumplir sumando. Se fijó `MUESTRA_USMSC = 100` artículos (B: 353 de 858, 41 %). Es una decisión mía para dar una diferencia medible; se puede cambiar con esa constante.

**Procedencia y filtros.** Sátira de v1: 302 artículos de 5 dominios (el 302 es uno más que el 301 contado antes). USMSC SATIRE: 8.985 textos, 1 no español, 13 con menos de 100 tokens, 3 repetidos entre sí, 8.968 elegibles; ninguno repetido con v1 ni con el resto del conjunto. Cada artículo pasa por `limpiar`, español (`idioma_probable`), ≥ 100 tokens y la misma `fragmentar` que el resto. Deduplicación: los grupos existentes se calculan igual que en v1.1; la sátira de USMSC se agrupa **aparte** contra todo el conjunto (`candidatos_usmsc_satira`) y se descarta si comparte grupo con algo, para no mover grupos ni la congelada. Los brazos de sátira excluyen grupos de la congelada, del desarrollo y de `prueba_satira`; `prueba_satira` excluye además los de los brazos `usmsc` y `politica` (6 artículos retenidos y 1 corto fuera).

**Prueba congelada.** Mismos 555 ids, mismos grupos, etiquetas, fuentes y pliegue que `comun_v1`. Cambia el texto de 8 fragmentos (1,4 %) por la limpieza nueva. Desarrollo: 2.877 filas (1 fragmento cae por debajo de 100 tokens), 52 textos cambiados, 0 grupos o pliegues cambiados.

| Archivo | sha256 |
|---|---|
| `manifest.json` | `e355f93c4930bb7d790292864dc195ab06b1ff67d407c59370a34b8ff2b264c3` |
| `fragmentos_desarrollo.csv` | `63087ae4f6fc725e145c28fe4ea51afd70bcb5b1665ed6cbbc19fe4883c30065` |
| `fragmentos_prueba_congelada.csv` | `4a7922e5a5a28ff5083e1c626ba06bc095b10733b11a7a9c2eb967f4e18f8dd0` |
| `ablacion_satira_v1.csv` | `3c58c6fee55dc1e4ee13c0880a8cfe719720c35f7129dea8f994ba5991d2be37` |
| `ablacion_satira_usmsc.csv` | `b5937f9ca7251b034b75e0dd2c46d2b551235a60ee35ff26cf48e279e9f90428` |
| `prueba_satira.csv` | `b6fcbe38b8ca979dbcf8c96c2ffe10925b89ee0143b30d2c985afd6b47a157dc` |

## 3. Reentrenamientos (GPU, receta B6, semilla 42, 4 épocas, con pliegues)

`bilstm/entrenar.py reentrenar --receta <receta> --conjunto datasets/comun_v2 --salida datasets/entrenamientos/bilstm/<versión> --version <versión> --pliegues --dispositivo cuda` (≈70 s cada uno). Recetas (B6 con el campo `brazo` cambiado) en `datasets/comun_v2_corridas/recetas/`.

| Versión | Brazos | Salida |
|---|---|---|
| `comun_v2.0_R` (referencia) | usmsc | `datasets/entrenamientos/bilstm/comun_v2.0_R` |
| `comun_v2.0_A` | usmsc + satira_v1 | `datasets/entrenamientos/bilstm/comun_v2.0_A` |
| `comun_v2.0_B` | usmsc + satira_v1 + satira_usmsc | `datasets/entrenamientos/bilstm/comun_v2.0_B` |

Validación por fuente (predicciones fuera de pliegue, F1 macro por artículo / falsas alarmas; la fuente que se deja fuera nunca entrena con su propia sátira):

| | F1 (v1) | F2 (FakeDeS) | F3 (Polyglot) | Media F1 | Media falsas alarmas | F1 conjunto |
|---|---:|---:|---:|---:|---:|---:|
| R: B6 sin sátira | 0,590 / 21,8 % | 0,624 / 35,3 % | 0,573 / 41,7 % | 0,596 | 32,9 % | 0,609 |
| A: + sátira v1 | 0,590 / 21,8 % | 0,592 / 45,6 % | 0,470 / 9,0 % | 0,551 | 25,5 % | 0,578 |
| B: + USMSC | 0,557 / 39,0 % | 0,595 / 50,6 % | 0,495 / 9,5 % | 0,549 | 33,0 % | 0,574 |

(En F1 el brazo A coincide con R: su sátira es de la fuente `v1`, que en ese pliegue queda fuera.) **Elegido: A**, solo con F1–F3 y falsas alarmas fuera de pliegue: F1 igual que B (0,551 frente a 0,549) y bastante menos falsas alarmas (25,5 frente a 33,0 %). La sátira, además, **bajó** la validación frente a R (-0,045 de F1 medio), sobre todo en Polyglot, donde el recall de «falsa» cae a 0,13 (de 0,58): el modelo aprendió «parece sátira» y dejó de marcar las falsas de Polyglot. Se corrobora lo visto en B5.

## 4. Comparación final (una sola vez, solo para comparar)

`datos_comunes/comparar_candidato.py --abrir-congelada --candidato datasets/entrenamientos/bilstm/comun_v2.0_A`, de solo lectura. **Por qué se abre la congelada:** la regla de aceptación pide comparar con el activo B6 sobre esa prueba, y es la única comparable. Se abre con el parámetro explícito `abrir_congelada=True` de `comun.leer`, una vez, con el candidato ya elegido por la validación; ninguna variante se eligió con ella (la congelada ya se había usado el 11 de nov, y esta lectura no es inédita). Resultados en `datasets/comun_v2_corridas/comparacion_candidato/` (`metricas.json`, `RESUMEN.md`).

Prueba congelada (310 artículos, umbral 0,5; B6 activo con los textos de `comun_v2`, por eso 0,671 y no 0,678):

| Modelo | F1 macro art. | IC 95 % | Falsas alarmas | Recall falsa |
|---|---:|---|---:|---:|
| B6 activo | 0,671 | [0,611; 0,725] | 17,4 % | 0,505 |
| Candidato A | 0,616 | [0,557; 0,671] | 21,4 % | 0,440 |

Diferencia de F1 (A − B6): -0,054 [-0,103; -0,006]. Por fuente (F1): FakeDeS 0,461 vs 0,592; FalleDesinfo 0,451 vs 0,396; Polyglot 0,760 vs 0,777; v1 0,622 vs 0,648.

Prueba de sátira (42 artículos de sitios retenidos, recall de «falsa» por artículo): A 0,310 (haynoticia 0,344, elmundotoday 0,200) frente a B6 0,262 (0,281, 0,200).

## 5. Regla de aceptación

**No se cumple.** El candidato no iguala el F1 de B6 (0,616 frente a 0,671, con la diferencia por debajo de cero en el IC) y sube las falsas alarmas (21,4 frente a 17,4 %). **Recomendación: mantener B6 como BiLSTM activo.** Mejora poco el recall de sátira no vista (+5 puntos, 2 artículos de 42), a costa de lo demás.

## 6. Riesgos y límites

- Con 3 dominios de sátira en español en v1 y una muestra de USMSC sin sitio, el modelo aprende el estilo de pocos medios; el recall en sitios nunca vistos sigue bajo (0,31).
- La sátira como «falsa» sube las falsas alarmas y baja el recall de falsas reales (Polyglot en especial).
- La calibración del candidato es provisional (T = 1); no se calibró ni se combinó con BETO, y el OOF de BETO es de `comun_v1`.
- `prueba_satira.csv` es pequeña (42 artículos, 2 sitios): su recall tiene mucho ruido.
- La congelada ya no es inédita; la comparación no sirve para elegir.
- Sin conjunto de sátira con más sitios; no se recolectó nada de internet.

## 7. Entrega a Evelyn (no entregada)

- Carpeta: `datasets/comun_v2/` (copiar completa, con `pliegues.json` y `REPORTE.md`). Versión `comun_v2.0`. Semilla 42.
- sha256 de `manifest.json`: `e355f93c4930bb7d790292864dc195ab06b1ff67d407c59370a34b8ff2b264c3`; de `fragmentos_desarrollo.csv`: `63087ae4f6fc725e145c28fe4ea51afd70bcb5b1665ed6cbbc19fe4883c30065` (`comun.leer` falla si no coinciden).
- Brazos para la sátira: A = `satira_v1`; B = `satira_v1` + `satira_usmsc` (más `usmsc` si repite la receta M3b). Elegido por el BiLSTM: A. Para mBERT hay que decidir con su propia validación por fuente; la sátira en BiLSTM no mejoró, así que lo prudente es compararla contra la receta sin sátira.
- Prueba congelada: `fragmentos_prueba_congelada.csv` (sha `4a7922e5…`), mismos ids y grupos que en `comun_v1`, texto con la limpieza `medios_v1`. Prueba de sátira: `prueba_satira.csv` (`b6fcbe38…`), solo para medir recall al final.
- Código: `datos_comunes/construir_comun.py` (sha `6e1f5136…`) y `limpieza.py` (`6bda4e82…`); los brazos nuevos están registrados en `datos_comunes/comun.py` (`satira_v1`, `satira_usmsc`) y como opción `--brazo` en `bilstm/entrenar.py` y `mBERT/entrenar.py`.

## 8. Cambios en el repositorio

`datos_comunes/construir_comun.py` (sátira, retenidos, muestra, cambios respecto al anterior, `VERSION`), `datos_comunes/comun.py`, `datos_comunes/cruces.py`, `bilstm/entrenar.py` y `mBERT/entrenar.py` (nombres de brazo), `datos_comunes/comparar_candidato.py` (nuevo), `datos_comunes/tests/test_conjunto_satira.py` (nuevo), `docs/mejora_modelos/01_PLAN_COMUN.md` (nota).
