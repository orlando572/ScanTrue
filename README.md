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

## Levantar con Docker

Con Docker, un solo comando levanta la API, la web y Anvil desde un clon limpio, sin instalar Python, Node ni Foundry. `./levantar.sh` sigue sirviendo para desarrollo sin contenedores.

Requisitos: Docker con Compose v2 y Git LFS.

1. Descarga los pesos de mBERT (no van en la imagen: se montan desde `datasets/`):

   ```bash
   git lfs pull
   ```

2. Copia `backend/.env.example` a `backend/.env` y completa Supabase. Para el registro blockchain, pon en `BLOCKCHAIN_PRIVATE_KEY` la clave de una cuenta de Anvil. Sin ella la API arranca igual, en estado «degradado». El `.env` no entra en las imágenes: Compose lo pasa como variables de entorno.
3. Levanta todo:

   ```bash
   docker compose up --build
   ```

| Servicio | URL |
|---|---|
| API | `http://127.0.0.1:8000` (docs en `/docs`) |
| Web y administración | `http://127.0.0.1:5174` y `http://127.0.0.1:5174/admin` |
| Anvil | `http://127.0.0.1:8545` |

La extensión usa la API en `http://127.0.0.1:8000`, igual que con `levantar.sh`. La primera vez la API tarda en responder porque carga mBERT.

- **Modelos:** `./datasets` se monta en `/app/datasets`; los modelos activos y lo que entrena el panel quedan en el host. El proceso del contenedor usa el uid 1000, así que esa carpeta debe poder escribirse con ese usuario.
- **Contrato:** un servicio de una sola vez (`contrato`) espera a Anvil y despliega el contrato si falta `contract.json`. El estado de Anvil (volumen `anvil-estado`) y `contract.json`, los modelos desplegados y los entrenamientos (volumen `api-local`) se conservan entre reinicios. `docker compose down -v` los borra.
- **torch:** la imagen usa la versión de CPU (`torch==2.14.1`); entrenar mBERT en CPU es muy lento.
- **Web:** `VITE_API_BASE` se incrusta al compilar. Si publicas la API en otra dirección, cambia `VITE_API_BASE` (variable de entorno o archivo `.env` en la raíz) y `WEB_ORIGINS` en `docker-compose.yml`, y reconstruye con `--build`.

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
- **Extensión:** el script recompila `frontend/dist` con la URL del túnel (`SCANTRUE_API_BASE=<url>/api npm --prefix frontend run build`). Recarga la extensión en `chrome://extensions`; para volver a la API local, `npm --prefix frontend run build`.

La URL cambia cada vez que se arranca y solo funciona mientras esta PC esté encendida y el script siga corriendo (Ctrl+C cierra también el túnel). No se puede combinar con `--sin-web`. El registro del túnel queda en `backend/.local/logs/tunel.log`.

> **Aviso:** el panel `/admin` también queda expuesto a internet. Usa una contraseña fuerte en la cuenta de administración.

### Demo pública con URL fija (ngrok)

Cloudflare cambia la URL en cada arranque. Con el dominio estático gratuito de ngrok la URL es siempre la misma, así que la extensión se compila una vez y el `.zip` de la web sirve a cualquiera:

1. Crea una cuenta gratis en [ngrok](https://ngrok.com) e instala ngrok v3.
2. Guarda tu token (lo ejecutas tú; **nunca va al repositorio**): `ngrok config add-authtoken <token>`.
3. En el panel de ngrok (Universal Gateway > Domains) reclama tu dominio estático gratuito, p. ej. `algo.ngrok-free.app`.
4. Añade a `backend/.env` la línea `NGROK_DOMAIN=algo.ngrok-free.app` (no es secreta; también vale como variable de entorno).
5. Lanza `./levantar.sh --publico`. Con `NGROK_DOMAIN` usa ngrok; sin ella, el túnel de Cloudflare de arriba. El script abre el túnel, recompila la extensión con `https://algo.ngrok-free.app/api` y regenera `web/public/scantrue-extension.zip`. Al parar (Ctrl+C) restaura el `.zip` y recompila la extensión para la API local; recarga la extensión en `chrome://extensions`.

La primera vez que alguien abre la web, ngrok muestra una página de aviso: basta pulsar «Visit Site». Las peticiones a la API llevan la cabecera `ngrok-skip-browser-warning`, así que la extensión y la web no la ven.

Para instalar la extensión desde el `.zip` de la web: descárgalo y descomprímelo, abre `chrome://extensions`, activa el **modo desarrollador** y pulsa **Cargar descomprimida** eligiendo la carpeta. Solo funciona mientras la PC que ejecuta el script siga encendida.

### Web pública en GitHub Pages

La web compilada también se publica en <https://orlando572.github.io/ScanTrue/> (workflow `.github/workflows/pages.yml`, en cada push a `main`). Es solo la parte estática: llama a la API de ngrok desde otro origen, así que los visitantes no ven el aviso de ngrok (solo las `fetch` van a ngrok, con la cabecera que lo salta). La sesión del panel y de los invitados vive en `sessionStorage` y viaja en `Authorization`, sin cookies, por lo que cruzar de origen funciona.

1. En GitHub: **Settings > Pages > Source: GitHub Actions**.
2. Crea la variable de repositorio `PAGES_API_BASE` = `https://graceful-refried-railway.ngrok-free.dev/api` (**Settings > Secrets and variables > Actions > Variables**). El workflow falla con un mensaje claro si no existe.
3. En `backend/.env` añade `https://orlando572.github.io` (sin ruta) a `WEB_ORIGINS`, p. ej. `WEB_ORIGINS=http://127.0.0.1:5174,http://localhost:5174,https://orlando572.github.io`, y reinicia la API. Con `PAGES_ORIGIN=https://orlando572.github.io ./levantar.sh --publico` el script avisa si falta.
4. La API sigue en tu PC con `./levantar.sh --publico`. Con la PC apagada la web carga, pero sin API (los datos no aparecen y el análisis falla). La extensión sigue apuntando a la API de ngrok.

Para reproducir el build en local: `WEB_BASE=/ScanTrue/ VITE_API_BASE=<url>/api npm --prefix web run build:pages`.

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
