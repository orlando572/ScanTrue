# Web pública y panel de administración (React + Vite) servidos con nginx.
# Se construye desde la raíz del repositorio porque la web reutiliza código de frontend/src:
#   docker build -f web/Dockerfile --build-arg VITE_API_BASE=http://127.0.0.1:8000 .

FROM node:22-slim AS build
WORKDIR /src

# frontend/ aporta sus fuentes (y react) a la web; se instalan las dependencias de ambos.
COPY frontend/package.json frontend/package-lock.json frontend/
COPY web/package.json web/package-lock.json web/
RUN npm --prefix frontend ci && npm --prefix web ci

COPY frontend frontend
COPY web web

# La URL de la API se incrusta al compilar (la usa el navegador, no el contenedor).
ARG VITE_API_BASE=http://127.0.0.1:8000
ENV VITE_API_BASE=$VITE_API_BASE
RUN npm --prefix web run build

FROM nginxinc/nginx-unprivileged:1.27-alpine
COPY web/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /src/web/dist /usr/share/nginx/html
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=3s --retries=3 \
  CMD wget -q -O /dev/null http://127.0.0.1:8080/ || exit 1
