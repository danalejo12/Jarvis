# IMPLEMENTATION REPORT — Phase 3: Knowledge Galaxy

**Alcance:** el grafo de conocimiento como galaxia 3D interactiva, sección
principal de la interfaz — no una demo aislada.

**Resultado:** 2 módulos nuevos, 5 archivos modificados, 2 scripts de
verificación, 77 tests nuevos, 0 regresiones.

---

## 1. Qué se construyó

```
KnowledgeStore ──→ GalaxyBuilder ──→ GalaxySnapshot (JSON)
                                          │
                          _Api.get_galaxy │ puente pywebview
                                          ▼
                                     galaxy.js
                        ┌─────────────────┴─────────────────┐
              simulación de fuerzas 3D            proyección en perspectiva
              (x, y, z · repulsión ·              (yaw/pitch · zoom · pan ·
               resortes · clusters)                orden del pintor)
                        └─────────────────┬─────────────────┘
                                     Canvas 2D
                                          │
                        inspector ◄───────┴───────► navegación por relaciones
```

### Archivos nuevos

| Archivo | Propósito |
|---|---|
| `app/knowledge/galaxy.py` | `GalaxyBuilder`, `GalaxySnapshot`, clusters por union-find, detalle de nodo, búsqueda |
| `app/ui/static/galaxy.js` | Renderer 3D completo, sin dependencias externas |
| `tests/test_galaxy.py` | 38 tests del builder |
| `tests/test_galaxy_ui_wiring.py` | 39 tests del cableado JS↔Python |
| `scripts/dump_galaxy_snapshot.py` | Vuelca un snapshot a JSON (real o de demo) |
| `scripts/verify_galaxy_render.js` | Verificación opcional de la matemática del renderer |

### Archivos modificados

| Archivo | Cambio | Riesgo |
|---|---|---|
| `app/ui/window.py` | Parámetro opcional `knowledge`; métodos `get_galaxy`, `get_galaxy_node`, `search_galaxy`; reenvío en `_Api` | Ninguno — con `knowledge=None` la ventana se comporta igual que antes |
| `main.py` | `_build_jarvis_core` acepta `knowledge` ya construida; `_run_gui` la arma una vez y la comparte con la ventana | Bajo — una sola instancia por sesión en vez de dos compitiendo por la misma base |
| `app/ui/static/index.html` | Nav item, vista completa, `<script src="galaxy.js">` | Ninguno — aditivo |
| `app/ui/static/panels.js` | Hook en `onShow` para arrancar/detener el loop | Ninguno |
| `app/ui/static/style.css` | Estilos del panel, con las variables de tema existentes | Ninguno |

---

## 2. Decisiones de diseño

### Por qué no hay Three.js

`galaxy.js` no carga nada de internet, y no por purismo. JARVIS es
offline-first (sección 28 de la especificación): un `<script src="https://cdn…">`
convertiría el panel principal de conocimiento en algo que deja de funcionar
sin conexión. Three.js habría resuelto esto en muchas menos líneas, al costo de
romper la propiedad que el proyecto eligió sostener.

Lo que hay es **3D real, no un truco 2D**: cada nodo tiene `(x, y, z)`, la
simulación de fuerzas corre en las tres dimensiones, y la cámara aplica
rotación y proyección en perspectiva. Se dibuja con Canvas 2D en vez de WebGL
porque con el tope de 300 nodos la diferencia de rendimiento es irrelevante y
el código se lee y se depura.

Hay un test que verifica que no aparezcan URLs externas, y otro que verifica
que tampoco se traigan recursos en tiempo de ejecución.

### El layout no se calcula en Python

Las posiciones son estado de la *interacción*, no del conocimiento. Recalcular
en el backend con cada rotación obligaría a un viaje Python↔JS por frame. El
backend manda **qué** hay y **cómo se conecta**; la vista decide dónde va cada
cosa.

### Los clusters son reales

Componentes conexas del subgrafo filtrado, calculadas con union-find. Dos nodos
comparten color porque existe un **camino real** entre ellos, no por una
similitud estimada ni por un agrupamiento estético. Y la numeración es estable
(por tamaño y luego por nombre): dos snapshots iguales dan los mismos colores,
así la galaxia no se repinta sola entre cargas.

### Truncar se declara

El snapshot recorta a 300 nodos y **dice** que recortó y cuántos quedaron
fuera, y la vista lo muestra: *"…ocultos por el límite de vista"*. Una galaxia
que muestra 300 de 5000 sin avisar le hace creer al usuario que eso es todo lo
que JARVIS sabe.

El recorte prioriza importancia **y conectividad**: un nodo con muchas
relaciones explica más de la galaxia que uno aislado, aunque el aislado sea
"importante" en abstracto.

### La confianza se ve sin hacer clic

Un nodo poco confiable se dibuja translúcido. Es la misma información que da el
inspector, disponible de un vistazo. Y en el inspector se muestran la confianza
**declarada** y la **efectiva** por separado: si solo se viera la efectiva, el
usuario no sabría por qué bajó — el techo por confiabilidad de fuente sería
invisible.

### El layout inicial es determinista

PRNG sembrado con el hash de los ids del snapshot. El mismo grafo produce
siempre la misma disposición: si cada apertura reordenara todo, el usuario
perdería el mapa mental que construyó la vez anterior. Y un nodo que ya estaba
conserva su posición al cambiar un filtro, en vez de reorganizarse de cero.

### La simulación se apaga sola

Por debajo de un umbral de energía la simulación se detiene, y el loop entero
se cancela al salir del panel. JARVIS queda abierto todo el día: seguir
iterando un grafo quieto en segundo plano sería quemar CPU para no cambiar
nada.

### Sin capa de conocimiento, el panel explica por qué

`knowledge` es opcional en `JarvisWindow`, igual que `vault` y `settings`. Sin
ella el panel se muestra vacío **con el motivo**, en vez de que la ventana
entera se niegue a arrancar. Y con el grafo vacío sugiere la acción concreta:
*"Pedile a JARVIS que ingiera un documento o una carpeta"*. Una galaxia en
blanco sin explicación se lee como un bug.

---

## 3. Lo que el panel permite hacer

De la sección 8 de la especificación:

| Pedido | Cómo se resuelve |
|---|---|
| zoom · rotate · pan | Rueda · arrastrar · Shift+arrastrar |
| timeline | Histograma de 24 tramos, clicable, sobre el rango real del grafo |
| project filtering | Selector con los proyectos que existen como nodo |
| semantic similarity | Sección propia del inspector, separada de los clusters |
| document opening | Botón que abre el archivo con la app por defecto |
| search | Buscador con resultados clicables que enfocan el nodo |
| filters | Chips por tipo, **solo de los tipos que realmente tienen nodos** |
| node selection | Clic; el nodo y sus vecinos se resaltan y el resto se atenúa |
| relationship visualization | Aristas con opacidad por profundidad; al seleccionar, solo las conectadas quedan a plena opacidad |
| clusters | Componentes conexas reales, con cohesión propia en la simulación |
| focus mode | Doble clic centra la vista en ese nodo y su vecindad |
| source inspection | El inspector muestra fuente, confianza, extracto y documentos donde aparece |
| "muéstrame todo lo relacionado con X" | Modo foco, por doble clic o desde el buscador |
| "¿de dónde salió este conocimiento?" | Sección **Aparece en** del inspector, separada de las relaciones conceptuales |
| navegación automática | Cada vecino del inspector es un botón que lleva la vista hasta él |

Además, el inspector tiene **"Preguntarle a JARVIS"**: manda la consulta al
chat pidiendo que consulte la memoria. La galaxia deja de ser solo un visor y
se vuelve un punto de entrada a la conversación.

Atajos: `Esc` sale del foco o deselecciona. La leyenda está siempre visible en
el canvas — un panel con seis gestos distintos que no los enseña no se usa.

---

## 4. Cierre de la sección 8

Los cuatro puntos que habían quedado declarados como faltantes ya están:

### Timeline

`GalaxyBuilder.timeline()` devuelve el rango real del grafo con un histograma
de 24 tramos, y `build(since=, until=)` filtra por él. En la UI son barras
clicables: la altura es cuántos nodos se actualizaron en ese tramo, así se ve
de un vistazo dónde se concentró el conocimiento, y un clic muestra solo esa
época.

Tres decisiones que importan:

- **El eje se calcula sobre todo el grafo, nunca sobre lo filtrado.** Si se
  recalculara con cada filtro, el control se movería bajo el cursor del usuario
  mientras lo arrastra.
- **Un grafo ingerido de una sola vez da un solo tramo**, y el control se
  esconde. Es el caso más frecuente al empezar; un histograma plano de 24
  barras iguales no comunica nada.
- **Una fecha ilegible se ignora en vez de vaciar la galaxia** — el control
  puede mandar un valor a medio escribir. Y un rango invertido se corrige, en
  lugar de devolver vacío, que se vería idéntico a "no hay nada en ese período".

### Filtro por proyecto

Selector poblado con los proyectos que **existen como nodo en el grafo**, no
con los que `ProjectMemory` tiene registrados: un proyecto registrado pero sin
nodos aparecería en la lista y no dibujaría nada. Elegir uno sale del modo
foco — son dos formas del mismo gesto y combinarlas daría un resultado que el
usuario no pidió.

### Abrir el documento de origen

Botón en el inspector, con tres controles y ninguno opcional:

1. **La misma `FileAccessPolicy`** que usan las tools de archivos y la
   ingestión. Indexar y abrir son la misma clase de acceso.
2. **Allow-list de extensiones.** `os.startfile` sobre un `.exe`, `.bat` o
   `.ps1` lo **ejecuta**. Es allow-list y no deny-list porque enumerar lo
   peligroso siempre deja algo afuera. Hay un test parametrizado sobre siete
   extensiones ejecutables que verifica que ninguna esté permitida.
3. **Solo fuentes que son archivos.** Un nodo que salió de una conversación o
   de una inferencia no tiene nada que abrir, y el botón directamente no
   aparece: uno que siempre falla enseña a ignorarlo.

### Similitud semántica

`similar_nodes()` compara vectores de nodo por coseno. Los vectores se calculan
**durante la ingestión**, de forma incremental: unos pocos nodos por documento,
en vez de un reindexado global que obligaría al usuario a esperar.

Sigue **deliberadamente separada de los clusters**, que son componentes
conexas. Dos nodos pueden hablar de lo mismo sin estar conectados; mezclar las
dos señales en el mismo color confundiría dos conceptos distintos. Por eso vive
en el inspector y no repinta el grafo.

Y ahí está lo interesante: cada resultado trae `connected`, y **un parecido
alto sin conexión es una relación que probablemente falte registrar**. En la
prueba real, `MySQL` salió 0.96 similar a `PostgreSQL` y sin conectar — la UI
lo marca con una etiqueta "sin conectar".

Sin embeddings devuelve `available: False` **con el motivo**, y la UI lo
muestra tal cual: "no hay parecidos" y "no puedo calcularlo" son cosas
distintas.

---

## 5. Limitaciones que quedan

| # | Limitación | Nota |
|---|---|---|
| L1 | **Tope de 300 nodos por vista.** Por encima, la simulación deja de ir a 60fps y —sobre todo— la vista deja de ser legible | Se declara en el payload y se muestra en pantalla |
| L2 | **Los vectores de nodo solo se calculan al ingerir.** Un nodo creado antes de activar los embeddings queda sin vector hasta que se reingiera su documento | El motivo se muestra en el inspector; falta una tool de reindexado |
| L3 | **La similitud es `O(n)` en Python puro.** Con miles de nodos habría que llevarla a NumPy como en `VectorStore` | Documentado |
| L4 | **La verificación del renderer necesita Node**, que no es dependencia del proyecto | El script es opcional y está fuera de pytest |
| L5 | **`O(n²)` en la repulsión.** Con 300 nodos son 45.000 pares por frame: irrelevante. Si algún día sube el tope, hace falta Barnes-Hut | Documentado en el código |

---

## 6. Definition of Done — Phase 3

| Criterio | Estado | Evidencia |
|---|---|---|
| implemented | ✅ | 2 módulos, renderer completo |
| integrated | ✅ | Sección principal del menú; cableado verificado por tests que leen `window.py` con `ast` |
| tested | ✅ | 77 tests nuevos, todos verdes |
| verified | ⚠️ | Backend y renderer verificados (incluida la matemática, con 260 frames). **Falta que la abras en tu GUI en Windows** |
| documented | ✅ | Este reporte + docstrings con el porqué de cada decisión |
| observable | ✅ | El snapshot reporta nodos, aristas, clusters y ocultos, y la vista los muestra |
| secure | ✅ | Solo lectura; sin tools nuevas, sin red, sin almacenamiento del navegador |

---

## 7. Estado acumulado

| | Baseline | Phase 1 | Phase 2 | Phase 3 |
|---|---:|---:|---:|---:|
| Tests que pasan | 629 | 749 | 981 | **1111** |
| Regresiones | — | 0 | 0 | **0** |
| Módulos nuevos | — | 7 | +9 | **+2** |
| Tests de la fase | — | — | — | **130** |
| Tools | 22 | 22 | 26 | 26 |
| Paneles de GUI | 11 | 11 | 11 | **12** |

De la especificación 5.0:

| § | Capacidad | Antes | Ahora |
|---|---|---|---|
| 8 | 3D Knowledge Galaxy | MISSING | **EXISTING** (los 14 puntos de la sección) |
| 29 | UI principal | PARTIAL (11 de 14) | **PARTIAL (12 de 14 — falta Research)** |

Pendiente: Web Research (4), Voice/barge-in (5), Personality (6), Computer
Control (7), Codebase Intelligence (8), Proactive (9), y la cadena de hashes
de Evidence.

---

## 8. Sigue pendiente, y es tuyo

**Tres fases encima y el árbol sigue sin commitear.**

```powershell
cd C:\Users\velas\JARVIS
git checkout -b feature/second-brain
git add -A
git commit -m "feat(knowledge): Second Brain + Knowledge Galaxy"
```

Y `pytest` en Windows, para tener tu número real en vez del mío.

Menor: `_snapshot_audit.tar.gz` sigue en la raíz del repo — es un temporal de
la auditoría inicial, podés borrarlo.
