# Issue #20 · Estado «Comprobada» y avisos — contrato

Acordado con Orlando el 2026-11-28. Este documento fija lo que comparten el backend, la extensión
y la web, para que cada parte se trabaje por separado sin pisarse.

## 1. Estado de la comprobación

Un único objeto `comprobacion`, calculado en el backend a partir de `verificaciones_web` (el LLM)
y `revisiones` (el administrador):

```json
"comprobacion": {
  "estado": "pendiente | comprobada_llm | comprobada_admin | no_comprobada",
  "fecha": "2026-11-28T15:04:05Z | null",
  "conclusion_llm": "respaldada | contradicha | fuera_de_contexto | evidencia_insuficiente | null",
  "resumen_llm": "texto corto | null",
  "decision_admin": "aprobado | corregido | null",
  "etiqueta_admin": "falsa | real | null"
}
```

Reglas, en este orden:

1. Revisión `aprobado` o `corregido` → `comprobada_admin`; `fecha` = `revisiones.fecha`.
   Manda sobre el LLM. Si existe, también se llenan los campos del LLM.
2. Verificación `completada` → `comprobada_llm`; `fecha` = `terminado_en`. Esto incluye las copias
   de un texto igual, que conservan la fecha de la comprobación original. Las conclusiones
   antiguas (v1) cuentan como comprobada, pero `conclusion_llm` va en null.
3. Verificación `fallida` → `no_comprobada` («No se pudo comprobar»), sin aviso.
4. Cualquier otro caso (sin fila, `pendiente`, `en_proceso`) → `pendiente`, con `fecha` null.

Una revisión `descartado` no cuenta: no se muestra ni avisa, y se aplican las reglas 2 a 4.

Dónde se agrega:
- `GET /analisis` y `GET /analisis/{id}` (historial propio): campo `comprobacion`.
- `GET /publico/analisis` y `GET /publico/analisis/{id}` (web): campo `comprobacion`.
  `verificacion_web` sigue igual.

`verificaciones_web` y `revisiones` no se leen con el token del usuario, porque solo
`service_role` tiene acceso. El backend las lee con la clave de servicio, siempre filtrando por
los `analisis_id` que ya devolvió la consulta del usuario.

## 2. Avisos

### Tablas (migración 017)

Todas tienen RLS y no dan acceso a `anon` ni a `authenticated`: solo el backend, con
`service_role`.

- `avisos`: `id`, `usuario_id` → auth.users (cascade), `analisis_id` → analisis (cascade),
  `tipo` (`comprobada_llm` | `comprobada_admin`), `huella`, `creado_en`, `leido_en` (null = no
  leído), unique (`analisis_id`, `huella`).
  - `huella` = tipo + resultado. Ejemplos: `llm:contradicha`, `admin:corregido:real`.
  - Volver a guardar lo mismo no crea un aviso. Cambiar el resultado sí: eso es «una vez por
    cambio de estado».
- `preferencias_avisos`: `usuario_id` (pk), `activos` (bool, default true), `actualizado_en`.
- `suscripciones_push`: `id`, `usuario_id`, `endpoint` (unique), `p256dh`, `auth`, `creado_en`,
  `ultimo_envio`.

Función `registrar_aviso(p_analisis_id, p_tipo, p_huella) returns uuid`. Devuelve null si:
- el aviso ya existía;
- el análisis es de un invitado (`is_anonymous`);
- el usuario tiene los avisos desactivados.

Con avisos desactivados no se crea nada: el estado se sigue viendo en el historial.

### Cuándo se registra

- En el trabajador del LLM: después de `complete_verification` o `copy_verification` con éxito.
- En `PUT /admin/casos/{id}/revision`: con `aprobado` o `corregido`.
- Si `registrar_aviso` devuelve un id, se manda el push a las suscripciones del usuario.
- Un fallo de push nunca rompe la verificación ni la revisión: solo queda en el log.

### Rutas

Todas exigen la sesión del usuario (Bearer) y rechazan a los invitados con 403.

| Ruta | Respuesta |
|---|---|
| `GET /avisos?limit=20&offset=0` | `{elementos: [Aviso], no_leidos, hay_mas}` |
| `GET /avisos/no-leidos` | `{no_leidos}` |
| `POST /avisos/{id}/leido` | `{no_leidos}`, idempotente |
| `POST /avisos/leidos` | marca todos: `{no_leidos: 0}` |
| `GET /avisos/preferencias` | `{activos}` |
| `PUT /avisos/preferencias` | body `{activos}` → `{activos}` |
| `GET /avisos/push/clave` | `{clave_publica}`; null si no hay llaves VAPID (sin push) |
| `PUT /avisos/push/suscripcion` | body `{endpoint, keys: {p256dh, auth}}` → 204 |
| `DELETE /avisos/push/suscripcion` | body `{endpoint}` → 204 |

```json
Aviso = {
  "id": "uuid", "analisis_id": "uuid",
  "tipo": "comprobada_llm | comprobada_admin",
  "creado_en": "fecha", "leido": false,
  "vista_previa": "primeros 160 caracteres del texto",
  "comprobacion": { ... el objeto de la sección 1 ... }
}
```

### Push

- Web Push con VAPID, usando la librería `pywebpush`.
- Variables de entorno `VAPID_PUBLIC_KEY`, `VAPID_PRIVATE_KEY` y `VAPID_SUBJECT`.
  - Las genera y las pega Orlando en `backend/.env`.
  - Van en `.env.example` sin valores.
  - Sin ellas no hay push: los avisos se crean igual y se ven al abrir el panel.
- Contenido del push:
  `{aviso_id, analisis_id, tipo, titulo, cuerpo, no_leidos}`, con TTL de 7 días.
- Seguridad: solo se aceptan suscripciones con `https` y un host de push conocido
  (`fcm.googleapis.com`, `jmtNN.google.com` (Chrome actual), `updates.push.services.mozilla.com`, `*.notify.windows.com`,
  `web.push.apple.com`). Si no, se rechazan con 422, para que nadie use la API para llamar a
  otros servidores.
- Si el servicio responde 404 o 410, se borra la suscripción.

## 3. Extensión (`frontend/`)

- `manifest.json`: se agrega el permiso `notifications`.
- `service-worker.js`:
  - Al iniciar sesión o al arrancar: se suscribe al push con la clave pública (`PUT` suscripción).
  - Al cerrar sesión: borra la suscripción y el número del icono.
  - Al recibir un push: muestra la notificación del sistema y pone `no_leidos` en el icono
    (`chrome.action.setBadgeText`).
  - Al tocar la notificación: guarda en `storage` qué aviso abrir. Intenta abrir el panel; si
    Chrome no lo permite, el aviso se abre la próxima vez que se abra el panel.
- Navegación: una pestaña nueva **Notificaciones**, junto a Historial, Métricas y Cuenta. Tiene
  una campana con el número de no leídos.
- Pantalla Notificaciones:
  - Cada aviso es una fila que se despliega. Cerrada muestra icono LLM/admin, título, vista
    previa, fecha y un punto si no está leído.
  - Desplegada muestra la conclusión (LLM: frase de `conclusion_llm` más `resumen_llm`; admin:
    «Confirmó que es falsa» o «Corrigió la etiqueta a real»), la fecha y hora y el botón
    «Ver resultado completo».
  - Al desplegar se marca como leído.
  - Arriba están el botón «Marcar todo como leído» y el interruptor «Recibir avisos».
- «Ver resultado completo» abre el detalle del análisis (`HistoryDetailScreen`), y «volver»
  regresa a Notificaciones.
- En la lista del historial, cada análisis muestra su etiqueta de estado con la fecha.
- En el detalle, un bloque nuevo «Comprobación»: quién la hizo, la fecha, la conclusión y el
  resumen.
- Al abrir el panel se pide `GET /avisos/no-leidos` para dejar al día el número, sin consultas
  periódicas.

## 4. Web (`web/`)

- `ResultDetail.jsx`: una etiqueta de estado con la fecha en la cabecera del resultado («Pendiente»,
  «Comprobada por el LLM», «Comprobada por un administrador», «No se pudo comprobar»).
- Sin avisos: la web no tiene cuentas de usuario.
- No toca el texto de la noticia ni los paneles de los modelos: esa parte es de Evelyn (#21).

## 5. Textos

| estado | Etiqueta |
|---|---|
| `pendiente` | Pendiente de comprobar |
| `comprobada_llm` | Comprobada por el LLM · {fecha} |
| `comprobada_admin` | Comprobada por un administrador · {fecha} |
| `no_comprobada` | No se pudo comprobar |

| conclusion_llm | Frase |
|---|---|
| `respaldada` | Las fuentes la respaldan |
| `contradicha` | Las fuentes la contradicen |
| `fuera_de_contexto` | Está fuera de contexto |
| `evidencia_insuficiente` | No hay suficientes fuentes |

Títulos de los avisos: «Tu noticia fue comprobada por el LLM» y «Un administrador revisó tu
noticia».

## 6. Pruebas

- **Backend:**
  - reglas de `comprobacion`;
  - `registrar_aviso` (duplicado, invitado, desactivado);
  - rutas `/avisos`;
  - que el push no rompa la verificación;
  - filtro de hosts de push;
  - borrado de suscripciones ante 410.
- **Extensión:** presentación de avisos y estados, el número del icono, la fila desplegable y la
  navegación de ida y vuelta.
- **Web:** la etiqueta de estado.
