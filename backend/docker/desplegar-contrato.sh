#!/bin/sh
# Servicio de una sola vez de docker compose: espera a Anvil y despliega el contrato si falta
# backend/.local/contract.json (volumen compartido con la API). Es idempotente: si el contrato ya
# está en la cadena, no hace nada. Nunca bloquea el arranque: sin registro blockchain la API
# queda «degradada» pero funciona.
set -u

if [ -z "${BLOCKCHAIN_PRIVATE_KEY:-}" ]; then
  echo "BLOCKCHAIN_PRIVATE_KEY vacía en backend/.env: sin registro blockchain (la API arranca igual)."
  exit 0
fi

echo "Esperando a Anvil en ${BLOCKCHAIN_RPC_URL}..."
python - <<'PY' || { echo "Anvil no respondió; sin despliegue."; exit 0; }
import os, sys, time
from web3 import Web3
w3 = Web3(Web3.HTTPProvider(os.environ["BLOCKCHAIN_RPC_URL"], request_kwargs={"timeout": 3}))
for _ in range(60):
    try:
        if w3.is_connected():
            sys.exit(0)
    except Exception:
        pass
    time.sleep(1)
sys.exit(1)
PY

python -m backend.blockchain.deploy || echo "El despliegue falló o el estado no coincide (ver mensaje arriba); la API arranca sin blockchain."
exit 0
