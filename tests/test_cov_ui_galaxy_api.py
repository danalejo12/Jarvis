"""Knowledge Galaxy de `JarvisWindow` (snapshot, detalle, apertura segura del
documento de origen) y el puente `_Api` expuesto a JavaScript."""
from __future__ import annotations

import asyncio
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from app.database.db import init_db
from app.knowledge.store import KnowledgeStore
from app.security.file_policy import FileAccessPolicy
from app.ui.window import JarvisWindow, _Api
from tests.test_galaxy import _node
from tests.test_ui_window import _attached_window_with_core, _core, _settings_with_log_dir


def _knowledge(tmp_path) -> SimpleNamespace:
    db = tmp_path / "knowledge.db"
    init_db(db)
    return SimpleNamespace(graph=KnowledgeStore(db), embeddings=None)


def _galaxy_window(tmp_path, *, settings: bool = True):
    knowledge = _knowledge(tmp_path)
    window, _ = _attached_window_with_core(
        _core(tmp_path),
        knowledge=knowledge,
        settings=_settings_with_log_dir(tmp_path) if settings else None,
    )
    return window, knowledge.graph


# --- snapshot ------------------------------------------------------------------


def test_empty_graph_explains_how_to_populate_it(tmp_path):
    window, _ = _galaxy_window(tmp_path)

    payload = window.get_galaxy()

    assert payload["nodes"] == []
    assert "ingiera" in payload["hint"]


def test_graph_with_content_returns_nodes_and_no_hint(tmp_path):
    window, store = _galaxy_window(tmp_path)
    jarvis = _node(store, "JARVIS")

    payload = window.get_galaxy({"maxNodes": 50, "depth": 1})

    assert [n["id"] for n in payload["nodes"]] == [jarvis.node_id]
    assert "hint" not in payload


def test_filter_matching_nothing_on_a_populated_graph_does_not_show_the_empty_hint(tmp_path):
    window, store = _galaxy_window(tmp_path)
    _node(store, "JARVIS")

    payload = window.get_galaxy({"query": "zzz-no-existe"})

    assert payload["nodes"] == []
    assert "hint" not in payload


def test_invalid_filters_return_a_readable_error_instead_of_raising(tmp_path):
    window, _ = _galaxy_window(tmp_path)

    payload = window.get_galaxy({"depth": "profundo"})

    assert payload["empty"] is True
    assert payload["error"].startswith("Filtros inválidos:")


def test_node_detail_search_and_similar_use_the_real_builder(tmp_path):
    window, store = _galaxy_window(tmp_path)
    jarvis = _node(store, "JARVIS")

    assert window.get_galaxy_node(jarvis.node_id)["label"] == "JARVIS"
    assert window.get_galaxy_node("no-existe") is None
    assert [r["id"] for r in window.search_galaxy("JARV")] == [jarvis.node_id]
    similar = window.get_similar_nodes(jarvis.node_id)
    assert similar["results"] == []


def test_knowledge_has_content_is_false_without_knowledge_or_when_the_query_fails(tmp_path):
    window, _ = _attached_window_with_core(_core(tmp_path))
    assert window._knowledge_has_content() is False

    def _broken() -> int:
        raise RuntimeError("db bloqueada")

    window._knowledge = SimpleNamespace(graph=SimpleNamespace(count_nodes=_broken))
    assert window._knowledge_has_content() is False


# --- open_source_document ---------------------------------------------------------


class _StubGalaxy:
    def __init__(self, detail: dict[str, Any] | None) -> None:
        self.detail = detail

    def node_detail(self, node_id: str) -> dict[str, Any] | None:
        return self.detail


def _doc_window(tmp_path, detail: dict[str, Any] | None, opened: list[Path], monkeypatch):
    window, _ = _attached_window_with_core(_core(tmp_path), settings=_settings_with_log_dir(tmp_path))
    window._galaxy = _StubGalaxy(detail)
    monkeypatch.setattr(JarvisWindow, "_open_with_system", staticmethod(opened.append))
    return window


def test_open_source_document_opens_an_allowed_file(tmp_path, monkeypatch):
    doc = tmp_path / "arq.md"
    doc.write_text("# Arq", encoding="utf-8")
    opened: list[Path] = []
    window = _doc_window(tmp_path, {"sourceLocator": f" {doc} ", "sourceType": "document"}, opened, monkeypatch)

    result = window.open_source_document("n1")

    assert result == {"ok": True, "path": str(doc.resolve())}
    assert opened == [doc.resolve()]


@pytest.mark.parametrize(
    "detail,fragment",
    [
        (None, "ya no existe"),
        ({"sourceLocator": "  ", "sourceType": "document"}, "no tiene una fuente"),
        ({"sourceLocator": "Conversaciones/x", "sourceType": "conversation", "source": "chat"}, "«chat»"),
    ],
)
def test_open_source_document_refuses_nodes_without_a_disk_file(tmp_path, monkeypatch, detail, fragment):
    opened: list[Path] = []
    window = _doc_window(tmp_path, detail, opened, monkeypatch)

    result = window.open_source_document("n1")

    assert result["ok"] is False and fragment in result["error"]
    assert opened == []


def test_open_source_document_refuses_paths_outside_the_allow_list(tmp_path, monkeypatch):
    opened: list[Path] = []
    fuera = tmp_path.parent / "fuera.md"
    window = _doc_window(tmp_path, {"sourceLocator": str(fuera), "sourceType": "document"}, opened, monkeypatch)

    result = window.open_source_document("n1")

    assert result["ok"] is False and "fuera de los directorios permitidos" in result["error"]
    assert opened == []


def test_open_source_document_reports_invalid_paths(tmp_path, monkeypatch):
    opened: list[Path] = []
    window = _doc_window(tmp_path, {"sourceLocator": "x.md", "sourceType": "code"}, opened, monkeypatch)

    def _bad(self, raw):
        raise OSError("nombre inválido")

    monkeypatch.setattr(FileAccessPolicy, "resolve", _bad)

    assert window.open_source_document("n1") == {"ok": False, "error": "Ruta inválida: nombre inválido"}


def test_open_source_document_reports_missing_files(tmp_path, monkeypatch):
    opened: list[Path] = []
    window = _doc_window(
        tmp_path, {"sourceLocator": str(tmp_path / "borrado.md"), "sourceType": "document"}, opened, monkeypatch
    )

    result = window.open_source_document("n1")

    assert result["ok"] is False and "ya no está" in result["error"]


def test_open_source_document_never_opens_executables(tmp_path, monkeypatch):
    exe = tmp_path / "setup.EXE"
    exe.write_bytes(b"MZ")
    opened: list[Path] = []
    window = _doc_window(tmp_path, {"sourceLocator": str(exe), "sourceType": "vault_note"}, opened, monkeypatch)

    result = window.open_source_document("n1")

    assert result == {"ok": False, "error": "No abro archivos '.EXE' desde la galaxia por seguridad."}
    assert opened == []


def test_open_source_document_reports_os_open_failures(tmp_path, monkeypatch):
    doc = tmp_path / "notas.txt"
    doc.write_text("x", encoding="utf-8")
    window, _ = _attached_window_with_core(_core(tmp_path), settings=_settings_with_log_dir(tmp_path))
    window._galaxy = _StubGalaxy({"sourceLocator": str(doc), "sourceType": "document"})

    def _fail(path):
        raise OSError("sin app asociada")

    monkeypatch.setattr(JarvisWindow, "_open_with_system", staticmethod(_fail))

    assert window.open_source_document("n1") == {"ok": False, "error": "El sistema no pudo abrirlo: sin app asociada"}


def test_open_source_document_needs_knowledge_and_settings(tmp_path):
    sin_nada, _ = _attached_window_with_core(_core(tmp_path))
    assert "no está disponible" in sin_nada.open_source_document("n1")["error"]

    sin_settings, _ = _galaxy_window(tmp_path, settings=False)
    assert "Sin configuración" in sin_settings.open_source_document("n1")["error"]


# --- _open_with_system ---------------------------------------------------------


def test_open_with_system_uses_startfile_when_available(monkeypatch):
    calls: list[str] = []
    popen: list[Any] = []
    monkeypatch.setattr(os, "startfile", calls.append, raising=False)
    monkeypatch.setattr(subprocess, "Popen", popen.append)

    JarvisWindow._open_with_system(Path("C:/docs/a.md"))

    assert calls == [str(Path("C:/docs/a.md"))]
    assert popen == []


@pytest.mark.parametrize("platform,command", [("darwin", "open"), ("linux", "xdg-open")])
def test_open_with_system_falls_back_to_the_desktop_opener(monkeypatch, platform, command):
    popen: list[Any] = []
    monkeypatch.delattr(os, "startfile", raising=False)
    monkeypatch.setattr(sys, "platform", platform)
    monkeypatch.setattr(subprocess, "Popen", popen.append)

    JarvisWindow._open_with_system(Path("/docs/a.md"))

    assert popen == [[command, str(Path("/docs/a.md"))]]


# --- _Api: puente JS -> Python ---------------------------------------------------


class _RecordingWindow:
    """Registra cada llamada que `_Api` reenvía y devuelve un valor marcado."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple]] = []
        self._loop: asyncio.AbstractEventLoop | None = None
        self._controller = SimpleNamespace(
            toggle_listening_mode=lambda enabled: self.calls.append(("toggle_listening_mode", (enabled,))),
            new_chat=lambda: self.calls.append(("new_chat", ())),
        )

    def __getattr__(self, name: str):
        if name.startswith("_"):
            raise AttributeError(name)

        def _method(*args):
            self.calls.append((name, args))
            return f"{name}-result"

        return _method

    async def toggle_automation(self, nombre: str, habilitada: bool) -> str:
        self.calls.append(("toggle_automation", (nombre, habilitada)))
        return "ok"

    async def run_workflow(self, nombre: str) -> None:
        self.calls.append(("run_workflow", (nombre,)))


_FORWARDED = [
    # (método de _Api, args, método de la ventana, ¿devuelve el resultado?)
    ("submit_text", ("hola",), "submit_text", False),
    ("quick_command", ("hola",), "quick_command", False),
    ("respond_confirmation", ("r1", True), "respond_confirmation", False),
    ("cancel_confirmation", ("r1",), "cancel_confirmation", False),
    ("get_provider_status", (), "get_provider_status", True),
    ("get_system_status", (), "get_system_status", True),
    ("get_hardware_metrics", (), "get_hardware_metrics", True),
    ("get_tools", (), "get_tools", True),
    ("get_memory_summary", (), "get_memory_summary", True),
    ("get_automations", (), "get_automations", True),
    ("get_workflows", (), "get_workflows", True),
    ("get_agents", (), "get_agents", True),
    ("enable_autostart", (), "enable_autostart", True),
    ("disable_autostart", (), "disable_autostart", True),
    ("is_autostart_enabled", (), "is_autostart_enabled", True),
    ("mark_autostart_prompted", (), "mark_autostart_prompted", False),
    ("get_galaxy", ({"query": "x"},), "get_galaxy", True),
    ("get_galaxy_node", ("n1",), "get_galaxy_node", True),
    ("search_galaxy", ("x",), "search_galaxy", True),
    ("open_source_document", ("n1",), "open_source_document", True),
    ("get_similar_nodes", ("n1",), "get_similar_nodes", True),
    ("start_task", ("tarea",), "start_task", True),
    ("cancel_current_task", (), "cancel_current_task", True),
    ("provide_task_input", ("sí",), "provide_task_input", True),
    ("get_current_task", (), "get_current_task", True),
    ("get_recent_tasks", (), "get_recent_tasks", True),
    ("get_recent_activity", (), "get_recent_activity", True),
    ("list_workspace_files", ("C:/w",), "list_workspace_files", True),
    ("set_tool_enabled", ("echo", False), "set_tool_enabled", False),
    ("oc_start_session", ("C:/p", "t"), "oc_start_session", True),
    ("oc_get_sessions", (), "oc_get_sessions", True),
    ("oc_cancel_session", ("oc1",), "oc_cancel_session", True),
    ("oc_get_log", ("oc1", 7), "oc_get_log", True),
    ("oc_browse_folder", (), "oc_browse_folder", True),
]


@pytest.mark.parametrize("api_name,args,target,returns", _FORWARDED)
def test_api_forwards_each_call_to_the_window(api_name, args, target, returns):
    recorder = _RecordingWindow()
    api = _Api(recorder)  # type: ignore[arg-type]

    result = getattr(api, api_name)(*args)

    assert recorder.calls == [(target, args)]
    assert result == (f"{target}-result" if returns else None)


def test_api_oc_get_log_defaults_the_tail():
    recorder = _RecordingWindow()
    _Api(recorder).oc_get_log("oc1")  # type: ignore[arg-type]
    assert recorder.calls == [("oc_get_log", ("oc1", 50))]


def test_api_list_workspace_files_defaults_to_the_workspace_root():
    recorder = _RecordingWindow()
    _Api(recorder).list_workspace_files()  # type: ignore[arg-type]
    assert recorder.calls == [("list_workspace_files", ("",))]


def test_api_routes_listening_and_new_chat_through_the_controller():
    recorder = _RecordingWindow()
    api = _Api(recorder)  # type: ignore[arg-type]

    api.toggle_listening(True)
    api.toggle_listening()
    api.new_chat()

    assert recorder.calls == [("toggle_listening_mode", (True,)), ("toggle_listening_mode", (None,)), ("new_chat", ())]


def test_api_async_actions_are_dropped_before_the_backend_loop_exists():
    recorder = _RecordingWindow()
    api = _Api(recorder)  # type: ignore[arg-type]

    assert api.toggle_automation("Resumen", True) is None
    assert api.run_workflow("Diario") is None
    assert recorder.calls == []


async def test_api_async_actions_are_scheduled_on_the_backend_loop():
    recorder = _RecordingWindow()
    recorder._loop = asyncio.get_running_loop()
    api = _Api(recorder)  # type: ignore[arg-type]

    api.toggle_automation("Resumen", False)
    api.run_workflow("Diario")
    for _ in range(5):
        await asyncio.sleep(0)

    assert recorder.calls == [("toggle_automation", ("Resumen", False)), ("run_workflow", ("Diario",))]


def test_galaxy_endpoints_are_honest_without_a_knowledge_layer(tmp_path):
    window, _ = _attached_window_with_core(_core(tmp_path))

    payload = window.get_galaxy({"query": "x"})
    assert payload["empty"] is True and payload["nodes"] == []
    assert "no está disponible" in payload["unavailable"]
    assert window.get_galaxy_node("n1") is None
    assert window.search_galaxy("x") == []
    similar = window.get_similar_nodes("n1")
    assert similar["available"] is False and similar["results"] == []
