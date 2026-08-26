# IMPLEMENTATION REPORT — Phase 2: Second Brain

**Alcance:** ingestión de documentos, chunking, embeddings, vector store,
extracción de entidades y relaciones, Knowledge Graph poblado, RAG con
reranking y respuestas con fuentes.

**Resultado:** 9 módulos nuevos, 5 archivos modificados, 4 tools nuevas,
232 tests nuevos, 0 regresiones.

---

## 1. El pipeline, de punta a punta

```
Archivo o carpeta
   ↓  ParserRegistry        md · txt · json · csv · código │ pdf · docx · xlsx
   ↓  Chunker               respeta secciones, no parte palabras, solapa
   ↓  EmbeddingProvider     local y opcional — sin él, sigue sin vectores
   ↓  VectorStore           SQLite + BLOB float32
   ↓  RuleBasedExtractor    léxico curado + patrones de relación
   ↓  KnowledgeStore        nodos y aristas con procedencia y confianza
                                        ↓
Consulta ──→ Retriever ──→ 4 carriles ──→ reranking ──→ diversidad ──→ EvidenceSet
                           vector             ↓
                           palabra clave   CitationManager  ← "¿de dónde sacaste eso?"
                           grafo
                           vault
```

---

## 2. Qué cambió

### Módulos nuevos (9)

| Archivo | Propósito |
|---|---|
| `app/knowledge/documents.py` | `SourceDocument`, `DocumentChunk`, `DocumentSection`, huellas SHA-256 |
| `app/knowledge/parsers.py` | 8 parsers + registro; dependencias opcionales con error accionable |
| `app/knowledge/chunking.py` | Fragmentación estructural con solapamiento |
| `app/knowledge/embeddings.py` | `EmbeddingProvider`, local (sentence-transformers) y null honesto |
| `app/knowledge/vectors.py` | Documentos, fragmentos y vectores sobre SQLite; coseno con NumPy |
| `app/knowledge/extraction.py` | Extractor por reglas + adaptador LLM |
| `app/knowledge/ingestion.py` | Pipeline completo, idempotente y tolerante a fallos |
| `app/knowledge/rag.py` | Retriever híbrido, reranking, `EvidenceSet`, `CitationManager` |
| `app/knowledge/services.py` | Ensamblado único de toda la capa |
| `app/tools/knowledge.py` | Las 4 tools |

### Modificados (5)

| Archivo | Cambio | Riesgo |
|---|---|---|
| `app/database/migrations.py` | Migración 3: `knowledge_documents`, `knowledge_chunks` | Ninguno — aditiva, `IF NOT EXISTS` |
| `app/knowledge/schema.py` | `Provenance` valida y normaliza su `type` | Ninguno — antes un tipo inválido pasaba y reventaba al citar |
| `app/tools/registry.py` | Parámetro opcional `knowledge=None` | Ninguno — sin él el registro queda idéntico |
| `main.py` | Arma `KnowledgeServices` una vez; el prompt base instruye a usar la memoria | Bajo — sin documentos ingeridos el comportamiento no cambia |
| `pyproject.toml` / `.env.example` | Extras `[knowledge]` y `[semantic]` documentados | Ninguno |

**Ningún archivo borrado. Ninguna firma pública rota.**

---

## 3. Las 4 tools

| Tool | Riesgo | Para qué |
|---|---|---|
| `ingerir_documento` | `MEDIUM` | Indexa un archivo o carpeta. Pasa por `FileAccessPolicy` |
| `consultar_memoria` | `SAFE` | Busca y devuelve pasajes **con sus fuentes** |
| `explorar_grafo` | `SAFE` | Relaciones de una entidad, o panorama general |
| `ver_fuentes` | `SAFE` | "¿De dónde sacaste eso?" con la evidencia real |

Registradas en `build_tool_registry()`, así que heredan permisos,
confirmación, timeout, auditoría y eventos del `ToolRouter` que ya existía.
**No hay una vía paralela para llegar al conocimiento.**

`ingerir_documento` usa la **misma** `FileAccessPolicy` que las tools de
archivos: indexar es leer, y leer fuera de los directorios permitidos sigue
prohibido aunque el destino sea la memoria. Verificado con un test que
intenta ingerir `/etc/passwd`.

---

## 4. Decisiones de diseño

### Nada se inventa cuando falta una dependencia

Es la regla que más forma le dio al código.

- **Sin `sentence-transformers`:** `NullEmbeddingProvider` declara
  `available = False` y **lanza** si alguien insiste. No devuelve ceros. Un
  vector de relleno no falla ruidosamente: se guarda, se recupera, se cita, y
  produce resultados plausibles y equivocados para siempre.
- **Sin `pypdf`/`python-docx`/`openpyxl`:** `MissingDependencyError` con el
  comando exacto. Nunca un documento vacío haciendo de cuenta que se pudo leer.
- **PDF escaneado:** falla diciendo que necesita OCR, en vez de indexar cero
  texto como si el PDF no tuviera contenido.

En los tres casos el sistema **sigue funcionando**, degradado y diciéndolo:
`consultar_memoria` avisa "búsqueda vectorial no disponible" y
`explorar_grafo` lo reporta en el panorama.

### Devolver cero evidencia es un resultado válido

Un recuperador que siempre devuelve `top_k` obliga al modelo a citar lo menos
malo que había, y eso se lee igual de convincente que una cita buena. Por eso:

- umbral mínimo de similitud (`min_score`), y
- `EvidenceSet.format_for_llm()` sin evidencia devuelve una instrucción
  explícita: *"No hay información en la memoria… decí que no proviene de la
  memoria del usuario"*.

### El reranking pondera la fuente, no solo la coincidencia

```python
score = pertinencia × peso_del_carril × confiabilidad_de_la_fuente × confianza
```

Un match perfecto en un foro no le gana a uno bueno en documentación oficial.
Y ningún documento aporta más de 3 evidencias: sin ese tope, un documento
largo y pertinente ocupa las cinco posiciones y se pierde cualquier otra
fuente — incluida la que lo contradice.

### El extractor prefiere no encontrar antes que inventar

Léxico **curado** de ~120 tecnologías en vez de heurística de mayúsculas. Un
extractor optimista llena el grafo de `Sin`, `Para`, `Nota`, y limpiar un
grafo contaminado es mucho más caro que perderse una entidad. Además, ambos
extremos de una relación tienen que ser entidades reconocidas: sin eso,
*"el sistema usa mucha memoria"* crea un nodo `el sistema` y otro
`mucha memoria`.

### Idempotencia por contenido, no por fecha

Se compara la huella SHA-256 del texto, no el `mtime` —que miente cada vez
que un editor toca el archivo—. Reingerir una carpeta sin cambios no
recalcula ni un embedding, que es la parte cara.

### Un archivo roto no cancela el lote

Ingerir 200 archivos donde el 43 es un PDF escaneado termina con 199
ingeridos y un error reportado. `ingest_file` **nunca lanza**: devuelve el
error en el resultado. Pero un lote donde falla **todo** se reporta como
fallo, no como éxito parcial — decir "listo" ahí sería justo el reporte sin
respaldo que el proyecto prohíbe.

### SQLite para los vectores

Producto punto con NumPy sobre miles a decenas de miles de fragmentos tarda
milisegundos. Un servicio vectorial aparte habría que instalarlo, arrancarlo
y mantenerlo para un problema que todavía no existe. `VectorStore` es la
única clase que cambiaría si algún día existe.

### Los fragmentos obsoletos se borran

Único borrado de datos de toda la capa, y es necesario: si un documento se
acorta, sus fragmentos viejos describen texto que el usuario ya borró, y el
RAG los citaría igual. El alcance está acotado a ese `document_id`.

---

## 5. Cómo se usa

Por voz o chat, sin tocar código:

```
"JARVIS, ingerí la carpeta de documentación del proyecto."
"¿Qué decidí sobre la base de datos?"
"¿De dónde sacaste eso?"
"Mostrame las conexiones de InterSoft."
```

Desde Python:

```python
from app.knowledge.services import build_knowledge_services

k = build_knowledge_services(settings, vault)

k.pipeline.ingest_directory(Path("./docs"))

conjunto = k.retriever.retrieve("¿qué base de datos usa InterSoft?", top_k=5)
print(conjunto.format_for_llm())     # bloque de evidencia numerado
print(conjunto.citations())          # ['intersoft.md › InterSoft (document, confianza 90%)']
print(conjunto.confidence)           # 0.9
```

Para habilitarlo todo:

```powershell
pip install -e ".[knowledge]"   # PDF, DOCX, XLSX
pip install -e ".[semantic]"    # embeddings locales
# .env → MEMORY_SEMANTIC_ENABLED=true
```

---

## 6. Limitaciones conocidas

| # | Limitación | Nota |
|---|---|---|
| L1 | **El RAG se invoca por tool, no automáticamente en cada turno.** El prompt instruye a usar `consultar_memoria`, pero el modelo decide | Es lo correcto por ahora: recuperar en *cada* mensaje gasta contexto en saludos. Un gate por clasificación de intención iría en una fase posterior |
| L2 | **La extracción por LLM está implementada pero no cableada.** `LLMEntityExtractor` existe y está testeado; el pipeline usa el de reglas | Cablearlo requiere decidir presupuesto de costo por ingestión — tu decisión |
| L3 | **Sin OCR.** Un PDF escaneado falla diciendo que lo necesita | Fase propia si te interesa |
| L4 | **La detección de conflictos sigue siendo por igualdad de texto.** No detecta contradicciones semánticas | Heredado de Phase 1 |
| L5 | **Sin reindexado automático al cambiar de modelo de embeddings.** Los vectores de otra dimensión se ignoran y se avisa en el log | Falta una tool `reindexar` |
| L6 | **El léxico de tecnologías es fijo en código.** Ampliarlo es una línea, pero no se aprende solo | Deliberado: ver §4 |
| L7 | **Sin cadena de hashes en Evidence.** SHA-256/HMAC/`previous_hash` siguen sin existir | Pendiente desde la auditoría |

---

## 7. Definition of Done — Phase 2

| Criterio | Estado | Evidencia |
|---|---|---|
| implemented | ✅ | 9 módulos, 4 tools |
| integrated | ✅ | Registradas en el registry real; `main.py` cableado; verificado 22 → 26 tools |
| tested | ✅ | 232 tests nuevos, todos verdes |
| verified | ⚠️ | Verificado en Python 3.11 (Linux) + demo end-to-end. **Falta tu corrida en Windows** |
| documented | ✅ | Este reporte + docstrings con el porqué |
| observable | ✅ | Eventos `knowledge.document_ingested` / `knowledge.ingestion_failed`; `services.status()` |
| secure | ✅ | Misma `FileAccessPolicy`; riesgos declarados; sin red |

---

## 8. Estado acumulado

| | Baseline | Phase 1 | Phase 2 |
|---|---:|---:|---:|
| Tests que pasan | 629 | 749 | **981** |
| Regresiones | — | 0 | **0** |
| Módulos nuevos | — | 7 | **+9** |
| Tools | 22 | 22 | **26** |
| Migraciones | 0 | 2 | **3** |

De la especificación 5.0, con las dos fases cerradas:

| § | Capacidad | Antes | Ahora |
|---|---|---|---|
| 5 | Memory layers | PARTIAL | **EXISTING** |
| 6 | Ingestión de documentos | MISSING | **EXISTING** |
| 7 | Knowledge Graph | MISSING | **EXISTING** |
| 9 | RAG | MISSING | **EXISTING** |
| 10 | Respuestas con fuentes | MISSING | **EXISTING** |
| 23 | Project Memory | MISSING | **EXISTING** |
| 24 | Confianza y conflictos | MISSING | **EXISTING** |
| 28 | Offline-first | PARTIAL | **EXISTING** (embeddings locales) |

Falta para el resto de la spec: Knowledge Galaxy (3), Web Research (4),
Voice/barge-in (5), Personality (6), Computer Control (7), Codebase
Intelligence (8), Proactive (9).

---

## 9. Sigue pendiente, y es tuyo

**Los 121 archivos sin commitear siguen sin commitear** — ahora con toda la
Phase 2 encima.

```powershell
cd C:\Users\velas\JARVIS
git checkout -b feature/second-brain
git add -A
git commit -m "feat(knowledge): Second Brain — ingestión, grafo, RAG con fuentes"
```

Y correr `pytest` en Windows para tener tu número real.

**Siguiente fase natural:** la 3 (Knowledge Galaxy) ya tiene datos reales que
mostrar — el grafo existe y está poblado. La 4 (Web Research) es la otra
candidata: `SourceType` ya tiene la jerarquía de confiabilidad web
(`WEB_OFFICIAL_DOCS` > `WEB_PRIMARY` > … > `WEB_SOCIAL`) definida y usada por
el reranking, esperando que alguien traiga páginas.
