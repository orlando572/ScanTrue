# API de ScanTrue (FastAPI). Se construye desde la raíz del repositorio:
#   docker build -f backend/Dockerfile .      (o `docker compose up --build`)
# Los modelos (datasets/) NO van en la imagen: se montan como volumen.

# ── 1. Compila el contrato Solidity con Foundry (mismo solc 0.8.30 que el README) ──
FROM ghcr.io/foundry-rs/foundry:stable AS contrato
USER root
WORKDIR /contrato
# ADD verifica el hash por su cuenta: la imagen de Foundry no trae wget ni curl.
ADD --checksum=sha256:f3e987dc6ecebd4bd350c48edcbc320b46cf9e3109bd3fc3d88f1acaf4c428f7 \
    https://github.com/argotorg/solidity/releases/download/v0.8.30/solc-static-linux \
    /usr/local/bin/solc-static-linux
RUN chmod +x /usr/local/bin/solc-static-linux
COPY backend/blockchain/foundry.toml ./foundry.toml
COPY backend/blockchain/contracts ./contracts
RUN forge build --root /contrato --use /usr/local/bin/solc-static-linux --offline

# ── 2. Imagen de la API ──
FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    HF_HOME=/app/backend/.local/hf

WORKDIR /app

# torch para CPU (misma versión que bilstm/requirements.txt, sin las librerías CUDA).
RUN pip install --index-url https://download.pytorch.org/whl/cpu torch==2.14.1

# Dependencias del backend fijadas con requirements.lock; las de entrenamiento desde el panel
# (pandas, scikit-learn, openpyxl, datasets, accelerate) con las versiones de bilstm/ y mBERT/.
# datasets 5.1.0 pide fsspec<=2026.7.0 y el lock fija 2026.9.0: para ese paso se suelta fsspec.
COPY backend/requirements.txt backend/requirements.lock backend/
RUN pip install -r backend/requirements.txt -c backend/requirements.lock \
 && grep -v '^fsspec==' backend/requirements.lock > /tmp/entrenamiento.lock \
 && pip install -c /tmp/entrenamiento.lock \
      pandas==3.0.6 scikit-learn==1.9.1 openpyxl==3.1.5 datasets==5.1.0 accelerate==1.15.0

# Código que el backend importa o lanza en tiempo de ejecución.
COPY backend backend
COPY bilstm bilstm
COPY mBERT mBERT
COPY datos_comunes datos_comunes
COPY --from=contrato /contrato/out backend/blockchain/out
RUN chmod +x backend/docker/*.sh

# Usuario no root. backend/.local (estado, contract.json, entrenamientos) va en un volumen
# y datasets/ se monta desde el host; ambos deben poder escribirse (uid 1000 por omisión).
RUN useradd --uid 1000 --create-home scantrue \
 && mkdir -p /app/backend/.local /app/datasets \
 && chown -R scantrue:scantrue /app/backend/.local /app/datasets
USER scantrue

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=300s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/salud', timeout=4).status == 200 else 1)"

# Sin backend/.env en la imagen: las variables llegan por el entorno (env_file de compose).
CMD ["python", "-m", "uvicorn", "backend.app:app", "--host", "0.0.0.0", "--port", "8000"]
