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

## 4. Limitaciones conocidas

| # | Limitación | Nota |
|---|---|---|
| L1 | **Tope de 300 nodos por vista.** Por encima, la simulación deja de ir a 60fps y —sobre todo— la vista deja de ser legible | Se declara en el payload y se muestra en pantalla |
| L2 | **Sin timeline.** La especificación pide filtro temporal; los nodos tienen `created_at`/`updated_at` pero no hay control de tiempo en la UI | Los datos están, falta el control |
| L3 | **Sin filtro por proyecto.** El foco cubre el caso, pero un selector explícito de proyecto sería más directo | `ProjectMemory` ya expone `list_projects()` |
| L4 | **Sin similitud semántica en el layout.** Los clusters son topológicos, no semánticos. Agrupar por embedding es posible —los vectores existen— pero sería otra cosa, y mezclarla con las componentes conexas sin distinguirlas confundiría dos conceptos distintos | Deliberado |
| L5 | **Sin abrir el documento de origen.** El inspector muestra el archivo; no lo abre | Falta una tool o un handler |
| L6 | **La verificación del renderer necesita Node**, que no es dependencia del proyecto | El script es opcional y está fuera de pytest |
| L7 | **`O(n²)` en la repulsión.** Con 300 nodos son 45.000 pares por frame: irrelevante. Si algún día sube el tope, hace falta Barnes-Hut | Documentado en el código |

---

## 5. Definition of Done — Phase 3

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

## 6. Estado acumulado

| | Baseline | Phase 1 | Phase 2 | Phase 3 |
|---|---:|---:|---:|---:|
| Tests que pasan | 629 | 749 | 981 | **1058** |
| Regresiones | — | 0 | 0 | **0** |
| Módulos nuevos | — | 7 | +9 | **+2** |
| Tools | 22 | 22 | 26 | 26 |
| Paneles de GUI | 11 | 11 | 11 | **12** |

De la especificación 5.0:

| § | Capacidad | Antes | Ahora |
|---|---|---|---|
| 8 | 3D Knowledge Galaxy | MISSING | **EXISTING** |
| 29 | UI principal | PARTIAL (11 de 14) | **PARTIAL (12 de 14 — falta Research)** |

Pendiente: Web Research (4), Voice/barge-in (5), Personality (6), Computer
Control (7), Codebase Intelligence (8), Proactive (9), y la cadena de hashes
de Evidence.

---

## 7. Sigue pendiente, y es tuyo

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
