from __future__ import annotations

from dataclasses import dataclass, field

import pytest

from app.interfaces.tool import RiskLevel
from app.tools.computer import UIActionTool
from app.vision import ui_actions
from app.vision.ui_actions import ActionOutcome, UIActionError, UIController
from app.vision.ui_tree import UIElement, WindowSnapshot


@dataclass
class _Info:
    name: str
    control_type: str = "Button"
    visible: bool = True
    password: bool = False

    @property
    def element(self):
        return type("E", (), {"CurrentIsPassword": self.password})()


@dataclass
class _Control:
    name: str
    control_type: str = "Button"
    enabled: bool = True
    password: bool = False
    supports_invoke: bool = True
    is_edit: bool = False
    calls: list[tuple] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.element_info = _Info(self.name, self.control_type, password=self.password)
        if self.is_edit:
            self.set_edit_text = lambda texto: self.calls.append(("set_edit_text", texto))

    def is_enabled(self) -> bool:
        return self.enabled

    def invoke(self) -> None:
        if not self.supports_invoke:
            raise RuntimeError("patrón Invoke no soportado")
        self.calls.append(("invoke",))

    def click_input(self) -> None:
        self.calls.append(("click_input",))

    def select(self) -> None:
        self.calls.append(("select",))

    def toggle(self) -> None:
        self.calls.append(("toggle",))

    def set_focus(self) -> None:
        self.calls.append(("set_focus",))

    def type_keys(self, keys, **kwargs) -> None:
        self.calls.append(("type_keys", keys))


class _Window:
    def __init__(self, controls: list[_Control]) -> None:
        self._controls = controls

    def descendants(self) -> list[_Control]:
        return self._controls

    def window_text(self) -> str:
        return "App"


_AFTER = WindowSnapshot(title="Diálogo", elements=[], truncated=False)


def _controller(monkeypatch, controls: list[_Control]) -> UIController:
    monkeypatch.setattr(ui_actions, "_SETTLE_SECONDS", 0)
    controller = UIController()
    controller._find_unique_window = lambda title: _Window(controls)  # type: ignore[method-assign]
    controller._inspect_sync = lambda title: _AFTER  # type: ignore[method-assign]
    return controller


async def test_click_prefers_invoke_and_observes_the_active_window(monkeypatch):
    guardar = _Control("Guardar")
    controller = _controller(monkeypatch, [_Control("Guardar como"), guardar])

    resultado = await controller.act("click", "guardar", window="App")

    assert guardar.calls == [("invoke",)]  # el exacto gana al parcial
    assert resultado.after is _AFTER
    assert "[Button] 'Guardar'" in resultado.description


async def test_click_falls_back_to_real_mouse_when_invoke_unsupported(monkeypatch):
    item = _Control("Pantalla", control_type="ListItem", supports_invoke=False)

    await _controller(monkeypatch, [item]).act("click", "Pantalla", window="App")

    assert item.calls == [("click_input",)]


async def test_write_uses_value_pattern_or_escaped_keystrokes(monkeypatch):
    campo = _Control("Buscar", control_type="Edit", is_edit=True)
    otro = _Control("Nota", control_type="Document")
    controller = _controller(monkeypatch, [campo, otro])

    await controller.act("escribir", "Buscar", window="App", text="hola")
    await controller.act("escribir", "Nota", window="App", text="a+b {x}")

    assert campo.calls == [("set_edit_text", "hola")]
    assert otro.calls == [("set_focus",), ("type_keys", "a{+}b {{}x{}}")]


async def test_select_and_toggle(monkeypatch):
    tab = _Control("General", control_type="TabItem")
    check = _Control("Activar", control_type="CheckBox")
    controller = _controller(monkeypatch, [tab, check])

    await controller.act("seleccionar", "General", window="App")
    await controller.act("alternar", "Activar", window="App")

    assert tab.calls == [("select",)]
    assert check.calls == [("toggle",)]


async def test_type_filter_disambiguates(monkeypatch):
    boton = _Control("Buscar")
    campo = _Control("Buscar", control_type="Edit", is_edit=True)
    controller = _controller(monkeypatch, [boton, campo])

    with pytest.raises(UIActionError, match="coincide con 2 controles"):
        await controller.act("click", "Buscar", window="App")
    await controller.act("click", "Buscar", window="App", control_type="button")

    assert boton.calls == [("invoke",)]


@pytest.mark.parametrize(
    ("controls", "action", "kwargs", "error"),
    [
        ([], "click", {}, "No hay ningún control"),
        ([_Control("Aceptar", control_type="Edit", password=True, is_edit=True)], "escribir", {"text": "x"}, "contraseña"),
        ([_Control("Aceptar", enabled=False)], "click", {}, "deshabilitado"),
        ([_Control("Aceptar")], "borrar", {}, "Acción desconocida"),
        ([_Control("Aceptar")], "escribir", {}, "necesita 'texto'"),
    ],
)
async def test_act_refuses_unsafe_or_ambiguous_requests(monkeypatch, controls, action, kwargs, error):
    with pytest.raises(UIActionError, match=error):
        await _controller(monkeypatch, controls).act(action, "Aceptar", window="App", **kwargs)
    assert all(c.calls == [] for c in controls)


async def test_act_wraps_automation_errors(monkeypatch):
    class _Roto(_Control):
        def select(self) -> None:
            raise RuntimeError("COM error")

    with pytest.raises(UIActionError, match="No se pudo hacer 'seleccionar'.*COM error"):
        await _controller(monkeypatch, [_Roto("X")]).act("seleccionar", "X", window="App")


class _FakeController:
    def __init__(self, outcome: ActionOutcome | None = None, error: Exception | None = None) -> None:
        self._outcome = outcome
        self._error = error
        self.calls: list[tuple] = []

    async def act(self, action, control, *, window=None, control_type=None, text=None):
        self.calls.append((action, control, window, control_type, text))
        if self._error:
            raise self._error
        return self._outcome


def _el(name: str, depth: int = 1) -> UIElement:
    return UIElement(control_type="Button", name=name, automation_id="", rect=(0, 0, 10, 10), depth=depth)


async def test_tool_is_high_risk_and_confirmation_shows_the_exact_text():
    tool = UIActionTool(controller=_FakeController())

    detalles = tool.confirmation_details(
        {"accion": "escribir", "control": "Para", "tipo": "Edit", "ventana": "Outlook", "texto": "ana@x.com"}
    )

    assert tool.risk_level == RiskLevel.HIGH
    assert detalles.splitlines() == [
        "Acción: escribir",
        "Control: Para (Edit)",
        "Ventana: Outlook",
        "Texto: ana@x.com",
    ]


async def test_tool_returns_the_observation_after_acting():
    outcome = ActionOutcome(
        description="'click' sobre [Button] 'Guardar'",
        after=WindowSnapshot(title="Guardar como", elements=[_el("Nombre"), _el("", 1)], truncated=False),
    )
    controller = _FakeController(outcome)

    resultado = await UIActionTool(controller=controller).execute(accion="click", control="Guardar", ventana="Bloc de notas")

    assert resultado.success
    assert resultado.output.splitlines() == [
        "Hecho: 'click' sobre [Button] 'Guardar'.",
        "Después de la acción:",
        "Ventana activa: Guardar como",
        "[Button] Nombre",
    ]
    assert controller.calls == [("click", "Guardar", "Bloc de notas", None, None)]


async def test_tool_hides_secrets_in_the_observation_but_reports_success():
    outcome = ActionOutcome(
        description="x", after=WindowSnapshot(title="T", elements=[_el("ghp_" + "a" * 36)], truncated=False)
    )

    resultado = await UIActionTool(controller=_FakeController(outcome)).execute(accion="click", control="x")

    assert resultado.success
    assert "ghp_" not in resultado.output
    assert "sensible" in resultado.output


async def test_tool_reports_errors():
    controller = _FakeController(error=UIActionError("JARVIS no interactúa con campos de contraseña."))

    resultado = await UIActionTool(controller=controller).execute(accion="escribir", control="Clave", texto="x")

    assert not resultado.success
    assert "contraseña" in resultado.error


# --- hardening (revisión de seguridad) -------------------------------------------


async def test_act_requires_an_explicit_window(monkeypatch):
    # Sin ventana, "la activa" al actuar sería la de JARVIS (el usuario acaba
    # de hacer clic en Autorizar), no la que aprobó.
    with pytest.raises(UIActionError, match="Indica la ventana"):
        await _controller(monkeypatch, [_Control("Aceptar")]).act("click", "Aceptar", window="  ")


async def test_act_only_acts_on_exact_names_and_suggests_partials(monkeypatch):
    parecido = _Control("Guardar como")

    with pytest.raises(UIActionError, match="exactamente 'Guardar'.*Parecidos: \[Button\] 'Guardar como'"):
        await _controller(monkeypatch, [parecido]).act("click", "Guardar", window="App")
    assert parecido.calls == []


@pytest.mark.parametrize("nombre", ["Contraseña", "Password", "PIN", "Clave de acceso", "CVV"])
async def test_act_refuses_fields_that_look_like_passwords_by_name(monkeypatch, nombre):
    campo = _Control(nombre, control_type="Edit", is_edit=True)

    with pytest.raises(UIActionError, match="contraseña"):
        await _controller(monkeypatch, [campo]).act("escribir", nombre, window="App", text="1234")
    assert campo.calls == []


async def test_password_check_fails_closed_when_uia_cannot_tell(monkeypatch):
    campo = _Control("Código", control_type="Edit", is_edit=True)

    class _Roto(_Info):
        @property
        def element(self):
            raise RuntimeError("COM no disponible")

    campo.element_info = _Roto("Código", "Edit")

    with pytest.raises(UIActionError, match="contraseña"):
        await _controller(monkeypatch, [campo]).act("escribir", "Código", window="App", text="x")


class _NamedWindow:
    def __init__(self, title: str) -> None:
        self._title = title

    def window_text(self) -> str:
        return self._title


def test_find_unique_window_prefers_exact_and_refuses_ambiguous_titles(monkeypatch):
    ventanas = [_NamedWindow("Bloc de notas"), _NamedWindow("notas.txt - Bloc de notas"), _NamedWindow("Correo")]
    monkeypatch.setattr(UIController, "_list_windows", staticmethod(lambda: ventanas))
    controller = UIController()

    assert controller._find_unique_window("bloc de notas") is ventanas[0]
    assert controller._find_unique_window("Correo") is ventanas[2]
    with pytest.raises(UIActionError, match="coincide con 2 ventanas"):
        controller._find_unique_window("notas")
    with pytest.raises(UIActionError, match="ninguna ventana"):
        controller._find_unique_window("Banco")
