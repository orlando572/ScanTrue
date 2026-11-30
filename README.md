# ScanTrue 🔎

[![CI](https://github.com/orlando572/ScanTrue/actions/workflows/ci.yml/badge.svg)](https://github.com/orlando572/ScanTrue/actions/workflows/ci.yml)
[![Web](https://img.shields.io/badge/web-GitHub%20Pages-7c5cff)](https://orlando572.github.io/ScanTrue/)

**Detector de noticias falsas en español.** Selecciona el texto de una noticia con la extensión de Chrome y ScanTrue estima si podría ser falsa, la contrasta con fuentes de confianza y publica el resultado para que cualquiera lo consulte.

🌐 **Web:** <https://orlando572.github.io/ScanTrue/>

## ✨ Qué hace

- **Dos modelos de IA** (BiLSTM y BETO), calibrados y combinados en un solo resultado.
- **Verificación en fuentes:** busca la noticia en sitios de confianza y un LLM resume si la respaldan o la desmienten.
- **Palabras resaltadas** en rojo y verde según cuánto pesan en el resultado.
- **Avisos** cuando una noticia que analizaste queda comprobada por las fuentes o por el equipo.
- **«¿Estás de acuerdo?»:** los usuarios votan cada resultado.
- **Panel de administración:** casos, datasets, entrenamiento, calibración, modelos y configuración del LLM, sin reiniciar la API.
- **Registro en blockchain** (opcional) de cada análisis.

## 🏗️ Arquitectura

```
Extensión de Chrome ─┐
                     ├──► API (FastAPI) ──► Modelos BiLSTM + BETO
Web (React) ─────────┘         │
                               ├──► Supabase (autenticación y datos)
                               ├──► Búsqueda web + LLM (verificación en fuentes)
                               └──► Anvil (registro blockchain)
```

## 🧰 Tecnologías

| Parte | Tecnologías |
| --- | --- |
| Extensión | React, Vite, Tailwind CSS, Chrome Manifest V3 |
| Web | React, Vite, Tailwind CSS |
| API | Python 3.14, FastAPI, PyTorch, Transformers |
| Datos | Supabase (Auth y PostgreSQL) |
| Modelos | BiLSTM (B6) y BETO (M3b), combinados 20/80 |
| Blockchain | Solidity, Foundry, Anvil |
| Despliegue | Docker, GitHub Actions, GitHub Pages, ngrok |

## 📁 Estructura

| Carpeta | Contenido |
| --- | --- |
| [`backend/`](backend/README.md) | API, servicios, migraciones y contrato |
| [`frontend/`](frontend/README.md) | Extensión de Chrome |
| [`web/`](web/README.md) | Web pública y panel de administración |
| [`bilstm/`](bilstm/README.md) · [`mBERT/`](mBERT/README.md) | Entrenamiento de cada modelo |
| [`datos_comunes/`](datos_comunes/README.md) | Preparación y limpieza de los conjuntos |
| [`datasets/`](datasets/README.md) | Conjuntos, modelos de producción y combinación |
| [`docs/`](docs/) | Documentación del proyecto |

## 🚀 Inicio rápido

### Requisitos

- Python 3.14 · Node.js 20.19+ o 22.12+ · Git LFS
- Un proyecto de [Supabase](https://supabase.com)
- Foundry y Anvil (opcional, para el registro blockchain)

### 1. Instalar

```bash
git lfs install && git lfs pull        # pesos de BETO
python3.14 -m venv bilstm/.venv
bilstm/.venv/bin/python -m pip install -r bilstm/requirements.txt
bilstm/.venv/bin/python -m pip install --target backend/.deps -r backend/requirements.lock
npm --prefix frontend ci
npm --prefix web ci
```

### 2. Configurar

1. En Supabase, activa los proveedores **Anonymous** y **Email** y ejecuta en orden las migraciones de [`backend/db/migrations/`](backend/db/migrations/) (`001` a `017`).
2. Copia la configuración y completa al menos las claves de Supabase:

   ```bash
   cp backend/.env.example backend/.env
   ```

   El resto de variables (LLM, búsqueda web, avisos, blockchain) está explicado en el propio `.env.example`. **Nunca subas `backend/.env` al repositorio.**

### 3. Levantar

```bash
./levantar.sh                   # Anvil, API y web (Ctrl+C lo para todo)
./levantar.sh --sin-blockchain  # sin Anvil
./levantar.sh --sin-web         # solo Anvil y la API
./levantar.sh --publico         # además, la expone a internet (ver «Demo pública»)
```

| Servicio | Dirección |
| --- | --- |
| 🌐 Web | <http://127.0.0.1:5174> |
| 🛠️ Administración | <http://127.0.0.1:5174/admin> |
| ⚙️ API | <http://127.0.0.1:8000> (documentación en `/docs`) |

Los registros quedan en `backend/.local/logs/`.

### 4. Instalar la extensión

```bash
npm --prefix frontend run build
```

En `chrome://extensions`, activa el **modo de desarrollador**, pulsa **Cargar descomprimida** y elige `frontend/dist`.

## 🐳 Docker

Levanta la API, la web y Anvil sin instalar Python, Node ni Foundry:

```bash
git lfs pull
cp backend/.env.example backend/.env   # y completa Supabase
docker compose up --build
```

Los modelos se montan desde `datasets/` y no van dentro de la imagen. Las direcciones son las mismas que con `levantar.sh`.

## 🌍 Demo pública

La API y los modelos corren en tu PC, y un túnel la hace accesible desde cualquier red:

```bash
./levantar.sh --publico
```

- **Con ngrok (URL fija):** añade `NGROK_DOMAIN=tu-dominio.ngrok-free.dev` a `backend/.env`. Necesitas una cuenta gratuita de ngrok y su token (`ngrok config add-authtoken <token>`).
- **Sin `NGROK_DOMAIN`:** usa un túnel rápido de Cloudflare, con una URL distinta en cada arranque.

El script recompila la extensión y el `.zip` de descarga con la URL pública, y los deja como estaban al parar.

La web publicada en **GitHub Pages** se actualiza en cada push a `main` y llama a la API a través de ngrok. Para eso necesita la variable de repositorio `PAGES_API_BASE` y que `WEB_ORIGINS` incluya `https://orlando572.github.io`.

> ⚠️ Mientras la demo está en marcha, el panel `/admin` también es accesible desde internet. Usa una contraseña fuerte.

## 🧪 Pruebas

```bash
npm --prefix frontend test
npm --prefix web test
bilstm/.venv/bin/python -m pip install pytest
PYTHONPATH=backend/.deps:. bilstm/.venv/bin/python -m pytest backend/tests datos_comunes/tests bilstm/tests mBERT/tests
```

GitHub Actions corre todas las pruebas en cada PR (`ci.yml`). Al unir en `main` se construyen las imágenes Docker y la extensión (`cd.yml`), y se publica la web (`pages.yml`).

## 👥 Equipo

- **Orlando** · [@orlando572](https://github.com/orlando572)
- **Evelyn** · [@Eve3000a](https://github.com/Eve3000a)
