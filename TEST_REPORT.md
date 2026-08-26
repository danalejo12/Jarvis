# TEST REPORT — Phase 1 (Foundation)

## Entorno de ejecución

| | |
|---|---|
| Python | 3.11.15 |
| pytest | 9.1.1 (`asyncio_mode=auto`) |
| Sistema | Linux (contenedor de verificación) |
| Repositorio | copia exacta de `C:\Users\velas\JARVIS` @ `d519812` + cambios locales |

**Por qué Linux y no Windows.** El entorno donde se ejecutó esta auditoría no
tiene acceso al intérprete de Windows del proyecto. Se reprodujo el repo en un
Python 3.11 idéntico al que exige `pyproject.toml` y se instalaron las
dependencias multiplataforma.

13 archivos de test **no pueden ejecutarse fuera de Windows** por dependencias
de plataforma (`winreg`, `pygetwindow`, `pyttsx3`, `pywebview`, `pystray`,
`faster-whisper`, PortAudio) y quedan excluidos de esta corrida:

```
test_autostart.py       test_hotkey.py         test_main_launcher.py
test_push_to_talk.py    test_sapi_provider.py  test_startup_service.py
test_tool_registry.py   test_tool_startup.py   test_tool_windows.py
test_tray.py            test_ui_window.py      test_voice_factory.py
test_whisper_provider.py
```

**Estos resultados son una referencia sólida, no un sustituto de correr
`pytest` en tu máquina.** Antes de dar la Fase 1 por cerrada, ejecutá en
Windows:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

---

## Resultados

### Línea base — ANTES de cualquier cambio

```
629 passed, 15 failed          (644 tests recolectados)
```

### DESPUÉS de la Fase 1

```
749 passed, 15 failed          (764 tests recolectados)
```

| | Antes | Después | Δ |
|---|---:|---:|---:|
| Tests que pasan | 629 | 749 | **+120** |
| Tests que fallan | 15 | 15 | **0** |
| **Regresiones** | — | — | **0** |

Los 15 fallos son **exactamente los mismos** antes y después, uno por uno.
Ningún test que pasaba dejó de pasar.

---

## Tests agregados en la Fase 1 (120)

| Archivo | Tests | Qué verifica |
|---|---:|---|
| `test_knowledge_schema.py` | 26 | Cotas de confianza, techo por confiabilidad de fuente, inmutabilidad, `key` normalizada, staleness, roundtrip, resolución de conflictos |
| `test_knowledge_store.py` | 24 | Upsert idempotente, búsqueda, detección de conflictos, relaciones idempotentes, BFS de vecindad con ciclos |
| `test_memory_engine.py` | 22 | Fusión de carriles, deduplicación, ranking por confianza, expansión de grafo, citación, escritura con conflicto |
| `test_project_memory.py` | 18 | Alta idempotente, contexto por proyecto, aislamiento entre proyectos, bloque de prompt, vault best-effort |
| `test_evidence_validator.py` | 17 | Que el módulo importe (regresión del `ImportError`), rechazo sin evidencia, precedencia de la evidencia registrada |
| `test_migrations.py` | 7 | Versiones consecutivas, ninguna migración destructiva, adopción de bases preexistentes, no-op al reaplicar |
| `test_memory_factory.py` | 6 | Defaults de `Settings`, creación de la base, degradación sin `sentence-transformers` |
| **Total** | **120** | |

---

## Los 15 fallos preexistentes

### Artefactos del entorno Linux — 13 (esperado que pasen en Windows)

| Test | Causa |
|---|---|
| `test_tool_terminal.py` (4) | `FileNotFoundError: 'powershell'` |
| `test_tool_router.py` (2) | Igual: usan `RunCommandTool` real |
| `test_tool_apps.py` (2) | `os.startfile` no existe fuera de Windows |
| `test_edge_tts_provider.py` (2) | Reproducción de audio sin dispositivo |
| `test_tool_system.py` (1) | Métricas de `psutil` específicas de Windows |
| `test_single_instance.py` (1) | Reuso de puerto (`SO_REUSEADDR` difiere) |
| `test_error_analyzer.py` (1) | El test espera que `import jwt` falle; `PyJWT` está instalado como dependencia transitiva en este entorno |

### Fallos reales, independientes de la plataforma — 2

**`test_headroom_compression.py::TestCompressContext` (2 tests)**

```python
with patch("app.ai.headroom_compression._headroom_compress", ...):
# AttributeError: el módulo no tiene el atributo '_headroom_compress'
```

`app/ai/headroom_compression.py` solo define `_headroom_compress` **si el
paquete `headroom` está instalado**:

```python
try:
    from headroom import compress as _headroom_compress
except ImportError:
    _HEADROOM_AVAILABLE = False      # el nombre nunca queda definido
```

`headroom` **no figura en las dependencias de `pyproject.toml`**, así que estos
dos tests fallan en cualquier máquina donde no se haya instalado a mano — la
tuya incluida, salvo que lo hayas hecho. Además, `HEADROOM_ENABLED=true` es el
default en `.env.example`: hoy la compresión de contexto es probablemente un
no-op silencioso en producción.

**Esto es previo a la Fase 1 y no se tocó** — arreglarlo requiere decidir si
`headroom` pasa a ser dependencia declarada o si el flag debe apagarse por
defecto. Es tu decisión, no mía.

---

## Verificación adicional del cableado de `main.py`

`main.py` no se puede importar fuera de Windows (`winreg`). La integración se
verificó con los módulos de plataforma stubbeados, comprobando el
comportamiento observable:

```
1. Sin memoria         -> system prompt BYTE POR BYTE idéntico al anterior   OK
2. Sin ACTIVE_PROJECT  -> sin bloque de proyecto                             OK
3. Proyecto inexistente-> sin bloque inventado (no se alucina contexto)      OK
4. Proyecto con datos  -> bloque inyectado, prompt base intacto              OK
5. Usuario + proyecto  -> ambos contextos coexisten                          OK
```

---

## Cómo reproducir

```powershell
cd C:\Users\velas\JARVIS
.\.venv\Scripts\python.exe -m pytest -q                          # suite completa
.\.venv\Scripts\python.exe -m pytest -q tests/test_knowledge_schema.py `
    tests/test_knowledge_store.py tests/test_memory_engine.py `
    tests/test_project_memory.py tests/test_migrations.py `
    tests/test_memory_factory.py tests/test_evidence_validator.py   # solo Fase 1
```

Se espera en Windows: los 120 tests de la Fase 1 en verde, y la suite completa
sin regresiones respecto de tu propia línea base.
