# Código común a BiLSTM y mBERT

Construye el conjunto común `datasets/comun_v1/`, lo lee por pliegues y evalúa las predicciones de cualquier modelo con las mismas métricas. Plan: [docs/mejora_modelos/01_PLAN_COMUN.md](../docs/mejora_modelos/01_PLAN_COMUN.md).

```
datos_comunes/
├── construir_comun.py   Construye datasets/comun_v1/ desde datasets/unificado/
├── limpieza.py          Limpieza de marcas de medio (URLs, agencias, nombres y dominios de medios, firmas,
│                        pies de crédito) y detector de idioma. La usan el entrenamiento y la API
│                        (backend/services/text_cleaning.py); `VERSION_LIMPIEZA` entra en la huella de la caché
├── informes/            Informe de la limpieza de medios y su script de conteo (solo lee datasets/)
├── grupos.py            Agrupa copias y noticias relacionadas para que no crucen particiones
├── estandar.py          Estándar de fila de cualquier dataset nuevo (hoy, el del panel): limpieza,
│                        tope de 400 tokens y fragmentos de 100–200 tokens en oraciones completas
├── cruces.py            Casi duplicados y cruces de un texto con comun_v1 (índice compacto)
├── comun.py             Lee el conjunto y arma pliegues y validación interna
├── evaluar_comun.py     Métricas por artículo, bootstrap, temperatura y niveles de la extensión
├── referencias.py       Referencias: solo longitud y TF-IDF de caracteres
├── calibrar_conjunto.py Calibración conjunta: temperaturas, combinación BiLSTM + mBERT y niveles
├── reentrenar.py        Partes comunes del subcomando `reentrenar` de los dos scripts (panel de Entrenamiento)
├── publicar_metricas.py Métricas de producción que muestra la extensión (backend/metrics/)
├── prueba_congelada.py  Evaluación única de la prueba congelada con el código del backend (ya hecha)
└── tests/               Pruebas
```

## Uso

```bash
bilstm/.venv/bin/python datos_comunes/construir_comun.py --salida datasets/comun_v1 --sobrescribir
```
```bash
bilstm/.venv/bin/python datos_comunes/referencias.py --salida datasets/comun_v1_corridas/referencias
```
```bash
bilstm/.venv/bin/python datos_comunes/evaluar_comun.py --predicciones RUTA/predicciones.csv --salida RUTA/evaluacion
```
```bash
bilstm/.venv/bin/python datos_comunes/calibrar_conjunto.py --sobrescribir
```
```bash
bilstm/.venv/bin/python -m unittest discover -s datos_comunes/tests
```

`calibrar_conjunto.py` lee las predicciones fuera de pliegue de los dos modelos finales y escribe `datasets/comun_v1_corridas/calibracion/`. Su motor, `calibrar_predicciones`, es el que usa el panel (Administración → Calibración): admite cualquier pareja con predicciones fuera de pliegue y temperaturas a mano, y con B6 + M3b da el mismo resultado. Decisiones y cifras en [docs/mejora_modelos/04_CALIBRACION_CONJUNTA.md](../docs/mejora_modelos/04_CALIBRACION_CONJUNTA.md).

`construir_comun.py` usa el tokenizador de `bilstm/modelo.py`, para que el mínimo de 100 tokens coincida con el del backend.
