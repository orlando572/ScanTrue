# Backend de ScanTrue

## Arquitectura

La API organiza el flujo en capas: rutas HTTP reciben solicitudes, esquemas
definen sus contratos, servicios implementan los casos de uso y adaptadores
conectan modelos y servicios externos. La API no accede directamente a los
modelos ni a Supabase.

```text
backend/
├── app.py                    # Arranque y composición de dependencias
├── api/routes.py             # Endpoints HTTP
├── schemas/                  # Validación y contratos JSON
├── services/                 # Casos de uso: análisis, cuentas e historial
├── models/                   # Adaptadores de inferencia BiLSTM y mBERT
├── repositories/             # Acceso a datos y Supabase
├── db/migrations/            # Migraciones SQL versionadas y RLS
├── blockchain/contracts/     # Contrato Solidity
├── metrics/                  # Métricas fijas por versión de modelo
├── core/                     # Configuración y dependencias compartidas
└── requirements.txt
```

## Tecnologías

- **Python, FastAPI y Pydantic** para la API, validación y documentación OpenAPI.
- **PyTorch y Transformers** para inferencia de un checkpoint BiLSTM y un
  checkpoint mBERT seleccionados.
- **Supabase Auth y PostgreSQL** para identidad e historial. Las migraciones SQL
  definen tablas, índices y políticas RLS.
- **Solidity, Foundry Anvil y Web3.py** para el registro verificable local.
- **SHA-256** para identificar el fragmento analizado; ese mismo texto se
  conserva en Supabase para el historial del propietario y nunca se envía a blockchain.

Las claves se cargarán desde variables de entorno; nunca se versionarán claves
privilegiadas ni archivos `.env`. Cuando crees el proyecto, copia
`backend/.env.example` a `backend/.env` si aún no existe y completa los valores
que falten. La clave secreta se usa para guardar predicciones reales y para
incorporar historial entre identidades.

## Tareas de implementación

1. **Inferencia — lista (actualizada el 11 nov 2026):** carga el BiLSTM **B6** y
   **BETO M3b** (clave interna `mbert`) según sus contratos
   (`datasets/{bilstm,mbert}_produccion/modelo/contrato.json`), verifica sus SHA-256,
   calibra cada probabilidad con su temperatura y combina los dos modelos según
   `datasets/combinacion_produccion/combinacion.json` (80 % BETO + 20 % BiLSTM).
   Detalle en [docs/CAMBIO_MODELOS_CALIBRADOS.md](docs/CAMBIO_MODELOS_CALIBRADOS.md).
2. **API de análisis — lista:** exige 100 tokens a cada modelo disponible;
   BETO lee hasta 256 subpalabras y BiLSTM hasta 192 palabras;
   distingue errores de entrada e inferencia y comunica la disponibilidad.
3. **Identidad e historial — código implementado:** Auth anónimo y por correo,
   tablas con RLS, historial propio e incorporación de registros del invitado.
   El texto y la vista previa cuentan con la migración 004 aplicada.
4. **Métricas — implementadas:** `GET /metricas` expone BiLSTM y
   `GET /metricas?modelo=mbert` expone BETO, con la validación por fuente.
5. **Blockchain — comprobada localmente:** contrato, cola durable, reintentos,
   estado de transacción y endpoint de verificación. El recorrido con invitado
   confirmó un análisis real en Anvil.
6. **Integración frontend — código y esquema preparados:** resultado unificado ponderado,
   texto y vista previa de historial, y cierre de la sesión actual. La migración
   004 está aplicada al proyecto conectado y pasó el recorrido con invitados.
7. **Texto único — implementado:** `POST /analisis` recibe `texto` y `url`
   opcional; la migración 005 retira la columna y las RPC con título separado.
8. **Cierre operativo — parcial:** pasaron el recorrido de invitados y la
   transferencia a una cuenta temporal confirmada por Auth Admin. El envío del
   correo de confirmación espera que se restablezca el límite de Supabase.

Los pesos de BETO (`datasets/mbert_produccion/modelo/best_model/model.safetensors`,
440 MB) van con Git LFS: tras clonar, `git lfs pull`. Si no cargan, la API informa
`no_disponible` y el BiLSTM continúa funcionando. Los modelos de octubre se conservan,
sin uso, en `datasets/{bilstm,mbert}_produccion/archivo_octubre/`.

## Métricas de evaluación

`GET /metricas` es público y funciona sin sesión, Supabase ni inferencia. Devuelve
las métricas por artículo del BiLSTM B6 con validación dejando una fuente fuera:
global (1.568 artículos) y para cada fuente no vista (v1, FakeDeS, Polyglot).
`GET /metricas?modelo=mbert` publica lo mismo para BETO. Cada registro incluye su
fuente, matriz de confusión, exactitud, precisión, recall y F1 para la clase falsa
y F1 macro. Las filas de la matriz son etiquetas reales y las columnas son
predicciones; ambos ejes usan el orden `falsa`, `real`. Los catálogos
(`backend/metrics/evaluaciones.json` y `mbert_evaluaciones.json`) se generan con
`datos_comunes/publicar_metricas.py`; los de octubre quedan en
`backend/metrics/archivo_octubre/`. Incluyen también la prueba congelada, evaluada una sola vez
(toda y solo FalleDesinfo, la única fuente nueva); ver
[docs/mejora_modelos/05_PRUEBA_CONGELADA.md](../docs/mejora_modelos/05_PRUEBA_CONGELADA.md).

## Registro verificable local

El contrato de `backend/blockchain/contracts/ScanTrueRegistry.sol` registra un
evento con ID, fecha, SHA-256 del texto, comparación y resultados reales de los
modelos. No recibe el texto, titular, URL ni identidad del usuario. La clave que
firma permanece en `backend/.env`; usa **solo una cuenta de Anvil**, nunca una
clave de una red pública. `backend/.local/contract.json` guarda dirección, ABI y
bloque de despliegue, sin clave privada. La migración
`backend/db/migrations/003_blockchain_registry.sql` agrega la cola durable y
quedó aplicada al proyecto Supabase conectado como `blockchain_registry`.

En este equipo, Foundry 1.8.5 y Solidity 0.8.30 están en `backend/.tools/`.
La carpeta está excluida de Git. Para otra instalación Linux x86_64, descarga
los binarios oficiales con estas versiones fijadas desde la raíz:

```bash
mkdir -p backend/.tools
curl -fL https://github.com/foundry-rs/foundry/releases/download/v1.8.5/foundry_v1.8.5_linux_amd64.tar.gz \
  -o backend/.tools/foundry_v1.8.5_linux_amd64.tar.gz
echo '6c66ffcc55fa4249197721baa3098bc208014ea1d8aa04b2ed50ac6bccffb226  backend/.tools/foundry_v1.8.5_linux_amd64.tar.gz' | sha256sum -c -
tar -xzf backend/.tools/foundry_v1.8.5_linux_amd64.tar.gz -C backend/.tools
curl -fL https://github.com/argotorg/solidity/releases/download/v0.8.30/solc-static-linux \
  -o backend/.tools/solc-static-linux
echo 'f3e987dc6ecebd4bd350c48edcbc320b46cf9e3109bd3fc3d88f1acaf4c428f7  backend/.tools/solc-static-linux' | sha256sum -c -
chmod +x backend/.tools/solc-static-linux
```

Compila el contrato e inicia Anvil con estos comandos:

```bash
mkdir -p backend/.local
backend/.tools/forge build --root backend/blockchain \
  --use "$(pwd)/backend/.tools/solc-static-linux" --offline
backend/.tools/anvil --host 127.0.0.1 --port 8545 --chain-id 31337 \
  --state backend/.local/anvil-state.json --state-interval 5 --quiet
```

Deja Anvil ejecutándose en su propia terminal. En `backend/.env` configura
`BLOCKCHAIN_RPC_URL=http://127.0.0.1:8545`, `BLOCKCHAIN_CHAIN_ID=31337` y
`BLOCKCHAIN_PRIVATE_KEY` con la clave de **una cuenta local de Anvil**. En otra
terminal, despliega el contrato una vez y después inicia la API:

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=backend/.deps bilstm/.venv/bin/python -m backend.blockchain.deploy
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=backend/.deps bilstm/.venv/bin/python -m uvicorn backend.app:app --reload
```

No borres el estado de Anvil ni el archivo de despliegue si deseas conservar
las verificaciones anteriores. Si el contrato desaparece de la cadena, el
script de despliegue exige revisar el estado antes de crear uno nuevo.

Tras guardar un análisis, `POST /analisis` devuelve
`estado_blockchain: pendiente` sin esperar el recibo. Un trabajador reclama registros de Supabase,
envía la transacción, guarda su hash y comprueba el evento en rondas posteriores.
Reintenta errores temporales y recupera registros pendientes al reiniciar la
API. `GET /analisis/{id}/verificacion` requiere la sesión del dueño y responde
con `estado_blockchain`, `hash_transaccion`, `verificado` (`true`, `false` o
`null`) y `detalle`. La eliminación del historial no borra transacciones ya
confirmadas en Anvil. `GET /salud` muestra si la cadena está configurada y
conectada.

## Web pública y administración

La web (`web/`, ver [su README](../web/README.md)) usa estas rutas. Todas leen y escriben con la clave secreta desde el backend; las tablas nuevas tienen RLS sin políticas y la API pública nunca devuelve `usuario_id`.

| Ruta | Acceso | Uso |
| --- | --- | --- |
| `GET /publico/analisis` | Público | Lista con `q`, `nivel` (1–5), `comparacion`, `desde`, `hasta`, `dominio`, `verificacion`, `orden`, `limit`, `offset`. |
| `GET /publico/analisis/{id}` | Público | Detalle: fragmentos, texto que leyó cada modelo y `verificacion_web`. |
| `GET /publico/analisis/{id}/verificacion` | Público | Comprueba el registro en la cadena. |
| `GET /publico/resumen` | Público | Totales para la portada. |
| `GET /admin/yo`, `GET /admin/resumen` | Admin | Confirmar el rol; estadísticas del panel. |
| `GET /admin/casos`, `GET/PATCH /admin/casos/{id}` | Admin | Casos (discrepancias primero) y ocultar de la web. |
| `PUT/DELETE /admin/casos/{id}/revision` | Admin | Aprobar, corregir o descartar; quitar la revisión. |
| `GET/POST /admin/datasets`, `GET /admin/datasets/vista-previa`, `GET/DELETE /admin/datasets/{id}`, `GET /admin/datasets/{id}/exportar` | Admin | Versiones de dataset y su CSV. |
| `GET /admin/modelos`, `POST /admin/modelos/desplegar`, `/retirar`, `/revertir`, `/importar`, `PUT /admin/modelos/pesos`, `DELETE /admin/modelos/{tipo}/{id}` | Admin | Modelo desplegado de cada tipo, pesos e importación ([docs/DESPLIEGUE_MODELOS.md](docs/DESPLIEGUE_MODELOS.md)). |
| `GET /admin/entrenamientos/opciones`, `GET/POST /admin/entrenamientos`, `GET /admin/entrenamientos/{id}`, `POST /admin/entrenamientos/{id}/cancelar` | Admin | Reentrenar un modelo con `comun_v1` o una versión del panel y seguir su avance ([docs/ENTRENAMIENTO_PANEL.md](docs/ENTRENAMIENTO_PANEL.md)). |
| `GET /admin/calibraciones/opciones`, `POST /admin/calibraciones/vista-previa`, `GET/POST /admin/calibraciones`, `GET /admin/calibraciones/{version}` | Admin | Calibrar una pareja (editable) y guardar contratos calibrados nuevos ([docs/CALIBRACION_PANEL.md](docs/CALIBRACION_PANEL.md)). |

- **Administrador:** sesión normal (`POST /sesiones`) de una cuenta con `app_metadata.role = "admin"`. Se crea o asciende con `python -m backend.crear_admin correo@ejemplo.com`.
- **CORS:** `WEB_ORIGINS` en `backend/.env` (por defecto `http://127.0.0.1:5174,http://localhost:5174`).
- **Migraciones:** `006_web_publica_admin.sql`, `007_revision_datasets.sql`, `008_estandar_datasets.sql`, y las de la verificación web `009_verificacion_web.sql` y `010_afirmaciones_verificadas.sql` (ver más abajo). Sin la 007, `POST /analisis` sigue guardando con la función anterior, pero la web y el panel no funcionan. La 008 añade las columnas del estándar a `dataset_items` y el manifiesto de cada versión; sin ella no se pueden crear ni abrir versiones de dataset.
- **Fragmentos:** `POST /analisis` acepta `fragmentos` (lista opcional). Se guardan el fragmento original (`texto_original`), los fragmentos y el texto recortado que leyó cada modelo (`resultados_modelo.texto_modelo`). `texto` y `hash_texto` no cambian.
- **Datasets:** `services/datasets.py` retira copias exactas y etiquetas en conflicto, agrupa por página y por evento, y reparte cada grupo entero a entrenamiento o prueba.
- **Modelos desplegados:** un modelo por tipo (BiLSTM y BETO/mBERT), elegido desde el panel. El catálogo junta `backend/modelos/` (repositorio y archivados), los `contrato.json` que deja el entrenamiento bajo `datasets/` (aparecen solos) y los ZIP importados en `datasets/modelos/`. Desplegar, retirar o cambiar pesos carga lo necesario, hace una predicción de prueba y solo entonces sustituye al servicio. Lo desplegado se guarda en `backend/.local/modelos_desplegados.json`. Con B6 + BETO M3b y 20/80, la respuesta es idéntica a la de antes. `GET /metricas` sirve las métricas del modelo desplegado y `/salud` incluye `desplegados`. Detalle: [docs/DESPLIEGUE_MODELOS.md](docs/DESPLIEGUE_MODELOS.md).
- **Verificación web (incremento 2):** después del resultado rápido, un trabajador dentro de la API toma una cola (`verificaciones_web`), un LLM local (Qwen3-4B-Instruct-2507, variante Q8_0, servido con `llama-server`) extrae hasta 3 afirmaciones comprobables, cada una se busca en Google Fact Check Tools (verificaciones ya publicadas, opcional) y en Tavily, se descargan hasta 4 páginas por afirmación y el LLM da un veredicto con **cita literal** que el backend comprueba contra la página descargada. Una regla fija junta los veredictos en la conclusión del caso (`respaldada`, `contradicha`, `fuera_de_contexto` o `evidencia_insuficiente`) y el LLM solo redacta el resumen. Si el LLM, internet o la cola fallan, el análisis rápido no se ve afectado.
  - **Migraciones:** `009_verificacion_web.sql` (cola y funciones) y `010_afirmaciones_verificadas.sql` (base de afirmaciones ya verificadas, 30 días y 7 si fue insuficiente), con sus reversiones en `db/rollback/`. Se aplican después de la 008 de datasets.
  - **Configuración** (`backend/.env.example`, sin valores): `VERIFICATION_ENABLED` (**apagada por omisión**), `LLM_BASE_URL`, `LLM_MODEL`, `LLM_TIMEOUT`, `LLM_API_KEY`, `SEARCH_PROVIDER` y `SEARCH_API_KEY` (Tavily), `FACTCHECK_API_KEY` (vacía = sin fuente previa), y los límites `VERIFICATION_MAX_QUERIES`, `VERIFICATION_MAX_PAGES` y tiempos.
  - **Rutas:** `GET /admin/verificacion` (estado de la cola), `POST /admin/casos/{id}/verificacion/reintentar`, `POST /admin/verificacion/pausar` y `/reanudar`, filtro `verificacion` en `GET /admin/casos`, `verificacion_web` en `/publico/analisis` y la clave `llm` en `/salud`.
  - **LLM desde el panel (issue #18, migración `016_config_llm.sql`):** la página «Verificación con IA» (`/admin/verificacion-ia`) agrega, edita, borra y activa proveedores (cualquier URL compatible con OpenAI) (la clave es obligatoria al crear, y si se cambia la URL hay que escribirla de nuevo; un interruptor desactiva el modo de razonamiento, recomendado en GLM), fija el máximo de tokens, tiempo de espera y el interruptor de la verificación, prueba la conexión y muestra los últimos cambios. Las claves se guardan cifradas (Fernet) con `LLM_CONFIG_SECRET` (comando para generarla en `backend/.env.example`) y nunca vuelven a la web. Prioridad: proveedor activo del panel, y si no hay, el `.env` (`LLM_PROVIDER`, `LLM_API_KEY`...); el interruptor del panel, si existe, manda sobre `VERIFICATION_ENABLED`. Se lee la configuración vigente en cada verificación (caché de 15 s invalidada al guardar). Rutas bajo `/admin/llm` (`/proveedores`, `/proveedores/{id}/activar`, `/proveedores/{id}/probar`, `/parametros`, `/cambios`). Tablas `config_llm_proveedores`, `config_llm_parametros` y `config_llm_cambios`, solo para `service_role`. Con `VERIFICATION_ENABLED` vacío, el primer encendido desde el panel necesita reiniciar la API una vez.
  - **Estado:** funciona de punta a punta con datos reales, pero la regla de conclusión se equivoca con facilidad y **no debe encenderse donde el público vea resultados** hasta cerrar la evaluación de la Fase 7. Detalle y mediciones: [docs/llm/ESTADO_LLM.md](../docs/llm/ESTADO_LLM.md).

- **Calibración:** `services/calibration.py` calibra una pareja con `calibrar_predicciones` (el motor de `datos_comunes/calibrar_conjunto.py`) y guarda en `datasets/calibraciones/` contratos calibrados que apuntan a los mismos pesos. El registro usa la combinación calibrada de la pareja desplegada. Detalle: [docs/CALIBRACION_PANEL.md](docs/CALIBRACION_PANEL.md).
- **Entrenamiento:** `services/training.py` lanza `bilstm/entrenar.py reentrenar` o `mBERT/entrenar.py reentrenar` en otro proceso (uno a la vez), lee su progreso del registro y deja el modelo en `datasets/entrenamientos/`, donde el catálogo lo detecta como «Pendiente de calibrar». No toca lo desplegado. Detalle: [docs/ENTRENAMIENTO_PANEL.md](docs/ENTRENAMIENTO_PANEL.md).

Pruebas: `PYTHONPATH=backend/.deps:. bilstm/.venv/bin/python -m unittest backend.tests.test_web_platform backend.tests.test_model_registry backend.tests.test_training backend.tests.test_calibration`.

## Arranque de la API

Desde la raíz del repositorio, configura `backend/.env` con la URL del proyecto,
la clave publicable y una clave secreta de Supabase. El archivo local tiene
las tres variables; conserva `SUPABASE_SECRET_KEY` en el backend, sin compartirla
ni subirla a Git. En el proyecto conectado,
las migraciones `backend/db/migrations/001_identity_history.sql`,
`backend/db/migrations/002_restrict_analysis_writes.sql`,
`backend/db/migrations/003_blockchain_registry.sql`,
`backend/db/migrations/004_frontend_contract.sql` y
`backend/db/migrations/005_texto_unico.sql` quedaron aplicadas.
Para otra instalación, aplica las cinco en orden. Habilita **Anonymous sign-ins**
y el registro por correo y contraseña en **Authentication > Providers**. El 10
de octubre de 2026, Auth anónimo quedó habilitado y el recorrido con invitados
pasó. La confirmación de correo sigue activa; la transferencia a cuenta aún
requiere un correo de prueba confirmable.

Después ejecuta:

```bash
bilstm/.venv/bin/python -m pip install --target backend/.deps -r backend/requirements.lock
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=backend/.deps bilstm/.venv/bin/python -m uvicorn backend.app:app --reload
```

La instalación local de dependencias se guarda en `backend/.deps`, que está
excluida de Git. El entorno `bilstm/.venv` debe existir y contener PyTorch y
las dependencias del modelo. La documentación interactiva está en `/docs`.

`POST /invitados` crea una sesión anónima y devuelve tokens de acceso y
renovación. Conserva ambos tokens en el cliente. `POST /sesiones/renovar` recibe
`refresh_token` para obtener un nuevo acceso cuando expire el anterior.
`POST /sesiones/cerrar` requiere el Bearer actual, revoca la renovación de esa
sesión y responde `{ "cerrada": true }`; otras sesiones conservan su estado.
El JWT de acceso actual puede seguir válido hasta su vencimiento.

`POST /analisis` requiere `Authorization: Bearer <access_token>`. Acepta `texto`
obligatorio y `url` opcional. La URL solo sirve de referencia: la API no la
descarga. El titular forma parte de `texto` si el usuario lo seleccionó;
enviar un campo `titulo` separado devuelve 422. La respuesta tiene este
formato (con valores de ejemplo):

```json
{
  "resultados": {
    "bilstm": {
      "modelo": "bilstm",
      "estado": "ok",
      "version": "comun_v1.1_B6_20261107",
      "clase": "falsa",
      "probabilidad_falsa": 0.62,
      "tokens_leidos": 120,
      "error": null
    },
    "mbert": {
      "modelo": "mbert",
      "estado": "ok",
      "version": "comun_v1.1_M3b_20261111",
      "clase": "falsa",
      "probabilidad_falsa": 0.70,
      "tokens_leidos": 180,
      "error": null
    }
  },
  "resultado_unificado": {
    "probabilidad_falsa": 0.684,
    "modelos_utilizados": ["bilstm", "mbert"],
    "pesos_aplicados": {"bilstm": 0.2, "mbert": 0.8},
    "version_regla": "media_ponderada_v1",
    "version_combinacion": "comun_v1.1_conjunta_20261111"
  },
  "comparacion": "coinciden",
  "nota": "Las probabilidades son salidas experimentales de clasificadores; no verifican hechos.",
  "id": "d7b9b1fb-0b62-4c4a-960e-5590cd43dd70",
  "estado_blockchain": "pendiente",
  "texto_recortado": false
}
```

`probabilidad_falsa` es la probabilidad calibrada (temperatura del contrato) de
la clase falsa, no una medida de certeza factual. Cuando dos modelos produzcan predicciones,
`comparacion` será `coinciden` o `discrepan`. Si uno falla, se conserva el
resultado válido y el otro indica `fallo`. Si ninguno responde, la API devuelve
503. El resultado unificado usa los modelos reales disponibles: con uno solo,
su peso aplicado es 1; con ambos, se combinan sus logits calibrados con BETO 0,80
y BiLSTM 0,20: `sigmoide(0,2 · logit(p_bilstm) + 0,8 · logit(p_beto))`. Los pesos
y temperaturas salen de la calibración conjunta
([docs/mejora_modelos/04_CALIBRACION_CONJUNTA.md](../docs/mejora_modelos/04_CALIBRACION_CONJUNTA.md));
`ANALYSIS_MBERT_WEIGHT` ya no se usa. `version_regla` sigue siendo
`media_ponderada_v1` porque la base de datos solo acepta ese valor;
`version_combinacion` identifica la combinación aplicada. Cada respuesta válida guarda en Supabase el
propietario, fragmento analizado, SHA-256 de ese mismo fragmento,
referencia opcional, predicciones y resultado unificado con pesos aplicados.

`GET /analisis?limit=20&offset=0` lista el historial propio con
`vista_previa` de hasta 160 caracteres y `resultado_unificado`; `GET
/analisis/{id}` abre el fragmento analizado en `texto` y `DELETE /analisis/{id}` la elimina junto
con sus predicciones. Un ID ajeno responde 404. La lectura y eliminación usan
el JWT del usuario y las políticas RLS. La
creación usa la clave secreta solo después de verificar la sesión y ejecutar
el modelo; un cliente no puede insertar predicciones directamente. `GET
/salud` comunica disponibilidad de modelos y configuración de Supabase.

`POST /cuentas` recibe `correo` y `contrasena` con el token del invitado en
`Authorization`. Si Supabase exige confirmar el correo, responde
`pendiente_confirmacion`: conserva la sesión invitada, confirma el correo y
luego inicia sesión. `POST /sesiones` recibe las mismas credenciales; para
incorporar el historial invitado, envía además `X-Guest-Token` con el token de
acceso vigente del invitado. La API verifica ambas identidades antes de
trasladar los registros. Si el registro devuelve una sesión de cuenta de
inmediato, el traslado ocurre en `POST /cuentas`. La clave secreta permanece
en el backend.

Si Supabase limita temporalmente el registro, `POST /cuentas` devuelve HTTP 429
con `codigo: registro_temporalmente_limitado`; el cliente puede reintentar más
tarde sin perder la sesión invitada. La transferencia a una cuenta ya activa
se comprobó con una cuenta temporal confirmada por Auth Admin. El registro con
envío y clic del correo no pudo comprobarse porque Supabase devolvió
`over_email_send_rate_limit`.

El mínimo operativo de 100 tokens se exige a cada modelo disponible con su
propio tokenizador. BETO lee hasta 256 subpalabras, incluidos sus tokens
especiales, y BiLSTM hasta 192 palabras. La API conserva el prefijo más largo de
los dos (cada modelo recorta dentro de él lo suyo) y responde
`texto_recortado: true` si el texto lo excede. El historial y `hash_texto` guardan
ese mismo prefijo. Si falta el tokenizador de BETO, la degradación usa solo BiLSTM
y guarda sus primeras 192 palabras. El mínimo es una decisión operativa, no una mejora de precisión
demostrada.

## Estado «Comprobada» y avisos

Cada análisis del historial (`GET /analisis`, `GET /analisis/{id}`) y de la web
(`GET /publico/analisis`, `GET /publico/analisis/{id}`) trae `comprobacion`:
`pendiente`, `comprobada_llm`, `comprobada_admin` o `no_comprobada`, con la fecha,
la conclusión del LLM y la decisión del administrador (reglas en
`services/comprobacion.py`; contrato en `docs/avisos/contrato_issue_20.md`).
`verificaciones_web` y `revisiones` solo las lee `service_role`, así que el backend las
pide con `SUPABASE_SECRET_KEY`, en una consulta por página y filtrando por los ids ya obtenidos.

Los avisos (migración `017_avisos.sql`; reverso en `db/rollback/017_revertir_avisos.sql`) se
registran cuando termina la verificación del LLM y cuando un administrador aprueba o corrige un
caso. Las rutas `/avisos` exigen la sesión de una cuenta (los invitados reciben 403). Un fallo al
registrar el aviso o al enviar el push solo queda en el log.

Notificaciones del sistema con Web Push (VAPID). Genera el par una vez y pégalo en `backend/.env`,
cada variable en su propia línea (si lo agregas con `>>`, revisa que el archivo termine en salto de
línea, o la primera llave queda pegada a la línea anterior):

```bash
PYTHONPATH=backend/.deps bilstm/.venv/bin/python -c "from py_vapid import Vapid; import base64; from cryptography.hazmat.primitives import serialization as s; v=Vapid(); v.generate_keys(); print('VAPID_PRIVATE_KEY=' + base64.urlsafe_b64encode(v.private_key.private_numbers().private_value.to_bytes(32, 'big')).decode().rstrip('=')); print('VAPID_PUBLIC_KEY=' + base64.urlsafe_b64encode(v.public_key.public_bytes(s.Encoding.X962, s.PublicFormat.UncompressedPoint)).decode().rstrip('='))"
```

| Variable | Contenido |
| --- | --- |
| `VAPID_PUBLIC_KEY` | Clave pública; la extensión la pide en `GET /avisos/push/clave` |
| `VAPID_PRIVATE_KEY` | Clave privada, solo en el backend |
| `VAPID_SUBJECT` | Contacto para el servicio de push: `mailto:correo` o `https://dominio` (sin ruta; si la tiene, se usa solo el dominio) |

Sin las tres no hay push: `GET /avisos/push/clave` devuelve `{"clave_publica": null}` y los avisos
se crean igual. Solo se aceptan suscripciones `https` de `fcm.googleapis.com`,
`jmtNN.google.com` (Chrome), `updates.push.services.mozilla.com`, `web.push.apple.com` y `*.notify.windows.com` (otras, 422);
el envío tiene TTL de 7 días y 10 s de espera, y la suscripción se borra si el servicio responde
404 o 410. Dependencia: `pywebpush`.

## Verificación operativa

Con Anvil iniciado, el contrato desplegado y Auth anónimo habilitado, ejecuta
desde la raíz:

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=backend/.deps \
  bilstm/.venv/bin/python -m backend.verificar_flujo
```

El recorrido crea dos invitados, comprueba la validación de 100 tokens, el
aislamiento del historial, el texto y su vista previa, el resultado unificado,
la renovación y cierre de sesión, las dos clasificaciones reales y la confirmación
blockchain. También comprueba las respuestas de degradación
de modelo, Supabase y Anvil. Mide el tiempo de `POST /analisis` y elimina
únicamente el análisis de prueba que creó. No muestra tokens ni claves.

Para comprobar también registro y transferencia, añade `--email` con una
dirección de prueba propia que puedas confirmar. El programa solicita la
contraseña de esa cuenta sin mostrarla y se detiene mientras confirmas el
correo. Tras pulsar Enter inicia sesión, comprueba la incorporación del
historial y elimina el análisis de prueba. La cuenta creada permanece en
Supabase; usa una dirección y contraseña reservadas para esta verificación.

## Documentación

| Documento | Contenido |
| --- | --- |
| [docs/ESTADO_ACTUAL.md](docs/ESTADO_ACTUAL.md) | Punto en que está el backend |
| [docs/GUIA_ARRANQUE_Y_PRUEBAS.md](docs/GUIA_ARRANQUE_Y_PRUEBAS.md) | Cómo arrancar y probar todo |
| [docs/FLUJO_PRINCIPAL_ANALISIS.md](docs/FLUJO_PRINCIPAL_ANALISIS.md) | Recorrido de un análisis, con fragmentos del código |
| [docs/CAMBIO_MODELOS_CALIBRADOS.md](docs/CAMBIO_MODELOS_CALIBRADOS.md) | Modelos B6 y BETO calibrados (contrato vigente) |
| [docs/DESPLIEGUE_MODELOS.md](docs/DESPLIEGUE_MODELOS.md) | Modelos desde el panel: desplegar, retirar, pesos e importación |
| [docs/ENTRENAMIENTO_PANEL.md](docs/ENTRENAMIENTO_PANEL.md) | Entrenamiento desde el panel: receta, datos, estados y API |
| [docs/CALIBRACION_PANEL.md](docs/CALIBRACION_PANEL.md) | Calibración desde el panel: qué se edita, qué guarda y cómo llega a los análisis |
| [docs/historial/](docs/historial/) | Planes y notas de cambio ya cumplidos, conservados como registro |
