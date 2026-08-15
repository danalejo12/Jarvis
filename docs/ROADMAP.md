# JARVIS — Roadmap

Cada fase se desarrolla siguiendo: **Analizar → Diseñar → Implementar → Testear
→ Corregir → Documentar → Verificar**. No se avanza a la siguiente fase si la
actual no pasa sus pruebas.

| Fase | Nombre | Entregable | Estado |
|------|--------|------------|--------|
| 1 | Foundation | Estructura, config, logging, SQLite, interfaces, tests | ✅ En curso (esta entrega) |
| 2 | Cerebro | `LLMProvider` (Anthropic), `JarvisCore`, contexto, tool calling | ⏳ Pendiente |
| 3 | Voz | STT local, TTS, push-to-talk | ⏳ Pendiente |
| 4 | Herramientas | Tools de Windows: apps, ventanas, archivos, terminal, sistema | ⏳ Pendiente |
| 5 | Seguridad | `PermissionManager`, niveles de riesgo 0-4, confirmaciones, auditoría | ⏳ Pendiente |
| 6 | Memoria (Obsidian) | Lectura/escritura de notas, búsqueda, memoria inteligente | ⏳ Pendiente |
| 7 | Interfaz | Dashboard, estados (IDLE/LISTENING/...), configuración visual | ⏳ Pendiente |
| 8 | Automatización | `AutomationEngine` (trigger → condition → action) | ⏳ Pendiente |
| 9 | Agentes especializados | CodingAgent, ResearchAgent, FileAgent, SystemAgent, ... | ⏳ Pendiente |
| 10 | Visión | Screenshots, OCR, análisis de pantalla | ⏳ Pendiente |
| 11 | Offline | Modelos locales, modo degradado | ⏳ Pendiente |
| 12 | Integración móvil | Cliente remoto sobre la API del orquestador | ⏳ Pendiente |

## Fase 1 — Foundation (alcance de esta entrega)

**Objetivo**: base técnica sólida sobre la que construir todo lo demás. Sin
IA, sin voz, sin tools reales todavía — solo la infraestructura.

Incluye:
- Estructura de carpetas (`app/`, `tests/`, `docs/`, `data/`, `logs/`).
- Configuración tipada vía `.env` (`app/core/config.py`).
- Logging estructurado a consola + archivo (`app/core/logging_setup.py`).
- Base de datos SQLite con esquema inicial (`app/database/db.py`):
  `audit_log`, `conversations`.
- Interfaces abstractas para las fases futuras (`app/interfaces/`):
  `LLMProvider`, `SpeechToTextProvider`, `TextToSpeechProvider`,
  `VisionProvider`, `Tool`.
- `main.py`: arranque que carga config, inicializa logging y DB, e imprime un
  resumen de estado — sin lógica de negocio todavía.
- Suite de tests con `pytest` que cubre config, logging y DB.
- Vault de Obsidian (`JARVIS_VAULT/`) con la estructura de carpetas y una nota
  inicial en `Sistema/` documentando el estado del proyecto (memoria real
  aún no está conectada — eso es Fase 6).
- Git inicializado con commit inicial.

**No incluido en Fase 1** (llega en fases posteriores): conexión a un LLM real,
tool calling, control del sistema, voz, permisos/auditoría activa, UI gráfica.

## Criterios de salida de Fase 1

- [ ] `pytest` pasa sin errores.
- [ ] `python main.py` se ejecuta sin errores y muestra estado del sistema.
- [ ] `data/jarvis.db` se crea automáticamente con el esquema esperado.
- [ ] `.env.example` documenta todas las variables necesarias para fases
      futuras, aunque aún no se usen todas.
- [ ] Git inicializado, `.gitignore` correcto (no se versiona `.env`, `data/`,
      `logs/`).

Solo cuando estos criterios estén verificados se debe empezar la Fase 2.
