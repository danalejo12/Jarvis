"""Telegram como cowork: confirmación sin deadlock, cola/cancelación,
progreso, envío de archivos generados y respuestas por voz."""

from __future__ import annotations

import asyncio
import os
import sys
import time
import types

import pytest

import app.interfaces.telegram as tg_module
from app.application.events import Event, EventBus
from app.interfaces.telegram import (
    TelegramConfirmationProvider,
    TelegramInterface,
    extract_artifacts,
    speech_text,
)


class _Status:
    def __init__(self, text: str) -> None:
        self.text = text
        self.edits: list[str] = []

    async def edit_text(self, text: str) -> None:
        self.edits.append(text)


class _Chat:
    def __init__(self) -> None:
        self.actions: list[str] = []

    async def send_action(self, action):
        self.actions.append(action)


class _Msg:
    def __init__(self, text: str = "hola") -> None:
        self.text = text
        self.voice = None
        self.chat = _Chat()
        self.replies: list[str] = []
        self.photos: list[str] = []
        self.documents: list[str] = []
        self.voices: list[bytes] = []

    async def reply_text(self, text, **kwargs):
        self.replies.append(text)
        return _Status(text)

    async def reply_photo(self, photo, caption=None):
        self.photos.append(caption)

    async def reply_document(self, document, filename=None):
        self.documents.append(filename)

    async def reply_voice(self, voice):
        self.voices.append(voice.read())


def _update(text: str = "hola"):
    return types.SimpleNamespace(
        effective_user=types.SimpleNamespace(id=1, first_name="Ana"), message=_Msg(text)
    )


class _Controller:
    def __init__(self, handler) -> None:
        self.events = EventBus()
        self._handler = handler
        self.sent: list[str] = []

    async def send_message(self, text):
        self.sent.append(text)
        return await self._handler(self, text)


def _iface(ctrl, **kw) -> TelegramInterface:
    return TelegramInterface("T", ctrl, allowed_users={1}, **kw)


# --- confirmación -----------------------------------------------------------


class _Bot:
    def __init__(self) -> None:
        self.sent: list[dict] = []

    async def send_message(self, **kwargs):
        self.sent.append(kwargs)


class _Query:
    def __init__(self, data: str, user_id: int = 1) -> None:
        self.data = data
        self.from_user = types.SimpleNamespace(id=user_id)
        self.message = types.SimpleNamespace(text="Permiso requerido")
        self.answers: list[str] = []
        self.edited: list[str] = []

    async def answer(self, text, show_alert=False):
        self.answers.append(text)

    async def edit_message_text(self, text):
        self.edited.append(text)


@pytest.fixture
def fake_telegram(monkeypatch):
    pkg = types.ModuleType("telegram")
    pkg.InlineKeyboardButton = lambda text, callback_data: (text, callback_data)
    pkg.InlineKeyboardMarkup = lambda rows: rows
    monkeypatch.setitem(sys.modules, "telegram", pkg)
    return pkg


async def test_confirmation_resolves_while_turn_waits(fake_telegram):
    """Regresión: el clic en Confirmar debe resolverse aunque el turno que
    pidió la confirmación siga en curso (antes: deadlock)."""
    provider = TelegramConfirmationProvider({1})
    bot = _Bot()
    provider.attach(bot)

    async def turno(ctrl, text):
        aprobado = await provider.confirm_tool(
            tool_name="ejecutar_codigo", description="d", risk_level=None,
            risk_label="MEDIO", details="x" * 5000, parameters={},
        )
        return "hecho" if aprobado else "denegado"

    iface = _iface(_Controller(turno))
    upd = _update()
    tarea = asyncio.create_task(iface._process(upd, "corré esto", by_voice=False))
    for _ in range(50):
        if bot.sent:
            break
        await asyncio.sleep(0.01)
    assert len(bot.sent[0]["text"]) < 4096  # detalles largos recortados
    data = bot.sent[0]["reply_markup"][0][0][1]
    query = _Query(data)
    await provider.resolve_callback(query)
    await asyncio.wait_for(tarea, timeout=2)

    assert "hecho" in upd.message.replies
    assert query.answers == ["Confirmado."] and "✅ Confirmado" in query.edited[0]


@pytest.mark.parametrize("approve", [True, False])
async def test_remote_permission_gates_real_code(fake_telegram, tmp_path, approve):
    from app.security.permissions import PermissionManager
    from app.tools.code_runner import build_code_tools
    from app.tools.router import ToolRouter

    provider = TelegramConfirmationProvider({1})
    bot = _Bot()
    provider.attach(bot)
    records = []
    audit = types.SimpleNamespace(record=lambda **kw: records.append(kw))
    manager = PermissionManager(provider, audit, confirm_medium_risk=False)
    router = ToolRouter(permission_manager=manager)
    run, _, _ = build_code_tools(tmp_path)
    router.register(run)
    marker = tmp_path / "jarvis_code" / "permiso" / "confirmado.txt"

    async def turn(ctrl, text):
        result = await router.execute("ejecutar_codigo", {"lenguaje": "python", "proyecto": "permiso", "codigo": "from pathlib import Path\nPath('confirmado.txt').write_text('42')\nprint(42)"})
        return str(result.output or result.error)

    update = _update()
    pending = asyncio.create_task(_iface(_Controller(turn))._process(update, "prueba", by_voice=False))
    try:
        for _ in range(50):
            if bot.sent:
                break
            await asyncio.sleep(0.01)
        assert bot.sent and not marker.exists()
        callback = bot.sent[0]["reply_markup"][0][0 if approve else 1][1]
        await provider.resolve_callback(_Query(callback))
        await asyncio.wait_for(pending, timeout=5)
        assert marker.exists() is approve
        assert records[-1]["authorized"] is approve
        if approve:
            assert marker.read_text() == "42"
    finally:
        if not pending.done():
            pending.cancel()
            await asyncio.gather(pending, return_exceptions=True)


async def test_confirmation_rejects_second_click_and_strangers(fake_telegram):
    provider = TelegramConfirmationProvider({1})
    provider.attach(_Bot())
    pendiente = asyncio.create_task(provider.confirm("¿seguro?"))
    await asyncio.sleep(0)
    request_id = next(iter(provider._pending))

    extrano = _Query(f"jarvis-confirm:{request_id}:yes", user_id=99)
    await provider.resolve_callback(extrano)
    assert extrano.answers == ["No autorizado o vencido."]

    await provider.resolve_callback(_Query(f"jarvis-confirm:{request_id}:no"))
    assert await pendiente is False


# --- cola, cancelación y estado --------------------------------------------


async def test_cancel_stops_current_task_and_status_reports_it():
    empezo = asyncio.Event()

    async def lento(ctrl, text):
        empezo.set()
        await asyncio.sleep(10)
        return "nunca"

    iface = _iface(_Controller(lento))
    upd = _update("tarea larga")
    tarea = asyncio.create_task(iface._process(upd, "tarea larga", by_voice=False))
    await empezo.wait()
    assert "tarea larga" in iface._status_text()

    iface._current.cancel()
    await asyncio.wait_for(tarea, timeout=2)
    assert upd.message.replies[-1] == "🛑 Tarea cancelada."
    assert iface._status_text().startswith("✅ Libre")


async def test_second_message_is_queued_not_lost():
    liberar = asyncio.Event()

    async def handler(ctrl, text):
        if text == "uno":
            await liberar.wait()
        return f"ok {text}"

    ctrl = _Controller(handler)
    iface = _iface(ctrl)
    u1, u2 = _update("uno"), _update("dos")
    t1 = asyncio.create_task(iface._process(u1, "uno", by_voice=False))
    await asyncio.sleep(0.01)
    t2 = asyncio.create_task(iface._process(u2, "dos", by_voice=False))
    await asyncio.sleep(0.01)
    assert "en cola" in u2.message.replies[0]
    liberar.set()
    await asyncio.wait_for(asyncio.gather(t1, t2), timeout=2)
    assert ctrl.sent == ["uno", "dos"]
    assert u2.message.replies[-1] == "ok dos"


# --- progreso y archivos ----------------------------------------------------


async def test_progress_message_and_generated_files_are_sent(tmp_path):
    grafico = tmp_path / "grafico.png"
    informe = tmp_path / "informe.pdf"

    async def handler(ctrl, text):
        ctrl.events.publish(Event("tool.started", {"tool": "ejecutar_codigo"}))
        grafico.write_bytes(b"png")
        informe.write_bytes(b"pdf")
        ctrl.events.publish(Event("tool.finished", {"tool": "ejecutar_codigo", "success": True,
                                                   "result": f"Archivos generados:\n{grafico}"}))
        return f"Listo, también dejé el informe en {informe}."

    iface = _iface(_Controller(handler))
    upd = _update()
    await iface._process(upd, "graficá", by_voice=False)

    assert upd.message.replies[0].startswith("⚙️ Trabajando")
    assert "Ejecutando código" in upd.message.replies[0]
    assert upd.message.photos == ["grafico.png"]
    assert upd.message.documents == ["informe.pdf"]


def test_extract_artifacts_ignores_old_and_missing_files(tmp_path):
    viejo = tmp_path / "viejo.png"
    viejo.write_bytes(b"x")
    os.utime(viejo, (time.time() - 3600, time.time() - 3600))
    nuevo = tmp_path / "nuevo.csv"
    nuevo.write_text("a,b")
    texto = f"{viejo}\n{nuevo}\n{tmp_path / 'fantasma.pdf'}\n{nuevo}"
    assert extract_artifacts([texto], since=time.time() - 60) == [nuevo.resolve()]


def test_auto_artifacts_respect_workspace_policy(tmp_path):
    from app.security.file_policy import FileAccessPolicy

    workspace = tmp_path / "workspace"
    workspace.mkdir()
    safe = workspace / "grafico.png"
    safe.write_bytes(b"image")
    private = tmp_path / "privado.txt"
    private.write_text("private")
    policy = FileAccessPolicy((workspace,))
    assert extract_artifacts([f"{safe}\n{private}"], time.time() - 60, policy) == [safe.resolve()]


# --- voz --------------------------------------------------------------------


def test_speech_text_removes_code_urls_and_markdown():
    texto = speech_text("**Hola** mirá https://x.com y C:\\a\\b.png\n```py\nprint(1)\n```\nfin")
    assert "https" not in texto and "b.png" not in texto and "print" not in texto and "*" not in texto
    assert texto.startswith("Hola mirá") and texto.endswith("fin")


async def test_voice_reply_when_user_spoke_or_voice_mode(monkeypatch):
    async def fake_synth(text, voice):
        return b"MP3:" + text.encode()

    monkeypatch.setattr(tg_module, "synthesize_voice", fake_synth)

    async def handler(ctrl, text):
        return "Todo listo"

    iface = _iface(_Controller(handler), tts_voice="es-MX-JorgeNeural")
    por_texto = _update()
    await iface._process(por_texto, "hola", by_voice=False)
    assert por_texto.message.voices == []

    por_voz = _update()
    await iface._process(por_voz, "hola", by_voice=True)
    assert por_voz.message.voices == [b"MP3:Todo listo"]

    iface._voice_mode = True
    siempre = _update()
    await iface._process(siempre, "hola", by_voice=False)
    assert siempre.message.voices == [b"MP3:Todo listo"]


async def test_no_voice_without_tts_configured():
    async def handler(ctrl, text):
        return "ok"

    iface = _iface(_Controller(handler))
    upd = _update()
    await iface._process(upd, "hola", by_voice=True)
    assert upd.message.voices == []


# --- tareas largas por el motor de agente ----------------------------------


class _FakeTask:
    def __init__(self, description: str) -> None:
        from app.agent.task import TaskStatus

        self.description = description
        self.task_id = "t1"
        self.status = TaskStatus.PENDING
        self.plan = types.SimpleNamespace(steps=[types.SimpleNamespace(result=None)])
        self.completed_steps: list[str] = []
        self.errors: list[str] = []
        self.verification = None
        self.files_changed: list[str] = []
        self.pending_question: str | None = None


class _FakeRuntime:
    def __init__(self, behaviour) -> None:
        self.events = EventBus()
        self._behaviour = behaviour
        self.tasks: dict[str, _FakeTask] = {}
        self.inputs: list[str] = []
        self.cancelled: list[str] = []

    def create_task(self, description: str) -> _FakeTask:
        task = _FakeTask(description)
        self.tasks[task.task_id] = task
        return task

    def get_task(self, task_id: str):
        return self.tasks.get(task_id)

    async def run_task(self, task):
        return await self._behaviour(self, task)

    def cancel_task(self, task_id: str) -> bool:
        self.cancelled.append(task_id)
        return True

    def provide_input(self, task_id: str, text: str) -> bool:
        self.inputs.append(text)
        return True


async def test_engineering_request_goes_to_task_runtime(tmp_path):
    from app.agent.task import TaskStatus

    script = tmp_path / "script.py"

    async def ok(runtime, task):
        runtime.events.publish(Event("plan.step_started", {"task_id": task.task_id, "title": "Implementar"}))
        script.write_text("print(1)")
        runtime.events.publish(Event("task.tool_finished", {"task_id": task.task_id, "result": f"Escrito {script}"}))
        task.status = TaskStatus.COMPLETED
        task.completed_steps = ["Implementar", "Verificar"]
        task.verification = {"verified": True, "reason": "3 test(s) pasando, 0 fallando"}
        return task

    async def chat(ctrl, text):
        raise AssertionError("no debía ir al chat")

    runtime = _FakeRuntime(ok)
    iface = _iface(_Controller(chat), task_runtime=runtime)
    upd = _update()
    await iface._route(upd, "creame una función que sume dos números", by_voice=False)

    final = upd.message.replies[-1]
    assert final.startswith("✅ Tarea completada")
    assert "3 test(s) pasando" in final and "• Verificar" in final
    assert upd.message.documents == ["script.py"]
    assert any("Implementar" in r for r in upd.message.replies[:-1])


async def test_plain_question_still_uses_chat():
    async def chat(ctrl, text):
        return "hola humano"

    async def never(runtime, task):
        raise AssertionError("no debía crear una tarea")

    iface = _iface(_Controller(chat), task_runtime=_FakeRuntime(never))
    upd = _update()
    await iface._route(upd, "¿qué hora es?", by_voice=False)
    assert upd.message.replies == ["hola humano"]


async def test_task_waiting_input_resumes_with_next_message():
    from app.agent.task import TaskStatus

    llamadas = []

    async def behaviour(runtime, task):
        llamadas.append(task.task_id)
        if len(llamadas) == 1:
            task.status = TaskStatus.WAITING_INPUT
            task.pending_question = "¿En qué carpeta?"
        else:
            task.status = TaskStatus.COMPLETED
        return task

    runtime = _FakeRuntime(behaviour)
    iface = _iface(_Controller(lambda c, t: None), task_runtime=runtime)
    u1 = _update()
    await iface._route(u1, "corregí los errores de mi proyecto", by_voice=False)
    assert "¿En qué carpeta?" in u1.message.replies[-1]

    u2 = _update("C:/proyecto")
    await iface._route(u2, "C:/proyecto", by_voice=False)
    assert runtime.inputs == ["C:/proyecto"]
    assert u2.message.replies[-1].startswith("✅ Tarea completada")
    assert llamadas == ["t1", "t1"]


async def test_cancel_during_task_cancels_runtime_task():
    empezo = asyncio.Event()

    async def lento(runtime, task):
        empezo.set()
        await asyncio.sleep(10)
        return task

    runtime = _FakeRuntime(lento)
    iface = _iface(_Controller(lambda c, t: None), task_runtime=runtime)
    upd = _update()
    tarea = asyncio.create_task(iface._run_task(upd, "tarea larga", by_voice=False))
    await empezo.wait()
    iface._current.cancel()
    await asyncio.wait_for(tarea, timeout=2)
    assert runtime.cancelled == ["t1"]
    assert upd.message.replies[-1] == "🛑 Tarea cancelada."
