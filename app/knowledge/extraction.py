"""Extracción de entidades y relaciones.

Lo que convierte una pila de fragmentos en un grafo. Sin esto, el Second
Brain es un buscador; con esto puede responder "¿qué depende de UserService?"
o "mostrame todo lo relacionado con JARVIS".

Dos implementaciones, con roles distintos y deliberados:

- **`RuleBasedExtractor`** — determinista, sin red, sin costo, testeable
  línea por línea. Reconoce un léxico curado de tecnologías y un conjunto de
  patrones de relación en español e inglés. Es el que corre siempre.
- **`LLMEntityExtractor`** — adaptador sobre el `LLMProvider` que el
  proyecto ya tiene. Encuentra lo que las reglas no ven, a cambio de costo,
  latencia y no determinismo. Opcional y explícito.

**Toda entidad extraída lleva el fragmento de texto que la justifica**
(`evidence`). Una entidad sin evidencia no se puede auditar, y el grafo
entero se apoya en poder decir de dónde salió cada nodo.
"""

from __future__ import annotations

import json
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field

from app.core.logging_setup import get_logger
from app.knowledge.schema import EntityType, Provenance, RelationType

log = get_logger("extraction")

#: Léxico curado de tecnologías. Curado y no adivinado a propósito: un
#: extractor que "descubre" tecnologías por heurística de mayúsculas llena el
#: grafo de basura (`Sin`, `Para`, `Nota`) que después hay que limpiar a mano.
#: Ampliarlo es una línea; que invente nombres, no tiene arreglo.
TECHNOLOGY_LEXICON: tuple[str, ...] = (
    # Lenguajes
    "Python", "JavaScript", "TypeScript", "Java", "Go", "Rust", "C#", "C++",
    "Ruby", "PHP", "Kotlin", "Swift", "SQL", "Bash", "PowerShell", "HTML", "CSS",
    # Bases de datos
    "PostgreSQL", "MySQL", "MongoDB", "SQLite", "Redis", "Elasticsearch",
    "Cassandra", "MariaDB", "Neo4j", "DynamoDB", "Supabase", "Firebase",
    "ChromaDB", "Pinecone", "Qdrant", "Weaviate", "FAISS",
    # Frameworks y librerías
    "Django", "Flask", "FastAPI", "React", "Vue", "Angular", "Svelte",
    "Next.js", "Node.js", "Express", "Spring", "Laravel", "Rails",
    "TailwindCSS", "Bootstrap", "pytest", "NumPy", "pandas", "PyTorch",
    "TensorFlow", "scikit-learn", "LangChain", "Pydantic", "SQLAlchemy",
    "Alembic", "Celery", "pywebview", "PyInstaller", "sentence-transformers",
    # Infra y herramientas
    "Docker", "Kubernetes", "Terraform", "Ansible", "Nginx", "Apache",
    "Git", "GitHub", "GitLab", "Jenkins", "AWS", "Azure", "Netlify",
    "Vercel", "Cloudflare", "Linux", "Windows", "macOS", "RabbitMQ", "Kafka",
    # IA / LLM
    "OpenAI", "Anthropic", "Claude", "GPT-4", "Gemini", "Groq", "Ollama",
    "OpenRouter", "NVIDIA", "Whisper", "Mistral", "LLaMA", "Hugging Face",
    # Protocolos y formatos
    "REST", "GraphQL", "gRPC", "JWT", "OAuth", "WebSocket", "JSON", "YAML",
    "Markdown", "Obsidian", "MCP",
)

#: Patrones de relación. El grupo `sujeto` y el grupo `objeto` se resuelven
#: después contra el léxico y las entidades ya conocidas: el patrón detecta
#: la *forma* de la afirmación, no inventa los participantes.
#:
#: El objeto usa un "tempered greedy token" —`(?:(?!\.\s)[\w .#+-]){2,40}`—
#: que avanza carácter a carácter pero nunca sobre un fin de oración. Sin eso,
#: en "JARVIS usa Python. InterSoft usa Django" el primer match se tragaba la
#: frase entera: enlazaba `JARVIS` con `InterSoft` y, como `finditer` no
#: solapa, la segunda relación no se detectaba nunca. El punto se conserva
#: dentro de la clase para no romper nombres reales como `Next.js` o `Node.js`.
_RELATION_PATTERNS: tuple[tuple[re.Pattern[str], RelationType], ...] = (
    (re.compile(r"(?P<sujeto>[\w .#+-]{2,40}?)\s+(?:usa|usamos|utiliza|utilizamos|corre sobre|está (?:hecho|construido|escrito) (?:en|con))\s+(?P<objeto>(?:(?!\.\s)[\w .#+-]){2,40})", re.IGNORECASE), RelationType.USES),
    (re.compile(r"(?P<sujeto>[\w .#+-]{2,40}?)\s+(?:uses|is built (?:with|on)|is written in|runs on)\s+(?P<objeto>(?:(?!\.\s)[\w .#+-]){2,40})", re.IGNORECASE), RelationType.USES),
    (re.compile(r"(?P<sujeto>[\w .#+-]{2,40}?)\s+(?:depende de|dependen de)\s+(?P<objeto>(?:(?!\.\s)[\w .#+-]){2,40})", re.IGNORECASE), RelationType.DEPENDS_ON),
    (re.compile(r"(?P<sujeto>[\w .#+-]{2,40}?)\s+depends on\s+(?P<objeto>(?:(?!\.\s)[\w .#+-]){2,40})", re.IGNORECASE), RelationType.DEPENDS_ON),
    (re.compile(r"(?P<sujeto>[\w .#+-]{2,40}?)\s+(?:requiere|necesita|requires|needs)\s+(?P<objeto>(?:(?!\.\s)[\w .#+-]){2,40})", re.IGNORECASE), RelationType.REQUIRES),
    (re.compile(r"(?P<sujeto>[\w .#+-]{2,40}?)\s+(?:es parte de|forma parte de|is part of)\s+(?P<objeto>(?:(?!\.\s)[\w .#+-]){2,40})", re.IGNORECASE), RelationType.PART_OF),
    (re.compile(r"(?P<sujeto>[\w .#+-]{2,40}?)\s+(?:implementa|implements)\s+(?P<objeto>(?:(?!\.\s)[\w .#+-]){2,40})", re.IGNORECASE), RelationType.IMPLEMENTS),
    (re.compile(r"(?P<sujeto>[\w .#+-]{2,40}?)\s+(?:bloquea|blocks|impide)\s+(?P<objeto>(?:(?!\.\s)[\w .#+-]){2,40})", re.IGNORECASE), RelationType.BLOCKS),
    (re.compile(r"(?P<sujeto>[\w .#+-]{2,40}?)\s+(?:reemplaza a|contradice|contradicts|replaces)\s+(?P<objeto>(?:(?!\.\s)[\w .#+-]){2,40})", re.IGNORECASE), RelationType.CONTRADICTS),
)

#: Marcas de decisión. Una decisión es un tipo de nodo propio porque el
#: usuario va a preguntar "¿qué decidí sobre la memoria?" y esperar
#: decisiones, no párrafos que las mencionan de pasada.
_DECISION_MARKERS = re.compile(
    r"(?:^|[.\n])\s*((?:se decidió|decidimos|elegimos|se eligió|optamos por|vamos a usar|"
    r"la decisión (?:es|fue)|we decided|we chose|decision:)[^.\n]{5,200})",
    re.IGNORECASE,
)

_EVIDENCE_WINDOW = 160

#: Fin de oración: un punto (o salto de línea) seguido de espacio. Se usa
#: para que un patrón de relación codicioso no cruce a la oración siguiente.
_SENTENCE_BOUNDARY = re.compile(r"(?:\.\s|\n)")

#: Coordinaciones que separan varios objetos de una misma relación.
_COORDINATION = re.compile(r"\s+(?:y|e|and|o|or)\s+|,", re.IGNORECASE)

#: Tope de objetos por relación: más que esto casi siempre es un patrón que
#: se desbordó, no una afirmación con seis complementos.
_MAX_OBJECTS_PER_RELATION = 4


@dataclass(frozen=True)
class ExtractedEntity:
    """Una entidad detectada, con el texto que la justifica."""

    name: str
    entity_type: EntityType
    confidence: float
    evidence: str = ""

    @property
    def key(self) -> str:
        return f"{self.entity_type.value}:{self.name.strip().casefold()}"


@dataclass(frozen=True)
class ExtractedRelation:
    """Una relación detectada entre dos entidades, por nombre."""

    source_name: str
    target_name: str
    relation_type: RelationType
    confidence: float
    evidence: str = ""


@dataclass
class ExtractionResult:
    entities: list[ExtractedEntity] = field(default_factory=list)
    relations: list[ExtractedRelation] = field(default_factory=list)

    @property
    def is_empty(self) -> bool:
        return not self.entities and not self.relations

    def merge(self, other: "ExtractionResult") -> "ExtractionResult":
        """Une dos resultados quedándose con la versión más confiable de cada
        entidad. Es lo que permite combinar reglas y LLM sin duplicar."""
        por_clave: dict[str, ExtractedEntity] = {}
        for entidad in [*self.entities, *other.entities]:
            actual = por_clave.get(entidad.key)
            if actual is None or entidad.confidence > actual.confidence:
                por_clave[entidad.key] = entidad

        vistas: set[tuple[str, str, str]] = set()
        relaciones: list[ExtractedRelation] = []
        for relacion in [*self.relations, *other.relations]:
            clave = (
                relacion.source_name.casefold(),
                relacion.target_name.casefold(),
                relacion.relation_type.value,
            )
            if clave not in vistas:
                vistas.add(clave)
                relaciones.append(relacion)

        return ExtractionResult(entities=list(por_clave.values()), relations=relaciones)


class EntityExtractor(ABC):
    """Contrato de un extractor."""

    @abstractmethod
    def extract(self, text: str, provenance: Provenance) -> ExtractionResult: ...


class RuleBasedExtractor(EntityExtractor):
    """Extractor determinista por léxico y patrones.

    Prefiere no encontrar algo antes que inventarlo: solo emite entidades que
    están en el léxico o que aparecen a ambos lados de un patrón de relación
    explícito. Un extractor optimista contamina el grafo, y limpiar un grafo
    contaminado es mucho más caro que perderse una entidad.
    """

    def __init__(
        self,
        lexicon: tuple[str, ...] = TECHNOLOGY_LEXICON,
        extra_entities: dict[str, EntityType] | None = None,
    ) -> None:
        self._lexicon = {t.casefold(): t for t in lexicon}
        self._extra = {k.casefold(): v for k, v in (extra_entities or {}).items()}
        # `re.escape` porque el léxico tiene puntos y símbolos (`Next.js`,
        # `C++`, `C#`) que como regex significarían otra cosa.
        nombres = sorted([*self._lexicon.values(), *(extra_entities or {})], key=len, reverse=True)
        self._pattern = (
            re.compile(r"(?<![\w.])(" + "|".join(re.escape(n) for n in nombres) + r")(?![\w])", re.IGNORECASE)
            if nombres
            else None
        )

    def extract(self, text: str, provenance: Provenance) -> ExtractionResult:
        if not text.strip():
            return ExtractionResult()
        entidades = self._entities(text)
        conocidas = {e.name.casefold(): e.name for e in entidades}
        return ExtractionResult(
            entities=entidades + self._decisions(text),
            relations=self._relations(text, conocidas),
        )

    # --- entidades -----------------------------------------------------

    def _entities(self, text: str) -> list[ExtractedEntity]:
        if self._pattern is None:
            return []
        encontradas: dict[str, ExtractedEntity] = {}
        for match in self._pattern.finditer(text):
            crudo = match.group(1)
            clave = crudo.casefold()
            canonico = self._lexicon.get(clave) or crudo
            tipo = self._extra.get(clave, EntityType.TECHNOLOGY)
            entidad = ExtractedEntity(
                name=canonico,
                entity_type=tipo,
                # 0.8 y no 1.0: el léxico acierta el nombre, pero el texto
                # podría estar diciendo "evaluamos PostgreSQL y lo
                # descartamos". Detectar la mención es seguro; el sentido no.
                confidence=0.8,
                evidence=self._window(text, match.start(), match.end()),
            )
            encontradas.setdefault(entidad.key, entidad)
        return list(encontradas.values())

    def _decisions(self, text: str) -> list[ExtractedEntity]:
        decisiones: list[ExtractedEntity] = []
        for match in _DECISION_MARKERS.finditer(text):
            frase = " ".join(match.group(1).split())
            decisiones.append(
                ExtractedEntity(
                    name=frase[:120],
                    entity_type=EntityType.DECISION,
                    confidence=0.7,
                    evidence=self._window(text, match.start(1), match.end(1)),
                )
            )
        return decisiones

    # --- relaciones ----------------------------------------------------

    def _relations(self, text: str, conocidas: dict[str, str]) -> list[ExtractedRelation]:
        relaciones: list[ExtractedRelation] = []
        vistas: set[tuple[str, str, str]] = set()

        for patron, tipo in _RELATION_PATTERNS:
            for match in patron.finditer(text):
                sujeto = self._resolve_subject(match.group("sujeto"), conocidas)
                if not sujeto:
                    continue
                for objeto in self._resolve_objects(match.group("objeto"), conocidas):
                    # Ambos extremos tienen que ser entidades reconocidas. Sin
                    # esta condición, "el sistema usa mucha memoria" crea un
                    # nodo "el sistema" y otro "mucha memoria".
                    if sujeto.casefold() == objeto.casefold():
                        continue
                    clave = (sujeto.casefold(), objeto.casefold(), tipo.value)
                    if clave in vistas:
                        continue
                    vistas.add(clave)
                    relaciones.append(
                        ExtractedRelation(
                            source_name=sujeto,
                            target_name=objeto,
                            relation_type=tipo,
                            confidence=0.7,
                            evidence=self._window(text, match.start(), match.end()),
                        )
                    )
        return relaciones

    def _resolve_subject(self, crudo: str, conocidas: dict[str, str]) -> str | None:
        """Resuelve el sujeto de la relación.

        Se recorre de derecha a izquierda: el núcleo del sujeto es la palabra
        más cercana al verbo. Así "el proyecto JARVIS usa Python" resuelve a
        `JARVIS` y no falla por el "el proyecto" de adelante."""
        segmento = self._last_sentence(crudo)
        return self._first_known(reversed(self._tokens(segmento)), conocidas)

    def _resolve_objects(self, crudo: str, conocidas: dict[str, str]) -> list[str]:
        """Resuelve el o los objetos de la relación.

        Dos cuidados que importan:

        - **Cortar en el fin de oración.** El patrón es codicioso y sin esto
          "usa Python. InterSoft depende de X" enlazaría el sujeto con
          `InterSoft`, que pertenece a la oración siguiente.
        - **Separar coordinaciones.** "usa Python y SQLite" son dos
          relaciones reales, no una: perder la segunda empobrece el grafo sin
          motivo.
        """
        segmento = self._first_sentence(crudo)
        objetos: list[str] = []
        for parte in _COORDINATION.split(segmento):
            encontrado = self._first_known(self._tokens(parte), conocidas)
            if encontrado and encontrado not in objetos:
                objetos.append(encontrado)
        return objetos[:_MAX_OBJECTS_PER_RELATION]

    def _first_known(self, tokens, conocidas: dict[str, str]) -> str | None:
        for token in tokens:
            clave = token.casefold()
            if clave in conocidas:
                return conocidas[clave]
            if clave in self._lexicon:
                return self._lexicon[clave]
            if clave in self._extra:
                return token
        return None

    @staticmethod
    def _tokens(texto: str) -> list[str]:
        """Palabras candidatas, ya limpias de puntuación de borde.

        El recorte es solo en los extremos: los símbolos internos de nombres
        reales (`Next.js`, `C++`, `C#`, `scikit-learn`) se conservan. Sin
        este recorte, un objeto al final de la oración llega como
        `"PostgreSQL."` y no coincide con nada del léxico — que fue
        exactamente el bug que dejaba sin detectar toda relación cuyo objeto
        cerraba la frase."""
        crudos = re.split(r"[\s,;:()\[\]\"\']+", texto.strip())
        limpios = [t.strip(".!?¡¿") for t in crudos]
        return [t for t in limpios if t]

    @staticmethod
    def _first_sentence(texto: str) -> str:
        corte = _SENTENCE_BOUNDARY.search(texto)
        return texto[: corte.start()] if corte else texto

    @staticmethod
    def _last_sentence(texto: str) -> str:
        cortes = list(_SENTENCE_BOUNDARY.finditer(texto))
        return texto[cortes[-1].end():] if cortes else texto

    @staticmethod
    def _window(text: str, start: int, end: int) -> str:
        desde = max(0, start - _EVIDENCE_WINDOW // 2)
        hasta = min(len(text), end + _EVIDENCE_WINDOW // 2)
        return " ".join(text[desde:hasta].split())


_LLM_PROMPT = """Extraé entidades y relaciones del texto. Respondé SOLO con JSON válido.

Tipos de entidad válidos: {entity_types}
Tipos de relación válidos: {relation_types}

Formato exacto:
{{"entities": [{{"name": "...", "type": "...", "confidence": 0.0}}],
  "relations": [{{"source": "...", "target": "...", "type": "...", "confidence": 0.0}}]}}

Reglas:
- No inventes entidades que no aparezcan explícitamente en el texto.
- Si no encontrás nada, devolvé listas vacías.
- confidence entre 0.0 y 1.0 según qué tan explícito sea el texto.

TEXTO:
{text}"""


class LLMEntityExtractor(EntityExtractor):
    """Extractor sobre el `LLMProvider` que el proyecto ya tiene.

    Encuentra lo que las reglas no ven (nombres de proyecto propios,
    conceptos, personas), a cambio de costo, latencia y no determinismo. Por
    eso es opcional: `RuleBasedExtractor` corre siempre; este se suma cuando
    el usuario lo habilita.

    Un LLM devuelve JSON inválido de vez en cuando; eso **no** es una
    excepción que deba tumbar una ingestión de 200 archivos. Se registra y
    ese fragmento aporta cero entidades — el pipeline sigue.
    """

    def __init__(self, provider, max_chars: int = 4000) -> None:
        self._provider = provider
        self._max_chars = max_chars

    async def extract_async(self, text: str, provenance: Provenance) -> ExtractionResult:
        from app.interfaces.llm_provider import Message

        recorte = text[: self._max_chars]
        prompt = _LLM_PROMPT.format(
            entity_types=", ".join(t.value for t in EntityType),
            relation_types=", ".join(t.value for t in RelationType),
            text=recorte,
        )
        try:
            respuesta = await self._provider.generate([Message(role="user", content=prompt)])
        except Exception as exc:  # noqa: BLE001 — un proveedor caído no cancela la ingestión
            log.warning("[Extraction] El proveedor falló extrayendo entidades: %s", exc)
            return ExtractionResult()

        return self._parse(respuesta.content or "", text)

    def extract(self, text: str, provenance: Provenance) -> ExtractionResult:
        """La interfaz síncrona no aplica a un extractor que habla con un
        proveedor remoto. Se declara explícitamente en vez de bloquear el
        event loop a escondidas con `asyncio.run()`."""
        raise NotImplementedError(
            "LLMEntityExtractor es asíncrono — usá extract_async()."
        )

    @staticmethod
    def _parse(raw: str, source_text: str) -> ExtractionResult:
        bloque = raw.strip()
        # Los modelos suelen envolver el JSON en ```json ... ```
        if "```" in bloque:
            partes = bloque.split("```")
            bloque = next((p[4:] if p.startswith("json") else p for p in partes if "{" in p), bloque)

        inicio, fin = bloque.find("{"), bloque.rfind("}")
        if inicio < 0 or fin <= inicio:
            log.warning("[Extraction] La respuesta del LLM no contenía JSON.")
            return ExtractionResult()

        try:
            datos = json.loads(bloque[inicio: fin + 1])
        except json.JSONDecodeError as exc:
            log.warning("[Extraction] JSON inválido del LLM: %s", exc)
            return ExtractionResult()

        entidades: list[ExtractedEntity] = []
        for item in datos.get("entities", []) or []:
            try:
                nombre = str(item["name"]).strip()
                if not nombre:
                    continue
                entidades.append(
                    ExtractedEntity(
                        name=nombre,
                        entity_type=EntityType(item.get("type", "concept")),
                        # Techo de 0.75: lo que dice un LLM sobre un texto es
                        # una lectura, no el texto. Nunca debe pesar como una
                        # afirmación directa del usuario.
                        confidence=min(float(item.get("confidence", 0.6)), 0.75),
                        evidence=nombre if nombre in source_text else "",
                    )
                )
            except (KeyError, ValueError, TypeError):
                continue

        relaciones: list[ExtractedRelation] = []
        for item in datos.get("relations", []) or []:
            try:
                relaciones.append(
                    ExtractedRelation(
                        source_name=str(item["source"]).strip(),
                        target_name=str(item["target"]).strip(),
                        relation_type=RelationType(item.get("type", "related_to")),
                        confidence=min(float(item.get("confidence", 0.6)), 0.75),
                    )
                )
            except (KeyError, ValueError, TypeError):
                continue

        return ExtractionResult(entities=entidades, relations=relaciones)
