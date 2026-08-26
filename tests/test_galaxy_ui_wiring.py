"""Verificación estática del cableado JS↔Python de la Knowledge Galaxy.

El puente de pywebview es dinámico: `window.pywebview.api.get_galaxy(...)` se
resuelve en tiempo de ejecución dentro de un WebView. Si alguien renombra un
método de `_Api`, nada falla al importar, nada falla en la suite, y el panel
simplemente deja de responder en la máquina del usuario — el peor modo de
fallo posible, porque parece un problema de la GUI y no un rename.

Estos tests cierran ese hueco leyendo `window.py` con `ast` (no importándolo:
depende de módulos exclusivos de Windows) y comparándolo contra lo que el
JavaScript realmente invoca.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]
_STATIC = _ROOT / "app" / "ui" / "static"
_WINDOW = _ROOT / "app" / "ui" / "window.py"


def _read(nombre: str) -> str:
    ruta = _STATIC / nombre
    assert ruta.exists(), f"Falta {ruta}"
    return ruta.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def galaxy_js() -> str:
    return _read("galaxy.js")


@pytest.fixture(scope="module")
def index_html() -> str:
    return _read("index.html")


@pytest.fixture(scope="module")
def window_src() -> str:
    return _WINDOW.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def api_methods(window_src) -> set[str]:
    """Métodos públicos de `_Api`, leídos con `ast` para no importar
    `window.py` (usa `winreg`, `pywebview`, `pystray`)."""
    arbol = ast.parse(window_src)
    clase = next(
        (n for n in ast.walk(arbol) if isinstance(n, ast.ClassDef) and n.name == "_Api"), None
    )
    assert clase is not None, "No se encontró la clase _Api en window.py"
    return {
        n.name
        for n in clase.body
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and not n.name.startswith("_")
    }


class TestPuenteJsPython:
    def test_todo_metodo_invocado_desde_la_galaxia_existe_en_la_api(self, galaxy_js, api_methods):
        invocados = set(re.findall(r'call\(\s*"([a-zA-Z_]\w*)"', galaxy_js))
        assert invocados, "El JS de la galaxia no invoca ningún método: el puente quedó suelto."
        faltantes = invocados - api_methods
        assert not faltantes, f"El JS llama a métodos que no existen en _Api: {sorted(faltantes)}"

    @pytest.mark.parametrize("metodo", ["get_galaxy", "get_galaxy_node", "search_galaxy"])
    def test_la_api_expone_los_tres_metodos_de_la_galaxia(self, api_methods, metodo):
        assert metodo in api_methods

    def test_la_ventana_implementa_lo_que_la_api_reenvia(self, window_src):
        arbol = ast.parse(window_src)
        ventana = next(
            n for n in ast.walk(arbol) if isinstance(n, ast.ClassDef) and n.name == "JarvisWindow"
        )
        metodos = {n.name for n in ventana.body if isinstance(n, ast.FunctionDef)}
        assert {"get_galaxy", "get_galaxy_node", "search_galaxy"} <= metodos

    def test_la_ventana_acepta_la_capa_de_conocimiento(self, window_src):
        arbol = ast.parse(window_src)
        ventana = next(
            n for n in ast.walk(arbol) if isinstance(n, ast.ClassDef) and n.name == "JarvisWindow"
        )
        init = next(n for n in ventana.body if isinstance(n, ast.FunctionDef) and n.name == "__init__")
        nombres = {a.arg for a in init.args.args} | {a.arg for a in init.args.kwonlyargs}
        assert "knowledge" in nombres

    def test_la_capa_de_conocimiento_es_opcional(self, window_src):
        """Sin ella la ventana tiene que arrancar igual: el panel se muestra
        vacío y explica por qué, no se cae la GUI entera."""
        assert "knowledge: KnowledgeServices | None = None" in window_src
        assert "if self._galaxy is None" in window_src


class TestPanelEnLaInterfaz:
    def test_la_galaxia_es_una_seccion_principal_del_menu(self, index_html):
        """La especificación pide que sea sección principal, no una demo
        aislada."""
        assert 'data-panel="galaxy"' in index_html

    def test_existe_la_vista(self, index_html):
        assert 'data-view="galaxy"' in index_html
        assert 'id="view-galaxy"' in index_html

    def test_el_script_esta_incluido(self, index_html):
        assert 'src="galaxy.js"' in index_html

    def test_el_script_se_carga_despues_del_puente(self, index_html):
        """`galaxy.js` usa `window.jarvisCallApi`, que define `app.js`."""
        assert index_html.index('src="app.js"') < index_html.index('src="galaxy.js"')

    @pytest.mark.parametrize(
        "elemento",
        ["galaxyCanvas", "galaxyFilters", "galaxyStats", "galaxyInspector",
         "galaxySearch", "galaxyResults", "galaxyFocusBar", "galaxyReset",
         "galaxyReload", "galaxyClearFocus", "galaxyAutoRotate"],
    )
    def test_todo_id_que_el_js_busca_existe_en_el_html(self, index_html, elemento):
        assert f'id="{elemento}"' in index_html

    def test_no_hay_ids_buscados_que_falten(self, galaxy_js, index_html):
        buscados = set(re.findall(r'getElementById\(\s*"([\w-]+)"', galaxy_js))
        faltantes = {i for i in buscados if f'id="{i}"' not in index_html}
        assert not faltantes, f"El JS busca elementos que el HTML no define: {sorted(faltantes)}"


def _sin_comentarios(js: str) -> str:
    """Código JavaScript sin comentarios.

    La comprobación de offline-first mira lo que el archivo EJECUTA, no lo
    que explica: el propio comentario que justifica no usar un CDN contiene
    la palabra `https://`, y un test que mirara el texto crudo fallaría por
    la documentación de la decisión que está verificando."""
    sin_bloque = re.sub(r"/\*.*?\*/", "", js, flags=re.DOTALL)
    return re.sub(r"^\s*//.*$", "", sin_bloque, flags=re.MULTILINE)


class TestOfflineFirst:
    def test_la_galaxia_no_carga_nada_de_internet(self, galaxy_js):
        """JARVIS es offline-first: un CDN en el panel principal de
        conocimiento lo rompería sin conexión."""
        codigo = _sin_comentarios(galaxy_js)
        assert "http://" not in codigo
        assert "https://" not in codigo

    @pytest.mark.parametrize("patron", ["fetch(", "XMLHttpRequest", "importScripts", "createElement(\"script\")"])
    def test_no_trae_recursos_en_tiempo_de_ejecucion(self, galaxy_js, patron):
        """Ni siquiera de forma diferida: cargar un script a mano en el
        `onShow` tendría el mismo efecto que un `<script src>` externo."""
        assert patron not in _sin_comentarios(galaxy_js)

    def test_el_html_no_agrego_dependencias_externas(self, index_html):
        externos = re.findall(r'(?:src|href)="(https?://[^"]+)"', index_html)
        assert not externos, f"La interfaz cargaría recursos externos: {externos}"

    def test_no_usa_almacenamiento_del_navegador(self, galaxy_js):
        assert "localStorage" not in galaxy_js and "sessionStorage" not in galaxy_js


class TestCicloDeVida:
    def test_expone_el_contrato_que_panels_js_usa(self, galaxy_js):
        for metodo in ("init", "onShow", "onHide", "refresh"):
            assert f"{metodo}(" in galaxy_js

    def test_panels_js_arranca_y_detiene_la_galaxia(self):
        """Fuera del panel visible el loop de animación no debe consumir CPU
        en una app que queda abierta todo el día."""
        panels = _read("panels.js")
        assert "jarvisGalaxy.onShow()" in panels
        assert "jarvisGalaxy.onHide()" in panels

    def test_la_simulacion_se_puede_detener(self, galaxy_js):
        assert "cancelAnimationFrame" in galaxy_js

    def test_la_simulacion_se_asienta_sola(self, galaxy_js):
        """Seguir iterando un grafo quieto quema CPU sin cambiar nada."""
        assert "minEnergy" in galaxy_js


class TestRenderTresDimensiones:
    def test_los_nodos_tienen_tres_coordenadas(self, galaxy_js):
        """3D de verdad, no un truco 2D: la simulación corre en x, y y z."""
        assert re.search(r"vx:\s*0,\s*vy:\s*0,\s*vz:\s*0", galaxy_js)

    def test_hay_proyeccion_en_perspectiva(self, galaxy_js):
        assert "CAMERA.fov / profundidad" in galaxy_js

    def test_descarta_lo_que_queda_detras_de_la_camara(self, galaxy_js):
        """Proyectarlo daría coordenadas invertidas y nodos fantasma del lado
        equivocado de la pantalla."""
        assert "if (profundidad <= 1) return null;" in galaxy_js

    def test_dibuja_de_atras_hacia_adelante(self, galaxy_js):
        assert "b.p.depth - a.p.depth" in galaxy_js

    def test_el_layout_inicial_es_determinista(self, galaxy_js):
        """Si cada apertura reordenara todo, el usuario perdería el mapa
        mental de la vez anterior."""
        assert "mulberry32" in galaxy_js


# ======================================================================
# Cierre de Phase 3
# ======================================================================


class TestControlesNuevos:
    @pytest.mark.parametrize(
        "elemento",
        ["galaxyProjects", "galaxyTimeline", "galaxyTimelineBars",
         "galaxyTimelineRange", "galaxyTimelineClear"],
    )
    def test_los_controles_existen_en_el_html(self, index_html, elemento):
        assert f'id="{elemento}"' in index_html

    @pytest.mark.parametrize("metodo", ["get_similar_nodes", "open_source_document"])
    def test_la_api_expone_las_acciones_nuevas(self, api_methods, metodo):
        assert metodo in api_methods

    def test_el_js_manda_los_filtros_nuevos(self, galaxy_js):
        for filtro in ("project:", "since:", "until:"):
            assert filtro in galaxy_js

    def test_el_selector_de_proyecto_se_esconde_si_no_hay_proyectos(self, galaxy_js):
        """Un control con una sola opción vacía es ruido que el usuario
        prueba y no hace nada."""
        assert "availableProjects.length === 0" in galaxy_js


class TestAperturaDeDocumentos:
    def test_la_apertura_pasa_por_la_allow_list(self, window_src):
        """Indexar y abrir son la misma clase de acceso: la política de
        archivos aplica igual."""
        bloque = window_src[window_src.index("def open_source_document"):]
        assert "FileAccessPolicy(" in bloque[:3000]

    def test_hay_una_allow_list_de_extensiones(self, window_src):
        """`os.startfile` sobre un ejecutable lo CORRE: enumerar lo peligroso
        siempre deja algo afuera."""
        assert "_OPENABLE_SUFFIXES" in window_src
        assert "_OPENABLE_SUFFIXES = frozenset" in window_src

    @pytest.mark.parametrize("peligrosa", [".exe", ".bat", ".cmd", ".ps1", ".msi", ".scr", ".vbs"])
    def test_ninguna_extension_ejecutable_esta_permitida(self, window_src, peligrosa):
        inicio = window_src.index("_OPENABLE_SUFFIXES = frozenset")
        bloque = window_src[inicio: window_src.index("})", inicio)]
        assert f'"{peligrosa}"' not in bloque

    def test_solo_se_abren_fuentes_que_son_archivos(self, window_src):
        """Un nodo que salió de una conversación no tiene archivo que abrir."""
        assert "_OPENABLE_SOURCE_TYPES" in window_src

    def test_las_fuentes_abribles_coinciden_entre_python_y_js(self, window_src, galaxy_js):
        """Si se desincronizan, el botón aparece donde siempre va a fallar o
        falta donde funcionaría."""
        inicio = window_src.index("_OPENABLE_SOURCE_TYPES = frozenset")
        py = set(re.findall(r'"(\w+)"', window_src[inicio: window_src.index("})", inicio)]))
        inicio_js = galaxy_js.index("OPENABLE_SOURCES = new Set")
        js = set(re.findall(r'"(\w+)"', galaxy_js[inicio_js: galaxy_js.index("]);", inicio_js)]))
        assert py == js, f"Python tiene {sorted(py)} y el JS {sorted(js)}"


class TestSimilitudEnLaInterfaz:
    def test_el_inspector_pide_los_similares(self, galaxy_js):
        assert 'call("get_similar_nodes"' in galaxy_js

    def test_muestra_el_motivo_cuando_no_esta_disponible(self, galaxy_js):
        """'No hay' y 'no puedo calcularlo' son cosas distintas."""
        assert "datos?.reason" in galaxy_js

    def test_marca_lo_parecido_pero_no_conectado(self, galaxy_js):
        assert "galaxy-unlinked" in galaxy_js
        assert "r.connected" in galaxy_js

    def test_descarta_respuestas_de_un_nodo_ya_deseleccionado(self, galaxy_js):
        """Sin este chequeo, la respuesta vieja pisa el inspector del nodo
        nuevo."""
        assert "contenedor.dataset.for !== nodeId" in galaxy_js
