# TEST REPORT — Phase 2 (Second Brain)

## Entorno

| | |
|---|---|
| Python | 3.11.15 (mismo que exige `pyproject.toml`) |
| pytest | 9.1.1 · `asyncio_mode=auto` |
| Sistema | Linux (contenedor de verificación) |
| Excluidos | 13 archivos Windows-only (`winreg`, `pygetwindow`, `pyttsx3`, `pywebview`, `pystray`, `faster-whisper`, PortAudio) |

**Sigue faltando tu corrida en Windows.** El comando está al final.

---

## Resultados

| Momento | Pasan | Fallan | Δ pasan |
|---|---:|---:|---:|
| Línea base (antes de todo) | 629 | 15 | — |
| Después de Phase 1 | 749 | 15 | +120 |
| **Después de Phase 2** | **981** | **15** | **+232** |

**Total agregado en las dos fases: +352 tests. Regresiones: 0.**

Los 15 fallos son, uno por uno, exactamente los mismos de la línea base: 13
artefactos de correr en Linux y 2 reales y preexistentes (`headroom`, ver
`TEST_REPORT.md` de la Phase 1).

---

## Tests agregados en Phase 2 (232)

| Archivo | Tests | Qué verifica |
|---|---:|---|
| `test_extraction.py` | 40 | Léxico, no-invención de entidades, patrones de relación, coordinaciones, corte de oración, techo de confianza del LLM, JSON roto |
| `test_rag.py` | 33 | Ponderación por fuente y carril, diversidad por documento, deduplicación, prompt sin evidencia, CitationManager |
| `test_ingestion.py` | 31 | Idempotencia por huella, aislamiento de errores, fragmentos obsoletos, vectores desalineados, eventos, carpetas excluidas |
| `test_knowledge_tools.py` | 27 | Niveles de riesgo, allow-list de archivos, lote 100% fallido, evidencia citada, panorama del grafo |
| `test_parsers.py` | 24 | 5 formatos nativos, encoding no-UTF8, frontmatter, dependencias opcionales ausentes |
| `test_vector_store.py` | 23 | Roundtrip de vectores, coseno, umbral, dimensiones incompatibles, borrado acotado |
| `test_chunking.py` | 18 | Límite duro, no partir palabras, no cruzar secciones, solapamiento, offsets |
| `test_knowledge_documents.py` | 17 | Huellas, validaciones, inmutabilidad, citas |
| `test_embeddings.py` | 15 | Fallo ruidoso sin proveedor, carga perezosa, no reintentar, factory |
| `test_migrations.py` | +4 | Migración 3 (documentos y fragmentos) |
| **Total** | **232** | |

Más `tests/knowledge_doubles.py`: dobles de prueba (embedding determinista,
proveedor que falla, proveedor que desalinea). Viven en `tests/` y **no** en
`app/` a propósito — un embedding falso en producción daría resultados
plausibles y equivocados sin fallar nunca.

---

## Dos bugs reales que encontraron los tests

### 1. El patrón de relación se comía la oración siguiente

`test_no_cruza_el_fin_de_oracion` falló al escribirlo. En:

```
JARVIS usa Python. InterSoft usa Django.
```

el objeto codicioso `[\w .#+-]{2,40}` consumía `"Python. InterSoft usa Django."`
entero, así que:

- se creaba la relación falsa `JARVIS --uses--> InterSoft`, y
- como `finditer` no solapa, `InterSoft --uses--> Django` **no se detectaba nunca**.

Corregido con un *tempered greedy token* —`(?:(?!\.\s)[\w .#+-]){2,40}`— que
avanza carácter a carácter pero nunca sobre un fin de oración, conservando el
punto interno de `Next.js` y `Node.js`. Los 9 patrones se corrigieron igual.

### 2. El objeto al final de la frase nunca coincidía

`"InterSoft depende de PostgreSQL."` no producía relación: el token llegaba
como `"PostgreSQL."` con el punto pegado y no coincidía con el léxico.
Afectaba a **toda** relación cuyo objeto cerrara la oración — es decir, a la
mayoría. Corregido recortando puntuación solo en los extremos del token.

Ninguno de los dos se habría visto sin un test que exigiera el caso concreto.

---

## Verificación end-to-end

Flujo completo sobre 3 documentos reales (Markdown y JSON), con búsqueda
vectorial activa:

```
INGESTIÓN
  ✓ Arquitectura de JARVIS: 3 fragmentos (3 con vector), 6 entidades, 2 relaciones
  ✓ config:                 1 fragmento  (1 con vector), 1 entidad,   0 relaciones
  ✓ InterSoft:              1 fragmento  (1 con vector), 3 entidades, 2 relaciones

GRAFO
  project     → ['InterSoft', 'JARVIS']
  technology  → ['PostgreSQL', 'Django', 'Neo4j', 'SQLite', 'Python']
  decision    → ['Se decidió usar SQLite en vez de Neo4j…']
  Vecinos de JARVIS: ['Arquitectura de JARVIS', 'Python', 'SQLite']

RAG
  Q: «¿qué pasa con las tools de riesgo alto?»
     → arquitectura.md › Seguridad (document, confianza 90%)

¿DE DÓNDE SACASTE ESO?
  1. intersoft.md › InterSoft (document, confianza 90%)
     «InterSoft está construido con Django y PostgreSQL…»
     vía keyword_chunk · pertinencia 0.58
  Confianza global: 90%
```

Y el cableado en el registro real:

```
tools sin knowledge: 22
tools con knowledge: 26 → consultar_memoria, explorar_grafo,
                          ingerir_documento, ver_fuentes
```

---

## Cómo reproducir en Windows

```powershell
cd C:\Users\velas\JARVIS
.\.venv\Scripts\python.exe -m pytest -q

# Solo Phase 2
.\.venv\Scripts\python.exe -m pytest -q tests/test_parsers.py tests/test_chunking.py `
    tests/test_embeddings.py tests/test_vector_store.py tests/test_extraction.py `
    tests/test_ingestion.py tests/test_rag.py tests/test_knowledge_tools.py `
    tests/test_knowledge_documents.py
```

Opcional, para habilitar todo:

```powershell
.\.venv\Scripts\pip.exe install -e ".[knowledge]"    # PDF, DOCX, XLSX
.\.venv\Scripts\pip.exe install -e ".[semantic]"     # embeddings locales
```
