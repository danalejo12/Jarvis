# JARVIS

Agente de IA personal para Windows: cerebro (LLM), memoria (Obsidian), voz
(STT/TTS), interfaz y control del computador, orquestados como sistemas
independientes conectados por interfaces bien definidas.

Ver [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) para el diseño completo y
[docs/ROADMAP.md](docs/ROADMAP.md) para el plan de fases.

## Estado actual: Fase 1 — Foundation

Esta entrega solo incluye la base técnica: configuración, logging, base de
datos y las interfaces abstractas que las fases futuras implementarán. Todavía
no hay conexión a un LLM, ni voz, ni control real del sistema.

## Requisitos

- Python 3.11+ (probado con 3.14)
- Windows 10/11

## Instalación

```powershell
python -m venv .venv
.venv\Scripts\pip install -e ".[dev]"
copy .env.example .env
```

Edita `.env` con tus valores (opcional en Fase 1; los valores por defecto
funcionan sin configurar nada).

## Uso

```powershell
.venv\Scripts\python main.py
```

## Tests

```powershell
.venv\Scripts\python -m pytest -v
```

## Memoria (Obsidian)

La carpeta `JARVIS_VAULT/` es un vault de Obsidian normal. Ábrela desde
Obsidian ("Open folder as vault") para navegar la memoria de JARVIS. En Fase 1
solo contiene la estructura de carpetas y una nota de estado en `Sistema/`; la
lectura/escritura automática desde JARVIS llega en la Fase 6.
