from __future__ import annotations

import json
from typing import Any

from app.agent.runtime import AgentRuntime
from app.agent.task import TaskStatus
from app.ai.context import ConversationContext
from app.ai.jarvis_core import JarvisCore
from app.application.events import Event, EventBus
from app.database.db import init_db
from app.interfaces.llm_provider import LLMProvider, LLMResponse, Message, ToolCall
from app.interfaces.tool import RiskLevel, Tool, ToolResult


class _DebugFixVerifyProvider(LLMProvider):
    """Simula al LLM real reaccionando a las instrucciones reales que
    genera `Planner._debug_fix_verify_plan` — nunca inventa qué hace el
    plan, solo decide qué tool llamar según el texto real de cada paso
    (igual que el LLM real haría con las tools reales disponibles)."""

    def __init__(self) -> None:
        self._awaiting_tool_result = False

    async def generate(self, messages: list[Message], tools: list[dict[str, Any]] | None = None) -> LLMResponse:
        if self._awaiting_tool_result:
            self._awaiting_tool_result = False
            return LLMResponse(content="Listo.")

        instruccion = messages[-1].content if messages else ""
        if "operacion='discover'" in instruccion:
            self._awaiting_tool_result = True
            return LLMResponse(
                content="", tool_calls=[ToolCall(id="d", name="ejecutar_tests", input={"operacion": "discover"})]
            )
        if "operacion='run'" in instruccion:
            self._awaiting_tool_result = True
            return LLMResponse(
                content="",
                tool_calls=[ToolCall(id="r", name="ejecutar_tests", input={"operacion": "run", "framework": "pytest"})],
            )
        return LLMResponse(content="Listo.")


class _FakeTestRunnerTool(Tool):
    """Tool real desde la perspectiva de `ToolRouter`/`AgentRuntime` — solo
    la corrida real del proceso está reemplazada por una secuencia de
    resultados fijos y realistas (misma forma de JSON que produce
    `TestRunnerTool._op_run` de verdad), para poder controlar
    determinísticamente el escenario de recuperación bajo test."""

    name = "ejecutar_tests"
    description = "Fake de ejecutar_tests para tests de integración del ciclo de recuperación."
    risk_level = RiskLevel.SAFE
    input_schema = {"type": "object", "properties": {"operacion": {"type": "string"}}}

    def __init__(self, run_results: list[dict[str, Any]]) -> None:
        self._run_results = list(run_results)
        self._run_calls = 0

    async def execute(self, **kwargs: Any) -> ToolResult:
        operacion = kwargs.get("operacion")
        if operacion == "discover":
            return ToolResult(success=True, output=json.dumps({"success": True, "frameworks": []}))
        if operacion == "run":
            idx = min(self._run_calls, len(self._run_results) - 1)
            data = self._run_results[idx]
            self._run_calls += 1
            # Igual que TestRunnerTool real: el ToolResult es exitoso si la
            # CORRIDA se completó (pasen o no los tests) — solo un timeout
            # real hace que ToolResult.success sea False. El veredicto de
            # negocio (tests pasaron/fallaron) vive dentro del JSON.
            if data.get("timed_out"):
                return ToolResult(success=False, error=json.dumps(data))
            return ToolResult(success=True, output=json.dumps(data))
        return ToolResult(success=False, error=json.dumps({"success": False, "error": "unknown_op"}))


def _core_factory(provider: LLMProvider, tool: Tool):
    def _factory() -> JarvisCore:
        import tempfile
        from pathlib import Path

        db_path = Path(tempfile.mkdtemp()) / "jarvis.db"
        init_db(db_path)
        context = ConversationContext(db_path)
        return JarvisCore(provider, context, tools={"ejecutar_tests": tool})

    return _factory


def _events_of(bus: EventBus) -> list[Event]:
    seen: list[Event] = []
    bus.subscribe("*", seen.append)
    return seen


async def test_debug_plan_completes_without_recovery_when_retest_passes(tmp_path):
    provider = _DebugFixVerifyProvider()
    tool = _FakeTestRunnerTool(
        [
            {"success": False, "passed": 40, "failed": 2, "failures": [], "framework": "pytest"},
            {"success": True, "passed": 42, "failed": 0, "failures": [], "framework": "pytest"},
        ]
    )
    bus = EventBus()
    seen = _events_of(bus)
    runtime = AgentRuntime(_core_factory(provider, tool), bus)
    task = runtime.create_task("Corrige los errores de mi proyecto")

    result = await runtime.run_task(task)

    assert result.status == TaskStatus.COMPLETED
    assert result.plan is not None
    assert result.plan.status == "completed"
    assert all(s.status.value == "completed" for s in result.plan.steps)
    assert result.verification is not None
    assert result.verification["verified"] is True
    assert result.recoveries == []
    tipos = [e.type for e in seen]
    assert "plan.created" in tipos
    assert tipos.count("plan.step_completed") == len(result.plan.steps)
    assert "verification.started" in tipos
    assert "verification.completed" in tipos


async def test_debug_plan_recovers_via_fix_and_completes_after_second_retest(tmp_path):
    provider = _DebugFixVerifyProvider()
    tool = _FakeTestRunnerTool(
        [
            {
                "success": False, "passed": 40, "failed": 2, "framework": "pytest",
                "failures": [{"test": "test_a", "file": "a.py", "message": "AttributeError: 'User' object has no attribute 'email'"}],
            },
            {
                "success": False, "passed": 41, "failed": 1, "framework": "pytest",
                "failures": [{"test": "test_a", "file": "a.py", "message": "AttributeError: 'User' object has no attribute 'email'"}],
            },
            {"success": True, "passed": 42, "failed": 0, "failures": [], "framework": "pytest"},
        ]
    )
    bus = EventBus()
    seen = _events_of(bus)
    runtime = AgentRuntime(_core_factory(provider, tool), bus)
    task = runtime.create_task("Corrige los errores de mi proyecto")

    result = await runtime.run_task(task)

    assert result.status == TaskStatus.COMPLETED
    assert result.verification is not None
    assert result.verification["verified"] is True
    assert len(result.recoveries) == 1
    assert result.recoveries[0]["action"] == "fix"

    fix_step = next(s for s in result.plan.steps if s.title == "Aplicar correcciones")
    assert fix_step.attempts == 2  # corrida inicial + reapertura real por RecoveryEngine
    assert fix_step.status.value == "completed"

    tipos = [e.type for e in seen]
    assert "error.detected" in tipos
    assert "error.analyzed" in tipos
    assert "recovery.started" in tipos
    assert "recovery.attempted" in tipos
    assert "recovery.completed" in tipos


async def test_debug_plan_step_that_writes_a_file_still_requires_real_confirmation(tmp_path):
    """Seguridad (fase Autonomous Engineering Loop, `## 29`): un paso de un
    plan real de varios pasos sigue pasando por
    ToolRouter → PermissionManager → ConfirmationProvider → AuditLogger —
    ni el Planner ni el ciclo de recuperación pueden saltarse esto. No es
    solo el mismo mecanismo de siempre (`_wire_hooks` no cambió), sino que
    ahora corre UNA VEZ POR PASO en vez de una vez por tarea — se verifica
    explícitamente contra el plan real de 7 pasos, no solo el genérico."""
    from app.security.audit import AuditLogger
    from app.security.confirmation import ConsoleConfirmationProvider
    from app.security.permissions import PermissionManager

    class _WriteFileFakeTool(Tool):
        name = "escribir_archivo"
        description = "fake"
        risk_level = RiskLevel.MEDIUM
        input_schema = {"type": "object", "properties": {"ruta": {"type": "string"}}}

        async def execute(self, **kwargs: Any) -> ToolResult:
            return ToolResult(success=True, output=f"Se escribió {kwargs['ruta']}")

    class _SlowConfirmation:
        def __init__(self) -> None:
            self.asked = False

        async def confirm(self, message: str) -> bool:
            self.asked = True
            return True

    class _ProviderWithFix(_DebugFixVerifyProvider):
        async def generate(self, messages, tools=None):
            instruccion = messages[-1].content if messages else ""
            if "corregí las causas raíz" in instruccion.lower() and not self._awaiting_tool_result:
                self._awaiting_tool_result = True
                return LLMResponse(
                    content="",
                    tool_calls=[ToolCall(id="w", name="escribir_archivo", input={"ruta": "x.py"})],
                )
            return await super().generate(messages, tools)

    tool = _FakeTestRunnerTool(
        [
            {"success": False, "passed": 40, "failed": 2, "failures": [], "framework": "pytest"},
            {"success": True, "passed": 42, "failed": 0, "failures": [], "framework": "pytest"},
        ]
    )
    provider = _ProviderWithFix()
    confirmation = _SlowConfirmation()
    permissions = PermissionManager(confirmation, AuditLogger(tmp_path / "jarvis.db"), confirm_medium_risk=True)
    init_db(tmp_path / "jarvis.db")

    def _factory():
        import tempfile
        from pathlib import Path

        db_path = Path(tempfile.mkdtemp()) / "jarvis.db"
        init_db(db_path)
        context = ConversationContext(db_path)
        return JarvisCore(
            provider, context,
            tools={"ejecutar_tests": tool, "escribir_archivo": _WriteFileFakeTool()},
            permission_manager=permissions,
        )

    bus = EventBus()
    seen = _events_of(bus)
    runtime = AgentRuntime(_factory, bus)
    task = runtime.create_task("Corrige los errores de mi proyecto")

    result = await runtime.run_task(task)

    assert confirmation.asked is True
    assert result.status == TaskStatus.COMPLETED
    tipos = [e.type for e in seen]
    assert "task.confirmation_pending" in tipos
    assert "task.confirmation_resolved" in tipos


async def test_debug_plan_aborts_when_recovery_decides_unrecoverable(tmp_path):
    provider = _DebugFixVerifyProvider()
    tool = _FakeTestRunnerTool(
        [
            {"success": False, "passed": 40, "failed": 2, "failures": [], "framework": "pytest"},
            {
                "success": False, "passed": None, "failed": None, "timed_out": True, "framework": "pytest",
                "failures": [],
            },
        ]
    )
    bus = EventBus()
    seen = _events_of(bus)
    runtime = AgentRuntime(_core_factory(provider, tool), bus)
    task = runtime.create_task("Corrige los errores de mi proyecto")

    result = await runtime.run_task(task)

    assert result.status == TaskStatus.FAILED
    retest_step = next(s for s in result.plan.steps if s.title == "Volver a ejecutar tests")
    assert retest_step.status.value == "failed"
    assert result.verification is None  # nunca se llega a Verificar

    tipos = [e.type for e in seen]
    assert "recovery.completed" in tipos
    assert "task.failed" in tipos
