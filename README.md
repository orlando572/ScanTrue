# ScanTrue 🔎

[![CI](https://github.com/orlando572/ScanTrue/actions/workflows/ci.yml/badge.svg)](https://github.com/orlando572/ScanTrue/actions/workflows/ci.yml)

Extensión para Chrome y Chromium que analiza texto seleccionado en páginas web. Usa una API local con dos modelos, un BiLSTM y BETO (BERT en español), cuyas probabilidades se calibran y combinan; Supabase gestiona la autenticación y el historial.

## Tecnologías 🧰

| Componente | Tecnologías |
| --- | --- |
| Extensión | JavaScript, React, Vite, Tailwind CSS y Chrome Manifest V3 |
| Web ([`web/`](web/README.md)) | React, Vite y Tailwind CSS: resultados públicos y administración |
| API | Python 3.14, FastAPI, PyTorch y Transformers |
| Base de datos y autenticación | Supabase Auth y PostgreSQL |
| Modelos | BiLSTM (B6) y BETO (M3b), calibrados y combinados 20/80 |
| Registro blockchain (opcional) | Solidity, Foundry y Anvil |

Los modelos de producción están en `datasets/bilstm_produccion/modelo/` y `datasets/mbert_produccion/modelo/` (BETO; sus pesos se descargan con Git LFS: `git lfs pull`), cada uno con su `contrato.json`. La combinación está en `datasets/combinacion_produccion/combinacion.json`. Cómo se eligieron: [docs/mejora_modelos/](docs/mejora_modelos/README.md).

Desde **Administración → Modelos** se elige el modelo de cada tipo, se retira uno de los dos y se editan los pesos, sin reiniciar la API. Los modelos que deja el entrenamiento bajo `datasets/` aparecen solos; los de otro equipo se importan en ZIP y se guardan en `datasets/modelos/`, fuera de Git. Detalle: [backend/docs/DESPLIEGUE_MODELOS.md](backend/docs/DESPLIEGUE_MODELOS.md).

Desde **Administración → Entrenamiento** se reentrena un BiLSTM o un BETO/mBERT desde cero con la receta del modelo desplegado y `comun_v1` o una versión del panel de Datasets, con su avance en vivo. El modelo nuevo se guarda en `datasets/entrenamientos/` y aparece en Modelos como «Pendiente de calibrar»: Entrenamiento no despliega ni borra nada. Detalle: [backend/docs/ENTRENAMIENTO_PANEL.md](backend/docs/ENTRENAMIENTO_PANEL.md).

En **Administración → Calibración** se calibra una pareja de modelos con sus predicciones fuera de pliegue. Se pueden editar la pareja, el peso y las temperaturas. Con los valores por defecto (B6 + M3b, 20/80) sale exactamente la calibración de producción. Guardar crea contratos calibrados nuevos (mismos pesos, sin copiarlos) que se despliegan desde Modelos. Detalle: [backend/docs/CALIBRACION_PANEL.md](backend/docs/CALIBRACION_PANEL.md).

## Requisitos

- Python 3.14
- Node.js 20.19.x o 22.12+
- Git LFS
- Proyecto Supabase
- Foundry y Solidity 0.8.30, si usarás el registro local en Anvil

## Base de datos 🗄️

1. Crea un proyecto en Supabase y habilita los proveedores **Anonymous** y **Email** en Authentication.
2. Ejecuta en orden las migraciones `backend/db/migrations/001_identity_history.sql` a `008_estandar_datasets.sql` en el SQL Editor de Supabase.
3. Copia `backend/.env.example` a `backend/.env` y completa `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY` y `SUPABASE_SECRET_KEY`. Mantén las claves fuera de Git.

## Ejecutar localmente 🚀

### Arranque rápido

Con las dependencias ya instaladas (pasos 1 y 2 de abajo), un solo comando levanta Anvil, la API y la web:

```bash
./levantar.sh                   # Ctrl+C lo para todo
./levantar.sh --sin-blockchain  # sin Anvil
./levantar.sh --sin-web         # solo Anvil y la API (para la extensión)
./levantar.sh --publico         # además, expone la web con un túnel de Cloudflare (ver abajo)
```

Antes de arrancar, el script comprueba el entorno, `backend/.env`, los pesos de mBERT y el contrato desplegado. Arranca Anvil con su estado guardado, espera a que cada servicio responda y reutiliza el que ya esté escuchando en su puerto. Los registros quedan en `backend/.local/logs/`. Web: `http://127.0.0.1:5174`. Administración: `http://127.0.0.1:5174/admin`.

### Demo pública con Cloudflare Tunnel

Para enseñar ScanTrue desde esta PC a otras personas, sin cuenta ni configurar el router:

```bash
./levantar.sh --publico
```

Necesita `cloudflared` instalado. El script levanta todo como siempre, abre un túnel rápido de Cloudflare hacia la web (la API sale por la misma URL, bajo `/api`) e imprime:

- **Web:** `https://xxxx.trycloudflare.com`. Es la dirección que se comparte.
- **Extensión:** `https://xxxx.trycloudflare.com/api`. En el panel de la extensión, `Cuenta > Servidor`, pégala y pulsa «Guardar servidor». «Restablecer» vuelve a la API local.

La URL cambia cada vez que se arranca y solo funciona mientras esta PC esté encendida y el script siga corriendo (Ctrl+C cierra también el túnel). No se puede combinar con `--sin-web`. El registro del túnel queda en `backend/.local/logs/tunel.log`.

> **Aviso:** el panel `/admin` también queda expuesto a internet. Usa una contraseña fuerte en la cuenta de administración.

### Paso a paso

Desde la raíz del repositorio:

1. Descarga los pesos de mBERT:

   ```bash
   git lfs install
   git lfs pull
   ```

2. Instala las dependencias de Python:

   ```bash
   python3.14 -m venv bilstm/.venv
   bilstm/.venv/bin/python -m pip install -r bilstm/requirements.txt
   bilstm/.venv/bin/python -m pip install --target backend/.deps -r backend/requirements.lock
   ```

3. Inicia la API:

   ```bash
   PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=backend/.deps \
     bilstm/.venv/bin/python -m uvicorn backend.app:app --host 127.0.0.1 --port 8000
   ```

   La API responde en `http://127.0.0.1:8000`. Estado: `/salud`. Documentación: `/docs`.

4. Compila la extensión:

   ```bash
   npm --prefix frontend ci
   npm --prefix frontend run build
   ```

5. En `chrome://extensions`, activa el modo de desarrollador y carga la carpeta `frontend/dist` como extensión descomprimida.

## Registro blockchain local

Para usar el registro opcional, configura `BLOCKCHAIN_PRIVATE_KEY` en `backend/.env` con una cuenta local de Anvil. Compila el contrato:

```bash
forge build --root backend/blockchain --use solc
```

Inicia Anvil en una terminal:

```bash
anvil --host 127.0.0.1 --port 8545 --chain-id 31337
```

Con Anvil activo, despliega el contrato desde otra terminal:

```bash
PYTHONPATH=backend/.deps bilstm/.venv/bin/python -m backend.blockchain.deploy
```

Deja Anvil activo mientras uses la API.

La configuración incluida ejecuta la API localmente; este repositorio no define un destino de despliegue remoto para el servidor.
