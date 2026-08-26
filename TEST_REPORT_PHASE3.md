# TEST REPORT — Phase 3 (Knowledge Galaxy)

## Entorno

| | |
|---|---|
| Python | 3.11.15 (el que exige `pyproject.toml`) |
| pytest | 9.1.1 · `asyncio_mode=auto` |
| Node | usado solo para la verificación opcional del renderer |
| Excluidos | los mismos 13 archivos Windows-only de siempre |

---

## Resultados

| Momento | Pasan | Fallan | Δ |
|---|---:|---:|---:|
| Línea base original | 629 | 15 | — |
| Phase 1 | 749 | 15 | +120 |
| Phase 2 | 981 | 15 | +232 |
| Phase 3 (galaxia) | 1058 | 15 | +77 |
| **Phase 3 (cierre §8)** | **1111** | **15** | **+53** |

**Acumulado: +482 tests. Regresiones: 0.** Los 15 fallos son, uno por uno, los
mismos de la línea base.

---

## Tests agregados (77)

| Archivo | Tests | Qué verifica |
|---|---:|---|
| `test_galaxy.py` | 38 | Union-find, clusters como componentes conexas, filtros, truncado declarado, modo foco, búsqueda priorizada por nombre, detalle de nodo |
| `test_galaxy_ui_wiring.py` | 39 | Que el puente JS↔Python no esté roto, que el panel exista, que no haya dependencias externas, ciclo de vida, propiedades del render 3D |

### Cierre de la sección 8 (+53)

| Archivo | Tests | Qué verifica |
|---|---:|---|
| `test_galaxy.py` | +29 | Timeline (span real, tramo único, eje estable), filtro temporal (rango invertido, fecha ilegible, fecha sin zona), filtro por proyecto, similitud semántica |
| `test_galaxy_ui_wiring.py` | +24 | Controles nuevos en el HTML, allow-list de extensiones sin ejecutables, sincronía Python↔JS de las fuentes abribles, manejo de respuestas fuera de orden |

Tres de esos tests cubren fallos que se ven poco pero duelen:

- **`test_una_fecha_sin_zona_no_explota`** — comparar una `datetime` naive con
  una aware lanza `TypeError`. El control de tiempo del navegador manda ISO sin
  zona con facilidad.
- **`test_ninguna_extension_ejecutable_esta_permitida`** — parametrizado sobre
  `.exe`, `.bat`, `.cmd`, `.ps1`, `.msi`, `.scr`, `.vbs`. `os.startfile` sobre
  un ejecutable lo **corre**: "abrir el documento de origen" no puede
  convertirse en un vector de ejecución.
- **`test_las_fuentes_abribles_coinciden_entre_python_y_js`** — la lista de
  tipos de fuente que se pueden abrir está en dos archivos. Si se
  desincronizan, el botón aparece donde siempre va a fallar, o falta donde
  funcionaría.

### Por qué existe `test_galaxy_ui_wiring.py`

El puente de pywebview se resuelve en tiempo de ejecución dentro de un
WebView: `window.pywebview.api.get_galaxy(...)`. Si alguien renombra un método
de `_Api`, **nada falla al importar, nada falla en la suite**, y el panel deja
de responder en la máquina del usuario. Es el peor modo de fallo posible,
porque se ve como un problema de la GUI y no como lo que es: un rename.

Estos tests leen `window.py` con `ast` —no lo importan, depende de `winreg`,
`pywebview` y `pystray`— y comparan contra lo que el JavaScript realmente
invoca. Cubren:

- todo método que `galaxy.js` llama existe en `_Api`
- todo `getElementById` del JS tiene su `id` en el HTML
- `galaxy.js` se carga **después** de `app.js`, que define el puente
- ni el JS ni el HTML cargan nada de internet (offline-first)
- `panels.js` arranca y detiene el loop de animación al cambiar de panel
- el render es 3D real: tres coordenadas, proyección en perspectiva, descarte
  de lo que queda detrás de la cámara, orden del pintor, layout determinista

---

## Un test que falló al escribirlo (y estaba bien que fallara)

`test_la_galaxia_no_carga_nada_de_internet` buscaba `https://` en el texto
crudo de `galaxy.js`. Falló — por el comentario que **explica** por qué no se
usa un CDN, que naturalmente menciona `<script src="https://cdn…">`.

El test estaba mirando la prosa en vez del código. Se corrigió para inspeccionar
el archivo sin comentarios, y se agregó una comprobación que faltaba: que
tampoco traiga recursos en tiempo de ejecución (`fetch`, `XMLHttpRequest`,
`importScripts`, `createElement("script")`), porque cargar un script a mano en
el `onShow` tendría exactamente el mismo efecto que un `<script src>` externo.

---

## Verificación del renderer 3D

Los tests de Python verifican la **estructura** del renderer; no pueden
ejecutar su matemática. Para eso hay un script opcional que carga `galaxy.js`
en un DOM mínimo, le da un snapshot real del grafo y corre 260 frames:

```
$ python scripts/dump_galaxy_snapshot.py --demo > /tmp/snapshot.json
$ node scripts/verify_galaxy_render.js /tmp/snapshot.json

✓ frames simulados             260
✓ nodos dibujados por frame    12
✓ aristas dibujadas            16
✓ coordenadas finitas          true
✓ radios positivos             true
✓ dentro del viewport          3120/3120
✓ posiciones distintas         12/12
```

Lo que prueba, y que ningún test estático puede probar:

- **Ninguna coordenada es NaN.** La división por la profundidad es el punto
  donde una proyección en perspectiva revienta; 3120 proyecciones finitas dicen
  que el descarte de `profundidad <= 1` funciona.
- **Nada queda fuera de la pantalla.** Las fuerzas convergen a un volumen
  visible en vez de dispersarse al infinito.
- **Ningún par de nodos colapsa.** 12 nodos, 12 posiciones distintas: la
  repulsión hace su trabajo y el caso de dos nodos exactamente superpuestos
  (fuerza infinita) está manejado.

**Node no es una dependencia de JARVIS.** El script vive en `scripts/`, está
fuera de `pytest` y es opcional.

---

## Cómo reproducir en Windows

```powershell
cd C:\Users\velas\JARVIS
.\.venv\Scripts\python.exe -m pytest -q                                    # suite completa
.\.venv\Scripts\python.exe -m pytest -q tests/test_galaxy.py `
    tests/test_galaxy_ui_wiring.py                                         # solo Phase 3

# Verificación opcional del renderer (necesita Node instalado)
.\.venv\Scripts\python.exe scripts\dump_galaxy_snapshot.py --demo > snapshot.json
node scripts\verify_galaxy_render.js snapshot.json
```

Y la prueba que ninguna suite puede dar: abrir la GUI, ir al panel **Galaxy**,
y ver el grafo girando. Si está vacío, pedile a JARVIS que ingiera una carpeta
primero — el panel lo dice explícitamente en vez de mostrarse en blanco.
