from __future__ import annotations

from dataclasses import dataclass, field

from app.interfaces.tool import RiskLevel
from app.tools.vision import ReadUITool
from app.vision.ui_tree import UIElement, UIInspectionError, UIInspector, WindowSnapshot


@dataclass
class _Rect:
    left: int
    top: int
    right: int
    bottom: int


@dataclass
class _FakeInfo:
    name: str
    control_type: str = "Button"
    automation_id: str = ""
    visible: bool = True
    rectangle: _Rect = field(default_factory=lambda: _Rect(0, 0, 10, 20))
    kids: list[_FakeInfo] = field(default_factory=list)

    def children(self) -> list[_FakeInfo]:
        return self.kids


class _FakeWindow:
    def __init__(self, title: str, kids: list[_FakeInfo]) -> None:
        self._title = title
        self.element_info = _FakeInfo(name=title, control_type="Window", kids=kids)

    def window_text(self) -> str:
        return self._title


def _inspector_with(window: _FakeWindow, **kwargs) -> UIInspector:
    inspector = UIInspector(**kwargs)
    inspector._find_window = lambda title: window  # type: ignore[method-assign]
    return inspector


async def test_inspect_walks_breadth_first_and_skips_invisible_controls():
    window = _FakeWindow(
        "Configuración",
        [
            _FakeInfo("Sistema", kids=[_FakeInfo("Pantalla", control_type="ListItem")]),
            _FakeInfo("Oculto", visible=False, kids=[_FakeInfo("Hijo de oculto")]),
            _FakeInfo("Buscar", control_type="Edit", rectangle=_Rect(100, 200, 300, 240)),
        ],
    )

    snapshot = await _inspector_with(window).inspect("Config")

    assert snapshot.title == "Configuración"
    assert [e.name for e in snapshot.elements] == ["Sistema", "Buscar", "Pantalla"]
    assert snapshot.elements[1].center == (200, 220)
    assert snapshot.elements[2].depth == 2
    assert not snapshot.truncated


async def test_inspect_respects_max_elements_and_max_depth():
    profundo = _FakeInfo("n1", kids=[_FakeInfo("n2", kids=[_FakeInfo("n3")])])
    window = _FakeWindow("App", [profundo, _FakeInfo("b"), _FakeInfo("c")])

    por_profundidad = await _inspector_with(window, max_depth=2).inspect()
    por_cantidad = await _inspector_with(window, max_elements=2).inspect()

    assert "n3" not in [e.name for e in por_profundidad.elements]
    assert [e.name for e in por_cantidad.elements] == ["n1", "b"]
    assert por_cantidad.truncated


async def test_inspect_skips_controls_that_fail_mid_walk():
    class _Broken:
        name = "roto"

        @property
        def visible(self) -> bool:
            raise RuntimeError("el control desapareció")

    window = _FakeWindow("App", [_Broken(), _FakeInfo("ok")])  # type: ignore[list-item]

    snapshot = await _inspector_with(window).inspect()

    assert [e.name for e in snapshot.elements] == ["ok"]


class _FakeInspector:
    def __init__(self, snapshot: WindowSnapshot | None = None, error: Exception | None = None) -> None:
        self._snapshot = snapshot
        self._error = error
        self.titles: list[str | None] = []

    async def inspect(self, title: str | None = None) -> WindowSnapshot:
        self.titles.append(title)
        if self._error is not None:
            raise self._error
        return self._snapshot


def _el(name: str, control_type: str = "Button", depth: int = 1) -> UIElement:
    return UIElement(control_type=control_type, name=name, automation_id="", rect=(0, 0, 20, 10), depth=depth)


async def test_read_ui_tool_lists_named_controls_with_centers():
    inspector = _FakeInspector(
        WindowSnapshot(
            title="Configuración",
            elements=[
                _el("Guardar"),
                _el("", "Pane"),
                UIElement(control_type="MenuBar", name="Sistema", automation_id="", rect=(0, 0, 0, 0), depth=1),
                _el("Nombre", "Edit", depth=2),
            ],
            truncated=True,
        )
    )
    tool = ReadUITool(inspector=inspector)

    resultado = await tool.execute(titulo="Config")

    assert resultado.success
    assert resultado.output.splitlines() == [
        "Ventana: Configuración",
        "[Button] Guardar @ (10, 5)",
        "  [Edit] Nombre @ (10, 5)",
        "(lista recortada: la ventana tiene más controles)",
    ]
    assert inspector.titles == ["Config"]
    assert tool.risk_level == RiskLevel.MEDIUM  # contenido de otras apps: siempre confirma


async def test_read_ui_tool_uses_active_window_without_title():
    inspector = _FakeInspector(WindowSnapshot(title="X", elements=[_el("A")], truncated=False))

    await ReadUITool(inspector=inspector).execute()

    assert inspector.titles == [None]


async def test_read_ui_tool_explains_windows_without_named_controls():
    inspector = _FakeInspector(WindowSnapshot(title="eFootball", elements=[_el("", "Pane")], truncated=False))

    resultado = await ReadUITool(inspector=inspector).execute()

    assert resultado.success
    assert "no expone controles" in resultado.output


async def test_read_ui_tool_hides_secrets():
    inspector = _FakeInspector(WindowSnapshot(title="T", elements=[_el("ghp_" + "a" * 36)], truncated=False))

    resultado = await ReadUITool(inspector=inspector).execute()

    assert not resultado.success


async def test_read_ui_tool_reports_inspection_errors():
    inspector = _FakeInspector(error=UIInspectionError("No se encontró ninguna ventana con título 'Zzz'."))

    resultado = await ReadUITool(inspector=inspector).execute(titulo="Zzz")

    assert not resultado.success
    assert "Zzz" in resultado.error
