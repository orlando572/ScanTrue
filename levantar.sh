#!/usr/bin/env bash
# Levanta ScanTrue en local: Anvil (registro blockchain), la API y la web.
#
#   ./levantar.sh                  arranca todo y espera; Ctrl+C lo para todo
#   ./levantar.sh --sin-blockchain sin Anvil (la API queda "degradado", pero funciona)
#   ./levantar.sh --sin-web        solo Anvil y la API (para usar la extensión)
#   ./levantar.sh --publico        además expone la web en internet. Sin NGROK_DOMAIN usa un túnel
#                                  rápido de Cloudflare (cloudflared, sin cuenta): URL https://….trycloudflare.com
#                                  distinta en cada arranque. Con NGROK_DOMAIN (variable de entorno o línea
#                                  en backend/.env, p. ej. algo.ngrok-free.app) usa ngrok con ese dominio
#                                  estático gratuito: URL fija (requiere ngrok y su authtoken). En ambos
#                                  casos recompila la extensión (frontend/dist) apuntando a «<url>/api»
#                                  y regenera web/public/scantrue-extension.zip; al parar se restauran.
#                                  Incompatible con --sin-web
#
# Comprueba lo necesario antes de arrancar, reutiliza un servicio que ya esté
# escuchando en su puerto y deja los registros en backend/.local/logs/.
set -euo pipefail

RAIZ="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$RAIZ"

PYTHON="$RAIZ/bilstm/.venv/bin/python"
DEPS="$RAIZ/backend/.deps"
TOOLS="$RAIZ/backend/.tools"
LOCAL="$RAIZ/backend/.local"
LOGS="$LOCAL/logs"
ESTADO_ANVIL="$LOCAL/anvil-state.json"
API_URL="http://127.0.0.1:8000"
WEB_URL="http://127.0.0.1:5174"

CON_BLOCKCHAIN=1
CON_WEB=1
PUBLICO=0
EXTENSION_LISTA=0
for arg in "$@"; do
  case "$arg" in
    --sin-blockchain) CON_BLOCKCHAIN=0 ;;
    --sin-web) CON_WEB=0 ;;
    --publico) PUBLICO=1 ;;
    -h|--help) sed -n '2,16p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "Opción desconocida: $arg (usa --help)" >&2; exit 2 ;;
  esac
done
if ((PUBLICO && !CON_WEB)); then
  echo "--publico y --sin-web son incompatibles: el túnel expone la web." >&2
  exit 2
fi

verde() { printf '\033[32m%s\033[0m\n' "$*"; }
amarillo() { printf '\033[33m%s\033[0m\n' "$*"; }
fallo() { printf '\033[31m✗ %s\033[0m\n' "$*" >&2; exit 1; }

escuchando() { (exec 3<>"/dev/tcp/127.0.0.1/$1") 2>/dev/null; }

esperar() {  # esperar <nombre> <segundos> <comando de comprobación...>
  local nombre=$1 limite=$2; shift 2
  for ((i = 0; i < limite; i++)); do
    if "$@" >/dev/null 2>&1; then verde "✓ $nombre listo"; return 0; fi
    sleep 1
  done
  fallo "$nombre no respondió en ${limite}s. Mira $LOGS/"
}

# ── Comprobaciones ──────────────────────────────────────────────────
[[ -x "$PYTHON" ]] || fallo "Falta bilstm/.venv. Ver README («Instala las dependencias de Python»)."
[[ -d "$DEPS" ]] || fallo "Falta backend/.deps. Ver README («Instala las dependencias de Python»)."
[[ -f backend/.env ]] || fallo "Falta backend/.env (copia backend/.env.example y completa Supabase)."
pesos=datasets/mbert_produccion/modelo/best_model/model.safetensors
if [[ ! -f "$pesos" ]] || head -c 100 "$pesos" | grep -q "git-lfs"; then
  fallo "Los pesos de mBERT no están descargados: ejecuta «git lfs pull»."
fi
if ((CON_BLOCKCHAIN)); then
  [[ -x "$TOOLS/anvil" ]] || fallo "Falta backend/.tools/anvil (o usa --sin-blockchain)."
  if [[ ! -f "$LOCAL/contract.json" ]]; then
    fallo "Falta backend/.local/contract.json: despliega el contrato (README) o usa --sin-blockchain."
  fi
fi
NGROK_DOMAIN="${NGROK_DOMAIN:-}"
if ((PUBLICO)); then
  # Dominio estático de ngrok: variable de entorno o línea NGROK_DOMAIN=… de backend/.env
  # (se lee solo esa línea; el archivo no se «source»a).
  if [[ -z "$NGROK_DOMAIN" ]]; then
    NGROK_DOMAIN=$(grep -m1 -E '^[[:space:]]*NGROK_DOMAIN=' backend/.env | cut -d= -f2- | tr -d '"'"'"' \r' || true)
  fi
  NGROK_DOMAIN="${NGROK_DOMAIN#http://}"; NGROK_DOMAIN="${NGROK_DOMAIN#https://}"; NGROK_DOMAIN="${NGROK_DOMAIN%%/*}"
  if [[ -n "$NGROK_DOMAIN" ]]; then
    # El ngrok de snap no acepta señales de otros procesos (confinamiento): Ctrl+C no lo pararía.
    # Se usa una copia sin confinar en backend/.tools/ngrok (binario estático), hecha aquí si hace falta.
    NGROK="$TOOLS/ngrok"
    if [[ ! -x "$NGROK" ]]; then
      if [[ -x /snap/ngrok/current/ngrok ]]; then
        mkdir -p "$TOOLS" && cp /snap/ngrok/current/ngrok "$NGROK" && chmod +x "$NGROK"
      elif command -v ngrok >/dev/null 2>&1; then
        NGROK=$(command -v ngrok)
      else
        fallo "Falta ngrok (v3) para usar NGROK_DOMAIN: https://ngrok.com/download (o quita NGROK_DOMAIN para usar Cloudflare)."
      fi
    fi
    # La copia sin confinar no ve la configuración de snap (donde quedó el authtoken): se le indica.
    NGROK_ARGS=()
    if [[ ! -f "$HOME/.config/ngrok/ngrok.yml" && -f "$HOME/snap/ngrok/current/.config/ngrok/ngrok.yml" ]]; then
      NGROK_ARGS=(--config "$HOME/snap/ngrok/current/.config/ngrok/ngrok.yml")
    fi
  else
    command -v cloudflared >/dev/null 2>&1 \
      || fallo "Falta cloudflared (necesario para --publico): https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/downloads/ (o ejecuta sin --publico)."
  fi
fi
if ((CON_WEB)) && [[ ! -d web/node_modules ]]; then
  amarillo "Instalando dependencias de la web…"
  npm --prefix web ci
fi
mkdir -p "$LOGS"

# ── Parada ordenada ─────────────────────────────────────────────────
PIDS=()
EXTENSION_MODIFICADA=0
descendientes() {  # descendientes <pid>: PIDs de hijos, nietos…
  local hijo
  for hijo in $(pgrep -P "$1" 2>/dev/null); do echo "$hijo"; descendientes "$hijo"; done
}

parar() {
  trap - INT TERM EXIT
  if ((${#PIDS[@]})); then
    echo; amarillo "Parando ScanTrue…"
    # Todos los descendientes, no solo los PIDs lanzados: npm -> sh -> node (Vite) quedaba huérfano.
    local todos=()
    for pid in "${PIDS[@]}"; do todos+=("$pid" $(descendientes "$pid")); done
    kill -TERM "${todos[@]}" 2>/dev/null || true  # Anvil guarda su estado al recibir TERM
    for ((i = 0; i < 20; i++)); do
      vivos=0
      for pid in "${todos[@]}"; do kill -0 "$pid" 2>/dev/null && vivos=1; done
      ((vivos)) || break
      sleep 1
    done
    for pid in "${todos[@]}"; do
      if kill -0 "$pid" 2>/dev/null; then
        amarillo "  • El proceso $pid no se paró en 20 s; se fuerza."
        kill -KILL "$pid" 2>/dev/null || true
      fi
    done
    wait "${PIDS[@]}" 2>/dev/null || true
  fi
  if ((EXTENSION_MODIFICADA)); then
    # Deja el repo limpio y la extensión local apuntando otra vez a la API local.
    git checkout -- web/public/scantrue-extension.zip 2>/dev/null || true
    npm --prefix frontend run build >>"$LOGS/extension.log" 2>&1 \
      && amarillo "Extensión restaurada a la API local (recárgala en chrome://extensions)." \
      || amarillo "⚠ No se pudo recompilar la extensión local. Mira $LOGS/extension.log"
  fi
}
trap 'parar; exit 130' INT
trap 'parar; exit 143' TERM
trap parar EXIT

# ── Anvil ───────────────────────────────────────────────────────────
if ((CON_BLOCKCHAIN)); then
  if escuchando 8545; then
    amarillo "• Anvil ya estaba en marcha (puerto 8545); se reutiliza."
  else
    # Sin --state la cadena sale vacía y el contrato de contract.json no existe.
    "$TOOLS/anvil" --host 127.0.0.1 --port 8545 --chain-id 31337 \
      --state "$ESTADO_ANVIL" --state-interval 5 >"$LOGS/anvil.log" 2>&1 &
    PIDS+=($!)
    esperar "Anvil" 20 escuchando 8545
  fi
fi

# ── API ─────────────────────────────────────────────────────────────
if escuchando 8000; then
  amarillo "• La API ya estaba en marcha (puerto 8000); se reutiliza."
else
  PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$DEPS:$RAIZ" \
    "$PYTHON" -m uvicorn backend.app:app --host 127.0.0.1 --port 8000 \
    >"$LOGS/api.log" 2>&1 &
  PIDS+=($!)
  esperar "API" 240 curl -fsS "$API_URL/salud"  # carga mBERT: puede tardar
fi

# ── Web ─────────────────────────────────────────────────────────────
if ((CON_WEB)); then
  if escuchando 5174; then
    amarillo "• La web ya estaba en marcha (puerto 5174); se reutiliza."
    if ((PUBLICO)) && ! curl -fsS "$WEB_URL/src/lib/api.js" 2>/dev/null | grep -q '"VITE_API_BASE":"/api"'; then
      amarillo "  ⚠ Esa web no se arrancó con --publico: desde internet llamaría a la API en 127.0.0.1 de cada visitante."
      amarillo "    Párala (Ctrl+C en su terminal) y vuelve a lanzar ./levantar.sh --publico."
    fi
  else
    # En modo público la web habla con la API por el mismo origen (/api, proxy de Vite).
    if ((PUBLICO)); then
      VITE_API_BASE=/api SCANTRUE_PUBLICO=1 npm --prefix web run dev >"$LOGS/web.log" 2>&1 &
    else
      npm --prefix web run dev >"$LOGS/web.log" 2>&1 &
    fi
    PIDS+=($!)
    esperar "Web" 60 curl -fsS "$WEB_URL"
  fi
fi

# ── Túnel público ───────────────────────────────────────────────────
URL_PUBLICA=""
if ((PUBLICO)); then
  : >"$LOGS/tunel.log"
  if [[ -n "$NGROK_DOMAIN" ]]; then
    # Dominio estático de ngrok: la URL es fija y se conoce de antemano.
    "$NGROK" http 5174 --url="https://$NGROK_DOMAIN" --log=stdout "${NGROK_ARGS[@]}" >"$LOGS/tunel.log" 2>&1 &
    PID_TUNEL=$!
    PIDS+=("$PID_TUNEL")
    LISTO=0
    for ((i = 0; i < 45; i++)); do
      if curl -fsS http://127.0.0.1:4040/api/tunnels 2>/dev/null | grep -q "$NGROK_DOMAIN"; then LISTO=1; break; fi
      if ! kill -0 "$PID_TUNEL" 2>/dev/null; then
        if grep -qiE 'ERR_NGROK_(105|107|108|4018)|authtoken|authentication' "$LOGS/tunel.log"; then
          fallo "ngrok no tiene authtoken válido. Ejecuta tú: ngrok config add-authtoken <tu-token> (token en https://dashboard.ngrok.com/get-started/your-authtoken). Mira $LOGS/tunel.log"
        fi
        fallo "ngrok se detuvo (¿dominio $NGROK_DOMAIN no reclamado en tu cuenta, o ya en uso?). Mira $LOGS/tunel.log"
      fi
      sleep 1
    done
    ((LISTO)) || fallo "ngrok no abrió el túnel de $NGROK_DOMAIN en 45s. Mira $LOGS/tunel.log"
    # El dominio debe responder de verdad (el aviso de ngrok devuelve 200 con HTML).
    esperar "Dominio $NGROK_DOMAIN" 20 curl -fsS -H 'ngrok-skip-browser-warning: 1' "https://$NGROK_DOMAIN/"
    URL_PUBLICA="https://$NGROK_DOMAIN"
  else
    cloudflared tunnel --no-autoupdate --url "$WEB_URL" >"$LOGS/tunel.log" 2>&1 &
    PID_TUNEL=$!
    PIDS+=("$PID_TUNEL")
    for ((i = 0; i < 45; i++)); do
      URL_PUBLICA=$(grep -oE 'https://[a-z0-9-]+\.trycloudflare\.com' "$LOGS/tunel.log" | grep -v '^https://api\.' | head -1 || true)
      [[ -n "$URL_PUBLICA" ]] && break
      kill -0 "$PID_TUNEL" 2>/dev/null || fallo "cloudflared se detuvo. Mira $LOGS/tunel.log"
      sleep 1
    done
    [[ -n "$URL_PUBLICA" ]] || fallo "cloudflared no dio una URL pública en 45s. Mira $LOGS/tunel.log"
  fi
  verde "✓ Túnel listo"

  # La dirección de la API se fija al compilar la extensión: se recompila con la URL del túnel y
  # se regenera el .zip de descarga de la web (archivo versionado: parar() lo restaura).
  EXTENSION_MODIFICADA=1
  [[ -d frontend/node_modules ]] || npm --prefix frontend ci >"$LOGS/extension.log" 2>&1
  if SCANTRUE_API_BASE="$URL_PUBLICA/api" npm --prefix frontend run build >>"$LOGS/extension.log" 2>&1; then
    verde "✓ Extensión compilada para la demo"
    EXTENSION_LISTA=1
    if npm --prefix web run extension >>"$LOGS/extension.log" 2>&1; then
      verde "✓ .zip de la extensión regenerado (web/public/scantrue-extension.zip)"
    else
      amarillo "⚠ No se pudo regenerar el .zip. Mira $LOGS/extension.log"
    fi
  else
    amarillo "⚠ No se pudo compilar la extensión. Mira $LOGS/extension.log"
  fi
fi

# ── Resumen ─────────────────────────────────────────────────────────
echo
salud=$(curl -fsS "$API_URL/salud" 2>/dev/null || echo '{}')
echo "Salud de la API: $salud"
echo
verde "ScanTrue en marcha"
echo "  API:            $API_URL   (docs: $API_URL/docs)"
((CON_WEB)) && echo "  Web:            $WEB_URL"
((CON_WEB)) && echo "  Administración: $WEB_URL/admin"
# Si defines PAGES_ORIGIN (p. ej. https://orlando572.github.io), avisa si la API no lo permite en CORS.
PAGES_ORIGIN="${PAGES_ORIGIN:-}"
if ((PUBLICO)) && [[ -n "$PAGES_ORIGIN" ]]; then
  ORIGENES=$(grep -m1 -E '^[[:space:]]*WEB_ORIGINS=' backend/.env | cut -d= -f2- | tr -d '"'"'"' \r' || true)
  case ",${ORIGENES}," in
    *",${PAGES_ORIGIN%/},"*) ;;
    *) amarillo "⚠ WEB_ORIGINS en backend/.env no incluye $PAGES_ORIGIN: la web de GitHub Pages no podrá llamar a la API (CORS). Añádelo y reinicia la API." ;;
  esac
fi
if [[ -n "$URL_PUBLICA" ]]; then
  echo
  if [[ -n "$NGROK_DOMAIN" ]]; then
    verde "Demo pública (URL fija de ngrok; solo responde mientras esta PC siga encendida)"
    echo "  Aviso:          ngrok muestra una página de aviso la primera vez que se abre la web: pulsar «Visit Site»"
  else
    verde "Demo pública (la URL cambia en cada arranque y solo vale mientras esta PC siga encendida)"
  fi
  echo "  Web:            $URL_PUBLICA"
  echo "  Administración: $URL_PUBLICA/admin   (expuesta a internet: usa una contraseña fuerte)"
  if ((EXTENSION_LISTA)); then
    echo "  Extensión:      frontend/dist ya apunta a $URL_PUBLICA/api"
    echo "                  recárgala en chrome://extensions (↻); la web ofrece ese build en su .zip."
    echo "                  Al parar (Ctrl+C) se restaura el .zip y se recompila para la API local."
  fi
  echo
fi
echo "  Registros:      $LOGS/"
if ((${#PIDS[@]})); then
  echo; echo "Ctrl+C para parar."
  wait -n "${PIDS[@]}" || true
  fallo "Un servicio se ha parado solo. Mira $LOGS/"
fi
