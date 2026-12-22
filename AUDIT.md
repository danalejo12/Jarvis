# Auditoría Fase 0 — MCP y Telegram

Fecha: 2026-09-29  
Alcance: JARVIS existente, con foco en cliente MCP, herramientas, canales,
seguridad y flujo LLM. Esta fase es **solo lectura**: no se modificó código de
producción.

## Veredicto

El núcleo ya dispone de una base reutilizable sólida: `LLMProvider`,
`JarvisCore`, `Tool`, `ToolRouter`, `PermissionManager`, auditoría SQLite y
`ApplicationController`. No hay cliente MCP ni `ToolProvider` genérico. Hay
una integración Telegram parcial, pero no cumple los requisitos de seguridad y
canal del encargo; no debe ampliarse tal como está.

## 1. Árbol relevante y responsabilidades

| Ruta | Responsabilidad |
|---|---|
| `main.py` | Arranque CLI/GUI/servidor; construcción de settings, proveedor, core y registro de herramientas. |
| `app/ai/jarvis_core.py` | Bucle de conversación, contexto/RAG, schemas de tools y ejecución de tool calls. |
| `app/interfaces/llm_provider.py` | Contrato `LLMProvider`, mensajes, tool calls y resultados hacia proveedores. |
| `app/ai/providers/*` + `app/ai/routing/router.py` | Adaptadores de proveedores y `ModelRouter` con capacidades, salud y reintentos acotados. |
| `app/interfaces/tool.py` | Contrato actual `Tool`, `ToolResult` y `RiskLevel`. |
| `app/tools/registry.py` | Composición de herramientas nativas. |
| `app/tools/router.py` | Registro, control de duplicados, permisos, timeout, auditoría y hooks de tools. |
| `app/security/*` | Política de permisos, confirmaciones, file policy y auditoría SQLite. |
| `app/application/controller.py` | Puerta de entrada compartida hacia el core y publicación de eventos. |
| `app/interfaces/telegram.py` + `run_telegram.py` | Canal Telegram parcial y su launcher. |
| `app/server/*`, `app/ui/*`, voz/CLI | Canales existentes de interacción. |
| `app/core/config.py`, `.env.example` | Configuración y carga de variables de entorno. |

## 2. Flujo actual de un mensaje

1. CLI, GUI/web (`ApplicationController`) o `TelegramInterface` recibe texto.
2. `ApplicationController.send_message()` delega en `JarvisCore.think()`.
3. `JarvisCore` puede inyectar RAG y añade el mensaje al `ConversationContext`
   (`app/ai/jarvis_core.py:126-169`).
4. El proveedor recibe mensajes y schemas de todas las tools registradas.
   `ModelRouter` elige proveedor y reintenta de forma acotada
   (`app/ai/routing/router.py:56-126`).
5. Si hay tool calls, `JarvisCore` los entrega a `ToolRouter`; éste comprueba
   existencia, campos requeridos, enabled, riesgo, autorización, timeout y
   auditoría (`app/tools/router.py:134+`).
6. Los resultados vuelven como `ToolResult` al historial y el modelo compone
   una respuesta final. El controller publica eventos a GUI/web.

## 3. Modelo, errores y reintentos

- El contrato intercambiable existente es `LLMProvider`; los adaptadores son
  Google, OpenAI-compatible y Anthropic.
- `ModelRouter` centraliza selección por capacidades, costo, salud, fallback
  y hasta dos reintentos por proveedor.
- `JarvisCore` limita a ocho iteraciones de tool calling y convierte un
  proveedor no disponible o respuesta vacía en mensajes controlados.
- No se encontró un segundo LLM silencioso que reescriba la respuesta final.
  Sí existen rutas separadas de extracción/RAG, que deben seguirse auditando
  cuando MCP introduzca contenido externo.

## 4. Sistema actual de tools

- `Tool` ya expone nombre, descripción, JSON schema, nivel de riesgo y
  `execute`; es el adaptador local que debe conservarse.
- `ToolRouter` es el punto correcto para integrar providers externos, porque
  ya centraliza registro, colisiones, confirmación, auditoría y timeout.
- `build_tool_registry()` devuelve un `dict[str, Tool]`; `main.py` agrega
  después tools de visión, agentes, workflows y negocio. MCP debe agregarse
  sin sustituir este registro.
- No hay `ToolProvider`, `ToolSpec`, config de servidores MCP ni uso de MCP en
  el código. El paquete `mcp` está importable en el entorno actual, pero no
  figura como dependencia declarada en `pyproject.toml`; su API debe
  verificarse antes de implementación.

## 5. Configuración, logging, secretos y dependencias

- `Settings` usa variables de entorno y `python-dotenv`; `.env` está ignorado
  y `.env.example` no contiene valores reales.
- `TELEGRAM_BOT_TOKEN` y `TELEGRAM_ALLOWED_USERS` ya existen en settings y
  ejemplo. La dependencia `python-telegram-bot` es importable localmente, pero
  tampoco está declarada en `pyproject.toml`.
- Logging usa `RotatingFileHandler` y auditoría persiste en `audit_log`.
- Los servidores MCP deberán declararse en la configuración existente, con
  redacción explícita de variables sensibles tanto en logging como auditoría.

## 6. Estado de pruebas

- Se intentó ejecutar `.venv\\Scripts\\python.exe -m pytest -q` y la variante
  `-q -ra` antes de esta auditoría. El ejecutor no devolvió resumen ni exit
  status dentro de su ventana de 30 segundos, por lo que **no hay baseline
  válido de tests completos**.
- Un conteo textual encuentra aproximadamente 2.144 definiciones de test;
  no equivale a tests colectados y no debe presentarse como resultado real.
- El repositorio contiene cobertura enfocada en core, tools, Telegram y
  seguridad. Antes de Fase 1 se debe ejecutar la suite completa en una
  terminal con salida persistente y registrar el conteo real.

## 7. Hallazgos y riesgos

### Crítico — Telegram permite acceso abierto cuando falta la allowlist

- Capas: canal / seguridad.
- Evidencia: `run_telegram.py` pasa `allowed_users=None` si la lista está
  vacía; `TelegramInterface._is_allowed()` devuelve `True` en ese caso
  (`app/interfaces/telegram.py:173+`).
- Impacto: cualquier persona que conozca el bot puede usar tools SAFE/LOW y
  acceder a funciones del asistente.
- Corrección: fail closed; no iniciar Telegram si `TELEGRAM_ALLOWED_USER_IDS`
  está vacío, salvo una opción de desarrollo explícita y documentada.

### Alto — Telegram evade el flujo de herramientas y confirmación para fotos

- Capas: canal, tools y seguridad.
- Evidencia: `handle_photo()` llama directamente a
  `core.provider.generate([msg])` (`app/interfaces/telegram.py:139+`) en vez
  de pasar por `ApplicationController` y `JarvisCore.think()`.
- Impacto: salta contexto, ToolRouter, permisos, auditoría y el contrato de
  confirmación. El launcher usa `AutoDenyConfirmationProvider`, no botones
  inline.
- Corrección: definir `Channel` y adaptar los canales existentes al core;
  implementar un `TelegramConfirmationProvider` con callbacks expirables.

### Alto — Disciplina de tool calling basada principalmente en prompt

- Capas: selección/interpretación de tools.
- Evidencia: `JarvisCore.think()` permite que el proveedor responda sin tool
  calls (`app/ai/jarvis_core.py:165-166`). Los incidentes recientes mostraron
  respuestas genéricas al no consultar la base de negocio.
- Impacto: el modelo puede omitir una tool requerida y aun así responder.
- Corrección: para flujos críticos, introducir plan/estado tipado y gates de
  código que rechacen una respuesta final cuando falte la consulta requerida.

### Medio — Resultados de tools externos no tienen frontera explícita de datos no confiables

- Capas: interpretación de tools / prompt injection.
- Evidencia: el contenido de `ToolResult` se inserta como texto en el
  historial (`app/ai/jarvis_core.py:168-169`) sin envelope de procedencia ni
  política central de contenido no confiable.
- Impacto: un servidor MCP o una página web puede devolver instrucciones que
  influyan indebidamente en el modelo.
- Corrección: un `MCPToolProvider` debe etiquetar cada resultado como datos no
  confiables, limitar tamaño, conservar metadatos de origen y nunca ejecutar
  texto retornado como instrucciones.

### Medio — Auditoría no redacta argumentos realmente

- Capas: seguridad / persistencia.
- Evidencia: `AuditLogger.record()` hace `json.dumps(parameters)` directamente
  (`app/security/audit.py:32+`) pese a afirmar que nunca registra secretos.
- Impacto: una tool futura de MCP o Telegram podría incluir tokens en
  parámetros y persistirlos en SQLite/logs.
- Corrección: aplicar un redactor recursivo de claves/valores sensibles antes
  de auditoría y logging; probarlo con tokens MCP y Telegram.

### Medio — Telegram existente no cumple el contrato de canal solicitado

- Capas: canal / mantenibilidad.
- Evidencia: `TelegramInterface.run()` usa el patrón bloqueante
  `run_polling()` y maneja texto, voz y fotos directamente; no implementa un
  protocolo `Channel` común.
- Impacto: duplicación de rutas, comportamiento desigual y difícil soporte de
  confirmaciones inline.
- Corrección: crear `Channel` mínimo y conservar Telegram como adaptador
  asíncrono, reutilizando `ApplicationController`.

### Bajo — Dependencias opcionales no declaradas

- `mcp` y `telegram` son importables en este entorno, pero faltan de
  `pyproject.toml`. Una instalación limpia no es reproducible.

## 8. Plan propuesto, en orden

1. **Baseline verificable.** Resolver la ejecución completa de pytest y
   registrar conteo/estado antes de cambios.
2. **Hardening previo de canal.** Fail-closed de allowlist, redacción de
   secretos y contrato de confirmación reutilizable. Esto bloquea la
   exposición insegura actual antes de ampliar Telegram.
3. **ToolProvider local.** Definir `ToolSpec`/`ToolProvider` y un adaptador
   para `ToolRouter`/`Tool` existentes; no cambiar APIs públicas.
4. **Registro agregado.** Implementar `ToolRegistry` de providers, prefijos
   deterministas `servidor__tool`, colisiones y clasificación MCP por defecto
   como write.
5. **Cliente MCP real.** Verificar la API instalada de `mcp`; implementar
   stdio con context managers, timeout, reintentos limitados, cierre y logs
   redactados. Añadir fixture MCP Python real y tests sin red.
6. **Configuración MCP.** Extender `Settings` y `.env.example` o usar archivo
   de configuración versionado sin secretos; sandbox filesystem restringido.
7. **Channel + Telegram.** Adaptar CLI y Telegram al mismo contrato;
   `python-telegram-bot` async, allowlist obligatoria, fragmentación y
   confirmaciones inline con expiración.
8. **Documentación y release gate.** README, CHANGELOG, pruebas unitarias e
   integración, luego prueba manual contra un servidor filesystem limitado.

## Archivos previstos para Fase 1 (no creados todavía)

- `app/interfaces/tool_provider.py` — contrato provider neutral.
- `app/tools/local_provider.py` — adaptador fino del registro actual.
- `app/mcp/provider.py`, `app/mcp/config.py` — cliente stdio y configuración.
- `app/tools/provider_registry.py` — agregación y colisiones.
- `app/security/redaction.py` — redacción reutilizable para auditoría/logs.
- `tests/test_tool_provider.py`, `tests/test_mcp_provider.py`, fixture MCP
  Python y pruebas de redacción.

Para Fase 2 se adaptarán `app/interfaces/telegram.py`, `run_telegram.py`,
`app/security/confirmation.py`, `app/core/config.py`, `pyproject.toml`,
`.env.example`, README y pruebas Telegram existentes.

## Decisión requerida

La auditoría concluye aquí por el contrato del encargo. Se requiere aprobación
explícita antes de implementar Fase 1 (ToolProvider + cliente MCP). Recomiendo
aprobar primero el hardening de allowlist/redacción como parte de Fase 1.
