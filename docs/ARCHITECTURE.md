# JARVIS — Arquitectura

## 1. Visión general

JARVIS es un agente de IA personal para Windows compuesto por sistemas independientes
que se comunican a través de interfaces bien definidas. Ningún sistema conoce los
detalles internos de otro: solo conoce el contrato (interfaz) que expone.

```text
                    ┌─────────────────────┐
                    │       JARVIS        │
                    │   ORCHESTRATOR      │
                    └──────────┬──────────┘
                               │
        ┌──────────────┬───────┼────────┬──────────────┐
        ↓              ↓       ↓        ↓              ↓
     CEREBRO        MEMORIA   VOZ    INTERFAZ        TOOLS
    (LLMProvider)  (Obsidian) (STT/TTS) (UI)   (Computer Control)
```

El `Orchestrator` es el único componente que conoce a todos los demás. Cada
subsistema (cerebro, memoria, voz, tools) se expone al orquestador mediante una
interfaz abstracta (`app/interfaces/`), de forma que la implementación concreta
(Claude, Obsidian, Windows SAPI, etc.) se pueda sustituir por configuración sin
tocar el resto del sistema.

## 2. Principio de diseño

**Dependency Inversion**: `app/core` y `app/interfaces` no importan ninguna
librería de un proveedor concreto (Anthropic SDK, Whisper, pyttsx3, etc.). Esas
dependencias solo existirán dentro de implementaciones futuras en
`app/ai/providers/`, `app/voice/stt/`, `app/voice/tts/`, que se añadirán en fases
posteriores.

## 3. Estructura del proyecto (estado tras Fase 1)

```text
JARVIS/
│
├── app/
│   ├── core/
│   │   ├── config.py           Configuración tipada (dataclass + .env)
│   │   └── logging_setup.py    Logging estructurado (consola + archivo)
│   │
│   ├── database/
│   │   └── db.py               Conexión SQLite + inicialización de esquema
│   │
│   ├── interfaces/             Contratos abstractos para fases futuras
│   │   ├── llm_provider.py     LLMProvider (Fase 2)
│   │   ├── stt_provider.py     SpeechToTextProvider (Fase 3)
│   │   ├── tts_provider.py     TextToSpeechProvider (Fase 3)
│   │   ├── vision_provider.py  VisionProvider (Fase 10)
│   │   └── tool.py             Tool / ToolResult (Fase 4)
│   │
│   └── ui/                     Reservado para Fase 7
│
├── tests/                      pytest
├── docs/
│   ├── ARCHITECTURE.md
│   └── ROADMAP.md
├── scripts/
├── data/                       jarvis.db (SQLite, ignorado por git)
├── logs/                       jarvis.log (ignorado por git)
├── JARVIS_VAULT/               Vault de Obsidian (memoria, Fase 6)
├── .env.example
├── .gitignore
├── pyproject.toml
├── README.md
└── main.py
```

Carpetas como `app/ai/`, `app/memory/`, `app/voice/`, `app/tools/`,
`app/security/` de la propuesta original se crearán en las fases donde se
implementen (Fase 2, 6, 3, 4, 5 respectivamente) para evitar carpetas vacías sin
código real (regla 31: no generar código/estructura innecesaria).

## 4. Componentes de la Fase 1

### 4.1 Configuración (`app/core/config.py`)
- `Settings`: `dataclass` inmutable (`frozen=True`) con todos los valores de
  configuración tipados (proveedor LLM, ruta del vault, wake word, etc.).
- `load_settings()`: lee variables de entorno (via `.env` con `python-dotenv`),
  aplica valores por defecto seguros y devuelve un `Settings`.
- Nunca se registran secretos (API keys) en logs.

### 4.2 Logging (`app/core/logging_setup.py`)
- Logging estructurado: consola (nivel INFO+) y archivo rotativo en
  `logs/jarvis.log` (nivel DEBUG+).
- Formato: `timestamp | nivel | módulo | mensaje`.

### 4.3 Base de datos (`app/database/db.py`)
- SQLite en `data/jarvis.db`.
- Esquema inicial:
  - `audit_log`: registro de auditoría (regla 12) — timestamp, acción,
    herramienta, riesgo, resultado, autorización. Nunca contiene secretos.
  - `conversations`: historial mínimo de conversación (id, rol, contenido,
    timestamp) — base para la memoria temporal de Fase 2/4.
- `init_db()` crea el esquema si no existe (idempotente).

### 4.4 Interfaces (`app/interfaces/`)
Contratos que las fases futuras implementarán. En Fase 1 son solo definiciones
abstractas (`ABC`) sin lógica, para fijar el contrato desde el principio:

- `LLMProvider.generate(messages, tools) -> LLMResponse`
- `SpeechToTextProvider.listen() -> str`
- `TextToSpeechProvider.speak(text: str) -> None`
- `VisionProvider.capture_screen() -> bytes`
- `Tool.execute(**kwargs) -> ToolResult` (con `name`, `description`,
  `risk_level`)

### 4.5 Entry point (`main.py`)
- Carga configuración, inicializa logging y base de datos, imprime un resumen
  de estado. No hay todavía cerebro, voz ni tools conectados (eso es Fase 2+).

## 5. Seguridad (diseño, no implementación en Fase 1)

El `PermissionManager` y el sistema de auditoría (reglas 11-12) se implementan
en Fase 5, pero la tabla `audit_log` se crea desde Fase 1 para no requerir
migraciones posteriores. Los niveles de riesgo (0-4) quedan documentados aquí
y se codificarán como `IntEnum` en `app/security/permissions.py` en Fase 5.

## 6. Multi-proveedor LLM

`LLMProvider` (Fase 2) será una interfaz única implementada por
`AnthropicProvider`, `OpenAIProvider`, etc. El orquestador selecciona la
implementación en tiempo de arranque según `Settings.llm_provider`, nunca por
imports condicionales dispersos en el código.

## 7. Preparación para múltiples dispositivos (Fase 12)

El `Orchestrator` no asume una única interfaz de entrada/salida. `app/ui/`
seguirá un patrón cliente-servidor interno (el orquestador expone una API
local) de forma que un futuro cliente móvil pueda conectarse como un cliente
más, sin cambios en el núcleo. No se implementa en esta fase; se documenta
para no cerrar puertas arquitectónicas.
