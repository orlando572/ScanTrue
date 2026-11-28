# BETO reentrenado con `comun_v2.0` y combinación recalibrada (issue #19)

Fecha: 28 de noviembre de 2026. Todo local: nada se registró, activó ni entregó; `datasets/mbert_produccion/`, `datasets/bilstm_produccion/` y `datasets/combinacion_produccion/` no se tocaron.

**Decisión: no activar ningún modelo nuevo.** Se mantienen B6 (BiLSTM) y M3b (BETO) con la combinación actual. Las razones están en las secciones 3 a 5.

## 1. Datos y receta

- Conjunto: `datasets/comun_v2/` tal como lo entregó Orlando. Se comprobaron los sha256 de `manifest.json` (`e355f93c…b264c3`), `fragmentos_desarrollo.csv` (`63087ae4…c30065`), `fragmentos_prueba_congelada.csv` (`4a7922e5…f8dd0`) y `prueba_satira.csv` (`b6fcbe38…a157dc`): coinciden con los de `conjunto_satira.md`.
- Receta: la de BETO M3b (`datasets/comun_v1_corridas/mbert/final/todo_s42/config.json`: `dccuchile/bert-base-spanish-wwm-cased`, 256 tokens, lr 2e-5, 3 épocas, lote efectivo 16, BF16, semilla 42). Solo cambia el campo `brazo`. Recetas en `datasets/comun_v2_corridas/mbert/recetas/`.
- Entrenamiento: `mBERT/entrenar.py reentrenar --receta <receta> --conjunto datasets/comun_v2 --salida datasets/entrenamientos/mbert/<versión> --version <versión> --pliegues --dispositivo cuda` (RTX 5060, unos 10 minutos por variante con sus tres pliegues).

| Versión | Brazos | Salida |
|---|---|---|
| `comun_v2.0_R` (referencia) | `usmsc` | `datasets/entrenamientos/mbert/comun_v2.0_R` |
| `comun_v2.0_A` | `usmsc` + `satira_v1` | `datasets/entrenamientos/mbert/comun_v2.0_A` |
| `comun_v2.0_B` | `usmsc` + `satira_v1` + `satira_usmsc` | `datasets/entrenamientos/mbert/comun_v2.0_B` |

## 2. Validación por fuente (predicciones fuera de pliegue)

F1 macro por artículo / falsas alarmas. La fuente que se deja fuera nunca entrena con su propia sátira.

| | F1 (v1) | F2 (FakeDeS) | F3 (Polyglot) | Media F1 | Media falsas alarmas | F1 conjunto |
|---|---:|---:|---:|---:|---:|---:|
| R: sin sátira | 0,751 / 6,3 % | 0,687 / 25,3 % | 0,733 / 5,9 % | **0,723** | 12,5 % | 0,733 |
| A: + sátira v1 | 0,752 / 6,5 % | 0,706 / 24,9 % | 0,698 / 3,4 % | 0,719 | 11,6 % | 0,729 |
| B: + USMSC | 0,712 / 20,3 % | 0,687 / 34,4 % | 0,554 / 0,8 % | 0,651 | 18,5 % | 0,671 |

- R y A empatan: la diferencia de F1 medio (0,004) queda muy por debajo del margen de 0,02 de la regla común. La sátira no mejora a BETO.
- B empeora de forma clara. En Polyglot el F1 de «falsa» cae de 0,629 (R) a 0,313: el modelo aprende «parece sátira» y deja de marcar falsas reales. Es lo mismo que Orlando vio en el BiLSTM.
- **Elegido: R**, la variante más simple y la misma receta que M3b. Su F1 medio (0,723) coincide con el de M3b en `comun_v1` (0,721).

## 3. Combinación recalibrada

Pareja BiLSTM `comun_v2.0_R` (la de Orlando, sin sátira, equivalente a B6 pero con predicciones sobre `comun_v2`) + BETO `comun_v2.0_R`, con el peso de diseño de 0,2 para el BiLSTM. Se usó `calibrar_conjunto.calibrar_predicciones`, que trabaja con las etiquetas de las propias predicciones, sin tocar los contratos. Resultados en `datasets/comun_v2_corridas/calibracion_R/`.

- Temperaturas: BiLSTM **7,2764** (la actual es 8,4468), BETO **2,4399** (la actual es 2,1347).
- Validación por fuente: la combinación (peso 0,2) da F1 0,725 y 10,5 % de falsas alarmas. Frente a BETO calibrado solo, la diferencia es +0,001 (IC 95 % [-0,005; +0,008]); frente a la media 70/30 sin calibrar, +0,004 ([-0,005; +0,014]). El BiLSTM aporta poco: con peso 0 el F1 es 0,724.
- Niveles de la extensión (parámetros finales): 2 de 5 quedan fuera de objetivo (20–40 % y ≥ 80 %). La referencia con la media 70/30 sin calibrar falla en uno (≥ 80 %).
- La regla de discrepancia sigue sin aplicarse (sube el F1 de 0,735 a 0,738–0,741 en validación, pero no se decidió).

## 4. Prueba congelada (se abrió una sola vez, para comparar)

Los cuatro modelos se predicen con los pesos guardados de cada uno (`modelo.pt` y `best_model/`), umbral 0,5 por artículo. Las parejas combinan los logits calibrados con la fórmula de la combinación (0,2 / 0,8). Resultados en `datasets/comun_v2_corridas/comparacion_pareja/`.

310 artículos, 555 fragmentos:

| Modelo | F1 macro art. | IC 95 % | Falsas alarmas | Recall falsa | AUC frag. |
|---|---:|---|---:|---:|---:|
| B6 (activo) | 0,671 | [0,611; 0,725] | 17,4 % | 0,505 | 0,706 |
| BiLSTM R | 0,658 | [0,598; 0,716] | 11,9 % | 0,422 | 0,696 |
| M3b (activo) | 0,829 | [0,781; 0,874] | 2,0 % | 0,633 | 0,890 |
| BETO R | 0,835 | [0,791; 0,878] | 5,0 % | 0,688 | 0,890 |
| **Pareja actual** (B6 + M3b) | **0,826** | [0,778; 0,871] | 2,5 % | 0,633 | 0,887 |
| **Pareja nueva** (BiLSTM R + BETO R) | 0,819 | [0,771; 0,866] | 5,5 % | 0,661 | 0,888 |

F1 por fuente (n artículos):

| Modelo | FakeDeS (79) | FalleDesinfo (32) | Polyglot (103) | v1 (96) |
|---|---:|---:|---:|---:|
| Pareja actual | 0,818 | 0,407 | 0,892 | 0,816 |
| Pareja nueva | 0,742 | 0,407 | 0,926 | 0,829 |

- Pareja nueva − actual: **-0,007** de F1 (bootstrap pareado, IC 95 % [-0,036; +0,022], P(nueva mejor) = 0,31).
- BETO R − M3b: +0,006 ([-0,025; +0,035], P = 0,64), con 3 puntos más de falsas alarmas.
- El F1 de B6 (0,671) coincide con el que midió Orlando con los mismos textos de `comun_v2`.

Prueba de sátira (42 artículos de `haynoticia.es` y `elmundotoday.com`, recall de «falsa» por artículo): pareja nueva 0,357 (haynoticia 0,406; elmundotoday 0,200); pareja actual 0,310 (0,406; 0,000). La diferencia es de 2 artículos de 42, sin significado estadístico.

## 5. Decisión

| Modelo | Decisión | Motivo |
|---|---|---|
| BETO R (`comun_v2.0_R`) | **No activar** | +0,006 de F1 sobre M3b, dentro del ruido, con más falsas alarmas (5,0 % frente a 2,0 %). No hay razón para cambiar un modelo que ya funciona. |
| BETO A y B | **No activar** | Sin mejora (A) o peor (B) en la validación por fuente. |
| BiLSTM R | **No activar** | Equivale a B6 (F1 0,596 frente a 0,595 en validación, 0,658 frente a 0,671 en la congelada). Solo sirvió para calibrar la combinación sobre `comun_v2`. |
| Combinación recalibrada (R + BETO R) | **No activar** | Incumple el criterio acordado con Orlando (28 nov 2026): las dos se activan juntas solo si la pareja nueva no baja el F1 ni sube las falsas alarmas frente a B6 + M3b. Baja el F1 (0,819 frente a 0,826; -0,007, IC [-0,036; +0,022]) y sube las falsas alarmas (5,5 % frente a 2,5 %). |

Se mantienen B6 + M3b y `datasets/combinacion_produccion/combinacion.json` sin cambios.

## 6. Límites

- La congelada ya no es inédita (se usó el 11 de nov y el 28 de nov para el BiLSTM de Orlando): esta comparación sirve para comparar, no para elegir. Ninguna variante se eligió con ella; la elección de R salió de la validación por fuente.
- Una sola semilla (42) por variante. Los IC reflejan el remuestreo de artículos, no la variación entre semillas.
- La prueba de sátira es pequeña (42 artículos, 2 sitios): su recall tiene mucho ruido.
- La tabla de niveles de la extensión queda peor con la combinación recalibrada (2 niveles fuera de objetivo, frente a 1 con la actual). Otro motivo para no cambiarla.
- Las palabras resaltadas (#21) dependen de los modelos finales: con esta decisión se calculan sobre B6 + M3b.

## 7. Cambios en el repositorio

Solo este informe. Los modelos, las recetas, las predicciones y los resultados quedan en `datasets/` (fuera de Git); el script de comparación de parejas era temporal y no se incorpora.
