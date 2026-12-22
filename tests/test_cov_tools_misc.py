"""Cobertura de ramas de tools pequeñas: google_auth, agents, ask_user,
automation, calendar, gmail, memory, plugin_loader, registry, router,
system, terminal, windows, apps. Sin red, sin procesos reales."""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from app.agents.base import AgentResult, AgentStatus
from app.application.events import EventBus
from app.integrations import google_auth
from app.integrations.google_auth import GoogleAuthError, load_credentials
from app.interfaces.tool import RiskLevel, Tool, ToolResult
from app.memory.vault import ObsidianVault
from app.security.file_policy import FileAccessPolicy
from app.tools import apps as apps_module
from app.tools import registry as registry_module
from app.tools import system as system_module
from app.tools.agents import DelegateToAgentTool, _resultado_a_toolresult
from app.tools.ask_user import AskUserTool
from app.tools.automation import CreateAutomationTool, EditAutomationTool
from app.tools.calendar import CreateEventTool, DeleteEventTool, ListEventsTool
from app.tools.gmail import ReadEmailTool, SearchEmailTool, SendEmailTool
from app.tools.memory import ListNotesTool, ReadNoteTool
from app.tools.plugin_loader import PluginTool, load_plugins
from app.tools.router import ToolExecutionContext, ToolRouter
from app.tools.system import SystemInfoTool
from app.tools.terminal import RunCommandTool
from app.tools.windows import WindowActionTool

# ---------------------------------------------------------------- google_auth


class _Creds:
    def __init__(self, valid: bool, expired: bool = False, refresh_token: str | None = None) -> None:
        self.valid = valid
        self.expired = expired
        self.refresh_token = refresh_token

    def to_json(self) -> str:
        return '{"token": "nuevo"}'


def test_load_credentials_sin_librerias_de_google(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "google_auth_oauthlib.flow", None)
    with pytest.raises(GoogleAuthError, match="Faltan las librerías"):
        load_credentials(tmp_path / "c.json", tmp_path / "t.json")


def test_load_credentials_primer_uso_corre_el_flujo_y_cachea_token(tmp_path, monkeypatch):
    creds_path = tmp_path / "credentials.json"
    creds_path.write_text("{}", encoding="utf-8")
    token_path = tmp_path / "sub" / "token.json"
    nuevas = _Creds(valid=True)
    llamadas: list[Any] = []

    class _Flow:
        def run_local_server(self, port: int) -> _Creds:
            llamadas.append(port)
            return nuevas

    monkeypatch.setattr(
        "google_auth_oauthlib.flow.InstalledAppFlow.from_client_secrets_file",
        lambda path, scopes: _Flow(),
    )
    assert load_credentials(creds_path, token_path) is nuevas
    assert llamadas == [0]
    assert token_path.read_text(encoding="utf-8") == '{"token": "nuevo"}'


def test_load_credentials_token_invalido_sin_refresh_pide_credentials(tmp_path, monkeypatch):
    token_path = tmp_path / "token.json"
    token_path.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(
        "google.oauth2.credentials.Credentials.from_authorized_user_file",
        lambda *a, **kw: _Creds(valid=False, expired=True, refresh_token=None),
    )
    with pytest.raises(GoogleAuthError, match="No existe"):
        load_credentials(tmp_path / "credentials.json", token_path)


def test_build_service_usa_las_credenciales_cargadas(tmp_path, monkeypatch):
    creds = object()
    monkeypatch.setattr(google_auth, "load_credentials", lambda c, t: creds)
    capturado: dict[str, Any] = {}

    def _build(name: str, version: str, credentials: Any) -> str:
        capturado.update(name=name, version=version, credentials=credentials)
        return "servicio"

    monkeypatch.setattr("googleapiclient.discovery.build", _build)
    assert google_auth.build_service("gmail", "v1", tmp_path / "c", tmp_path / "t") == "servicio"
    assert capturado == {"name": "gmail", "version": "v1", "credentials": creds}


def test_mixin_construye_el_servicio_lazy_una_sola_vez(tmp_path, monkeypatch):
    llamadas: list[tuple] = []
    monkeypatch.setattr(
        google_auth, "build_service", lambda *a: llamadas.append(a) or SimpleNamespace(nombre="svc")
    )
    tool = ListEventsTool(tmp_path / "c", tmp_path / "t")
    assert tool._get_service() is tool._get_service()
    assert llamadas == [("calendar", "v3", tmp_path / "c", tmp_path / "t")]


# --------------------------------------------------------------------- agents


def test_resultado_completado_con_evidencia():
    r = _resultado_a_toolresult(
        AgentResult(agent_id="coding", status=AgentStatus.COMPLETED, output="ok", evidence=("a.py", "tests ok"))
    )
    assert r.success is True
    assert r.output == "ok\nEvidencia:\n- a.py\n- tests ok"


def test_resultado_completado_sin_evidencia():
    r = _resultado_a_toolresult(AgentResult(agent_id="coding", status=AgentStatus.COMPLETED, output="ok"))
    assert r.output == "ok"


def test_resultado_fallido_con_y_sin_error():
    con = _resultado_a_toolresult(AgentResult(agent_id="x", status=AgentStatus.FAILED, error="boom"))
    sin = _resultado_a_toolresult(AgentResult(agent_id="x", status=AgentStatus.TIMEOUT))
    assert (con.success, con.error) == (False, "boom")
    assert sin.success is False and "timeout" in sin.error


async def test_delegar_a_agente_de_manager(tmp_path, monkeypatch):
    capturado: dict[str, Any] = {}

    class _Manager:
        async def execute(self, agente: str, tarea: str) -> AgentResult:
            capturado["args"] = (agente, tarea)
            return AgentResult(agent_id=agente, status=AgentStatus.COMPLETED, output="hecho", evidence=("f.py",))

    def _build(provider, db, tools, perms):
        capturado["build"] = (provider, db, tools, perms)
        return _Manager()

    monkeypatch.setattr("app.tools.agents.build_agent_manager", _build)
    provider, perms = object(), object()
    tool = DelegateToAgentTool(provider, tmp_path / "db", {}, perms)
    r = await tool.execute(agente="coding", tarea="arreglá el bug")
    assert r.success is True and "hecho" in r.output and "- f.py" in r.output
    assert capturado["args"] == ("coding", "arreglá el bug")
    assert capturado["build"] == (provider, tmp_path / "db", {}, perms)


# ------------------------------------------------------------------- ask_user


async def test_ask_user_rechaza_pregunta_vacia_y_devuelve_la_real():
    tool = AskUserTool()
    assert (await tool.execute(pregunta="   ")).success is False
    assert (await tool.execute()).success is False
    ok = await tool.execute(pregunta="¿Qué nombre?")
    assert (ok.success, ok.output) == (True, "¿Qué nombre?")


# ----------------------------------------------------------------- automation


@pytest.fixture
def vault(tmp_path) -> ObsidianVault:
    return ObsidianVault(tmp_path / "vault")


async def test_editar_automatizacion_inexistente(vault):
    r = await EditAutomationTool(vault).execute(nombre="nada")
    assert r.success is False and "nada" in r.error


async def test_editar_automatizacion_trigger_y_prompt(vault):
    from app.automation.storage import list_automations

    await CreateAutomationTool(vault).execute(nombre="A", trigger="daily@08:00", prompt="p1")
    r = await EditAutomationTool(vault).execute(nombre="A", trigger="every:5m", prompt="p2")
    assert r.success is True
    assert "trigger: every:5m" in r.output and "prompt actualizado" in r.output
    guardada = list_automations(vault)[0]
    assert guardada.trigger == "every:5m" and guardada.prompt.endswith("p2")


async def test_editar_automatizacion_solo_prompt_conserva_trigger(vault):
    from app.automation.storage import list_automations

    await CreateAutomationTool(vault).execute(nombre="A", trigger="daily@08:00", prompt="p1")
    r = await EditAutomationTool(vault).execute(nombre="A", prompt="p2")
    assert r.success is True and "trigger" not in r.output
    assert list_automations(vault)[0].trigger == "daily@08:00"


async def test_editar_automatizacion_trigger_invalido_no_guarda(vault):
    from app.automation.storage import list_automations

    await CreateAutomationTool(vault).execute(nombre="A", trigger="daily@08:00", prompt="p1")
    r = await EditAutomationTool(vault).execute(nombre="A", trigger="cuando sea")
    assert r.success is False
    assert list_automations(vault)[0].trigger == "daily@08:00"


# --------------------------------------------------------- calendar & gmail


class _Exec:
    def __init__(self, result: Any = None, exc: Exception | None = None) -> None:
        self._result, self._exc = result, exc

    def execute(self) -> Any:
        if self._exc:
            raise self._exc
        return self._result


class _Events:
    def __init__(self, list_result: dict | None = None, exc: Exception | None = None) -> None:
        self.list_result = list_result or {}
        self.exc = exc
        self.calls: list[tuple[str, dict]] = []

    def list(self, **kw: Any) -> _Exec:
        self.calls.append(("list", kw))
        return _Exec(self.list_result, self.exc)

    def insert(self, **kw: Any) -> _Exec:
        self.calls.append(("insert", kw))
        return _Exec({"summary": kw["body"]["summary"], "id": "e1"}, self.exc)

    def delete(self, **kw: Any) -> _Exec:
        self.calls.append(("delete", kw))
        return _Exec({}, self.exc)


class _Cal:
    def __init__(self, events: _Events) -> None:
        self._events = events

    def events(self) -> _Events:
        return self._events


def _auth_error(self: Any) -> Any:
    raise GoogleAuthError("sin credentials.json")


async def test_list_events_filtros_y_fechas(tmp_path):
    ev = _Events({"items": [{"id": "1", "summary": "Reu", "start": {"date": "2026-01-01"}}, {"id": "2"}]})
    tool = ListEventsTool(tmp_path, tmp_path, service=_Cal(ev))
    r = await tool.execute(consulta="reu", desde="2026-01-01T00:00:00Z", hasta="2026-02-01T00:00:00Z")
    kw = ev.calls[0][1]
    assert kw["q"] == "reu" and kw["timeMax"] == "2026-02-01T00:00:00Z" and kw["timeMin"] == "2026-01-01T00:00:00Z"
    assert "[1] Reu — 2026-01-01" in r.output
    assert "[2] (sin título) — ?" in r.output


async def test_list_events_errores(tmp_path, monkeypatch):
    r = await ListEventsTool(tmp_path, tmp_path, service=_Cal(_Events(exc=RuntimeError("503")))).execute()
    assert r.success is False and "Error consultando Calendar: 503" in r.error
    monkeypatch.setattr(ListEventsTool, "_get_service", _auth_error)
    r = await ListEventsTool(tmp_path, tmp_path).execute()
    assert r.error == "sin credentials.json"


async def test_create_event_con_descripcion_y_confirmacion(tmp_path):
    ev = _Events()
    tool = CreateEventTool(tmp_path, tmp_path, service=_Cal(ev))
    params = {"titulo": "T", "inicio": "a", "fin": "b", "descripcion": "desc"}
    assert tool.confirmation_details(params) == "Titulo: T\nInicio: a\nFin: b\nOperacion: CREAR EVENTO"
    r = await tool.execute(**params)
    assert r.success is True and "id=e1" in r.output
    assert ev.calls[0][1]["body"]["description"] == "desc"


async def test_create_event_errores(tmp_path, monkeypatch):
    r = await CreateEventTool(tmp_path, tmp_path, service=_Cal(_Events(exc=RuntimeError("x")))).execute(
        titulo="T", inicio="a", fin="b"
    )
    assert "No se pudo crear el evento: x" in r.error
    monkeypatch.setattr(CreateEventTool, "_get_service", _auth_error)
    r = await CreateEventTool(tmp_path, tmp_path).execute(titulo="T", inicio="a", fin="b")
    assert r.error == "sin credentials.json"


async def test_delete_event_confirmacion_y_errores(tmp_path, monkeypatch):
    tool = DeleteEventTool(tmp_path, tmp_path, service=_Cal(_Events(exc=RuntimeError("404"))))
    assert tool.confirmation_details({"id_evento": "e9"}) == "Evento: e9\nOperacion: ELIMINAR PERMANENTEMENTE"
    r = await tool.execute(id_evento="e9", confirmar=True)
    assert "No se pudo eliminar el evento: 404" in r.error
    monkeypatch.setattr(DeleteEventTool, "_get_service", _auth_error)
    r = await DeleteEventTool(tmp_path, tmp_path).execute(id_evento="e9", confirmar=True)
    assert r.error == "sin credentials.json"


@pytest.mark.parametrize("cls,kwargs,prefix", [
    (SearchEmailTool, {"consulta": "x"}, "Error consultando Gmail"),
    (ReadEmailTool, {"id_correo": "m"}, "No se pudo leer el correo"),
    (SendEmailTool, {"para": "a", "asunto": "b", "cuerpo": "c"}, "No se pudo enviar el correo"),
])
async def test_gmail_errores_de_auth_y_api(tmp_path, monkeypatch, cls, kwargs, prefix):
    class _Rota:
        def users(self):
            raise RuntimeError("api caída")

    r = await cls(tmp_path, tmp_path, service=_Rota()).execute(**kwargs)
    assert r.success is False and r.error == f"{prefix}: api caída"
    monkeypatch.setattr(cls, "_get_service", _auth_error)
    r = await cls(tmp_path, tmp_path).execute(**kwargs)
    assert r.error == "sin credentials.json"


# --------------------------------------------------------------------- memory


async def test_read_and_list_notes_categoria_invalida(vault):
    r = await ReadNoteTool(vault).execute(categoria="../fuera", titulo="x")
    assert r.success is False and r.error
    r = await ListNotesTool(vault).execute(categoria="../fuera")
    assert r.success is False and r.error


# ------------------------------------------------------------- plugin_loader


PLUGIN_OK = '''
from app.interfaces.tool import RiskLevel
TOOL_NAME = "saludar"
TOOL_DESCRIPTION = "Saluda"
TOOL_RISK_LEVEL = RiskLevel.SAFE
TOOL_INPUT_SCHEMA = {"type": "object", "required": ["nombre"]}
def execute(nombre):
    return f"hola {nombre}"
'''

PLUGIN_ASYNC = '''
TOOL_NAME = "asinc"
TOOL_DESCRIPTION = "Async"
async def execute(**kw):
    return 42
'''


def test_load_plugins_directorio_inexistente(tmp_path):
    assert load_plugins(tmp_path / "no") == []


def test_load_plugins_default_dir_relativo(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert load_plugins() == []


async def test_load_plugins_carga_valida_y_saltea_invalidos(tmp_path):
    d = tmp_path / "plugins"
    d.mkdir()
    (d / "a_ok.py").write_text(PLUGIN_OK, encoding="utf-8")
    (d / "b_async.py").write_text(PLUGIN_ASYNC, encoding="utf-8")
    (d / "_privado.py").write_text(PLUGIN_OK.replace("saludar", "privado"), encoding="utf-8")
    (d / "c_incompleto.py").write_text("TOOL_NAME = 'x'\n", encoding="utf-8")
    (d / "d_roto.py").write_text("raise RuntimeError('mal')\n", encoding="utf-8")

    tools = load_plugins(d)
    assert [t.name for t in tools] == ["saludar", "asinc"]
    saludar, asinc = tools
    assert saludar.risk_level is RiskLevel.SAFE and saludar.input_schema["required"] == ["nombre"]
    assert asinc.risk_level is RiskLevel.LOW and asinc.input_schema == {}
    assert (await saludar.execute(nombre="Ana")).output == "hola Ana"
    assert (await asinc.execute()).output == "42"
    fallo = await saludar.execute()
    assert fallo.success is False and "nombre" in fallo.error


def test_load_single_plugin_sin_spec(tmp_path, monkeypatch):
    from app.tools import plugin_loader

    monkeypatch.setattr(plugin_loader.importlib.util, "spec_from_file_location", lambda *a: None)
    assert plugin_loader._load_single_plugin(tmp_path / "x.py") is None


def test_plugin_tool_es_tool():
    t = PluginTool("n", "d", RiskLevel.LOW, {}, lambda: "x")
    assert isinstance(t, Tool)


# ------------------------------------------------------------------- registry


def test_registry_degrada_sin_web_ni_google(monkeypatch):
    monkeypatch.setitem(sys.modules, "app.tools.web_research", None)
    monkeypatch.setitem(sys.modules, "app.tools.calendar", None)
    monkeypatch.setitem(sys.modules, "app.tools.documents", None)
    assert registry_module._web_tools() == ()
    assert registry_module._google_tools(Path("c"), Path("t")) == ()
    assert registry_module._coworking_tools(FileAccessPolicy((Path.cwd(),)), Path.cwd()) == ()


def test_registry_con_opencode_y_knowledge(tmp_path, monkeypatch):
    monkeypatch.setattr(
        registry_module, "build_knowledge_tools", lambda services, policy: (_KTool(),)
    )
    tools = registry_module.build_tool_registry(
        ObsidianVault(tmp_path / "v"),
        file_policy=FileAccessPolicy((tmp_path,)),
        workspace_path=tmp_path,
        knowledge=object(),
        opencode_manager=object(),
    )
    assert "k_tool" in tools
    opencode = [n for n, t in tools.items() if type(t).__module__ == "app.tools.opencode_bridge"]
    assert len(opencode) == 4


def test_registry_con_whatsapp(tmp_path):
    tools = registry_module.build_tool_registry(
        ObsidianVault(tmp_path / "v"),
        file_policy=FileAccessPolicy((tmp_path,)),
        whatsapp=object(),
    )
    whatsapp = [n for n, t in tools.items() if type(t).__module__ == "app.whatsapp.tools"]
    assert whatsapp == [
        "estado_whatsapp",
        "vincular_whatsapp",
        "enviar_mensaje_whatsapp",
        "consultar_mensajes_whatsapp",
        "gestionar_mensaje_whatsapp",
        "enviar_archivo_whatsapp",
    ]


class _KTool(AskUserTool):
    name = "k_tool"


# --------------------------------------------------------------------- router


class _Perms:
    def __init__(self, autorizar: bool = True) -> None:
        self.autorizar = autorizar
        self.logs: list[dict] = []

    async def authorize(self, tool: Tool, parameters: dict | None = None) -> bool:
        return self.autorizar

    def log(self, **kw: Any) -> None:
        self.logs.append(kw)


class _Lenta(Tool):
    name = "lenta"
    description = "d"
    risk_level = RiskLevel.SAFE
    input_schema = {"type": "object"}

    async def execute(self, **kwargs: Any) -> ToolResult:
        import asyncio

        await asyncio.sleep(5)
        return ToolResult(success=True)


class _Explota(_Lenta):
    name = "explota"

    async def execute(self, **kwargs: Any) -> ToolResult:
        raise ValueError("kaboom")


def test_router_enable_disable_de_tool_desconocida_no_hace_nada():
    router = ToolRouter()
    router.enable("fantasma")
    router.disable("fantasma")
    assert router.is_enabled("fantasma") is False
    assert router.has("fantasma") is False


async def test_router_timeout_notifica_on_finished():
    router = ToolRouter()
    router.register(_Lenta())
    finished: list[tuple] = []

    async def on_finished(name, ok, msg):
        finished.append((name, ok, msg))

    r = await router.execute("lenta", {}, on_finished=on_finished, timeout_seconds=0.01)
    assert r.timed_out is True and r.metadata["error_type"] == "timeout"
    assert finished == [("lenta", False, r.error)]


async def test_router_excepcion_se_loguea_y_notifica():
    perms = _Perms()
    router = ToolRouter(perms)
    router.register(_Explota())
    finished: list[tuple] = []

    async def on_finished(name, ok, msg):
        finished.append((name, ok, msg))

    r = await router.execute("explota", {}, on_finished=on_finished)
    assert r.success is False and r.error == "kaboom"
    assert r.metadata["error_type"] == "tool_execution_error"
    assert finished == [("explota", False, "kaboom")]
    assert perms.logs[-1]["result"] == "kaboom" and perms.logs[-1]["authorized"] is True


async def test_router_publish_que_falla_no_rompe_la_ejecucion():
    class _BusRoto:
        def publish(self, event):
            raise RuntimeError("bus caído")

    class _Ok(_Lenta):
        name = "ok"

        async def execute(self, **kwargs: Any) -> ToolResult:
            return ToolResult(success=True, output="listo")

    router = ToolRouter(event_bus=_BusRoto())
    router.register(_Ok())
    r = await router.execute("ok", {}, context=ToolExecutionContext(task_id="t1"))
    assert (r.success, r.output) == (True, "listo")


# ------------------------------------------------ system / terminal / windows / apps


def test_system_info_sin_bateria(monkeypatch):
    fake = SimpleNamespace(percent=50, used=4 * 1024**3, total=8 * 1024**3)
    monkeypatch.setattr(system_module.psutil, "cpu_percent", lambda interval: 12.0)
    monkeypatch.setattr(system_module.psutil, "virtual_memory", lambda: fake)
    monkeypatch.setattr(system_module.psutil, "disk_usage", lambda p: fake)
    monkeypatch.setattr(system_module.psutil, "sensors_battery", lambda: None)
    texto = SystemInfoTool._collect()
    assert texto.startswith("CPU: 12%")
    assert "Batería" not in texto


def test_system_info_con_bateria_enchufada(monkeypatch):
    fake = SimpleNamespace(percent=50, used=0, total=0)
    monkeypatch.setattr(system_module.psutil, "cpu_percent", lambda interval: 1.0)
    monkeypatch.setattr(system_module.psutil, "virtual_memory", lambda: fake)
    monkeypatch.setattr(system_module.psutil, "disk_usage", lambda p: fake)
    monkeypatch.setattr(
        system_module.psutil, "sensors_battery", lambda: SimpleNamespace(percent=80, power_plugged=True)
    )
    assert "Batería: 80% (cargando)" in SystemInfoTool._collect()


def test_terminal_confirmation_details(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    texto = RunCommandTool().confirmation_details({"comando": "dir"})
    assert "Comando: dir" in texto and str(tmp_path) in texto and "BLOQUEADO" in texto


def test_window_action_riesgo_y_confirmacion():
    tool = WindowActionTool()
    assert tool.risk_for({"accion": "cerrar"}) is RiskLevel.HIGH
    assert tool.risk_for({"accion": "enfocar"}) is RiskLevel.LOW
    assert tool.confirmation_details({"titulo": "Bloc", "accion": "cerrar"}) == "Ventana: Bloc\nOperacion: cerrar"


def test_close_app_ignora_procesos_que_fallan_al_terminar(monkeypatch):
    class _Proc:
        def __init__(self, name: str, falla: bool) -> None:
            self.info = {"name": name}
            self._falla = falla

        def terminate(self) -> None:
            if self._falla:
                raise apps_module.psutil.AccessDenied()

    procs = [_Proc("x.exe", True), _Proc("x.exe", False), _Proc(None, False)]
    monkeypatch.setattr(apps_module.psutil, "process_iter", lambda fields: procs)
    assert apps_module.CloseAppTool._close_matching("x.exe") == ["x.exe"]


async def test_editar_automatizacion_solo_trigger(vault):
    await CreateAutomationTool(vault).execute(nombre="A", trigger="daily@08:00", prompt="p1")
    r = await EditAutomationTool(vault).execute(nombre="A", trigger="every:2h")
    assert r.output == "Automatización 'A' editada: trigger: every:2h."


def test_extract_body_multipart_anidado():
    import base64

    from app.tools.gmail import _extract_body

    def b64(t: str) -> str:
        return base64.urlsafe_b64encode(t.encode()).decode()

    payload = {
        "mimeType": "multipart/mixed",
        "parts": [
            {"mimeType": "text/html", "body": {"data": b64("<p>html</p>")}},
            {"mimeType": "multipart/alternative", "parts": [
                {"mimeType": "text/plain", "body": {}},
                {"mimeType": "text/plain", "body": {"data": b64("texto plano")}},
            ]},
        ],
    }
    assert _extract_body(payload) == "texto plano"
    assert _extract_body({"mimeType": "multipart/mixed", "parts": None}) == ""


def test_load_plugins_directorio_sin_plugins_validos(tmp_path):
    d = tmp_path / "plugins"
    d.mkdir()
    (d / "incompleto.py").write_text("TOOL_NAME = 'x'\n", encoding="utf-8")
    assert load_plugins(d) == []
