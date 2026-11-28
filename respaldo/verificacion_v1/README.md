# Respaldo: verificación web con LLM (v1)

Copia de la verificación web con LLM del incremento 2 (tercer criterio: afirmaciones, búsqueda web,
pasajes, juicio y conclusión), respaldada el 2026-11-28 antes de simplificarla (issue #12).

- Commit de origen: `4718c4a` (rama `develop`).
- Etiqueta local: `verificacion-v1` (mismo commit).
- Esta carpeta es solo una copia: no se ejecuta ni se importa, y las pruebas no la descubren
  (se corren los `backend/tests/test_*.py` originales).

Las rutas conservan su estructura relativa a la raíz del repositorio.

## Archivos copiados

### Núcleo (exclusivo de la verificación)
- `backend/services/verification/__init__.py`: paquete de la verificación.
- `case.py`: verificación de un caso completo, del texto al resultado (`build_case_verifier`, `CaseVerifier`).
- `claims.py`: paso 1, extrae afirmaciones y descarta las que inventan datos.
- `known_claims.py`: base de afirmaciones ya verificadas (migración 010).
- `search.py`: búsqueda web (Brave/Tavily) y fuente previa Google Fact Check.
- `fetch.py`: descarga de páginas y extracción de texto.
- `passages.py`: selección de pasajes de las páginas.
- `untrusted.py`: detección de órdenes escondidas en contenido no confiable.
- `judge.py`: juicio de cada afirmación con los pasajes.
- `pipeline.py`: verificación de una afirmación contra la web.
- `conclusion.py`: conclusión del caso y resumen.
- `prompts.py`: instrucciones versionadas del LLM.
- `text.py`: utilidades de texto compartidas.
- `worker.py`: trabajador de la cola (`VerificationWorker`, `enqueue_new_analysis`).
- `backend/services/llm_client.py`: cliente del servidor LLM (llama-server, API tipo OpenAI, JSON forzado).
- `backend/services/llm_status.py`: sondeo del LLM para `/salud` y el panel.
- `backend/schemas/verification.py`: esquemas forzados al LLM (`Claim`, `ClaimExtraction`, `SearchQueries`, `ClaimJudgment`, `CaseSummary`).

### Evaluación
- `backend/evaluacion/` (todo): casos, evidencia guardada, equivalencias, ejecutor, referencias y métricas de la
  evaluación de la verificación. Los datos viven en `datasets/verificacion_v1/`, ignorado por Git, y NO se copiaron.

### Archivos que mezclan otras cosas (copiados completos; solo parte es de la verificación)
- `backend/core/config.py`: `LlmSettings`, `VerificationSettings`, `SearchSettings`, `FactCheckSettings`, `EvidenceLimits`.
- `backend/.env.example`: variables LLM_*, VERIFICATION_*, SEARCH_*, FACTCHECK_*.
- `backend/app.py`: arranque del sondeo del LLM y del trabajador de verificación.
- `backend/api/routes.py`: encola la verificación al crear un análisis; estado del LLM en `/salud`.
- `backend/api/admin_routes.py`: `GET /admin/verificacion`, `POST /admin/verificacion/pausar`, `/reanudar`,
  `POST /admin/casos/{id}/verificacion/reintentar`.
- `backend/schemas/public.py` (`WebVerification`) y `backend/schemas/admin.py` (`VerificationTracking`, `VerificationStatus`, `LlmStatus`).
- `backend/repositories/supabase.py`: `enqueue_verification`, `enqueue_pending_verifications`, `claim_verification`,
  `copy_verification`, `complete_verification`, `fail_verification`, `verification_stats`, `retry_verification` y el embebido de `verificaciones_web`.

### Pruebas (backend/tests/)
`test_case`, `test_claims`, `test_evaluacion`, `test_fetch`, `test_known_claims`, `test_llm_client`, `test_passages_judge`,
`test_pipeline`, `test_search`, `test_untrusted`, `test_verification_admin`, `test_verification_queue`;
y `test_cache_huella` (mezcla: usa el trabajador de verificación).

### Documentación
- `docs/llm/` (todo): plan del incremento 2, búsqueda y juicio, conclusión y trabajador, base de afirmaciones,
  fuente previa, evaluación, mediciones y estado.
- `backend/docs/ESTADO_ACTUAL.md`, `GUIA_ARRANQUE_Y_PRUEBAS.md`, `FLUJO_PRINCIPAL_ANALISIS.md`: mencionan la verificación.

### Consumidores en la web (web/src)
- `lib/presentation.js`: `presentVerification`, `presentTracking`, `presentClaim`, `presentSource`.
- `lib/filters.js`, `pages/ResultDetail.jsx` (`WebPanel`), `pages/admin/Cases.jsx`, `pages/admin/Dashboard.jsx`.

## Base de datos (las migraciones NO se copiaron; siguen en `backend/db/`)
- `backend/db/migrations/009_verificacion_web.sql` (rollback `backend/db/rollback/009_revertir_verificacion_web.sql`):
  columnas de cola en `verificaciones_web` (`intentos`, `proximo_intento`, `ultimo_error`, `version_prompts`,
  `iniciado_en`, `terminado_en`, `copiada_de`), tabla `afirmaciones_verificadas` y funciones `encolar_verificacion`,
  `encolar_verificaciones_pendientes`, `reclamar_verificacion_web`, `copiar_verificacion_web`,
  `completar_verificacion_web`, `fallar_verificacion_web`.
- `backend/db/migrations/010_afirmaciones_verificadas.sql` (rollback 010): `buscar_afirmacion_verificada`, `guardar_afirmacion_verificada`.
- La tabla `verificaciones_web` nace en la migración 007.

## Qué lee la web de la salida
`verificacion_web` (en cada análisis público y de administración): `estado` (pendiente, en_proceso, completada, fallida),
`conclusion` (respaldada, contradicha, fuera_de_contexto, evidencia_insuficiente), `resumen`, `afirmaciones[]`
(`id`, `texto`, `veredicto`: apoyada/contradicha/fuera_de_contexto/insuficiente, `origen`, `fuente_ids`),
`fuentes[]` (`id`, `titulo`, `url`, `dominio`, `extracto`, `consultada_en`), `modelo_llm`, `actualizado_en`.
Solo administración: `seguimiento_verificacion` (`intentos`, `ultimo_error`, `proximo_intento`, `version_prompts`,
`copiada_de`, `iniciado_en`, `terminado_en`) y `/admin/verificacion` (`habilitada`, `en_pausa`, `llm`, `pendientes`,
`en_proceso`, `fallidas`, `completadas`, `duracion_media_segundos`). El contador público es `verificaciones_web`.
La extensión (`frontend/`) no consume la verificación.

## Cómo restaurarlo
- Desde la etiqueta: `git checkout verificacion-v1 -- <ruta>` (por ejemplo `backend/services/verification`).
- O copiar de vuelta desde esta carpeta: `cp -a respaldo/verificacion_v1/<ruta> <ruta>`.
