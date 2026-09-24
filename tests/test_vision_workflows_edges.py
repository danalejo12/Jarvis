"""Casos borde de visión, ComputerAgent y workflows: errores, límites y
ramas que los tests de cada módulo no recorren (llevan esos módulos al 100%
de cobertura)."""

from __future__ import annotations

import asyncio
import sys
import types
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from app.database.db import connect
from app.tools.computer import UIActionTool, _describe
from app.tools.vision import ReadTextTool, ReadUITool
from app.tools.workflows import CreateWorkflowTool, ListWorkflowsTool, RunWorkflowTool, WorkflowHistoryTool
from app.vision import ui_actions
from app.vision.camera import CameraCapture, CameraUnavailableError
from app.vision.ocr import LocalOCR, OCRUnavailableError
from app.vision.ui_actions import UIActionError, UIController
from app.vision.ui_tree import UIElement, UIInspectionError, UIInspector, WindowSnapshot
from app.workflows.history import StepRecord, WorkflowHistory, WorkflowRun
from app.workflows.models import WorkflowDefinitionError, parse_workflow
from app.workflows.runner import WorkflowRunner, summarize
from app.workflows.scheduler import WorkflowScheduler
from app.workflows.storage import WorkflowStore
from app.workflows.templating import TemplateRenderError, evaluate, render
from tests.test_camera import _FakeVideoCapture, _install_fake_cv2
from tests.test_ui_actions import _Control, _controller
from tests.test_workflows import _FakeConfirmation, _FakeCore, _FakeRouter, _ok

# --- tools de visión / computer ------------------------------------------------


def test_confirmation_details_of_vision_and_computer_tools():
    read_text = ReadTextTool(screen_capture=object(), ocr=object(), camera=object())
    read_ui = ReadUITool(inspector=object())
    action = UIActionTool(controller=object())

    assert "cámara" in read_text.confirmation_details({"fuente": "camara"})
    assert "pantalla completa" in read_text.confirmation_details({})
    assert read_ui.confirmation_details({}).endswith("la ventana activa")
    assert read_ui.confirmation_details({"titulo": "Correo"}).endswith("Correo")
    assert "Texto:" not in action.confirmation_details({"accion": "click", "control": "OK", "ventana": "App"})


async def test_read_text_reports_capture_errors():
    class _BrokenScreen:
        async def capture_screen(self) -> bytes:
            raise RuntimeError("pantalla bloqueada")

    resultado = await ReadTextTool(screen_capture=_BrokenScreen(), ocr=object()).execute()

    assert not resultado.success
    assert "No se pudo capturar la pantalla: pantalla bloqueada" in resultado.error


def test_describe_marks_truncated_snapshots():
    muchos = [UIElement("Button", f"b{i}", "", (0, 0, 10, 10), 1) for i in range(45)]

    texto = _describe(WindowSnapshot(title="App", elements=muchos, truncated=False))

    assert texto.count("[Button]") == 40
    assert texto.endswith("usa leer_interfaz para verlos todos)")


# --- cámara / OCR --------------------------------------------------------------


async def test_camera_reports_encoding_failures(monkeypatch):
    capture = _FakeVideoCapture(opened=True, frame=object())
    _install_fake_cv2(monkeypatch, capture, encode_ok=False)

    with pytest.raises(CameraUnavailableError, match="codificar"):
        await CameraCapture().capture_frame()
    assert capture.released


async def test_ocr_reports_model_loading_failures(monkeypatch):
    fake = types.ModuleType("rapidocr")

    def _boom():
        raise RuntimeError("onnxruntime roto")

    fake.RapidOCR = _boom
    monkeypatch.setitem(sys.modules, "rapidocr", fake)

    with pytest.raises(OCRUnavailableError, match="no pudo cargar sus modelos: onnxruntime roto"):
        await LocalOCR().read(b"img")


# --- ui_tree: búsqueda real de ventanas (pywinauto/win32gui simulados) ----------


class _Win:
    def __init__(self, title: str) -> None:
        self._title = title

    def window_text(self) -> str:
        return self._title

    def wrapper_object(self):
        return self


def _install_fake_desktop(monkeypatch, windows: list[_Win], foreground: int = 0, error: Exception | None = None):
    handles: list[int] = []

    class _Desktop:
        def __init__(self, backend: str) -> None:
            assert backend == "uia"

        def windows(self):
            if error is not None:
                raise error
            return windows

        def window(self, handle: int):
            handles.append(handle)
            return windows[0]

    pywinauto = types.ModuleType("pywinauto")
    pywinauto.Desktop = _Desktop
    win32gui = types.ModuleType("win32gui")
    win32gui.GetForegroundWindow = lambda: foreground
    monkeypatch.setitem(sys.modules, "pywinauto", pywinauto)
    monkeypatch.setitem(sys.modules, "win32gui", win32gui)
    return handles


def test_find_window_by_title_is_case_insensitive(monkeypatch):
    ventanas = [_Win("Correo"), _Win("Configuración")]
    _install_fake_desktop(monkeypatch, ventanas)

    assert UIInspector._find_window("configura") is ventanas[1]
    with pytest.raises(UIInspectionError, match="ninguna ventana con título 'Banco'"):
        UIInspector._find_window("Banco")


def test_find_window_without_title_uses_the_foreground_window(monkeypatch):
    ventanas = [_Win("Activa")]
    handles = _install_fake_desktop(monkeypatch, ventanas, foreground=4242)

    assert UIInspector._find_window(None) is ventanas[0]
    assert handles == [4242]


def test_find_window_reports_no_active_window_and_com_errors(monkeypatch):
    _install_fake_desktop(monkeypatch, [_Win("x")], foreground=0)
    with pytest.raises(UIInspectionError, match="No hay ninguna ventana activa"):
        UIInspector._find_window(None)

    _install_fake_desktop(monkeypatch, [], error=RuntimeError("COM caído"))
    with pytest.raises(UIInspectionError, match="UI Automation no pudo leer la ventana: COM caído"):
        UIInspector._find_window("x")


def test_find_window_says_how_to_install_pywinauto(monkeypatch):
    monkeypatch.setitem(sys.modules, "pywinauto", None)

    with pytest.raises(UIInspectionError, match=r"pip install -e \"\.\[vision\]\""):
        UIInspector._find_window("x")


# --- ui_actions -----------------------------------------------------------------


def test_list_windows_uses_pywinauto_and_explains_when_missing(monkeypatch):
    ventanas = [_Win("A")]
    _install_fake_desktop(monkeypatch, ventanas)
    assert UIController._list_windows() == ventanas

    monkeypatch.setitem(sys.modules, "pywinauto", None)
    with pytest.raises(UIActionError, match="Falta pywinauto"):
        UIController._list_windows()


async def test_act_rejects_empty_control_names(monkeypatch):
    with pytest.raises(UIActionError, match="Falta el nombre del control"):
        await _controller(monkeypatch, [_Control("OK")]).act("click", "   ", window="App")


async def test_act_ignores_unnamed_invisible_and_vanishing_controls(monkeypatch):
    class _Vanishing:
        @property
        def element_info(self):
            raise RuntimeError("desapareció")

    oculto = _Control("OK")
    oculto.element_info.visible = False
    visible = _Control("OK")
    controller = _controller(monkeypatch, [_Control(""), oculto, _Vanishing(), visible])

    await controller.act("click", "OK", window="App")

    assert visible.calls == [("invoke",)] and oculto.calls == []


async def test_act_still_reports_success_when_the_after_snapshot_fails(monkeypatch):
    controller = _controller(monkeypatch, [_Control("OK")])

    def _fail(title):
        raise UIInspectionError("ventana cerrada")

    controller._inspect_sync = _fail  # type: ignore[method-assign]

    resultado = await controller.act("click", "OK", window="App")

    assert resultado.after.title == "(no se pudo leer la ventana activa)"


# --- workflows: DSL, plantillas, storage ----------------------------------------


@pytest.mark.parametrize(
    ("yaml_text", "error"),
    [
        ("- a\n- b", "objeto YAML"),
        ("nombre: x\nentradas: [a]\npasos:\n  - {id: a, prompt: x}", "'entradas' debe ser un mapa"),
        ("nombre: x\npasos:\n  - solo_texto", "debe ser un objeto"),
        ("nombre: x\npasos:\n  - {id: a, tool: t, args: [1]}", "'args' debe ser un mapa"),
        # YAML 1.1 lee Off/No/Yes/On como booleanos: el error lo tiene que decir.
        ("nombre: Off\npasos:\n  - {id: a, prompt: x}", "entre comillas"),
    ],
)
def test_parse_workflow_rejects_malformed_structures(yaml_text, error):
    with pytest.raises(WorkflowDefinitionError, match=error):
        parse_workflow(yaml_text)


def test_evaluate_and_render_report_template_errors():
    with pytest.raises(TemplateRenderError, match="Condición inválida"):
        evaluate("pasos.a.output ==", {"pasos": {}})
    with pytest.raises(TemplateRenderError, match="demasiado largo"):
        render("{{ x }}{{ x }}", {"x": "a" * 150_000})


def test_store_skips_rows_that_are_no_longer_valid(tmp_path):
    db = tmp_path / "jarvis.db"
    store = WorkflowStore(db)
    with connect(db) as conn:
        conn.execute(
            "INSERT INTO workflow_definitions VALUES ('roto', 'Roto', 'nombre: Roto\npasos: []', '2026-01-01')"
        )
        conn.commit()

    assert store.list() == []
    assert store.get("roto") is None


# --- workflows: tools -------------------------------------------------------------


async def test_workflow_tools_edge_cases(tmp_path):
    store = WorkflowStore(tmp_path / "jarvis.db")
    history = WorkflowHistory(tmp_path / "jarvis.db")
    create = CreateWorkflowTool(store, available_tools=lambda: [])

    assert (await ListWorkflowsTool(store).execute()).output == "No hay workflows guardados."
    assert (await WorkflowHistoryTool(history).execute()).output == "No hay ejecuciones registradas."
    assert "Definición:\nnombre: x" in create.confirmation_details({"yaml": "nombre: x"})
    invalido = await create.execute(yaml="nombre: x")
    assert not invalido.success and invalido.error.startswith("Workflow inválido")

    store.save(parse_workflow('nombre: "Off"\nhabilitado: false\npasos:\n  - {id: a, prompt: x}\n'))
    listado = await ListWorkflowsTool(store).execute()
    assert "Off [deshabilitado]" in listado.output and "entradas" not in listado.output
    apagado = await RunWorkflowTool(store, runner_factory=lambda: None).execute(nombre="off")
    assert not apagado.success and "deshabilitado" in apagado.error


# --- workflows: runner --------------------------------------------------------------


def _runner(tmp_path, core, **kwargs) -> WorkflowRunner:
    kwargs.setdefault("confirmation", _FakeConfirmation(True))
    return WorkflowRunner(
        core_factory=lambda: core, history=WorkflowHistory(tmp_path / "jarvis.db"), retry_delay_seconds=0, **kwargs
    )


async def test_runner_notifies_each_step(tmp_path):
    runner = _runner(tmp_path, _FakeCore(_FakeRouter({"t": [_ok("x")]})))
    vistos: list[str] = []

    async def on_step(run, record):
        vistos.append(record.id)

    runner.on_step = on_step
    await runner.run(parse_workflow("nombre: w\npasos:\n  - {id: a, tool: t}\n  - {id: b, prompt: y}\n"))

    assert vistos == ["a", "b"]


async def test_runner_fails_steps_with_broken_conditions(tmp_path):
    wf = parse_workflow("nombre: w\npasos:\n  - {id: a, prompt: x, si: 'entradas.nope ==='}\n")

    run = await _runner(tmp_path, _FakeCore(_FakeRouter({}))).run(wf)

    assert run.status == "failed" and "Condición inválida" in run.steps[0].error


async def test_runner_step_timeout_and_unexpected_exceptions(tmp_path):
    class _Core(_FakeCore):
        async def think(self, user_input: str) -> str:
            if user_input == "lento":
                await asyncio.sleep(5)
            raise RuntimeError("proveedor caído")

    wf = parse_workflow(
        "nombre: w\npasos:\n"
        "  - {id: a, prompt: lento, si_falla: continue}\n"
        "  - {id: b, prompt: roto, si_falla: continue}\n"
    )

    run = await _runner(tmp_path, _Core(_FakeRouter({})), step_timeout_seconds=0.05).run(wf)

    assert "timeout" in run.steps[0].error
    assert run.steps[1].error == "RuntimeError: proveedor caído"


async def test_runner_treats_unanswered_approvals_as_rejected(tmp_path):
    class _Silent:
        async def confirm(self, message: str) -> bool:
            await asyncio.sleep(5)
            return True

    wf = parse_workflow("nombre: w\npasos:\n  - {id: ok, aprobacion: '¿Sigo?'}\n")

    run = await _runner(tmp_path, _FakeCore(_FakeRouter({})), confirmation=_Silent(), approval_timeout_seconds=0.05).run(wf)

    assert run.status == "rejected"


async def test_runner_rejects_unknown_inputs_and_truncates_huge_outputs(tmp_path):
    wf = parse_workflow("nombre: w\npasos:\n  - {id: a, tool: t}\n")
    runner = _runner(tmp_path, _FakeCore(_FakeRouter({"t": [_ok("x" * 10_000)]})))

    desconocida = await runner.run(wf, {"zzz": 1})
    grande = await runner.run(wf)

    assert desconocida.status == "failed" and "Entradas desconocidas: zzz" in desconocida.error
    assert grande.steps[0].output.endswith("… (recortado)") and len(grande.steps[0].output) < 4100


def test_summarize_shortens_long_step_details():
    run = WorkflowRun(
        run_id="r", workflow="w", trigger="manual", status="success", started_at="t",
        steps=[StepRecord(id="a", status="ok", output="y" * 500)],
    )

    assert summarize(run).splitlines()[1] == "  ✓ a: " + "y" * 200 + "…"


# --- workflows: scheduler -------------------------------------------------------------


async def test_scheduler_handles_naive_history_times_crashing_runs_and_no_listener(tmp_path):
    db = tmp_path / "jarvis.db"
    store = WorkflowStore(db)
    history = WorkflowHistory(db)
    store.save(parse_workflow("nombre: Hecho\ntrigger: daily@08:00\npasos:\n  - {id: a, prompt: x}\n"))
    store.save(parse_workflow("nombre: Roto\ntrigger: daily@08:00\npasos:\n  - {id: a, prompt: x}\n"))
    store.save(parse_workflow("nombre: Ok\ntrigger: daily@08:00\npasos:\n  - {id: a, prompt: x}\n"))
    # Historial viejo sin zona horaria: no debe romper la comparación con un `now` con zona.
    history.save(WorkflowRun(run_id="h", workflow="Hecho", trigger="programado", status="success",
                             started_at="2026-09-24T08:30:00"))

    class _Runner:
        def __init__(self) -> None:
            self.corridos: list[str] = []

        async def run(self, workflow, *, trigger, now):
            self.corridos.append(workflow.name)
            if workflow.name == "Roto":
                raise RuntimeError("explotó")
            return WorkflowRun(run_id="x", workflow=workflow.name, trigger=trigger, status="success", started_at="t")

    runner = _Runner()
    scheduler = WorkflowScheduler(store, runner, history)  # sin on_result

    await scheduler.check_once(datetime(2026, 9, 24, 9, 0, tzinfo=ZoneInfo("UTC")))

    assert runner.corridos == ["Ok", "Roto"]  # "Hecho" ya corrió hoy; "Roto" no frena a los demás
